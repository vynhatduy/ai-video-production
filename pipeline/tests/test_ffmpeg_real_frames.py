"""TDD RED: Real AI Frames + HUD overlay cho pipeline/ffmpeg_local_renderer.py.

- verify_frames_dir(): so frame ky vong tinh lai bang tl.frames_for()
  (KHONG tin frame_count trong manifest); thieu frame giua -> RenderError
  liet ke dung file; thua frame -> warning; file 0 byte -> RenderError.
- render(frames_dir=...): ghep frame that (ffmpeg that 6.1.1), fail-fast
  truoc khi encode; script .sh tro vao --frames-dir.
- hud_overlay: static (drawtext) / dynamic (Pillow composite) / none;
  drawtext thieu -> warning + render tiep.
"""

import io
import json
import pathlib
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import video_fixture  # noqa: E402
from test_ffmpeg_local_renderer import Base, FakeFfmpeg, load, rend, tl, which_both  # noqa: E402

REPO = HERE.parents[1]
cli = load("video_cli", "cli.py")


def write_real_frames(base_dir, counts=(10, 5), size=(320, 180)):
    """Tao frame PNG that (Pillow) theo layout <dir>/shot-XXX/frame_NNNN.png."""
    from PIL import Image

    base_dir = pathlib.Path(base_dir)
    for i, n in enumerate(counts):
        sub = base_dir / f"shot-{i + 1:03d}"
        sub.mkdir(parents=True, exist_ok=True)
        for k in range(n):
            color = ((k * 23) % 256, 60 + i * 40, 180)
            Image.new("RGB", size, color).save(sub / f"frame_{k:04d}.png")
    return base_dir


class FakeFfmpegDrawtext(FakeFfmpeg):
    """FakeFfmpeg + tra loi `ffmpeg -filters` co drawtext."""

    def __call__(self, cmd, **kwargs):
        if "-filters" in cmd:
            self.calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, " T.C drawtext V->V Draw text using libfreetype", "")
        return super().__call__(cmd, **kwargs)


def run_cli(argv, **kw):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv, **kw)
    return code, out.getvalue(), err.getvalue()


def real_ffmpeg_available():
    return shutil.which("ffmpeg") is not None


class VerifyFramesDirTests(Base):
    def setUp(self):
        super().setUp()
        self.timeline = tl.build_timeline(self.manifest)
        self.frames = write_real_frames(self.dir / "frames-ext")

    def test_ok_when_counts_match_computed(self):
        self.assertEqual(rend.verify_frames_dir(self.timeline, self.frames), [])

    def test_ignores_manifest_frame_count_uses_computed(self):
        m = video_fixture.write_sequence(self.dir / "wrong", frame_counts=[12, 5])
        timeline = tl.build_timeline(m)
        frames = write_real_frames(self.dir / "wrong-frames", counts=(10, 5))
        self.assertEqual(rend.verify_frames_dir(timeline, frames), [])

    def test_missing_middle_frame_lists_exact_files(self):
        (self.frames / "shot-001" / "frame_0003.png").unlink()
        (self.frames / "shot-001" / "frame_0007.png").unlink()
        with self.assertRaises(rend.RenderError) as ctx:
            rend.verify_frames_dir(self.timeline, self.frames)
        self.assertEqual(
            str(ctx.exception),
            "shot-001 thieu 2 frame: frame_0003.png, frame_0007.png (can 10 frame, co 8)",
        )

    def test_missing_shot_dir_raises(self):
        shutil.rmtree(self.frames / "shot-002")
        with self.assertRaises(rend.RenderError) as ctx:
            rend.verify_frames_dir(self.timeline, self.frames)
        self.assertIn("shot-002", str(ctx.exception))
        self.assertIn("thieu thu muc", str(ctx.exception))

    def test_zero_byte_frame_raises(self):
        (self.frames / "shot-001" / "frame_0002.png").write_bytes(b"")
        with self.assertRaises(rend.RenderError) as ctx:
            rend.verify_frames_dir(self.timeline, self.frames)
        self.assertIn("frame_0002.png", str(ctx.exception))
        self.assertIn("0 byte", str(ctx.exception))

    def test_extra_frames_only_warn(self):
        from PIL import Image

        Image.new("RGB", (320, 180), (1, 2, 3)).save(self.frames / "shot-001" / "frame_0010.png")
        Image.new("RGB", (320, 180), (1, 2, 3)).save(self.frames / "shot-001" / "frame_0011.png")
        warnings = rend.verify_frames_dir(self.timeline, self.frames)
        self.assertTrue(any("thua" in w for w in warnings))
        self.assertTrue(any("frame_0010.png" in w for w in warnings))


class RealFramesRenderTests(Base):
    def setUp(self):
        super().setUp()
        self.frames = write_real_frames(self.dir / "frames-ext")

    def test_render_external_frames_with_real_ffmpeg(self):
        if not real_ffmpeg_available():
            self.skipTest("khong co ffmpeg that tren may nay")
        rend.approve(self.manifest)
        report = rend.render(self.manifest, self.out, frames_dir=self.frames,
                             runner=subprocess.run, which=shutil.which)
        self.assertEqual(report["status"], "rendered")
        self.assertEqual(report["frames_source"], f"external:{self.frames}")
        final = self.out / "final-sequence.mp4"
        self.assertTrue(final.is_file())
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                "-show_entries", "stream=nb_frames", "-of", "json", str(final)],
                               capture_output=True, text=True)
        self.assertEqual(probe.returncode, 0, probe.stderr)
        self.assertEqual(json.loads(probe.stdout)["streams"][0]["nb_frames"], "15")

    def test_missing_middle_frame_fails_fast_before_ffmpeg(self):
        (self.frames / "shot-002" / "frame_0002.png").unlink()
        rend.approve(self.manifest)
        fake = FakeFfmpeg()
        with self.assertRaises(rend.RenderError) as ctx:
            rend.render(self.manifest, self.out, frames_dir=self.frames,
                        runner=fake, which=which_both)
        self.assertIn("frame_0002.png", str(ctx.exception))
        self.assertEqual(fake.calls, [])

    def test_script_points_at_frames_dir(self):
        report = rend.render(self.manifest, self.out, frames_dir=self.frames,
                             script_only=True, runner=FakeFfmpeg(), which=which_both)
        self.assertEqual(report["frames_source"], f"external:{self.frames}")
        text = (self.dir / "render_local_ffmpeg.sh").read_text()
        self.assertIn("frames-ext/shot-001/frame_%04d.png", text)
        self.assertNotIn("video/frames/shot-001", text)
        r = subprocess.run(["bash", "-n", str(self.dir / "render_local_ffmpeg.sh")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_generated_frames_report_says_generated(self):
        report = rend.render(self.manifest, self.out, script_only=True,
                             runner=FakeFfmpeg(), which=which_both)
        self.assertEqual(report["frames_source"], "generated")


class StaticHudTests(Base):
    def setUp(self):
        super().setUp()
        rend.approve(self.manifest)
        self.frames = write_real_frames(self.dir / "frames-ext")

    def test_static_adds_drawtext_to_encode_command(self):
        fake = FakeFfmpegDrawtext()
        report = rend.render(self.manifest, self.out, frames_dir=self.frames,
                             hud_overlay="static", runner=fake, which=which_both)
        self.assertEqual(report["hud_overlay"], "static")
        encodes = [c for c in fake.calls if "-framerate" in c]
        self.assertEqual(len(encodes), 2)
        vf = encodes[0][encodes[0].index("-vf") + 1]
        self.assertIn("drawtext", vf)
        self.assertIn("DejaVuSans.ttf", vf)
        self.assertIn("%{n}", vf)
        self.assertIn("shot-001", vf)

    def test_static_real_ffmpeg_renders(self):
        if not real_ffmpeg_available():
            self.skipTest("khong co ffmpeg that tren may nay")
        report = rend.render(self.manifest, self.out, frames_dir=self.frames,
                             hud_overlay="static", runner=subprocess.run, which=shutil.which)
        self.assertEqual(report["status"], "rendered")
        self.assertEqual(report["hud_overlay"], "static")
        self.assertTrue((self.out / "final-sequence.mp4").is_file())

    def test_static_falls_back_when_drawtext_missing(self):
        from unittest import mock

        fake = FakeFfmpeg()
        with mock.patch.object(rend, "_hud_available", return_value=False):
            report = rend.render(self.manifest, self.out, frames_dir=self.frames,
                                 hud_overlay="static", runner=fake, which=which_both)
        self.assertEqual(report["status"], "rendered")
        self.assertEqual(report["hud_overlay"], "none")
        self.assertFalse(any("-vf" in c for c in fake.calls))
        self.assertTrue(any("HUD" in w for w in report["warnings"]))

    def test_invalid_hud_overlay_raises(self):
        with self.assertRaises(rend.RenderError):
            rend.render(self.manifest, self.out, frames_dir=self.frames,
                        hud_overlay="rainbow", runner=FakeFfmpeg(), which=which_both)


class DynamicHudTests(Base):
    def setUp(self):
        super().setUp()
        self.frames = write_real_frames(self.dir / "frames-ext")
        self.timeline = tl.build_timeline(self.manifest)

    def test_composite_changes_pixels(self):
        from PIL import Image, ImageChops

        dst = rend._composite_dynamic_hud(self.timeline, 0, self.frames / "shot-001",
                                          self.dir / "hud-out")
        files = sorted(dst.glob("frame_*.png"))
        self.assertEqual(len(files), 10)
        with Image.open(self.frames / "shot-001" / "frame_0000.png") as a, \
                Image.open(dst / "frame_0000.png") as b:
            self.assertIsNotNone(ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox())

    def test_dynamic_full_render_real_ffmpeg(self):
        if not real_ffmpeg_available():
            self.skipTest("khong co ffmpeg that tren may nay")
        rend.approve(self.manifest)
        report = rend.render(self.manifest, self.out, frames_dir=self.frames,
                             hud_overlay="dynamic", runner=subprocess.run, which=shutil.which)
        self.assertEqual(report["status"], "rendered")
        self.assertEqual(report["hud_overlay"], "dynamic")
        self.assertTrue((self.out / "final-sequence.mp4").is_file())


class RenderFfmpegCliTests(Base):
    def test_frames_dir_missing_is_exit_2(self):
        code, _, err = run_cli(["render-ffmpeg", str(self.manifest),
                                "--output-dir", str(self.dir / "v"),
                                "--frames-dir", str(self.dir / "khong-co"),
                                "--bo-qua-duyet"], runner=FakeFfmpeg(), which=which_both)
        self.assertEqual(code, 2)
        self.assertIn("frames-dir", err)

    def test_frames_dir_with_gap_is_exit_4(self):
        frames = write_real_frames(self.dir / "frames-ext")
        (frames / "shot-001" / "frame_0005.png").unlink()
        code, _, err = run_cli(["render-ffmpeg", str(self.manifest),
                                "--output-dir", str(self.dir / "v"),
                                "--frames-dir", str(frames),
                                "--bo-qua-duyet"], runner=FakeFfmpeg(), which=which_both)
        self.assertEqual(code, 4)
        self.assertIn("frame_0005.png", err)

    def test_frames_dir_ok_script_only_exits_0(self):
        frames = write_real_frames(self.dir / "frames-ext")
        code, _, _ = run_cli(["render-ffmpeg", str(self.manifest),
                              "--output-dir", str(self.dir / "v"),
                              "--frames-dir", str(frames),
                              "--script-only", "--bo-qua-duyet"],
                             runner=FakeFfmpeg(), which=which_both)
        self.assertEqual(code, 0)
        self.assertIn("frames-ext/shot-001/frame_%04d.png",
                      (self.dir / "render_local_ffmpeg.sh").read_text())


if __name__ == "__main__":
    unittest.main()
