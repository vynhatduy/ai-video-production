#!/usr/bin/env python3
"""TDD unit tests for studio/chat_agent.py."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
AGENT_PATH = REPO / "studio" / "chat_agent.py"
COMPOSER_PATH = REPO / "composer" / "scene_composer.py"
STATE_MANAGER_PATH = REPO / "pipeline" / "state_manager.py"
SCRIPT02_PATH = REPO / "composer" / "examples" / "office-coffee-break.script.json"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestChatAgent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.composer = _load("scene_composer", COMPOSER_PATH)
        cls.sm = _load("state_manager", STATE_MANAGER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            cls.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
            cls.sample_state = cls.sm.build_sequence_state(out_dir / "sequence-manifest.json")

    def test_theme_patch_vietnamese(self):
        agent = _load("chat_agent", AGENT_PATH)
        res = agent.parse_chat_to_patches("Đổi sang theme quảng cáo", self.sample_state)
        self.assertTrue(res["matched"])
        self.assertEqual(res["ops"], [{"op": "apply_theme", "theme": "commercial-product"}])

    def test_shorten_sit_to_stand_event_duration(self):
        agent = _load("chat_agent", AGENT_PATH)
        res = agent.parse_chat_to_patches(
            "Rút ngắn hành động đứng dậy đi 0.2s", self.sample_state
        )
        self.assertTrue(res["matched"])
        self.assertEqual(len(res["ops"]), 1)
        op = res["ops"][0]
        self.assertEqual(op["op"], "update_event_duration")
        self.assertEqual(op["shot_id"], "SCENE_002_SHOT_001")
        self.assertEqual(op["delta_sec"], -0.2)
        self.assertIn("motion_id", op)

    def test_shorten_specific_shot_and_extend_walk(self):
        agent = _load("chat_agent", AGENT_PATH)
        res1 = agent.parse_chat_to_patches("Rút ngắn shot 2 đi 0.5s", self.sample_state)
        self.assertTrue(res1["matched"])
        self.assertEqual(res1["ops"][0]["op"], "update_event_duration")
        self.assertEqual(res1["ops"][0]["shot_id"], "SCENE_002_SHOT_002")
        self.assertEqual(res1["ops"][0]["delta_sec"], -0.5)

        res2 = agent.parse_chat_to_patches(
            "Kéo dài hành động bước đi thêm 0.4s", self.sample_state
        )
        self.assertTrue(res2["matched"])
        self.assertEqual(res2["ops"][0]["op"], "update_event_duration")
        self.assertEqual(res2["ops"][0]["delta_sec"], 0.4)

    def test_update_prop_kinematics_coffee_cup(self):
        agent = _load("chat_agent", AGENT_PATH)
        res = agent.parse_chat_to_patches("Đổi góc quay cốc 45 độ", self.sample_state)
        self.assertTrue(res["matched"])
        self.assertEqual(len(res["ops"]), 1)
        op = res["ops"][0]
        self.assertEqual(op["op"], "update_prop_kinematics")
        self.assertEqual(op["object_id"], "PROP_COFFEE_CUP_01")
        self.assertEqual(op["final_angle_deg"], 45.0)

    def test_update_pose_yaw_and_remove_audio(self):
        agent = _load("chat_agent", AGENT_PATH)
        res_yaw = agent.parse_chat_to_patches("Quay nhân vật 90 độ", self.sample_state)
        self.assertTrue(res_yaw["matched"])
        self.assertEqual(res_yaw["ops"][0]["op"], "update_pose_target")
        self.assertEqual(res_yaw["ops"][0]["yaw"], 90.0)

        res_aud = agent.parse_chat_to_patches("Xóa audio AUD_001", self.sample_state)
        self.assertTrue(res_aud["matched"])
        self.assertEqual(res_aud["ops"], [{"op": "remove_audio_cue", "audio_id": "AUD_001"}])

    def test_unrecognized_prompt_returns_empty_ops(self):
        agent = _load("chat_agent", AGENT_PATH)
        res = agent.parse_chat_to_patches("Xin chào bạn", self.sample_state)
        self.assertFalse(res["matched"])
        self.assertEqual(res["ops"], [])


if __name__ == "__main__":
    unittest.main()
