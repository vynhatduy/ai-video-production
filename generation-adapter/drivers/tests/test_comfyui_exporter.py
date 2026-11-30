"""TDD RED: tests for generation-adapter/drivers/comfyui_exporter.py.

The exporter does not exist yet, so loading it must fail with
ModuleNotFoundError. That is the expected RED state.

Contract under test (values pinned from the real
pipeline/output/sequence-manifest.json plus the real
*.wan-request.json / *.render-payload.json of Shot 01-03):

- export_comfyui_bundle(manifest, out) writes:
    README.md, manifest.json, run_comfyui_batch.py,
    workflows/<shot_id>.comfyui.json (one per shot),
    conditioning/<shot_id>_pose_sequence.json (one per shot),
    frames/<shot_id>/ (empty SaveImage target dirs, one per shot).
- Each workflow is a ComfyUI API-format node dict with KSampler,
  CLIPTextEncode positive (= wan-request ``prompt``) and negative
  (= wan-request ``negative_prompt``, i.e. the payload's
  physics_negative_constraints joined verbatim), EmptyLatentImage
  and WanImageToVideo with width/height from read_resolution
  (default 1280x720 -- no resolution exists anywhere in
  blueprint / payload / request / manifest) and
  length/batch_size = frame_count, and SaveImage with
  filename_prefix "frames/<shot_id>/frame_".
- Each pose_sequence.json carries the wan-request frames[] verbatim
  (root / prop_angles_deg / contacts, len == frame_count).
- run_comfyui_batch.py POSTs each workflow to
  http://127.0.0.1:8188/prompt with urllib.request, waits until the
  frames exist, links shot-001/... dirs, then calls
  ``cli.py render-ffmpeg <manifest> --frames-dir <bundle>/frames``.
- Clear errors (ValueError) when a manifest link is missing or a
  wan-request lacks a required key; main() returns 0 ok / 1 business
  error / 2 usage-or-missing-manifest-file.

ComfyUI node types, field names, steps/cfg/seed/scheduler/denoise
and the frames[] -> ControlNet conditioning mapping are ASSUMPTIONS
from the common ComfyUI/Wan setup (grep over the whole repo returns
0 hits for ComfyUI / WanImageToVideo / KSampler / CLIPTextEncode /
SaveImage), NOT verified against a real ComfyUI install. These tests
pin the exporter's own documented contract, not ComfyUI behaviour.
"""

import copy
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[3]
EXPORTER_PATH = REPO / "generation-adapter/drivers/comfyui_exporter.py"
MANIFEST = REPO / "pipeline/output/sequence-manifest.json"
OUTPUT = REPO / "pipeline/output"

SHOTS = {
    "SCENE_001_SHOT_001": {"order": 1, "frames": 43, "duration_sec": 1.8, "fps": 24},
    "SCENE_001_SHOT_002": {"order": 2, "frames": 58, "duration_sec": 2.4, "fps": 24},
    "SCENE_001_SHOT_003": {"order": 3, "frames": 48, "duration_sec": 2.0, "fps": 24},
}


def load_exporter():
    if not EXPORTER_PATH.is_file():
        raise ModuleNotFoundError(
            f"comfyui_exporter.py not found at {EXPORTER_PATH} (TDD RED)"
        )
    spec = importlib.util.spec_from_file_location(
        "comfyui_exporter", EXPORTER_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


exporter = load_exporter()


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_wan(shot_id):
    suffix = shot_id.rsplit("_", 1)[-1].lower()  # SHOT_001 -> 001
    return load_json(OUTPUT / f"shot-{suffix}.wan-request.json")


WANS = {shot_id: load_wan(shot_id) for shot_id in SHOTS}


class ExporterTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = pathlib.Path(self.tmp.name) / "bundle"

    def export_real(self, **kwargs):
        return exporter.export_comfyui_bundle(
            str(MANIFEST), str(self.out), **kwargs
        )

    def workflow(self, shot_id):
        return load_json(
            self.out / "workflows" / f"{shot_id}.comfyui.json"
        )

    def pose_sequence(self, shot_id):
        return load_json(
            self.out / "conditioning" / f"{shot_id}_pose_sequence.json"
        )


class TestBundleStructure(ExporterTestBase):
    def test_real_manifest_exports_expected_layout(self):
        summary = self.export_real()
        self.assertEqual(summary["sequence_id"], "SCENE_001")
        self.assertEqual(summary["resolution"], [1280, 720])
        self.assertEqual(summary["total_frames"], 149)
        self.assertEqual(
            [s["shot_id"] for s in summary["shots"]],
            [
                "SCENE_001_SHOT_001",
                "SCENE_001_SHOT_002",
                "SCENE_001_SHOT_003",
            ],
        )
        self.assertEqual(
            [s["frame_count"] for s in summary["shots"]], [43, 58, 48]
        )
        expected_files = {
            "README.md",
            "manifest.json",
            "run_comfyui_batch.py",
        }
        for shot_id in SHOTS:
            expected_files.add(f"workflows/{shot_id}.comfyui.json")
            expected_files.add(f"conditioning/{shot_id}_pose_sequence.json")
        for rel in expected_files:
            with self.subTest(rel=rel):
                self.assertTrue(
                    (self.out / rel).is_file(), f"missing {rel}"
                )
        for shot_id in SHOTS:
            with self.subTest(shot_id=shot_id):
                self.assertTrue(
                    (self.out / "frames" / shot_id).is_dir()
                )
        self.assertEqual(
            set(summary["files"]), expected_files,
            "summary files must list every bundle file",
        )

    def test_summary_flags_reference_image_missing_and_assumptions(self):
        summary = self.export_real()
        for shot in summary["shots"]:
            with self.subTest(shot=shot["shot_id"]):
                self.assertEqual(
                    shot["reference_image_status"], "missing"
                )
                self.assertTrue(
                    shot["reference_image"].endswith("_reference.png")
                )
        self.assertTrue(
            any("reference" in w.lower() for w in summary["warnings"]),
            "warnings must flag the missing reference image",
        )
        self.assertTrue(summary["assumptions"], "assumptions must not be empty")
        joined = " ".join(summary["assumptions"]).lower()
        self.assertIn("comfyui", joined)
        self.assertIn("chua kiem chung", joined)

    def test_second_export_without_overwrite_fails(self):
        self.export_real()
        with self.assertRaises(FileExistsError):
            self.export_real()
        summary = self.export_real(overwrite=True)
        self.assertEqual(summary["total_frames"], 149)


class TestWorkflowNodes(ExporterTestBase):
    def setUp(self):
        super().setUp()
        self.summary = self.export_real()

    def _nodes_by_type(self, workflow):
        found = {}
        for node_id, node in workflow.items():
            found.setdefault(node["class_type"], []).append((node_id, node))
        return found

    def test_required_node_types_present(self):
        for shot_id in SHOTS:
            with self.subTest(shot=shot_id):
                by_type = self._nodes_by_type(self.workflow(shot_id))
                for class_type in (
                    "UNETLoader", "CLIPLoader", "VAELoader", "LoadImage",
                    "CLIPTextEncode", "EmptyLatentImage", "WanImageToVideo",
                    "KSampler", "VAEDecode", "SaveImage",
                ):
                    self.assertIn(class_type, by_type, class_type)
                self.assertEqual(len(by_type["CLIPTextEncode"]), 2)

    def test_clip_text_encode_uses_wan_prompt_and_negative(self):
        for shot_id in SHOTS:
            with self.subTest(shot=shot_id):
                by_type = self._nodes_by_type(self.workflow(shot_id))
                texts = sorted(
                    node["inputs"]["text"]
                    for _, node in by_type["CLIPTextEncode"]
                )
                expected = sorted([
                    WANS[shot_id]["prompt"],
                    WANS[shot_id]["negative_prompt"],
                ])
                self.assertEqual(texts, expected)

    def test_latent_and_wan_nodes_carry_resolution_and_frame_count(self):
        for shot_id, expected in SHOTS.items():
            with self.subTest(shot=shot_id):
                by_type = self._nodes_by_type(self.workflow(shot_id))
                latent = by_type["EmptyLatentImage"][0][1]["inputs"]
                self.assertEqual(latent["width"], 1280)
                self.assertEqual(latent["height"], 720)
                self.assertEqual(latent["batch_size"], expected["frames"])
                wan = by_type["WanImageToVideo"][0][1]["inputs"]
                self.assertEqual(wan["width"], 1280)
                self.assertEqual(wan["height"], 720)
                self.assertEqual(wan["length"], expected["frames"])
                self.assertEqual(wan["batch_size"], expected["frames"])

    def test_ksampler_defaults_and_save_image_prefix(self):
        for shot_id in SHOTS:
            with self.subTest(shot=shot_id):
                by_type = self._nodes_by_type(self.workflow(shot_id))
                sampler = by_type["KSampler"][0][1]["inputs"]
                self.assertEqual(sampler["seed"], 0)
                self.assertEqual(sampler["steps"], 20)
                self.assertEqual(sampler["cfg"], 5.0)
                self.assertEqual(sampler["sampler_name"], "euler")
                self.assertEqual(sampler["scheduler"], "simple")
                self.assertEqual(sampler["denoise"], 1.0)
                save = by_type["SaveImage"][0][1]["inputs"]
                self.assertEqual(
                    save["filename_prefix"], f"frames/{shot_id}/frame_"
                )

    def test_node_links_form_one_chain(self):
        for shot_id in SHOTS:
            with self.subTest(shot=shot_id):
                workflow = self.workflow(shot_id)
                by_type = self._nodes_by_type(workflow)
                wan_id = by_type["WanImageToVideo"][0][0]
                sampler = by_type["KSampler"][0][1]["inputs"]
                self.assertEqual(sampler["positive"], [wan_id, 0])
                self.assertEqual(sampler["negative"], [wan_id, 1])
                latent_id = by_type["EmptyLatentImage"][0][0]
                self.assertEqual(sampler["latent_image"], [latent_id, 0])
                sampler_id = by_type["KSampler"][0][0]
                decode = by_type["VAEDecode"][0][1]["inputs"]
                self.assertEqual(decode["samples"], [sampler_id, 0])
                decode_id = by_type["VAEDecode"][0][0]
                save = by_type["SaveImage"][0][1]["inputs"]
                self.assertEqual(save["images"], [decode_id, 0])


class TestConditioning(ExporterTestBase):
    def setUp(self):
        super().setUp()
        self.summary = self.export_real()

    def test_pose_sequence_matches_wan_frames_verbatim(self):
        for shot_id, expected in SHOTS.items():
            with self.subTest(shot=shot_id):
                pose = self.pose_sequence(shot_id)
                wan = WANS[shot_id]
                self.assertEqual(pose["shot_id"], shot_id)
                self.assertEqual(pose["frame_count"], expected["frames"])
                self.assertEqual(pose["fps"], 24)
                self.assertEqual(pose["width"], 1280)
                self.assertEqual(pose["height"], 720)
                self.assertEqual(len(pose["frames"]), expected["frames"])
                self.assertEqual(pose["frames"], wan["frames"])
                self.assertEqual(pose["frames"][0]["timestamp_sec"], 0.0)
                last = pose["frames"][-1]
                self.assertEqual(last["frame_index"], expected["frames"] - 1)
                self.assertAlmostEqual(
                    last["timestamp_sec"],
                    (expected["frames"] - 1) / 24,
                    places=5,  # wan-request rounds timestamps to 6 decimals
                )
                for frame in pose["frames"]:
                    self.assertIn("root", frame)
                    self.assertIn("prop_angles_deg", frame)
                    self.assertIn("contacts", frame)
                    self.assertIn("position", frame["root"])

    def test_pose_sequence_notes_unverified_controlnet_mapping(self):
        pose = self.pose_sequence("SCENE_001_SHOT_002")
        self.assertIn("controlnet_mapping_assumption", pose)
        self.assertIn(
            "chua kiem chung",
            pose["controlnet_mapping_assumption"].lower(),
        )


class TestBatchScript(ExporterTestBase):
    def setUp(self):
        super().setUp()
        self.summary = self.export_real()
        self.script = self.out / "run_comfyui_batch.py"
        self.script_text = self.script.read_text(encoding="utf-8")

    def test_script_content_names_comfyui_and_render_ffmpeg(self):
        for needle in (
            "http://127.0.0.1:8188/prompt",
            "urllib.request",
            "render-ffmpeg",
            "--frames-dir",
            "history",
            "shot-",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.script_text)

    def test_script_mocked_run_posts_polls_links_and_renders(self):
        bundle = self.out
        comfy_out = pathlib.Path(self.tmp.name) / "comfyui-output"
        for shot_id, expected in SHOTS.items():
            shot_dir = comfy_out / "frames" / shot_id
            shot_dir.mkdir(parents=True)
            for k in range(1, expected["frames"] + 1):
                (shot_dir / f"frame_{k:05d}_.png").write_bytes(b"x")

        posted = []

        class FakeResponse:
            def __init__(self, payload):
                self._body = json.dumps(payload).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return self._body

        def fake_urlopen(request, timeout=None):
            url = request.full_url if hasattr(request, "full_url") else request
            if url.endswith("/prompt"):
                posted.append(json.loads(request.data.decode("utf-8")))
                return FakeResponse({"prompt_id": "test-prompt-1"})
            if "/history/" in url:
                return FakeResponse({
                    "test-prompt-1": {
                        "outputs": {"11": {"images": [{"filename": "frame_00001_.png"}]}}
                    }
                })
            raise AssertionError(f"unexpected urlopen: {url}")

        spec = importlib.util.spec_from_file_location(
            "run_comfyui_batch", self.script
        )
        batch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(batch)
        calls = []
        fake_run = mock.Mock(
            return_value=subprocess.CompletedProcess(args=[], returncode=0)
        )
        with mock.patch.object(batch.urllib.request, "urlopen", fake_urlopen), \
                mock.patch.object(batch.subprocess, "run", fake_run), \
                mock.patch("time.sleep", lambda *_: None):
            rc = batch.main([
                "--bundle-dir", str(bundle),
                "--manifest", str(MANIFEST),
                "--cli", str(REPO / "cli.py"),
                "--comfyui-output-dir", str(comfy_out),
            ])
        self.assertEqual(rc, 0)
        self.assertEqual(len(posted), 3, "one /prompt POST per shot")
        for body in posted:
            nodes = body["prompt"]
            types = {n["class_type"] for n in nodes.values()}
            self.assertIn("KSampler", types)
            self.assertIn("SaveImage", types)
        for shot_id, expected in SHOTS.items():
            with self.subTest(shot=shot_id):
                link = bundle / "frames" / f"shot-{expected['order']:03d}"
                self.assertTrue(link.is_dir(), f"missing link {link}")
                self.assertEqual(
                    link.resolve(),
                    (comfy_out / "frames" / shot_id).resolve(),
                )
        self.assertEqual(fake_run.call_count, 1)
        cmd = fake_run.call_args.args[0]
        self.assertIn("render-ffmpeg", cmd)
        self.assertIn(str(MANIFEST), cmd)
        self.assertIn("--frames-dir", cmd)
        self.assertIn(str(bundle / "frames"), cmd)

    def test_script_reports_unreachable_comfyui(self):
        spec = importlib.util.spec_from_file_location(
            "run_comfyui_batch", self.script
        )
        batch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(batch)
        import urllib.error

        def refuse(*_args, **_kwargs):
            raise urllib.error.URLError("connection refused")

        with mock.patch.object(batch.urllib.request, "urlopen", refuse):
            rc = batch.main([
                "--bundle-dir", str(self.out),
                "--manifest", str(MANIFEST),
                "--cli", str(REPO / "cli.py"),
            ])
        self.assertEqual(rc, 1)


class TestErrors(ExporterTestBase):
    def _manifest_with(self, mutate):
        manifest = load_json(MANIFEST)
        mutate(manifest)
        path = pathlib.Path(self.tmp.name) / "bad-manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return str(path)

    def test_missing_linked_wan_request_is_value_error(self):
        path = self._manifest_with(
            lambda m: m["shots"][0]["request_paths"].__setitem__(
                "wan", "/srv/mcp-muse/ai-video-production/pipeline/output/khong-co-wan.json"
            )
        )
        with self.assertRaises(ValueError) as ctx:
            exporter.export_comfyui_bundle(path, str(self.out))
        self.assertIn("SCENE_001_SHOT_001", str(ctx.exception))
        self.assertIn("wan", str(ctx.exception).lower())

    def test_missing_linked_render_payload_is_value_error(self):
        path = self._manifest_with(
            lambda m: m["shots"][1].__setitem__(
                "render_payload_path",
                "/srv/mcp-muse/ai-video-production/pipeline/output/khong-co-payload.json",
            )
        )
        with self.assertRaises(ValueError) as ctx:
            exporter.export_comfyui_bundle(path, str(self.out))
        self.assertIn("SCENE_001_SHOT_002", str(ctx.exception))

    def test_wan_request_missing_key_is_value_error(self):
        wan = copy.deepcopy(WANS["SCENE_001_SHOT_002"])
        del wan["frames"]
        wan_path = pathlib.Path(self.tmp.name) / "shot-002.wan-request.json"
        wan_path.write_text(json.dumps(wan), encoding="utf-8")
        path = self._manifest_with(
            lambda m: m["shots"][1]["request_paths"].__setitem__(
                "wan", str(wan_path)
            )
        )
        with self.assertRaises(ValueError) as ctx:
            exporter.export_comfyui_bundle(path, str(self.out))
        self.assertIn("frames", str(ctx.exception))

    def test_wan_request_frame_count_mismatch_is_value_error(self):
        wan = copy.deepcopy(WANS["SCENE_001_SHOT_001"])
        wan["frames"] = wan["frames"][:-1]
        wan_path = pathlib.Path(self.tmp.name) / "shot-001.wan-request.json"
        wan_path.write_text(json.dumps(wan), encoding="utf-8")
        path = self._manifest_with(
            lambda m: m["shots"][0]["request_paths"].__setitem__(
                "wan", str(wan_path)
            )
        )
        with self.assertRaises(ValueError):
            exporter.export_comfyui_bundle(path, str(self.out))

    def test_manifest_without_shots_is_value_error(self):
        path = pathlib.Path(self.tmp.name) / "empty.json"
        path.write_text(json.dumps({"sequence_id": "SCENE_001"}), encoding="utf-8")
        with self.assertRaises(ValueError):
            exporter.export_comfyui_bundle(str(path), str(self.out))

    def test_main_exit_codes(self):
        self.assertEqual(
            exporter.main([str(pathlib.Path(self.tmp.name) / "khong-co.json"),
                           "-o", str(self.out)]),
            2,
            "missing manifest file is usage error (exit 2)",
        )
        bad = self._manifest_with(
            lambda m: m["shots"][0]["request_paths"].__setitem__(
                "wan", "/srv/mcp-muse/ai-video-production/pipeline/output/khong-co-wan.json"
            )
        )
        self.assertEqual(
            exporter.main([bad, "-o", str(self.out)]), 1,
            "missing linked file is a business error (exit 1)",
        )
        self.assertEqual(
            exporter.main([str(MANIFEST), "-o", str(self.out)]), 0
        )


class TestResolution(ExporterTestBase):
    def _manifest_with_resolution(self, resolution, where="shot"):
        manifest = load_json(MANIFEST)
        if where == "shot":
            manifest["shots"][0]["resolution"] = resolution
        elif where == "manifest":
            manifest["resolution"] = resolution
        path = pathlib.Path(self.tmp.name) / "res-manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return str(path)

    def test_shot_resolution_string_overrides_default(self):
        path = self._manifest_with_resolution("1920x1080")
        out2 = pathlib.Path(self.tmp.name) / "bundle2"
        summary = exporter.export_comfyui_bundle(path, str(out2))
        self.assertEqual(summary["shots"][0]["resolution"], [1920, 1080])
        workflow = load_json(
            out2 / "workflows" / "SCENE_001_SHOT_001.comfyui.json"
        )
        latent = [
            n for n in workflow.values()
            if n["class_type"] == "EmptyLatentImage"
        ][0]["inputs"]
        self.assertEqual((latent["width"], latent["height"]), (1920, 1080))

    def test_manifest_resolution_dict_form(self):
        path = self._manifest_with_resolution(
            {"width": 640, "height": 360}, where="manifest"
        )
        out2 = pathlib.Path(self.tmp.name) / "bundle3"
        summary = exporter.export_comfyui_bundle(path, str(out2))
        self.assertEqual(summary["resolution"], [640, 360])

    def test_read_resolution_fallback_matches_timeline_logic(self):
        self.assertEqual(
            exporter._read_resolution_fallback({}, {}, {}), (1280, 720)
        )
        self.assertEqual(
            exporter._read_resolution_fallback(
                {}, {"resolution": [960, 540]}, {}
            ),
            (960, 540),
        )
        self.assertEqual(
            exporter._read_resolution_fallback(
                {"resolution": "800x600"}, {}, {}
            ),
            (800, 600),
        )


if __name__ == "__main__":
    unittest.main()
