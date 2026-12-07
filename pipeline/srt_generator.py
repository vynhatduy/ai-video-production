#!/usr/bin/env python3
"""SubRip (.srt) subtitle generator from sequence-state.json TTS tracks (v2.8.0)."""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

SRT_FILENAME = "sequence-subtitles.srt"
DEFAULT_MAX_LINE_CHARS = 42


def format_srt_timestamp(seconds: float) -> str:
    """Convert seconds (float) to SubRip timestamp format HH:MM:SS,mmm."""
    total_ms = round(max(0.0, float(seconds)) * 1000.0)
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def wrap_subtitle_text(text: str, max_chars: int = DEFAULT_MAX_LINE_CHARS) -> str:
    """Wrap subtitle text naturally without splitting words unless unavoidable."""
    cleaned = " ".join(str(text).strip().split())
    if not cleaned:
        return ""
    if max_chars <= 0 or len(cleaned) <= max_chars:
        return cleaned
    return textwrap.fill(
        cleaned,
        width=max_chars,
        break_long_words=False,
        break_on_hyphens=False,
    )


def extract_subtitles_from_state(
    state: dict,
    max_line_chars: int = DEFAULT_MAX_LINE_CHARS,
) -> list[dict]:
    """Extract sorted TTS subtitle cues from sequence-state tracks.audio_timeline."""
    timeline = (state.get("tracks") or {}).get("audio_timeline") or []
    raw_cues: list[tuple[float, float, str]] = []
    for cue in timeline:
        if not isinstance(cue, dict):
            continue
        if (cue.get("track_type") or "").strip().lower() != "tts":
            continue
        tts_text = cue.get("tts_text")
        if not isinstance(tts_text, str) or not tts_text.strip():
            continue
        start_sec = max(0.0, float(cue.get("start_sec", 0.0)))
        end_sec = max(start_sec, float(cue.get("end_sec", start_sec)))
        wrapped = wrap_subtitle_text(tts_text, max_chars=max_line_chars)
        if wrapped:
            raw_cues.append((start_sec, end_sec, wrapped))

    raw_cues.sort(key=lambda item: (item[0], item[1]))
    return [
        {
            "index": idx,
            "start": start_sec,
            "end": end_sec,
            "text": text,
        }
        for idx, (start_sec, end_sec, text) in enumerate(raw_cues, start=1)
    ]


def render_srt(subtitles: list[dict]) -> str:
    """Render subtitle cue dicts into standard SubRip (.srt) text."""
    blocks: list[str] = []
    for idx, sub in enumerate(subtitles, start=1):
        cue_idx = sub.get("index", idx)
        start_ts = format_srt_timestamp(sub["start"])
        end_ts = format_srt_timestamp(sub["end"])
        text = str(sub["text"]).strip()
        if text:
            blocks.append(f"{cue_idx}\n{start_ts} --> {end_ts}\n{text}")
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def generate_srt(
    state_path: Path | str,
    output_dir: Path | str | None = None,
    max_line_chars: int = DEFAULT_MAX_LINE_CHARS,
) -> dict:
    """Read sequence-state.json and write sequence-subtitles.srt to output_dir."""
    state_file = Path(state_path)
    state = json.loads(state_file.read_text(encoding="utf-8"))
    out_root = Path(output_dir) if output_dir is not None else state_file.parent
    out_root.mkdir(parents=True, exist_ok=True)
    srt_path = out_root / SRT_FILENAME

    subtitles = extract_subtitles_from_state(state, max_line_chars=max_line_chars)
    srt_content = render_srt(subtitles)
    srt_path.write_text(srt_content, encoding="utf-8")

    return {
        "srt_path": str(srt_path),
        "cue_count": len(subtitles),
        "subtitles": subtitles,
    }
