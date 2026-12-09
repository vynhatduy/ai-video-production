#!/usr/bin/env python3
"""Cloud AI Video Engine API Clients (Kling & Wan).

Provides REST API clients using ``requests`` for submitting video generation
tasks, polling task status with normalized progress/state, and streaming
``download_video`` chunks to disk to keep memory usage bounded.
"""

from __future__ import annotations

import importlib.util
import os
import time
from pathlib import Path
from typing import Any, Callable

import requests


def _load_resilience():
    res_path = Path(__file__).resolve().parent / "resilience.py"
    spec = importlib.util.spec_from_file_location("resilience", res_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_RESILIENCE = _load_resilience()
RetryPolicy = _RESILIENCE.RetryPolicy
execute_with_retry = _RESILIENCE.execute_with_retry


class CloudAPIError(RuntimeError):
    """Base error for Cloud AI Video API calls."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CloudAuthError(CloudAPIError):
    """Raised on missing API key or HTTP 401/403 authentication failure."""


class CloudTimeoutError(CloudAPIError):
    """Raised when network/timeout retries are exhausted."""


_STATUS_MAP = {
    "queued": "queued",
    "pending": "queued",
    "submitted": "queued",
    "waiting": "queued",
    "running": "running",
    "processing": "running",
    "in_progress": "running",
    "completed": "completed",
    "complete": "completed",
    "succeed": "completed",
    "succeeded": "completed",
    "success": "completed",
    "done": "completed",
    "failed": "failed",
    "fail": "failed",
    "error": "failed",
    "cancelled": "failed",
    "canceled": "failed",
}


def _extract_task_id(data: dict[str, Any]) -> str | None:
    """Extract task_id from common vendor response envelopes."""
    for key in ("task_id", "job_id", "id"):
        if data.get(key):
            return str(data[key])
    for container_key in ("data", "output", "result"):
        sub = data.get(container_key)
        if isinstance(sub, dict):
            for key in ("task_id", "job_id", "id"):
                if sub.get(key):
                    return str(sub[key])
    return None


def _extract_video_url(data: dict[str, Any]) -> str | None:
    """Extract video URL from common Kling / Wan response envelopes."""
    if data.get("video_url"):
        return str(data["video_url"])
    for container_key in ("data", "output", "result"):
        sub = data.get(container_key)
        if not isinstance(sub, dict):
            continue
        if sub.get("video_url"):
            return str(sub["video_url"])
        task_res = sub.get("task_result")
        if isinstance(task_res, dict):
            videos = task_res.get("videos")
            if isinstance(videos, list) and videos and isinstance(videos[0], dict):
                if videos[0].get("url"):
                    return str(videos[0]["url"])
        videos = sub.get("videos")
        if isinstance(videos, list) and videos and isinstance(videos[0], dict):
            if videos[0].get("url"):
                return str(videos[0]["url"])
    return None


def _normalize_progress(raw_progress: Any, status: str) -> int:
    """Convert vendor progress into an integer percentage 0..100."""
    if isinstance(raw_progress, (int, float)) and not isinstance(raw_progress, bool):
        if 0 < raw_progress < 1 and status == "running":
            return int(round(raw_progress * 100))
        return max(0, min(100, int(round(raw_progress))))
    if status == "completed":
        return 100
    if status == "running":
        return 50
    return 0


class BaseCloudVideoClient:
    """Shared HTTP client with retry-on-timeout, auth checks, and chunked download."""

    PROVIDER_NAME: str = "cloud"
    ENV_BASE_URL: str = ""
    DEFAULT_BASE_URL: str = ""
    SUBMIT_PATH: str = "/v1/videos/generations"
    STATUS_PATH_TEMPLATE: str = "/v1/videos/generations/{task_id}"

    def __init__(
        self,
        base_url: str | None = None,
        timeout_sec: float = 30.0,
        max_retries: int = 3,
        backoff_sec: float = 0.5,
        session: requests.Session | None = None,
        retry_policy: RetryPolicy | None = None,
        sleep_fn: Callable[[float], Any] = time.sleep,
    ) -> None:
        raw_base = base_url or os.environ.get(self.ENV_BASE_URL, "") or self.DEFAULT_BASE_URL
        self.base_url = raw_base.rstrip("/")
        self.timeout_sec = float(timeout_sec)
        self.max_retries = max(1, int(max_retries))
        self.backoff_sec = float(backoff_sec)
        self._session = session or requests.Session()
        self.retry_policy = retry_policy or RetryPolicy(
            max_attempts=self.max_retries,
            base_delay_sec=self.backoff_sec,
        )
        self.sleep_fn = sleep_fn

    def _headers(self, api_key: str) -> dict[str, str]:
        if not api_key or not str(api_key).strip():
            raise CloudAuthError(
                f"Missing API key for {self.PROVIDER_NAME}", status_code=401
            )
        return {
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request_with_retry(self, method: str, url: str, **kwargs) -> requests.Response:
        def _do_request() -> requests.Response:
            fn = self._session.post if method == "POST" else self._session.get
            return fn(url, timeout=self.timeout_sec, **kwargs)

        try:
            resp = execute_with_retry(
                _do_request,
                policy=self.retry_policy,
                sleep_fn=self.sleep_fn,
            )
        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
            TimeoutError,
            ConnectionError,
        ) as exc:
            raise CloudTimeoutError(
                f"{self.PROVIDER_NAME} request timed out after {self.retry_policy.max_attempts} attempts: {exc}"
            ) from exc

        if resp.status_code in (401, 403):
            raise CloudAuthError(
                f"{self.PROVIDER_NAME} authentication failed (HTTP {resp.status_code})",
                status_code=resp.status_code,
            )
        if resp.status_code < 200 or resp.status_code >= 300:
            raise CloudAPIError(
                f"{self.PROVIDER_NAME} API error HTTP {resp.status_code}: {resp.text[:200]}",
                status_code=resp.status_code,
            )
        return resp

    def submit_task(self, payload_dict: dict, api_key: str) -> str:
        """Submit a video generation job via POST and return the vendor task_id."""
        headers = self._headers(api_key)
        url = f"{self.base_url}{self.SUBMIT_PATH}"
        resp = self._request_with_retry("POST", url, json=payload_dict, headers=headers)
        data = resp.json()
        task_id = _extract_task_id(data if isinstance(data, dict) else {})
        if not task_id:
            raise CloudAPIError(
                f"{self.PROVIDER_NAME} response missing task_id: {data!r}",
                status_code=resp.status_code,
            )
        return task_id

    def poll_task_status(self, task_id: str, api_key: str) -> dict[str, Any]:
        """Poll task status; return normalized status, progress (0..100), and video_url."""
        headers = self._headers(api_key)
        path = self.STATUS_PATH_TEMPLATE.format(task_id=task_id)
        url = f"{self.base_url}{path}"
        resp = self._request_with_retry("GET", url, headers=headers)
        data = resp.json() if resp else {}
        if not isinstance(data, dict):
            data = {}

        sub = data.get("data") if isinstance(data.get("data"), dict) else (
            data.get("output") if isinstance(data.get("output"), dict) else {}
        )
        raw_status = (
            data.get("status")
            or data.get("task_status")
            or sub.get("status")
            or sub.get("task_status")
            or "queued"
        )
        normalized_status = _STATUS_MAP.get(str(raw_status).strip().lower(), "running")
        raw_progress = data.get("progress")
        if raw_progress is None:
            raw_progress = sub.get("progress")
        progress = _normalize_progress(raw_progress, normalized_status)
        video_url = _extract_video_url(data)
        error = data.get("error") or data.get("message") if normalized_status == "failed" else None
        if not error and normalized_status == "failed":
            error = sub.get("error") or sub.get("message")

        return {
            "task_id": str(task_id),
            "status": normalized_status,
            "progress": progress,
            "video_url": video_url,
            "error": error,
            "raw": data,
        }

    def download_video(
        self, video_url: str, output_path: str | Path, chunk_size: int = 8192
    ) -> Path:
        """Stream-download a rendered .mp4 video to output_path in chunks."""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        resp = self._request_with_retry("GET", video_url, stream=True)
        with resp:
            with open(out, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=chunk_size):
                    if chunk:
                        fh.write(chunk)
        return out


class KlingAPIClient(BaseCloudVideoClient):
    """REST API client for Kling Cloud Video Generation."""

    PROVIDER_NAME = "Kling"
    ENV_BASE_URL = "KLING_API_BASE_URL"
    DEFAULT_BASE_URL = "https://api.klingai.com"
    SUBMIT_PATH = "/v1/videos/generations"
    STATUS_PATH_TEMPLATE = "/v1/videos/generations/{task_id}"


class WanAPIClient(BaseCloudVideoClient):
    """REST API client for Wan (Alibaba DashScope) Cloud Video Generation."""

    PROVIDER_NAME = "Wan"
    ENV_BASE_URL = "WAN_API_BASE_URL"
    DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/api/v1"
    SUBMIT_PATH = "/services/aigc/video-generation/video-synthesis"
    STATUS_PATH_TEMPLATE = "/tasks/{task_id}"


class OpenAISoraClient(BaseCloudVideoClient):
    """REST API client for OpenAI Videos / Sora API (/v1/videos)."""

    PROVIDER_NAME = "OpenAI Sora"
    ENV_BASE_URL = "OPENAI_BASE_URL"
    DEFAULT_BASE_URL = "https://api.openai.com/v1"
    SUBMIT_PATH = "/videos"
    STATUS_PATH_TEMPLATE = "/videos/{task_id}"

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._last_api_key: str = ""

    def submit_task(self, payload_dict: dict, api_key: str) -> str:
        """Submit a Sora video generation job via POST /v1/videos and return video_id."""
        self._last_api_key = str(api_key or "").strip()
        headers = self._headers(api_key)

        default_model = os.environ.get("OPENAI_VIDEO_MODEL", "").strip() or "sora-2"
        raw_model = str(payload_dict.get("model") or "").strip()
        model = raw_model if raw_model.startswith("sora") else default_model

        seconds = payload_dict.get("seconds")
        if seconds is None:
            seconds = payload_dict.get("duration_sec")
        if seconds is None:
            seconds = "4"

        body: dict[str, Any] = {
            "model": model,
            "prompt": str(payload_dict.get("prompt") or ""),
            "seconds": str(seconds),
            "size": str(payload_dict.get("size") or "1280x720"),
        }

        ref = (
            payload_dict.get("input_reference")
            or payload_dict.get("init_image_path")
            or payload_dict.get("init_image")
            or payload_dict.get("image")
            or payload_dict.get("reference_image")
            or (payload_dict.get("visual_handoff") or {}).get("init_image_path")
        )
        if ref:
            body["input_reference"] = str(ref)

        url = f"{self.base_url}{self.SUBMIT_PATH}"
        resp = self._request_with_retry("POST", url, json=body, headers=headers)
        data = resp.json()
        task_id = _extract_task_id(data if isinstance(data, dict) else {})
        if not task_id:
            raise CloudAPIError(
                f"{self.PROVIDER_NAME} response missing video_id: {data!r}",
                status_code=resp.status_code,
            )
        return task_id

    def poll_task_status(self, task_id: str, api_key: str) -> dict[str, Any]:
        """Poll GET /v1/videos/{task_id} and normalize status/progress/video_url."""
        self._last_api_key = str(api_key or "").strip()
        res = super().poll_task_status(task_id, api_key)
        if res.get("status") == "completed" and not res.get("video_url"):
            res["video_url"] = f"{self.base_url}/videos/{task_id}/content"
        return res

    def download_video(
        self,
        task_id_or_url: str,
        output_path: str | Path,
        api_key: str | None = None,
        chunk_size: int = 8192,
    ) -> Path:
        """Stream-download GET /v1/videos/{task_id}/content to output_path."""
        key = (
            api_key
            if api_key is not None
            else (self._last_api_key or os.environ.get("OPENAI_API_KEY", ""))
        ).strip()
        auth_headers = {"Authorization": self._headers(key)["Authorization"]}
        target = str(task_id_or_url).strip()
        if target.startswith(("http://", "https://")):
            url = target
        else:
            url = f"{self.base_url}/videos/{target}/content"

        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        resp = self._request_with_retry("GET", url, headers=auth_headers, stream=True)
        with resp:
            with open(out, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=chunk_size):
                    if chunk:
                        fh.write(chunk)
        return out
