#!/usr/bin/env python3
"""TDD tests for Dynamic LoRA Injection in comfyui_exporter.py."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[3]
EXPORTER_PATH = (
    REPO_ROOT / "generation-adapter" / "drivers" / "comfyui_exporter.py"
)
REAL_MANIFEST = REPO_ROOT / "pipeline" / "output" / "sequence-manifest.json"
EXAMPLE_REGISTRY = (
    REPO_ROOT / "generation-adapter" / "examples" / "asset_registry.json"
)


def _load_exporter():
    spec = importlib.util.spec_from_file_location("comfyui_exporter", EXPORTER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sample_wan(prompt="A detective walks down a hallway"):
    return {
        "shot_id": "SCENE_001_SHOT_001",
        "frame_count": 24,
        "fps": 24,
        "duration_sec": 1.0,
        "prompt": prompt,
        "negative_prompt": "blurry, distorted",
        "frames": [],
    }


class TestComfyUILoraInjection(unittest.TestCase):
    def test_no_loras_preserves_baseline_workflow(self):
        exp = _load_exporter()
        wan = _sample_wan()
        wf = exp.build_workflow(wan, (1280, 720))
        self.assertEqual(wf["9"]["inputs"]["model"], ["1", 0])
        self.assertEqual(wf["5"]["inputs"]["clip"], ["2", 0])
        self.assertEqual(wf["6"]["inputs"]["clip"], ["2", 0])
        self.assertEqual(wf["5"]["inputs"]["text"], wan["prompt"])
        self.assertFalse(
            any(n.get("class_type") == "LoraLoader" for n in wf.values())
        )

    def test_single_lora_injection_wires_model_clip_and_trigger(self):
        exp = _load_exporter()
        wan = _sample_wan("A detective walks down a hallway")
        loras = [
            {
                "character_id": "CHAR_PROTAGONIST_01",
                "filename": "protagonist_v1.safetensors",
                "strength_model": 0.85,
                "strength_clip": 0.85,
                "trigger_word": "1boy, protagonist in standard suit",
            }
        ]
        wf = exp.build_workflow(wan, (1280, 720), loras=loras)
        self.assertIn("20", wf)
        lora_node = wf["20"]
        self.assertEqual(lora_node["class_type"], "LoraLoader")
        self.assertEqual(lora_node["inputs"]["lora_name"], "protagonist_v1.safetensors")
        self.assertAlmostEqual(lora_node["inputs"]["strength_model"], 0.85)
        self.assertAlmostEqual(lora_node["inputs"]["strength_clip"], 0.85)
        self.assertEqual(lora_node["inputs"]["model"], ["1", 0])
        self.assertEqual(lora_node["inputs"]["clip"], ["2", 0])

        self.assertEqual(wf["9"]["inputs"]["model"], ["20", 0])
        self.assertEqual(wf["5"]["inputs"]["clip"], ["20", 1])
        self.assertEqual(wf["6"]["inputs"]["clip"], ["20", 1])
        self.assertEqual(
            wf["5"]["inputs"]["text"],
            "1boy, protagonist in standard suit, A detective walks down a hallway",
        )
        self.assertEqual(wf["6"]["inputs"]["text"], "blurry, distorted")

    def test_multi_lora_chaining_and_trigger_dedup(self):
        exp = _load_exporter()
        wan = _sample_wan("1boy, protagonist in standard suit walking in rain")
        loras = [
            {
                "character_id": "CHAR_PROTAGONIST_01",
                "filename": "protagonist_v1.safetensors",
                "strength_model": 0.85,
                "strength_clip": 0.85,
                "trigger_word": "1boy, protagonist in standard suit",
            },
            {
                "character_id": "CHAR_PARTNER_02",
                "filename": "partner_v2.safetensors",
                "strength_model": 0.7,
                "strength_clip": 0.75,
                "trigger_word": "1girl, partner in trenchcoat",
            },
        ]
        wf = exp.build_workflow(wan, (1280, 720), loras=loras)
        self.assertEqual(wf["20"]["inputs"]["model"], ["1", 0])
        self.assertEqual(wf["20"]["inputs"]["clip"], ["2", 0])
        self.assertEqual(wf["21"]["inputs"]["model"], ["20", 0])
        self.assertEqual(wf["21"]["inputs"]["clip"], ["20", 1])
        self.assertEqual(wf["9"]["inputs"]["model"], ["21", 0])
        self.assertEqual(wf["5"]["inputs"]["clip"], ["21", 1])
        self.assertEqual(wf["6"]["inputs"]["clip"], ["21", 1])
        self.assertEqual(
            wf["5"]["inputs"]["text"],
            "1girl, partner in trenchcoat, 1boy, protagonist in standard suit walking in rain",
        )

    def test_lora_with_controlnet_no_node_collision(self):
        exp = _load_exporter()
        wan = _sample_wan()
        loras = [
            {
                "character_id": "CHAR_PROTAGONIST_01",
                "filename": "protagonist_v1.safetensors",
                "strength_model": 0.85,
                "strength_clip": 0.85,
                "trigger_word": "1boy",
            }
        ]
        wf = exp.build_workflow(
            wan,
            (1280, 720),
            enable_controlnet=True,
            controlnet_name="wan_controlnet.safetensors",
            loras=loras,
        )
        self.assertEqual(wf["12"]["class_type"], "ControlNetLoader")
        self.assertEqual(wf["13"]["class_type"], "ControlNetApplyAdvanced")
        self.assertEqual(wf["14"]["class_type"], "VHS_LoadImages")
        self.assertEqual(wf["20"]["class_type"], "LoraLoader")
        self.assertEqual(wf["9"]["inputs"]["model"], ["20", 0])
        self.assertEqual(wf["9"]["inputs"]["positive"], ["13", 0])
        self.assertEqual(wf["9"]["inputs"]["negative"], ["13", 1])

    def test_export_comfyui_bundle_with_state_and_registry(self):
        if not REAL_MANIFEST.is_file():
            self.skipTest("pipeline/output/sequence-manifest.json not found")
        exp = _load_exporter()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_path = tmp_path / "sequence-state.json"
            state_path.write_text(
                json.dumps({
                    "schema_version": "1.0",
                    "sequence_id": "SCENE_001",
                    "global_locks": {
                        "characters": [
                            {"character_id": "CHAR_PROTAGONIST_01", "role": "primary"}
                        ],
                        "environment_id": "ENV_OFFICE_HALLWAY_01",
                        "lighting_preset": None,
                    },
                }),
                encoding="utf-8",
            )
            out_dir = tmp_path / "bundle"
            summary = exp.export_comfyui_bundle(
                REAL_MANIFEST,
                out_dir,
                asset_registry=EXAMPLE_REGISTRY,
                sequence_state=state_path,
            )
            self.assertIn("loras_injected", summary)
            self.assertEqual(len(summary["loras_injected"]), 1)
            self.assertEqual(
                summary["loras_injected"][0]["filename"],
                "protagonist_v1.safetensors",
            )

            wf_files = sorted((out_dir / "workflows").glob("*.comfyui.json"))
            self.assertGreaterEqual(len(wf_files), 1)
            for wf_file in wf_files:
                wf = json.loads(wf_file.read_text(encoding="utf-8"))
                lora_nodes = [
                    n for n in wf.values() if n.get("class_type") == "LoraLoader"
                ]
                self.assertEqual(len(lora_nodes), 1)
                self.assertEqual(
                    lora_nodes[0]["inputs"]["lora_name"],
                    "protagonist_v1.safetensors",
                )
                self.assertIn(
                    "1boy, protagonist in standard suit",
                    wf["5"]["inputs"]["text"],
                )

    def test_run_comfyui_batch_check_warns_on_missing_lora(self):
        if not REAL_MANIFEST.is_file():
            self.skipTest("pipeline/output/sequence-manifest.json not found")
        exp = _load_exporter()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_dir = tmp_path / "bundle"
            exp.export_comfyui_bundle(
                REAL_MANIFEST,
                out_dir,
                asset_registry=EXAMPLE_REGISTRY,
            )
            runner_path = out_dir / "run_comfyui_batch.py"
            spec = importlib.util.spec_from_file_location(
                "run_comfyui_batch_test", runner_path
            )
            runner = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(runner)

            class _FakeResp:
                def __init__(self, payload, status=200):
                    self._body = json.dumps(payload).encode("utf-8")
                    self.status = status

                def read(self):
                    return self._body

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

            def _fake_urlopen(url, timeout=5):
                if url.endswith("/system_stats"):
                    return _FakeResp({"system": {"os": "linux"}})
                if url.endswith("/object_info"):
                    return _FakeResp({
                        "LoraLoader": {
                            "input": {
                                "required": {
                                    "lora_name": [["other_lora.safetensors"]]
                                }
                            }
                        }
                    })
                raise AssertionError(f"unexpected url: {url}")

            with mock.patch.object(
                runner.urllib.request, "urlopen", side_effect=_fake_urlopen
            ):
                res = runner.preflight_check(
                    out_dir, REAL_MANIFEST, comfyui_url="http://127.0.0.1:8188"
                )
            self.assertTrue(res["ok"])
            self.assertEqual(res["errors"], [])
            self.assertTrue(
                any(
                    "protagonist_v1.safetensors" in w
                    for w in res["warnings"]
                ),
                f"Expected missing lora warning, got: {res['warnings']}",
            )


if __name__ == "__main__":
    unittest.main()
