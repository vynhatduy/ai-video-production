#!/usr/bin/env python3
"""Production Cost Estimator for Cloud AI Video, Vision QA, Audio & Lip-Sync.

Provides configurable default unit pricing (overridable via JSON file or
environment variables) and ``estimate_sequence_cost()`` for estimating min/max
USD cost, render ETA, and missing API keys from either ``sequence-state.json``
or ``sequence-manifest.json``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

DEFAULT_PRICING: dict[str, float] = {
    "kling_per_sec": 0.14,
    "wan_per_sec": 0.08,
    "openai_sora_per_sec": 0.10,
    "vision_qa_per_shot": 0.02,
    "lipsync_per_sec": 0.05,
    "bgm_per_track": 0.10,
    "tts_per_cue": 0.015,
    "sfx_per_cue": 0.02,
    "eta_sec_per_video_sec": 12.0,
}

ENGINE_ALIASES: dict[str, str] = {
    "kling": "kling",
    "cloud_kling": "kling",
    "wan": "wan",
    "cloud_wan": "wan",
    "openai": "openai_sora",
    "sora": "openai_sora",
    "openai_sora": "openai_sora",
    "cloud_openai": "openai_sora",
}

ENGINE_ENV_KEYS: dict[str, str] = {
    "kling": "KLING_API_KEY",
    "wan": "WAN_API_KEY",
    "openai_sora": "OPENAI_API_KEY",
}


def normalize_engine(engine: str) -> str:
    """Normalize engine name ('cloud_kling' -> 'kling', 'cloud_wan' -> 'wan')."""
    key = str(engine or "").strip().lower()
    if key not in ENGINE_ALIASES:
        raise ValueError(
            f"Unsupported engine {engine!r}; expected one of {tuple(ENGINE_ALIASES)}"
        )
    return ENGINE_ALIASES[key]


def load_pricing(
    pricing_override: dict[str, Any] | str | Path | None = None,
) -> dict[str, float]:
    """Return effective pricing table with env var and explicit overrides applied."""
    pricing = dict(DEFAULT_PRICING)

    json_env = os.environ.get("COST_PRICING_JSON", "").strip()
    if json_env:
        env_path = Path(json_env)
        if env_path.is_file():
            with open(env_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                for k, v in data.items():
                    if k in pricing and v is not None:
                        pricing[k] = float(v)

    for k in list(pricing):
        env_val = os.environ.get(f"COST_{k.upper()}", "").strip()
        if env_val:
            pricing[k] = float(env_val)

    if pricing_override is not None:
        if isinstance(pricing_override, (str, Path)):
            override_path = Path(pricing_override)
            if not override_path.is_file():
                raise FileNotFoundError(f"Pricing override file not found: {override_path}")
            with open(override_path, "r", encoding="utf-8") as fh:
                override_data = json.load(fh)
        elif isinstance(pricing_override, dict):
            override_data = pricing_override
        else:
            raise TypeError("pricing_override must be a dict, path, or None")

        for k, v in override_data.items():
            if k in pricing and v is not None:
                pricing[k] = float(v)

    return pricing


def _load_shots_and_audio(
    state_or_manifest_path: str | Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    """Load shots, audio_timeline, and total video duration from state or manifest."""
    path = Path(state_or_manifest_path)
    if not path.is_file():
        raise FileNotFoundError(f"Sequence state or manifest not found: {path}")

    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    if isinstance(data, dict) and "tracks" in data:
        tracks = data.get("tracks") or {}
        shots = list(tracks.get("shots") or [])
        audio_timeline = list(tracks.get("audio_timeline") or [])
    else:
        shots = list(data.get("shots") or [])
        audio_timeline = list(data.get("audio_timeline") or [])
        if not audio_timeline:
            sibling_state = path.parent / "sequence-state.json"
            if sibling_state.is_file():
                try:
                    with open(sibling_state, "r", encoding="utf-8") as sfh:
                        state_data = json.load(sfh)
                    audio_timeline = list(
                        (state_data.get("tracks") or {}).get("audio_timeline") or []
                    )
                except (OSError, json.JSONDecodeError):
                    audio_timeline = []

    shot_durations = 0.0
    for shot in shots:
        if shot.get("duration_sec") is not None:
            shot_durations += float(shot["duration_sec"])
        elif shot.get("end_sec") is not None and shot.get("start_sec") is not None:
            shot_durations += max(0.0, float(shot["end_sec"]) - float(shot["start_sec"]))

    if shot_durations > 0.0:
        total_video_sec = shot_durations
    else:
        total_video_sec = float(data.get("total_duration_sec") or 0.0)

    return shots, audio_timeline, round(total_video_sec, 4)


def _shot_duration(shot: dict[str, Any]) -> float:
    if shot.get("duration_sec") is not None:
        return max(0.0, float(shot["duration_sec"]))
    if shot.get("end_sec") is not None and shot.get("start_sec") is not None:
        return max(0.0, float(shot["end_sec"]) - float(shot["start_sec"]))
    return 0.0


def estimate_sequence_cost(
    state_or_manifest_path: str | Path,
    engine: str = "kling",
    enable_vision_qa: bool = True,
    enable_lipsync: bool = False,
    enable_bgm: bool = False,
    max_retries: int = 2,
    pricing_override: dict[str, Any] | str | Path | None = None,
) -> dict[str, Any]:
    """Estimate min/max USD cost, render ETA, and missing API keys for a sequence."""
    norm_engine = normalize_engine(engine)
    pricing = load_pricing(pricing_override)
    shots, audio_timeline, total_video_sec = _load_shots_and_audio(state_or_manifest_path)

    shot_count = len(shots)
    video_per_sec = pricing[f"{norm_engine}_per_sec"]
    video_usd = round(total_video_sec * video_per_sec, 4)

    vision_qa_usd = (
        round(shot_count * pricing["vision_qa_per_shot"], 4)
        if enable_vision_qa
        else 0.0
    )

    tts_cues = [
        c for c in audio_timeline
        if str(c.get("track_type", "")).lower() in ("tts", "dialogue", "voice")
    ]
    sfx_cues = [
        c for c in audio_timeline
        if str(c.get("track_type", "")).lower() in ("sfx", "foley")
    ]
    bgm_cues = [
        c for c in audio_timeline
        if str(c.get("track_type", "")).lower() == "bgm"
    ]

    bgm_tracks = len(bgm_cues) if len(bgm_cues) > 0 else (1 if enable_bgm else 0)
    audio_usd = round(
        len(tts_cues) * pricing["tts_per_cue"]
        + len(sfx_cues) * pricing["sfx_per_cue"]
        + (bgm_tracks * pricing["bgm_per_track"] if enable_bgm else 0.0),
        4,
    )

    lipsync_sec = 0.0
    if enable_lipsync:
        tts_shot_ids = {c.get("shot_id") for c in tts_cues if c.get("shot_id")}
        if tts_shot_ids:
            lipsync_sec = sum(
                _shot_duration(s)
                for s in shots
                if s.get("shot_id") in tts_shot_ids
            )
        else:
            lipsync_sec = total_video_sec
    lipsync_usd = round(lipsync_sec * pricing["lipsync_per_sec"], 4) if enable_lipsync else 0.0

    estimated_min_usd = round(
        video_usd + vision_qa_usd + audio_usd + lipsync_usd,
        4,
    )

    effective_retries = max(0, int(max_retries)) if enable_vision_qa else 0
    max_video_usd = video_usd * (1 + effective_retries)
    max_vision_qa_usd = vision_qa_usd * (1 + effective_retries)
    estimated_max_usd = round(
        max_video_usd + max_vision_qa_usd + audio_usd + lipsync_usd,
        4,
    )

    estimated_eta_sec = round(total_video_sec * pricing["eta_sec_per_video_sec"], 2)

    required_keys: list[str] = [ENGINE_ENV_KEYS[norm_engine]]
    if norm_engine == "openai_sora":
        # Unified Single-Key Mode: Vision QA & TTS reuse OPENAI_API_KEY; SFX/BGM fall back to local synth.
        if enable_lipsync:
            required_keys.append("LIPSYNC_API_KEY")
    else:
        if enable_vision_qa:
            if not os.environ.get("LLM_API_KEY", "").strip() and not os.environ.get("OPENAI_API_KEY", "").strip():
                required_keys.append("LLM_API_KEY")
        if enable_lipsync:
            required_keys.append("LIPSYNC_API_KEY")
        if enable_bgm:
            required_keys.append("MUSIC_API_KEY")
        if tts_cues:
            required_keys.append("OPENAI_API_KEY")
        if sfx_cues:
            required_keys.append("ELEVENLABS_API_KEY")

    missing_api_keys: list[str] = []
    for env_key in required_keys:
        if not os.environ.get(env_key, "").strip() and env_key not in missing_api_keys:
            missing_api_keys.append(env_key)

    return {
        "engine": norm_engine,
        "total_video_sec": total_video_sec,
        "shot_count": shot_count,
        "breakdown": {
            "video_usd": video_usd,
            "vision_qa_usd": vision_qa_usd,
            "audio_usd": audio_usd,
            "lipsync_usd": lipsync_usd,
        },
        "estimated_min_usd": estimated_min_usd,
        "estimated_max_usd": estimated_max_usd,
        "estimated_eta_sec": estimated_eta_sec,
        "missing_api_keys": missing_api_keys,
    }
