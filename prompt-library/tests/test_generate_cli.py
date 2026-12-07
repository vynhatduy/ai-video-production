#!/usr/bin/env python3
"""Integration & CLI tests for `cli.py generate` (v1.10.0)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLI = REPO / "cli.py"
PYTHON = sys.executable


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [PYTHON, str(CLI), *args],
        cwd=str(REPO),
        capture_output=True,
        text=True,
    )


class TestGenerateCLI(unittest.TestCase):
    def test_generate_script_only_creates_valid_scene_script(self):
        prompt = "Một người đứng dậy, đi tới bàn và cầm cốc, phong cách cinematic"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "gen_out"
            res = _run_cli("generate", prompt, "--output-dir", str(out_dir))
            self.assertEqual(res.returncode, 0, res.stderr)
            script_path = out_dir / "scene-script.json"
            self.assertTrue(script_path.is_file())
            data = json.loads(script_path.read_text(encoding="utf-8"))
            self.assertEqual(data["theme"], "cinematic-atmospheric")
            self.assertEqual(
                [s["template"] for s in data["shots"]],
                ["sit_to_stand", "walk_segment", "reach_and_grasp"],
            )

    def test_generate_auto_run_produces_full_bundle_and_mp4(self):
        prompt = "Một người đứng dậy, đi tới bàn và cầm cốc, phong cách cinematic"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "auto_out"
            res = _run_cli(
                "generate", prompt, "--output-dir", str(out_dir), "--auto-run"
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue((out_dir / "scene-script.json").is_file())
            self.assertTrue((out_dir / "sequence-manifest.json").is_file())
            self.assertTrue((out_dir / "sequence-state.json").is_file())
            self.assertTrue((out_dir / "audio-manifest.json").is_file())
            self.assertTrue((out_dir / "sequence-preview.html").is_file())
            self.assertTrue((out_dir / "comfyui-bundle").is_dir())
            mp4_files = list((out_dir / "video").glob("*.mp4"))
            self.assertGreaterEqual(len(mp4_files), 1, f"No mp4 in {out_dir / 'video'}")

    def test_generate_empty_prompt_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = _run_cli("generate", "   ", "--output-dir", tmp)
            self.assertEqual(res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
