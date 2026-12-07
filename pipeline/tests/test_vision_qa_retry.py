"""TDD tests for Vision QA Auto-Retry Loop in pipeline/render_executor.py (v3.1.0)."""

import importlib.util
import json
import os
import pathlib
import shutil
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


def stage_single_shot_manifest(tmp):
    src_dir = REPO / "pipeline" / "output"
    dst = pathlib.Path(tmp) / "output"
    dst.mkdir()
    manifest = json.loads((src_dir / "sequence-manifest.json").read_text(encoding="utf-8"))
    shot = manifest["shots"][0]
    src_rp = pathlib.Path(shot["render_payload_path"])
    if not src_rp.is_file():
        src_rp = REPO / shot["render_payload_path"]
    shutil.copy2(src_rp, dst / src_rp.name)
    shot["render_payload_path"] = str(dst / src_rp.name)
    for model, path in shot["request_paths"].items():
        src_req = pathlib.Path(path)
        if not src_req.is_file():
            src_req = REPO / path
        shutil.copy2(src_req, dst / src_req.name)
        shot["request_paths"][model] = str(dst / src_req.name)
    manifest["shots"] = [shot]
    manifest["transitions"] = []
    mpath = dst / "sequence-manifest.json"
    mpath.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return mpath, manifest


class _RetryTrackingCloudClient:
    def __init__(self):
        self.lock = threading.Lock()
        self.submitted_payloads = []
        self.download_count = 0

    def submit_task(self, payload_dict, api_key):
        with self.lock:
            idx = len(self.submitted_payloads) + 1
            self.submitted_payloads.append(json.loads(json.dumps(payload_dict)))
            return f"task_{payload_dict.get('shot_id')}_{idx}"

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
        with self.lock:
            self.download_count += 1
            n = self.download_count
        out.write_bytes(f"MP4_ATTEMPT_{n}".encode("ascii"))
        return out


class _SequenceVisionEvaluator:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.file_existed_at_call = []

    def evaluate(self, video_path, physics_negative_constraints=None, visual_prompt="", shot_id=""):
        p = pathlib.Path(video_path)
        self.file_existed_at_call.append(p.is_file())
        self.calls.append({
            "video_path": str(video_path),
            "constraints": physics_negative_constraints,
            "visual_prompt": visual_prompt,
            "shot_id": shot_id,
        })
        idx = min(len(self.calls) - 1, len(self.responses) - 1)
        return dict(self.responses[idx])


class TestVisionQARetryLoop(unittest.TestCase):
    def setUp(self):
        self.mod = load_render_executor()

    def test_qa_fail_then_auto_retry_with_new_seed_then_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath, manifest = stage_single_shot_manifest(tmp)
            video_dir = pathlib.Path(tmp) / "video"
            client = _RetryTrackingCloudClient()
            evaluator = _SequenceVisionEvaluator([
                {"status": "FAIL", "reason": "Foot sliding on floor", "confidence": 0.91, "frames_analyzed": 4},
                {"status": "PASS", "reason": "Clean walk cycle, no clipping", "confidence": 0.96, "frames_analyzed": 4},
            ])
            events = []

            with mock.patch.dict(os.environ, {"KLING_API_KEY": "test-kling-key"}):
                report = self.mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=video_dir,
                    client=client,
                    progress_cb=lambda **kw: events.append(kw),
                    poll_interval=0.0,
                    max_retries=2,
                    vision_evaluator=evaluator,
                )

            self.assertEqual(report["overall_status"], "PASS")
            self.assertEqual(len(client.submitted_payloads), 2)
            self.assertEqual(len(evaluator.calls), 2)
            self.assertTrue(all(evaluator.file_existed_at_call))

            # Seed was generated and written into render-payload.json and request payload
            second_seed = client.submitted_payloads[1].get("seed")
            self.assertIsInstance(second_seed, int)
            rp_path = pathlib.Path(manifest["shots"][0]["render_payload_path"])
            rp_data = json.loads(rp_path.read_text(encoding="utf-8"))
            self.assertEqual(rp_data.get("seed"), second_seed)

            shot_report = report["shots"][0]
            self.assertEqual(shot_report["qa_status"], "PASS")
            self.assertEqual(shot_report["qa_retries"], 1)
            self.assertEqual(shot_report["seed"], second_seed)
            self.assertEqual(pathlib.Path(shot_report["local_video_path"]).read_bytes(), b"MP4_ATTEMPT_2")

            # Verify progress_cb emitted qa_retrying state
            retrying_events = [
                ev for ev in events
                if any(s.get("status") == "qa_retrying" for s in ev.get("shots_progress", []))
            ]
            self.assertGreaterEqual(len(retrying_events), 1)

    def test_qa_exhausts_max_retries_keeps_final_mp4_and_marks_qa_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_single_shot_manifest(tmp)
            video_dir = pathlib.Path(tmp) / "video"
            client = _RetryTrackingCloudClient()
            evaluator = _SequenceVisionEvaluator([
                {"status": "FAIL", "reason": "Clipping attempt 1", "confidence": 0.85, "frames_analyzed": 4},
                {"status": "FAIL", "reason": "Clipping attempt 2", "confidence": 0.87, "frames_analyzed": 4},
                {"status": "FAIL", "reason": "Clipping attempt 3", "confidence": 0.89, "frames_analyzed": 4},
            ])

            with mock.patch.dict(os.environ, {"KLING_API_KEY": "test-kling-key"}):
                report = self.mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=video_dir,
                    client=client,
                    poll_interval=0.0,
                    max_retries=2,
                    vision_evaluator=evaluator,
                )

            # 1 initial + 2 retries = 3 attempts
            self.assertEqual(len(client.submitted_payloads), 3)
            self.assertEqual(len(evaluator.calls), 3)
            seeds = [p.get("seed") for p in client.submitted_payloads[1:]]
            self.assertEqual(len(set(seeds)), 2)

            shot_report = report["shots"][0]
            self.assertEqual(shot_report["status"], "completed")
            self.assertEqual(shot_report["qa_status"], "FAIL")
            self.assertEqual(shot_report["qa_retries"], 2)
            self.assertEqual(shot_report["qa_reason"], "Clipping attempt 3")
            final_mp4 = pathlib.Path(shot_report["local_video_path"])
            self.assertTrue(final_mp4.is_file())
            self.assertEqual(final_mp4.read_bytes(), b"MP4_ATTEMPT_3")

            # render-report.json written to output_dir
            report_file = video_dir / "render-report.json"
            self.assertTrue(report_file.is_file())
            saved = json.loads(report_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["shots"][0]["qa_status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
