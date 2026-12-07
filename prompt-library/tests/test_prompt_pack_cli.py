#!/usr/bin/env python3
"""Integration & CLI tests for --theme and `cli.py prompt-pack` (v1.8.0)."""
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
SHOT02 = REPO / "motion-blueprint" / "examples" / "shot-002-open-door.blueprint.json"
SCRIPT02 = REPO / "composer" / "examples" / "office-coffee-break.script.json"


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [PYTHON, str(CLI), *args],
        cwd=str(REPO),
        capture_output=True,
        text=True,
    )


class TestPromptPackCLI(unittest.TestCase):
    def test_prompt_pack_list(self):
        res = _run_cli("prompt-pack", "list")
        self.assertEqual(res.returncode, 0, res.stderr)
        for theme in (
            "indoor-lifestyle",
            "commercial-product",
            "dynamic-action",
            "cinematic-atmospheric",
        ):
            self.assertIn(theme, res.stdout)

    def test_prompt_pack_show_valid_and_invalid(self):
        res = _run_cli("prompt-pack", "show", "commercial-product")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["pack_id"], "PACK_COMMERCIAL_PRODUCT_V1")
        self.assertEqual(data["recommended_sampler"]["steps"], 28)

        bad = _run_cli("prompt-pack", "show", "unknown-theme")
        self.assertEqual(bad.returncode, 2)

    def test_prompt_pack_init_script_and_compose_all_themes(self):
        themes = (
            "indoor-lifestyle",
            "commercial-product",
            "dynamic-action",
            "cinematic-atmospheric",
        )
        with tempfile.TemporaryDirectory() as tmp:
            for theme in themes:
                script_path = Path(tmp) / f"{theme}.script.json"
                out_dir = Path(tmp) / f"out_{theme}"
                res_init = _run_cli(
                    "prompt-pack", "init-script", theme, "-o", str(script_path)
                )
                self.assertEqual(res_init.returncode, 0, res_init.stderr)
                self.assertTrue(script_path.is_file())

                res_comp = _run_cli(
                    "compose", str(script_path), "--output-dir", str(out_dir)
                )
                self.assertEqual(res_comp.returncode, 0, res_comp.stderr)
                manifest = json.loads(
                    (out_dir / "sequence-manifest.json").read_text(encoding="utf-8")
                )
                self.assertEqual(manifest["overall_status"], "PASS")
                self.assertEqual(manifest["theme"], theme)
                for shot in manifest["shots"]:
                    self.assertEqual(shot["validation"]["physics"]["errors"], 0)
                    self.assertEqual(shot["validation"]["physics"]["warnings"], 0)
                for tr in manifest["transitions"]:
                    self.assertTrue(tr["strict_match"])

    def test_compile_with_theme_and_invalid_theme(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = _run_cli(
                "compile",
                str(SHOT02),
                "--theme",
                "commercial-product",
                "--output-dir",
                tmp,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(
                (Path(tmp) / "shot-002.render-payload.json").read_text(encoding="utf-8")
            )
            self.assertEqual(payload["global_scene_lock"]["theme"], "commercial-product")
            self.assertIn(
                "85mm macro prime",
                payload["temporal_phase_prompts"][0]["prompt"],
            )
            self.assertEqual(payload["comfyui_profile_override"]["sampler"]["steps"], 28)

            bad = _run_cli(
                "compile",
                str(SHOT02),
                "--theme",
                "bad-theme",
                "--output-dir",
                tmp,
            )
            self.assertEqual(bad.returncode, 2)

    def test_compose_and_run_with_theme_on_scene_002(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            res = _run_cli(
                "run",
                str(SCRIPT02),
                "--theme",
                "commercial-product",
                "--output-dir",
                str(out_dir),
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            manifest = json.loads(
                (out_dir / "sequence-manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["overall_status"], "PASS")
            self.assertEqual(manifest["theme"], "commercial-product")
            for shot in manifest["shots"]:
                self.assertEqual(shot["validation"]["physics"]["status"], "PASS")
                self.assertEqual(shot["validation"]["physics"]["errors"], 0)
                self.assertEqual(shot["validation"]["physics"]["warnings"], 0)
                p_path = Path(shot["render_payload_path"])
                if not p_path.is_absolute():
                    p_path = out_dir / p_path
                payload = json.loads(p_path.read_text(encoding="utf-8"))
                self.assertEqual(
                    payload["global_scene_lock"]["lighting_preset"],
                    "studio_three_point_rim_lighting",
                )
                neg_texts = [
                    c["constraint"] for c in payload["physics_negative_constraints"]
                ]
                self.assertIn("no distorted product geometry", neg_texts)
            for tr in manifest["transitions"]:
                self.assertTrue(tr["strict_match"])
            self.assertTrue((out_dir / "sequence-preview.html").is_file())
            self.assertTrue((out_dir / "comfyui-bundle").is_dir())


if __name__ == "__main__":
    unittest.main()
