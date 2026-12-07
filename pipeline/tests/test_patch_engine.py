#!/usr/bin/env python3
"""Unit tests for pipeline/patch_engine.py & Safety Loop (TDD)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLI_PATH = REPO / "cli.py"
STATE_MANAGER_PATH = REPO / "pipeline" / "state_manager.py"
PATCH_ENGINE_PATH = REPO / "pipeline" / "patch_engine.py"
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


class TestPatchEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sm = _load("state_manager", STATE_MANAGER_PATH)
        cls.pe = _load("patch_engine", PATCH_ENGINE_PATH)
        cls.composer = _load("scene_composer", COMPOSER_PATH)

    def _make_scene002_state(self, tmp_dir: str) -> dict:
        out_dir = Path(tmp_dir) / "SCENE_002"
        self.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
        return self.sm.build_sequence_state(out_dir / "sequence-manifest.json")

    def test_update_event_duration_resyncs_frames_audio_and_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = self._make_scene002_state(tmp)
            old_total_frames = state["total_frames"]
            old_shot2_start = state["tracks"]["shots"][1]["start_sec"]

            # Pick an event in Shot 001 and a cue in Shot 002 synced to Shot 002 event
            shot1_event_id = state["tracks"]["shots"][0]["blueprint"]["motion_timeline"][0]["motion_id"]
            shot2_cues = [
                c for c in state["tracks"]["audio_timeline"]
                if c["shot_id"] == "SCENE_002_SHOT_002" and c["sync_to_event_id"]
            ]
            self.assertGreater(len(shot2_cues), 0)
            old_cue_start = shot2_cues[0]["start_sec"]

            ops = [
                {
                    "op": "update_event_duration",
                    "shot_id": "SCENE_002_SHOT_001",
                    "motion_id": shot1_event_id,
                    "delta_sec": 0.5,
                }
            ]
            new_state, report = self.pe.apply_patches_with_safety_loop(
                state, ops, strict=False
            )
            self.assertFalse(report["rolled_back"])
            self.assertEqual(
                new_state["total_duration_sec"],
                round(state["total_duration_sec"] + 0.5, 4),
            )
            self.assertEqual(new_state["total_frames"], old_total_frames + 12)
            self.assertEqual(
                new_state["tracks"]["shots"][1]["start_sec"],
                round(old_shot2_start + 0.5, 4),
            )

            # Audio cue in Shot 002 automatically shifted by +0.5s
            new_cue = next(
                c for c in new_state["tracks"]["audio_timeline"]
                if c["audio_id"] == shot2_cues[0]["audio_id"]
            )
            self.assertEqual(new_cue["start_sec"], round(old_cue_start + 0.5, 4))
            self.assertIn(new_cue["audio_id"], report["synced_audio_cues"])
            self.assertGreater(len(report["synced_handoffs"]), 0)
            self.sm.validate_sequence_state(new_state)

    def test_update_pose_target_propagates_handoff_to_next_shot(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = self._make_scene002_state(tmp)
            shot2_last_pose = state["tracks"]["shots"][1]["blueprint"]["pose_timeline"][-1]
            target_x = round(shot2_last_pose["root"]["position"]["x"] + 0.02, 4)

            ops = [
                {
                    "op": "update_pose_target",
                    "shot_id": "SCENE_002_SHOT_002",
                    "pose_id": shot2_last_pose["pose_id"],
                    "position": {"x": target_x},
                }
            ]
            new_state, report = self.pe.apply_patches_with_safety_loop(
                state, ops, strict=False
            )
            self.assertFalse(report["rolled_back"])
            shot3_start_pose = new_state["tracks"]["shots"][2]["blueprint"]["pose_timeline"][0]
            self.assertEqual(shot3_start_pose["root"]["position"]["x"], target_x)
            self.assertIn("SCENE_002_SHOT_002->SCENE_002_SHOT_003", report["synced_handoffs"])

    def test_strict_mode_rolls_back_on_physics_violation(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = self._make_scene002_state(tmp)
            old_hash = state["audit_status"]["state_hash"]
            shot2_last_pose = state["tracks"]["shots"][1]["blueprint"]["pose_timeline"][-1]

            # Teleport root by 50m -> triggers physics velocity/acceleration error!
            ops = [
                {
                    "op": "update_pose_target",
                    "shot_id": "SCENE_002_SHOT_002",
                    "pose_id": shot2_last_pose["pose_id"],
                    "position": {"x": 50.0},
                }
            ]
            res_state, report = self.pe.apply_patches_with_safety_loop(
                state, ops, strict=True
            )
            self.assertTrue(report["rolled_back"])
            self.assertGreater(report["audit_errors"], 0)
            self.assertEqual(res_state["audit_status"]["state_hash"], old_hash)
            self.assertEqual(res_state, state)

    def test_audio_cue_add_move_remove_and_theme_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = self._make_scene002_state(tmp)
            ops = [
                {
                    "op": "apply_theme",
                    "theme": "commercial-product",
                },
                {
                    "op": "add_audio_cue",
                    "cue": {
                        "audio_id": "AUD_BGM_01",
                        "track_type": "bgm",
                        "shot_id": "SCENE_002_SHOT_001",
                        "sync_to_event_id": None,
                        "offset_sec": 0.0,
                        "start_sec": 0.0,
                        "end_sec": 3.0,
                        "cue_prompt": "Warm studio ambient pad",
                        "tts_text": None,
                        "volume_db": -14.0,
                        "asset_path": None,
                    },
                },
                {
                    "op": "move_audio_cue",
                    "audio_id": "AUD_BGM_01",
                    "start_sec": 0.5,
                    "end_sec": 3.5,
                },
            ]
            new_state, report = self.pe.apply_patches_with_safety_loop(
                state, ops, strict=True
            )
            self.assertFalse(report["rolled_back"])
            self.assertEqual(new_state["active_theme"], "commercial-product")
            bgm = next(
                c for c in new_state["tracks"]["audio_timeline"]
                if c["audio_id"] == "AUD_BGM_01"
            )
            self.assertEqual(bgm["start_sec"], 0.5)
            self.assertEqual(bgm["end_sec"], 3.5)

            # Remove cue
            new_state2, _ = self.pe.apply_patches_with_safety_loop(
                new_state, [{"op": "remove_audio_cue", "audio_id": "AUD_BGM_01"}], strict=True
            )
            self.assertFalse(
                any(c["audio_id"] == "AUD_BGM_01" for c in new_state2["tracks"]["audio_timeline"])
            )

    def test_cli_patch_syncs_disk_preview_and_strict_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            res_run = subprocess.run(
                [sys.executable, str(CLI_PATH), "run", str(SCRIPT02_PATH), "--output-dir", str(out_dir)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_run.returncode, 0, res_run.stderr)
            state_path = out_dir / "sequence-state.json"
            self.assertTrue(state_path.is_file())

            state = json.loads(state_path.read_text(encoding="utf-8"))
            shot1_ev = state["tracks"]["shots"][0]["blueprint"]["motion_timeline"][0]["motion_id"]
            ops_file = Path(tmp) / "ops_ok.json"
            ops_file.write_text(
                json.dumps([
                    {
                        "op": "update_event_duration",
                        "shot_id": "SCENE_002_SHOT_001",
                        "motion_id": shot1_ev,
                        "delta_sec": 0.25,
                    }
                ]),
                encoding="utf-8",
            )
            res_patch = subprocess.run(
                [sys.executable, str(CLI_PATH), "patch", str(state_path), "--ops", str(ops_file), "--strict"],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_patch.returncode, 0, res_patch.stderr)
            self.assertIn("PATCH: PASS", res_patch.stdout)

            updated_state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(updated_state["total_frames"], 144)

            # Now test strict rollback via CLI
            bad_ops_file = Path(tmp) / "ops_bad.json"
            last_pose_id = updated_state["tracks"]["shots"][1]["blueprint"]["pose_timeline"][-1]["pose_id"]
            bad_ops_file.write_text(
                json.dumps([
                    {
                        "op": "update_pose_target",
                        "shot_id": "SCENE_002_SHOT_002",
                        "pose_id": last_pose_id,
                        "position": {"x": 50.0},
                    }
                ]),
                encoding="utf-8",
            )
            res_bad = subprocess.run(
                [sys.executable, str(CLI_PATH), "patch", str(state_path), "--ops", str(bad_ops_file), "--strict"],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_bad.returncode, 1)
            self.assertIn("ROLLED BACK", res_bad.stderr)
            after_bad = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(
                after_bad["audit_status"]["state_hash"],
                updated_state["audit_status"]["state_hash"],
            )


if __name__ == "__main__":
    unittest.main()
