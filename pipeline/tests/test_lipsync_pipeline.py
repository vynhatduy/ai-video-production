"""TDD tests for Audio-Driven Lip-Sync pipeline integration (v3.4.0)."""

import importlib.util
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    path = REPO / rel
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_manifest_and_audio(tmp_dir: pathlib.Path, *, with_tts_shot2: bool = True):
    """Create a minimal 2-shot manifest, sequence-state, and audio-manifest."""
    shot1_rp = tmp_dir / "shot-001.render-payload.json"
    shot2_rp = tmp_dir / "shot-002.render-payload.json"
    for rp, sid in ((shot1_rp, "SCENE_001_SHOT_001"), (shot2_rp, "SCENE_001_SHOT_002")):
        rp.write_text(json.dumps({
            "shot_id": sid,
            "duration_sec": 1.0,
            "fps": 24,
            "frame_count": 24,
            "resolution": {"width": 64, "height": 64},
            "phases": [{"phase_id": "p1", "start_frame": 0, "end_frame": 23, "prompt": "standing"}],
        }), encoding="utf-8")

    manifest_path = tmp_dir / "sequence-manifest.json"
    manifest = {
        "sequence_id": "SCENE_001",
        "overall_status": "PASS",
        "models": ["kling"],
        "total_frames": 48,
        "total_duration_sec": 2.0,
        "shots": [
            {
                "shot_id": "SCENE_001_SHOT_001",
                "order": 1,
                "duration_sec": 1.0,
                "fps": 24,
                "frame_count": 24,
                "render_payload_path": str(shot1_rp),
                "request_paths": {"kling": str(tmp_dir / "shot-001.kling-request.json")},
            },
            {
                "shot_id": "SCENE_001_SHOT_002",
                "order": 2,
                "duration_sec": 1.0,
                "fps": 24,
                "frame_count": 24,
                "render_payload_path": str(shot2_rp),
                "request_paths": {"kling": str(tmp_dir / "shot-002.kling-request.json")},
            },
        ],
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    for idx, sid in ((1, "SCENE_001_SHOT_001"), (2, "SCENE_001_SHOT_002")):
        (tmp_dir / f"shot-00{idx}.kling-request.json").write_text(json.dumps({
            "model": "kling",
            "shot_id": sid,
            "duration_sec": 1.0,
            "fps": 24,
            "frame_count": 24,
            "segments": [{"start_frame": 0, "end_frame": 23, "prompt": "test"}],
            "camera_control": {"type": "static"},
            "negative_prompt": "blur",
        }), encoding="utf-8")

    audio_dir = tmp_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    tts_wav = audio_dir / "tts_002.wav"
    if with_tts_shot2:
        tts_wav.write_bytes(b"RIFF_FAKE_WAV")
    master_wav = audio_dir / "master-audio.wav"
    master_wav.write_bytes(b"RIFF_MASTER_WAV")

    cues = []
    if with_tts_shot2:
        cues.append({
            "audio_id": "tts_002",
            "track_type": "tts",
            "shot_id": "SCENE_001_SHOT_002",
            "start_sec": 1.0,
            "end_sec": 2.0,
            "tts_text": "Xin chào mọi người!",
            "asset_path": "audio/tts_002.wav",
            "wav_path": "audio/tts_002.wav",
        })

    audio_manifest_path = tmp_dir / "audio-manifest.json"
    audio_manifest_path.write_text(json.dumps({
        "sequence_id": "SCENE_001",
        "master_wav_path": "audio/master-audio.wav",
        "total_duration_sec": 2.0,
        "cues": cues,
    }), encoding="utf-8")

    state_path = tmp_dir / "sequence-state.json"
    state_path.write_text(json.dumps({
        "sequence_id": "SCENE_001",
        "fps": 24,
        "total_frames": 48,
        "total_duration_sec": 2.0,
        "global_locks": {
            "color_grade": {"contrast": 1.1, "saturation": 1.05, "warmth": 0.0}
        },
        "tracks": {
            "shots": [
                {"shot_id": "SCENE_001_SHOT_001", "order": 1, "start_sec": 0.0, "duration_sec": 1.0},
                {"shot_id": "SCENE_001_SHOT_002", "order": 2, "start_sec": 1.0, "duration_sec": 1.0},
            ],
            "audio_timeline": cues,
        },
    }), encoding="utf-8")

    return manifest_path, state_path, audio_manifest_path, tts_wav


class TestLipSyncPipelineIntegration(unittest.TestCase):
    def test_ffmpeg_renderer_routes_tts_shot_through_lipsync_before_post_filters(self):
        rend = _load("ffmpeg_local_renderer", "pipeline/ffmpeg_local_renderer.py")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            manifest_path, _, audio_manifest_path, tts_wav = _make_manifest_and_audio(tmp_p)
            out_dir = tmp_p / "video"
            (tmp_p / "sequence-subtitles.srt").write_text(
                "1\n00:00:01,000 --> 00:00:02,000\nXin chào mọi người!\n",
                encoding="utf-8",
            )

            recorded_cmds = []

            def fake_runner(cmd, **kwargs):
                recorded_cmds.append(list(cmd))
                # Create output mp4 when ffmpeg encode/concat/mux runs
                if cmd and "ffmpeg" in str(cmd[0]):
                    out_target = pathlib.Path(cmd[-1])
                    out_target.parent.mkdir(parents=True, exist_ok=True)
                    out_target.write_bytes(b"FAKE_MP4")
                res = mock.MagicMock()
                res.returncode = 0
                res.stdout = '{"streams":[{"codec_type":"video","width":64,"height":64,"r_frame_rate":"24/1","pix_fmt":"yuv420p","nb_frames":"24","duration":"1.0"}]}'
                res.stderr = ""
                return res

            fake_lipsync = mock.MagicMock()

            def fake_sync(video_path, audio_path, output_path=None, api_key=None):
                out = pathlib.Path(output_path)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(b"LIPSYNCED_MP4")
                return out

            fake_lipsync.sync.side_effect = fake_sync

            report = rend.render(
                manifest_path,
                out_dir,
                skip_approval=True,
                runner=fake_runner,
                which=lambda name: name,
                audio_manifest=audio_manifest_path,
                lip_sync=True,
                lipsync_client=fake_lipsync,
            )

            # Only shot 002 has TTS -> sync called once with shot-002.mp4 and tts_002.wav
            fake_lipsync.sync.assert_called_once()
            call_args = fake_lipsync.sync.call_args
            self.assertEqual(pathlib.Path(call_args.args[0]), out_dir / "shot-002.mp4")
            self.assertEqual(pathlib.Path(call_args.args[1]), tts_wav)

            # Verify concat.txt & report point to _lipsync.mp4
            concat_txt = (out_dir / "concat.txt").read_text(encoding="utf-8")
            self.assertIn("shot-001.mp4", concat_txt)
            self.assertIn("SCENE_001_SHOT_002_lipsync.mp4", concat_txt)
            self.assertNotIn("shot-002.mp4", concat_txt)

            self.assertTrue(report["lip_sync"]["enabled"])
            self.assertEqual(report["lip_sync"]["synced_shots"], ["SCENE_001_SHOT_002"])
            self.assertFalse(report["shots"][0].get("lip_sync_applied", False))
            self.assertTrue(report["shots"][1].get("lip_sync_applied", False))

    def test_cloud_render_executor_applies_lipsync_when_enabled(self):
        exec_mod = _load("render_executor", "pipeline/render_executor.py")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            manifest_path, _, _, tts_wav = _make_manifest_and_audio(tmp_p)
            out_dir = tmp_p / "video"

            fake_client = mock.MagicMock()
            fake_client.submit_task.side_effect = ["t1", "t2"]
            fake_client.poll_task_status.return_value = {
                "status": "completed",
                "progress": 100,
                "video_url": "https://cdn.example.com/v.mp4",
            }
            fake_client.download_video.side_effect = lambda url, path: pathlib.Path(path).write_bytes(b"CLOUD_RAW")

            fake_lipsync = mock.MagicMock()

            def fake_sync(video_path, audio_path, output_path=None, api_key=None):
                out = pathlib.Path(output_path)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(b"CLOUD_LIPSYNCED")
                return out

            fake_lipsync.sync.side_effect = fake_sync

            vb = exec_mod._load_visual_bridge()
            qa = exec_mod._load_vision_qa()

            def _fake_extract(video_path, output_image_path):
                p = pathlib.Path(output_image_path)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"\x89PNG\r\n\x1a\nFAKE_LAST_FRAME")
                return {
                    "image_path": str(p),
                    "sha256": "deadbeef" * 8,
                    "source_video": str(video_path),
                }

            with (
                mock.patch.object(vb, "extract_last_frame", side_effect=_fake_extract),
                mock.patch.object(exec_mod, "_load_visual_bridge", return_value=vb),
                mock.patch.object(qa, "load_llm_config", return_value={}),
                mock.patch.object(exec_mod, "_load_vision_qa", return_value=qa),
            ):
                report = exec_mod.execute_cloud_render(
                    manifest_path,
                    engine="cloud_kling",
                    output_dir=out_dir,
                    api_key="kling-key",
                    client=fake_client,
                    poll_interval=0.0,
                    lip_sync=True,
                    lipsync_client=fake_lipsync,
                )

            self.assertEqual(report["overall_status"], "PASS")
            fake_lipsync.sync.assert_called_once()
            self.assertEqual(pathlib.Path(fake_lipsync.sync.call_args.args[1]), tts_wav)

            shots_by_id = {s["shot_id"]: s for s in report["shots"]}
            self.assertFalse(shots_by_id["SCENE_001_SHOT_001"]["lip_sync_applied"])
            self.assertTrue(shots_by_id["SCENE_001_SHOT_002"]["lip_sync_applied"])
            self.assertTrue(shots_by_id["SCENE_001_SHOT_002"]["local_video_path"].endswith("SCENE_001_SHOT_002_lipsync.mp4"))
            self.assertTrue(report["lip_sync"]["enabled"])
            self.assertEqual(report["lip_sync"]["synced_shots"], ["SCENE_001_SHOT_002"])

    def test_cli_parses_lip_sync_flag_on_run_and_export_social(self):
        cli_mod = _load("cli", "cli.py")
        parser = cli_mod.build_parser()

        args_run = parser.parse_args(["run", "scene.script.json", "--lip-sync"])
        self.assertTrue(args_run.lip_sync)

        args_soc = parser.parse_args(["export-social", "sequence-state.json", "--lip-sync"])
        self.assertTrue(args_soc.lip_sync)


if __name__ == "__main__":
    unittest.main()
