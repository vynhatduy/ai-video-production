#!/usr/bin/env python3
"""Cloud Audio Engine API Clients (OpenAI TTS & ElevenLabs SFX) (v3.2.0).

Provides REST API clients using ``requests`` for generating speech (TTS) and
foley/sound effects (SFX) and streaming the resulting audio files to disk.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import requests


class AudioAPIError(RuntimeError):
    """Base error for Cloud Audio API calls."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class AudioAuthError(AudioAPIError):
    """Raised on missing API key or HTTP 401/403 authentication failure."""


class AudioTimeoutError(AudioAPIError):
    """Raised when network/timeout retries are exhausted."""


class _BaseCloudAudioClient:
    """Shared HTTP streaming client with auth checks and timeout retries."""

    PROVIDER_NAME: str = "audio"
    ENV_API_KEY: str = ""
    ENV_BASE_URL: str = ""
    DEFAULT_BASE_URL: str = ""

    def __init__(
        self,
        base_url: str | None = None,
        timeout_sec: float = 60.0,
        max_retries: int = 3,
        backoff_sec: float = 0.5,
    ) -> None:
        raw_base = (
            base_url
            or os.environ.get(self.ENV_BASE_URL)
            or (os.environ.get("OPENAI_BASE_URL") if self.ENV_BASE_URL == "OPENAI_API_BASE_URL" else None)
            or self.DEFAULT_BASE_URL
        )
        self.base_url = raw_base.rstrip("/")
        self.timeout_sec = float(timeout_sec)
        self.max_retries = max(1, int(max_retries))
        self.backoff_sec = float(backoff_sec)

    def _resolve_api_key(self, api_key: str | None) -> str:
        key = (api_key if api_key is not None else os.environ.get(self.ENV_API_KEY, "")).strip()
        if not key:
            raise AudioAuthError(f"Thiếu {self.ENV_API_KEY} cho {self.PROVIDER_NAME}")
        return key

    def _post_and_stream(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        output_path: str | Path,
    ) -> Path:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                resp = requests.post(
                    url,
                    headers=headers,
                    json=payload,
                    stream=True,
                    timeout=self.timeout_sec,
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_exc = exc
                if attempt < self.max_retries - 1 and self.backoff_sec > 0:
                    time.sleep(self.backoff_sec * (attempt + 1))
                continue

            if resp.status_code in (401, 403):
                raise AudioAuthError(
                    f"{self.PROVIDER_NAME} authentication failed (HTTP {resp.status_code})",
                    status_code=resp.status_code,
                )
            if resp.status_code >= 400:
                raise AudioAPIError(
                    f"{self.PROVIDER_NAME} API error (HTTP {resp.status_code}): {resp.text[:300]}",
                    status_code=resp.status_code,
                )

            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            with open(out, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=8192):
                    if chunk:
                        fh.write(chunk)
            return out

        raise AudioTimeoutError(
            f"{self.PROVIDER_NAME} request timed out after {self.max_retries} attempts: {last_exc}"
        )


class OpenAITTSClient(_BaseCloudAudioClient):
    """OpenAI Audio Speech (/v1/audio/speech) TTS client."""

    PROVIDER_NAME = "OpenAI TTS"
    ENV_API_KEY = "OPENAI_API_KEY"
    ENV_BASE_URL = "OPENAI_API_BASE_URL"
    DEFAULT_BASE_URL = "https://api.openai.com/v1"
    SUPPORTED_VOICES = ("alloy", "echo", "fable", "onyx", "nova", "shimmer")

    def __init__(
        self,
        base_url: str | None = None,
        default_voice: str = "alloy",
        default_model: str = "tts-1",
        response_format: str = "mp3",
        timeout_sec: float = 60.0,
        max_retries: int = 3,
        backoff_sec: float = 0.5,
    ) -> None:
        super().__init__(
            base_url=base_url,
            timeout_sec=timeout_sec,
            max_retries=max_retries,
            backoff_sec=backoff_sec,
        )
        self.default_voice = default_voice
        self.default_model = default_model
        self.response_format = response_format

    def generate_and_download(
        self,
        prompt: str,
        output_path: str | Path,
        api_key: str | None = None,
        *,
        voice: str | None = None,
        model: str | None = None,
        response_format: str | None = None,
    ) -> Path:
        key = self._resolve_api_key(api_key)
        if not (prompt or "").strip():
            raise ValueError("TTS prompt must not be empty")
        url = f"{self.base_url}/audio/speech"
        payload = {
            "model": model or self.default_model,
            "input": prompt,
            "voice": voice or self.default_voice,
            "response_format": response_format or self.response_format,
        }
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        return self._post_and_stream(url, headers, payload, output_path)


class ElevenLabsSFXClient(_BaseCloudAudioClient):
    """ElevenLabs Sound Effects (/v1/sound-generation) Foley/SFX client."""

    PROVIDER_NAME = "ElevenLabs SFX"
    ENV_API_KEY = "ELEVENLABS_API_KEY"
    ENV_BASE_URL = "ELEVENLABS_API_BASE_URL"
    DEFAULT_BASE_URL = "https://api.elevenlabs.io/v1"

    def generate_and_download(
        self,
        prompt: str,
        output_path: str | Path,
        api_key: str | None = None,
        *,
        duration_seconds: float | None = None,
        prompt_influence: float = 0.3,
    ) -> Path:
        key = self._resolve_api_key(api_key)
        if not (prompt or "").strip():
            raise ValueError("SFX prompt must not be empty")
        url = f"{self.base_url}/sound-generation"
        payload: dict[str, Any] = {
            "text": prompt,
            "prompt_influence": float(prompt_influence),
        }
        if duration_seconds is not None:
            payload["duration_seconds"] = max(0.5, min(22.0, float(duration_seconds)))
        headers = {
            "xi-api-key": key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        return self._post_and_stream(url, headers, payload, output_path)


class MusicGenClient(_BaseCloudAudioClient):
    """Cloud Generative BGM (/v1/music/generate) client (Suno/Udio/MusicGen compatible)."""

    PROVIDER_NAME = "MusicGen"
    ENV_API_KEY = "MUSIC_API_KEY"
    ENV_BASE_URL = "MUSIC_API_BASE_URL"
    DEFAULT_BASE_URL = "https://api.suno.ai/v1"

    def generate_and_download(
        self,
        prompt: str,
        output_path: str | Path,
        api_key: str | None = None,
        *,
        duration_seconds: float | None = None,
        instrumental: bool = True,
        style: str | None = None,
    ) -> Path:
        key = self._resolve_api_key(api_key)
        if not (prompt or "").strip():
            raise ValueError("BGM prompt must not be empty")
        url = f"{self.base_url}/music/generate"
        payload: dict[str, Any] = {
            "prompt": prompt,
            "instrumental": bool(instrumental),
        }
        if duration_seconds is not None:
            payload["duration_seconds"] = max(1.0, min(240.0, float(duration_seconds)))
        if style:
            payload["style"] = style
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        return self._post_and_stream(url, headers, payload, output_path)
