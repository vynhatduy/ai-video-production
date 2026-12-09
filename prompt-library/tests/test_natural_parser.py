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

    def test_rule_based_five_new_templates_vi_and_en(self):
        vi = self.parser.parse_natural_prompt(
            'Quay lại nhìn cửa, đi tới mở cửa, nói "Chào buổi sáng!", đặt cốc xuống bàn rồi ngồi xuống ghế',
            use_llm=False,
        )
        self.assertEqual(vi["parser_mode"], "rule_based")
        vi_tmpls = [a["template"] for a in vi["actions"]]
        self.assertIn("turn_and_look", vi_tmpls)
        self.assertIn("open_door", vi_tmpls)
        self.assertIn("dialogue_exchange", vi_tmpls)
        self.assertIn("carry_and_place", vi_tmpls)
        self.assertIn("stand_to_sit", vi_tmpls)
        dlg = next(a for a in vi["actions"] if a["template"] == "dialogue_exchange")
        self.assertEqual(dlg.get("dialogue_text"), "Chào buổi sáng!")

        en = self.parser.parse_natural_prompt(
            'Turn to look at the door, open the door, say "Welcome in", put down the cup and sit down',
            use_llm=False,
        )
        self.assertEqual(en["parser_mode"], "rule_based")
        en_tmpls = [a["template"] for a in en["actions"]]
        for expected in ("turn_and_look", "open_door", "dialogue_exchange", "carry_and_place", "stand_to_sit"):
            self.assertIn(expected, en_tmpls)

    def test_llm_parser_mock_200_and_validation(self):
        import json
        import os
        from unittest import mock

        class _FakeResp:
            status_code = 200
            def json(self):
                return {
                    "choices": [{
                        "message": {
                            "content": json.dumps({
                                "theme": "cinematic-atmospheric",
                                "character_id": "CHAR_PROTAGONIST_01",
                                "environment_id": "ENV_OFFICE_HALLWAY_01",
                                "actions": [
                                    {"template": "open_door", "params": {"open_angle_deg": 999}, "dialogue_text": None},
                                    {"template": "nonexistent_tmpl", "params": {}, "dialogue_text": None},
                                    {"template": "dialogue_exchange", "params": {"posture": "standing", "duration_sec": 3.0}, "dialogue_text": "Xin chào, mời bạn vào!"},
                                ],
                            })
                        }
                    }]
                }

        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-123"}, clear=False):
            with mock.patch.object(self.parser.requests, "post", return_value=_FakeResp()) as m_post:
                res = self.parser.parse_natural_prompt("Mở cửa và nói Xin chào, mời bạn vào!", use_llm=True)
                self.assertEqual(m_post.call_count, 1)
                self.assertEqual(res["parser_mode"], "llm")
                self.assertEqual(res["theme"], "cinematic-atmospheric")
                # nonexistent_tmpl must be filtered out
                self.assertEqual([a["template"] for a in res["actions"]], ["open_door", "dialogue_exchange"])
                # open_angle_deg must be clamped to safe range (<= 105)
                self.assertLessEqual(res["actions"][0]["open_angle_deg"], 105.0)
                self.assertEqual(res["actions"][1]["dialogue_text"], "Xin chào, mời bạn vào!")

    def test_llm_parser_fallback_on_http_500_or_bad_json(self):
        import os
        from unittest import mock

        class _ErrResp:
            status_code = 500
            text = "Internal Server Error"
            def json(self):
                return {"error": "boom"}

        class _BadJsonResp:
            status_code = 200
            def json(self):
                return {"choices": [{"message": {"content": "not valid json {"}}]}

        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-123"}, clear=False):
            with mock.patch.object(self.parser.requests, "post", return_value=_ErrResp()):
                res = self.parser.parse_natural_prompt("Mở cửa phòng", use_llm=True)
                self.assertEqual(res["parser_mode"], "rule_based")
                self.assertEqual(res["actions"][0]["template"], "open_door")

            with mock.patch.object(self.parser.requests, "post", return_value=_BadJsonResp()):
                res2 = self.parser.parse_natural_prompt("Ngồi xuống ghế", use_llm=True)
                self.assertEqual(res2["parser_mode"], "rule_based")
                self.assertEqual(res2["actions"][0]["template"], "stand_to_sit")


if __name__ == "__main__":
    unittest.main()
