#!/usr/bin/env python3
"""TDD unit tests for studio/config_manager.py."""
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent.parent
CONFIG_MGR_PATH = REPO / "studio" / "config_manager.py"


def _load_config_manager():
    spec = importlib.util.spec_from_file_location("config_manager", CONFIG_MGR_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestConfigManager(unittest.TestCase):
    def test_load_settings_masks_secrets_and_never_exposes_raw(self) -> None:
        cm = _load_config_manager()
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "LLM_API_KEY=sk-proj-supersecret9876\n"
                "COMFYUI_URL=http://127.0.0.1:8188\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                res = cm.load_settings(env_path=env_file)

        self.assertIn("groups", res)
        self.assertGreaterEqual(res["configured_keys_count"], 1)
        flat = {
            f["key"]: f
            for g in res["groups"]
            for f in g["fields"]
        }
        llm_key = flat["LLM_API_KEY"]
        self.assertTrue(llm_key["secret"])
        self.assertTrue(llm_key["is_set"])
        self.assertNotIn("supersecret9876", str(res))
        self.assertIn("••••", llm_key["masked_value"])
        self.assertTrue(llm_key["masked_value"].endswith("9876"))

        kling_key = flat["KLING_API_KEY"]
        self.assertFalse(kling_key["is_set"])
        self.assertEqual(kling_key["masked_value"], "")

        comfy = flat["COMFYUI_URL"]
        self.assertFalse(comfy["secret"])
        self.assertEqual(comfy["value"], "http://127.0.0.1:8188")

    def test_save_settings_atomic_preserves_comments_and_other_vars(self) -> None:
        cm = _load_config_manager()
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "# Keep this header comment\n"
                "CUSTOM_UNRELATED_VAR=keep_me\n"
                "LLM_API_KEY=sk-old-key-1111\n"
                "LLM_MODEL=gpt-4o-mini\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                cm.save_settings(
                    {"LLM_MODEL": "gpt-4o", "COMFYUI_URL": "http://localhost:8189"},
                    env_path=env_file,
                )
                content = env_file.read_text(encoding="utf-8")
                self.assertIn("# Keep this header comment", content)
                self.assertIn("CUSTOM_UNRELATED_VAR=keep_me", content)
                self.assertIn("LLM_API_KEY=sk-old-key-1111", content)
                self.assertIn("LLM_MODEL=gpt-4o", content)
                self.assertIn("COMFYUI_URL=http://localhost:8189", content)
                # Hot-reload check
                self.assertEqual(os.environ.get("LLM_MODEL"), "gpt-4o")
                self.assertEqual(os.environ.get("COMFYUI_URL"), "http://localhost:8189")

    def test_save_settings_preserves_secret_on_empty_or_masked_and_clears_via_clear_keys(self) -> None:
        cm = _load_config_manager()
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "LLM_API_KEY=sk-real-secret-4321\n"
                "KLING_API_KEY=kling-secret-8888\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ,
                {"LLM_API_KEY": "sk-real-secret-4321", "KLING_API_KEY": "kling-secret-8888"},
                clear=True,
            ):
                # Sending empty string or masked string must NOT overwrite existing secret
                res = cm.save_settings(
                    {
                        "LLM_API_KEY": "",
                        "KLING_API_KEY": "kli••••8888",
                    },
                    env_path=env_file,
                )
                content = env_file.read_text(encoding="utf-8")
                self.assertIn("LLM_API_KEY=sk-real-secret-4321", content)
                self.assertIn("KLING_API_KEY=kling-secret-8888", content)
                self.assertEqual(os.environ.get("LLM_API_KEY"), "sk-real-secret-4321")

                # Clearing via clear_keys removes from .env and os.environ
                res2 = cm.save_settings(
                    {},
                    env_path=env_file,
                    clear_keys=["KLING_API_KEY"],
                )
                content2 = env_file.read_text(encoding="utf-8")
                self.assertNotIn("kling-secret-8888", content2)
                self.assertIsNone(os.environ.get("KLING_API_KEY"))
                flat2 = {f["key"]: f for g in res2["groups"] for f in g["fields"]}
                self.assertFalse(flat2["KLING_API_KEY"]["is_set"])
                self.assertTrue(flat2["LLM_API_KEY"]["is_set"])

    def test_test_connection_comfyui_and_llm(self) -> None:
        cm = _load_config_manager()

        class _FakeResp:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return b'{"system": {"os": "posix"}}'

        with tempfile.TemporaryDirectory() as tmp:
            empty_env = Path(tmp) / ".env"
            empty_env.write_text("", encoding="utf-8")

            with mock.patch("urllib.request.urlopen", return_value=_FakeResp()):
                ok_res = cm.test_connection(
                    "comfyui",
                    {"COMFYUI_URL": "http://127.0.0.1:8188"},
                    env_path=empty_env,
                )
                self.assertTrue(ok_res["ok"])

            with mock.patch("urllib.request.urlopen", side_effect=OSError("Connection refused")):
                fail_res = cm.test_connection(
                    "comfyui",
                    {"COMFYUI_URL": "http://127.0.0.1:8188"},
                    env_path=empty_env,
                )
                self.assertFalse(fail_res["ok"])

            with mock.patch.dict(
                os.environ,
                {"LLM_API_KEY": "sk-123456", "LLM_BASE_URL": "https://api.openai.com/v1"},
                clear=True,
            ):
                llm_ok = cm.test_connection("llm", env_path=empty_env)
                self.assertTrue(llm_ok["ok"])

            with mock.patch.dict(os.environ, {}, clear=True):
                llm_fail = cm.test_connection("llm", env_path=empty_env)
                self.assertFalse(llm_fail["ok"])

    def test_resolve_api_key_fallback_and_unified_ready(self) -> None:
        cm = _load_config_manager()
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text("OPENAI_API_KEY=sk-unified-only-9999\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-unified-only-9999"}, clear=True):
                self.assertEqual(cm.resolve_api_key("LLM_API_KEY"), "sk-unified-only-9999")
                settings = cm.load_settings(env_path=env_path)
                self.assertTrue(settings["unified_ready"])

            with mock.patch.dict(
                os.environ,
                {"LLM_API_KEY": "sk-custom-llm", "OPENAI_API_KEY": "sk-unified-only-9999"},
                clear=True,
            ):
                self.assertEqual(cm.resolve_api_key("LLM_API_KEY"), "sk-custom-llm")

            env_empty = Path(tmp) / ".env.empty"
            env_empty.write_text("", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(cm.resolve_api_key("LLM_API_KEY"), "")
                self.assertFalse(cm.load_settings(env_path=env_empty)["unified_ready"])

    def test_fetch_available_models_categorizes_and_sorts(self) -> None:
        cm = _load_config_manager()
        fake_resp = mock.MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "data": [
                {"id": "sora-2"},
                {"id": "gpt-4o-mini"},
                {"id": "gpt-image-1"},
                {"id": "dall-e-3"},
                {"id": "text-embedding-3-small"},
                {"id": "gpt-4o-mini"},  # duplicate should be deduplicated
            ]
        }
        with mock.patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "sk-test-models-123",
                "OPENAI_BASE_URL": "https://api.openai.com/v1",
                "OPENAI_IMAGE_MODEL": "gpt-image-1",
                "OPENAI_SVG_MODEL": "gpt-4o-mini",
                "OPENAI_VIDEO_MODEL": "sora-2",
                "LLM_MODEL": "gpt-4o-mini",
            },
            clear=True,
        ):
            with mock.patch("requests.get", return_value=fake_resp) as mock_get:
                res = cm.fetch_available_models(provider="openai")

        self.assertTrue(res["ok"])
        self.assertEqual(res["provider"], "openai")
        self.assertEqual(res["total"], 5)
        self.assertEqual(
            res["all_models"],
            ["dall-e-3", "gpt-4o-mini", "gpt-image-1", "sora-2", "text-embedding-3-small"],
        )
        self.assertEqual(res["categorized"]["image"], ["dall-e-3", "gpt-image-1"])
        self.assertEqual(res["categorized"]["svg_chat"], ["gpt-4o-mini"])
        self.assertEqual(res["categorized"]["video"], ["sora-2"])
        self.assertEqual(res["selected"]["OPENAI_IMAGE_MODEL"], "gpt-image-1")
        self.assertEqual(res["selected"]["OPENAI_SVG_MODEL"], "gpt-4o-mini")
        mock_get.assert_called_once()
        self.assertEqual(mock_get.call_args[0][0], "https://api.openai.com/v1/models")

    def test_fetch_available_models_missing_key_and_errors(self) -> None:
        cm = _load_config_manager()
        with mock.patch.dict(os.environ, {}, clear=True):
            missing = cm.fetch_available_models(provider="openai", api_key="sk-••••1234")
            self.assertFalse(missing["ok"])
            self.assertEqual(missing["error_code"], "missing_key")
            self.assertEqual(missing["all_models"], [])
            self.assertEqual(missing["categorized"], {"image": [], "svg_chat": [], "video": []})

        unauth_resp = mock.MagicMock()
        unauth_resp.status_code = 401
        unauth_resp.text = "Invalid API key"
        with mock.patch("requests.get", return_value=unauth_resp):
            unauth = cm.fetch_available_models(
                provider="llm",
                api_key="sk-bad",
                base_url="https://proxy.example.com/v1/",
            )
            self.assertFalse(unauth["ok"])
            self.assertEqual(unauth["error_code"], "unauthorized")


if __name__ == "__main__":
    unittest.main()
