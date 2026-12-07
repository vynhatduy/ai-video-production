#!/usr/bin/env python3
"""Unit tests for pipeline/social_exporter.py & export-social CLI (TDD)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOCIAL_EXPORTER_PATH = REPO / "pipeline" / "social_exporter.py"
FFMPEG_RENDERER_PATH = REPO / "pipeline" / "ffmpeg_local_renderer.py"
CLI_PATH = REPO / "cli.py"
SCRIPT02_PATH = REPO / "composer" / "examples" / "office-coffee-break.script.json"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_state(shots_poses: list[tuple[str, float, float, list[tuple[float, float]]]]) -> dict:
    shots = []
    for idx, (shot_id, s_sec, e_sec, poses) in enumerate(shots_poses, start=1):
        pose_timeline = [
            {
                "pose_id": f"POSE_{idx}_{k}",
                "timestamp_sec": t,
                "root": {"position": {"x": x, "y": 0.0, "z": 1.0}},
            }
            for k, (t, x) in enumerate(poses)
        ]
        shots.append(
            {
                "shot_id": shot_id,
                "order": idx,
                "start_frame": int(round(s_sec * 24)),
                "end_frame": int(round(e_sec * 24)),
                "start_sec": s_sec,
                "end_sec": e_sec,
                "blueprint_ref": f"{shot_id}.blueprint.json",
                "blueprint": {
                    "metadata": {
                        "shot_id": shot_id,
                        "duration_sec": round(e_sec - s_sec, 4),
                        "fps": 24,
                    },
                    "pose_timeline": pose_timeline,
                    "motion_timeline": [],
                },
            }
        )
    total_dur = shots_poses[-1][2] if shots_poses else 0.0
    return {
        "schema_version": "1.0",
        "sequence_id": "SCENE_TEST_SOCIAL",
        "fps": 24,
        "total_frames": int(round(total_dur * 24)),
        "total_duration_sec": total_dur,
        "active_theme": None,
        "global_locks": {
            "characters": [],
            "environment_id": "ENV_TEST",
            "lighting_preset": None,
        },
        "tracks": {
            "shots": shots,
            "handoffs": [],
            "audio_timeline": [
                {
                    "audio_id": "AUD_BGM_01",
                    "track_type": "bgm",
                    "shot_id": shots[0]["shot_id"] if shots else "SHOT_01",
                    "sync_to_event_id": None,
                    "offset_sec": 0.0,
                    "start_sec": 0.0,
                    "end_sec": total_dur,
                    "cue_prompt": "Upbeat office lo-fi",
                    "tts_text": None,
                    "volume_db": -14.0,
                    "asset_path": None,
                }
            ],
        },
        "audit_status": {
            "overall_status": "PASS",
            "errors": 0,
            "warnings": 0,
            "state_hash": "0" * 64,
        },
    }


class TestDynamicAutoFramer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.se = _load("social_exporter", SOCIAL_EXPORTER_PATH)
        cls.rend = _load("ffmpeg_local_renderer", FFMPEG_RENDERER_PATH)

    def test_crop_x_increases_when_character_moves_left_to_right(self):
        state = _make_state([
            ("SCENE_TEST_SHOT_001", 0.0, 2.0, [(0.0, -1.0), (1.0, 0.0), (2.0, 1.0)]),
        ])
        framer = self.se.DynamicAutoFramer(state, source_width=1280, source_height=720, target_aspect="9:16")
        self.assertEqual(framer.crop_width, 405)
        self.assertEqual(framer.crop_height, 720)

        x_left = framer.world_x_to_crop_x(-1.0)
        x_mid = framer.world_x_to_crop_x(0.0)
        x_right = framer.world_x_to_crop_x(1.0)
        self.assertLess(x_left, x_mid)
        self.assertLess(x_mid, x_right)
        self.assertGreaterEqual(x_left, 0.0)
        self.assertLessEqual(x_right, 1280 - 405)

        filt = framer.build_shot_crop_filter("SCENE_TEST_SHOT_001")
        self.assertTrue(filt.startswith("crop=w=405:h=720:x='"))
        self.assertTrue(filt.endswith("':y=0"))
        self.assertIn("if(lt(t,", filt)

    def test_crop_x_decreases_when_character_moves_right_to_left(self):
        state = _make_state([
            ("SCENE_TEST_SHOT_001", 0.0, 2.0, [(0.0, 1.2), (1.0, 0.0), (2.0, -1.2)]),
        ])
        framer = self.se.DynamicAutoFramer(state, source_width=1280, source_height=720, target_aspect="9:16")
        x_start = framer.world_x_to_crop_x(1.2)
        x_end = framer.world_x_to_crop_x(-1.2)
        self.assertGreater(x_start, x_end)

        kfs = framer.extract_shot_keyframes(state["tracks"]["shots"][0])
        crop_vals = [framer.world_x_to_crop_x(wx) for _, wx in kfs]
        self.assertEqual(crop_vals, sorted(crop_vals, reverse=True))

    def test_tiktok_subtitle_style_and_crop_order(self):
        sub_filt = self.rend.build_subtitle_filter("/tmp/test.srt", style="tiktok")
        self.assertIsNotNone(sub_filt)
        self.assertIn("force_style=", sub_filt)
        self.assertIn("FontSize=", sub_filt)
        self.assertIn("Bold=1", sub_filt)

        cmd = self.rend.build_editorial_concat_cmd(
            "ffmpeg",
            [Path("/tmp/s1.mp4")],
            [{"shot_id": "S1", "duration_sec": 2.0}],
            Path("/tmp/out.mp4"),
            24,
            concat_txt=Path("/tmp/concat.txt"),
            srt_path=Path("/tmp/test.srt"),
            crop_filter="crop=w=405:h=720:x='437.5':y=0",
            subtitle_style="tiktok",
        )
        vf_idx = cmd.index("-vf") + 1
        vf_val = cmd[vf_idx]
        self.assertIn("crop=w=405:h=720", vf_val)
        self.assertIn("subtitles=", vf_val)
        self.assertLess(vf_val.index("crop="), vf_val.index("subtitles="))

    def test_cli_export_social_script_only_on_composed_scene002(self):
        with tempfile.TemporaryDirectory() as tmp:
            scene_dir = Path(tmp) / "SCENE_002"
            res_c = subprocess.run(
                [sys.executable, str(CLI_PATH), "compose", str(SCRIPT02_PATH), "--output-dir", str(scene_dir)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_c.returncode, 0, res_c.stderr)
            state_path = scene_dir / "sequence-state.json"

            social_dir = Path(tmp) / "social_out"
            res_s = subprocess.run(
                [
                    sys.executable,
                    str(CLI_PATH),
                    "export-social",
                    str(state_path),
                    "--format",
                    "9:16",
                    "--output-dir",
                    str(social_dir),
                    "--script-only",
                    "--bo-qua-duyet",
                ],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_s.returncode, 0, res_s.stderr)
            self.assertIn("EXPORT-SOCIAL:", res_s.stdout)
            self.assertTrue((social_dir / "social-export-report.json").is_file())
            self.assertTrue((scene_dir / "audio-manifest.json").is_file())
            self.assertTrue((scene_dir / "sequence-subtitles.srt").is_file())

            report = json.loads((social_dir / "social-export-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["format"], "9:16")
            self.assertEqual(report["crop_resolution"], [405, 720])
            self.assertIn("crop=w=405:h=720", report["crop_filter"])
            self.assertIn("SCENE_002_SHOT_002", report["shot_crop_filters"])


if __name__ == "__main__":
    unittest.main()
