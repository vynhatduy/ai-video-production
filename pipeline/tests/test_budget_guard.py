"""TDD tests for Hard Budget Guard in pipeline/render_executor.py (v3.6.0)."""

import importlib.util
import json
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


def stage_manifest(tmp):
    src_dir = REPO / "pipeline" / "output"
    dst = pathlib.Path(tmp) / "output"
    dst.mkdir()
    manifest = json.loads((src_dir / "sequence-manifest.json").read_text(encoding="utf-8"))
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
    mpath = dst / "sequence-manifest.json"
    mpath.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return mpath, manifest


class _FakeCloudClient:
    def __init__(self):
        self.lock = threading.Lock()
        self.submitted = []

    def submit_task(self, payload_dict, api_key):
        shot_id = payload_dict.get("shot_id", "unknown")
        with self.lock:
            self.submitted.append(shot_id)
            return f"task_{shot_id}_{len(self.submitted)}"

    def poll_task_status(self, task_id, api_key):
        return {
            "task_id": task_id,
            "status": "completed",
            "progress": 100,
            "video_url": f"https://cdn.example/{task_id}.mp4",
            "error": None,
        }

    def download_video(self, video_url, dest_path):
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(b"FAKE_MP4")
        return dest_path


class _AlwaysFailVisionQA:
    def __init__(self):
        self.calls = 0

    def evaluate(self, video_path, physics_negative_constraints=None, visual_prompt=None, shot_id=None):
        self.calls += 1
        return {
            "status": "FAIL",
            "reason": "Simulated physics violation",
            "confidence": 0.9,
        }


class _FakeLipSyncClient:
    def __init__(self):
        self.calls = 0

    def sync(self, video_path, audio_path, output_path=None, api_key=None):
        self.calls += 1
        out = pathlib.Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"FAKE_LIPSYNC_MP4")
        return out


def _fake_extract_last_frame(video_path, output_image_path):
    p = pathlib.Path(output_image_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\x89PNG\r\n\x1a\nFAKE_LAST_FRAME")
    return {
        "image_path": str(p),
        "sha256": "deadbeef" * 8,
        "source_video": str(video_path),
    }


def _patch_isolated_cloud_deps(mod):
    vb = mod._load_visual_bridge()
    qa = mod._load_vision_qa()
    return (
        mock.patch.object(vb, "extract_last_frame", side_effect=_fake_extract_last_frame),
        mock.patch.object(mod, "_load_visual_bridge", return_value=vb),
        mock.patch.object(qa, "load_llm_config", return_value={}),
        mock.patch.object(mod, "_load_vision_qa", return_value=qa),
    )


class TestBudgetGuard(unittest.TestCase):
    def test_budget_guard_halts_before_exceeding_total_cost(self):
        mod = load_render_executor()
        with tempfile.TemporaryDirectory() as tmp:
            mpath, manifest = stage_manifest(tmp)
            # First shot is 1.8s -> 1.8 * 0.14 = 0.252 USD (kling)
            # Setting max_budget_usd=0.30 allows at most 1 shot (0.252) and blocks shot 2 (2.4s * 0.14 = 0.336)
            client = _FakeCloudClient()
            out_dir = pathlib.Path(tmp) / "video"
            p1, p2, p3, p4 = _patch_isolated_cloud_deps(mod)
            with p1, p2, p3, p4:
                report = mod.execute_cloud_render(
                    manifest_path=mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="kling-test",
                    client=client,
                    poll_interval=0.0,
                    max_workers=1,
                    max_retries=0,
                    max_budget_usd=0.30,
                )

            self.assertEqual(len(client.submitted), 1)
            self.assertEqual(report["overall_status"], "BUDGET_EXCEEDED")
            self.assertTrue(report["budget_guard"]["halted"])
            self.assertEqual(report["budget_guard"]["max_budget_usd"], 0.30)
            self.assertLessEqual(report["budget_guard"]["spent_usd"], 0.30)
            statuses = [s["status"] for s in report["shots"]]
            self.assertIn("BUDGET_EXCEEDED", statuses)

            report_file = out_dir / "render-report.json"
            self.assertTrue(report_file.is_file())
            saved = json.loads(report_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["overall_status"], "BUDGET_EXCEEDED")
            self.assertTrue(saved["budget_guard"]["halted"])

    def test_budget_guard_blocks_vision_qa_retry(self):
        mod = load_render_executor()
        with tempfile.TemporaryDirectory() as tmp:
            mpath, manifest = stage_manifest(tmp)
            # Keep only 1 shot (1.8s -> 0.252 video + 0.02 QA = 0.272 USD)
            manifest["shots"] = manifest["shots"][:1]
            manifest["transitions"] = []
            mpath.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

            client = _FakeCloudClient()
            qa = _AlwaysFailVisionQA()
            out_dir = pathlib.Path(tmp) / "video"
            # Max budget 0.30: allows 1st attempt (0.252) + 1st QA (0.02) = 0.272,
            # but blocks retry submit_task (+0.252 -> 0.524 > 0.30)!
            report = mod.execute_cloud_render(
                manifest_path=mpath,
                engine="cloud_kling",
                output_dir=out_dir,
                api_key="kling-test",
                client=client,
                vision_evaluator=qa,
                poll_interval=0.0,
                max_workers=1,
                max_retries=2,
                max_budget_usd=0.30,
            )

        self.assertEqual(len(client.submitted), 1)
        self.assertEqual(qa.calls, 1)
        self.assertEqual(report["overall_status"], "BUDGET_EXCEEDED")
        self.assertTrue(report["budget_guard"]["halted"])
        self.assertAlmostEqual(report["budget_guard"]["spent_usd"], 0.272, places=4)
        self.assertEqual(report["shots"][0]["status"], "BUDGET_EXCEEDED")

    def test_budget_guard_allows_when_within_budget_including_lipsync(self):
        mod = load_render_executor()
        with tempfile.TemporaryDirectory() as tmp:
            mpath, manifest = stage_manifest(tmp)
            manifest["shots"] = manifest["shots"][:1]
            manifest["transitions"] = []
            mpath.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

            shot_id = manifest["shots"][0]["shot_id"]
            audio_dir = pathlib.Path(tmp) / "output" / "audio"
            audio_dir.mkdir(parents=True, exist_ok=True)
            wav_path = audio_dir / f"{shot_id}_tts.wav"
            wav_path.write_bytes(b"RIFF")
            (pathlib.Path(tmp) / "output" / "audio-manifest.json").write_text(
                json.dumps({
                    "cues": [
                        {
                            "audio_id": "AUD_001",
                            "track_type": "tts",
                            "shot_id": shot_id,
                            "wav_path": str(wav_path),
                        }
                    ]
                }),
                encoding="utf-8",
            )

            client = _FakeCloudClient()
            ls_client = _FakeLipSyncClient()
            out_dir = pathlib.Path(tmp) / "video"
            # 1.8s * 0.14 (0.252) + 1.8s * 0.05 (0.09) = 0.342 <= 1.00
            p1, p2, p3, p4 = _patch_isolated_cloud_deps(mod)
            with p1, p2, p3, p4:
                report = mod.execute_cloud_render(
                    manifest_path=mpath,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="kling-test",
                    client=client,
                    poll_interval=0.0,
                    max_workers=1,
                    max_retries=0,
                    lip_sync=True,
                    lipsync_client=ls_client,
                    lipsync_api_key="ls-test",
                    max_budget_usd=1.00,
                )

        self.assertEqual(report["overall_status"], "PASS")
        self.assertFalse(report["budget_guard"]["halted"])
        self.assertAlmostEqual(report["budget_guard"]["spent_usd"], 0.342, places=4)
        self.assertEqual(ls_client.calls, 1)


if __name__ == "__main__":
    unittest.main()
