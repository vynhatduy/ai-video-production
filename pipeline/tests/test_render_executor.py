"""TDD RED: tests for pipeline/render_executor.py.

The executor does not exist yet, so importing it must fail with
ModuleNotFoundError. That is the expected RED state.

Contract under test (Render Executor, vong 4 buoc 2):
- Input: pipeline/output/sequence-manifest.json + target model
  (kling or wan). Output: pipeline/output/render-report.json.
- --dry-run (default when no API key is set): validate every request
  file, total the frames, total the trajectory payload bytes,
  estimate processing time, simulate sequential submission shot by
  shot. No network call is ever made in dry-run mode.
- Live Client Interface: BaseVideoModelClient with KlingAPIClient /
  WanAPIClient reading config from env (KLING_API_KEY,
  KLING_API_BASE_URL, WAN_API_KEY, WAN_API_BASE_URL), stdlib
  urllib only, no hard-coded key or host. No real endpoint is called
  without a key; HTTP is mocked in tests.
- Continuity: the last frame of the previous shot is the reference
  for the next shot -- but NO reference_image / image-to-video field
  exists anywhere in the repo's request formats (driver output has
  no image field; Wan "conditioning" is the internal per-frame
  trajectory array, not an image input). Both models must therefore
  report reference-image support as "unverified" with field None,
  and fall back to prompt/trajectory continuity only. Nothing about
  vendor image conditioning may be invented.
- Processing-time estimates are labelled placeholders (low
  confidence): no vendor timing data exists in this repo.
"""

import copy
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]
EXECUTOR_PATH = REPO / "pipeline/render_executor.py"
MANIFEST_PATH = REPO / "pipeline/output/sequence-manifest.json"


def load_render_executor():
    if not EXECUTOR_PATH.is_file():
        raise ModuleNotFoundError(
            f"render_executor.py not found at {EXECUTOR_PATH} "
            f"(TDD RED)"
        )
    spec = importlib.util.spec_from_file_location(
        "render_executor", EXECUTOR_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


render_executor = load_render_executor()


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def stage_manifest(tmp):
    """Copy the real manifest + payloads/requests into tmp, rewiring
    the absolute paths in the manifest copy to the tmp copies."""
    src_dir = REPO / "pipeline/output"
    dst = pathlib.Path(tmp) / "output"
    dst.mkdir()
    manifest = load_json(src_dir / "sequence-manifest.json")
    for shot in manifest["shots"]:
        src = pathlib.Path(shot["render_payload_path"])
        shutil.copy2(src, dst / src.name)
        shot["render_payload_path"] = str(dst / src.name)
        for model, path in shot["request_paths"].items():
            src = pathlib.Path(path)
            shutil.copy2(src, dst / src.name)
            shot["request_paths"][model] = str(dst / src.name)
    for transition in manifest["transitions"]:
        src = pathlib.Path(transition["handoff_path"])
        shutil.copy2(src, dst / src.name)
        transition["handoff_path"] = str(dst / src.name)
    path = dst / "sequence-manifest.json"
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return path, manifest


def clear_model_env(env):
    for key in ("KLING_API_KEY", "KLING_API_BASE_URL",
                "KLING_API_ENDPOINT_PATH", "WAN_API_KEY",
                "WAN_API_BASE_URL", "WAN_API_ENDPOINT_PATH"):
        env.pop(key, None)
    return env


class _FakeHTTPResponse:
    """Minimal urlopen stand-in: context manager + read()."""

    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestLoadManifest(unittest.TestCase):
    def test_missing_manifest_raises(self):
        with self.assertRaises(render_executor.RenderError):
            render_executor.load_manifest("/nonexistent/manifest.json")

    def test_malformed_manifest_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaises(render_executor.RenderError):
                render_executor.load_manifest(str(bad))

    def test_manifest_without_shots_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = pathlib.Path(tmp) / "empty.json"
            empty.write_text(json.dumps({"overall_status": "PASS",
                                         "shots": []}), encoding="utf-8")
            with self.assertRaises(render_executor.RenderError):
                render_executor.load_manifest(str(empty))

    def test_fail_manifest_execute_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, manifest = stage_manifest(tmp)
            manifest["overall_status"] = "FAIL"
            manifest["error"] = "staged failure"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(render_executor.RenderError):
                render_executor.execute(str(path), "kling")

    def test_unknown_model_raises(self):
        with self.assertRaises(render_executor.RenderError):
            render_executor.execute(str(MANIFEST_PATH), "runway")

    def test_model_not_in_manifest_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, manifest = stage_manifest(tmp)
            manifest["models"] = ["kling"]
            manifest["model"] = "kling"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(render_executor.RenderError):
                render_executor.execute(str(path), "wan")

class TestDryRun(unittest.TestCase):
    def test_dry_run_kling_totals_match_manifest(self):
        report = render_executor.execute(str(MANIFEST_PATH), "kling")
        self.assertEqual(report["mode"], "dry-run")
        self.assertEqual(report["model"], "kling")
        self.assertEqual(report["overall_status"], "PASS")
        self.assertEqual(report["sequence_id"], "SCENE_001")
        self.assertAlmostEqual(report["total_duration_sec"], 6.2)
        self.assertEqual(report["total_frames"], 149)
        self.assertEqual(len(report["shots"]), 3)
        self.assertEqual(
            [s["shot_id"] for s in report["shots"]],
            ["SCENE_001_SHOT_001", "SCENE_001_SHOT_002",
             "SCENE_001_SHOT_003"])
        for shot in report["shots"]:
            self.assertEqual(shot["status"], "dry_run_ok")
            self.assertEqual(shot["validation_errors"], [])
            self.assertIsNone(shot["job_id"])

    def test_dry_run_kling_bytes_match_request_files(self):
        report = render_executor.execute(str(MANIFEST_PATH), "kling")
        expected = sum(
            pathlib.Path(s["request_paths"]["kling"]).stat().st_size
            for s in load_json(MANIFEST_PATH)["shots"])
        self.assertEqual(report["total_request_bytes"], expected)
        self.assertGreater(expected, 0)
        for shot in report["shots"]:
            self.assertEqual(
                shot["request_bytes"],
                pathlib.Path(
                    shot["request_path"]).stat().st_size)

    def test_dry_run_wan_validates_frame_arrays(self):
        report = render_executor.execute(str(MANIFEST_PATH), "wan")
        self.assertEqual(report["overall_status"], "PASS")
        self.assertEqual(report["total_frames"], 149)
        # Wan requests are the bulky ones: per-frame conditioning.
        self.assertGreater(report["total_request_bytes"],
                           200_000)
        for shot in report["shots"]:
            self.assertEqual(shot["status"], "dry_run_ok")
            request = load_json(shot["request_path"])
            self.assertEqual(len(request["frames"]),
                             request["frame_count"])

    def test_estimate_uses_explicit_factor_and_is_labelled(self):
        report = render_executor.execute(
            str(MANIFEST_PATH), "kling", seconds_per_frame=0.5)
        self.assertAlmostEqual(
            report["estimated_total_processing_sec"], 149 * 0.5)
        self.assertEqual(report["estimate"]["seconds_per_frame"], 0.5)
        self.assertEqual(report["estimate"]["confidence"], "low")
        self.assertIn("placeholder",
                      report["estimate"]["basis"].lower())

    def test_default_estimate_is_placeholder_not_measured(self):
        report = render_executor.execute(str(MANIFEST_PATH), "wan")
        self.assertEqual(report["estimate"]["confidence"], "low")
        self.assertIn("placeholder",
                      report["estimate"]["basis"].lower())
        self.assertAlmostEqual(
            report["estimated_total_processing_sec"],
            149 * report["estimate"]["seconds_per_frame"])


class TestRequestValidation(unittest.TestCase):
    def _corrupt_request(self, tmp, model, mutate):
        path, manifest = stage_manifest(tmp)
        shot = manifest["shots"][0]
        request_path = pathlib.Path(shot["request_paths"][model])
        request = load_json(request_path)
        mutate(request)
        request_path.write_text(json.dumps(request), encoding="utf-8")
        return path

    def test_corrupt_kling_request_fails_only_that_shot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._corrupt_request(
                tmp, "kling", lambda r: r.pop("segments"))
            report = render_executor.execute(str(path), "kling")
            self.assertEqual(report["overall_status"], "FAIL")
            self.assertEqual(report["shots"][0]["status"],
                             "dry_run_failed")
            self.assertTrue(any(
                "segments" in e
                for e in report["shots"][0]["validation_errors"]))
            self.assertEqual(report["shots"][1]["status"],
                             "dry_run_ok")

    def test_corrupt_wan_frames_length_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._corrupt_request(
                tmp, "wan", lambda r: r["frames"].pop())
            report = render_executor.execute(str(path), "wan")
            self.assertEqual(report["overall_status"], "FAIL")
            self.assertEqual(report["shots"][0]["status"],
                             "dry_run_failed")

    def test_missing_request_file_fails_not_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, manifest = stage_manifest(tmp)
            gone = pathlib.Path(
                manifest["shots"][1]["request_paths"]["kling"])
            gone.unlink()
            report = render_executor.execute(str(path), "kling")
            self.assertEqual(report["overall_status"], "FAIL")
            self.assertEqual(report["shots"][1]["status"],
                             "dry_run_failed")
            self.assertTrue(report["shots"][1]["validation_errors"])

    def test_missing_payload_fails_not_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, manifest = stage_manifest(tmp)
            gone = pathlib.Path(
                manifest["shots"][2]["render_payload_path"])
            gone.unlink()
            report = render_executor.execute(str(path), "wan")
            self.assertEqual(report["overall_status"], "FAIL")
            self.assertEqual(report["shots"][2]["status"],
                             "dry_run_failed")

class TestContinuityReference(unittest.TestCase):
    def test_continuity_references_previous_last_frame(self):
        report = render_executor.execute(str(MANIFEST_PATH), "kling")
        self.assertEqual(len(report["continuity"]), 2)
        first, second = report["continuity"]
        self.assertEqual(first["from_shot_id"], "SCENE_001_SHOT_001")
        self.assertEqual(first["to_shot_id"], "SCENE_001_SHOT_002")
        # Shot 01 has 43 frames: last frame index 42 at t=42/24.
        self.assertEqual(first["source_frame_index"], 42)
        self.assertAlmostEqual(first["source_timestamp_sec"], 1.75)
        # Shot 02 has 58 frames: last frame index 57 at t=57/24.
        self.assertEqual(second["source_frame_index"], 57)
        self.assertAlmostEqual(second["source_timestamp_sec"], 2.375)
        for entry in report["continuity"]:
            # No rendered frame exists yet: the executor runs before
            # any shot is rendered, so nothing can be attached.
            self.assertFalse(entry["reference_available"])

    def test_reference_image_support_is_unverified_both_models(self):
        for model in ("kling", "wan"):
            report = render_executor.execute(str(MANIFEST_PATH), model)
            notes = report["capability_notes"]
            for name in ("kling", "wan"):
                self.assertEqual(
                    notes[name]["reference_image_supported"],
                    "unverified")
                self.assertIsNone(
                    notes[name]["reference_image_field"])
                self.assertTrue(notes[name]["evidence"])
            # The per-transition note for the chosen model agrees.
            self.assertEqual(
                report["continuity"][0]["model_support"]
                ["reference_image_supported"], "unverified")
            self.assertIsNone(
                report["continuity"][0]["model_support"]
                ["reference_image_field"])

    def test_fallbacks_do_not_invent_an_image_field(self):
        kling = render_executor.execute(str(MANIFEST_PATH), "kling")
        wan = render_executor.execute(str(MANIFEST_PATH), "wan")
        self.assertIn(
            "initial_state_cue",
            kling["continuity"][0]["model_support"]["fallback"])
        self.assertIn(
            "frames[0]",
            wan["continuity"][0]["model_support"]["fallback"])
        # No report text may claim image conditioning is supported.
        blob = json.dumps(kling) + json.dumps(wan)
        self.assertNotIn('"reference_image_supported": "supported"',
                         blob)


class TestLiveClients(unittest.TestCase):
    def test_base_client_submit_raises_not_implemented(self):
        client = render_executor.BaseVideoModelClient(
            api_key="k", base_url="https://example.invalid")
        with self.assertRaises(NotImplementedError):
            client.submit({"model": "kling", "shot_id": "X"})
        with self.assertRaises(NotImplementedError):
            client.poll_status("job-1")

    def test_kling_from_env_missing_key_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(
                    render_executor.ConfigurationError):
                render_executor.KlingAPIClient.from_env()

    def test_wan_from_env_missing_base_url_raises(self):
        env = {"WAN_API_KEY": "fake-key"}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(
                    render_executor.ConfigurationError):
                render_executor.WanAPIClient.from_env()

    def test_from_env_reads_env_and_payload_hides_key(self):
        env = {"KLING_API_KEY": "fake-key-123",
               "KLING_API_BASE_URL": "https://api.example.invalid"}
        with mock.patch.dict(os.environ, env, clear=True):
            client = render_executor.KlingAPIClient.from_env()
        self.assertEqual(client.api_key, "fake-key-123")
        self.assertEqual(client.base_url,
                         "https://api.example.invalid")
        payload = client.build_submit_payload(
            {"model": "kling", "shot_id": "SCENE_001_SHOT_001"})
        self.assertNotIn("fake-key-123", json.dumps(payload))

    def test_submit_posts_json_with_bearer_auth(self):
        client = render_executor.KlingAPIClient(
            api_key="fake-key-123",
            base_url="https://api.example.invalid")
        seen = {}

        def fake_urlopen(request, timeout=None):
            seen["url"] = request.full_url
            seen["headers"] = dict(request.header_items())
            seen["body"] = json.loads(request.data.decode("utf-8"))
            return _FakeHTTPResponse(
                {"job_id": "job-123", "status": "processing"})

        with mock.patch("urllib.request.urlopen",
                        side_effect=fake_urlopen):
            result = client.submit(
                {"model": "kling", "shot_id": "SCENE_001_SHOT_001"})
        self.assertEqual(result["job_id"], "job-123")
        self.assertEqual(result["status"], "processing")
        self.assertEqual(
            seen["url"],
            "https://api.example.invalid/v1/videos/generations")
        self.assertEqual(seen["headers"]["Authorization"],
                         "Bearer fake-key-123")
        self.assertEqual(
            seen["body"]["request"]["shot_id"],
            "SCENE_001_SHOT_001")

    def test_submit_http_error_raises_api_error(self):
        client = render_executor.WanAPIClient(
            api_key="fake-key", base_url="https://api.example.invalid")
        error = urllib.error.HTTPError(
            "https://api.example.invalid/v1/videos/generations",
            401, "Unauthorized", {}, None)
        with mock.patch("urllib.request.urlopen",
                        side_effect=error):
            with self.assertRaises(
                    render_executor.VideoModelAPIError) as ctx:
                client.submit({"model": "wan-controlnet",
                               "shot_id": "SCENE_001_SHOT_001"})
        self.assertEqual(ctx.exception.status, 401)

    def test_poll_status_returns_vendor_status(self):
        client = render_executor.KlingAPIClient(
            api_key="fake-key", base_url="https://api.example.invalid")
        with mock.patch(
                "urllib.request.urlopen",
                return_value=_FakeHTTPResponse(
                    {"status": "succeeded"})):
            result = client.poll_status("job-123")
        self.assertEqual(result["job_id"], "job-123")
        self.assertEqual(result["status"], "succeeded")

    def test_submit_without_key_raises_configuration(self):
        client = render_executor.KlingAPIClient(api_key=None,
                                                base_url=None)
        with self.assertRaises(render_executor.ConfigurationError):
            client.submit({"model": "kling", "shot_id": "X"})

class _FakeClient(render_executor.BaseVideoModelClient):
    """Test double: records submissions, pretends to poll."""

    def __init__(self):
        super().__init__(api_key="fake", base_url="https://fake")
        self.submitted = []
        self.polled = []

    def submit(self, request, continuity_reference=None):
        self.submitted.append(
            (request["shot_id"], continuity_reference))
        return {"job_id": f"job-{request['shot_id']}",
                "status": "processing", "response": {}}

    def poll_status(self, job_id):
        self.polled.append(job_id)
        return {"job_id": job_id, "status": "succeeded",
                "response": {}}


class TestLiveExecute(unittest.TestCase):
    def test_live_execute_with_mock_client_submits_in_order(self):
        fake = _FakeClient()
        report = render_executor.execute(
            str(MANIFEST_PATH), "kling", mode="live", client=fake)
        self.assertEqual(report["mode"], "live")
        self.assertEqual(report["overall_status"], "PASS")
        self.assertEqual(
            [s["shot_id"] for s in report["shots"]],
            ["SCENE_001_SHOT_001", "SCENE_001_SHOT_002",
             "SCENE_001_SHOT_003"])
        for shot in report["shots"]:
            self.assertEqual(shot["status"], "submitted")
            self.assertTrue(shot["job_id"].startswith("job-"))
            self.assertEqual(shot["api_status"], "succeeded")
        self.assertEqual(len(fake.submitted), 3)
        # Shot 2 and 3 are submitted with their continuity reference.
        self.assertIsNone(fake.submitted[0][1])
        self.assertEqual(
            fake.submitted[1][1]["from_shot_id"],
            "SCENE_001_SHOT_001")
        self.assertEqual(
            fake.submitted[2][1]["from_shot_id"],
            "SCENE_001_SHOT_002")
        self.assertEqual(len(fake.polled), 3)

    def test_live_without_client_and_without_key_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(
                    render_executor.ConfigurationError):
                render_executor.execute(
                    str(MANIFEST_PATH), "kling", mode="live")

    def test_dry_run_never_needs_a_key_or_client(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            report = render_executor.execute(
                str(MANIFEST_PATH), "wan", mode="dry-run")
        self.assertEqual(report["overall_status"], "PASS")


class TestCli(unittest.TestCase):
    def _run_cli(self, args, env=None):
        cmd = [sys.executable, str(EXECUTOR_PATH)] + args
        return subprocess.run(cmd, capture_output=True, text=True,
                              env=env, timeout=120)

    def test_cli_dry_run_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "render-report.json"
            result = self._run_cli(
                [str(MANIFEST_PATH), "--model", "kling",
                 "--dry-run", "--output", str(out)])
            self.assertEqual(result.returncode, 0, result.stderr)
            report = load_json(out)
            self.assertEqual(report["mode"], "dry-run")
            self.assertEqual(report["total_frames"], 149)
            self.assertEqual(report["overall_status"], "PASS")

    def test_cli_defaults_to_dry_run_without_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "render-report.json"
            env = clear_model_env(dict(os.environ))
            result = self._run_cli(
                [str(MANIFEST_PATH), "--model", "wan",
                 "--output", str(out)], env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(load_json(out)["mode"], "dry-run")

    def test_cli_live_without_key_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "render-report.json"
            env = clear_model_env(dict(os.environ))
            result = self._run_cli(
                [str(MANIFEST_PATH), "--model", "kling", "--live",
                 "--output", str(out)], env=env)
            self.assertEqual(result.returncode, 2)

    def test_cli_unknown_model_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "render-report.json"
            result = self._run_cli(
                [str(MANIFEST_PATH), "--model", "runway",
                 "--output", str(out)])
            self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
