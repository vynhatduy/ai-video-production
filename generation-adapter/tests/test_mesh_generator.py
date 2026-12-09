#!/usr/bin/env python3
"""Unit tests for generation-adapter/mesh_generator.py (v4.8.0)."""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

ADAPTER_DIR = Path(__file__).resolve().parent.parent
if str(ADAPTER_DIR) not in sys.path:
    sys.path.insert(0, str(ADAPTER_DIR))

import mesh_generator  # noqa: E402


def _create_rgba_subject_png(path: Path, size: tuple[int, int] = (96, 96)) -> Path:
    """Create a test RGBA PNG with transparent background and a shaded circle subject."""
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    w, h = size
    draw.ellipse((w // 4, h // 4, 3 * w // 4, 3 * h // 4), fill=(210, 140, 80, 255))
    draw.ellipse((w // 3, h // 3, 2 * w // 3, 2 * h // 3), fill=(250, 220, 180, 255))
    img.save(path, format="PNG")
    return path


class TestMeshGenerator(unittest.TestCase):
    def test_build_glb_from_2d_image_valid_gltf2_binary(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            src_png = _create_rgba_subject_png(td_path / "subject.png")
            out_glb = td_path / "out" / "subject.glb"

            meta = mesh_generator.build_glb_from_2d_image(
                src_png,
                out_glb,
                depth_scale=0.20,
                thickness=0.10,
                grid_size=24,
            )

            self.assertTrue(out_glb.is_file())
            self.assertEqual(Path(meta["glb_path"]), out_glb)
            self.assertEqual(meta["provider"], "local_relief")
            self.assertGreater(meta["vertex_count"], 0)
            self.assertGreater(meta["triangle_count"], 0)
            self.assertEqual(meta["file_size_bytes"], out_glb.stat().st_size)

            raw = out_glb.read_bytes()
            self.assertGreater(len(raw), 28)

            # Parse GLB header: magic (b"glTF"), version (2), total length
            magic, version, total_len = struct.unpack_from("<4sII", raw, 0)
            self.assertEqual(magic, b"glTF")
            self.assertEqual(version, 2)
            self.assertEqual(total_len, len(raw))

            # Chunk 0: JSON
            json_len, json_type = struct.unpack_from("<II", raw, 12)
            self.assertEqual(json_type, 0x4E4F534A)  # "JSON"
            self.assertEqual(json_len % 4, 0)
            json_bytes = raw[20:20 + json_len]
            gltf = json.loads(json_bytes.decode("utf-8").rstrip(" \x00"))

            self.assertEqual(gltf.get("asset", {}).get("version"), "2.0")
            self.assertIn("meshes", gltf)
            self.assertIn("accessors", gltf)
            self.assertIn("bufferViews", gltf)
            self.assertIn("images", gltf)
            self.assertTrue(len(gltf["meshes"]) >= 1)
            self.assertTrue(len(gltf["images"]) >= 1)

            # Chunk 1: BIN
            bin_offset = 20 + json_len
            bin_len, bin_type = struct.unpack_from("<II", raw, bin_offset)
            self.assertEqual(bin_type, 0x004E4942)  # "BIN\0"
            self.assertEqual(bin_len % 4, 0)
            self.assertEqual(bin_offset + 8 + bin_len, len(raw))

    def test_build_glb_from_fully_transparent_image_raises(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            empty_png = td_path / "empty.png"
            Image.new("RGBA", (32, 32), (0, 0, 0, 0)).save(empty_png, format="PNG")
            out_glb = td_path / "empty.glb"
            with self.assertRaises(ValueError):
                mesh_generator.build_glb_from_2d_image(empty_png, out_glb, grid_size=16)

    def test_cloud_tripo_missing_api_key_raises_clear_error(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            src_png = _create_rgba_subject_png(td_path / "prop.png")
            out_glb = td_path / "prop.glb"
            empty_env = td_path / ".env"
            empty_env.write_text("", encoding="utf-8")

            with patch.dict(os.environ, {"TRIPO_API_KEY": ""}, clear=False):
                with self.assertRaises(mesh_generator.Missing3DProviderKeyError) as ctx:
                    mesh_generator.generate_3d_from_image(
                        src_png,
                        out_glb,
                        provider="cloud_tripo",
                        options={"dotenv_path": empty_env},
                    )
            self.assertIn("TRIPO_API_KEY", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
