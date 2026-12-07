#!/usr/bin/env python3
"""TDD tests for NLE Exporter (v2.5.0 - FCP 7 XML)."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
NLE_PATH = REPO_ROOT / "pipeline" / "nle_exporter.py"
CLI_PATH = REPO_ROOT / "cli.py"


def _load_nle():
    spec = importlib.util.spec_from_file_location("nle_exporter", NLE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sample_state() -> dict:
    return {
        "schema_version": "1.0",
        "sequence_id": "SCENE_TEST",
        "fps": 24,
        "total_frames": 72,
        "total_duration_sec": 3.0,
        "tracks": {
            "shots": [
                {
                    "shot_id": "SCENE_TEST_SHOT_001",
                    "order": 1,
                    "start_frame": 0,
                    "end_frame": 48,
                    "start_sec": 0.0,
                    "end_sec": 2.0,
                    "blueprint_ref": "shot-001.blueprint.json",
                    "blueprint": {},
                },
                {
                    "shot_id": "SCENE_TEST_SHOT_002",
                    "order": 2,
                    "start_frame": 48,
                    "end_frame": 72,
                    "start_sec": 2.0,
                    "end_sec": 3.0,
                    "blueprint_ref": "shot-002.blueprint.json",
                    "blueprint": {},
                },
            ],
            "handoffs": [],
            "audio_timeline": [
                {
                    "audio_id": "aud_tts_001",
                    "track_type": "tts",
                    "shot_id": "SCENE_TEST_SHOT_001",
                    "start_sec": 0.5,
                    "end_sec": 1.5,
                    "asset_path": "audio/aud_tts_001.wav",
                },
                {
                    "audio_id": "aud_foley_001",
                    "track_type": "foley",
                    "shot_id": "SCENE_TEST_SHOT_001",
                    "start_sec": 1.0,
                    "end_sec": 2.0,
                    "asset_path": "audio/aud_foley_001.wav",
                },
                {
                    "audio_id": "aud_bgm_001",
                    "track_type": "bgm",
                    "shot_id": None,
                    "start_sec": 0.0,
                    "end_sec": 3.0,
                    "asset_path": "audio/aud_bgm_001.wav",
                },
            ],
        },
    }


class TestNLEExporter(unittest.TestCase):
    def test_export_nle_xml_structure_and_timings(self):
        nle = _load_nle()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "nle"
            summary = nle.export_nle_xml(_sample_state(), out_dir)
            xml_file = Path(summary["xml_path"])
            self.assertTrue(xml_file.is_file())
            self.assertEqual(xml_file.name, "sequence-project.xml")

            tree = ET.parse(xml_file)
            root = tree.getroot()
            self.assertEqual(root.tag, "xmeml")

            seq = root.find("sequence")
            self.assertIsNotNone(seq)
            self.assertEqual(seq.findtext("name"), "SCENE_TEST")
            self.assertEqual(seq.findtext("duration"), "72")
            self.assertEqual(seq.findtext("rate/timebase"), "24")

            # Video tracks V1 & V2
            v_tracks = seq.findall("media/video/track")
            self.assertEqual(len(v_tracks), 2)
            v_clips = v_tracks[0].findall("clipitem")
            self.assertEqual(len(v_clips), 2)
            self.assertEqual(v_clips[0].findtext("name"), "SCENE_TEST_SHOT_001")
            self.assertEqual(v_clips[0].findtext("start"), "0")
            self.assertEqual(v_clips[0].findtext("end"), "48")
            self.assertEqual(v_clips[1].findtext("name"), "SCENE_TEST_SHOT_002")
            self.assertEqual(v_clips[1].findtext("start"), "48")
            self.assertEqual(v_clips[1].findtext("end"), "72")

            # Audio tracks A1 (tts), A2 (foley/sfx), A3 (bgm)
            a_tracks = seq.findall("media/audio/track")
            self.assertEqual(len(a_tracks), 3)

            a1_clips = a_tracks[0].findall("clipitem")
            self.assertEqual(len(a1_clips), 1)
            self.assertEqual(a1_clips[0].findtext("name"), "aud_tts_001")
            self.assertEqual(a1_clips[0].findtext("start"), "12")  # 0.5 * 24
            self.assertEqual(a1_clips[0].findtext("end"), "36")    # 1.5 * 24

            a2_clips = a_tracks[1].findall("clipitem")
            self.assertEqual(len(a2_clips), 1)
            self.assertEqual(a2_clips[0].findtext("name"), "aud_foley_001")
            self.assertEqual(a2_clips[0].findtext("start"), "24")  # 1.0 * 24
            self.assertEqual(a2_clips[0].findtext("end"), "48")    # 2.0 * 24

            a3_clips = a_tracks[2].findall("clipitem")
            self.assertEqual(len(a3_clips), 1)
            self.assertEqual(a3_clips[0].findtext("name"), "aud_bgm_001")
            self.assertEqual(a3_clips[0].findtext("start"), "0")
            self.assertEqual(a3_clips[0].findtext("end"), "72")

    def test_cli_export_nle_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            state_file = tmp_dir / "sequence-state.json"
            state_file.write_text(json.dumps(_sample_state()), encoding="utf-8")
            out_dir = tmp_dir / "nle-out"
            res = subprocess.run(
                [sys.executable, str(CLI_PATH), "export-nle", str(state_file), "-o", str(out_dir)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue((out_dir / "sequence-project.xml").is_file())

    def test_v2_b_roll_track_allocation(self):
        nle = _load_nle()
        state = _sample_state()
        state["tracks"]["shots"][0]["track_level"] = "V1"
        state["tracks"]["shots"][1]["track_level"] = "V1"
        state["tracks"]["shots"].append({
            "shot_id": "SCENE_TEST_SHOT_902",
            "order": 2,
            "start_frame": 48,
            "end_frame": 72,
            "start_sec": 2.0,
            "end_sec": 3.0,
            "track_level": "V2",
            "master_shot_id": "SCENE_TEST_SHOT_002",
            "blueprint_ref": "shot-002-broll.blueprint.json",
            "blueprint": {},
        })
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            state_file = tmp_dir / "sequence-state.json"
            state_file.write_text(json.dumps(state), encoding="utf-8")
            out_dir = tmp_dir / "nle-out"
            res = nle.export_nle_xml(state_file, out_dir)
            self.assertEqual(res["video_tracks"], 2)
            self.assertEqual(res["v1_clips"], 2)
            self.assertEqual(res["v2_clips"], 1)

            root = ET.parse(res["xml_path"]).getroot()
            v_tracks = root.findall("sequence/media/video/track")
            self.assertGreaterEqual(len(v_tracks), 2)
            v1_clips = v_tracks[0].findall("clipitem")
            v2_clips = v_tracks[1].findall("clipitem")
            self.assertEqual(len(v1_clips), 2)
            self.assertEqual(len(v2_clips), 1)
            self.assertEqual(v2_clips[0].findtext("name"), "SCENE_TEST_SHOT_902")
            self.assertEqual(v2_clips[0].findtext("start"), "48")
            self.assertEqual(v2_clips[0].findtext("end"), "72")
            self.assertEqual(v2_clips[0].findtext("start"), v1_clips[1].findtext("start"))
            self.assertEqual(v2_clips[0].findtext("end"), v1_clips[1].findtext("end"))

    def test_cross_dissolve_emits_transitionitem_and_preserves_jl_cut_audio(self):
        nle = _load_nle()
        state = _sample_state()
        state["tracks"]["shots"][0]["transition"] = {
            "type": "cross_dissolve",
            "duration_sec": 0.25,
        }
        # Audio cue on shot 2 with J-Cut lead (starts at 1.5s, before shot 2 at 2.0s)
        # and L-Cut trail (ends at 3.0s).
        state["tracks"]["audio_timeline"][0]["start_sec"] = 1.5
        state["tracks"]["audio_timeline"][0]["end_sec"] = 2.75
        state["tracks"]["audio_timeline"][0]["j_cut_lead_sec"] = 0.5
        state["tracks"]["audio_timeline"][0]["l_cut_trail_sec"] = 0.25

        with tempfile.TemporaryDirectory() as tmp:
            res = nle.export_nle_xml(state, Path(tmp) / "nle")
            root = ET.parse(res["xml_path"]).getroot()
            v1_track = root.findall("sequence/media/video/track")[0]
            transitions = v1_track.findall("transitionitem")
            self.assertEqual(len(transitions), 1)
            tr = transitions[0]
            self.assertEqual(tr.findtext("name"), "Cross Dissolve")
            self.assertEqual(tr.findtext("alignment"), "center")
            self.assertEqual(tr.findtext("duration"), "6")  # 0.25 * 24

            a1_clip = root.findall("sequence/media/audio/track")[0].findall("clipitem")[0]
            self.assertEqual(a1_clip.findtext("start"), "36")  # 1.5 * 24
            self.assertEqual(a1_clip.findtext("end"), "66")    # 2.75 * 24

    def test_auto_ducking_generates_four_bgm_keyframes_around_tts(self):
        nle = _load_nle()
        state = _sample_state()
        state["global_locks"] = {
            "characters": [],
            "environment_id": None,
            "lighting_preset": None,
            "audio_mix_settings": {
                "enable_auto_ducking": True,
                "ducking_attenuation_db": -12.0,
                "ducking_attack_sec": 0.2,
                "ducking_release_sec": 0.5,
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            res = nle.export_nle_xml(state, Path(tmp) / "nle")
            root = ET.parse(res["xml_path"]).getroot()
            a3_track = root.findall("sequence/media/audio/track")[2]
            bgm_clip = a3_track.find("clipitem")
            self.assertIsNotNone(bgm_clip)
            effect = bgm_clip.find("filter/effect")
            self.assertIsNotNone(effect)
            self.assertEqual(effect.findtext("name"), "Audio Levels")
            kfs = effect.findall("parameter/keyframe")
            self.assertEqual(len(kfs), 4)
            whens = [int(kf.findtext("when")) for kf in kfs]
            vals = [float(kf.findtext("value")) for kf in kfs]
            self.assertEqual(whens, [7, 12, 36, 48])
            self.assertAlmostEqual(vals[0], 1.0, places=3)
            self.assertAlmostEqual(vals[1], 0.2512, places=3)
            self.assertAlmostEqual(vals[2], 0.2512, places=3)
            self.assertAlmostEqual(vals[3], 1.0, places=3)

    def test_auto_ducking_disabled_emits_no_bgm_keyframes(self):
        nle = _load_nle()
        state = _sample_state()
        state["global_locks"] = {
            "characters": [],
            "environment_id": None,
            "lighting_preset": None,
            "audio_mix_settings": {
                "enable_auto_ducking": False,
                "ducking_attenuation_db": -12.0,
                "ducking_attack_sec": 0.2,
                "ducking_release_sec": 0.5,
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            res = nle.export_nle_xml(state, Path(tmp) / "nle")
            root = ET.parse(res["xml_path"]).getroot()
            a3_track = root.findall("sequence/media/audio/track")[2]
            bgm_clip = a3_track.find("clipitem")
            self.assertIsNone(bgm_clip.find("filter/effect/parameter/keyframe"))


if __name__ == "__main__":
    unittest.main()
