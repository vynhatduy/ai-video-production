#!/usr/bin/env python3
"""TDD tests for Asset Reference Image & Trigger Word injection in render_executor.py."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
EXECUTOR_PATH = REPO / "pipeline" / "render_executor.py"
COMPOSER_PATH = REPO / "composer" / "scene_composer.py"
SCRIPT02_PATH = REPO / "composer" / "examples" / "office-coffee-break.script.json"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class _FakeCloudClient:
    """Mock cloud client that records submitted payloads and produces a dummy MP4."""

    def __init__(self) -> None:
        self.submissions: list[dict] = []

    def submit_task(self, payload: dict, api_key: str) -> str:
        self.submissions.append(json.loads(json.dumps(payload)))
        return f"task_{len(self.submissions):03d}"

    def poll_task_status(self, task_id: str, api_key: str) -> dict:
        return {
            "status": "completed",
            "progress": 100,
            "video_url": f"https://example.invalid/{task_id}.mp4",
        }

    def download_video(self, video_url: str, output_path: Path, api_key: str | None = None) -> Path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
        return out


class TestAssetReferenceInjection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.composer = _load("scene_composer", COMPOSER_PATH)
        cls.executor = _load("render_executor", EXECUTOR_PATH)

    def test_shot1_gets_asset_reference_while_shot2_continuous_keeps_visual_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            scene_dir = tmp_path / "SCENE_002"
            self.composer.compose_scene(SCRIPT02_PATH, scene_dir, "both")
            manifest_path = scene_dir / "sequence-manifest.json"
            state_path = scene_dir / "sequence-state.json"

            # Create reference image on disk
            ref_img = tmp_path / "CHAR_PROTAGONIST_01.png"
            ref_img.write_bytes(b"\x89PNG\r\n\x1a\nfake_char_ref")

            # Create bridge last-frame image on disk for Shot 02
            bridge_img = tmp_path / "shot_001_last_frame.png"
            bridge_img.write_bytes(b"\x89PNG\r\n\x1a\nfake_bridge_last_frame")

            # Update sequence-state.json global_locks with reference_image_path and trigger_word
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["global_locks"]["characters"] = [
                {
                    "character_id": "CHAR_PROTAGONIST_01",
                    "role": "primary",
                    "reference_image_path": str(ref_img),
                    "trigger_word": "young Vietnamese woman in beige blazer",
                    "locked": True,
                }
            ]
            state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

            # Create asset_registry.json
            reg_path = tmp_path / "asset_registry.json"
            reg_path.write_text(
                json.dumps({
                    "CHAR_PROTAGONIST_01": {
                        "asset_type": "character",
                        "display_name": "Protagonist",
                        "reference_image_path": str(ref_img),
                        "trigger_word": "young Vietnamese woman in beige blazer",
                        "lora_filename": "protagonist_v1.safetensors",
                        "strength_model": 0.85,
                        "strength_clip": 0.85,
                    }
                }),
                encoding="utf-8",
            )

            fake_client = _FakeCloudClient()
            out_dir = tmp_path / "render_out"

            fake_evaluator = mock.MagicMock()
            fake_evaluator.evaluate.return_value = {
                "status": "PASS",
                "reason": "mocked QA pass",
                "confidence": 0.99,
            }

            real_vb = self.executor._load_visual_bridge()
            with mock.patch.object(
                real_vb,
                "extract_last_frame",
                return_value={"image_path": str(bridge_img), "width": 1280, "height": 720},
            ):
                with mock.patch.object(self.executor, "_load_visual_bridge", return_value=real_vb):
                    report = self.executor.execute_cloud_render(
                        manifest_path,
                        engine="cloud_openai",
                        output_dir=out_dir,
                        api_key="test-openai-key",
                        client=fake_client,
                        vision_evaluator=fake_evaluator,
                        poll_interval=0.0,
                        max_poll_attempts=2,
                        state_path=state_path,
                        asset_registry_path=reg_path,
                    )

            self.assertEqual(report["overall_status"], "PASS")
            self.assertGreaterEqual(len(fake_client.submissions), 2)

            # Shot 01: no visual_handoff -> receives asset reference image + trigger_word
            shot1_payload = fake_client.submissions[0]
            self.assertEqual(shot1_payload.get("init_image_path"), str(ref_img))
            self.assertTrue(
                shot1_payload.get("prompt", "").startswith("young Vietnamese woman in beige blazer")
            )
            shot1_report = report["shots"][0]
            self.assertTrue(shot1_report.get("asset_reference_applied"))
            self.assertEqual(shot1_report.get("asset_reference_image"), str(ref_img))

            # Shot 02 (continuous): keeps Visual Bridge last_frame instead of asset reference
            shot2_payload = fake_client.submissions[1]
            self.assertEqual(
                (shot2_payload.get("visual_handoff") or {}).get("init_image_path"),
                str(bridge_img),
            )
            self.assertNotEqual(shot2_payload.get("init_image_path"), str(ref_img))
            shot2_report = report["shots"][1]
            self.assertTrue(shot2_report.get("visual_handoff_applied"))
            self.assertFalse(shot2_report.get("asset_reference_applied"))

    def test_shot1_prefers_staged_reference_and_spatial_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            scene_dir = tmp_path / "SCENE_002"
            self.composer.compose_scene(SCRIPT02_PATH, scene_dir, "both")
            manifest_path = scene_dir / "sequence-manifest.json"
            state_path = scene_dir / "sequence-state.json"

            ref_img = tmp_path / "CHAR_PROTAGONIST_01.png"
            ref_img.write_bytes(b"\x89PNG\r\n\x1a\nfake_char_ref")
            staged_img = tmp_path / "SCENE_002_SHOT_001_staged.png"
            staged_img.write_bytes(b"\x89PNG\r\n\x1a\nfake_staged_ref")
            bridge_img = tmp_path / "shot_001_last_frame.png"
            bridge_img.write_bytes(b"\x89PNG\r\n\x1a\nfake_bridge_last_frame")

            reg_path = tmp_path / "asset_registry.json"
            reg_path.write_text(
                json.dumps({
                    "ENV_CAFE_01": {
                        "asset_type": "environment",
                        "display_name": "Saigon Cafe",
                        "lighting_hint": "morning sunlight",
                    },
                    "CHAR_PROTAGONIST_01": {
                        "asset_type": "character",
                        "display_name": "Linh",
                        "reference_image_path": str(ref_img),
                        "trigger_word": "young Vietnamese woman in beige blazer",
                    },
                }),
                encoding="utf-8",
            )

            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["global_locks"]["characters"] = [
                {
                    "character_id": "CHAR_PROTAGONIST_01",
                    "role": "primary",
                    "reference_image_path": str(ref_img),
                    "trigger_word": "young Vietnamese woman in beige blazer",
                    "locked": True,
                }
            ]
            # Attach frame_casting to Shot 01
            shots_list = state["tracks"]["shots"]
            shot1_id = shots_list[0]["shot_id"]
            shots_list[0]["frame_casting"] = {
                "environment_id": "ENV_CAFE_01",
                "placements": [
                    {
                        "asset_id": "CHAR_PROTAGONIST_01",
                        "asset_type": "character",
                        "x_norm": 0.35,
                        "y_norm": 0.62,
                        "scale": 0.75,
                        "flip_x": False,
                        "z_order": 1,
                    }
                ],
                "staged_reference_path": str(staged_img),
            }
            state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

            fake_client = _FakeCloudClient()
            out_dir = tmp_path / "render_out"
            fake_evaluator = mock.MagicMock()
            fake_evaluator.evaluate.return_value = {
                "status": "PASS",
                "reason": "mocked QA pass",
                "confidence": 0.99,
            }

            real_vb = self.executor._load_visual_bridge()
            with mock.patch.object(
                real_vb,
                "extract_last_frame",
                return_value={"image_path": str(bridge_img), "width": 1280, "height": 720},
            ):
                with mock.patch.object(self.executor, "_load_visual_bridge", return_value=real_vb):
                    report = self.executor.execute_cloud_render(
                        manifest_path,
                        engine="cloud_openai",
                        output_dir=out_dir,
                        api_key="test-openai-key",
                        client=fake_client,
                        vision_evaluator=fake_evaluator,
                        poll_interval=0.0,
                        max_poll_attempts=2,
                        state_path=state_path,
                        asset_registry_path=reg_path,
                    )

            self.assertEqual(report["overall_status"], "PASS")
            shot1_payload = fake_client.submissions[0]
            self.assertEqual(shot1_payload.get("init_image_path"), str(staged_img))
            self.assertIn("Saigon Cafe", shot1_payload.get("prompt", ""))
            self.assertIn("Spatial staging:", shot1_payload.get("prompt", ""))
            self.assertTrue(report["shots"][0].get("staged_reference_applied"))

            # Shot 02 continuous still keeps visual_handoff
            shot2_payload = fake_client.submissions[1]
            self.assertEqual(
                (shot2_payload.get("visual_handoff") or {}).get("init_image_path"),
                str(bridge_img),
            )
            self.assertFalse(report["shots"][1].get("staged_reference_applied"))


if __name__ == "__main__":
    unittest.main()
