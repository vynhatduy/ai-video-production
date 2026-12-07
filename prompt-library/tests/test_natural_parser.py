#!/usr/bin/env python3
"""Unit tests for prompt-library/natural_parser.py (TDD)."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PARSER_PATH = REPO / "prompt-library" / "natural_parser.py"


def _load_parser():
    if "natural_parser" in sys.modules:
        del sys.modules["natural_parser"]
    spec = importlib.util.spec_from_file_location("natural_parser", PARSER_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["natural_parser"] = mod
    spec.loader.exec_module(mod)
    return mod


class TestNaturalParser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = _load_parser()

    def test_vietnamese_three_action_cinematic_prompt(self):
        prompt = "Một người đứng dậy, đi tới bàn và cầm cốc, phong cách cinematic"
        result = self.parser.parse_natural_prompt(prompt)

        self.assertEqual(result["theme"], "cinematic-atmospheric")
        self.assertEqual(result["character_id"], "CHAR_PROTAGONIST_01")
        templates = [a["template"] for a in result["actions"]]
        self.assertEqual(
            templates,
            ["sit_to_stand", "walk_segment", "reach_and_grasp"],
        )
        prop_ids = [p["object_id"] for p in result["props"]]
        self.assertIn("PROP_CHAIR_01", prop_ids)
        self.assertIn("PROP_TABLE_01", prop_ids)
        self.assertIn("PROP_COFFEE_CUP_01", prop_ids)

    def test_theme_detection_all_four_packs(self):
        cases = [
            ("Cầm sản phẩm trên bàn, phong cách quảng cáo", "commercial-product"),
            ("Commercial product showcase, grab the bottle", "commercial-product"),
            ("Đứng dậy và bước nhanh, phong cách năng động", "dynamic-action"),
            ("Dynamic action: stand up and walk fast", "dynamic-action"),
            ("Đi bộ trong phòng khách ấm cúng, phong cách indoor", "indoor-lifestyle"),
            ("Stand up in golden hour cinematic mood", "cinematic-atmospheric"),
        ]
        for prompt, expected_theme in cases:
            with self.subTest(prompt=prompt):
                res = self.parser.parse_natural_prompt(prompt)
                self.assertEqual(res["theme"], expected_theme)

    def test_english_actions_and_distance_extraction(self):
        prompt = "Stand up from chair, walk 3.5 meters to the desk, then grab the book"
        res = self.parser.parse_natural_prompt(prompt)
        self.assertEqual(
            [a["template"] for a in res["actions"]],
            ["sit_to_stand", "walk_segment", "reach_and_grasp"],
        )
        walk_action = res["actions"][1]
        self.assertAlmostEqual(walk_action["distance_m"], 3.5)

    def test_unpunctuated_vietnamese_actions_preserve_order(self):
        prompt = "Nhân vật đứng lên tiến tới chạm vào hộp sản phẩm"
        res = self.parser.parse_natural_prompt(prompt)
        self.assertEqual(
            [a["template"] for a in res["actions"]],
            ["sit_to_stand", "walk_segment", "reach_and_grasp"],
        )

    def test_single_action_and_default_fallback(self):
        res_reach = self.parser.parse_natural_prompt("Cầm lấy chiếc cốc trên bàn")
        self.assertEqual([a["template"] for a in res_reach["actions"]], ["reach_and_grasp"])

        res_fallback = self.parser.parse_natural_prompt("Khung cảnh buổi sáng yên bình")
        self.assertGreaterEqual(len(res_fallback["actions"]), 1)
        self.assertEqual(res_fallback["theme"], "indoor-lifestyle")

    def test_empty_prompt_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.parser.parse_natural_prompt("")
        with self.assertRaises(ValueError):
            self.parser.parse_natural_prompt("   ")


if __name__ == "__main__":
    unittest.main()
