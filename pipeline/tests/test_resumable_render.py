"""TDD tests for Resumable Render Checkpoints (--resume) in pipeline/render_executor.py (v3.7.0)."""

import importlib.util
import json
import pathlib
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]
EXECUTOR_PATH = REPO / "pipeline" / "render_executor.py"
COST_ESTIMATOR_PATH = REPO / "pipeline" / "cost_estimator.py"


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
    return mpath, dst, manifest


class _FakeCloudClient:
    def __init__(self):
        self.lock = threading.Lock()
        self.submitted_shots = []
        self.submitted_payloads = {}

    def submit_task(self, payload_dict, api_key):
        shot_id = payload_dict.get("shot_id", "unknown")
        with self.lock:
            self.submitted_shots.append(shot_id)
            self.submitted_payloads[shot_id] = dict(payload_dict)
            return f"task_{shot_id}_{len(self.submitted_shots)}"

    def poll_task_status(self, task_id, api_key):
        return {
            "task_id": task_id,
            "status": "completed",
            "progress": 100,
            "video_url": f"https://cdn.example/{task_id}.mp4",
            "error": None,
        }

    def download_video(self, video_url, output_path):
        out = pathlib.Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x00\x00\x00\x18ftypmp42" + out.stem.encode("utf-8"))
        return out


class _FakeVisionQA:
    def evaluate(self, video_path, physics_negative_constraints=None, visual_prompt=None, shot_id=None):
        return {"status": "PASS", "reason": "ok", "confidence": 0.99}


class TestResumableRender(unittest.TestCase):
    def test_resume_from_budget_exceeded_skips_shot1_and_bridges_last_frame(self):
        mod = load_module("render_executor", EXECUTOR_PATH)
        ce_mod = load_module("cost_estimator", COST_ESTIMATOR_PATH)
        pricing = ce_mod.load_pricing()

        with tempfile.TemporaryDirectory() as tmp:
            mpath, _staged_dir, manifest = stage_two_shot_manifest(tmp, continuity_type="continuous")
            shot1_dur = float(manifest["shots"][0]["duration_sec"])
            shot2_dur = float(manifest["shots"][1]["duration_sec"])
            shot1_cost = round(shot1_dur * pricing["kling_per_sec"] + pricing["vision_qa_per_shot"], 6)
            shot2_cost = round(shot2_dur * pricing["kling_per_sec"] + pricing["vision_qa_per_shot"], 6)

            out_dir = pathlib.Path(tmp) / "render_out"

            def fake_ffmpeg(cmd, **kwargs):
                img_path = pathlib.Path(cmd[-1])
                img_path.parent.mkdir(parents=True, exist_ok=True)
                img_path.write_bytes(b"\x89PNG\r\n\x1a\nSHOT1_LAST_FRAME")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            # Round 1: budget only enough for Shot 01
            client1 = _FakeCloudClient()
            with mock.patch("subprocess.run", side_effect=fake_ffmpeg):
                report1 = mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="test-key",
                    client=client1,
                    poll_interval=0,
                    max_workers=1,
                    vision_evaluator=_FakeVisionQA(),
                    max_budget_usd=shot1_cost + 0.001,
                    resume=False,
                )

            self.assertEqual(report1["overall_status"], "BUDGET_EXCEEDED")
            self.assertEqual(report1["shots"][0]["status"], "completed")
            self.assertEqual(report1["shots"][1]["status"], "BUDGET_EXCEEDED")
            self.assertEqual(client1.submitted_shots, ["SCENE_001_SHOT_001"])

            cp_path = out_dir / "render-checkpoint.json"
            self.assertTrue(cp_path.is_file())
            cp_data = json.loads(cp_path.read_text(encoding="utf-8"))
            self.assertEqual(cp_data["shots"]["SCENE_001_SHOT_001"]["status"], "COMPLETED")
            self.assertEqual(cp_data["shots"]["SCENE_001_SHOT_002"]["status"], "BUDGET_EXCEEDED")
            self.assertIsNotNone(cp_data["shots"]["SCENE_001_SHOT_001"]["last_frame_info"])

            # Round 2: resume=True with sufficient budget
            client2 = _FakeCloudClient()
            with mock.patch("subprocess.run", side_effect=fake_ffmpeg):
                report2 = mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="test-key",
                    client=client2,
                    poll_interval=0,
                    max_workers=1,
                    vision_evaluator=_FakeVisionQA(),
                    max_budget_usd=shot1_cost + shot2_cost + 5.0,
                    resume=True,
                )

            self.assertEqual(report2["overall_status"], "PASS")
            # Shot 01 must NOT call submit_task
            self.assertEqual(client2.submitted_shots, ["SCENE_001_SHOT_002"])
            self.assertTrue(report2["shots"][0]["resumed_from_checkpoint"])
            self.assertFalse(report2["shots"][1]["resumed_from_checkpoint"])
            # Shot 01 spent $0 in Round 2
            self.assertAlmostEqual(report2["budget_guard"]["spent_usd"], round(shot2_cost, 4), places=4)
            # Shot 02 received last_frame init_image from Shot 01
            self.assertTrue(report2["shots"][1]["visual_handoff_applied"])
            self.assertIsNotNone(client2.submitted_payloads["SCENE_001_SHOT_002"].get("init_image"))

    def test_resume_reextracts_last_frame_if_bridge_image_missing(self):
        mod = load_module("render_executor", EXECUTOR_PATH)
        ce_mod = load_module("cost_estimator", COST_ESTIMATOR_PATH)
        pricing = ce_mod.load_pricing()

        with tempfile.TemporaryDirectory() as tmp:
            mpath, _staged_dir, manifest = stage_two_shot_manifest(tmp, continuity_type="continuous")
            shot1_dur = float(manifest["shots"][0]["duration_sec"])
            shot1_cost = round(shot1_dur * pricing["kling_per_sec"], 6)
            out_dir = pathlib.Path(tmp) / "render_out"

            extract_calls = []

            def fake_ffmpeg(cmd, **kwargs):
                img_path = pathlib.Path(cmd[-1])
                img_path.parent.mkdir(parents=True, exist_ok=True)
                img_path.write_bytes(b"\x89PNG\r\n\x1a\nEXTRACTED")
                extract_calls.append(img_path.name)
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            qa = mod._load_vision_qa()
            client1 = _FakeCloudClient()
            with (
                mock.patch("subprocess.run", side_effect=fake_ffmpeg),
                mock.patch.object(qa, "load_llm_config", return_value={}),
                mock.patch.object(mod, "_load_vision_qa", return_value=qa),
            ):
                mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="test-key",
                    client=client1,
                    poll_interval=0,
                    max_workers=1,
                    max_budget_usd=shot1_cost + 0.001,
                    resume=False,
                )

            # Delete bridge image before Round 2
            bridge_img = out_dir / "bridge" / "SCENE_001_SHOT_001_last_frame.png"
            if bridge_img.is_file():
                bridge_img.unlink()
            extract_calls.clear()

            client2 = _FakeCloudClient()
            with (
                mock.patch("subprocess.run", side_effect=fake_ffmpeg),
                mock.patch.object(qa, "load_llm_config", return_value={}),
                mock.patch.object(mod, "_load_vision_qa", return_value=qa),
            ):
                report2 = mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="test-key",
                    client=client2,
                    poll_interval=0,
                    max_workers=1,
                    max_budget_usd=50.0,
                    resume=True,
                )

            self.assertEqual(report2["overall_status"], "PASS")
            self.assertEqual(client2.submitted_shots, ["SCENE_001_SHOT_002"])
            self.assertIn("SCENE_001_SHOT_001_last_frame.png", extract_calls)
            self.assertTrue(report2["shots"][1]["visual_handoff_applied"])

    def test_resume_invalidates_cache_when_payload_modified(self):
        mod = load_module("render_executor", EXECUTOR_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _staged_dir, manifest = stage_two_shot_manifest(tmp, continuity_type="jump_cut")
            out_dir = pathlib.Path(tmp) / "render_out"

            vb = mod._load_visual_bridge()
            qa = mod._load_vision_qa()

            def _fake_extract(video_path, output_image_path):
                p = pathlib.Path(output_image_path)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"\x89PNG\r\n\x1a\nFAKE_LAST_FRAME")
                return {
                    "image_path": str(p),
                    "sha256": "deadbeef" * 8,
                    "source_video": str(video_path),
                }

            client1 = _FakeCloudClient()
            with (
                mock.patch.object(vb, "extract_last_frame", side_effect=_fake_extract),
                mock.patch.object(mod, "_load_visual_bridge", return_value=vb),
                mock.patch.object(qa, "load_llm_config", return_value={}),
                mock.patch.object(mod, "_load_vision_qa", return_value=qa),
            ):
                report1 = mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="test-key",
                    client=client1,
                    poll_interval=0,
                    max_workers=1,
                    resume=False,
                )
            self.assertEqual(report1["overall_status"], "PASS")
            self.assertEqual(len(client1.submitted_shots), 2)

            # Patch Shot 01 payload
            shot1_req = pathlib.Path(manifest["shots"][0]["request_paths"]["kling"])
            req_data = json.loads(shot1_req.read_text(encoding="utf-8"))
            req_data["prompt"] = req_data.get("prompt", "") + " [PATCHED]"
            shot1_req.write_text(json.dumps(req_data, indent=2), encoding="utf-8")

            client2 = _FakeCloudClient()
            with (
                mock.patch.object(vb, "extract_last_frame", side_effect=_fake_extract),
                mock.patch.object(mod, "_load_visual_bridge", return_value=vb),
                mock.patch.object(qa, "load_llm_config", return_value={}),
                mock.patch.object(mod, "_load_vision_qa", return_value=qa),
            ):
                report2 = mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="test-key",
                    client=client2,
                    poll_interval=0,
                    max_workers=1,
                    resume=True,
                )
            self.assertEqual(report2["overall_status"], "PASS")
            # Shot 01 re-rendered because payload changed; Shot 02 reused
            self.assertEqual(client2.submitted_shots, ["SCENE_001_SHOT_001"])
            self.assertFalse(report2["shots"][0]["resumed_from_checkpoint"])
            self.assertTrue(report2["shots"][1]["resumed_from_checkpoint"])


if __name__ == "__main__":
    unittest.main()
