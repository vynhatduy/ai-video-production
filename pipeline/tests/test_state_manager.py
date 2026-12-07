#!/usr/bin/env python3
"""Unit tests for pipeline/state_manager.py (TDD)."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATE_MANAGER_PATH = REPO / "pipeline" / "state_manager.py"
COMPOSER_PATH = REPO / "composer" / "scene_composer.py"
SCRIPT02_PATH = REPO / "composer" / "examples" / "office-coffee-break.script.json"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestStateManager(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sm = _load("state_manager", STATE_MANAGER_PATH)
        cls.composer = _load("scene_composer", COMPOSER_PATH)

    def test_build_sequence_state_from_scene_002(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            self.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
            manifest_path = out_dir / "sequence-manifest.json"
            state_path = out_dir / "sequence-state.json"

            state = self.sm.build_sequence_state(manifest_path, state_path)
            self.assertTrue(state_path.is_file())
            self.sm.validate_sequence_state(state)

            self.assertEqual(state["schema_version"], "1.0")
            self.assertEqual(state["sequence_id"], "SCENE_002")
            self.assertEqual(state["fps"], 24)
            self.assertEqual(state["total_frames"], 138)
            self.assertEqual(len(state["tracks"]["shots"]), 3)
            self.assertEqual(len(state["tracks"]["handoffs"]), 2)
            self.assertGreater(len(state["tracks"]["audio_timeline"]), 0)
            self.assertEqual(state["audit_status"]["overall_status"], "PASS")
            self.assertEqual(state["audit_status"]["errors"], 0)
            self.assertEqual(len(state["audit_status"]["state_hash"]), 64)

            # Check shot frame ranges are contiguous
            shots = state["tracks"]["shots"]
            self.assertEqual(shots[0]["start_frame"], 0)
            self.assertEqual(
                shots[0]["end_frame"],
                round(shots[0]["blueprint"]["metadata"]["duration_sec"] * 24),
            )
            self.assertEqual(shots[1]["start_frame"], shots[0]["end_frame"])
            self.assertEqual(shots[2]["end_frame"], state["total_frames"])

    def test_validate_sequence_state_rejects_bad_audio_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            self.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
            state = self.sm.build_sequence_state(out_dir / "sequence-manifest.json")
            state["tracks"]["audio_timeline"] = [
                {
                    "audio_id": "AUD_BAD",
                    "track_type": "invalid_type",
                    "shot_id": "SCENE_002_SHOT_001",
                    "sync_to_event_id": None,
                    "offset_sec": 0.0,
                    "start_sec": 0.0,
                    "end_sec": 1.0,
                    "cue_prompt": "bad",
                    "tts_text": None,
                    "volume_db": -6.0,
                    "asset_path": None,
                }
            ]
            with self.assertRaises(ValueError):
                self.sm.validate_sequence_state(state)

    def test_sync_state_to_disk_updates_blueprint_manifest_and_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            self.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
            state = self.sm.build_sequence_state(out_dir / "sequence-manifest.json")

            # Modify a harmless semantic_summary on shot 0 start pose (no handoff impact)
            state["tracks"]["shots"][0]["blueprint"]["pose_timeline"][0]["semantic_summary"] = (
                "Updated initial posture synced to disk."
            )
            state_path = self.sm.sync_state_to_disk(state, out_dir)
            self.assertTrue(state_path.is_file())

            bp_ref = Path(state["tracks"]["shots"][0]["blueprint_ref"])
            if not bp_ref.is_absolute():
                bp_ref = out_dir / bp_ref
            bp_disk = json.loads(bp_ref.read_text(encoding="utf-8"))
            self.assertEqual(
                bp_disk["pose_timeline"][0]["semantic_summary"],
                "Updated initial posture synced to disk.",
            )
            payload_disk = json.loads(
                (out_dir / "shot-001.render-payload.json").read_text(encoding="utf-8")
            )
            self.assertIn(
                "Updated initial posture synced to disk.",
                payload_disk["temporal_phase_prompts"][0]["prompt"],
            )

    def test_jl_cut_clamping_and_transitions_and_color_grade(self):
        cue = {
            "audio_id": "AUD_001",
            "track_type": "foley",
            "shot_id": "SCENE_002_SHOT_002",
            "sync_to_event_id": None,
            "offset_sec": 0.0,
            "start_sec": 0.2,
            "end_sec": 4.8,
            "j_cut_lead_sec": 0.5,
            "l_cut_trail_sec": 0.5,
            "cue_prompt": "Door creak",
            "tts_text": None,
            "volume_db": -6.0,
            "asset_path": None,
        }
        clamped = self.sm.apply_jl_cut_to_cue(cue, total_duration_sec=5.0)
        self.assertEqual(clamped["start_sec"], 0.0)
        self.assertEqual(clamped["end_sec"], 5.0)

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            script = json.loads(SCRIPT02_PATH.read_text(encoding="utf-8"))
            script["shots"][0]["transition"] = {
                "type": "cross_dissolve",
                "duration_sec": 0.25,
            }
            s_path = Path(tmp) / "script.json"
            s_path.write_text(json.dumps(script), encoding="utf-8")
            self.composer.compose_scene(
                s_path, out_dir, "kling", theme="cinematic-atmospheric"
            )
            state = json.loads((out_dir / "sequence-state.json").read_text(encoding="utf-8"))
            self.sm.validate_sequence_state(state)
            self.assertEqual(
                state["tracks"]["shots"][0]["transition"],
                {"type": "cross_dissolve", "duration_sec": 0.25},
            )
            cg = state["global_locks"].get("color_grade")
            self.assertIsNotNone(cg)
            self.assertAlmostEqual(cg["warmth"], 0.08)
            self.assertAlmostEqual(cg["contrast"], 1.12)

    def test_build_sequence_state_initializes_audio_mix_settings_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            s_path = Path(tmp) / "script.json"
            s_path.write_text(SCRIPT02_PATH.read_text(encoding="utf-8"), encoding="utf-8")
            self.composer.compose_scene(s_path, out_dir, "kling")
            state = json.loads((out_dir / "sequence-state.json").read_text(encoding="utf-8"))
            self.sm.validate_sequence_state(state)
            mix = state["global_locks"].get("audio_mix_settings")
            self.assertIsNotNone(mix)
            self.assertTrue(mix["enable_auto_ducking"])
            self.assertEqual(mix["ducking_attenuation_db"], -12.0)
            self.assertEqual(mix["ducking_attack_sec"], 0.2)
            self.assertEqual(mix["ducking_release_sec"], 0.5)


if __name__ == "__main__":
    unittest.main()
