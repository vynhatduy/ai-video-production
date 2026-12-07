"""TDD tests for pipeline/vision_qa_evaluator.py (v3.1.0)."""

import base64
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]
EVALUATOR_PATH = REPO / "pipeline" / "vision_qa_evaluator.py"


def load_evaluator_module():
    spec = importlib.util.spec_from_file_location("vision_qa_evaluator", EVALUATOR_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestVisionQAEvaluator(unittest.TestCase):
    def setUp(self):
        self.mod = load_evaluator_module()

    def test_extract_frames_calls_ffmpeg_and_returns_base64_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            video_path = pathlib.Path(tmp) / "shot-001.mp4"
            video_path.write_bytes(b"\x00\x00\x00\x18ftypmp42")

            def fake_subprocess_run(cmd, *args, **kwargs):
                exe = str(cmd[0])
                res = mock.MagicMock()
                res.returncode = 0
                if "ffprobe" in exe:
                    res.stdout = "2.0\n"
                    res.stderr = ""
                    return res
                # ffmpeg writes frames into the output directory
                out_pattern = pathlib.Path(cmd[-1])
                out_dir = out_pattern.parent
                for i in range(1, 5):
                    (out_dir / f"frame_{i:02d}.jpg").write_bytes(f"FAKEJPEG{i}".encode("ascii"))
                res.stdout = ""
                res.stderr = ""
                return res

            evaluator = self.mod.VisionQAEvaluator(api_key="test-llm-key", num_frames=4)
            with mock.patch.object(self.mod.subprocess, "run", side_effect=fake_subprocess_run) as mock_run:
                frames_b64 = evaluator.extract_frames_base64(video_path)

            self.assertEqual(len(frames_b64), 4)
            for i, b64 in enumerate(frames_b64, start=1):
                decoded = base64.b64decode(b64).decode("ascii")
                self.assertEqual(decoded, f"FAKEJPEG{i}")
            # Verify ffmpeg was invoked via subprocess.run
            ffmpeg_calls = [c for c in mock_run.call_args_list if "ffmpeg" in str(c.args[0][0])]
            self.assertEqual(len(ffmpeg_calls), 1)

    def test_extract_frames_missing_video_raises_file_not_found(self):
        evaluator = self.mod.VisionQAEvaluator(api_key="test-llm-key")
        with self.assertRaises(FileNotFoundError):
            evaluator.extract_frames_base64("/nonexistent/path/shot.mp4")

    def test_evaluate_sends_multimodal_payload_and_parses_pass_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            video_path = pathlib.Path(tmp) / "shot-001.mp4"
            video_path.write_bytes(b"\x00\x00\x00\x18ftypmp42")

            fake_resp = mock.MagicMock()
            fake_resp.status_code = 200
            fake_resp.raise_for_status.return_value = None
            fake_resp.json.return_value = {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps({
                                "status": "PASS",
                                "reason": "Character motion and door contact look physically plausible.",
                                "confidence": 0.94,
                            })
                        }
                    }
                ]
            }

            evaluator = self.mod.VisionQAEvaluator(
                api_key="test-llm-key",
                base_url="https://llm.example/v1",
                model="gpt-4o",
            )
            with mock.patch.object(evaluator, "extract_frames_base64", return_value=["QUJD", "REVG"]):
                with mock.patch.object(self.mod.requests, "post", return_value=fake_resp) as mock_post:
                    result = evaluator.evaluate(
                        video_path,
                        physics_negative_constraints=[
                            {"constraint": "No foot sliding", "reason": "Planted feet"},
                            "Do not let limbs interpenetrate the door",
                        ],
                        visual_prompt="Character walks down hallway toward closed door.",
                        shot_id="SCENE_001_SHOT_001",
                    )

            self.assertEqual(result["status"], "PASS")
            self.assertGreaterEqual(result["confidence"], 0.9)
            self.assertEqual(result["frames_analyzed"], 2)

            mock_post.assert_called_once()
            call_kwargs = mock_post.call_args.kwargs
            self.assertEqual(mock_post.call_args.args[0], "https://llm.example/v1/chat/completions")
            self.assertEqual(call_kwargs["headers"]["Authorization"], "Bearer test-llm-key")
            payload = call_kwargs["json"]
            self.assertEqual(payload["model"], "gpt-4o")
            user_content = payload["messages"][1]["content"]
            image_parts = [p for p in user_content if p.get("type") == "image_url"]
            self.assertEqual(len(image_parts), 2)
            self.assertTrue(image_parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
            text_part = [p for p in user_content if p.get("type") == "text"][0]["text"]
            self.assertIn("No foot sliding", text_part)
            self.assertIn("Character walks down hallway toward closed door.", text_part)

    def test_evaluate_parses_fenced_fail_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            video_path = pathlib.Path(tmp) / "shot-002.mp4"
            video_path.write_bytes(b"\x00\x00\x00\x18ftypmp42")

            fake_resp = mock.MagicMock()
            fake_resp.raise_for_status.return_value = None
            fake_resp.json.return_value = {
                "choices": [
                    {
                        "message": {
                            "content": '```json\n{"status": "FAIL", "reason": "Hand clips through door", "confidence": 0.88}\n```'
                        }
                    }
                ]
            }

            evaluator = self.mod.VisionQAEvaluator(api_key="test-llm-key")
            with mock.patch.object(evaluator, "extract_frames_base64", return_value=["QUJD"]):
                with mock.patch.object(self.mod.requests, "post", return_value=fake_resp):
                    result = evaluator.evaluate(
                        video_path,
                        physics_negative_constraints=["No clipping through door"],
                        visual_prompt="Character opens door.",
                    )

            self.assertEqual(result["status"], "FAIL")
            self.assertEqual(result["reason"], "Hand clips through door")
            self.assertAlmostEqual(result["confidence"], 0.88)

    def test_missing_api_key_raises_value_error_on_evaluate(self):
        with tempfile.TemporaryDirectory() as tmp:
            video_path = pathlib.Path(tmp) / "shot.mp4"
            video_path.write_bytes(b"\x00\x00\x00\x18ftypmp42")
            with mock.patch.dict(os.environ, {}, clear=True):
                evaluator = self.mod.VisionQAEvaluator(api_key="", env_path=pathlib.Path(tmp) / ".env")
                with self.assertRaises(ValueError):
                    evaluator.evaluate(video_path)


if __name__ == "__main__":
    unittest.main()
