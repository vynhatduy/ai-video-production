#!/usr/bin/env python3
"""TDD tests for v2.4.0 Post-Production Engine (Upscale & Frame Interpolation)."""

import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[3]
PROFILE_PATH = REPO_ROOT / "generation-adapter" / "comfyui_profile.py"
DEFAULT_PROFILE_JSON = (
    REPO_ROOT / "generation-adapter" / "examples" / "default.comfyui-profile.json"
)
EXPORTER_PATH = (
    REPO_ROOT / "generation-adapter" / "drivers" / "comfyui_exporter.py"
)
REAL_MANIFEST = REPO_ROOT / "pipeline" / "output" / "sequence-manifest.json"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sample_wan(shot_id="SCENE_002_SHOT_001"):
    return {
        "shot_id": shot_id,
        "frame_count": 24,
        "fps": 24,
        "duration_sec": 1.0,
        "prompt": "A cinematic scene",
        "negative_prompt": "blurry",
        "frames": [],
    }


def _fake_urlopen(system_stats_ok=True, object_info=None):
    class _Resp:
        def __init__(self, payload: dict, status: int = 200):
            self._data = json.dumps(payload).encode("utf-8")
            self.status = status

        def read(self):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _opener(req, timeout=5):
        url = req if isinstance(req, str) else req.full_url
        if url.endswith("/system_stats"):
            if not system_stats_ok:
                raise OSError("connection refused")
            return _Resp({"system": {"os": "linux"}})
        if url.endswith("/object_info"):
            return _Resp(object_info if object_info is not None else {})
        raise AssertionError(f"unexpected URL: {url}")

    return _opener


class TestPostProcessingProfile(unittest.TestCase):
    def setUp(self):
        self.profile_mod = _load_module("comfyui_profile_pp", PROFILE_PATH)

    def test_default_profile_has_post_processing_block(self):
        default = self.profile_mod.DEFAULT_PROFILE
        self.assertIn("post_processing", default)
        pp = default["post_processing"]
        self.assertEqual(
            set(pp.keys()),
            {
                "enable_upscale",
                "upscale_model",
                "upscale_factor",
                "enable_interpolation",
                "interpolation_multiplier",
            },
        )
        self.assertIsInstance(pp["enable_upscale"], bool)
        self.assertEqual(pp["upscale_model"], "RealESRGAN_x4plus.pth")
        self.assertEqual(pp["upscale_factor"], 2.0)
        self.assertIsInstance(pp["enable_interpolation"], bool)
        self.assertEqual(pp["interpolation_multiplier"], 2)

    def test_default_profile_json_matches_default_profile(self):
        loaded = self.profile_mod.load_profile(DEFAULT_PROFILE_JSON)
        self.assertEqual(loaded, self.profile_mod.DEFAULT_PROFILE)

    def test_validate_post_processing_enabled(self):
        validated = self.profile_mod.validate_profile(
            {
                "post_processing": {
                    "enable_upscale": True,
                    "upscale_model": "4x-UltraSharp.pth",
                    "upscale_factor": 2.0,
                    "enable_interpolation": True,
                    "interpolation_multiplier": 4,
                }
            }
        )
        self.assertTrue(validated["post_processing"]["enable_upscale"])
        self.assertEqual(
            validated["post_processing"]["upscale_model"], "4x-UltraSharp.pth"
        )
        self.assertEqual(validated["post_processing"]["upscale_factor"], 2.0)
        self.assertTrue(validated["post_processing"]["enable_interpolation"])
        self.assertEqual(validated["post_processing"]["interpolation_multiplier"], 4)

    def test_invalid_post_processing_values_raise_value_error(self):
        bad_cases = [
            {"post_processing": "not-a-dict"},
            {"post_processing": {"unknown_key": 1}},
            {"post_processing": {"enable_upscale": "yes"}},
            {"post_processing": {"upscale_model": ""}},
            {"post_processing": {"upscale_factor": 0}},
            {"post_processing": {"upscale_factor": -2.0}},
            {"post_processing": {"enable_interpolation": 1}},
            {"post_processing": {"interpolation_multiplier": 0}},
            {"post_processing": {"interpolation_multiplier": 1.5}},
            {"post_processing": {"interpolation_multiplier": True}},
        ]
        for case in bad_cases:
            with self.subTest(case=case):
                with self.assertRaises(ValueError):
                    self.profile_mod.validate_profile(case)


class TestPostProcessingWorkflow(unittest.TestCase):
    def setUp(self):
        self.exp = _load_module("comfyui_exporter_pp", EXPORTER_PATH)

    def test_disabled_post_processing_keeps_vaedecode_to_saveimage(self):
        wf = self.exp.build_workflow(
            _sample_wan(),
            (1280, 720),
            post_processing={
                "enable_upscale": False,
                "upscale_model": "RealESRGAN_x4plus.pth",
                "upscale_factor": 2.0,
                "enable_interpolation": False,
                "interpolation_multiplier": 2,
            },
        )
        self.assertEqual(wf["11"]["inputs"]["images"], ["10", 0])
        types = {n["class_type"] for n in wf.values()}
        self.assertNotIn("UpscaleModelLoader", types)
        self.assertNotIn("ImageUpscaleWithModel", types)
        self.assertNotIn("RIFE VFI", types)

    def test_upscale_only_wires_vaedecode_to_upscale_to_saveimage(self):
        wf = self.exp.build_workflow(
            _sample_wan(),
            (1280, 720),
            post_processing={
                "enable_upscale": True,
                "upscale_model": "RealESRGAN_x4plus.pth",
                "upscale_factor": 2.0,
                "enable_interpolation": False,
                "interpolation_multiplier": 2,
            },
        )
        by_type = {n["class_type"]: (nid, n) for nid, n in wf.items()}
        self.assertIn("UpscaleModelLoader", by_type)
        self.assertIn("ImageUpscaleWithModel", by_type)
        self.assertNotIn("RIFE VFI", by_type)

        loader_id, loader = by_type["UpscaleModelLoader"]
        upscale_id, upscale = by_type["ImageUpscaleWithModel"]
        self.assertEqual(loader["inputs"]["model_name"], "RealESRGAN_x4plus.pth")
        self.assertEqual(upscale["inputs"]["upscale_model"], [loader_id, 0])
        self.assertEqual(upscale["inputs"]["image"], ["10", 0])
        self.assertEqual(wf["11"]["inputs"]["images"], [upscale_id, 0])

    def test_interpolation_only_wires_vaedecode_to_rife_to_saveimage(self):
        wf = self.exp.build_workflow(
            _sample_wan(),
            (1280, 720),
            post_processing={
                "enable_upscale": False,
                "upscale_model": "RealESRGAN_x4plus.pth",
                "upscale_factor": 2.0,
                "enable_interpolation": True,
                "interpolation_multiplier": 3,
            },
        )
        by_type = {n["class_type"]: (nid, n) for nid, n in wf.items()}
        self.assertNotIn("UpscaleModelLoader", by_type)
        self.assertNotIn("ImageUpscaleWithModel", by_type)
        self.assertIn("RIFE VFI", by_type)

        rife_id, rife = by_type["RIFE VFI"]
        self.assertEqual(rife["inputs"]["frames"], ["10", 0])
        self.assertEqual(rife["inputs"]["multiplier"], 3)
        self.assertEqual(wf["11"]["inputs"]["images"], [rife_id, 0])

    def test_upscale_and_interpolation_chain_with_controlnet_and_lora(self):
        profile = {
            "enable_controlnet": True,
            "models": {
                "unet_name": "wan.safetensors",
                "clip_name": "clip.safetensors",
                "vae_name": "vae.safetensors",
                "controlnet_name": "cn.safetensors",
            },
            "post_processing": {
                "enable_upscale": True,
                "upscale_model": "RealESRGAN_x4plus.pth",
                "upscale_factor": 2.0,
                "enable_interpolation": True,
                "interpolation_multiplier": 2,
            },
        }
        loras = [
            {
                "character_id": "CHAR_01",
                "filename": "char.safetensors",
                "strength_model": 0.8,
                "strength_clip": 0.8,
                "trigger_word": "hero",
            }
        ]
        wf = self.exp.build_workflow(
            _sample_wan(), (1280, 720), profile=profile, loras=loras
        )
        by_type = {n["class_type"]: (nid, n) for nid, n in wf.items()}
        loader_id, loader = by_type["UpscaleModelLoader"]
        upscale_id, upscale = by_type["ImageUpscaleWithModel"]
        rife_id, rife = by_type["RIFE VFI"]

        self.assertEqual(loader["inputs"]["model_name"], "RealESRGAN_x4plus.pth")
        self.assertEqual(upscale["inputs"]["upscale_model"], [loader_id, 0])
        self.assertEqual(upscale["inputs"]["image"], ["10", 0])
        self.assertEqual(rife["inputs"]["frames"], [upscale_id, 0])
        self.assertEqual(rife["inputs"]["multiplier"], 2)
        self.assertEqual(wf["11"]["inputs"]["images"], [rife_id, 0])
        # Verify ControlNet & Lora nodes are still intact
        self.assertIn("ControlNetApplyAdvanced", by_type)
        self.assertIn("LoraLoader", by_type)


class TestPostProcessingPreflight(unittest.TestCase):
    def setUp(self):
        self.exp = _load_module("comfyui_exporter_pp_pf", EXPORTER_PATH)

    def _export_with_post_processing(self, tmp_dir: Path):
        profile = {
            "post_processing": {
                "enable_upscale": True,
                "upscale_model": "RealESRGAN_x4plus.pth",
                "upscale_factor": 2.0,
                "enable_interpolation": True,
                "interpolation_multiplier": 2,
            }
        }
        bundle_dir = tmp_dir / "bundle"
        self.exp.export_comfyui_bundle(
            REAL_MANIFEST, bundle_dir, profile=profile, overwrite=True
        )
        return _load_module("run_comfyui_batch_pp", bundle_dir / "run_comfyui_batch.py"), bundle_dir

    def test_preflight_warns_when_upscale_model_and_rife_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            batch, bundle_dir = self._export_with_post_processing(Path(tmp))
            obj_info = {
                "UpscaleModelLoader": {
                    "input": {"required": {"model_name": [["other_model.pth"]]}}
                }
                # Missing ImageUpscaleWithModel and RIFE VFI
            }
            with mock.patch.object(
                batch.urllib.request,
                "urlopen",
                side_effect=_fake_urlopen(object_info=obj_info),
            ):
                res = batch.preflight_check(
                    bundle_dir,
                    REAL_MANIFEST,
                    comfyui_url="http://127.0.0.1:8188",
                )
            self.assertTrue(res["ok"])
            joined = "\n".join(res["warnings"])
            self.assertIn("ImageUpscaleWithModel", joined)
            self.assertIn("RealESRGAN_x4plus.pth", joined)
            self.assertIn("RIFE VFI", joined)
            self.assertIn("ComfyUI-Frame-Interpolation", joined)

    def test_preflight_ok_with_no_warnings_when_nodes_and_model_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            batch, bundle_dir = self._export_with_post_processing(Path(tmp))
            obj_info = {
                "UpscaleModelLoader": {
                    "input": {
                        "required": {"model_name": [["RealESRGAN_x4plus.pth"]]}
                    }
                },
                "ImageUpscaleWithModel": {"input": {"required": {}}},
                "RIFE VFI": {"input": {"required": {}}},
            }
            with mock.patch.object(
                batch.urllib.request,
                "urlopen",
                side_effect=_fake_urlopen(object_info=obj_info),
            ):
                res = batch.preflight_check(
                    bundle_dir,
                    REAL_MANIFEST,
                    comfyui_url="http://127.0.0.1:8188",
                )
            self.assertTrue(res["ok"])
            self.assertEqual(res["warnings"], [])


if __name__ == "__main__":
    unittest.main()
