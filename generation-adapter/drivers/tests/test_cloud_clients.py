"""TDD tests for generation-adapter/drivers/cloud_clients.py.

Tests:
- KlingAPIClient & WanAPIClient submit_task (HTTP 200 -> task_id)
- HTTP 401 -> CloudAuthError (no retry)
- Timeout -> retry logic up to max_retries, then succeeds or raises CloudTimeoutError
- poll_task_status -> normalized states (queued, running, completed, failed), progress %, video_url
- download_video -> chunked stream download to local .mp4 file
"""

import importlib.util
import pathlib
import tempfile
import unittest
from unittest import mock

import requests

REPO = pathlib.Path(__file__).resolve().parents[3]
CLOUD_CLIENTS_PATH = REPO / "generation-adapter" / "drivers" / "cloud_clients.py"


def load_cloud_clients():
    if not CLOUD_CLIENTS_PATH.is_file():
        raise ModuleNotFoundError(f"cloud_clients.py not found at {CLOUD_CLIENTS_PATH}")
    spec = importlib.util.spec_from_file_location("cloud_clients", CLOUD_CLIENTS_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _mock_response(status_code=200, json_data=None, chunks=None, text=""):
    resp = mock.MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.text = text
    if json_data is not None:
        resp.json.return_value = json_data
    if chunks is not None:
        resp.iter_content.return_value = iter(chunks)
    resp.__enter__ = mock.MagicMock(return_value=resp)
    resp.__exit__ = mock.MagicMock(return_value=False)
    return resp


class TestCloudClients(unittest.TestCase):
    def setUp(self):
        self.mod = load_cloud_clients()

    def test_kling_submit_task_http_200(self):
        session = mock.MagicMock(spec=requests.Session)
        session.post.return_value = _mock_response(
            200, json_data={"code": 0, "data": {"task_id": "kling_task_123"}}
        )
        client = self.mod.KlingAPIClient(
            base_url="https://api.kling.example", session=session, backoff_sec=0
        )
        task_id = client.submit_task({"model": "kling", "shot_id": "S01"}, "kling-secret")
        self.assertEqual(task_id, "kling_task_123")
        session.post.assert_called_once()
        _, kwargs = session.post.call_args
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer kling-secret")

    def test_wan_submit_task_http_200(self):
        session = mock.MagicMock(spec=requests.Session)
        session.post.return_value = _mock_response(
            200, json_data={"output": {"task_id": "wan_task_456"}}
        )
        client = self.mod.WanAPIClient(
            base_url="https://api.wan.example", session=session, backoff_sec=0
        )
        task_id = client.submit_task({"model": "wan-controlnet", "shot_id": "S01"}, "wan-secret")
        self.assertEqual(task_id, "wan_task_456")
        session.post.assert_called_once()

    def test_http_401_raises_auth_error_without_retry(self):
        session = mock.MagicMock(spec=requests.Session)
        session.post.return_value = _mock_response(401, text="Unauthorized")
        client = self.mod.KlingAPIClient(
            base_url="https://api.kling.example", session=session, max_retries=3, backoff_sec=0
        )
        with self.assertRaises(self.mod.CloudAuthError) as ctx:
            client.submit_task({"shot_id": "S01"}, "bad-key")
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertEqual(session.post.call_count, 1)

    def test_empty_api_key_raises_auth_error(self):
        client = self.mod.KlingAPIClient(base_url="https://api.kling.example", backoff_sec=0)
        with self.assertRaises(self.mod.CloudAuthError):
            client.submit_task({"shot_id": "S01"}, "")

    def test_timeout_retries_then_succeeds(self):
        session = mock.MagicMock(spec=requests.Session)
        session.post.side_effect = [
            requests.exceptions.Timeout("read timed out"),
            requests.exceptions.Timeout("read timed out"),
            _mock_response(200, json_data={"task_id": "kling_retry_ok"}),
        ]
        client = self.mod.KlingAPIClient(
            base_url="https://api.kling.example", session=session, max_retries=3, backoff_sec=0
        )
        task_id = client.submit_task({"shot_id": "S01"}, "kling-secret")
        self.assertEqual(task_id, "kling_retry_ok")
        self.assertEqual(session.post.call_count, 3)

    def test_timeout_exhausted_raises_cloud_timeout_error(self):
        session = mock.MagicMock(spec=requests.Session)
        session.post.side_effect = requests.exceptions.Timeout("timed out")
        client = self.mod.WanAPIClient(
            base_url="https://api.wan.example", session=session, max_retries=2, backoff_sec=0
        )
        with self.assertRaises(self.mod.CloudTimeoutError):
            client.submit_task({"shot_id": "S01"}, "wan-secret")
        self.assertEqual(session.post.call_count, 2)

    def test_poll_task_status_normalizes_states_and_extracts_video_url(self):
        session = mock.MagicMock(spec=requests.Session)
        session.get.side_effect = [
            _mock_response(200, json_data={"status": "submitted", "progress": 0}),
            _mock_response(200, json_data={"status": "processing", "progress": 45}),
            _mock_response(
                200,
                json_data={
                    "status": "succeed",
                    "progress": 100,
                    "data": {"task_result": {"videos": [{"url": "https://cdn.example/shot1.mp4"}]}},
                },
            ),
            _mock_response(200, json_data={"status": "failed", "error": "NSFW blocked"}),
        ]
        client = self.mod.KlingAPIClient(
            base_url="https://api.kling.example", session=session, backoff_sec=0
        )
        st1 = client.poll_task_status("t1", "key")
        self.assertEqual(st1["status"], "queued")
        self.assertEqual(st1["progress"], 0)
        self.assertIsNone(st1["video_url"])

        st2 = client.poll_task_status("t1", "key")
        self.assertEqual(st2["status"], "running")
        self.assertEqual(st2["progress"], 45)

        st3 = client.poll_task_status("t1", "key")
        self.assertEqual(st3["status"], "completed")
        self.assertEqual(st3["progress"], 100)
        self.assertEqual(st3["video_url"], "https://cdn.example/shot1.mp4")

        st4 = client.poll_task_status("t1", "key")
        self.assertEqual(st4["status"], "failed")
        self.assertEqual(st4["error"], "NSFW blocked")

    def test_download_video_streams_chunks_to_file(self):
        session = mock.MagicMock(spec=requests.Session)
        session.get.return_value = _mock_response(
            200, chunks=[b"\x00\x00\x00\x18ftyp", b"mp42", b""]
        )
        client = self.mod.WanAPIClient(
            base_url="https://api.wan.example", session=session, backoff_sec=0
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "sub" / "shot-001.mp4"
            res = client.download_video("https://cdn.example/shot-001.mp4", out)
            self.assertEqual(res, out)
            self.assertTrue(out.is_file())
            self.assertEqual(out.read_bytes(), b"\x00\x00\x00\x18ftypmp42")
            session.get.assert_called_once()
            self.assertTrue(session.get.call_args.kwargs.get("stream"))

    def test_openai_sora_client_submit_poll_download(self):
        session = mock.MagicMock(spec=requests.Session)
        session.post.return_value = _mock_response(200, json_data={"id": "vid_sora_001"})
        session.get.side_effect = [
            _mock_response(200, json_data={"id": "vid_sora_001", "status": "in_progress", "progress": 60}),
            _mock_response(200, json_data={"id": "vid_sora_001", "status": "completed", "progress": 100}),
            _mock_response(200, chunks=[b"\x00\x00\x00\x18ftyp", b"sora2mp4"]),
        ]
        client = self.mod.OpenAISoraClient(
            base_url="https://api.openai.example/v1", session=session, backoff_sec=0
        )
        task_id = client.submit_task(
            {
                "model": "kling",
                "prompt": "A cinematic astronaut walking on Mars",
                "duration_sec": 5,
                "init_image_path": "/tmp/prev_last_frame.png",
            },
            api_key="sk-sora-test",
        )
        self.assertEqual(task_id, "vid_sora_001")
        post_kwargs = session.post.call_args.kwargs
        self.assertEqual(post_kwargs["json"]["model"], "sora-2")
        self.assertEqual(post_kwargs["json"]["input_reference"], "/tmp/prev_last_frame.png")
        self.assertEqual(post_kwargs["headers"]["Authorization"], "Bearer sk-sora-test")

        st1 = client.poll_task_status(task_id, "sk-sora-test")
        self.assertEqual(st1["status"], "running")
        self.assertEqual(st1["progress"], 60)

        st2 = client.poll_task_status(task_id, "sk-sora-test")
        self.assertEqual(st2["status"], "completed")
        self.assertEqual(st2["progress"], 100)
        self.assertEqual(st2["video_url"], "https://api.openai.example/v1/videos/vid_sora_001/content")

        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "sora_shot.mp4"
            res = client.download_video(task_id, out, api_key="sk-sora-test")
            self.assertEqual(res, out)
            self.assertEqual(out.read_bytes(), b"\x00\x00\x00\x18ftypsora2mp4")

    def test_openai_sora_client_401_fail_fast_and_429_retry(self):
        session = mock.MagicMock(spec=requests.Session)
        session.post.return_value = _mock_response(401, text="Unauthorized")
        client = self.mod.OpenAISoraClient(
            base_url="https://api.openai.example/v1", session=session, backoff_sec=0
        )
        with self.assertRaises(self.mod.CloudAuthError):
            client.submit_task({"prompt": "test"}, api_key="bad-key")
        self.assertEqual(session.post.call_count, 1)

        session.post.reset_mock()
        session.post.side_effect = [
            _mock_response(429, text="rate limited"),
            _mock_response(200, json_data={"id": "vid_retry_ok"}),
        ]
        client2 = self.mod.OpenAISoraClient(
            base_url="https://api.openai.example/v1",
            session=session,
            max_retries=3,
            backoff_sec=0,
        )
        self.assertEqual(client2.submit_task({"prompt": "retry"}, api_key="sk-ok"), "vid_retry_ok")
        self.assertEqual(session.post.call_count, 2)


if __name__ == "__main__":
    unittest.main()
