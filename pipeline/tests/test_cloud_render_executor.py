"""TDD tests for Cloud AI Video parallel rendering in pipeline/render_executor.py."""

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
    def __init__(self, fail_shot=None):
        self.lock = threading.Lock()
        self.submitted = []
        self.polls = {}
        self.downloaded = []
        self.fail_shot = fail_shot

    def submit_task(self, payload_dict, api_key):
        shot_id = payload_dict.get("shot_id", "unknown")
        with self.lock:
            self.submitted.append((shot_id, api_key))
            task_id = f"task_{shot_id}"
            self.polls[task_id] = 0
        return task_id

    def poll_task_status(self, task_id, api_key):
        with self.lock:
            self.polls[task_id] = self.polls.get(task_id, 0) + 1
            count = self.polls[task_id]
        if self.fail_shot and self.fail_shot in task_id:
            return {
                "task_id": task_id,
                "status": "failed",
                "progress": 0,
                "video_url": None,
                "error": "Simulated cloud failure",
            }
        if count == 1:
            return {"task_id": task_id, "status": "running", "progress": 45, "video_url": None, "error": None}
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
            self.downloaded.append(str(out))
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


class TestCloudRenderExecutor(unittest.TestCase):
    def setUp(self):
        self.mod = load_render_executor()

    def test_missing_api_key_raises_configuration_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_manifest(tmp)
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(self.mod.ConfigurationError) as ctx:
                    self.mod.execute_cloud_render(
                        mpath, engine="cloud_kling", output_dir=pathlib.Path(tmp) / "video"
                    )
                self.assertIn("KLING_API_KEY", str(ctx.exception))

    def test_parallel_cloud_kling_render_submits_polls_and_downloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath, manifest = stage_manifest(tmp)
            video_dir = pathlib.Path(tmp) / "video"
            fake_client = _FakeCloudClient()
            progress_events = []

            def on_progress(**kw):
                progress_events.append(kw)

            p1, p2, p3, p4 = _patch_isolated_cloud_deps(self.mod)
            with mock.patch.dict(os.environ, {"KLING_API_KEY": "test-kling-key"}), p1, p2, p3, p4:
                report = self.mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=video_dir,
                    client=fake_client,
                    progress_cb=on_progress,
                    poll_interval=0.0,
                )

            self.assertEqual(report["overall_status"], "PASS")
            self.assertEqual(report["engine"], "cloud_kling")
            self.assertEqual(len(report["shots"]), len(manifest["shots"]))
            self.assertEqual(len(fake_client.submitted), len(manifest["shots"]))
            self.assertEqual(len(fake_client.downloaded), len(manifest["shots"]))
            for shot_entry in report["shots"]:
                self.assertEqual(shot_entry["status"], "completed")
                self.assertEqual(shot_entry["progress"], 100)
                self.assertTrue(pathlib.Path(shot_entry["local_video_path"]).is_file())
            self.assertTrue(any("45%" in ev.get("message", "") for ev in progress_events))

    def test_execute_dispatches_cloud_wan_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_manifest(tmp)
            video_dir = pathlib.Path(tmp) / "video"
            fake_client = _FakeCloudClient()
            p1, p2, p3, p4 = _patch_isolated_cloud_deps(self.mod)
            with mock.patch.dict(os.environ, {"WAN_API_KEY": "test-wan-key"}), p1, p2, p3, p4:
                report = self.mod.execute(
                    mpath,
                    model="wan",
                    mode="live",
                    engine="cloud_wan",
                    output_dir=video_dir,
                    client=fake_client,
                    poll_interval=0.0,
                )
            self.assertEqual(report["overall_status"], "PASS")
            self.assertEqual(report["engine"], "cloud_wan")
            self.assertEqual(len(fake_client.downloaded), 3)

    def test_cloud_shot_failure_marks_overall_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath, _ = stage_manifest(tmp)
            video_dir = pathlib.Path(tmp) / "video"
            fake_client = _FakeCloudClient(fail_shot="SHOT_002")
            with mock.patch.dict(os.environ, {"KLING_API_KEY": "test-kling-key"}):
                report = self.mod.execute_cloud_render(
                    mpath,
                    engine="cloud_kling",
                    output_dir=video_dir,
                    client=fake_client,
                    poll_interval=0.0,
                )
            self.assertEqual(report["overall_status"], "FAIL")
            statuses = {s["shot_id"]: s["status"] for s in report["shots"]}
            self.assertEqual(statuses["SCENE_001_SHOT_002"], "failed")


if __name__ == "__main__":
    unittest.main()
