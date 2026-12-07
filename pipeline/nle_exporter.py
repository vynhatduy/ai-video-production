#!/usr/bin/env python3
"""NLE Exporter (v2.5.0): Export sequence-state.json to Final Cut Pro 7 XML (xmeml).

Generates ``sequence-project.xml`` with:
- Video Track V1: sequential shot ``.mp4`` clips aligned to ``start_frame`` / ``end_frame``.
- Audio Tracks A1/A2/A3: separated ``tts`` (A1), ``foley``/``sfx`` (A2), and ``bgm`` (A3)
  ``.wav`` clips aligned to ``round(start_sec * fps)``.
"""
from __future__ import annotations

import json
import os
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _resolve_asset(raw: str | None, state_dir: Path | None) -> Path | None:
    if not raw:
        return None
    p = Path(raw)
    if p.is_file():
        return p
    candidates = [REPO / raw]
    if state_dir is not None:
        candidates.insert(0, state_dir / p.name)
        candidates.insert(0, state_dir / raw)
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _add_rate(parent: ET.Element, fps: int) -> None:
    rate = ET.SubElement(parent, "rate")
    ET.SubElement(rate, "timebase").text = str(fps)
    ET.SubElement(rate, "ntsc").text = "FALSE"


def _add_video_clipitem(
    track: ET.Element,
    track_num: int,
    idx: int,
    shot: dict,
    fps: int,
    width: int,
    height: int,
    rel_path: str,
) -> None:
    shot_id = shot["shot_id"]
    start = int(shot["start_frame"])
    end = int(shot["end_frame"])
    duration = max(1, end - start)

    clip = ET.SubElement(track, "clipitem", id=f"clipitem-v{track_num}-{idx}")
    ET.SubElement(clip, "name").text = shot_id
    ET.SubElement(clip, "duration").text = str(duration)
    _add_rate(clip, fps)
    ET.SubElement(clip, "start").text = str(start)
    ET.SubElement(clip, "end").text = str(end)
    ET.SubElement(clip, "in").text = "0"
    ET.SubElement(clip, "out").text = str(duration)

    file_el = ET.SubElement(clip, "file", id=f"file-v{track_num}-{idx}")
    ET.SubElement(file_el, "name").text = Path(rel_path).name
    ET.SubElement(file_el, "pathurl").text = rel_path
    _add_rate(file_el, fps)
    ET.SubElement(file_el, "duration").text = str(duration)
    media_el = ET.SubElement(file_el, "media")
    vid_el = ET.SubElement(media_el, "video")
    sc = ET.SubElement(vid_el, "samplecharacteristics")
    ET.SubElement(sc, "width").text = str(width)
    ET.SubElement(sc, "height").text = str(height)


def _add_transitionitem(
    track: ET.Element,
    boundary_frame: int,
    duration_sec: float,
    fps: int,
) -> None:
    dur_frames = max(1, round(float(duration_sec) * fps))
    half = dur_frames // 2
    start = max(0, boundary_frame - half)
    end = start + dur_frames
    tr = ET.SubElement(track, "transitionitem")
    _add_rate(tr, fps)
    ET.SubElement(tr, "name").text = "Cross Dissolve"
    ET.SubElement(tr, "duration").text = str(dur_frames)
    ET.SubElement(tr, "start").text = str(start)
    ET.SubElement(tr, "end").text = str(end)
    ET.SubElement(tr, "alignment").text = "center"
    eff = ET.SubElement(tr, "effect")
    ET.SubElement(eff, "name").text = "Cross Dissolve"
    ET.SubElement(eff, "effectid").text = "Cross Dissolve"
    ET.SubElement(eff, "effecttype").text = "transition"
    ET.SubElement(eff, "mediatype").text = "video"


def _compute_bgm_ducking_keyframes(
    bgm_cue: dict,
    tts_cues: list[dict],
    fps: int,
    mix_settings: dict,
) -> list[tuple[int, float]]:
    """Compute (frame, linear_level) keyframes for a BGM clip around overlapping TTS cues."""
    if not mix_settings.get("enable_auto_ducking", True):
        return []
    bgm_start = float(bgm_cue["start_sec"])
    bgm_end = float(bgm_cue["end_sec"])
    clip_dur_frames = max(1, round((bgm_end - bgm_start) * fps))
    attenuation_db = float(mix_settings.get("ducking_attenuation_db", -12.0))
    attack_sec = max(0.0, float(mix_settings.get("ducking_attack_sec", 0.2)))
    release_sec = max(0.0, float(mix_settings.get("ducking_release_sec", 0.5)))
    duck_level = round(min(1.0, max(0.0, 10.0 ** (attenuation_db / 20.0))), 4)
    base_level = 1.0

    keyframes: list[tuple[int, float]] = []
    for tts in tts_cues:
        tts_start = float(tts["start_sec"])
        tts_end = float(tts["end_sec"])
        if tts_end <= tts_start:
            continue
        if tts_end <= bgm_start or tts_start >= bgm_end:
            continue
        t1 = max(bgm_start, tts_start - attack_sec)
        t2 = max(bgm_start, tts_start)
        t3 = min(bgm_end, tts_end)
        t4 = min(bgm_end, tts_end + release_sec)
        points = [
            (t1, base_level),
            (t2, duck_level),
            (t3, duck_level),
            (t4, base_level),
        ]
        for t_val, lvl in points:
            frame = max(0, min(clip_dur_frames, round((t_val - bgm_start) * fps)))
            keyframes.append((frame, lvl))
    keyframes.sort(key=lambda item: item[0])
    return keyframes


def _add_audio_levels_filter(clip: ET.Element, keyframes: list[tuple[int, float]]) -> None:
    """Attach FCP7 XML Audio Levels filter with volume keyframes to an audio clipitem."""
    flt = ET.SubElement(clip, "filter")
    eff = ET.SubElement(flt, "effect")
    ET.SubElement(eff, "name").text = "Audio Levels"
    ET.SubElement(eff, "effectid").text = "audiolevels"
    ET.SubElement(eff, "effectcategory").text = "audiolevels"
    ET.SubElement(eff, "effecttype").text = "audiolevels"
    ET.SubElement(eff, "mediatype").text = "audio"
    param = ET.SubElement(eff, "parameter")
    ET.SubElement(param, "name").text = "Level"
    ET.SubElement(param, "parameterid").text = "level"
    ET.SubElement(param, "valuemin").text = "0"
    ET.SubElement(param, "valuemax").text = "3.98109"
    ET.SubElement(param, "value").text = "1"
    for frame, lvl in keyframes:
        kf = ET.SubElement(param, "keyframe")
        ET.SubElement(kf, "when").text = str(frame)
        ET.SubElement(kf, "value").text = f"{lvl:g}"


def _add_audio_clipitem(
    track: ET.Element,
    track_num: int,
    idx: int,
    cue: dict,
    fps: int,
    rel_path: str,
    ducking_keyframes: list[tuple[int, float]] | None = None,
) -> None:
    audio_id = cue["audio_id"]
    start = round(float(cue["start_sec"]) * fps)
    end = round(float(cue["end_sec"]) * fps)
    duration = max(1, end - start)
    if end <= start:
        end = start + duration

    clip = ET.SubElement(track, "clipitem", id=f"clipitem-a{track_num}-{idx}")
    ET.SubElement(clip, "name").text = audio_id
    ET.SubElement(clip, "duration").text = str(duration)
    _add_rate(clip, fps)
    ET.SubElement(clip, "start").text = str(start)
    ET.SubElement(clip, "end").text = str(end)
    ET.SubElement(clip, "in").text = "0"
    ET.SubElement(clip, "out").text = str(duration)

    file_el = ET.SubElement(clip, "file", id=f"file-a{track_num}-{idx}")
    ET.SubElement(file_el, "name").text = Path(rel_path).name
    ET.SubElement(file_el, "pathurl").text = rel_path
    _add_rate(file_el, fps)
    ET.SubElement(file_el, "duration").text = str(duration)
    media_el = ET.SubElement(file_el, "media")
    aud_el = ET.SubElement(media_el, "audio")
    ET.SubElement(aud_el, "channelcount").text = "1"
    if ducking_keyframes:
        _add_audio_levels_filter(clip, ducking_keyframes)


def export_nle_xml(
    state_or_path: dict | str | Path,
    output_dir: str | Path,
    *,
    video_dir: str | Path | None = None,
    width: int = 1280,
    height: int = 720,
) -> dict:
    """Export sequence-state.json to Final Cut Pro 7 XML (sequence-project.xml)."""
    state_dir: Path | None = None
    if isinstance(state_or_path, dict):
        state = state_or_path
    else:
        state_path = Path(state_or_path)
        if not state_path.is_file():
            raise FileNotFoundError(f"Sequence state not found: {state_path}")
        state_dir = state_path.resolve().parent
        state = json.loads(state_path.read_text(encoding="utf-8"))

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    media_video_dir = out_dir / "media" / "video"
    media_audio_dir = out_dir / "media" / "audio"

    sequence_id = state.get("sequence_id") or "SEQUENCE"
    fps = int(state.get("fps") or 24)
    total_frames = int(state.get("total_frames") or 0)
    tracks = state.get("tracks") or {}
    shots = tracks.get("shots") or []
    audio_timeline = tracks.get("audio_timeline") or []

    v_dir_path = Path(video_dir) if video_dir else (state_dir / "video" if state_dir else None)

    xmeml = ET.Element("xmeml", version="4")
    seq = ET.SubElement(xmeml, "sequence", id=f"seq-{sequence_id}")
    ET.SubElement(seq, "name").text = sequence_id
    ET.SubElement(seq, "duration").text = str(total_frames)
    _add_rate(seq, fps)

    media = ET.SubElement(seq, "media")

    # Video Tracks V1 (Master) & V2 (B-Roll)
    video = ET.SubElement(media, "video")
    fmt = ET.SubElement(video, "format")
    sc = ET.SubElement(fmt, "samplecharacteristics")
    ET.SubElement(sc, "width").text = str(width)
    ET.SubElement(sc, "height").text = str(height)
    v1_track = ET.SubElement(video, "track")
    v2_track = ET.SubElement(video, "track")

    v1_shots = [s for s in shots if str(s.get("track_level") or "V1").upper() != "V2"]
    v2_shots = [s for s in shots if str(s.get("track_level") or "V1").upper() == "V2"]

    for tnum, (v_track, track_shots) in enumerate(((v1_track, v1_shots), (v2_track, v2_shots)), start=1):
        for idx, shot in enumerate(track_shots, start=1):
            shot_id = shot["shot_id"]
            filename = f"{shot_id}.mp4"
            rel_video = f"media/video/{filename}"
            if v_dir_path and (v_dir_path / filename).is_file():
                media_video_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(v_dir_path / filename, media_video_dir / filename)
            _add_video_clipitem(v_track, tnum, idx, shot, fps, width, height, rel_video)
            if idx < len(track_shots):
                tr = shot.get("transition") or {}
                if tr.get("type") == "cross_dissolve" and float(tr.get("duration_sec") or 0.0) > 0:
                    _add_transitionitem(
                        v_track,
                        int(shot["end_frame"]),
                        float(tr["duration_sec"]),
                        fps,
                    )

    # Audio Tracks: A1 (tts), A2 (foley/sfx), A3 (bgm)
    audio = ET.SubElement(media, "audio")
    ET.SubElement(audio, "numOutputChannels").text = "2"
    a1_track = ET.SubElement(audio, "track")
    a2_track = ET.SubElement(audio, "track")
    a3_track = ET.SubElement(audio, "track")

    track_buckets = {1: [], 2: [], 3: []}
    for cue in audio_timeline:
        ttype = (cue.get("track_type") or "").lower()
        if ttype == "tts":
            track_buckets[1].append(cue)
        elif ttype == "bgm":
            track_buckets[3].append(cue)
        else:
            track_buckets[2].append(cue)

    track_els = {1: a1_track, 2: a2_track, 3: a3_track}
    mix_settings = (state.get("global_locks") or {}).get("audio_mix_settings") or {}
    tts_cues = track_buckets[1]
    audio_clips = 0
    for tnum in (1, 2, 3):
        for idx, cue in enumerate(track_buckets[tnum], start=1):
            audio_id = cue["audio_id"]
            src_wav = _resolve_asset(cue.get("asset_path"), state_dir)
            filename = src_wav.name if src_wav else f"{audio_id}.wav"
            rel_audio = f"media/audio/{filename}"
            if src_wav and src_wav.is_file():
                media_audio_dir.mkdir(parents=True, exist_ok=True)
                dst_wav = media_audio_dir / filename
                if os.path.abspath(src_wav) != os.path.abspath(dst_wav):
                    shutil.copy2(src_wav, dst_wav)
            kfs = (
                _compute_bgm_ducking_keyframes(cue, tts_cues, fps, mix_settings)
                if tnum == 3
                else None
            )
            _add_audio_clipitem(track_els[tnum], tnum, idx, cue, fps, rel_audio, ducking_keyframes=kfs)
            audio_clips += 1

    ET.indent(xmeml, space="  ")
    xml_bytes = ET.tostring(xmeml, encoding="unicode")
    xml_content = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + xml_bytes + "\n"
    xml_path = out_dir / "sequence-project.xml"
    xml_path.write_text(xml_content, encoding="utf-8")

    return {
        "xml_path": str(xml_path),
        "sequence_id": sequence_id,
        "fps": fps,
        "total_frames": total_frames,
        "video_tracks": 2,
        "v1_clips": len(v1_shots),
        "v2_clips": len(v2_shots),
        "video_clips": len(shots),
        "audio_tracks": 3,
        "audio_clips": audio_clips,
    }
