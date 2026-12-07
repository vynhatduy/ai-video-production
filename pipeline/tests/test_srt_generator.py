#!/usr/bin/env python3
"""TDD tests for SRT Subtitles Generator (v2.8.0)."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRT_PATH = REPO_ROOT / "pipeline" / "srt_generator.py"
CLI_PATH = REPO_ROOT / "cli.py"


def _load_srt():
    spec = importlib.util.spec_from_file_location("srt_generator", SRT_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sample_state() -> dict:
    return {
        "schema_version": "1.0",
        "sequence_id": "SCENE_SUB_01",
        "fps": 24,
        "total_frames": 240,
        "total_duration_sec": 10.0,
        "tracks": {
            "shots": [],
            "handoffs": [],
            "audio_timeline": [
                {
                    "audio_id": "AUD_BGM_01",
                    "track_type": "bgm",
                    "start_sec": 0.0,
                    "end_sec": 10.0,
                    "cue_prompt": "ambient pad",
                    "tts_text": None,
                },
                {
                    "audio_id": "AUD_TTS_02",
                    "track_type": "tts",
                    "start_sec": 3.5,
                    "end_sec": 8.125,
                    "cue_prompt": "dialogue 2",
                    "tts_text": "This is a much longer line of dialogue that should wrap naturally onto two lines for readability.",
                },
                {
                    "audio_id": "AUD_TTS_01",
                    "track_type": "tts",
                    "start_sec": 0.25,
                    "end_sec": 2.5,
                    "cue_prompt": "dialogue 1",
                    "tts_text": "Welcome to the studio.",
                },
                {
                    "audio_id": "AUD_TTS_EMPTY",
                    "track_type": "tts",
                    "start_sec": 8.5,
                    "end_sec": 9.5,
                    "cue_prompt": "empty",
                    "tts_text": "   ",
                },
                {
                    "audio_id": "AUD_FOLEY_01",
                    "track_type": "foley",
                    "start_sec": 1.0,
                    "end_sec": 1.5,
                    "cue_prompt": "footstep",
                    "tts_text": "ignored because foley",
                },
            ],
        },
    }


class TestSrtGenerator(unittest.TestCase):
    def test_format_srt_timestamp_standard_and_hours(self):
        mod = _load_srt()
        self.assertEqual(mod.format_srt_timestamp(0.0), "00:00:00,000")
        self.assertEqual(mod.format_srt_timestamp(0.25), "00:00:00,250")
        self.assertEqual(mod.format_srt_timestamp(65.125), "00:01:05,125")
        self.assertEqual(mod.format_srt_timestamp(3661.999), "01:01:01,999")
        # Negative clamps to zero; rounding 0.9999 -> 1.000
        self.assertEqual(mod.format_srt_timestamp(-2.0), "00:00:00,000")
        self.assertEqual(mod.format_srt_timestamp(1.9999), "00:00:02,000")

    def test_wrap_subtitle_text_natural_breaks(self):
        mod = _load_srt()
        short = "Hello world."
        self.assertEqual(mod.wrap_subtitle_text(short, max_chars=42), "Hello world.")

        long_line = "This is a much longer line of dialogue that should wrap naturally."
        wrapped = mod.wrap_subtitle_text(long_line, max_chars=42)
        lines = wrapped.splitlines()
        self.assertGreaterEqual(len(lines), 2)
        for line in lines:
            self.assertLessEqual(len(line), 42)
        self.assertEqual(" ".join(lines), long_line)

    def test_extract_filters_tts_and_sorts_by_start_time(self):
        mod = _load_srt()
        subs = mod.extract_subtitles_from_state(_sample_state())
        self.assertEqual(len(subs), 2)
        self.assertEqual(subs[0]["index"], 1)
        self.assertEqual(subs[0]["start"], 0.25)
        self.assertEqual(subs[0]["end"], 2.5)
        self.assertEqual(subs[0]["text"], "Welcome to the studio.")
        self.assertEqual(subs[1]["index"], 2)
        self.assertEqual(subs[1]["start"], 3.5)
        self.assertEqual(subs[1]["end"], 8.125)

    def test_generate_srt_writes_valid_subrip_file(self):
        mod = _load_srt()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            state_path = tmp_dir / "sequence-state.json"
            state_path.write_text(json.dumps(_sample_state()), encoding="utf-8")
            out_dir = tmp_dir / "out"
            res = mod.generate_srt(state_path, out_dir)
            srt_file = Path(res["srt_path"])
            self.assertTrue(srt_file.is_file())
            self.assertEqual(srt_file.name, "sequence-subtitles.srt")
            self.assertEqual(res["cue_count"], 2)
            content = srt_file.read_text(encoding="utf-8")
            blocks = [b.strip() for b in content.strip().split("\n\n") if b.strip()]
            self.assertEqual(len(blocks), 2)
            self.assertTrue(blocks[0].startswith("1\n00:00:00,250 --> 00:00:02,500\nWelcome to the studio."))
            self.assertTrue(blocks[1].startswith("2\n00:00:03,500 --> 00:00:08,125\n"))
            for line in blocks[1].splitlines()[2:]:
                self.assertLessEqual(len(line), 42)

    def test_generate_srt_empty_when_no_tts(self):
        mod = _load_srt()
        state = _sample_state()
        state["tracks"]["audio_timeline"] = [
            {"audio_id": "AUD_BGM", "track_type": "bgm", "start_sec": 0.0, "end_sec": 3.0, "tts_text": None}
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            state_path = tmp_dir / "sequence-state.json"
            state_path.write_text(json.dumps(state), encoding="utf-8")
            res = mod.generate_srt(state_path, tmp_dir)
            self.assertEqual(res["cue_count"], 0)
            self.assertEqual(Path(res["srt_path"]).read_text(encoding="utf-8"), "")

    def test_cli_export_srt_subcommand(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            state_path = tmp_dir / "sequence-state.json"
            state_path.write_text(json.dumps(_sample_state()), encoding="utf-8")
            out_dir = tmp_dir / "subs"
            proc = subprocess.run(
                [sys.executable, str(CLI_PATH), "export-srt", str(state_path), "--output-dir", str(out_dir)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("EXPORT-SRT", proc.stdout)
            self.assertTrue((out_dir / "sequence-subtitles.srt").is_file())


if __name__ == "__main__":
    unittest.main()
