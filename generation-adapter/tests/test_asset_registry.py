#!/usr/bin/env python3
"""Tests for generation-adapter/asset_registry.py (TDD)."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "generation-adapter" / "asset_registry.py"
EXAMPLE_REGISTRY_PATH = (
    REPO_ROOT / "generation-adapter" / "examples" / "asset_registry.json"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("asset_registry", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestAssetRegistry(unittest.TestCase):
    def test_example_registry_exists_and_loads(self):
        mod = _load_module()
        self.assertTrue(EXAMPLE_REGISTRY_PATH.is_file())
        reg = mod.load_asset_registry(EXAMPLE_REGISTRY_PATH)
        self.assertIn("CHAR_PROTAGONIST_01", reg)
        entry = reg["CHAR_PROTAGONIST_01"]
        self.assertEqual(entry["type"], "lora")
        self.assertEqual(entry["filename"], "protagonist_v1.safetensors")
        self.assertAlmostEqual(entry["strength_model"], 0.85)
        self.assertAlmostEqual(entry["strength_clip"], 0.85)
        self.assertEqual(entry["trigger_word"], "1boy, protagonist in standard suit")

    def test_load_default_registry(self):
        mod = _load_module()
        reg = mod.load_asset_registry()
        self.assertIn("CHAR_PROTAGONIST_01", reg)

    def test_load_missing_explicit_path_raises(self):
        mod = _load_module()
        with self.assertRaises(FileNotFoundError):
            mod.load_asset_registry("/tmp/does_not_exist_registry_xyz.json")

    def test_validate_invalid_schema_raises(self):
        mod = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps({"CHAR_A": {"type": "lora"}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                mod.load_asset_registry(bad)

            bad_root = Path(tmp) / "bad_root.json"
            bad_root.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
            with self.assertRaises(ValueError):
                mod.load_asset_registry(bad_root)

            bad_strength = Path(tmp) / "bad_strength.json"
            bad_strength.write_text(
                json.dumps({
                    "CHAR_A": {
                        "type": "lora",
                        "filename": "a.safetensors",
                        "strength_model": "high",
                    }
                }),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                mod.load_asset_registry(bad_strength)

    def test_extract_character_ids_handles_dicts_and_strings(self):
        mod = _load_module()
        chars = [
            {"character_id": "CHAR_PROTAGONIST_01", "role": "primary"},
            "CHAR_COMPANION_02",
            {"character_id": "CHAR_PROTAGONIST_01", "role": "duplicate"},
            {"role": "missing_id"},
            "",
        ]
        self.assertEqual(
            mod.extract_character_ids(chars),
            ["CHAR_PROTAGONIST_01", "CHAR_COMPANION_02"],
        )
        self.assertEqual(mod.extract_character_ids(None), [])

    def test_resolve_character_loras_preserves_order_and_skips_unknown(self):
        mod = _load_module()
        registry = {
            "CHAR_A": {
                "type": "lora",
                "filename": "a.safetensors",
                "strength_model": 0.8,
                "strength_clip": 0.75,
                "trigger_word": "char_a",
            },
            "CHAR_B": {
                "type": "lora",
                "filename": "b.safetensors",
                "strength_model": 0.6,
                "strength_clip": 0.6,
                "trigger_word": "char_b",
            },
            "CHAR_OTHER": {
                "type": "embedding",
                "filename": "c.pt",
            },
        }
        chars = [
            {"character_id": "CHAR_B"},
            {"character_id": "CHAR_UNKNOWN"},
            {"character_id": "CHAR_OTHER"},
            "CHAR_A",
        ]
        loras = mod.resolve_character_loras(chars, registry)
        self.assertEqual(len(loras), 2)
        self.assertEqual(loras[0]["character_id"], "CHAR_B")
        self.assertEqual(loras[0]["filename"], "b.safetensors")
        self.assertEqual(loras[1]["character_id"], "CHAR_A")
        self.assertEqual(loras[1]["filename"], "a.safetensors")

    def test_load_characters_from_state(self):
        mod = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "sequence-state.json"
            state_path.write_text(
                json.dumps({
                    "schema_version": "1.0",
                    "global_locks": {
                        "characters": [
                            {"character_id": "CHAR_PROTAGONIST_01", "role": "primary"}
                        ],
                        "environment_id": "ENV_01",
                        "lighting_preset": None,
                    },
                }),
                encoding="utf-8",
            )
            chars = mod.load_characters_from_state(state_path)
            self.assertEqual(len(chars), 1)
            self.assertEqual(chars[0]["character_id"], "CHAR_PROTAGONIST_01")

    def test_asset_registry_class_get_lora_config(self):
        mod = _load_module()
        registry = mod.AssetRegistry.from_file(EXAMPLE_REGISTRY_PATH)
        cfg = registry.get_lora_config("CHAR_PROTAGONIST_01")
        self.assertIsNotNone(cfg)
        self.assertEqual(cfg["filename"], "protagonist_v1.safetensors")
        self.assertAlmostEqual(cfg["strength_model"], 0.85)
        self.assertAlmostEqual(cfg["strength_clip"], 0.85)
        self.assertEqual(cfg["trigger_word"], "1boy, protagonist in standard suit")
        # Safe fallback when character_id is missing or unknown
        self.assertIsNone(registry.get_lora_config("CHAR_UNKNOWN_99"))
        self.assertIsNone(registry.get_lora_config(""))
        # Resolve list of characters via class
        loras = registry.resolve_characters([
            {"character_id": "CHAR_PROTAGONIST_01"},
            {"character_id": "CHAR_UNKNOWN_99"},
        ])
        self.assertEqual(len(loras), 1)
        self.assertEqual(loras[0]["character_id"], "CHAR_PROTAGONIST_01")

    def test_list_upsert_delete_and_reference_image(self):
        mod = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            reg_path = tmp_path / "asset_registry.json"
            reg_path.write_text(
                json.dumps({
                    "CHAR_PROTAGONIST_01": {
                        "type": "lora",
                        "filename": "protagonist_v1.safetensors",
                        "strength_model": 0.85,
                        "strength_clip": 0.85,
                        "trigger_word": "1boy, protagonist",
                    }
                }),
                encoding="utf-8",
            )
            img_path = tmp_path / "PROP_COFFEE_CUP_01.png"
            img_path.write_bytes(b"\x89PNG\r\n\x1a\nfake")

            registry = mod.AssetRegistry.from_file(reg_path)
            assets = registry.list_assets()
            self.assertEqual(len(assets), 1)
            self.assertEqual(assets[0]["asset_id"], "CHAR_PROTAGONIST_01")
            self.assertEqual(assets[0]["asset_type"], "character")
            self.assertEqual(assets[0]["lora_filename"], "protagonist_v1.safetensors")

            # Upsert new prop without LoRA, with reference image
            created = registry.upsert_asset("PROP_COFFEE_CUP_01", {
                "asset_type": "prop",
                "display_name": "Ceramic Coffee Cup",
                "reference_image_path": str(img_path),
                "trigger_word": "white ceramic coffee cup",
            })
            self.assertEqual(created["asset_id"], "PROP_COFFEE_CUP_01")
            self.assertEqual(created["asset_type"], "prop")
            self.assertEqual(created["display_name"], "Ceramic Coffee Cup")
            self.assertEqual(created["reference_image_path"], str(img_path))
            self.assertEqual(created["trigger_word"], "white ceramic coffee cup")

            # Verify atomic persistence to disk
            reloaded = mod.AssetRegistry.from_file(reg_path)
            self.assertEqual(len(reloaded.list_assets()), 2)
            self.assertEqual(reloaded.get_reference_image("PROP_COFFEE_CUP_01"), str(img_path))
            self.assertIsNone(reloaded.get_reference_image("CHAR_PROTAGONIST_01"))

            # Missing file on disk -> get_reference_image returns None
            img_path.unlink()
            self.assertIsNone(reloaded.get_reference_image("PROP_COFFEE_CUP_01"))

            # Delete asset
            self.assertTrue(reloaded.delete_asset("PROP_COFFEE_CUP_01"))
            self.assertFalse(reloaded.delete_asset("PROP_NONEXISTENT"))
            reloaded2 = mod.AssetRegistry.from_file(reg_path)
            self.assertEqual(len(reloaded2.list_assets()), 1)

    def test_environment_asset_type_description_lighting_and_filter(self):
        mod = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            reg_path = tmp_path / "asset_registry.json"
            reg_path.write_text("{}", encoding="utf-8")
            env_img = tmp_path / "ENV_CAFE_01.png"
            env_img.write_bytes(b"\x89PNG\r\n\x1a\nfake_env")

            registry = mod.AssetRegistry.from_file(reg_path)
            registry.upsert_asset("CHAR_01", {"asset_type": "character", "display_name": "Hero"})
            registry.upsert_asset("PROP_01", {"asset_type": "prop", "display_name": "Cup"})
            # Inferred environment from ENV_ prefix + description & lighting_hint
            env = registry.upsert_asset("ENV_CAFE_01", {
                "display_name": "Cozy Saigon Cafe",
                "reference_image_path": str(env_img),
                "description": "Warm wooden interior cafe with large street-facing windows",
                "lighting_hint": "soft morning sunlight streaming from left",
            })
            self.assertEqual(env["asset_type"], "environment")
            self.assertEqual(env["description"], "Warm wooden interior cafe with large street-facing windows")
            self.assertEqual(env["lighting_hint"], "soft morning sunlight streaming from left")

            # Backward compat: existing assets without description/lighting_hint default to ""
            char = registry.get_asset("CHAR_01")
            self.assertEqual(char["description"], "")
            self.assertEqual(char["lighting_hint"], "")

            # Filter list_assets(asset_type=...)
            self.assertEqual(len(registry.list_assets()), 3)
            envs = registry.list_assets(asset_type="environment")
            self.assertEqual(len(envs), 1)
            self.assertEqual(envs[0]["asset_id"], "ENV_CAFE_01")
            self.assertEqual(len(registry.list_assets(asset_type="character")), 1)
            self.assertEqual(len(registry.list_assets(asset_type="prop")), 1)
            with self.assertRaises(ValueError):
                registry.list_assets(asset_type="invalid_type")

    def test_sync_environment_to_sequence_state(self):
        mod = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            reg_path = tmp_path / "asset_registry.json"
            reg_path.write_text("{}", encoding="utf-8")
            env_img = tmp_path / "ENV_CAFE_01.png"
            env_img.write_bytes(b"\x89PNG\r\n\x1a\nfake_env")

            registry = mod.AssetRegistry.from_file(reg_path)
            registry.upsert_asset("ENV_CAFE_01", {
                "asset_type": "environment",
                "display_name": "Cafe",
                "reference_image_path": str(env_img),
                "lighting_hint": "warm daylight",
            })

            state_path = tmp_path / "sequence-state.json"
            state_path.write_text(json.dumps({
                "schema_version": "1.0",
                "global_locks": {
                    "characters": [],
                    "environment_id": None,
                },
            }), encoding="utf-8")

            updated_state = registry.sync_environment_to_state(state_path, "ENV_CAFE_01")
            self.assertEqual(updated_state["global_locks"]["environment_id"], "ENV_CAFE_01")
            self.assertEqual(updated_state["global_locks"]["environment_reference_image"], str(env_img))

            reloaded_state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(reloaded_state["global_locks"]["environment_id"], "ENV_CAFE_01")
            self.assertEqual(reloaded_state["global_locks"]["environment_reference_image"], str(env_img))


if __name__ == "__main__":
    unittest.main()

