#!/usr/bin/env python3
"""Audio-Driven Lip-Sync API Client (SyncLabs) (v3.4.0).

Provides :class:`SyncLabsClient` using ``requests`` to synchronize character lip
movements in a video clip with a TTS ``.wav``/``.mp3`` audio file, with SHA-256
pair-hash caching to avoid redundant API calls.
"""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any

import requests


class LipSyncAPIError(RuntimeError):
    """Base error for Lip-Sync API calls."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class LipSyncAuthError(LipSyncAPIError):
    """Raised on missing LIPSYNC_API_KEY or HTTP 401/403 authentication failure."""


class LipSyncTimeoutError(LipSyncAPIError):
    """Raised when network/timeout retries are exhausted or polling times out."""


_COMPLETED_STATES = {"completed", "complete", "succeeded", "success", "done"}
_FAILED_STATES = {"failed", "fail", "error", "cancelled", "canceled"}


def compute_pair_hash(video_path: Path, audio_path: Path) -> str:
    """Compute a deterministic SHA-256 hash of (video_bytes + audio_bytes)."""
    h = hashlib.sha256()
    for label, p in ((b"VIDEO:", video_path), (b"AUDIO:", audio_path)):
        h.update(label)
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
    return h.hexdigest()


def _extract_video_url(data: dict[str, Any]) -> str | None:
    for key in ("video_url", "output_url", "url"):
        if data.get(key):
            return str(data[key])
    for container in ("data", "result", "output"):
        sub = data.get(container)
        if isinstance(sub, dict):
            for key in ("video_url", "output_url", "url"):
                if sub.get(key):
                    return str(sub[key])
    return None


class SyncLabsClient:
    """SyncLabs (/v2/lipsync) REST client with hash-based local caching."""

    PROVIDER_NAME = "SyncLabs"
    ENV_API_KEY = "LIPSYNC_API_KEY"
    ENV_BASE_URL = "LIPSYNC_API_BASE_URL"
    DEFAULT_BASE_URL = "https://api.synclabs.so/v2"

    def __init__(
        self,
        base_url: str | None = None,
        timeout_sec: float = 60.0,
        max_retries: int = 3,
        backoff_sec: float = 0.5,
        poll_interval: float = 2.0,
        max_poll_attempts: int = 120,
    ) -> None:
        raw_base = base_url or os.environ.get(self.ENV_BASE_URL) or self.DEFAULT_BASE_URL
        self.base_url = raw_base.rstrip("/")
        self.timeout_sec = float(timeout_sec)
        self.max_retries = max(1, int(max_retries))
        self.backoff_sec = float(backoff_sec)
        self.poll_interval = float(poll_interval)
        self.max_poll_attempts = max(1, int(max_poll_attempts))

    def _resolve_api_key(self, api_key: str | None) -> str:
        key = (api_key if api_key is not None else os.environ.get(self.ENV_API_KEY, "")).strip()
        if not key:
            raise LipSyncAuthError(f"Thiếu {self.ENV_API_KEY} cho {self.PROVIDER_NAME}")
        return key

    def _request_with_retry(self, method: str, url: str, **kwargs) -> requests.Response:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                fn = requests.post if method == "POST" else requests.get
                resp = fn(url, timeout=self.timeout_sec, **kwargs)
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_exc = exc
                if attempt < self.max_retries - 1 and self.backoff_sec > 0:
                    time.sleep(self.backoff_sec * (attempt + 1))
                continue

            if resp.status_code in (401, 403):
                raise LipSyncAuthError(
                    f"{self.PROVIDER_NAME} authentication failed (HTTP {resp.status_code})",
                    status_code=resp.status_code,
                )
            if resp.status_code >= 400:
                raise LipSyncAPIError(
                    f"{self.PROVIDER_NAME} API error (HTTP {resp.status_code}): {resp.text[:300]}",
                    status_code=resp.status_code,
                )
            return resp

        raise LipSyncTimeoutError(
            f"{self.PROVIDER_NAME} request timed out after {self.max_retries} attempts: {last_exc}"
        )

    def _download_stream(self, resp: requests.Response, out_path: Path) -> Path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=8192):
                if chunk:
                    fh.write(chunk)
        return out_path

    def _poll_until_ready(self, job_id: str, headers: dict[str, str]) -> str:
        status_url = f"{self.base_url}/lipsync/{job_id}"
        for _ in range(self.max_poll_attempts):
            resp = self._request_with_retry("GET", status_url, headers=headers)
            data = resp.json()
            state = str(data.get("status", "")).strip().lower()
            if state in _COMPLETED_STATES:
                video_url = _extract_video_url(data)
                if not video_url:
                    raise LipSyncAPIError(f"{self.PROVIDER_NAME} job {job_id} completed without video_url")
                return video_url
            if state in _FAILED_STATES:
                raise LipSyncAPIError(
                    f"{self.PROVIDER_NAME} job {job_id} failed: {data.get('error') or 'unknown error'}"
                )
            if self.poll_interval > 0:
                time.sleep(self.poll_interval)
        raise LipSyncTimeoutError(
            f"{self.PROVIDER_NAME} job {job_id} timed out after {self.max_poll_attempts} polls"
        )

    def sync(
        self,
        video_path: str | Path,
        audio_path: str | Path,
        output_path: str | Path | None = None,
        api_key: str | None = None,
    ) -> Path:
        """Synchronize lip movement in ``video_path`` to ``audio_path`` and return output Path."""
        vid = Path(video_path)
        aud = Path(audio_path)
        if not vid.is_file():
            raise FileNotFoundError(f"Video file not found: {vid}")
        if not aud.is_file():
            raise FileNotFoundError(f"Audio file not found: {aud}")

        out = (
            Path(output_path)
            if output_path is not None
            else vid.parent / "raw" / f"{vid.stem}_lipsync{vid.suffix or '.mp4'}"
        )
        pair_hash = compute_pair_hash(vid, aud)
        hash_path = out.with_suffix(out.suffix + ".sha256")
        if out.is_file() and hash_path.is_file():
            if hash_path.read_text(encoding="utf-8").strip() == pair_hash:
                return out

        key = self._resolve_api_key(api_key)
        headers = {"x-api-key": key, "Accept": "application/json"}
        submit_url = f"{self.base_url}/lipsync"

        with open(vid, "rb") as vfh, open(aud, "rb") as afh:
            resp = self._request_with_retry(
                "POST",
                submit_url,
                headers=headers,
                files={"video": (vid.name, vfh, "video/mp4"), "audio": (aud.name, afh, "audio/wav")},
            )

        ctype = str(resp.headers.get("Content-Type", "")).lower()
        if "video/" in ctype or "application/octet-stream" in ctype:
            self._download_stream(resp, out)
        else:
            data = resp.json()
            video_url = _extract_video_url(data)
            if not video_url:
                job_id = data.get("id") or data.get("job_id")
                if not job_id:
                    raise LipSyncAPIError(f"{self.PROVIDER_NAME} response missing video_url and job id")
                video_url = self._poll_until_ready(str(job_id), headers)
            dl_resp = self._request_with_retry("GET", video_url, stream=True)
            self._download_stream(dl_resp, out)

        out.parent.mkdir(parents=True, exist_ok=True)
        hash_path.write_text(pair_hash + "\n", encoding="utf-8")
        return out
