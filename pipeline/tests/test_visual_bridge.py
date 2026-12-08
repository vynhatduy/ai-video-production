"""TDD tests for pipeline/visual_bridge.py (v3.5.0 Visual Continuity Bridge)."""

import hashlib
import importlib.util
import json
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]
BRIDGE_PATH = REPO / "pipeline" / "visual_bridge.py"


def load_visual_bridge():
    spec = importlib.util.spec_from_file_location("visual_bridge", BRIDGE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestVisualBridge(unittest.TestCase):
    def test_extract_last_frame_runs_ffmpeg_and_returns_metadata(self):
        mod = load_visual_bridge()
        png_bytes = b"\x89PNG\r\n\x1a\nFAKE_LAST_FRAME_DATA"
        expected_sha = hashlib.sha256(png_bytes).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            video_path = tmp_dir / "SCENE_001_SHOT_001.mp4"
            video_path.write_bytes(b"\x00\x00\x00\x18ftypmp42")
            out_img = tmp_dir / "frames" / "shot_001_last.png"

            def fake_run(cmd, **kwargs):
                out_img.parent.mkdir(parents=True, exist_ok=True)
                out_img.write_bytes(png_bytes)
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch("subprocess.run", side_effect=fake_run) as mocked_run:
                info = mod.extract_last_frame(video_path, out_img)

            mocked_run.assert_called_once()
            cmd_args = mocked_run.call_args[0][0]
            self.assertEqual(cmd_args[0], "ffmpeg")
            self.assertIn("-sseof", cmd_args)
            self.assertIn("-0.1", cmd_args)
            self.assertIn("-frames:v", cmd_args)
            self.assertIn("1", cmd_args)
            self.assertIn("-q:v", cmd_args)
            self.assertIn("2", cmd_args)
            self.assertEqual(cmd_args[-1], str(out_img))

            self.assertEqual(info["image_path"], str(out_img))
            self.assertEqual(info["sha256"], expected_sha)
            self.assertEqual(info["source_video"], str(video_path))

    def test_extract_last_frame_raises_on_ffmpeg_failure(self):
        mod = load_visual_bridge()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            video_path = tmp_dir / "bad.mp4"
            video_path.write_bytes(b"bad")
            out_img = tmp_dir / "last.png"

            def fake_fail(cmd, **kwargs):
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="invalid video")

            with mock.patch("subprocess.run", side_effect=fake_fail):
                with self.assertRaises(RuntimeError):
                    mod.extract_last_frame(video_path, out_img)

    def test_inject_visual_handoff_updates_payload_kling_wan_and_comfyui(self):
        mod = load_visual_bridge()
        with tempfile.TemporaryDirectory() as tmp:
            shot_dir = pathlib.Path(tmp)
            rp_path = shot_dir / "render-payload.json"
            kling_path = shot_dir / "kling-request.json"
            wan_path = shot_dir / "wan-request.json"
            comfy_path = shot_dir / "shot-002.comfyui.json"

            rp_path.write_text(
                json.dumps({"global_scene_lock": {"shot_id": "SCENE_001_SHOT_002"}}),
                encoding="utf-8",
            )
            kling_path.write_text(json.dumps({"model": "kling", "shot_id": "SCENE_001_SHOT_002"}), encoding="utf-8")
            wan_path.write_text(json.dumps({"model": "wan-controlnet", "shot_id": "SCENE_001_SHOT_002"}), encoding="utf-8")
            comfy_path.write_text(
                json.dumps({
                    "4": {"class_type": "LoadImage", "inputs": {"image": "old_ref.png"}},
                    "8": {"class_type": "WanImageToVideo", "inputs": {"start_image": ["4", 0]}},
                }),
                encoding="utf-8",
            )

            last_frame_info = {
                "image_path": "/tmp/shot_001_last.png",
                "sha256": "deadbeef1234",
                "source_video": "/tmp/shot_001.mp4",
                "source_shot_id": "SCENE_001_SHOT_001",
            }
            updated = mod.inject_visual_handoff(shot_dir, last_frame_info)

            rp = json.loads(rp_path.read_text(encoding="utf-8"))
            self.assertEqual(
                rp["visual_handoff"],
                {
                    "init_image_path": "/tmp/shot_001_last.png",
                    "source_shot_id": "SCENE_001_SHOT_001",
                    "sha256": "deadbeef1234",
                },
            )
            for req_file in (kling_path, wan_path):
                req = json.loads(req_file.read_text(encoding="utf-8"))
                self.assertEqual(req["image"], "/tmp/shot_001_last.png")
                self.assertEqual(req["init_image"], "/tmp/shot_001_last.png")
                self.assertEqual(req["reference_image"], "/tmp/shot_001_last.png")

            comfy = json.loads(comfy_path.read_text(encoding="utf-8"))
            self.assertEqual(comfy["4"]["inputs"]["image"], "/tmp/shot_001_last.png")
            self.assertIn(str(rp_path), updated)

    def test_inject_visual_handoff_targets_specific_shot_in_shared_output_dir(self):
        mod = load_visual_bridge()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = pathlib.Path(tmp)
            rp1 = out_dir / "shot-001.render-payload.json"
            rp2 = out_dir / "shot-002.render-payload.json"
            k1 = out_dir / "shot-001.kling-request.json"
            k2 = out_dir / "shot-002.kling-request.json"

            rp1.write_text(json.dumps({"global_scene_lock": {"shot_id": "SCENE_001_SHOT_001"}}), encoding="utf-8")
            rp2.write_text(json.dumps({"global_scene_lock": {"shot_id": "SCENE_001_SHOT_002"}}), encoding="utf-8")
            k1.write_text(json.dumps({"model": "kling", "shot_id": "SCENE_001_SHOT_001"}), encoding="utf-8")
            k2.write_text(json.dumps({"model": "kling", "shot_id": "SCENE_001_SHOT_002"}), encoding="utf-8")

            last_frame_info = {
                "image_path": "/tmp/shot_001_last.png",
                "sha256": "abc999",
                "source_video": "/tmp/shot_001.mp4",
                "source_shot_id": "SCENE_001_SHOT_001",
            }
            mod.inject_visual_handoff(out_dir, last_frame_info, target_shot_id="SCENE_001_SHOT_002")

            self.assertNotIn("visual_handoff", json.loads(rp1.read_text(encoding="utf-8")))
            self.assertNotIn("init_image", json.loads(k1.read_text(encoding="utf-8")))
            self.assertEqual(
                json.loads(rp2.read_text(encoding="utf-8"))["visual_handoff"]["init_image_path"],
                "/tmp/shot_001_last.png",
            )
            self.assertEqual(
                json.loads(k2.read_text(encoding="utf-8"))["init_image"],
                "/tmp/shot_001_last.png",
            )


if __name__ == "__main__":
    unittest.main()
