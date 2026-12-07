#!/usr/bin/env python3
"""TDD tests for FFmpeg audio muxing in ffmpeg_local_renderer.py & cli.py run."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RENDERER_PATH = REPO / "pipeline" / "ffmpeg_local_renderer.py"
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


class TestFfmpegAudioMux(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rend = _load("ffmpeg_local_renderer", RENDERER_PATH)

    def test_render_with_audio_muxes_h264_and_aac_and_without_audio_stays_silent(self):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg/ffprobe not installed")

        with tempfile.TemporaryDirectory() as tmp:
            # 1. With audio via `cli.py run`
            out_dir = Path(tmp) / "SCENE_002_AUDIO"
            res_run = subprocess.run(
                [sys.executable, str(CLI_PATH), "run", str(SCRIPT02_PATH), "--output-dir", str(out_dir)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_run.returncode, 0, res_run.stderr)
            self.assertTrue((out_dir / "audio" / "master-audio.wav").is_file())
            self.assertTrue((out_dir / "audio-manifest.json").is_file())
            html = (out_dir / "sequence-preview.html").read_text(encoding="utf-8")
            self.assertIn("AudioContext", html)
            self.assertIn("AUD_001", html)

            vid_dir = out_dir / "video"
            report = self.rend.render(
                out_dir / "sequence-manifest.json",
                vid_dir,
                skip_approval=True,
            )
            self.assertTrue(report["has_audio"])
            self.assertEqual(report["audio_codec"], "aac")
            self.assertGreater(report["audio_duration_sec"], 0.0)

            sh_text = (out_dir / "render_local_ffmpeg.sh").read_text(encoding="utf-8")
            self.assertIn("-c:a aac", sh_text)

            final_mp4 = vid_dir / "final-sequence.mp4"
            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error",
                    "-show_entries", "stream=codec_type,codec_name",
                    "-of", "json", str(final_mp4),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            streams = json.loads(probe.stdout)["streams"]
            codecs = {s["codec_type"]: s["codec_name"] for s in streams}
            self.assertEqual(codecs.get("video"), "h264")
            self.assertEqual(codecs.get("audio"), "aac")

            # 2. Without audio (compose only, delete audio/master-audio.wav)
            out_silent = Path(tmp) / "SCENE_002_SILENT"
            res_comp = subprocess.run(
                [sys.executable, str(CLI_PATH), "compose", str(SCRIPT02_PATH), "--output-dir", str(out_silent)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_comp.returncode, 0, res_comp.stderr)
            rep_silent = self.rend.render(
                out_silent / "sequence-manifest.json",
                out_silent / "video",
                skip_approval=True,
            )
            self.assertFalse(rep_silent["has_audio"])
            self.assertIsNone(rep_silent["audio_codec"])


if __name__ == "__main__":
    unittest.main()
