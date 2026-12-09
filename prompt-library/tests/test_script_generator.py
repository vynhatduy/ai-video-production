#!/usr/bin/env python3
"""Unit & integration tests for prompt-library/script_generator.py (TDD)."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GEN_PATH = REPO / "prompt-library" / "script_generator.py"
COMPOSER_PATH = REPO / "composer" / "scene_composer.py"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestScriptGenerator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gen = _load("script_generator", GEN_PATH)
        cls.composer = _load("scene_composer", COMPOSER_PATH)

    def test_generate_script_cinematic_three_shots_and_compose_pass(self):
        prompt = "Một người đứng dậy, đi tới bàn và cầm cốc, phong cách cinematic"
        with tempfile.TemporaryDirectory() as tmp:
            script_path = Path(tmp) / "scene-script.json"
            out_dir = Path(tmp) / "composed"
            script = self.gen.generate_script_from_prompt(prompt, script_path)

            self.assertTrue(script_path.is_file())
            loaded = json.loads(script_path.read_text(encoding="utf-8"))
            self.assertEqual(loaded, script)

            self.assertEqual(script["script_version"], "1.0")
            self.assertEqual(script["theme"], "cinematic-atmospheric")
            self.assertEqual(script["character_id"], "CHAR_PROTAGONIST_01")
            self.assertEqual(len(script["shots"]), 3)
            self.assertEqual(
                [s["template"] for s in script["shots"]],
                ["sit_to_stand", "walk_segment", "reach_and_grasp"],
            )

            # Verify continuous A -> B -> C coordinates (-0.61 -> -0.26 -> 2.64 -> 3.2).
            chair_pos = script["shots"][0]["params"]["chair_position"]
            cup_pos = script["shots"][2]["params"]["target_position"]
            self.assertAlmostEqual(chair_pos["z"], -0.61)
            self.assertAlmostEqual(cup_pos["z"], 3.2)
            self.assertAlmostEqual(cup_pos["x"], 0.35)

            # Compose end-to-end to verify schema, physics audit, and handoff.
            manifest = self.composer.compose_scene(script_path, out_dir, "both")
            self.assertEqual(manifest["overall_status"], "PASS")
            self.assertEqual(manifest["shot_count"], 3)

    def test_generate_script_custom_distance_interpolates_target_z(self):
        prompt = "Stand up, walk 4.0 meters to the desk, and grab the book, commercial style"
        with tempfile.TemporaryDirectory() as tmp:
            script_path = Path(tmp) / "custom.script.json"
            out_dir = Path(tmp) / "composed"
            script = self.gen.generate_script_from_prompt(
                prompt, script_path, scene_id="SCENE_077"
            )
            self.assertEqual(script["scene_id"], "SCENE_077")
            self.assertEqual(script["theme"], "commercial-product")
            # -0.61 + 0.35 = -0.26; -0.26 + 4.0 = 3.74; 3.74 + 0.56 = 4.30
            cup_pos = script["shots"][2]["params"]["target_position"]
            self.assertAlmostEqual(cup_pos["z"], 4.3)

            manifest = self.composer.compose_scene(script_path, out_dir, "both")
            self.assertEqual(manifest["overall_status"], "PASS")

    def test_generate_script_single_reach_action(self):
        prompt = "Cầm chai sản phẩm trên bàn, phong cách quảng cáo"
        with tempfile.TemporaryDirectory() as tmp:
            script_path = Path(tmp) / "reach.script.json"
            out_dir = Path(tmp) / "composed"
            script = self.gen.generate_script_from_prompt(prompt, script_path)
            self.assertEqual(len(script["shots"]), 1)
            self.assertEqual(script["shots"][0]["template"], "reach_and_grasp")
            manifest = self.composer.compose_scene(script_path, out_dir, "both")
            self.assertEqual(manifest["overall_status"], "PASS")

    def test_generate_script_all_new_templates_and_tts_cue_compose_pass(self):
        prompt = 'Quay lại nhìn cửa, đi tới mở cửa, nói "Mời vào phòng", đặt cốc xuống bàn rồi ngồi xuống ghế'
        with tempfile.TemporaryDirectory() as tmp:
            script_path = Path(tmp) / "expanded.script.json"
            out_dir = Path(tmp) / "composed"
            script = self.gen.generate_script_from_prompt(
                prompt, script_path, scene_id="SCENE_088", use_llm=False
            )
            self.assertEqual(script["parser_mode"], "rule_based")
            tmpls = [s["template"] for s in script["shots"]]
            for t in ("turn_and_look", "open_door", "dialogue_exchange", "carry_and_place", "stand_to_sit"):
                self.assertIn(t, tmpls)
            cues = script.get("audio_cues") or []
            self.assertTrue(any(c.get("track_type") == "tts" and "Mời vào phòng" in c.get("tts_text", "") for c in cues))

            manifest = self.composer.compose_scene(script_path, out_dir, "both")
            self.assertEqual(manifest["overall_status"], "PASS")


if __name__ == "__main__":
    unittest.main()
