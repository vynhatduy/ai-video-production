"""TDD RED: root cli.py -- preview / approve / render-ffmpeg."""

import importlib.util
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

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


cli = load("video_cli", "cli.py")


def run(argv, **kw):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv, **kw)
    return code, out.getvalue(), err.getvalue()


def which_none(name):
    return None


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.manifest = video_fixture.write_sequence(self.dir)

    def test_preview_writes_html_at_given_path(self):
        out = self.dir / "o" / "sequence-preview.html"
        code, stdout, _ = run(["preview", str(self.manifest), "-o", str(out)])
        self.assertEqual(code, 0)
        self.assertTrue(out.is_file())
        self.assertIn("sequence-preview.html", stdout)
        self.assertIn('<canvas id="plan"', out.read_text(encoding="utf-8"))

    def test_preview_default_output_next_to_manifest(self):
        code, _, _ = run(["preview", str(self.manifest)])
        self.assertEqual(code, 0)
        self.assertTrue((self.dir / "sequence-preview.html").is_file())

    def test_preview_missing_manifest_is_usage_error(self):
        code, _, err = run(["preview", str(self.dir / "nope.json")])
        self.assertEqual(code, 2)
        self.assertIn("nope.json", err)

    def test_approve_creates_file_with_sha256(self):
        code, stdout, _ = run(["approve", str(self.manifest)])
        self.assertEqual(code, 0)
        data = json.loads((self.dir / "preview-approved.json").read_text())
        self.assertEqual(len(data["manifest_sha256"]), 64)
        self.assertIn("preview-approved.json", stdout)

    def test_render_without_approval_exits_3(self):
        code, _, err = run(["render-ffmpeg", str(self.manifest), "--output-dir", str(self.dir / "v")], which=which_none)
        self.assertEqual(code, 3)
        self.assertIn("duyet", err.lower())
        self.assertFalse((self.dir / "v").exists() and any((self.dir / "v").iterdir()))

    def test_render_script_only_exits_0_and_writes_script(self):
        code, stdout, _ = run(["render-ffmpeg", str(self.manifest), "--output-dir", str(self.dir / "v"), "--script-only"],
                              which=which_none)
        self.assertEqual(code, 0)
        self.assertTrue((self.dir / "render_local_ffmpeg.sh").is_file())
        self.assertIn("script", stdout.lower())

    def test_render_approved_but_no_ffmpeg_reports_script_only(self):
        run(["approve", str(self.manifest)])
        code, stdout, _ = run(["render-ffmpeg", str(self.manifest), "--output-dir", str(self.dir / "v")], which=which_none)
        self.assertEqual(code, 0)
        self.assertIn("ffmpeg", stdout.lower())

    def test_bo_qua_duyet_warns_on_stderr(self):
        code, _, err = run(["render-ffmpeg", str(self.manifest), "--output-dir", str(self.dir / "v"), "--bo-qua-duyet"],
                           which=which_none)
        self.assertEqual(code, 0)
        self.assertIn("BO QUA DUYET", err.upper())

    def test_changed_manifest_requires_new_approval(self):
        run(["approve", str(self.manifest)])
        data = json.loads(self.manifest.read_text())
        data["sequence_id"] = "X"
        self.manifest.write_text(json.dumps(data))
        code, _, err = run(["render-ffmpeg", str(self.manifest), "--output-dir", str(self.dir / "v")], which=which_none)
        self.assertEqual(code, 3)
        self.assertIn("sha256", err)

    def test_real_subprocess_invocation(self):
        out = self.dir / "p.html"
        r = subprocess.run([sys.executable, str(REPO / "cli.py"), "preview", str(self.manifest), "-o", str(out)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(out.is_file())

    def test_no_command_prints_help_exit_2(self):
        code, _, err = run([])
        self.assertEqual(code, 2)

    def test_render_and_run_accept_resume_and_clear_checkpoint_flags(self):
        # Verify --clear-checkpoint deletes render-checkpoint.json and --resume is accepted
        cp_file = self.dir / "render-checkpoint.json"
        cp_file.write_text('{"version":"1.0","shots":{"s1":{"status":"COMPLETED"}}}', encoding="utf-8")
        run(["render", str(self.manifest), "--model", "kling", "--clear-checkpoint", "--resume"])
        self.assertFalse(cp_file.exists())

        for subcmd in ("render", "run"):
            r = subprocess.run([sys.executable, str(REPO / "cli.py"), subcmd, "--help"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)
            self.assertIn("--resume", r.stdout)
            self.assertIn("--clear-checkpoint", r.stdout)


if __name__ == "__main__":
    unittest.main()
