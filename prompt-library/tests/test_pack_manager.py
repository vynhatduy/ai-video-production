#!/usr/bin/env python3
"""Unit tests for prompt-library/pack_manager.py (TDD)."""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PACK_MANAGER_PATH = REPO / "prompt-library" / "pack_manager.py"
COMPILER_PATH = REPO / "generation-adapter" / "blueprint_compiler.py"
SHOT02_PATH = REPO / "motion-blueprint" / "examples" / "shot-002-open-door.blueprint.json"
SCRIPT02_PATH = REPO / "composer" / "examples" / "office-coffee-break.script.json"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestPackManager(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pm = _load("pack_manager", PACK_MANAGER_PATH)
        cls.compiler = _load("blueprint_compiler", COMPILER_PATH)

    def test_list_packs_returns_all_four_sorted_and_valid(self):
        packs = self.pm.list_packs()
        themes = [p["theme"] for p in packs]
        self.assertEqual(
            themes,
            [
                "cinematic-atmospheric",
                "commercial-product",
                "dynamic-action",
                "indoor-lifestyle",
            ],
        )
        for pack in packs:
            self.pm.validate_pack(pack)

    def test_load_pack_by_theme_and_by_pack_id(self):
        p1 = self.pm.load_pack("commercial-product")
        p2 = self.pm.load_pack("PACK_COMMERCIAL_PRODUCT_V1")
        self.assertEqual(p1["pack_id"], "PACK_COMMERCIAL_PRODUCT_V1")
        self.assertEqual(p1, p2)
        self.assertEqual(p1["recommended_sampler"]["steps"], 28)
        self.assertEqual(p1["recommended_sampler"]["cfg"], 5.5)
        self.assertEqual(p1["recommended_sampler"]["denoise"], 0.80)
        self.assertEqual(p1["recommended_sampler"]["controlnet_strength"], 1.0)

    def test_load_pack_unknown_raises(self):
        with self.assertRaises(FileNotFoundError):
            self.pm.load_pack("nonexistent-theme")

    def test_validate_pack_rejects_invalid_schema(self):
        bad = {"pack_id": "BAD_ID", "theme": "indoor-lifestyle"}
        with self.assertRaises(ValueError):
            self.pm.validate_pack(bad)

    def test_apply_pack_to_payload_enriches_without_losing_physics_or_coords(self):
        with open(SHOT02_PATH, "r", encoding="utf-8") as fh:
            bp = json.load(fh)
        base_payload = self.compiler.compile_blueprint(bp)
        # Add an initial_state_cue to phase 0 to verify it is preserved.
        base_payload["temporal_phase_prompts"][0]["initial_state_cue"] = (
            "Character stands 0.5m from door."
        )
        base_payload["temporal_phase_prompts"][0]["prompt"] = (
            "Initial state: Character stands 0.5m from door. "
            + base_payload["temporal_phase_prompts"][0]["prompt"]
        )
        pack = self.pm.load_pack("commercial-product")

        enriched = self.pm.apply_pack_to_payload(base_payload, pack)

        # Base payload not mutated
        self.assertNotIn("visual_style_prefix", base_payload["global_scene_lock"])

        # global_scene_lock enriched
        gsl = enriched["global_scene_lock"]
        self.assertEqual(gsl["lighting_preset"], pack["camera_and_lighting"]["lighting_preset"])
        self.assertEqual(gsl["camera_style"], pack["camera_and_lighting"]["camera_style"])
        self.assertEqual(gsl["visual_style_prefix"], pack["camera_and_lighting"]["visual_style_prefix"])
        self.assertEqual(gsl["theme"], "commercial-product")
        self.assertEqual(gsl["pack_id"], "PACK_COMMERCIAL_PRODUCT_V1")

        # temporal_phase_prompts enriched, coordinates & initial_state_cue preserved
        self.assertEqual(
            len(enriched["temporal_phase_prompts"]),
            len(base_payload["temporal_phase_prompts"]),
        )
        for base_ph, new_ph in zip(
            base_payload["temporal_phase_prompts"],
            enriched["temporal_phase_prompts"],
        ):
            self.assertIn(pack["camera_and_lighting"]["visual_style_prefix"], new_ph["prompt"])
            # Original prompt content (coordinates, contacts, etc.) still intact
            self.assertIn(base_ph["prompt"], new_ph["prompt"])
            cue = pack["phase_style_cues"].get(base_ph["action_phase"])
            if cue:
                self.assertIn(cue, new_ph["prompt"])
        self.assertEqual(
            enriched["temporal_phase_prompts"][0]["initial_state_cue"],
            "Character stands 0.5m from door.",
        )

        # spatial_control_tracks untouched
        self.assertEqual(
            enriched["spatial_control_tracks"],
            base_payload["spatial_control_tracks"],
        )

        # physics_negative_constraints merged & deduplicated
        neg_texts = [c["constraint"] for c in enriched["physics_negative_constraints"]]
        for orig in base_payload["physics_negative_constraints"]:
            self.assertIn(orig["constraint"], neg_texts)
        for base_neg in pack["negative_prompt_base"]:
            self.assertIn(base_neg, neg_texts)
        self.assertEqual(len(neg_texts), len(set(neg_texts)))

        # comfyui_profile_override present
        override = enriched["comfyui_profile_override"]
        self.assertEqual(override["sampler"]["steps"], 28)
        self.assertEqual(override["sampler"]["cfg"], 5.5)
        self.assertEqual(override["sampler"]["denoise"], 0.80)
        self.assertEqual(override["controlnet_strength"], 1.0)

    def test_apply_pack_to_payload_deduplicates_negative_constraints(self):
        with open(SHOT02_PATH, "r", encoding="utf-8") as fh:
            bp = json.load(fh)
        payload = self.compiler.compile_blueprint(bp)
        pack = copy.deepcopy(self.pm.load_pack("indoor-lifestyle"))
        existing_constraint = payload["physics_negative_constraints"][0]["constraint"]
        pack["negative_prompt_base"].append(existing_constraint)
        pack["negative_prompt_base"].append("no deformed fingers or extra digits")

        enriched = self.pm.apply_pack_to_payload(payload, pack)
        neg_texts = [c["constraint"] for c in enriched["physics_negative_constraints"]]
        self.assertEqual(len(neg_texts), len(set(neg_texts)))

    def test_apply_pack_to_script_preserves_geometry_and_attaches_metadata(self):
        with open(SCRIPT02_PATH, "r", encoding="utf-8") as fh:
            script = json.load(fh)
        pack = self.pm.load_pack("indoor-lifestyle")
        enriched = self.pm.apply_pack_to_script(script, pack)

        self.assertEqual(enriched["scene_id"], script["scene_id"])
        self.assertEqual(enriched["shots"], script["shots"])
        self.assertEqual(enriched["props"], script["props"])
        self.assertEqual(enriched["theme"], "indoor-lifestyle")
        self.assertEqual(enriched["prompt_pack"]["pack_id"], "PACK_INDOOR_LIFESTYLE_V1")
        self.assertEqual(
            enriched["prompt_pack"]["lighting_preset"],
            "soft_diffused_morning_daylight",
        )

    def test_generate_starter_script_writes_valid_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "starter.script.json"
            script = self.pm.generate_starter_script(
                "dynamic-action",
                output_path=out,
                scene_id="SCENE_099",
                scene_name="Custom action test",
            )
            self.assertTrue(out.is_file())
            loaded = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(loaded["scene_id"], "SCENE_099")
            self.assertEqual(loaded["scene_name"], "Custom action test")
            self.assertEqual(loaded["theme"], "dynamic-action")
            self.assertTrue(loaded["shots"][0]["shot_id"].startswith("SCENE_099_SHOT_"))
            self.assertEqual(script["scene_id"], "SCENE_099")

    def test_all_packs_have_valid_color_grade_and_apply_to_script(self):
        packs = self.pm.list_packs()
        for pack in packs:
            self.assertIn("color_grade", pack, f"missing color_grade in {pack['theme']}")
            cg = pack["color_grade"]
            for key in ("lut_name", "contrast", "saturation", "warmth"):
                self.assertIn(key, cg)
        cin = self.pm.load_pack("cinematic-atmospheric")
        self.assertAlmostEqual(cin["color_grade"]["warmth"], 0.08)
        self.assertAlmostEqual(cin["color_grade"]["contrast"], 1.12)
        self.assertAlmostEqual(cin["color_grade"]["saturation"], 0.95)
        with open(SCRIPT02_PATH, "r", encoding="utf-8") as fh:
            script = json.load(fh)
        enriched = self.pm.apply_pack_to_script(script, cin)
        self.assertEqual(enriched["prompt_pack"]["color_grade"], cin["color_grade"])



if __name__ == "__main__":
    unittest.main()
