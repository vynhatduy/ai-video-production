"""TDD tests for DAG visual continuity execution in pipeline/render_executor.py."""

import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]
EXECUTOR_PATH = REPO / "pipeline" / "render_executor.py"


def load_render_executor():
    spec = importlib.util.spec_from_file_location("render_executor", EXECUTOR_PATH)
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


class _FakeSequentialCloudClient:
    def __init__(self):
        self.lock = threading.Lock()
        self.events = []
        self.submitted_payloads = {}
        self.polls = {}

    def submit_task(self, payload_dict, api_key):
        shot_id = payload_dict.get("shot_id", "unknown")
        with self.lock:
            self.events.append(("submit", shot_id, payload_dict.get("init_image")))
            self.submitted_payloads[shot_id] = dict(payload_dict)
            task_id = f"task_{shot_id}"
            self.polls[task_id] = 0
        return task_id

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
        out.write_bytes(b"\x00\x00\x00\x18ftypmp42")
        with self.lock:
            self.events.append(("download", out.stem))
        return out


class _FakeParallelBarrierClient(_FakeSequentialCloudClient):
    def __init__(self):
        super().__init__()
        self.barrier = threading.Barrier(2, timeout=2.0)

    def submit_task(self, payload_dict, api_key):
        self.barrier.wait()
        return super().submit_task(payload_dict, api_key)


class _FakeVisionQA:
    def __init__(self, events=None):
        self.events = events

    def evaluate(self, video_path, physics_negative_constraints=None, visual_prompt=None, shot_id=None):
        if self.events is not None:
            self.events.append(("vision_qa_pass", shot_id))
        return {"status": "PASS", "reason": "ok", "confidence": 0.98}


class TestVisualContinuityDAG(unittest.TestCase):
    def test_continuous_chain_runs_sequentially_and_injects_last_frame(self):
        mod = load_render_executor()
        with tempfile.TemporaryDirectory() as tmp:
            mpath, staged_dir = stage_two_shot_manifest(tmp, continuity_type="continuous")
            client = _FakeSequentialCloudClient()
            qa = _FakeVisionQA(events=client.events)
            out_dir = pathlib.Path(tmp) / "render_out"

            def fake_ffmpeg(cmd, **kwargs):
                img_path = pathlib.Path(cmd[-1])
                img_path.parent.mkdir(parents=True, exist_ok=True)
                img_path.write_bytes(b"\x89PNG\r\n\x1a\nSHOT1_LAST_FRAME")
                client.events.append(("extract_last_frame", img_path.name))
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch("subprocess.run", side_effect=fake_ffmpeg):
                report = mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="test-key",
                    client=client,
                    poll_interval=0,
                    max_workers=4,
                    vision_evaluator=qa,
                )

            self.assertEqual(report["overall_status"], "PASS")
            # Verify strict ordering: Shot 01 submit -> download -> QA -> extract -> Shot 02 submit
            submit_01 = client.events.index(("submit", "SCENE_001_SHOT_001", None))
            qa_01 = client.events.index(("vision_qa_pass", "SCENE_001_SHOT_001"))
            extract_01 = next(i for i, e in enumerate(client.events) if e[0] == "extract_last_frame")
            submit_02 = next(
                i for i, e in enumerate(client.events)
                if e[0] == "submit" and e[1] == "SCENE_001_SHOT_002"
            )
            self.assertLess(submit_01, qa_01)
            self.assertLess(qa_01, extract_01)
            self.assertLess(extract_01, submit_02)

            # Verify Shot 02 received init_image from Shot 01 last frame
            shot2_init = client.submitted_payloads["SCENE_001_SHOT_002"].get("init_image")
            self.assertIsNotNone(shot2_init)
            self.assertTrue(pathlib.Path(shot2_init).is_file())

            # Verify render-payload.json updated with visual_handoff
            rp2 = json.loads((staged_dir / "shot-002.render-payload.json").read_text(encoding="utf-8"))
            self.assertEqual(rp2["visual_handoff"]["init_image_path"], shot2_init)
            self.assertEqual(rp2["visual_handoff"]["source_shot_id"], "SCENE_001_SHOT_001")

            # Verify render-report.json fields
            self.assertFalse(report["shots"][0]["visual_handoff_applied"])
            self.assertIsNone(report["shots"][0]["init_image_path"])
            self.assertTrue(report["shots"][1]["visual_handoff_applied"])
            self.assertEqual(report["shots"][1]["init_image_path"], shot2_init)

    def test_jump_cut_shots_execute_in_parallel_without_blocking(self):
        mod = load_render_executor()
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_two_shot_manifest(tmp, continuity_type="jump_cut")
            client = _FakeParallelBarrierClient()
            qa = _FakeVisionQA()
            out_dir = pathlib.Path(tmp) / "render_out"

            with mock.patch("subprocess.run") as mocked_run:
                report = mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="test-key",
                    client=client,
                    poll_interval=0,
                    max_workers=4,
                    vision_evaluator=qa,
                )

            mocked_run.assert_not_called()
            self.assertEqual(report["overall_status"], "PASS")
            self.assertFalse(report["shots"][0]["visual_handoff_applied"])
            self.assertFalse(report["shots"][1]["visual_handoff_applied"])

    def test_html_preview_and_studio_show_visual_i2v_chain_badge(self):
        preview_path = REPO / "generation-adapter" / "html_preview_generator.py"
        spec = importlib.util.spec_from_file_location("html_preview_generator", preview_path)
        preview_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(preview_mod)

        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_two_shot_manifest(tmp, continuity_type="continuous")
            out_html = pathlib.Path(tmp) / "preview.html"
            preview_mod.write_preview(mpath, out_html)
            html_text = out_html.read_text(encoding="utf-8")
            self.assertIn("Visual I2V Chain", html_text)
            self.assertIn("visual-chain-badge", html_text)

        studio_html = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Visual I2V Chain", studio_html)


if __name__ == "__main__":
    unittest.main()
