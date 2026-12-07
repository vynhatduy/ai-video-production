"""TDD tests for generation-adapter/drivers/audio_clients.py (v3.2.0)."""

import importlib.util
import os
import pathlib
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[3]
CLIENTS_PATH = REPO / "generation-adapter" / "drivers" / "audio_clients.py"


def load_audio_clients():
    spec = importlib.util.spec_from_file_location("audio_clients", CLIENTS_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_stream_response(status_code=200, chunks=(b"ID3", b"\x00\x01FAKE_MP3"), text=""):
    resp = mock.MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.iter_content.return_value = list(chunks)
    return resp


class TestCloudAudioClients(unittest.TestCase):
    def setUp(self):
        self.mod = load_audio_clients()

    def test_openai_tts_http_200_downloads_audio_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = pathlib.Path(tmp) / "raw" / "tts_01.mp3"
            client = self.mod.OpenAITTSClient(base_url="https://api.openai.com/v1")
            fake_resp = _fake_stream_response(200, chunks=(b"ID3", b"AUDIOBYTES"))

            with mock.patch.object(self.mod.requests, "post", return_value=fake_resp) as mock_post:
                saved = client.generate_and_download(
                    "Xin chào, tôi là nhân vật chính.",
                    out_path,
                    api_key="sk-test-openai",
                    voice="nova",
                )

            self.assertEqual(saved, out_path)
            self.assertTrue(out_path.is_file())
            self.assertEqual(out_path.read_bytes(), b"ID3AUDIOBYTES")
            mock_post.assert_called_once()
            self.assertEqual(mock_post.call_args.args[0], "https://api.openai.com/v1/audio/speech")
            kwargs = mock_post.call_args.kwargs
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer sk-test-openai")
            self.assertEqual(kwargs["json"]["voice"], "nova")
            self.assertEqual(kwargs["json"]["input"], "Xin chào, tôi là nhân vật chính.")

    def test_openai_tts_http_401_raises_auth_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = pathlib.Path(tmp) / "tts_fail.mp3"
            client = self.mod.OpenAITTSClient()
            fake_resp = _fake_stream_response(401, text="Invalid API key")

            with mock.patch.object(self.mod.requests, "post", return_value=fake_resp):
                with self.assertRaises(self.mod.AudioAuthError):
                    client.generate_and_download("Hello", out_path, api_key="bad-key")

            self.assertFalse(out_path.exists())

    def test_elevenlabs_sfx_http_200_downloads_audio_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = pathlib.Path(tmp) / "raw" / "sfx_door.mp3"
            client = self.mod.ElevenLabsSFXClient(base_url="https://api.elevenlabs.io/v1")
            fake_resp = _fake_stream_response(200, chunks=(b"SFX", b"DATA123"))

            with mock.patch.object(self.mod.requests, "post", return_value=fake_resp) as mock_post:
                saved = client.generate_and_download(
                    "Heavy wooden office door creaking open",
                    out_path,
                    api_key="el-test-key",
                    duration_seconds=1.5,
                )

            self.assertEqual(saved, out_path)
            self.assertTrue(out_path.is_file())
            self.assertEqual(out_path.read_bytes(), b"SFXDATA123")
            mock_post.assert_called_once()
            self.assertEqual(mock_post.call_args.args[0], "https://api.elevenlabs.io/v1/sound-generation")
            kwargs = mock_post.call_args.kwargs
            self.assertEqual(kwargs["headers"]["xi-api-key"], "el-test-key")
            self.assertEqual(kwargs["json"]["text"], "Heavy wooden office door creaking open")
            self.assertAlmostEqual(kwargs["json"]["duration_seconds"], 1.5)

    def test_elevenlabs_sfx_http_401_raises_auth_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = pathlib.Path(tmp) / "sfx_fail.mp3"
            client = self.mod.ElevenLabsSFXClient()
            fake_resp = _fake_stream_response(401, text="Unauthorized")

            with mock.patch.object(self.mod.requests, "post", return_value=fake_resp):
                with self.assertRaises(self.mod.AudioAuthError):
                    client.generate_and_download("Footsteps", out_path, api_key="bad-key")

            self.assertFalse(out_path.exists())

    def test_missing_api_key_raises_auth_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {}, clear=True):
                tts = self.mod.OpenAITTSClient()
                sfx = self.mod.ElevenLabsSFXClient()
                with self.assertRaises(self.mod.AudioAuthError):
                    tts.generate_and_download("Hi", pathlib.Path(tmp) / "a.mp3")
                with self.assertRaises(self.mod.AudioAuthError):
                    sfx.generate_and_download("Boom", pathlib.Path(tmp) / "b.mp3")


if __name__ == "__main__":
    unittest.main()
