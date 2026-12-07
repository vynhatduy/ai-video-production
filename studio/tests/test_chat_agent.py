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

    def test_load_llm_config_from_dotenv_and_env_override(self):
        import os
        from unittest import mock

        agent = _load("chat_agent", AGENT_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                'LLM_API_KEY="sk-from-dotenv"\n'
                "LLM_BASE_URL=https://example.invalid/v1\n"
                "LLM_MODEL=gpt-4o-mini\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                cfg = agent.load_llm_config(env_path=env_file)
                self.assertEqual(cfg["api_key"], "sk-from-dotenv")
                self.assertEqual(cfg["base_url"], "https://example.invalid/v1")
                self.assertEqual(cfg["model"], "gpt-4o-mini")

            with mock.patch.dict(os.environ, {"LLM_API_KEY": "sk-from-env"}, clear=True):
                cfg2 = agent.load_llm_config(env_path=env_file)
                self.assertEqual(cfg2["api_key"], "sk-from-env")
                self.assertEqual(cfg2["base_url"], "https://example.invalid/v1")

    def test_call_llm_for_patches_mock_http(self):
        import json as _json
        from unittest import mock

        agent = _load("chat_agent", AGENT_PATH)
        fake_ops = [
            {
                "op": "update_event_duration",
                "shot_id": "SCENE_002_SHOT_001",
                "motion_id": "MOT_001",
                "delta_sec": 0.3,
            }
        ]
        fake_resp = mock.MagicMock()
        fake_resp.status_code = 200
        fake_resp.raise_for_status.return_value = None
        fake_resp.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": "```json\n" + _json.dumps(fake_ops) + "\n```"
                    }
                }
            ]
        }

        with mock.patch("requests.post", return_value=fake_resp) as m_post:
            ops = agent.call_llm_for_patches(
                "Kéo dài hành động đầu thêm 0.3s",
                self.sample_state,
                config={
                    "api_key": "sk-test-123",
                    "base_url": "https://mock.llm.local/v1",
                    "model": "gpt-4o-mini",
                },
            )
        self.assertEqual(ops, fake_ops)
        m_post.assert_called_once()
        call_url = m_post.call_args[0][0]
        self.assertEqual(call_url, "https://mock.llm.local/v1/chat/completions")
        sent_json = m_post.call_args[1]["json"]
        sys_msg = sent_json["messages"][0]["content"]
        self.assertIn("update_event_duration", sys_msg)
        self.assertIn("apply_theme", sys_msg)

    def test_parse_chat_uses_llm_when_key_present_and_falls_back_on_error(self):
        import json as _json
        import os
        from unittest import mock

        agent = _load("chat_agent", AGENT_PATH)
        fake_ops = [{"op": "apply_theme", "theme": "cinematic-atmospheric"}]
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_resp.json.return_value = {
            "choices": [{"message": {"content": _json.dumps(fake_ops)}}]
        }

        with mock.patch.dict(os.environ, {"LLM_API_KEY": "sk-live-mock"}, clear=True):
            with mock.patch("requests.post", return_value=fake_resp):
                res = agent.parse_chat_to_patches(
                    "Cho cảnh có không khí điện ảnh hơn", self.sample_state
                )
        self.assertTrue(res["matched"])
        self.assertEqual(res["ops"], fake_ops)
        self.assertEqual(res.get("provider"), "llm")

        # Fallback when LLM request fails
        with mock.patch.dict(os.environ, {"LLM_API_KEY": "sk-live-mock"}, clear=True):
            with mock.patch("requests.post", side_effect=RuntimeError("network down")):
                res_fb = agent.parse_chat_to_patches(
                    "Đổi sang theme quảng cáo", self.sample_state
                )
        self.assertTrue(res_fb["matched"])
        self.assertEqual(res_fb["ops"], [{"op": "apply_theme", "theme": "commercial-product"}])
        self.assertEqual(res_fb.get("provider"), "rule_based")


if __name__ == "__main__":
    unittest.main()
