"""TDD RED: tests for generation-adapter/conditioning_renderer.py.

The implementation does not exist yet, so importing this module must fail
with ModuleNotFoundError. That is the expected RED state.

Expected values are taken verbatim from the real sample data:
- generation-adapter/examples/shot-001.wan-request.json
  (SCENE_001_SHOT_001, 43 frames, fps 24, duration 1.8s)
- generation-adapter/examples/shot-001.render-payload.json

Checks: exact dict keys, absolute PNG paths, 1280x720 size, 43 cond
frames in frame_index order, non-background pixels > 0 (Pillow re-read),
reference differs from the mid cond frame, custom small resolution,
frame_count mismatch raises ValueError.
"""

import importlib.util
import json
import pathlib
import tempfile
import unittest

from PIL import Image

REPO = pathlib.Path(__file__).resolve().parents[2]
WAN = REPO / "generation-adapter/examples/shot-001.wan-request.json"
PAYLOAD = REPO / "generation-adapter/examples/shot-001.render-payload.json"


def load_module(name, rel_path):
    path = REPO / rel_path
    if not path.exists():
        raise ModuleNotFoundError(f"module file not found: {path}")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def non_bg_count(img):
    """Pixels different from the corner background sample."""
    rgb = img.convert("RGB")
    bg = rgb.getpixel((0, 0))
    return sum(1 for px in rgb.getdata() if px != bg)


def count_exact(img, color):
    rgb = img.convert("RGB")
    return sum(1 for px in rgb.getdata() if px == color)


class TestConditioningRenderer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module(
            "conditioning_renderer",
            "generation-adapter/conditioning_renderer.py",
        )
        cls.wan = json.loads(WAN.read_text())
        cls.payload = json.loads(PAYLOAD.read_text())
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = pathlib.Path(cls.tmp.name) / "cond"
        cls.result = cls.mod.render_conditioning(
            str(PAYLOAD), str(WAN), str(cls.out)
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_result_dict_keys_and_values(self):
        r = self.result
        self.assertEqual(
            set(r.keys()),
            {"shot_id", "reference_png", "cond_frames", "frame_count",
             "resolution"},
        )
        self.assertEqual(r["shot_id"], "SCENE_001_SHOT_001")
        self.assertEqual(r["frame_count"], 43)
        self.assertEqual(r["resolution"], [1280, 720])
        self.assertTrue(pathlib.Path(r["reference_png"]).is_absolute())
        self.assertEqual(len(r["cond_frames"]), 43)
        self.assertTrue(all(
            pathlib.Path(p).is_absolute() for p in r["cond_frames"]))

    def test_reference_png_size_and_content(self):
        ref = pathlib.Path(self.result["reference_png"])
        self.assertEqual(ref.name, "SCENE_001_SHOT_001_reference.png")
        img = Image.open(ref)
        self.assertEqual(img.size, (1280, 720))
        self.assertGreater(non_bg_count(img), 100)
        # Reference background is light.
        self.assertGreater(sum(img.convert("RGB").getpixel((0, 0))), 600)

    def test_cond_frames_order_size_and_content(self):
        for i, p in enumerate(self.result["cond_frames"]):
            self.assertEqual(
                pathlib.Path(p).name, "cond_%04d.png" % i)
            img = Image.open(p)
            self.assertEqual(img.size, (1280, 720))
            self.assertGreater(non_bg_count(img), 100)
            # Dark background: corner sample is dark.
            self.assertLess(sum(img.convert("RGB").getpixel((0, 0))), 120)

    def test_palette_root_white_and_prop_yellow_present(self):
        img = Image.open(self.result["cond_frames"][21])
        self.assertGreater(count_exact(img, (255, 255, 255)), 0,
                           "root must be drawn white")
        self.assertGreater(count_exact(img, (255, 220, 0)), 0,
                           "prop track / door leaf must be yellow")

    def test_reference_differs_from_mid_cond_frame(self):
        ref = Image.open(self.result["reference_png"]).convert("RGB")
        mid = Image.open(self.result["cond_frames"][21]).convert("RGB")
        diff = sum(1 for a, b in zip(ref.getdata(), mid.getdata())
                   if a != b)
        self.assertGreater(diff, 10000)
        first = Image.open(self.result["cond_frames"][0]).convert("RGB")
        diff2 = sum(1 for a, b in zip(first.getdata(), mid.getdata())
                    if a != b)
        self.assertGreater(diff2, 100,
                           "cond content must change over time")

    def test_custom_small_resolution(self):
        out2 = pathlib.Path(self.tmp.name) / "cond_small"
        r = self.mod.render_conditioning(
            str(PAYLOAD), str(WAN), str(out2), resolution=(320, 180))
        self.assertEqual(r["resolution"], [320, 180])
        self.assertEqual(len(r["cond_frames"]), 43)
        self.assertEqual(
            Image.open(r["reference_png"]).size, (320, 180))
        self.assertEqual(
            Image.open(r["cond_frames"][42]).size, (320, 180))

    def test_frame_count_mismatch_raises(self):
        bad = dict(self.wan)
        bad["frame_count"] = 999
        bad_path = pathlib.Path(self.tmp.name) / "bad.wan.json"
        bad_path.write_text(json.dumps(bad))
        with self.assertRaises(ValueError):
            self.mod.render_conditioning(
                str(PAYLOAD), str(bad_path),
                str(pathlib.Path(self.tmp.name) / "bad_out"))

    def test_unit_helpers(self):
        frame0 = self.wan["frames"][0]
        img = self.mod.render_cond_frame(frame0, self.wan, self.payload)
        self.assertIsInstance(img, Image.Image)
        self.assertEqual(img.size, (1280, 720))
        self.assertGreater(non_bg_count(img), 100)
        ref_path = self.mod.render_reference(
            self.wan, self.payload,
            str(pathlib.Path(self.tmp.name) / "ref_unit.png"))
        self.assertIsInstance(ref_path, str)
        self.assertTrue(pathlib.Path(ref_path).exists())
        self.assertEqual(Image.open(ref_path).size, (1280, 720))


if __name__ == "__main__":
    unittest.main()
