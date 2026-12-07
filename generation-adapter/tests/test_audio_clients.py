#!/usr/bin/env python3
"""Unit tests for generation-adapter/drivers/audio_clients.py (TDD)."""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
AUDIO_CLIENTS_PATH = REPO / "generation-adapter" / "drivers" / "audio_clients.py"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestMusicGenClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ac = _load("audio_clients", AUDIO_CLIENTS_PATH)

    def test_musicgen_generate_and_download_http_200(self):
        client = self.ac.MusicGenClient(base_url="https://api.suno.ai/v1")
        fake_resp = mock.MagicMock()
        fake_resp.status_code = 200
        fake_resp.iter_content.return_value = [b"ID3", b"FAKE_MP3_BGM_BYTES"]

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "bgm_01.mp3"
            with mock.patch.object(self.ac.requests, "post", return_value=fake_resp) as post_mock:
                result = client.generate_and_download(
                    "Upbeat lo-fi office ambient groove",
                    out_path,
                    api_key="music-test-key",
                    duration_seconds=5.75,
                    instrumental=True,
                )

            self.assertEqual(result, out_path)
            self.assertTrue(out_path.is_file())
            self.assertEqual(out_path.read_bytes(), b"ID3FAKE_MP3_BGM_BYTES")
            post_mock.assert_called_once()
            call_args, call_kwargs = post_mock.call_args
            self.assertEqual(call_args[0], "https://api.suno.ai/v1/music/generate")
            self.assertEqual(call_kwargs["headers"]["Authorization"], "Bearer music-test-key")
            self.assertEqual(call_kwargs["json"]["prompt"], "Upbeat lo-fi office ambient groove")
            self.assertTrue(call_kwargs["json"]["instrumental"])
            self.assertAlmostEqual(call_kwargs["json"]["duration_seconds"], 5.75, places=2)

    def test_musicgen_missing_api_key_raises_auth_error(self):
        client = self.ac.MusicGenClient()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(self.ac.AudioAuthError):
                    client.generate_and_download("Ambient pad", Path(tmp) / "bgm.mp3")

    def test_musicgen_empty_prompt_raises_value_error(self):
        client = self.ac.MusicGenClient()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                client.generate_and_download("   ", Path(tmp) / "bgm.mp3", api_key="music-test-key")


if __name__ == "__main__":
    unittest.main()
