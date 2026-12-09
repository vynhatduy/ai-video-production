#!/usr/bin/env python3
"""TDD tests for generation-adapter/asset_generator.py."""
from __future__ import annotations

import base64
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "generation-adapter" / "asset_generator.py"


def _load_module():
    if "asset_generator" in sys.modules:
        return sys.modules["asset_generator"]
    spec = importlib.util.spec_from_file_location("asset_generator", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["asset_generator"] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_png_bytes(width: int, height: int, color=(120, 160, 200)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestAssetGenerator(unittest.TestCase):
    def test_missing_api_key_raises_clear_error(self):
        mod = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(mod.MissingAPIKeyError) as ctx:
                    mod.generate_asset(
                        asset_id="CHAR_TEST_01",
                        asset_type="character",
                        description="young woman in blue jacket",
                        output_dir=Path(tmp) / "assets",
                        dotenv_path=env_file,
                    )
            self.assertIn("OPENAI_API_KEY", str(ctx.exception))

    def test_generate_character_b64_json_saves_1024_png(self):
        mod = _load_module()
        png_b64 = base64.b64encode(_make_png_bytes(1024, 1024)).decode("ascii")
        fake_resp = mock.MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {"data": [{"b64_json": png_b64}]}

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "assets"
            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-key"}, clear=True):
                with mock.patch.object(mod.requests, "post", return_value=fake_resp) as post_mock:
                    meta = mod.generate_asset(
                        asset_id="CHAR_HERO_01",
                        asset_type="character",
                        description="young Vietnamese woman in beige blazer",
                        lighting_hint="soft studio key light",
                        output_dir=out_dir,
                    )

            post_mock.assert_called_once()
            call_kwargs = post_mock.call_args.kwargs
            self.assertEqual(call_kwargs["json"]["model"], "gpt-image-1")
            self.assertEqual(call_kwargs["json"]["size"], "1024x1024")
            self.assertIn("character sheet portrait", call_kwargs["json"]["prompt"].lower())
            self.assertIn("soft studio key light", call_kwargs["json"]["prompt"].lower())

            saved_path = out_dir / "CHAR_HERO_01.png"
            self.assertTrue(saved_path.is_file())
            self.assertEqual(meta["asset_id"], "CHAR_HERO_01")
            self.assertEqual(meta["asset_type"], "character")
            self.assertEqual(meta["width"], 1024)
            self.assertEqual(meta["height"], 1024)

    def test_generate_environment_url_resizes_to_1280x720(self):
        mod = _load_module()
        raw_png = _make_png_bytes(1536, 1024, color=(40, 80, 120))
        post_resp = mock.MagicMock()
        post_resp.status_code = 200
        post_resp.json.return_value = {"data": [{"url": "https://example.invalid/env.png"}]}

        get_resp = mock.MagicMock()
        get_resp.status_code = 200
        get_resp.content = raw_png

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "assets"
            with mock.patch.dict(
                os.environ,
                {
                    "OPENAI_API_KEY": "sk-test-key",
                    "OPENAI_IMAGE_MODEL": "gpt-image-1-mini",
                    "OPENAI_BASE_URL": "https://custom.openai.local/v1",
                },
                clear=True,
            ):
                with mock.patch.object(mod.requests, "post", return_value=post_resp) as post_mock:
                    with mock.patch.object(mod.requests, "get", return_value=get_resp) as get_mock:
                        meta = mod.generate_asset(
                            asset_id="ENV_CAFE_01",
                            asset_type="environment",
                            description="warm Saigon cafe interior",
                            lighting_hint="morning sunlight",
                            output_dir=out_dir,
                        )

            self.assertEqual(
                post_mock.call_args.args[0],
                "https://custom.openai.local/v1/images/generations",
            )
            self.assertEqual(post_mock.call_args.kwargs["json"]["model"], "gpt-image-1-mini")
            self.assertEqual(post_mock.call_args.kwargs["json"]["size"], "1536x1024")
            self.assertIn("empty background scene", post_mock.call_args.kwargs["json"]["prompt"].lower())
            get_mock.assert_called_once_with("https://example.invalid/env.png", timeout=60)

            saved_path = out_dir / "ENV_CAFE_01.png"
            self.assertTrue(saved_path.is_file())
            with Image.open(saved_path) as im:
                self.assertEqual(im.size, (1280, 720))
            self.assertEqual(meta["width"], 1280)
            self.assertEqual(meta["height"], 720)

    def test_generate_prop_prompt_and_validation(self):
        mod = _load_module()
        png_b64 = base64.b64encode(_make_png_bytes(1024, 1024)).decode("ascii")
        fake_resp = mock.MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {"data": [{"b64_json": png_b64}]}

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "assets"
            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-key"}, clear=True):
                with mock.patch.object(mod.requests, "post", return_value=fake_resp) as post_mock:
                    meta = mod.generate_asset(
                        asset_id="PROP_CUP_01",
                        asset_type="prop",
                        description="white ceramic coffee mug",
                        output_dir=out_dir,
                    )
            self.assertIn("isolated hero object product shot", post_mock.call_args.kwargs["json"]["prompt"].lower())
            self.assertEqual(meta["asset_type"], "prop")

            with self.assertRaises(ValueError):
                mod.generate_asset(
                    asset_id="BAD_01",
                    asset_type="vehicle",
                    description="car",
                    output_dir=out_dir,
                )

    def test_infer_asset_metadata_unique_ids_and_slugs(self):
        mod = _load_module()
        m1 = mod.infer_asset_metadata(
            "Young Vietnamese woman in beige blazer, smiling warmly",
            "character",
            existing_ids={"CHAR_YOUNG_VIETNAMESE_01"},
        )
        self.assertTrue(m1["asset_id"].startswith("CHAR_"))
        self.assertTrue(m1["asset_id"].endswith("_02"))
        self.assertTrue(len(m1["display_name"]) > 0)
        self.assertTrue(len(m1["trigger_word"]) > 0)

        m2 = mod.infer_asset_metadata("Cozy Saigon cafe interior", "environment")
        self.assertTrue(m2["asset_id"].startswith("ENV_"))
        self.assertTrue(m2["asset_id"].endswith("_01"))

        m3 = mod.infer_asset_metadata("White ceramic mug", "prop")
        self.assertTrue(m3["asset_id"].startswith("PROP_"))

    def test_transparent_background_generation_and_400_retry(self):
        mod = _load_module()
        # Create an RGBA PNG with transparent border & opaque center
        im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        for y in range(16, 48):
            for x in range(16, 48):
                im.putpixel((x, y), (200, 50, 50, 255))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        alpha_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        # First call returns 400 (unsupported 'background' param), second call succeeds 200
        err_resp = mock.MagicMock()
        err_resp.status_code = 400
        err_resp.text = '{"error": {"message": "Unknown parameter: background"}}'

        ok_resp = mock.MagicMock()
        ok_resp.status_code = 200
        ok_resp.json.return_value = {"data": [{"b64_json": alpha_b64}]}

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "drafts" / "d1_v1.png"
            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-key"}, clear=True):
                with mock.patch.object(mod.requests, "post", side_effect=[err_resp, ok_resp]) as post_mock:
                    res = mod.generate_asset_image(
                        asset_type="character",
                        prompt="woman in beige blazer",
                        output_path=out_path,
                        transparent_background=True,
                    )

            self.assertEqual(post_mock.call_count, 2)
            first_json = post_mock.call_args_list[0].kwargs["json"]
            second_json = post_mock.call_args_list[1].kwargs["json"]
            self.assertEqual(first_json.get("background"), "transparent")
            self.assertEqual(first_json.get("output_format"), "png")
            self.assertNotIn("background", second_json)
            self.assertTrue(out_path.is_file())
            self.assertTrue(res["has_transparency"])
            self.assertTrue(mod.detect_transparency(out_path))

    def test_detect_transparency_and_remove_solid_background(self):
        mod = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "solid.png"
            im = Image.new("RGB", (64, 64), (250, 250, 250))
            for y in range(20, 44):
                for x in range(20, 44):
                    im.putpixel((x, y), (30, 60, 180))
            im.save(img_path, format="PNG")

            self.assertFalse(mod.detect_transparency(img_path))
            removed = mod.remove_solid_background_if_requested(img_path)
            self.assertTrue(removed)
            self.assertTrue(mod.detect_transparency(img_path))
            with Image.open(img_path) as out_im:
                self.assertEqual(out_im.mode, "RGBA")
                self.assertEqual(out_im.getpixel((0, 0))[3], 0)
                self.assertEqual(out_im.getpixel((32, 32))[3], 255)

    def test_refine_asset_image_edits_and_fallback_generations(self):
        mod = _load_module()
        with tempfile.TemporaryDirectory() as tmp:
            base_path = Path(tmp) / "d1_v1.png"
            out_v2 = Path(tmp) / "d1_v2.png"
            out_v3 = Path(tmp) / "d1_v3.png"
            Image.new("RGBA", (64, 64), (100, 100, 100, 255)).save(base_path)

            edited_im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            edited_im.putpixel((32, 32), (200, 100, 50, 255))
            buf = io.BytesIO()
            edited_im.save(buf, format="PNG")
            edited_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

            edit_ok = mock.MagicMock()
            edit_ok.status_code = 200
            edit_ok.json.return_value = {"data": [{"b64_json": edited_b64}]}

            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-key"}, clear=True):
                with mock.patch.object(mod.requests, "post", return_value=edit_ok) as post_mock:
                    res2 = mod.refine_asset_image(
                        base_image_path=base_path,
                        edit_instruction="make her wear a red scarf",
                        asset_type="character",
                        output_path=out_v2,
                        transparent_background=True,
                    )
            self.assertTrue(post_mock.call_args.args[0].endswith("/images/edits"))
            self.assertTrue(out_v2.is_file())
            self.assertTrue(res2["has_transparency"])

            # Fallback when /images/edits returns 404 -> /images/generations
            edit_fail = mock.MagicMock()
            edit_fail.status_code = 404
            edit_fail.text = "Not Found"
            gen_ok = mock.MagicMock()
            gen_ok.status_code = 200
            gen_ok.json.return_value = {"data": [{"b64_json": edited_b64}]}

            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-key"}, clear=True):
                with mock.patch.object(mod.requests, "post", side_effect=[edit_fail, gen_ok]) as post_mock2:
                    res3 = mod.refine_asset_image(
                        base_image_path=out_v2,
                        edit_instruction="add sunglasses",
                        asset_type="character",
                        output_path=out_v3,
                        original_prompt="woman in beige blazer",
                        transparent_background=True,
                    )
            self.assertEqual(post_mock2.call_count, 2)
            self.assertTrue(post_mock2.call_args_list[0].args[0].endswith("/images/edits"))
            self.assertTrue(post_mock2.call_args_list[1].args[0].endswith("/images/generations"))
            self.assertTrue(out_v3.is_file())
            self.assertEqual(res3["mode"], "generations_fallback")


if __name__ == "__main__":
    unittest.main()
