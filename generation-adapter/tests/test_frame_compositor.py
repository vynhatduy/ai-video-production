#!/usr/bin/env python3
"""TDD tests for generation-adapter/frame_compositor.py."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSITOR_PATH = REPO_ROOT / "generation-adapter" / "frame_compositor.py"
REGISTRY_PATH = REPO_ROOT / "generation-adapter" / "asset_registry.py"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestFrameCompositor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg_mod = _load("asset_registry", REGISTRY_PATH)
        cls.comp_mod = _load("frame_compositor", COMPOSITOR_PATH)

    def test_compose_frame_1280x720_z_order_flip_and_spatial_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env_img_path = tmp_path / "ENV_CAFE_01.png"
            char_img_path = tmp_path / "CHAR_HERO_01.png"
            prop_img_path = tmp_path / "PROP_CUP_01.png"

            # Blue environment 1280x720
            Image.new("RGB", (1280, 720), (30, 60, 120)).save(env_img_path)

            # Red character with transparent background, asymmetric left-half bright green stripe to test flip_x
            char_img = Image.new("RGBA", (200, 400), (220, 40, 40, 255))
            for y in range(400):
                for x in range(100):
                    char_img.putpixel((x, y), (40, 220, 40, 255))
            char_img.save(char_img_path)

            # Yellow prop on top (higher z_order)
            Image.new("RGBA", (100, 100), (240, 220, 30, 255)).save(prop_img_path)

            reg = self.reg_mod.AssetRegistry(path=tmp_path / "asset_registry.json")
            reg.upsert_asset("ENV_CAFE_01", {
                "asset_type": "environment",
                "display_name": "Saigon Cafe",
                "description": "Warm wooden cafe",
                "lighting_hint": "morning sunlight",
                "reference_image_path": str(env_img_path),
            })
            reg.upsert_asset("CHAR_HERO_01", {
                "asset_type": "character",
                "display_name": "Linh",
                "trigger_word": "young woman in beige blazer",
                "reference_image_path": str(char_img_path),
            })
            reg.upsert_asset("PROP_CUP_01", {
                "asset_type": "prop",
                "display_name": "Coffee Cup",
                "trigger_word": "white ceramic cup",
                "reference_image_path": str(prop_img_path),
            })

            casting = {
                "environment_id": "ENV_CAFE_01",
                "placements": [
                    {
                        "asset_id": "PROP_CUP_01",
                        "asset_type": "prop",
                        "x_norm": 0.5,
                        "y_norm": 0.5,
                        "scale": 0.25,
                        "flip_x": False,
                        "z_order": 2,
                    },
                    {
                        "asset_id": "CHAR_HERO_01",
                        "asset_type": "character",
                        "x_norm": 0.5,
                        "y_norm": 0.5,
                        "scale": 0.5,
                        "flip_x": True,
                        "z_order": 1,
                    },
                ],
            }

            out_path = tmp_path / "staging" / "SCENE_002_SHOT_001_staged.png"
            result = self.comp_mod.compose_frame(casting, reg, out_path)

            self.assertTrue(out_path.is_file())
            self.assertEqual(result["width"], 1280)
            self.assertEqual(result["height"], 720)

            with Image.open(out_path) as out_im:
                self.assertEqual(out_im.size, (1280, 720))
                # Top-left corner should still be environment blue
                r, g, b = out_im.convert("RGB").getpixel((10, 10))
                self.assertEqual((r, g, b), (30, 60, 120))
                # Center (640, 360) should be prop yellow because z_order=2 > z_order=1
                pr, pg, pb = out_im.convert("RGB").getpixel((640, 360))
                self.assertEqual((pr, pg, pb), (240, 220, 30))
                # Character is at center, height=360, width=180 (x from 550 to 730).
                # Since flip_x=True, green stripe moved to the RIGHT half (x=641..725), red on LEFT (x=555..639)
                # Sample at y=220 (above prop which is height=180, y=270..450)
                left_px = out_im.convert("RGB").getpixel((580, 220))
                right_px = out_im.convert("RGB").getpixel((700, 220))
                self.assertEqual(left_px, (220, 40, 40))
                self.assertEqual(right_px, (40, 220, 40))

            spatial = result["spatial_description"]
            self.assertIn("Saigon Cafe", spatial)
            self.assertIn("morning sunlight", spatial)
            self.assertIn("Linh", spatial)
            self.assertIn("Coffee Cup", spatial)
            self.assertIn("flipped horizontally", spatial)

    def test_empty_casting_creates_neutral_canvas_and_empty_spatial(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            reg = self.reg_mod.AssetRegistry(path=tmp_path / "asset_registry.json")
            out_path = tmp_path / "empty_staged.png"
            result = self.comp_mod.compose_frame({}, reg, out_path)
            self.assertTrue(out_path.is_file())
            with Image.open(out_path) as out_im:
                self.assertEqual(out_im.size, (1280, 720))
            self.assertEqual(result["spatial_description"], "")

    def test_rgba_transparent_cutout_and_auto_remove_bg(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env_path = tmp_path / "ENV_BG.png"
            char_rgba_path = tmp_path / "CHAR_ALPHA.png"
            prop_solid_path = tmp_path / "PROP_SOLID.png"

            # Green environment 1280x720
            Image.new("RGB", (1280, 720), (20, 140, 80)).save(env_path)

            # RGBA character 200x200: transparent (alpha=0) outer ring, opaque red center (60..140)
            char_im = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
            for y in range(60, 140):
                for x in range(60, 140):
                    char_im.putpixel((x, y), (220, 30, 30, 255))
            char_im.save(char_rgba_path)

            # Solid white-bg prop 100x100 with blue center (30..70)
            prop_im = Image.new("RGB", (100, 100), (255, 255, 255))
            for y in range(30, 70):
                for x in range(30, 70):
                    prop_im.putpixel((x, y), (30, 60, 230))
            prop_im.save(prop_solid_path)

            reg = self.reg_mod.AssetRegistry(path=tmp_path / "asset_registry.json")
            reg.upsert_asset("ENV_BG", {"asset_type": "environment", "reference_image_path": str(env_path)})
            reg.upsert_asset("CHAR_ALPHA", {"asset_type": "character", "reference_image_path": str(char_rgba_path)})
            reg.upsert_asset("PROP_SOLID", {"asset_type": "prop", "reference_image_path": str(prop_solid_path)})

            casting = {
                "environment_id": "ENV_BG",
                "placements": [
                    {
                        "asset_id": "CHAR_ALPHA",
                        "asset_type": "character",
                        "x_norm": 0.3,
                        "y_norm": 0.5,
                        "scale": 0.5,
                        "z_order": 1,
                    },
                    {
                        "asset_id": "PROP_SOLID",
                        "asset_type": "prop",
                        "x_norm": 0.75,
                        "y_norm": 0.5,
                        "scale": 0.5,
                        "z_order": 2,
                        "auto_remove_bg": True,
                    },
                ],
            }
            out_path = tmp_path / "alpha_staged.png"
            self.comp_mod.compose_frame(casting, reg, out_path, remove_studio_bg=False)

            with Image.open(out_path) as out_im:
                rgb = out_im.convert("RGB")
                # CHAR_ALPHA center at (384, 360), size 360x360 (x: 204..564, y: 180..540).
                # Corner of CHAR_ALPHA bounding box at (220, 200) is alpha=0 -> must show green env (20, 140, 80)
                self.assertEqual(rgb.getpixel((220, 200)), (20, 140, 80))
                # Center of CHAR_ALPHA at (384, 360) -> red (220, 30, 30)
                self.assertEqual(rgb.getpixel((384, 360)), (220, 30, 30))

                # PROP_SOLID center at (960, 360), size 360x360.
                # Corner of PROP_SOLID bounding box at (800, 200) had white bg removed via auto_remove_bg=True -> green env
                self.assertEqual(rgb.getpixel((800, 200)), (20, 140, 80))
                # Center of PROP_SOLID at (960, 360) -> blue (30, 60, 230)
                self.assertEqual(rgb.getpixel((960, 360)), (30, 60, 230))


if __name__ == "__main__":
    unittest.main()
