"""TDD tests for v3.8.0 per-shot cloud failover & Budget Guard integration."""

import importlib.util
import json
import os
import pathlib
import shutil
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]
EXECUTOR_PATH = REPO / "pipeline" / "render_executor.py"
CHECKPOINT_PATH = REPO / "pipeline" / "render_checkpoint.py"
CLOUD_CLIENTS_PATH = REPO / "generation-adapter" / "drivers" / "cloud_clients.py"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stage_two_shot_manifest(tmp, continuity_type="continuous"):
    src_dir = REPO / "pipeline" / "output"
    dst = pathlib.Path(tmp) / "output"
    dst.mkdir()
    manifest = json.loads((src_dir / "sequence-manifest.json").read_text(encoding="utf-8"))
    manifest["shots"] = manifest["shots"][:2]
    manifest["transitions"] = manifest["transitions"][:1]
    manifest["shot_count"] = 2

    for shot in manifest["shots"]:
        src = REPO / shot["render_payload_path"]
        shutil.copy2(src, dst / src.name)
        shot["render_payload_path"] = str(dst / src.name)
        for model, path in shot["request_paths"].items():
            src = REPO / path
            shutil.copy2(src, dst / src.name)
            shot["request_paths"][model] = str(dst / src.name)

    tr = manifest["transitions"][0]
    src_h = REPO / tr["handoff_path"]
    h_data = json.loads(src_h.read_text(encoding="utf-8"))
    h_data["continuity_type"] = continuity_type
    dst_h = dst / src_h.name
    dst_h.write_text(json.dumps(h_data, indent=2), encoding="utf-8")
    tr["handoff_path"] = str(dst_h)

    state = {
        "sequence_id": manifest.get("sequence_id", "SCENE_001"),
        "tracks": {
            "shots": [{"shot_id": s["shot_id"], "order": s["order"]} for s in manifest["shots"]],
            "handoffs": [
                {
                    "source_shot_id": tr["source_shot_id"],
                    "target_shot_id": tr["target_shot_id"],
                    "continuity_type": continuity_type,
                    "handoff_path": str(dst_h),
                }
            ],
            "audio_timeline": [],
        },
    }
    (dst / "sequence-state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")

    mpath = dst / "sequence-manifest.json"
    mpath.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return mpath, dst


class _PrimaryClientWith503OnShot2:
    def __init__(self, error_cls):
        self.error_cls = error_cls
        self.submitted = []

    def submit_task(self, payload_dict, api_key):
        shot_id = payload_dict.get("shot_id", "unknown")
        self.submitted.append(shot_id)
        if shot_id.endswith("002"):
            raise self.error_cls("Kling API error HTTP 503: Service Unavailable", status_code=503)
        return f"kling_task_{shot_id}"

    def poll_task_status(self, task_id, api_key):
        return {
            "task_id": task_id,
            "status": "completed",
            "progress": 100,
            "video_url": f"https://cdn.kling.example/{task_id}.mp4",
            "error": None,
        }

    def download_video(self, video_url, output_path):
        out = pathlib.Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x00\x00\x00\x18ftypmp42kling")
        return out


class _FallbackWanClient:
    def __init__(self):
        self.submitted_payloads = {}

    def submit_task(self, payload_dict, api_key):
        shot_id = payload_dict.get("shot_id", "unknown")
        self.submitted_payloads[shot_id] = dict(payload_dict)
        return f"wan_task_{shot_id}"

    def poll_task_status(self, task_id, api_key):
        return {
            "task_id": task_id,
            "status": "completed",
            "progress": 100,
            "video_url": f"https://cdn.wan.example/{task_id}.mp4",
            "error": None,
        }

    def download_video(self, video_url, output_path):
        out = pathlib.Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x00\x00\x00\x18ftypmp42wan")
        return out


class _FakeVisionQA:
    def __init__(self, fail_on_substring=None):
        self.fail_on_substring = fail_on_substring

    def evaluate(self, video_path, physics_negative_constraints=None, visual_prompt="", shot_id=""):
        data = pathlib.Path(video_path).read_bytes()
        if self.fail_on_substring and self.fail_on_substring in data:
            return {"status": "FAIL", "reason": "motion artifact", "confidence": 0.4}
        return {"status": "PASS", "reason": "looks good", "confidence": 0.95}


def _fake_extract_last_frame(video_path, output_image_path):
    p = pathlib.Path(output_image_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"PNG_FAKE_LAST_FRAME")
    return {
        "image_path": str(p),
        "sha256": "deadbeef" * 8,
        "source_video": str(video_path),
    }


class TestCloudFailover(unittest.TestCase):
    def setUp(self):
        self.ex = load_module("render_executor", EXECUTOR_PATH)
        self.cp = load_module("render_checkpoint", CHECKPOINT_PATH)
        self.cc = load_module("cloud_clients", CLOUD_CLIENTS_PATH)

    def test_checkpoint_record_shot_saves_fallback_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            cp_file = pathlib.Path(tmp) / "render-checkpoint.json"
            mgr = self.cp.CheckpointManager(cp_file)
            entry = mgr.record_shot(
                shot_id="SCENE_001_SHOT_002",
                status="COMPLETED",
                payload_hash="abc123",
                spent_usd=0.45,
                engine_used="cloud_wan",
                fallback_triggered=True,
            )
            self.assertEqual(entry["engine_used"], "cloud_wan")
            self.assertTrue(entry["fallback_triggered"])
            loaded = json.loads(cp_file.read_text(encoding="utf-8"))
            self.assertEqual(loaded["shots"]["SCENE_001_SHOT_002"]["engine_used"], "cloud_wan")
            self.assertTrue(loaded["shots"]["SCENE_001_SHOT_002"]["fallback_triggered"])

    def test_continuous_shot_503_failover_kling_to_wan_preserves_init_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_two_shot_manifest(tmp, continuity_type="continuous")
            out_dir = pathlib.Path(tmp) / "video"
            primary = _PrimaryClientWith503OnShot2(self.cc.CloudAPIError)
            fallback = _FallbackWanClient()
            qa = _FakeVisionQA()

            with mock.patch.dict(
                os.environ, {"KLING_API_KEY": "k-key", "WAN_API_KEY": "w-key"}
            ):
                vb = self.ex._load_visual_bridge()
                with mock.patch.object(vb, "extract_last_frame", side_effect=_fake_extract_last_frame), \
                     mock.patch.object(self.ex, "_load_visual_bridge", return_value=vb):
                    report = self.ex.execute_cloud_render(
                        mpath,
                        engine="cloud_kling",
                        output_dir=out_dir,
                        client=primary,
                        fallback_engine="cloud_wan",
                        fallback_client=fallback,
                        vision_evaluator=qa,
                        poll_interval=0.0,
                        max_retries=0,
                    )

            self.assertEqual(report["overall_status"], "PASS")
            shot1, shot2 = report["shots"]
            self.assertEqual(shot1["engine_used"], "cloud_kling")
            self.assertFalse(shot1["fallback_triggered"])

            self.assertEqual(shot2["engine_used"], "cloud_wan")
            self.assertTrue(shot2["fallback_triggered"])
            self.assertIn("503", shot2["fallback_reason"])
            self.assertTrue(shot2["visual_handoff_applied"])
            self.assertTrue(shot2["init_image_path"])

            wan_payload = fallback.submitted_payloads[shot2["shot_id"]]
            self.assertEqual(wan_payload.get("init_image"), shot2["init_image_path"])
            self.assertEqual(wan_payload.get("image"), shot2["init_image_path"])

            # Verify checkpoint also records engine_used & fallback_triggered
            cp_data = json.loads((out_dir / "render-checkpoint.json").read_text(encoding="utf-8"))
            self.assertEqual(cp_data["shots"][shot2["shot_id"]]["engine_used"], "cloud_wan")
            self.assertTrue(cp_data["shots"][shot2["shot_id"]]["fallback_triggered"])

    def test_vision_qa_fail_triggers_fallback_to_wan(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_two_shot_manifest(tmp, continuity_type="cut")
            out_dir = pathlib.Path(tmp) / "video"
            primary = _PrimaryClientWith503OnShot2(self.cc.CloudAPIError)
            # Make shot2 NOT raise 503 on primary so Vision QA evaluates kling output and FAILs
            primary.submit_task = lambda payload, key: f"kling_task_{payload['shot_id']}"
            fallback = _FallbackWanClient()
            qa = _FakeVisionQA(fail_on_substring=b"kling")

            with mock.patch.dict(
                os.environ, {"KLING_API_KEY": "k-key", "WAN_API_KEY": "w-key"}
            ):
                report = self.ex.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    client=primary,
                    fallback_engine="cloud_wan",
                    fallback_client=fallback,
                    vision_evaluator=qa,
                    poll_interval=0.0,
                    max_retries=0,
                )

            self.assertEqual(report["overall_status"], "PASS")
            for shot in report["shots"]:
                self.assertEqual(shot["engine_used"], "cloud_wan")
                self.assertTrue(shot["fallback_triggered"])
                self.assertEqual(shot["qa_status"], "PASS")
                self.assertIn("Vision QA", shot["fallback_reason"])

    def test_execute_cloud_render_cloud_openai_single_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_two_shot_manifest(tmp, continuity_type="cut")
            out_dir = pathlib.Path(tmp) / "video_sora"

            class _FakeSoraClient:
                def __init__(self):
                    self.submitted = []

                def submit_task(self, payload, api_key):
                    self.submitted.append((payload, api_key))
                    return f"sora_{len(self.submitted)}"

                def poll_task_status(self, task_id, api_key):
                    return {
                        "task_id": task_id,
                        "status": "completed",
                        "progress": 100,
                        "video_url": f"https://api.openai.com/v1/videos/{task_id}/content",
                        "error": None,
                    }

                def download_video(self, video_url, output_path):
                    p = pathlib.Path(output_path)
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(b"sora_mp4_data")
                    return p

            sora_client = _FakeSoraClient()
            qa = _FakeVisionQA()
            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-unified-test"}, clear=True):
                report = self.ex.execute_cloud_render(
                    mpath,
                    engine="cloud_openai",
                    output_dir=out_dir,
                    client=sora_client,
                    vision_evaluator=qa,
                    poll_interval=0.0,
                    max_retries=0,
                )
            self.assertEqual(report["overall_status"], "PASS")
            self.assertEqual(len(sora_client.submitted), 2)
            for payload, key in sora_client.submitted:
                self.assertEqual(key, "sk-unified-test")
                self.assertEqual(payload["model"], "sora-2")
            for shot in report["shots"]:
                self.assertEqual(shot["engine_used"], "cloud_openai")
                self.assertEqual(shot["qa_status"], "PASS")

    def test_budget_guard_blocks_fallback_when_insufficient(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_two_shot_manifest(tmp, continuity_type="cut")
            # Keep only 1 shot so budget math is exact
            m = json.loads(mpath.read_text(encoding="utf-8"))
            m["shots"] = m["shots"][:1]
            m["transitions"] = []
            m["shot_count"] = 1
            dur = float(m["shots"][0]["duration_sec"])
            mpath.write_text(json.dumps(m, indent=2), encoding="utf-8")

            out_dir = pathlib.Path(tmp) / "video"
            primary = _PrimaryClientWith503OnShot2(self.cc.CloudAPIError)
            # Force primary shot 1 to fail with 503
            primary.submit_task = mock.MagicMock(
                side_effect=self.cc.CloudAPIError("HTTP 503", status_code=503)
            )
            fallback = _FallbackWanClient()
            fallback.submit_task = mock.MagicMock(return_value="wan_task")

            # Kling cost = dur * 0.14; set max_budget_usd = dur * 0.14 + 0.001 (enough for kling, NOT enough for wan)
            tight_budget = round(dur * 0.14 + 0.001, 4)

            with mock.patch.dict(
                os.environ, {"KLING_API_KEY": "k-key", "WAN_API_KEY": "w-key"}
            ):
                report = self.ex.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    client=primary,
                    fallback_engine="cloud_wan",
                    fallback_client=fallback,
                    vision_evaluator=None,
                    poll_interval=0.0,
                    max_retries=0,
                    max_budget_usd=tight_budget,
                )

            self.assertEqual(report["overall_status"], "BUDGET_EXCEEDED")
            self.assertEqual(report["shots"][0]["status"], "BUDGET_EXCEEDED")
            fallback.submit_task.assert_not_called()

    def test_cli_render_and_run_accept_fallback_engine(self):
        cli_mod = load_module("cli_mod", REPO / "cli.py")
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_two_shot_manifest(tmp, continuity_type="cut")
            out_rep = pathlib.Path(tmp) / "report.json"
            with mock.patch("pipeline.render_executor.execute", create=True) as mock_exec:
                mock_exec.return_value = {"overall_status": "PASS", "shots": []}
                with mock.patch.object(cli_mod, "_load") as mock_load:
                    fake_ex = mock.MagicMock()
                    fake_ex.ConfigurationError = RuntimeError
                    fake_ex.RenderError = RuntimeError
                    fake_ex.execute.return_value = {"overall_status": "PASS", "shots": []}
                    mock_load.return_value = fake_ex
                    rc = cli_mod.main(
                        [
                            "render",
                            str(mpath),
                            "--model",
                            "kling",
                            "--fallback-engine",
                            "cloud_wan",
                            "--output",
                            str(out_rep),
                        ]
                    )
                self.assertEqual(rc, 0)
                _, kwargs = fake_ex.execute.call_args
                self.assertEqual(kwargs.get("fallback_engine"), "cloud_wan")

        # Verify `run` subcommand parser also accepts --fallback-engine
        parser = cli_mod.build_parser()
        ns = parser.parse_args(["run", "dummy.script.json", "--fallback-engine", "cloud_kling"])
        self.assertEqual(ns.fallback_engine, "cloud_kling")
        ns_def = parser.parse_args(["run", "dummy.script.json"])
        self.assertEqual(ns_def.fallback_engine, "none")


if __name__ == "__main__":
    unittest.main()
