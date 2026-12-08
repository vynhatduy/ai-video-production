"""TDD tests for generation-adapter/drivers/resilience.py and cloud_clients RetryPolicy integration."""

import importlib.util
import pathlib
import unittest
from unittest import mock

import requests

REPO = pathlib.Path(__file__).resolve().parents[3]
RESILIENCE_PATH = REPO / "generation-adapter" / "drivers" / "resilience.py"
CLOUD_CLIENTS_PATH = REPO / "generation-adapter" / "drivers" / "cloud_clients.py"


def load_module(name, path):
    if not path.is_file():
        raise ModuleNotFoundError(f"{path.name} not found at {path}")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _mock_response(status_code=200, json_data=None, headers=None, text=""):
    resp = mock.MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.text = text
    if json_data is not None:
        resp.json.return_value = json_data
    resp.__enter__ = mock.MagicMock(return_value=resp)
    resp.__exit__ = mock.MagicMock(return_value=False)
    return resp


class TestResiliencePolicy(unittest.TestCase):
    def setUp(self):
        self.res = load_module("resilience", RESILIENCE_PATH)
        self.cc = load_module("cloud_clients", CLOUD_CLIENTS_PATH)

    def test_retry_policy_defaults(self):
        policy = self.res.RetryPolicy()
        self.assertEqual(policy.max_attempts, 3)
        self.assertEqual(policy.base_delay_sec, 1.0)
        self.assertEqual(policy.max_delay_sec, 30.0)
        self.assertEqual(tuple(policy.retryable_statuses), (429, 500, 502, 503, 504))

    def test_429_respects_retry_after_header_and_succeeds(self):
        sleeps = []
        calls = [0]

        def fn():
            calls[0] += 1
            if calls[0] == 1:
                return _mock_response(429, headers={"Retry-After": "4"})
            if calls[0] == 2:
                return _mock_response(503)
            return _mock_response(200, json_data={"ok": True})

        policy = self.res.RetryPolicy(max_attempts=3, base_delay_sec=1.0, max_delay_sec=30.0)
        resp = self.res.execute_with_retry(fn, policy=policy, sleep_fn=sleeps.append)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(calls[0], 3)
        # First retry uses Retry-After: 4s; second retry uses exponential backoff (1.0 * 2**1 = 2.0s)
        self.assertEqual(sleeps, [4.0, 2.0])

    def test_retry_after_capped_by_max_delay_sec(self):
        sleeps = []
        responses = [
            _mock_response(429, headers={"Retry-After": "120"}),
            _mock_response(200),
        ]
        policy = self.res.RetryPolicy(max_attempts=3, base_delay_sec=1.0, max_delay_sec=15.0)
        resp = self.res.execute_with_retry(
            lambda: responses.pop(0), policy=policy, sleep_fn=sleeps.append
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(sleeps, [15.0])

    def test_401_400_403_404_fail_fast_without_retry(self):
        for code in (400, 401, 403, 404):
            sleeps = []
            calls = [0]

            def fn(c=code):
                calls[0] += 1
                return _mock_response(c, text="client error")

            policy = self.res.RetryPolicy(max_attempts=3, base_delay_sec=1.0)
            resp = self.res.execute_with_retry(fn, policy=policy, sleep_fn=sleeps.append)
            self.assertEqual(resp.status_code, code)
            self.assertEqual(calls[0], 1)
            self.assertEqual(sleeps, [])

    def test_timeout_retries_with_exponential_backoff_then_raises(self):
        sleeps = []
        calls = [0]

        def fn():
            calls[0] += 1
            raise requests.exceptions.Timeout("read timeout")

        policy = self.res.RetryPolicy(max_attempts=3, base_delay_sec=1.0, max_delay_sec=10.0)
        with self.assertRaises(requests.exceptions.Timeout):
            self.res.execute_with_retry(fn, policy=policy, sleep_fn=sleeps.append)
        self.assertEqual(calls[0], 3)
        self.assertEqual(sleeps, [1.0, 2.0])

    def test_kling_and_wan_clients_use_retry_policy_and_sleep_fn(self):
        sleeps = []
        session = mock.MagicMock(spec=requests.Session)
        session.post.side_effect = [
            _mock_response(429, headers={"Retry-After": "3"}, text="rate limited"),
            _mock_response(503, text="unavailable"),
            _mock_response(200, json_data={"task_id": "kling_ok_429"}),
        ]
        policy = self.res.RetryPolicy(max_attempts=3, base_delay_sec=1.5, max_delay_sec=30.0)
        kling = self.cc.KlingAPIClient(
            base_url="https://api.kling.example",
            session=session,
            retry_policy=policy,
            sleep_fn=sleeps.append,
        )
        task_id = kling.submit_task({"shot_id": "S01"}, "kling-key")
        self.assertEqual(task_id, "kling_ok_429")
        self.assertEqual(sleeps, [3.0, 3.0])

        # Wan fail-fast on 401
        wan_sleeps = []
        wan_session = mock.MagicMock(spec=requests.Session)
        wan_session.post.return_value = _mock_response(401, text="Unauthorized")
        wan = self.cc.WanAPIClient(
            base_url="https://api.wan.example",
            session=wan_session,
            retry_policy=policy,
            sleep_fn=wan_sleeps.append,
        )
        with self.assertRaises(self.cc.CloudAuthError) as ctx:
            wan.submit_task({"shot_id": "S01"}, "bad-key")
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertEqual(wan_session.post.call_count, 1)
        self.assertEqual(wan_sleeps, [])


if __name__ == "__main__":
    unittest.main()
