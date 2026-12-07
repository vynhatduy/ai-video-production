"""TDD RED: pipeline/ffmpeg_local_renderer.py.

Covers: approval gate (missing file, sha256 mismatch, change of manifest),
ffmpeg missing -> script only, per-shot frames (count = manifest, reuse of
existing frames), concat decision (copy vs re-encode when parameters differ),
the standalone render script, and the report. ffmpeg/ffprobe are FAKED, so the
suite runs without ffmpeg installed.
"""

import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import video_fixture  # noqa: E402

REPO = HERE.parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tl = load("sequence_timeline", "pipeline/sequence_timeline.py")
rend = load("ffmpeg_local_renderer", "pipeline/ffmpeg_local_renderer.py")


class FakeFfmpeg:
    """Records commands; 'encodes' by writing a marker file; answers ffprobe."""

    def __init__(self, probe_overrides=None):
        self.calls = []
        self.probe_overrides = probe_overrides or {}

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        if pathlib.Path(cmd[0]).name == "ffprobe":
            path = pathlib.Path(cmd[-1])
            info = {"codec_name": "h264", "width": 1280, "height": 720, "pix_fmt": "yuv420p",
                    "r_frame_rate": "10/1", "nb_frames": "0", "duration": "0"}
            info.update(self.probe_overrides.get(path.name, {}))
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"streams": [info]}), "")
        out = pathlib.Path(cmd[-1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake-mp4")
        return subprocess.CompletedProcess(cmd, 0, "", "")


def which_both(name):
    return f"/usr/bin/{name}" if name in ("ffmpeg", "ffprobe") else None


def which_none(name):
    return None


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.manifest = video_fixture.write_sequence(self.dir)
        self.out = self.dir / "video"


class ApprovalTests(Base):
    def test_missing_approval_file_blocks(self):
        ok, reason = rend.check_approval(self.manifest)
        self.assertFalse(ok)
        self.assertIn("preview-approved.json", reason)

    def test_approve_then_ok_and_records_sha256(self):
        path = rend.approve(self.manifest)
        self.assertEqual(path.name, "preview-approved.json")
        data = json.loads(path.read_text())
        self.assertEqual(data["manifest_sha256"], tl.sha256_file(self.manifest))
        self.assertTrue(rend.check_approval(self.manifest)[0])

    def test_manifest_change_invalidates_approval(self):
        rend.approve(self.manifest)
        data = json.loads(self.manifest.read_text())
        data["sequence_id"] = "CHANGED"
        self.manifest.write_text(json.dumps(data))
        ok, reason = rend.check_approval(self.manifest)
        self.assertFalse(ok)
        self.assertIn("sha256", reason)

    def test_corrupt_approval_file_blocks(self):
        (self.dir / "preview-approved.json").write_text("{not json")
        self.assertFalse(rend.check_approval(self.manifest)[0])

    def test_render_refuses_without_approval(self):
        with self.assertRaises(rend.ApprovalError):
            rend.render(self.manifest, self.out, runner=FakeFfmpeg(), which=which_both)

    def test_skip_approval_warns_and_proceeds(self):
        report = rend.render(self.manifest, self.out, skip_approval=True, runner=FakeFfmpeg(), which=which_both)
        self.assertTrue(any("BO QUA DUYET" in w.upper() for w in report["warnings"]))
        self.assertEqual(report["status"], "rendered")


class FfmpegDetectionTests(Base):
    def test_without_ffmpeg_only_script_and_clear_message(self):
        rend.approve(self.manifest)
        fake = FakeFfmpeg()
        report = rend.render(self.manifest, self.out, runner=fake, which=which_none)
        self.assertEqual(report["status"], "script_only")
        self.assertIn("ffmpeg", report["message"].lower())
        self.assertEqual(fake.calls, [])  # nothing executed
        self.assertTrue((self.dir / "render_local_ffmpeg.sh").is_file())

    def test_script_only_flag_never_runs_ffmpeg(self):
        fake = FakeFfmpeg()
        report = rend.render(self.manifest, self.out, script_only=True, runner=fake, which=which_both)
        self.assertEqual(report["status"], "script_only")
        self.assertEqual(fake.calls, [])
        self.assertFalse(report["approved"])  # script allowed without approval, but it will refuse to run


class FramesTests(Base):
    def test_frames_count_follows_manifest_and_size_from_manifest(self):
        from PIL import Image

        m = video_fixture.write_sequence(self.dir / "r", manifest_extra={"resolution": "320x180"})
        rend.render(m, self.dir / "r" / "video", script_only=True, runner=FakeFfmpeg(), which=which_both)
        for name, n in (("shot-001", 10), ("shot-002", 5)):
            files = sorted((self.dir / "r" / "video" / "frames" / name).glob("frame_*.png"))
            self.assertEqual(len(files), n)
            self.assertEqual(files[0].name, "frame_0000.png")
            with Image.open(files[0]) as im:
                self.assertEqual(im.size, (320, 180))

    def test_default_resolution_1280x720(self):
        from PIL import Image

        rend.render(self.manifest, self.out, script_only=True, runner=FakeFfmpeg(), which=which_both)
        with Image.open(self.out / "frames/shot-001/frame_0000.png") as img:
            self.assertEqual(img.size, (1280, 720))

    def test_frames_show_the_door_angle_change(self):
        from PIL import ImageChops, Image

        rend.render(self.manifest, self.out, script_only=True, runner=FakeFfmpeg(), which=which_both)
        with Image.open(self.out / "frames/shot-001/frame_0000.png") as ia, Image.open(self.out / "frames/shot-001/frame_0009.png") as ib:
            a, b = ia.convert("RGB"), ib.convert("RGB")
        self.assertIsNotNone(ImageChops.difference(a, b).getbbox())
        self.assertIsNotNone(a.getbbox())

    def test_existing_complete_frame_dir_is_reused_not_redrawn(self):
        rend.render(self.manifest, self.out, script_only=True, runner=FakeFfmpeg(), which=which_both)
        first = self.out / "frames/shot-001/frame_0003.png"
        first.write_bytes(first.read_bytes() + b"MARK")  # detect a redraw
        report = rend.render(self.manifest, self.out, script_only=True, runner=FakeFfmpeg(), which=which_both)
        self.assertTrue(first.read_bytes().endswith(b"MARK"))
        self.assertTrue(all(s["frames_reused"] for s in report["shots"]))

    def test_incomplete_frame_dir_is_redrawn(self):
        rend.render(self.manifest, self.out, script_only=True, runner=FakeFfmpeg(), which=which_both)
        (self.out / "frames/shot-002/frame_0004.png").unlink()
        report = rend.render(self.manifest, self.out, script_only=True, runner=FakeFfmpeg(), which=which_both)
        self.assertFalse(report["shots"][1]["frames_reused"])
        self.assertTrue((self.out / "frames/shot-002/frame_0004.png").is_file())


class RenderAndConcatTests(Base):
    def setUp(self):
        super().setUp()
        rend.approve(self.manifest)

    def test_encodes_each_shot_with_manifest_fps_then_concat_copy(self):
        rend.approve(self.manifest)
        fake = FakeFfmpeg()
        report = rend.render(self.manifest, self.out, runner=fake, which=which_both)
        encodes = [c for c in fake.calls if pathlib.Path(c[0]).name == "ffmpeg" and "-framerate" in c]
        self.assertEqual(len(encodes), 2)
        self.assertEqual(encodes[0][encodes[0].index("-framerate") + 1], "10")
        self.assertIn("libx264", encodes[0])
        self.assertIn("yuv420p", encodes[0])
        concat = [c for c in fake.calls if "concat" in c][0]
        self.assertIn("copy", concat)
        self.assertEqual(report["concat"]["mode"], "copy")
        self.assertTrue((self.out / "final-sequence.mp4").is_file())
        self.assertTrue(report["approved"])

    def test_concat_txt_lists_shots_in_manifest_order(self):
        rend.render(self.manifest, self.out, runner=FakeFfmpeg(), which=which_both)
        lines = (self.out / "concat.txt").read_text().splitlines()
        self.assertEqual(lines, ["file 'shot-001.mp4'", "file 'shot-002.mp4'"])

    def test_mismatched_parameters_switch_to_reencode_and_are_reported(self):
        fake = FakeFfmpeg(probe_overrides={"shot-002.mp4": {"width": 640, "height": 360}})
        report = rend.render(self.manifest, self.out, runner=fake, which=which_both)
        concat = [c for c in fake.calls if "concat" in c][0]
        self.assertNotIn("copy", concat)
        self.assertIn("libx264", concat)
        self.assertEqual(report["concat"]["mode"], "reencode")
        self.assertTrue(any("width" in r for r in report["concat"]["reasons"]))

    def test_codec_pix_fmt_and_fps_mismatches_are_each_detected(self):
        for key, value in (("codec_name", "hevc"), ("pix_fmt", "yuv444p"), ("r_frame_rate", "24/1")):
            fake = FakeFfmpeg(probe_overrides={"shot-002.mp4": {key: value}})
            report = rend.render(self.manifest, self.out, runner=fake, which=which_both)
            self.assertEqual(report["concat"]["mode"], "reencode", key)

    def test_without_ffprobe_uses_manifest_plan_and_says_so(self):
        def which_ffmpeg_only(name):
            return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

        report = rend.render(self.manifest, self.out, runner=FakeFfmpeg(), which=which_ffmpeg_only)
        self.assertEqual(report["concat"]["mode"], "copy")
        self.assertTrue(any("ffprobe" in n for n in report["warnings"]))

    def test_different_fps_between_shots_plans_reencode_without_ffprobe(self):
        m = video_fixture.write_sequence(self.dir / "mix")
        data = json.loads(m.read_text())
        data["shots"][1]["fps"] = 20
        data["shots"][1]["frame_count"] = 10
        data["total_frames"] = 20
        m.write_text(json.dumps(data))
        rend.approve(m)

        def only_ffmpeg(name):
            return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

        report = rend.render(m, self.dir / "mix" / "video", runner=FakeFfmpeg(), which=only_ffmpeg)
        self.assertEqual(report["concat"]["mode"], "reencode")

    def test_encode_failure_raises_with_stderr(self):
        def failing(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 1, "", "boom")

        with self.assertRaises(rend.RenderError) as ctx:
            rend.render(self.manifest, self.out, runner=failing, which=which_both)
        self.assertIn("boom", str(ctx.exception))

    def test_report_file_written_with_frame_totals_from_manifest(self):
        report = rend.render(self.manifest, self.out, runner=FakeFfmpeg(), which=which_both)
        saved = json.loads((self.out / "render-report.json").read_text())
        self.assertEqual(saved["total_frames"], 15)
        self.assertEqual([s["frame_count"] for s in saved["shots"]], [10, 5])
        self.assertEqual(report["total_frames"], 15)


class ScriptTests(Base):
    def test_script_is_standalone_safe_and_relative(self):
        rend.render(self.manifest, self.out, script_only=True, runner=FakeFfmpeg(), which=which_both)
        text = (self.dir / "render_local_ffmpeg.sh").read_text()
        self.assertTrue(text.startswith("#!/usr/bin/env bash"))
        self.assertIn("set -euo pipefail", text)
        self.assertLess(text.index("command -v ffmpeg"), text.index("-framerate"))  # ffmpeg checked first
        self.assertIn('cd "$(dirname "$0")"', text)
        self.assertNotIn(str(self.dir), text)  # no absolute paths
        self.assertIn("video/frames/shot-001/frame_%04d.png", text)
        self.assertIn("-framerate 10", text)
        self.assertIn("preview-approved.json", text)  # approval re-checked by the script
        self.assertIn("sha256", text)

    def test_script_is_executable(self):
        rend.render(self.manifest, self.out, script_only=True, runner=FakeFfmpeg(), which=which_both)
        self.assertTrue((self.dir / "render_local_ffmpeg.sh").stat().st_mode & 0o100)

    def test_script_planned_reencode_when_fps_differs(self):
        m = video_fixture.write_sequence(self.dir / "mix")
        data = json.loads(m.read_text())
        data["shots"][1]["fps"] = 20
        data["shots"][1]["frame_count"] = 10
        data["total_frames"] = 20
        m.write_text(json.dumps(data))
        rend.render(m, self.dir / "mix" / "video", script_only=True, runner=FakeFfmpeg(), which=which_both)
        text = (self.dir / "mix" / "render_local_ffmpeg.sh").read_text()
        self.assertNotIn("-c copy", text)

    def test_bash_syntax_check_if_bash_available(self):
        import shutil

        if not shutil.which("bash"):
            self.skipTest("no bash")
        rend.render(self.manifest, self.out, script_only=True, runner=FakeFfmpeg(), which=which_both)
        r = subprocess.run(["bash", "-n", str(self.dir / "render_local_ffmpeg.sh")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


class DecideConcatTests(unittest.TestCase):
    base = {"codec_name": "h264", "width": 1280, "height": 720, "pix_fmt": "yuv420p", "r_frame_rate": "24/1"}

    def test_identical_is_copy(self):
        mode, reasons = rend.decide_concat([self.base, dict(self.base)])
        self.assertEqual((mode, reasons), ("copy", []))

    def test_each_field_triggers_reencode(self):
        for k, v in (("codec_name", "vp9"), ("width", 1), ("height", 1), ("pix_fmt", "gray"), ("r_frame_rate", "30/1")):
            mode, reasons = rend.decide_concat([self.base, {**self.base, k: v}])
            self.assertEqual(mode, "reencode", k)
            self.assertTrue(any(k in r for r in reasons))

    def test_equivalent_fraction_strings_are_equal(self):
        mode, _ = rend.decide_concat([self.base, {**self.base, "r_frame_rate": "48/2"}])
        self.assertEqual(mode, "copy")


class ChmodPermissionTests(Base):
    """TDD RED: chmod tren file khong thuoc ve user hien tai (chu moma,
    shell chay quyen muse) gay PermissionError — render khong duoc fail
    vi loi nay, chi ghi warning (script van ghi duoc nho ACL)."""

    def test_chmod_permission_error_does_not_fail_render(self):
        from unittest import mock

        rend.approve(self.manifest)
        with mock.patch("os.chmod", side_effect=PermissionError(1, "Operation not permitted")):
            report = rend.render(self.manifest, self.out, runner=FakeFfmpeg(), which=which_both)
        self.assertEqual(report["status"], "rendered")
        self.assertTrue((self.dir / "render_local_ffmpeg.sh").is_file())
        self.assertTrue(any("chmod" in w.lower() for w in report["warnings"]))

    def test_chmod_permission_error_warns_in_script_only_mode(self):
        from unittest import mock

        with mock.patch("os.chmod", side_effect=PermissionError(1, "Operation not permitted")):
            report = rend.render(self.manifest, self.out, script_only=True, runner=FakeFfmpeg(), which=which_both)
        self.assertEqual(report["status"], "script_only")
        self.assertTrue((self.dir / "render_local_ffmpeg.sh").is_file())
        self.assertTrue(any("chmod" in w.lower() for w in report["warnings"]))

    def test_chmod_success_adds_no_chmod_warning(self):
        rend.approve(self.manifest)
        report = rend.render(self.manifest, self.out, runner=FakeFfmpeg(), which=which_both)
        self.assertEqual(report["status"], "rendered")
        self.assertFalse(any("chmod" in w.lower() for w in report["warnings"]))


class EditorialFiltersTests(Base):
    """v2.7.0: color_grade (eq + colorbalance) va cross_dissolve (xfade)."""

    def test_color_grade_and_cross_dissolve_filters(self):
        state_path = self.dir / "sequence-state.json"
        state_path.write_text(json.dumps({
            "schema_version": "1.0",
            "sequence_id": "SCENE_TEST",
            "fps": 10,
            "total_frames": 15,
            "total_duration_sec": 1.5,
            "active_theme": "cinematic-atmospheric",
            "global_locks": {
                "characters": [],
                "environment_id": None,
                "lighting_preset": None,
                "color_grade": {
                    "lut_name": "cinematic_warm_film",
                    "contrast": 1.12,
                    "saturation": 0.95,
                    "warmth": 0.08,
                },
            },
            "tracks": {
                "shots": [
                    {
                        "shot_id": "SEQ_TEST_SHOT_001",
                        "order": 1,
                        "start_frame": 0,
                        "end_frame": 10,
                        "start_sec": 0.0,
                        "end_sec": 1.0,
                        "track_level": "V1",
                        "transition": {"type": "cross_dissolve", "duration_sec": 0.25},
                        "blueprint_ref": "s1.json",
                        "blueprint": {},
                    },
                    {
                        "shot_id": "SEQ_TEST_SHOT_002",
                        "order": 2,
                        "start_frame": 10,
                        "end_frame": 15,
                        "start_sec": 1.0,
                        "end_sec": 1.5,
                        "track_level": "V1",
                        "transition": {"type": "cut", "duration_sec": 0.0},
                        "blueprint_ref": "s2.json",
                        "blueprint": {},
                    },
                ],
                "handoffs": [],
                "audio_timeline": [],
            },
            "audit_status": {"overall_status": "PASS", "errors": 0, "warnings": 0, "state_hash": "0" * 64},
        }), encoding="utf-8")

        rend.approve(self.manifest)
        fake = FakeFfmpeg()
        report = rend.render(self.manifest, self.out, runner=fake, which=which_both)
        self.assertEqual(report["status"], "rendered")
        joined = " ".join(" ".join(c) for c in fake.calls)
        self.assertIn("xfade=transition=fade:duration=0.25:offset=0.75", joined)
        self.assertIn("eq=contrast=1.12:saturation=0.95", joined)
        self.assertIn("colorbalance=rs=0.08:bs=-0.08", joined)
        self.assertNotIn("-c copy", " ".join(fake.calls[-1]))

    def test_escape_ffmpeg_filter_path_and_subtitles_in_concat_cmd(self):
        escaped = rend.escape_ffmpeg_filter_path(pathlib.Path("/tmp/a:b/sub's[1],test;2.srt"))
        self.assertEqual(escaped, r"/tmp/a\\:b/sub\\\'s\[1\]\,test\;2.srt")

        # Without xfade or color_grade, srt_path triggers -vf subtitles=...
        cmd_sub_only = rend.build_editorial_concat_cmd(
            "ffmpeg",
            [pathlib.Path("s1.mp4"), pathlib.Path("s2.mp4")],
            [{"shot_id": "S1", "duration_sec": 1.0}, {"shot_id": "S2", "duration_sec": 1.0}],
            pathlib.Path("out.mp4"),
            24,
            concat_txt=pathlib.Path("concat.txt"),
            mode="copy",
            srt_path=pathlib.Path("/tmp/dir:1/sequence-subtitles.srt"),
        )
        self.assertIn("-vf", cmd_sub_only)
        vf_val = cmd_sub_only[cmd_sub_only.index("-vf") + 1]
        self.assertEqual(vf_val, r"subtitles=/tmp/dir\\:1/sequence-subtitles.srt")
        self.assertNotIn("-c", cmd_sub_only)

    def test_render_burns_in_subtitles_after_xfade_and_color_grade(self):
        (self.manifest.parent / "sequence-state.json").write_text(json.dumps({
            "schema_version": "1.0",
            "sequence_id": "SCENE_TEST",
            "fps": 10,
            "total_frames": 15,
            "total_duration_sec": 1.5,
            "global_locks": {
                "characters": [],
                "environment_id": None,
                "lighting_preset": None,
                "color_grade": {"contrast": 1.1, "saturation": 1.0, "warmth": 0.0},
            },
            "tracks": {
                "shots": [
                    {
                        "shot_id": "SEQ_TEST_SHOT_001",
                        "order": 1,
                        "start_frame": 0,
                        "end_frame": 10,
                        "start_sec": 0.0,
                        "end_sec": 1.0,
                        "transition": {"type": "cross_dissolve", "duration_sec": 0.2},
                        "blueprint_ref": "s1.json",
                        "blueprint": {},
                    },
                    {
                        "shot_id": "SEQ_TEST_SHOT_002",
                        "order": 2,
                        "start_frame": 10,
                        "end_frame": 15,
                        "start_sec": 1.0,
                        "end_sec": 1.5,
                        "transition": {"type": "cut", "duration_sec": 0.0},
                        "blueprint_ref": "s2.json",
                        "blueprint": {},
                    },
                ],
                "handoffs": [],
                "audio_timeline": [],
            },
            "audit_status": {"overall_status": "PASS", "errors": 0, "warnings": 0, "state_hash": "0" * 64},
        }), encoding="utf-8")
        srt_file = self.manifest.parent / "sequence-subtitles.srt"
        srt_file.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello world\n", encoding="utf-8")

        rend.approve(self.manifest)
        fake = FakeFfmpeg()
        report = rend.render(self.manifest, self.out, runner=fake, which=which_both)
        self.assertEqual(report["status"], "rendered")
        concat_cmds = [c for c in fake.calls if "final-sequence.mp4" in " ".join(c) and "ffprobe" not in c[0]]
        self.assertTrue(concat_cmds)
        concat_cmd = " ".join(concat_cmds[-1])
        self.assertIn("xfade=transition=fade", concat_cmd)
        self.assertIn("eq=contrast=1.1:saturation=1", concat_cmd)
        self.assertIn("subtitles=", concat_cmd)
        # Subtitles must come after eq in the filtergraph
        self.assertLess(concat_cmd.index("eq=contrast=1.1"), concat_cmd.index("subtitles="))

    def test_build_audio_mux_cmd_uses_sidechaincompress_when_ducking_enabled(self):
        audio_dir = self.dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        tts_wav = audio_dir / "AUD_TTS.wav"
        bgm_wav = audio_dir / "AUD_BGM.wav"
        tts_wav.write_bytes(b"RIFF")
        bgm_wav.write_bytes(b"RIFF")
        master_wav = audio_dir / "master-audio.wav"
        master_wav.write_bytes(b"RIFF")

        cues = [
            {"audio_id": "AUD_TTS", "track_type": "tts", "start_sec": 0.5, "end_sec": 1.5, "asset_path": "audio/AUD_TTS.wav"},
            {"audio_id": "AUD_BGM", "track_type": "bgm", "start_sec": 0.0, "end_sec": 2.0, "asset_path": "audio/AUD_BGM.wav"},
        ]
        mix_settings = {
            "enable_auto_ducking": True,
            "ducking_attenuation_db": -12.0,
            "ducking_attack_sec": 0.2,
            "ducking_release_sec": 0.5,
        }
        cmd = rend.build_audio_mux_cmd(
            "ffmpeg",
            self.out / "silent-sequence.mp4",
            self.out / "final-sequence.mp4",
            master_audio=master_wav,
            audio_cues=cues,
            audio_mix_settings=mix_settings,
            base_dir=self.dir,
        )
        cmd_str = " ".join(cmd)
        self.assertIn("-filter_complex", cmd)
        self.assertIn("sidechaincompress=", cmd_str)
        self.assertIn("attack=200", cmd_str)
        self.assertIn("release=500", cmd_str)
        self.assertIn("amix=", cmd_str)

        cmd_off = rend.build_audio_mux_cmd(
            "ffmpeg",
            self.out / "silent-sequence.mp4",
            self.out / "final-sequence.mp4",
            master_audio=master_wav,
            audio_cues=cues,
            audio_mix_settings={**mix_settings, "enable_auto_ducking": False},
            base_dir=self.dir,
        )
        self.assertNotIn("sidechaincompress", " ".join(cmd_off))
        self.assertIn(str(master_wav), cmd_off)


if __name__ == "__main__":
    unittest.main()
