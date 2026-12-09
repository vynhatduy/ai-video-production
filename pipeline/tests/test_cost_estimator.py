"""TDD unit tests for pipeline/cost_estimator.py (v3.6.0)."""

import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]
ESTIMATOR_PATH = REPO / "pipeline" / "cost_estimator.py"


def load_cost_estimator():
    spec = importlib.util.spec_from_file_location("cost_estimator", ESTIMATOR_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_manifest(dirpath: pathlib.Path, durations=(2.0, 3.0)) -> pathlib.Path:
    shots = [
        {
            "shot_id": f"SCENE_900_SHOT_{i + 1:03d}",
            "order": i + 1,
            "duration_sec": dur,
            "fps": 24,
            "frame_count": int(round(dur * 24)),
        }
        for i, dur in enumerate(durations)
    ]
    manifest = {
        "sequence_id": "SCENE_900",
        "model": "both",
        "models": ["kling", "wan"],
        "total_duration_sec": sum(durations),
        "shots": shots,
    }
    p = dirpath / "sequence-manifest.json"
    p.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return p


def _write_state(dirpath: pathlib.Path, durations=(2.0, 3.0), audio_timeline=None) -> pathlib.Path:
    shots = []
    cur = 0.0
    for i, dur in enumerate(durations):
        shots.append({
            "shot_id": f"SCENE_900_SHOT_{i + 1:03d}",
            "order": i + 1,
            "duration_sec": dur,
            "start_sec": cur,
            "end_sec": cur + dur,
        })
        cur += dur
    state = {
        "schema_version": "1.0.0",
        "sequence_id": "SCENE_900",
        "fps": 24,
        "total_duration_sec": sum(durations),
        "tracks": {
            "shots": shots,
            "audio_timeline": audio_timeline or [],
        },
    }
    p = dirpath / "sequence-state.json"
    p.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return p


class TestCostEstimator(unittest.TestCase):
    def test_estimate_manifest_kling_defaults(self):
        mod = load_cost_estimator()
        with tempfile.TemporaryDirectory() as tmp:
            mpath = _write_manifest(pathlib.Path(tmp), durations=(2.0, 3.0))
            with mock.patch.dict(os.environ, {}, clear=True):
                res = mod.estimate_sequence_cost(mpath, engine="kling", max_retries=2)

        self.assertEqual(res["engine"], "kling")
        self.assertEqual(res["shot_count"], 2)
        self.assertAlmostEqual(res["total_video_sec"], 5.0)
        bd = res["breakdown"]
        self.assertAlmostEqual(bd["video_usd"], round(5.0 * mod.DEFAULT_PRICING["kling_per_sec"], 4))
        self.assertAlmostEqual(bd["vision_qa_usd"], round(2 * mod.DEFAULT_PRICING["vision_qa_per_shot"], 4))
        self.assertEqual(bd["audio_usd"], 0.0)
        self.assertEqual(bd["lipsync_usd"], 0.0)
        expected_min = round(bd["video_usd"] + bd["vision_qa_usd"], 4)
        expected_max = round((bd["video_usd"] + bd["vision_qa_usd"]) * 3, 4)
        self.assertAlmostEqual(res["estimated_min_usd"], expected_min)
        self.assertAlmostEqual(res["estimated_max_usd"], expected_max)
        self.assertAlmostEqual(
            res["estimated_eta_sec"],
            round(5.0 * mod.DEFAULT_PRICING["eta_sec_per_video_sec"], 2),
        )
        self.assertIn("KLING_API_KEY", res["missing_api_keys"])
        self.assertIn("LLM_API_KEY", res["missing_api_keys"])

    def test_estimate_with_lipsync_bgm_and_audio_cues(self):
        mod = load_cost_estimator()
        audio_timeline = [
            {"audio_id": "AUD_001", "track_type": "tts", "shot_id": "SCENE_900_SHOT_001", "start_sec": 0.0, "end_sec": 2.0},
            {"audio_id": "AUD_002", "track_type": "foley", "shot_id": "SCENE_900_SHOT_002", "start_sec": 2.0, "end_sec": 3.0},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            spath = _write_state(pathlib.Path(tmp), durations=(2.0, 3.0), audio_timeline=audio_timeline)
            env = {
                "WAN_API_KEY": "wan-ok",
                "LLM_API_KEY": "llm-ok",
                "OPENAI_API_KEY": "oai-ok",
            }
            with mock.patch.dict(os.environ, env, clear=True):
                res = mod.estimate_sequence_cost(
                    spath,
                    engine="wan",
                    enable_vision_qa=True,
                    enable_lipsync=True,
                    enable_bgm=True,
                    max_retries=1,
                )

        self.assertEqual(res["engine"], "wan")
        bd = res["breakdown"]
        self.assertAlmostEqual(bd["video_usd"], round(5.0 * mod.DEFAULT_PRICING["wan_per_sec"], 4))
        self.assertAlmostEqual(bd["lipsync_usd"], round(2.0 * mod.DEFAULT_PRICING["lipsync_per_sec"], 4))
        expected_audio = round(
            mod.DEFAULT_PRICING["tts_per_cue"]
            + mod.DEFAULT_PRICING["sfx_per_cue"]
            + mod.DEFAULT_PRICING["bgm_per_track"],
            4,
        )
        self.assertAlmostEqual(bd["audio_usd"], expected_audio)
        self.assertNotIn("WAN_API_KEY", res["missing_api_keys"])
        self.assertNotIn("LLM_API_KEY", res["missing_api_keys"])
        self.assertNotIn("OPENAI_API_KEY", res["missing_api_keys"])
        self.assertIn("LIPSYNC_API_KEY", res["missing_api_keys"])
        self.assertIn("MUSIC_API_KEY", res["missing_api_keys"])
        self.assertIn("ELEVENLABS_API_KEY", res["missing_api_keys"])

    def test_vision_qa_disabled_has_zero_qa_and_no_retry_multiplier(self):
        mod = load_cost_estimator()
        with tempfile.TemporaryDirectory() as tmp:
            mpath = _write_manifest(pathlib.Path(tmp), durations=(4.0,))
            with mock.patch.dict(os.environ, {"KLING_API_KEY": "ok"}, clear=True):
                res = mod.estimate_sequence_cost(
                    mpath,
                    engine="kling",
                    enable_vision_qa=False,
                    enable_lipsync=False,
                    enable_bgm=False,
                    max_retries=3,
                )
        self.assertEqual(res["breakdown"]["vision_qa_usd"], 0.0)
        self.assertEqual(res["estimated_min_usd"], res["estimated_max_usd"])
        self.assertEqual(res["missing_api_keys"], [])

    def test_pricing_override_dict_and_json_file(self):
        mod = load_cost_estimator()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = pathlib.Path(tmp)
            mpath = _write_manifest(tmp_dir, durations=(2.0,))
            res_dict = mod.estimate_sequence_cost(
                mpath,
                engine="kling",
                enable_vision_qa=False,
                pricing_override={"kling_per_sec": 0.50},
            )
            self.assertAlmostEqual(res_dict["breakdown"]["video_usd"], 1.0)

            pricing_file = tmp_dir / "pricing.json"
            pricing_file.write_text(json.dumps({"kling_per_sec": 0.25}), encoding="utf-8")
            res_file = mod.estimate_sequence_cost(
                mpath,
                engine="kling",
                enable_vision_qa=False,
                pricing_override=pricing_file,
            )
            self.assertAlmostEqual(res_file["breakdown"]["video_usd"], 0.5)

    def test_cli_estimate_command_json_and_text(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            mpath = _write_manifest(pathlib.Path(tmp), durations=(2.0, 3.0))
            res = subprocess.run(
                [
                    sys.executable,
                    str(REPO / "cli.py"),
                    "estimate",
                    str(mpath),
                    "--engine",
                    "kling",
                    "--lip-sync",
                    "--bgm",
                    "--max-retries",
                    "2",
                    "--json",
                ],
                capture_output=True,
                text=True,
            )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["engine"], "kling")
        self.assertEqual(data["shot_count"], 2)
        self.assertGreater(data["estimated_max_usd"], data["estimated_min_usd"])
        self.assertGreater(data["breakdown"]["lipsync_usd"], 0.0)
        self.assertGreater(data["breakdown"]["audio_usd"], 0.0)

    def test_estimate_cloud_openai_single_key_no_missing_keys(self):
        mod = load_cost_estimator()
        audio_timeline = [
            {"audio_id": "AUD_001", "track_type": "tts", "shot_id": "SCENE_900_SHOT_001", "start_sec": 0.0, "end_sec": 2.0},
            {"audio_id": "AUD_002", "track_type": "sfx", "shot_id": "SCENE_900_SHOT_002", "start_sec": 2.0, "end_sec": 3.0},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            spath = _write_state(pathlib.Path(tmp), durations=(2.0, 3.0), audio_timeline=audio_timeline)
            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-only-one-key"}, clear=True):
                res = mod.estimate_sequence_cost(
                    spath,
                    engine="cloud_openai",
                    enable_vision_qa=True,
                    enable_bgm=True,
                    enable_lipsync=False,
                    max_retries=1,
                )
        self.assertEqual(res["engine"], "openai_sora")
        self.assertEqual(res["missing_api_keys"], [])
        self.assertAlmostEqual(
            res["breakdown"]["video_usd"],
            round(5.0 * mod.DEFAULT_PRICING["openai_sora_per_sec"], 4),
        )


if __name__ == "__main__":
    unittest.main()
