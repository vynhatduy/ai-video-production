"""TDD tests for generation-adapter/drivers/lipsync_clients.py (v3.4.0)."""

import importlib.util
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import requests

REPO = pathlib.Path(__file__).resolve().parents[3]
CLIENTS_PATH = REPO / "generation-adapter" / "drivers" / "lipsync_clients.py"


def load_lipsync_clients():
    spec = importlib.util.spec_from_file_location("lipsync_clients", CLIENTS_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_json_response(status_code=200, payload=None, text=""):
    resp = mock.MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.headers = {"Content-Type": "application/json"}
    resp.json.return_value = payload or {}
    return resp


def _fake_stream_response(status_code=200, chunks=(b"FTYPMP4", b"SYNCED_DATA"), content_type="video/mp4"):
    resp = mock.MagicMock()
    resp.status_code = status_code
    resp.text = ""
    resp.headers = {"Content-Type": content_type}
    resp.iter_content.return_value = list(chunks)
    return resp


class TestSyncLabsClient(unittest.TestCase):
    def test_sync_200_json_video_url_downloads_and_caches(self):
        mod = load_lipsync_clients()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            vid = tmp_p / "SCENE_001_SHOT_002.mp4"
            aud = tmp_p / "tts_002.wav"
            vid.write_bytes(b"RAW_VIDEO_BYTES")
            aud.write_bytes(b"RIFF_WAV_BYTES")
            out_path = tmp_p / "raw" / "SCENE_001_SHOT_002_lipsync.mp4"

            client = mod.SyncLabsClient(base_url="https://api.synclabs.so/v2")
            post_resp = _fake_json_response(200, {"id": "sync-1", "video_url": "https://cdn.sync.so/out.mp4"})
            get_resp = _fake_stream_response(200, chunks=(b"MP4_", b"LIPSYNC_OK"))

            with mock.patch.object(mod.requests, "post", return_value=post_resp) as mock_post, \
                 mock.patch.object(mod.requests, "get", return_value=get_resp) as mock_get:
                result = client.sync(vid, aud, output_path=out_path, api_key="sync-secret")

            self.assertEqual(result, out_path)
            self.assertTrue(out_path.is_file())
            self.assertEqual(out_path.read_bytes(), b"MP4_LIPSYNC_OK")
            mock_post.assert_called_once()
            self.assertEqual(mock_post.call_args.args[0], "https://api.synclabs.so/v2/lipsync")
            self.assertEqual(mock_post.call_args.kwargs["headers"]["x-api-key"], "sync-secret")
            mock_get.assert_called_once_with("https://cdn.sync.so/out.mp4", stream=True, timeout=client.timeout_sec)

            # Second call with identical video + audio hits cache without HTTP calls
            with mock.patch.object(mod.requests, "post") as mock_post_2, \
                 mock.patch.object(mod.requests, "get") as mock_get_2:
                cached = client.sync(vid, aud, output_path=out_path, api_key="sync-secret")
            self.assertEqual(cached, out_path)
            mock_post_2.assert_not_called()
            mock_get_2.assert_not_called()

            # Modifying audio invalidates cache and triggers a new API call
            aud.write_bytes(b"RIFF_WAV_BYTES_V2")
            post_resp_2 = _fake_json_response(200, {"video_url": "https://cdn.sync.so/out_v2.mp4"})
            get_resp_2 = _fake_stream_response(200, chunks=(b"MP4_V2",))
            with mock.patch.object(mod.requests, "post", return_value=post_resp_2) as mock_post_3, \
                 mock.patch.object(mod.requests, "get", return_value=get_resp_2):
                updated = client.sync(vid, aud, output_path=out_path, api_key="sync-secret")
            self.assertEqual(updated, out_path)
            self.assertEqual(out_path.read_bytes(), b"MP4_V2")
            mock_post_3.assert_called_once()

    def test_sync_200_async_poll_until_completed(self):
        mod = load_lipsync_clients()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            vid = tmp_p / "shot.mp4"
            aud = tmp_p / "tts.wav"
            vid.write_bytes(b"V")
            aud.write_bytes(b"A")
            out_path = tmp_p / "shot_lipsync.mp4"

            client = mod.SyncLabsClient(base_url="https://api.synclabs.so/v2", poll_interval=0.0)
            submit_resp = _fake_json_response(200, {"id": "job-42", "status": "queued"})
            poll_running = _fake_json_response(200, {"id": "job-42", "status": "processing"})
            poll_done = _fake_json_response(200, {"id": "job-42", "status": "completed", "video_url": "https://cdn.sync.so/job42.mp4"})
            dl_resp = _fake_stream_response(200, chunks=(b"POLL_OK",))

            with mock.patch.object(mod.requests, "post", return_value=submit_resp), \
                 mock.patch.object(mod.requests, "get", side_effect=[poll_running, poll_done, dl_resp]) as mock_get:
                saved = client.sync(vid, aud, output_path=out_path, api_key="sync-key")

            self.assertEqual(saved, out_path)
            self.assertEqual(out_path.read_bytes(), b"POLL_OK")
            self.assertEqual(mock_get.call_count, 3)

    def test_sync_200_direct_binary_stream(self):
        mod = load_lipsync_clients()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            vid = tmp_p / "shot.mp4"
            aud = tmp_p / "tts.wav"
            vid.write_bytes(b"V")
            aud.write_bytes(b"A")
            out_path = tmp_p / "shot_lipsync.mp4"

            client = mod.SyncLabsClient()
            post_resp = _fake_stream_response(200, chunks=(b"DIRECT_", b"VIDEO"), content_type="video/mp4")

            with mock.patch.object(mod.requests, "post", return_value=post_resp):
                saved = client.sync(vid, aud, output_path=out_path, api_key="sync-key")

            self.assertEqual(saved, out_path)
            self.assertEqual(out_path.read_bytes(), b"DIRECT_VIDEO")

    def test_missing_api_key_raises_auth_error(self):
        mod = load_lipsync_clients()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            vid = tmp_p / "shot.mp4"
            aud = tmp_p / "tts.wav"
            vid.write_bytes(b"V")
            aud.write_bytes(b"A")
            client = mod.SyncLabsClient()
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(mod.LipSyncAuthError):
                    client.sync(vid, aud, output_path=tmp_p / "out_lipsync.mp4")

    def test_http_401_raises_auth_error(self):
        mod = load_lipsync_clients()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            vid = tmp_p / "shot.mp4"
            aud = tmp_p / "tts.wav"
            vid.write_bytes(b"V")
            aud.write_bytes(b"A")
            client = mod.SyncLabsClient()
            resp = _fake_json_response(401, text="Unauthorized")
            with mock.patch.object(mod.requests, "post", return_value=resp):
                with self.assertRaises(mod.LipSyncAuthError):
                    client.sync(vid, aud, output_path=tmp_p / "out_lipsync.mp4", api_key="bad-key")

    def test_http_500_raises_api_error(self):
        mod = load_lipsync_clients()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            vid = tmp_p / "shot.mp4"
            aud = tmp_p / "tts.wav"
            vid.write_bytes(b"V")
            aud.write_bytes(b"A")
            client = mod.SyncLabsClient()
            resp = _fake_json_response(500, text="Internal Server Error")
            with mock.patch.object(mod.requests, "post", return_value=resp):
                with self.assertRaises(mod.LipSyncAPIError) as ctx:
                    client.sync(vid, aud, output_path=tmp_p / "out_lipsync.mp4", api_key="k")
            self.assertEqual(ctx.exception.status_code, 500)

    def test_timeout_retries_and_raises(self):
        mod = load_lipsync_clients()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            vid = tmp_p / "shot.mp4"
            aud = tmp_p / "tts.wav"
            vid.write_bytes(b"V")
            aud.write_bytes(b"A")
            client = mod.SyncLabsClient(max_retries=2, backoff_sec=0.0)
            with mock.patch.object(mod.requests, "post", side_effect=requests.Timeout("timed out")) as mock_post:
                with self.assertRaises(mod.LipSyncTimeoutError):
                    client.sync(vid, aud, output_path=tmp_p / "out_lipsync.mp4", api_key="k")
            self.assertEqual(mock_post.call_count, 2)


if __name__ == "__main__":
    unittest.main()
