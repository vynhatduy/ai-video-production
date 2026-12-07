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
        for shot_id, expected in SHOTS.items():
            expected_files.add(f"workflows/{shot_id}.comfyui.json")
            expected_files.add(f"conditioning/{shot_id}_pose_sequence.json")
            expected_files.add(
                f"conditioning/{shot_id}/{shot_id}_reference.png"
            )
            for k in range(expected["frames"]):
                expected_files.add(
                    f"conditioning/{shot_id}/cond_{k:04d}.png"
                )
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

    def test_summary_flags_reference_image_ready_and_assumptions(self):
        # Phase 4: reference image that duoc sinh boi conditioning
        # renderer, khong con "missing" nhu Phase 3.
        summary = self.export_real()
        for shot in summary["shots"]:
            with self.subTest(shot=shot["shot_id"]):
                self.assertEqual(
                    shot["reference_image_status"], "ready"
                )
                self.assertTrue(
                    shot["reference_image"].endswith("_reference.png")
                )
                self.assertTrue(
                    (self.out / shot["reference_image"]).is_file(),
                    "reference image that phai ton tai trong bundle",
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
            if url.endswith("/system_stats"):
                # Phase 4: batch main() chay preflight truoc khi POST.
                return FakeResponse({"system": {"os": "posix"}})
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


# Phase 4 tests appended below (guard moved to end of file).
# ================================================================ Phase 4 (Buoc 2+3)
# ComfyUI Profile + tich hop Conditioning Renderer + Pre-flight Check.
#
# Ghi chu ve seed_mode (khoa trong test):
# - "fixed": moi shot dung seed_base (mac dinh 0). "Fixed theo
#   character_id" la cung hanh vi vi moi shot cung 1 character_id
#   nen cung seed; muon seed khac nhau theo shot thi dung incremental.
# - "incremental": seed = seed_base + index (index 0-based theo thu tu
#   shot trong manifest, KHONG phai truong "order" 1-based cua manifest).
# Thu tu uu tien: explicit kwarg > profile > default (xem test_explicit_*).
# Wiring ControlNet la GIA DINH chua kiem chung tren ComfyUI that
# (xem docstring cua comfyui_exporter.build_workflow).

import struct
import urllib.error
import zlib

PROFILE_PATH = REPO / "generation-adapter/comfyui_profile.py"
DEFAULT_PROFILE_JSON = REPO / "generation-adapter/examples/default.comfyui-profile.json"


def load_profile_module():
    if not PROFILE_PATH.is_file():
        raise ModuleNotFoundError(
            f"comfyui_profile.py not found at {PROFILE_PATH} (TDD RED)"
        )
    spec = importlib.util.spec_from_file_location(
        "comfyui_profile", PROFILE_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _png_bytes(width=16, height=16, rgb=(200, 30, 30)):
    """PNG hop le toi thieu bang stdlib (khong can PIL)."""

    def chunk(typ, data):
        block = typ + data
        return (
            struct.pack(">I", len(data))
            + block
            + struct.pack(">I", zlib.crc32(block) & 0xFFFFFFFF)
        )

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = chunk(
        b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    )
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return sig + ihdr + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


# Stub renderer dung dung hop dong API that:
# render_conditioning(payload_path, wan_path, output_dir,
#                     resolution=(1280, 720)) -> dict
# Chi dung cho test; renderer that do worker song song viet.
STUB_RENDERER_TEXT = '''"""Stub conditioning renderer cho test (dung hop dong API that)."""

import json
import struct
import zlib
from pathlib import Path


def _png_bytes(width=16, height=16, rgb=(200, 30, 30)):
    def chunk(typ, data):
        block = typ + data
        return (
            struct.pack(">I", len(data))
            + block
            + struct.pack(">I", zlib.crc32(block) & 0xFFFFFFFF)
        )

    sig = b"\\x89PNG\\r\\n\\x1a\\n"
    ihdr = chunk(
        b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    )
    raw = b"".join(b"\\x00" + bytes(rgb) * width for _ in range(height))
    return sig + ihdr + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def render_conditioning(payload_path, wan_path, output_dir,
                        resolution=(1280, 720)):
    wan = json.loads(Path(wan_path).read_text(encoding="utf-8"))
    shot_id = wan["shot_id"]
    count = wan["frame_count"]
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    ref = out / f"{shot_id}_reference.png"
    ref.write_bytes(_png_bytes())
    conds = []
    for i in range(count):
        path = out / f"cond_{i:04d}.png"
        path.write_bytes(_png_bytes(rgb=(30, 120, 200)))
        conds.append(str(path.resolve()))
    return {
        "shot_id": shot_id,
        "reference_png": str(ref.resolve()),
        "cond_frames": conds,
        "frame_count": count,
        "resolution": list(resolution),
    }
'''


class StubRendererMixin:
    """Patch exporter sang stub renderer trong tmp (khong dung file that)."""

    def _install_stub_renderer(self):
        stub_path = pathlib.Path(self.tmp.name) / "conditioning_renderer.py"
        stub_path.write_text(STUB_RENDERER_TEXT, encoding="utf-8")
        self._orig_renderer_path = exporter.CONDITIONING_RENDERER_PATH
        self._orig_renderer_mod = exporter._CONDITIONING_MODULE
        exporter.CONDITIONING_RENDERER_PATH = stub_path
        exporter._CONDITIONING_MODULE = "unloaded"
        self.addCleanup(self._restore_renderer)

    def _restore_renderer(self):
        exporter.CONDITIONING_RENDERER_PATH = self._orig_renderer_path
        exporter._CONDITIONING_MODULE = self._orig_renderer_mod


class TestComfyUIProfile(unittest.TestCase):
    def setUp(self):
        self.profile_mod = load_profile_module()

    def test_default_profile_matches_phase3_values(self):
        default = self.profile_mod.DEFAULT_PROFILE
        self.assertEqual(
            default["resolution"], {"width": 1280, "height": 720}
        )
        self.assertEqual(
            default["models"],
            {
                "unet_name": "wan2.1_i2v_720p_14B_fp8_e4m3fn.safetensors",
                "clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
                "vae_name": "wan_2.1_vae.safetensors",
                "controlnet_name": None,
            },
        )
        self.assertEqual(
            default["sampler"],
            {
                "steps": 20,
                "cfg": 5.0,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 1.0,
                "seed_mode": "fixed",
                "seed_base": 0,
            },
        )
        self.assertFalse(default["enable_controlnet"])
        self.assertEqual(default["controlnet_batch_mode"], "directory")

    def test_default_profile_json_matches_default_profile(self):
        loaded = self.profile_mod.load_profile(DEFAULT_PROFILE_JSON)
        self.assertEqual(loaded, self.profile_mod.DEFAULT_PROFILE)

    def test_load_profile_none_returns_default_copy(self):
        loaded = self.profile_mod.load_profile(None)
        self.assertEqual(loaded, self.profile_mod.DEFAULT_PROFILE)
        loaded["sampler"]["steps"] = 99
        self.assertEqual(self.profile_mod.DEFAULT_PROFILE["sampler"]["steps"], 20)

    def test_validate_fills_defaults(self):
        validated = self.profile_mod.validate_profile(
            {"models": {"unet_name": "a", "clip_name": "b", "vae_name": "c"}}
        )
        self.assertEqual(validated["resolution"], {"width": 1280, "height": 720})
        self.assertEqual(validated["sampler"]["steps"], 20)
        self.assertIsNone(validated["models"]["controlnet_name"])
        self.assertFalse(validated["enable_controlnet"])
        self.assertEqual(validated["controlnet_batch_mode"], "directory")

    def test_controlnet_batch_mode_validation(self):
        for mode in ("directory", "single"):
            validated = self.profile_mod.validate_profile(
                {"controlnet_batch_mode": mode}
            )
            self.assertEqual(validated["controlnet_batch_mode"], mode)
        with self.assertRaises(ValueError):
            self.profile_mod.validate_profile(
                {"controlnet_batch_mode": "invalid_mode"}
            )

    def test_odd_resolution_is_value_error(self):
        for resolution in (
            {"width": 1281, "height": 720},
            {"width": 1280, "height": 721},
            {"width": 0, "height": 720},
            {"width": "1280", "height": 720},
        ):
            with self.subTest(resolution=resolution):
                with self.assertRaises(ValueError):
                    self.profile_mod.validate_profile(
                        {"resolution": resolution}
                    )

    def test_missing_required_model_key_is_value_error(self):
        with self.assertRaises(ValueError):
            self.profile_mod.validate_profile(
                {"models": {"unet_name": "a", "clip_name": "b"}}
            )

    def test_controlnet_without_name_is_value_error(self):
        with self.assertRaises(ValueError):
            self.profile_mod.validate_profile({"enable_controlnet": True})
        with self.assertRaises(ValueError):
            self.profile_mod.validate_profile(
                {
                    "enable_controlnet": True,
                    "models": {"controlnet_name": ""},
                }
            )
        ok = self.profile_mod.validate_profile(
            {
                "enable_controlnet": True,
                "models": {
                    "unet_name": "u",
                    "clip_name": "c",
                    "vae_name": "v",
                    "controlnet_name": "cn.safetensors",
                },
            }
        )
        self.assertEqual(ok["models"]["controlnet_name"], "cn.safetensors")

    def test_bad_sampler_values_are_value_error(self):
        for sampler in (
            {"steps": 0},
            {"steps": 1.5},
            {"cfg": 0},
            {"cfg": -1.0},
            {"denoise": 0},
            {"denoise": 1.5},
            {"seed_mode": "random"},
            {"seed_base": -1},
            {"sampler_name": ""},
        ):
            with self.subTest(sampler=sampler):
                with self.assertRaises(ValueError):
                    self.profile_mod.validate_profile({"sampler": sampler})

    def test_unknown_keys_are_value_error(self):
        with self.assertRaises(ValueError):
            self.profile_mod.validate_profile({"khong_co": 1})
        with self.assertRaises(ValueError):
            self.profile_mod.validate_profile(
                {"sampler": {"khong_co": 1}}
            )

    def test_load_profile_missing_file_is_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            self.profile_mod.load_profile("/khong/co/profile.json")

    def test_load_profile_bad_json_is_value_error(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "bad.json"
            bad.write_text("{khong phai json", encoding="utf-8")
            with self.assertRaises(ValueError):
                self.profile_mod.load_profile(str(bad))

    def test_seed_for_order_fixed_and_incremental(self):
        fixed = self.profile_mod.validate_profile(
            {"sampler": {"seed_mode": "fixed", "seed_base": 7}}
        )
        self.assertEqual(
            [self.profile_mod.seed_for_order(fixed, i) for i in range(3)],
            [7, 7, 7],
        )
        incr = self.profile_mod.validate_profile(
            {"sampler": {"seed_mode": "incremental", "seed_base": 7}}
        )
        self.assertEqual(
            [self.profile_mod.seed_for_order(incr, i) for i in range(3)],
            [7, 8, 9],
        )


CUSTOM_PROFILE = {
    "resolution": {"width": 640, "height": 360},
    "models": {
        "unet_name": "custom-unet.safetensors",
        "clip_name": "custom-clip.safetensors",
        "vae_name": "custom-vae.safetensors",
    },
    "sampler": {
        "steps": 30,
        "cfg": 7.0,
        "sampler_name": "dpmpp_2m",
        "scheduler": "karras",
        "denoise": 0.8,
        "seed_mode": "incremental",
        "seed_base": 7,
    },
    "enable_controlnet": False,
}


def _controlnet_profile():
    profile = copy.deepcopy(CUSTOM_PROFILE)
    profile["enable_controlnet"] = True
    profile["models"]["controlnet_name"] = "custom-control.safetensors"
    profile["sampler"]["seed_mode"] = "fixed"
    profile["sampler"]["seed_base"] = 3
    return profile


class TestProfileExport(StubRendererMixin, ExporterTestBase):
    def setUp(self):
        super().setUp()
        self._install_stub_renderer()

    def _ksampler(self, shot_id):
        workflow = self.workflow(shot_id)
        return [
            node
            for node in workflow.values()
            if node["class_type"] == "KSampler"
        ][0]["inputs"]

    def test_custom_profile_resolution_and_models_change_workflow(self):
        summary = self.export_real(profile=copy.deepcopy(CUSTOM_PROFILE))
        self.assertEqual(summary["resolution"], [640, 360])
        self.assertEqual(summary["profile"]["resolution"],
                         {"width": 640, "height": 360})
        workflow = self.workflow("SCENE_001_SHOT_001")
        by_type = {}
        for node in workflow.values():
            by_type.setdefault(node["class_type"], []).append(node)
        self.assertEqual(
            by_type["UNETLoader"][0]["inputs"]["unet_name"],
            "custom-unet.safetensors",
        )
        self.assertEqual(
            by_type["CLIPLoader"][0]["inputs"]["clip_name"],
            "custom-clip.safetensors",
        )
        self.assertEqual(
            by_type["VAELoader"][0]["inputs"]["vae_name"],
            "custom-vae.safetensors",
        )
        latent = by_type["EmptyLatentImage"][0]["inputs"]
        self.assertEqual((latent["width"], latent["height"]), (640, 360))
        sampler = by_type["KSampler"][0]["inputs"]
        self.assertEqual(sampler["steps"], 30)
        self.assertEqual(sampler["cfg"], 7.0)
        self.assertEqual(sampler["sampler_name"], "dpmpp_2m")
        self.assertEqual(sampler["scheduler"], "karras")
        self.assertEqual(sampler["denoise"], 0.8)

    def test_default_profile_json_workflow_matches_phase3(self):
        self.export_real(profile=str(DEFAULT_PROFILE_JSON))
        workflow = self.workflow("SCENE_001_SHOT_001")
        self.assertEqual(
            set(workflow.keys()),
            {str(i) for i in range(1, 12)},
        )
        by_type = {}
        for node in workflow.values():
            by_type.setdefault(node["class_type"], []).append(node)
        self.assertNotIn("ControlNetLoader", by_type)
        self.assertNotIn("ControlNetApply", by_type)
        self.assertNotIn("ControlNetApplyAdvanced", by_type)
        sampler = by_type["KSampler"][0]["inputs"]
        self.assertEqual(
            (sampler["seed"], sampler["steps"], sampler["cfg"],
             sampler["sampler_name"], sampler["scheduler"],
             sampler["denoise"]),
            (0, 20, 5.0, "euler", "simple", 1.0),
        )
        self.assertEqual(sampler["positive"], ["8", 0])
        load_image = by_type["LoadImage"][0]["inputs"]
        self.assertEqual(
            load_image["image"],
            "conditioning/SCENE_001_SHOT_001/SCENE_001_SHOT_001_reference.png",
        )

    def test_build_workflow_without_controlnet_is_phase3_identical(self):
        workflow = exporter.build_workflow(WANS["SCENE_001_SHOT_001"], (1280, 720))
        self.assertEqual(set(workflow.keys()), {str(i) for i in range(1, 12)})
        types = {node["class_type"] for node in workflow.values()}
        self.assertNotIn("ControlNetLoader", types)
        self.assertNotIn("ControlNetApply", types)
        self.assertNotIn("ControlNetApplyAdvanced", types)
        self.assertEqual(
            workflow["4"]["inputs"]["image"],
            "SCENE_001_SHOT_001_reference.png",
        )
        self.assertEqual(workflow["9"]["inputs"]["positive"], ["8", 0])

    def test_controlnet_adds_three_nodes_and_rewires_both(self):
        self.export_real(profile=_controlnet_profile())
        for shot_id in SHOTS:
            with self.subTest(shot=shot_id):
                workflow = self.workflow(shot_id)
                self.assertEqual(len(workflow), 14)
                self.assertEqual(workflow["12"]["class_type"], "ControlNetLoader")
                self.assertEqual(
                    workflow["12"]["inputs"]["controlnet_name"],
                    "custom-control.safetensors",
                )
                # Node 13: ControlNetApply CU da deprecated (ComfyUI
                # v0.2.3) -> ControlNetApplyAdvanced: nhan ca positive
                # va negative, image la LINK tu node LoadImage (14),
                # khong phai chuoi duong dan.
                self.assertEqual(
                    workflow["13"]["class_type"], "ControlNetApplyAdvanced"
                )
                apply_inputs = workflow["13"]["inputs"]
                self.assertEqual(apply_inputs["positive"], ["8", 0])
                self.assertEqual(apply_inputs["negative"], ["8", 1])
                self.assertEqual(apply_inputs["control_net"], ["12", 0])
                self.assertEqual(apply_inputs["image"], ["14", 0])
                self.assertEqual(apply_inputs["strength"], 1.0)
                self.assertEqual(apply_inputs["start_percent"], 0.0)
                self.assertEqual(apply_inputs["end_percent"], 1.0)
                self.assertEqual(workflow["14"]["class_type"], "VHS_LoadImages")
                self.assertEqual(
                    workflow["14"]["inputs"]["directory"],
                    f"conditioning/{shot_id}",
                )
                self.assertEqual(
                    workflow["14"]["inputs"]["frame_load_cap"],
                    SHOTS[shot_id]["frames"],
                )
                sampler = [
                    node
                    for node in workflow.values()
                    if node["class_type"] == "KSampler"
                ][0]["inputs"]
                self.assertEqual(sampler["positive"], ["13", 0])
                self.assertEqual(sampler["negative"], ["13", 1])
                self.assertEqual(sampler["seed"], 3)

    def test_controlnet_single_mode_uses_load_image_backward_compat(self):
        profile = _controlnet_profile()
        profile["controlnet_batch_mode"] = "single"
        self.export_real(profile=profile)
        for shot_id in SHOTS:
            with self.subTest(shot=shot_id):
                workflow = self.workflow(shot_id)
                self.assertEqual(workflow["14"]["class_type"], "LoadImage")
                self.assertEqual(
                    workflow["14"]["inputs"]["image"], "cond_0000.png"
                )
                self.assertEqual(
                    workflow["13"]["inputs"]["image"], ["14", 0]
                )

    def test_seed_mode_fixed_same_seed_every_shot(self):
        profile = copy.deepcopy(CUSTOM_PROFILE)
        profile["sampler"]["seed_mode"] = "fixed"
        profile["sampler"]["seed_base"] = 7
        self.export_real(profile=profile)
        seeds = [self._ksampler(s)["seed"] for s in SHOTS]
        self.assertEqual(seeds, [7, 7, 7])

    def test_seed_mode_incremental_adds_manifest_index(self):
        self.export_real(profile=copy.deepcopy(CUSTOM_PROFILE))
        seeds = [self._ksampler(s)["seed"] for s in SHOTS]
        self.assertEqual(seeds, [7, 8, 9])

    def test_explicit_seed_beats_profile_seed_mode(self):
        self.export_real(profile=copy.deepcopy(CUSTOM_PROFILE), seed=42)
        seeds = [self._ksampler(s)["seed"] for s in SHOTS]
        self.assertEqual(seeds, [42, 42, 42])

    def test_explicit_sampler_kwargs_beat_profile(self):
        self.export_real(
            profile=copy.deepcopy(CUSTOM_PROFILE), steps=25, cfg=5.0
        )
        sampler = self._ksampler("SCENE_001_SHOT_001")
        self.assertEqual(sampler["steps"], 25)
        self.assertEqual(sampler["cfg"], 5.0)
        self.assertEqual(sampler["sampler_name"], "dpmpp_2m")

    def test_invalid_profile_raises_on_export(self):
        bad_resolution = copy.deepcopy(CUSTOM_PROFILE)
        bad_resolution["resolution"] = {"width": 641, "height": 360}
        with self.assertRaises(ValueError):
            self.export_real(profile=bad_resolution)
        bad_controlnet = copy.deepcopy(CUSTOM_PROFILE)
        bad_controlnet["enable_controlnet"] = True
        with self.assertRaises(ValueError):
            self.export_real(profile=bad_controlnet)
        with self.assertRaises(FileNotFoundError):
            self.export_real(profile="/khong/co/profile.json")

    def test_export_generates_real_reference_and_cond_frames(self):
        summary = self.export_real()
        for shot in summary["shots"]:
            shot_id = shot["shot_id"]
            with self.subTest(shot=shot_id):
                ref = self.out / "conditioning" / shot_id / f"{shot_id}_reference.png"
                self.assertTrue(ref.is_file())
                self.assertGreater(ref.stat().st_size, 0)
                self.assertEqual(shot["reference_image_status"], "ready")
                self.assertEqual(
                    shot["reference_image"],
                    f"conditioning/{shot_id}/{shot_id}_reference.png",
                )
                conds = sorted(
                    (self.out / "conditioning" / shot_id).glob("cond_*.png")
                )
                self.assertEqual(len(conds), shot["frame_count"])
                for path in conds:
                    self.assertGreater(path.stat().st_size, 0)
                self.assertEqual(
                    len(shot["conditioning_frames"]), shot["frame_count"]
                )
        pose = self.pose_sequence("SCENE_001_SHOT_002")
        self.assertEqual(pose["frames"], WANS["SCENE_001_SHOT_002"]["frames"])

    def test_missing_conditioning_renderer_raises_clear_error(self):
        exporter.CONDITIONING_RENDERER_PATH = pathlib.Path(
            "/khong/co/conditioning_renderer.py"
        )
        exporter._CONDITIONING_MODULE = "unloaded"
        with self.assertRaises(FileNotFoundError) as ctx:
            self.export_real()
        self.assertIn("conditioning_renderer", str(ctx.exception))

    def test_main_with_profile_flag(self):
        rc = exporter.main(
            [str(MANIFEST), "-o", str(self.out),
             "--profile", str(DEFAULT_PROFILE_JSON)]
        )
        self.assertEqual(rc, 0)
        rc = exporter.main(
            [str(MANIFEST), "-o", str(self.out),
             "--profile", "/khong/co/profile.json", "--overwrite"]
        )
        self.assertEqual(rc, 1)


class FakeHTTPResponse:
    def __init__(self, payload, status=200):
        self._body = json.dumps(payload).encode("utf-8")
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


class TestPreflight(StubRendererMixin, ExporterTestBase):
    def setUp(self):
        super().setUp()
        self._install_stub_renderer()

    def _export_and_load_batch(self, **kwargs):
        self.export_real(**kwargs)
        spec = importlib.util.spec_from_file_location(
            "run_comfyui_batch", self.out / "run_comfyui_batch.py"
        )
        batch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(batch)
        return batch

    def _urlopen_ok(self, request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else request
        if url.endswith("/system_stats"):
            return FakeHTTPResponse({"system": {"os": "posix"}}, status=200)
        if url.endswith("/object_info"):
            return FakeHTTPResponse({"VHS_LoadImages": {}}, status=200)
        raise AssertionError(f"unexpected urlopen: {url}")

    def _patch_server_ok(self, batch):
        return mock.patch.object(
            batch.urllib.request, "urlopen", self._urlopen_ok
        )

    def test_preflight_ok_when_reference_present_and_server_ok(self):
        batch = self._export_and_load_batch()
        with self._patch_server_ok(batch):
            result = batch.preflight_check(
                self.out, str(MANIFEST),
                comfyui_url="http://127.0.0.1:8188",
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["errors"], [])

    def test_preflight_missing_reference_is_error(self):
        batch = self._export_and_load_batch()
        ref = (
            self.out / "conditioning" / "SCENE_001_SHOT_002"
            / "SCENE_001_SHOT_002_reference.png"
        )
        ref.unlink()
        with self._patch_server_ok(batch):
            result = batch.preflight_check(
                self.out, str(MANIFEST),
                comfyui_url="http://127.0.0.1:8188",
            )
        self.assertFalse(result["ok"])
        joined = " ".join(result["errors"])
        self.assertIn("SCENE_001_SHOT_002", joined)
        self.assertIn("reference", joined.lower())

    def test_preflight_missing_cond_frames_when_controlnet_on_is_error(self):
        batch = self._export_and_load_batch(profile=_controlnet_profile())
        cond_dir = self.out / "conditioning" / "SCENE_001_SHOT_001"
        (cond_dir / "cond_0000.png").unlink()
        (cond_dir / "cond_0001.png").unlink()
        with self._patch_server_ok(batch):
            result = batch.preflight_check(
                self.out, str(MANIFEST),
                comfyui_url="http://127.0.0.1:8188",
                require_controlnet=True,
            )
        self.assertFalse(result["ok"])
        joined = " ".join(result["errors"])
        self.assertIn("cond_0000.png", joined)
        self.assertIn("cond_0001.png", joined)

    def test_preflight_missing_cond_list_capped_at_10(self):
        batch = self._export_and_load_batch(profile=_controlnet_profile())
        cond_dir = self.out / "conditioning" / "SCENE_001_SHOT_001"
        for i in range(12):
            (cond_dir / f"cond_{i:04d}.png").unlink()
        with self._patch_server_ok(batch):
            result = batch.preflight_check(
                self.out, str(MANIFEST),
                comfyui_url="http://127.0.0.1:8188",
                require_controlnet=True,
            )
        self.assertFalse(result["ok"])
        joined = " ".join(result["errors"])
        self.assertIn("12", joined)
        self.assertLessEqual(joined.count("cond_"), 10)
        self.assertNotIn("cond_0011.png", joined)

    def test_preflight_ignores_missing_cond_when_controlnet_off(self):
        batch = self._export_and_load_batch()
        for shot_id in SHOTS:
            cond_dir = self.out / "conditioning" / shot_id
            for path in cond_dir.glob("cond_*.png"):
                path.unlink()
        with self._patch_server_ok(batch):
            result = batch.preflight_check(
                self.out, str(MANIFEST),
                comfyui_url="http://127.0.0.1:8188",
                require_controlnet=False,
            )
        self.assertTrue(result["ok"])

    def test_preflight_warns_when_vhs_load_images_missing(self):
        batch = self._export_and_load_batch(profile=_controlnet_profile())

        def urlopen_no_vhs(request, timeout=None):
            url = request.full_url if hasattr(request, "full_url") else request
            if url.endswith("/system_stats"):
                return FakeHTTPResponse({"system": {"os": "posix"}}, status=200)
            if url.endswith("/object_info"):
                return FakeHTTPResponse({"LoadImage": {}}, status=200)
            raise AssertionError(f"unexpected urlopen: {url}")

        with mock.patch.object(batch.urllib.request, "urlopen", urlopen_no_vhs):
            result = batch.preflight_check(
                self.out, str(MANIFEST),
                comfyui_url="http://127.0.0.1:8188",
                require_controlnet=True,
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["errors"], [])
        joined_warnings = " ".join(result["warnings"])
        self.assertIn("VHS_LoadImages", joined_warnings)
        self.assertIn("ComfyUI-VideoHelperSuite", joined_warnings)

    def test_preflight_no_vhs_warning_when_single_mode(self):
        profile = _controlnet_profile()
        profile["controlnet_batch_mode"] = "single"
        batch = self._export_and_load_batch(profile=profile)

        def urlopen_no_vhs(request, timeout=None):
            url = request.full_url if hasattr(request, "full_url") else request
            if url.endswith("/system_stats"):
                return FakeHTTPResponse({"system": {"os": "posix"}}, status=200)
            if url.endswith("/object_info"):
                return FakeHTTPResponse({"LoadImage": {}}, status=200)
            raise AssertionError(f"unexpected urlopen: {url}")

        with mock.patch.object(batch.urllib.request, "urlopen", urlopen_no_vhs):
            result = batch.preflight_check(
                self.out, str(MANIFEST),
                comfyui_url="http://127.0.0.1:8188",
                require_controlnet=True,
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["warnings"], [])

    def test_check_flag_warns_but_exits_zero_when_vhs_missing(self):
        batch = self._export_and_load_batch(profile=_controlnet_profile())

        def urlopen_no_vhs(request, timeout=None):
            url = request.full_url if hasattr(request, "full_url") else request
            if url.endswith("/system_stats"):
                return FakeHTTPResponse({"system": {"os": "posix"}}, status=200)
            if url.endswith("/object_info"):
                return FakeHTTPResponse({"LoadImage": {}}, status=200)
            raise AssertionError(f"unexpected urlopen: {url}")

        import io
        stderr_buf = io.StringIO()
        with mock.patch.object(batch.urllib.request, "urlopen", urlopen_no_vhs), \
                mock.patch.object(sys, "stderr", stderr_buf):
            rc = batch.main([
                "--bundle-dir", str(self.out),
                "--manifest", str(MANIFEST),
                "--check",
            ])
        self.assertEqual(rc, 0)
        self.assertIn("ComfyUI-VideoHelperSuite", stderr_buf.getvalue())

    def test_preflight_server_down_is_clear_error(self):
        batch = self._export_and_load_batch()

        def refuse(*_args, **_kwargs):
            raise urllib.error.URLError("connection refused")

        with mock.patch.object(batch.urllib.request, "urlopen", refuse):
            result = batch.preflight_check(
                self.out, str(MANIFEST),
                comfyui_url="http://127.0.0.1:8188",
            )
        self.assertFalse(result["ok"])
        joined = " ".join(result["errors"])
        self.assertIn("ComfyUI server chưa bật tại http://127.0.0.1:8188", joined)

    def test_preflight_missing_manifest_is_error(self):
        batch = self._export_and_load_batch()
        with self._patch_server_ok(batch):
            result = batch.preflight_check(
                self.out, "/khong/co/manifest.json",
                comfyui_url="http://127.0.0.1:8188",
            )
        self.assertFalse(result["ok"])
        self.assertIn("manifest", " ".join(result["errors"]).lower())

    def test_check_flag_only_runs_preflight(self):
        batch = self._export_and_load_batch()
        posted = []

        def spy_urlopen(request, timeout=None):
            url = request.full_url if hasattr(request, "full_url") else request
            if url.endswith("/system_stats"):
                return FakeHTTPResponse({"system": {"os": "posix"}}, status=200)
            posted.append(url)
            raise AssertionError(f"unexpected urlopen: {url}")

        with mock.patch.object(batch.urllib.request, "urlopen", spy_urlopen):
            rc = batch.main([
                "--check",
                "--bundle-dir", str(self.out),
                "--manifest", str(MANIFEST),
            ])
        self.assertEqual(rc, 0)
        self.assertEqual(posted, [])

    def test_check_flag_fails_when_reference_missing(self):
        batch = self._export_and_load_batch()
        ref = (
            self.out / "conditioning" / "SCENE_001_SHOT_001"
            / "SCENE_001_SHOT_001_reference.png"
        )
        ref.unlink()
        with self._patch_server_ok(batch):
            rc = batch.main([
                "--check",
                "--bundle-dir", str(self.out),
                "--manifest", str(MANIFEST),
            ])
        self.assertEqual(rc, 1)

    def test_main_runs_preflight_before_any_post(self):
        batch = self._export_and_load_batch()
        posted = []

        def spy_urlopen(request, timeout=None):
            url = request.full_url if hasattr(request, "full_url") else request
            if url.endswith("/system_stats"):
                raise urllib.error.URLError("connection refused")
            posted.append(url)
            return FakeHTTPResponse({"prompt_id": "x"})

        with mock.patch.object(batch.urllib.request, "urlopen", spy_urlopen):
            rc = batch.main([
                "--bundle-dir", str(self.out),
                "--manifest", str(MANIFEST),
                "--cli", str(REPO / "cli.py"),
            ])
        self.assertEqual(rc, 1)
        self.assertEqual(posted, [])


if __name__ == "__main__":
    unittest.main()
