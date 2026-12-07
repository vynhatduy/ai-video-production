#!/usr/bin/env python3
"""Procedural Audio Synthesizer & Manifest Exporter (v1.9.0).

Synthesizes local 16-bit PCM 44100 Hz mono WAV files from ``tracks.audio_timeline``
in ``sequence-state.json`` using Python stdlib (``wave``, ``struct``, ``math``,
``random``), with optional OS native TTS (``say``/``espeak``) and deterministic
offline fallback, mixes them into ``audio/master-audio.wav``, and exports
``audio-manifest.json``.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _to_portable_path(path: Path | str, base_dir: Path | None = None) -> str:
    """Return a relative path (from REPO if inside repo, else from base_dir)."""
    p = Path(os.path.abspath(path))
    if p.is_relative_to(REPO):
        return p.relative_to(REPO).as_posix()
    if base_dir is not None:
        return Path(os.path.relpath(p, Path(os.path.abspath(base_dir)))).as_posix()
    return Path(os.path.relpath(p, REPO)).as_posix()
STATE_MANAGER_PATH = REPO / "pipeline" / "state_manager.py"
AUDIO_CLIENTS_PATH = REPO / "generation-adapter" / "drivers" / "audio_clients.py"

SAMPLE_RATE = 44100
CHANNELS = 1
SAMPLE_WIDTH = 2
MAX_INT16 = 32767


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _db_to_amp(volume_db: float) -> float:
    return min(1.0, max(0.0, 10.0 ** (float(volume_db) / 20.0)))


def _write_wav(path: Path, samples: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = bytearray()
    for s in samples:
        clamped = max(-1.0, min(1.0, s))
        pcm.extend(struct.pack("<h", int(round(clamped * MAX_INT16))))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(pcm))


def _read_wav_mono(path: Path) -> list[float]:
    with wave.open(str(path), "rb") as wf:
        n_frames = wf.getnframes()
        n_ch = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        raw = wf.readframes(n_frames)
    if sampwidth != 2:
        return []
    total_vals = len(raw) // 2
    ints = struct.unpack(f"<{total_vals}h", raw)
    if n_ch == 1:
        return [v / float(MAX_INT16) for v in ints]
    return [ints[i] / float(MAX_INT16) for i in range(0, total_vals, n_ch)]


def _synth_foley_or_sfx(cue_prompt: str, duration_sec: float, amp: float, seed: int) -> list[float]:
    n = max(1, round(duration_sec * SAMPLE_RATE))
    rng = random.Random(seed)
    lower = cue_prompt.lower()
    samples = [0.0] * n

    if any(k in lower for k in ("foot", "step", "walk", "floor", "stand")):
        # Low-frequency footstep thump + short heel transient
        for i in range(n):
            t = i / SAMPLE_RATE
            env = math.exp(-t * 14.0) * min(1.0, t / 0.008)
            thump = math.sin(2.0 * math.pi * (85.0 - 25.0 * min(1.0, t / 0.12)) * t)
            noise = (rng.random() * 2.0 - 1.0) * 0.25 * math.exp(-t * 30.0)
            samples[i] = amp * env * (0.75 * thump + noise)
    elif any(k in lower for k in ("cup", "ceramic", "table", "handle", "door", "metal", "click", "grasp")):
        # Crisp ceramic/metallic contact click + short resonant ring
        for i in range(n):
            t = i / SAMPLE_RATE
            click_env = math.exp(-t * 45.0)
            ring_env = math.exp(-t * 9.0) * min(1.0, t / 0.004)
            click = (rng.random() * 2.0 - 1.0) * 0.4 * click_env
            ring = (
                0.5 * math.sin(2.0 * math.pi * 920.0 * t)
                + 0.3 * math.sin(2.0 * math.pi * 1480.0 * t)
            ) * ring_env
            samples[i] = amp * (click + ring)
    else:
        # Generic tactile foley envelope
        for i in range(n):
            t = i / SAMPLE_RATE
            env = math.exp(-t * 10.0) * min(1.0, t / 0.01)
            tone = math.sin(2.0 * math.pi * 180.0 * t)
            noise = (rng.random() * 2.0 - 1.0) * 0.2
            samples[i] = amp * env * (0.65 * tone + noise)
    return samples


def _synth_tts_fallback(duration_sec: float, amp: float) -> list[float]:
    n = max(1, round(duration_sec * SAMPLE_RATE))
    samples = [0.0] * n
    syllable_hz = 4.0
    for i in range(n):
        t = i / SAMPLE_RATE
        fade = min(1.0, t / 0.02, max(0.0, (duration_sec - t) / 0.02))
        cadence = 0.5 + 0.5 * math.sin(2.0 * math.pi * syllable_hz * t)
        f0 = 240.0 + 40.0 * math.sin(2.0 * math.pi * 1.5 * t)
        voice = (
            0.65 * math.sin(2.0 * math.pi * f0 * t)
            + 0.35 * math.sin(2.0 * math.pi * (f0 * 2.0) * t)
        )
        samples[i] = amp * fade * cadence * voice
    return samples


def _try_native_tts(tts_text: str, out_wav: Path) -> bool:
    espeak = shutil.which("espeak") or shutil.which("espeak-ng")
    if espeak:
        res = subprocess.run(
            [espeak, "-w", str(out_wav), tts_text],
            capture_output=True,
            text=True,
        )
        return res.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 44
    say = shutil.which("say")
    if say:
        res = subprocess.run(
            [say, "-o", str(out_wav), "--data-format=LEI16@44100", tts_text],
            capture_output=True,
            text=True,
        )
        return res.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 44
    return False


def _synth_bgm(duration_sec: float, amp: float, seed: int) -> list[float]:
    n = max(1, round(duration_sec * SAMPLE_RATE))
    rng = random.Random(seed)
    samples = [0.0] * n
    fade_sec = min(0.25, duration_sec * 0.25)
    for i in range(n):
        t = i / SAMPLE_RATE
        fade = 1.0
        if fade_sec > 0:
            fade = min(1.0, t / fade_sec, max(0.0, (duration_sec - t) / fade_sec))
        pad = (
            0.5 * math.sin(2.0 * math.pi * 110.0 * t)
            + 0.3 * math.sin(2.0 * math.pi * 165.0 * t)
            + 0.2 * math.sin(2.0 * math.pi * 220.0 * t)
        )
        air = (rng.random() * 2.0 - 1.0) * 0.05
        samples[i] = amp * fade * (0.6 * pad + air)
    return samples


def _resolve_existing_asset(asset_path: str | None, out_dir: Path) -> Path | None:
    if not asset_path:
        return None
    raw = Path(asset_path)
    candidates = [raw] if raw.is_absolute() else [out_dir / raw, REPO / raw]
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def _decode_audio_to_samples(
    asset_file: Path,
    track_type: str,
    cue: dict,
    dur: float,
    amp: float,
    seed: int,
) -> list[float]:
    if asset_file.suffix.lower() == ".wav":
        samples = _read_wav_mono(asset_file)
        if samples:
            return samples
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp_d:
            tmp_wav = Path(tmp_d) / "decoded.wav"
            res = subprocess.run(
                [ffmpeg, "-y", "-i", str(asset_file), "-ac", "1", "-ar", str(SAMPLE_RATE), str(tmp_wav)],
                capture_output=True,
                text=True,
            )
            if res.returncode == 0 and tmp_wav.is_file():
                samples = _read_wav_mono(tmp_wav)
                if samples:
                    return samples
    if track_type == "tts":
        return _synth_tts_fallback(dur, amp)
    if track_type == "bgm":
        return _synth_bgm(dur, amp, seed=seed)
    return _synth_foley_or_sfx(cue.get("cue_prompt", ""), dur, amp, seed=seed)


def synthesize_sequence_audio(
    sequence_state_path: str | Path,
    output_dir: str | Path | None = None,
    write_state: bool = True,
    tts_client=None,
    sfx_client=None,
    bgm_client=None,
) -> dict:
    """Synthesize WAV cues and master-audio.wav from sequence-state.json."""
    state_path = Path(sequence_state_path)
    if not state_path.is_file():
        raise FileNotFoundError(f"Sequence state not found: {state_path}")
    state = json.loads(state_path.read_text(encoding="utf-8"))

    out_dir = Path(output_dir) if output_dir is not None else state_path.parent
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    scene_id = str(state.get("sequence_id") or "SCENE_001")
    raw_dir = out_dir / scene_id / "audio" / "raw"

    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    elevenlabs_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    music_key = os.environ.get("MUSIC_API_KEY", "").strip()
    if tts_client is None and openai_key and AUDIO_CLIENTS_PATH.is_file():
        ac_mod = _load("audio_clients", AUDIO_CLIENTS_PATH)
        tts_client = ac_mod.OpenAITTSClient()
    if sfx_client is None and elevenlabs_key and AUDIO_CLIENTS_PATH.is_file():
        ac_mod = _load("audio_clients", AUDIO_CLIENTS_PATH)
        sfx_client = ac_mod.ElevenLabsSFXClient()
    if bgm_client is None and music_key and AUDIO_CLIENTS_PATH.is_file():
        ac_mod = _load("audio_clients", AUDIO_CLIENTS_PATH)
        bgm_client = ac_mod.MusicGenClient()

    total_dur = float(state.get("total_duration_sec", 0.0))
    total_samples = max(1, round(total_dur * SAMPLE_RATE))
    master_buf = [0.0] * total_samples

    manifest_cues: list[dict] = []
    timeline = state.get("tracks", {}).get("audio_timeline", [])

    for idx, cue in enumerate(timeline):
        audio_id = cue["audio_id"]
        track_type = cue["track_type"]
        start_sec = float(cue["start_sec"])
        end_sec = float(cue["end_sec"])
        dur = max(0.05, end_sec - start_sec)
        amp = _db_to_amp(float(cue.get("volume_db", -6.0)))
        wav_path = audio_dir / f"{audio_id}.wav"
        existing_asset = _resolve_existing_asset(cue.get("asset_path"), out_dir)
        cloud_provider = None

        if existing_asset is not None:
            cue_samples = _decode_audio_to_samples(
                existing_asset, track_type, cue, dur, amp, seed=2000 + idx
            )
            if existing_asset.resolve() != wav_path.resolve():
                _write_wav(wav_path, cue_samples)
        elif track_type == "tts" and cue.get("tts_text") and tts_client is not None:
            raw_file = raw_dir / f"{audio_id}.mp3"
            tts_client.generate_and_download(
                cue["tts_text"],
                raw_file,
                openai_key or None,
                voice=cue.get("voice") or "alloy",
            )
            cue["asset_path"] = _to_portable_path(raw_file, out_dir)
            cloud_provider = "openai_tts"
            cue_samples = _decode_audio_to_samples(
                raw_file, track_type, cue, dur, amp, seed=2000 + idx
            )
            _write_wav(wav_path, cue_samples)
        elif track_type in ("sfx", "foley") and cue.get("cue_prompt") and sfx_client is not None:
            raw_file = raw_dir / f"{audio_id}.mp3"
            sfx_client.generate_and_download(
                cue["cue_prompt"],
                raw_file,
                elevenlabs_key or None,
                duration_seconds=dur,
            )
            cue["asset_path"] = _to_portable_path(raw_file, out_dir)
            cloud_provider = "elevenlabs_sfx"
            cue_samples = _decode_audio_to_samples(
                raw_file, track_type, cue, dur, amp, seed=2000 + idx
            )
            _write_wav(wav_path, cue_samples)
        elif track_type == "tts" and cue.get("tts_text") and _try_native_tts(cue["tts_text"], wav_path):
            cue_samples = _read_wav_mono(wav_path)
            if not cue_samples:
                cue_samples = _synth_tts_fallback(dur, amp)
                _write_wav(wav_path, cue_samples)
            cue["asset_path"] = _to_portable_path(wav_path, out_dir)
        elif track_type == "tts":
            cue_samples = _synth_tts_fallback(dur, amp)
            _write_wav(wav_path, cue_samples)
            cue["asset_path"] = _to_portable_path(wav_path, out_dir)
        elif track_type == "bgm" and cue.get("cue_prompt") and bgm_client is not None:
            raw_file = raw_dir / f"{audio_id}.mp3"
            bgm_client.generate_and_download(
                cue["cue_prompt"],
                raw_file,
                music_key or None,
                duration_seconds=dur,
            )
            cue["asset_path"] = _to_portable_path(raw_file, out_dir)
            cloud_provider = "musicgen_bgm"
            cue_samples = _decode_audio_to_samples(
                raw_file, track_type, cue, dur, amp, seed=1000 + idx
            )
            _write_wav(wav_path, cue_samples)
        elif track_type == "bgm":
            cue_samples = _synth_bgm(dur, amp, seed=1000 + idx)
            _write_wav(wav_path, cue_samples)
            cue["asset_path"] = _to_portable_path(wav_path, out_dir)
        else:
            cue_samples = _synth_foley_or_sfx(
                cue.get("cue_prompt", ""), dur, amp, seed=2000 + idx
            )
            _write_wav(wav_path, cue_samples)
            cue["asset_path"] = _to_portable_path(wav_path, out_dir)

        start_idx = max(0, round(start_sec * SAMPLE_RATE))
        for j, val in enumerate(cue_samples):
            pos = start_idx + j
            if pos >= total_samples:
                break
            master_buf[pos] += val

        cue_entry = {
            "audio_id": audio_id,
            "track_type": track_type,
            "shot_id": cue.get("shot_id"),
            "sync_to_event_id": cue.get("sync_to_event_id"),
            "start_sec": start_sec,
            "end_sec": end_sec,
            "cue_prompt": cue.get("cue_prompt", ""),
            "volume_db": float(cue.get("volume_db", -6.0)),
            "asset_path": cue.get("asset_path"),
            "wav_path": _to_portable_path(wav_path, out_dir),
            "sha256": _sha256_file(wav_path),
        }
        if cloud_provider is not None:
            cue_entry["cloud_provider"] = cloud_provider
        manifest_cues.append(cue_entry)

    master_path = audio_dir / "master-audio.wav"
    _write_wav(master_path, master_buf)

    manifest = {
        "sequence_id": state.get("sequence_id"),
        "total_duration_sec": total_dur,
        "sample_rate": SAMPLE_RATE,
        "channels": CHANNELS,
        "master_wav_path": _to_portable_path(master_path, out_dir),
        "master_sha256": _sha256_file(master_path),
        "cue_count": len(manifest_cues),
        "cues": manifest_cues,
    }
    manifest_path = out_dir / "audio-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    if write_state:
        sm = _load("state_manager", STATE_MANAGER_PATH)
        state["audit_status"]["state_hash"] = sm.compute_state_hash(state)
        state_path.write_text(
            json.dumps(state, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return manifest
