#!/usr/bin/env python3
"""TDD tests for Web Audio API & Audio Track Lane in html_preview_generator.py."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PREVIEW_GEN_PATH = REPO / "generation-adapter" / "html_preview_generator.py"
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


class TestHtmlPreviewAudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gen = _load("html_preview_generator", PREVIEW_GEN_PATH)

    def test_preview_contains_audio_track_lane_web_audio_and_audio_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            res1 = subprocess.run(
                [sys.executable, str(CLI_PATH), "compose", str(SCRIPT02_PATH), "--output-dir", str(out_dir)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res1.returncode, 0, res1.stderr)
            res2 = subprocess.run(
                [sys.executable, str(CLI_PATH), "audio", str(out_dir / "sequence-state.json")],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)

            html_path = out_dir / "sequence-preview.html"
            self.gen.write_preview(out_dir / "sequence-manifest.json", html_path)
            html = html_path.read_text(encoding="utf-8")

            self.assertIn("AudioContext", html)
            self.assertIn("audio-lane", html)
            self.assertIn("btn-mute", html)
            self.assertIn("volume-slider", html)
            self.assertIn("AUD_001", html)
            self.assertIn("wav_base64", html)


if __name__ == "__main__":
    unittest.main()
