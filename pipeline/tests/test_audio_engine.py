#!/usr/bin/env python3
"""Unit tests for pipeline/audio_engine.py (TDD)."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
AUDIO_ENGINE_PATH = REPO / "pipeline" / "audio_engine.py"
CLI_PATH = REPO / "cli.py"
SCRIPT02_PATH = REPO / "composer" / "examples" / "office-coffee-break.script.json"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestAudioEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ae = _load("audio_engine", AUDIO_ENGINE_PATH)

    def test_synthesize_sequence_audio_for_scene002_before_and_after_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            res = subprocess.run(
                [sys.executable, str(CLI_PATH), "compose", str(SCRIPT02_PATH), "--output-dir", str(out_dir)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            state_path = out_dir / "sequence-state.json"

            # Run audio synthesis before patch
            manifest = self.ae.synthesize_sequence_audio(state_path, out_dir)
            self.assertTrue((out_dir / "audio-manifest.json").is_file())
            master_wav = Path(manifest["master_wav_path"])
            if not master_wav.is_absolute():
                master_wav = out_dir / master_wav
            self.assertTrue(master_wav.is_file())
            with wave.open(str(master_wav), "rb") as wf:
                self.assertEqual(wf.getframerate(), 44100)
                self.assertEqual(wf.getnchannels(), 1)
                self.assertGreater(wf.getnframes(), 0)
                dur = wf.getnframes() / wf.getframerate()
                self.assertAlmostEqual(dur, 5.75, places=3)

            for cue in manifest["cues"]:
                cue_wav = Path(cue["wav_path"])
                if not cue_wav.is_absolute():
                    cue_wav = out_dir / cue_wav
                with wave.open(str(cue_wav), "rb") as wf:
                    self.assertGreater(wf.getnframes(), 0)

            # Now patch +0.5s on Shot 001 event and re-synthesize audio
            state = json.loads(state_path.read_text(encoding="utf-8"))
            ev_id = state["tracks"]["shots"][0]["blueprint"]["motion_timeline"][0]["motion_id"]
            ops_file = Path(tmp) / "ops.json"
            ops_file.write_text(
                json.dumps([
                    {
                        "op": "update_event_duration",
                        "shot_id": "SCENE_002_SHOT_001",
                        "motion_id": ev_id,
                        "delta_sec": 0.5,
                    }
                ]),
                encoding="utf-8",
            )
            res_p = subprocess.run(
                [sys.executable, str(CLI_PATH), "patch", str(state_path), "--ops", str(ops_file), "--strict"],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_p.returncode, 0, res_p.stderr)

            manifest2 = self.ae.synthesize_sequence_audio(state_path, out_dir)
            master_wav2 = Path(manifest2["master_wav_path"])
            if not master_wav2.is_absolute():
                master_wav2 = out_dir / master_wav2
            with wave.open(str(master_wav2), "rb") as wf:
                dur2 = wf.getnframes() / wf.getframerate()
                self.assertAlmostEqual(dur2, 6.25, places=3)

    def test_tts_and_bgm_synthesis_fallback_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "sequence-state.json"
            state = {
                "schema_version": "1.0",
                "sequence_id": "SCENE_099",
                "fps": 24,
                "total_frames": 48,
                "total_duration_sec": 2.0,
                "active_theme": None,
                "global_locks": {
                    "characters": [],
                    "environment_id": "ENV_TEST",
                    "lighting_preset": None,
                },
                "tracks": {
                    "shots": [],
                    "handoffs": [],
                    "audio_timeline": [
                        {
                            "audio_id": "AUD_TTS_01",
                            "track_type": "tts",
                            "shot_id": "SCENE_099_SHOT_001",
                            "sync_to_event_id": None,
                            "offset_sec": 0.0,
                            "start_sec": 0.1,
                            "end_sec": 0.9,
                            "cue_prompt": "Line 1",
                            "tts_text": "Hello world",
                            "volume_db": -3.0,
                            "asset_path": None,
                        },
                        {
                            "audio_id": "AUD_BGM_01",
                            "track_type": "bgm",
                            "shot_id": "SCENE_099_SHOT_001",
                            "sync_to_event_id": None,
                            "offset_sec": 0.0,
                            "start_sec": 0.0,
                            "end_sec": 2.0,
                            "cue_prompt": "Room tone",
                            "tts_text": None,
                            "volume_db": -16.0,
                            "asset_path": None,
                        },
                    ],
                },
                "audit_status": {
                    "overall_status": "PASS",
                    "errors": 0,
                    "warnings": 0,
                    "state_hash": "0" * 64,
                },
            }
            state_path.write_text(json.dumps(state), encoding="utf-8")
            manifest = self.ae.synthesize_sequence_audio(
                state_path, tmp, write_state=False
            )
            self.assertEqual(len(manifest["cues"]), 2)
            for cue in manifest["cues"]:
                cue_wav = Path(cue["wav_path"])
                if not cue_wav.is_absolute():
                    cue_wav = Path(tmp) / cue_wav
                with wave.open(str(cue_wav), "rb") as wf:
                    self.assertGreater(wf.getnframes(), 0)

    def test_cloud_audio_routes_tts_to_openai_and_sfx_foley_to_elevenlabs(self):
        class _FakeClient:
            def __init__(self, tag):
                self.tag = tag
                self.calls = []

            def generate_and_download(self, prompt, output_path, api_key=None, **kwargs):
                out = Path(output_path)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(f"CLOUD_{self.tag}_{len(self.calls)}".encode("ascii"))
                self.calls.append((prompt, out, api_key, kwargs))
                return out

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "sequence-state.json"
            state = {
                "sequence_id": "SCENE_099",
                "total_duration_sec": 3.0,
                "tracks": {
                    "shots": [],
                    "audio_timeline": [
                        {
                            "audio_id": "AUD_TTS_01",
                            "track_type": "tts",
                            "shot_id": "SCENE_099_SHOT_001",
                            "sync_to_event_id": None,
                            "offset_sec": 0.0,
                            "start_sec": 0.0,
                            "end_sec": 1.0,
                            "cue_prompt": "Narration",
                            "tts_text": "Mở cửa bước vào",
                            "voice": "nova",
                            "volume_db": -3.0,
                            "asset_path": None,
                        },
                        {
                            "audio_id": "AUD_SFX_01",
                            "track_type": "sfx",
                            "shot_id": "SCENE_099_SHOT_001",
                            "sync_to_event_id": None,
                            "offset_sec": 0.0,
                            "start_sec": 1.0,
                            "end_sec": 1.8,
                            "cue_prompt": "Door latch metallic click",
                            "tts_text": None,
                            "volume_db": -6.0,
                            "asset_path": None,
                        },
                        {
                            "audio_id": "AUD_FOLEY_01",
                            "track_type": "foley",
                            "shot_id": "SCENE_099_SHOT_001",
                            "sync_to_event_id": None,
                            "offset_sec": 0.0,
                            "start_sec": 1.8,
                            "end_sec": 2.8,
                            "cue_prompt": "Footsteps on office floor",
                            "tts_text": None,
                            "volume_db": -6.0,
                            "asset_path": None,
                        },
                    ],
                },
                "audit_status": {
                    "overall_status": "PASS",
                    "errors": 0,
                    "warnings": 0,
                    "state_hash": "0" * 64,
                },
            }
            state_path.write_text(json.dumps(state), encoding="utf-8")
            fake_tts = _FakeClient("TTS")
            fake_sfx = _FakeClient("SFX")

            with mock.patch.dict(
                os.environ,
                {"OPENAI_API_KEY": "sk-test", "ELEVENLABS_API_KEY": "el-test"},
            ):
                manifest = self.ae.synthesize_sequence_audio(
                    state_path,
                    tmp,
                    write_state=True,
                    tts_client=fake_tts,
                    sfx_client=fake_sfx,
                )

            self.assertEqual(len(fake_tts.calls), 1)
            self.assertEqual(fake_tts.calls[0][0], "Mở cửa bước vào")
            self.assertEqual(fake_tts.calls[0][3].get("voice"), "nova")
            self.assertIn("SCENE_099/audio/raw/AUD_TTS_01.mp3", fake_tts.calls[0][1].as_posix())

            self.assertEqual(len(fake_sfx.calls), 2)
            self.assertEqual(fake_sfx.calls[0][0], "Door latch metallic click")
            self.assertEqual(fake_sfx.calls[1][0], "Footsteps on office floor")
            self.assertIn("SCENE_099/audio/raw/AUD_SFX_01.mp3", fake_sfx.calls[0][1].as_posix())
            self.assertIn("SCENE_099/audio/raw/AUD_FOLEY_01.mp3", fake_sfx.calls[1][1].as_posix())

            updated_state = json.loads(state_path.read_text(encoding="utf-8"))
            assets = [c["asset_path"] for c in updated_state["tracks"]["audio_timeline"]]
            self.assertTrue(all("SCENE_099/audio/raw/" in a for a in assets))
            self.assertEqual(manifest["cues"][0]["cloud_provider"], "openai_tts")
            self.assertEqual(manifest["cues"][1]["cloud_provider"], "elevenlabs_sfx")

            # Second run with existing asset_path should reuse cache and not call cloud APIs
            fake_tts.calls.clear()
            fake_sfx.calls.clear()
            self.ae.synthesize_sequence_audio(
                state_path,
                tmp,
                write_state=False,
                tts_client=fake_tts,
                sfx_client=fake_sfx,
            )
            self.assertEqual(len(fake_tts.calls), 0)
            self.assertEqual(len(fake_sfx.calls), 0)

    def test_cloud_audio_routes_bgm_to_musicgen_and_caches(self):
        class _FakeBGMClient:
            def __init__(self):
                self.calls = []

            def generate_and_download(self, prompt, output_path, api_key=None, **kwargs):
                out = Path(output_path)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(b"CLOUD_BGM_0")
                self.calls.append((prompt, out, api_key, kwargs))
                return out

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "sequence-state.json"
            state = {
                "sequence_id": "SCENE_099",
                "total_duration_sec": 2.0,
                "tracks": {
                    "shots": [],
                    "audio_timeline": [
                        {
                            "audio_id": "AUD_BGM_01",
                            "track_type": "bgm",
                            "shot_id": "SCENE_099_SHOT_001",
                            "sync_to_event_id": None,
                            "offset_sec": 0.0,
                            "start_sec": 0.0,
                            "end_sec": 2.0,
                            "cue_prompt": "Warm lo-fi office morning beat",
                            "tts_text": None,
                            "volume_db": -14.0,
                            "asset_path": None,
                        },
                    ],
                },
                "audit_status": {
                    "overall_status": "PASS",
                    "errors": 0,
                    "warnings": 0,
                    "state_hash": "0" * 64,
                },
            }
            state_path.write_text(json.dumps(state), encoding="utf-8")
            fake_bgm = _FakeBGMClient()

            with mock.patch.dict(os.environ, {"MUSIC_API_KEY": "music-test-key"}):
                manifest = self.ae.synthesize_sequence_audio(
                    state_path,
                    tmp,
                    write_state=True,
                    bgm_client=fake_bgm,
                )

            self.assertEqual(len(fake_bgm.calls), 1)
            self.assertEqual(fake_bgm.calls[0][0], "Warm lo-fi office morning beat")
            self.assertIn("SCENE_099/audio/raw/AUD_BGM_01.mp3", fake_bgm.calls[0][1].as_posix())
            self.assertEqual(manifest["cues"][0]["cloud_provider"], "musicgen_bgm")

            # Second run reuses cached asset_path without calling MusicGenClient again
            fake_bgm.calls.clear()
            self.ae.synthesize_sequence_audio(
                state_path,
                tmp,
                write_state=False,
                bgm_client=fake_bgm,
            )
            self.assertEqual(len(fake_bgm.calls), 0)


if __name__ == "__main__":
    unittest.main()
