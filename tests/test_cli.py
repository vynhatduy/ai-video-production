"""TDD RED: tests for cli.py — Unified CLI (vong 4, buoc 3).

cli.py gop 6 lenh thanh mot CLI duy nhat, tai su dung module hien co:
validate (validate_blueprint), audit (physics_auditor),
handoff (handoff_transformer), compile (blueprint_compiler +
video_model_driver), sequence (orchestrate_sequence),
render (pipeline/render_executor.py — dang duoc viet song song).

Chay: .venv/bin/python -m unittest discover -s tests -t tests
"""

import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
CLI = REPO / "cli.py"
PY = sys.executable
SHOT01 = REPO / "motion-blueprint/examples/shot-001-walk-approach.blueprint.json"
SHOT02 = REPO / "motion-blueprint/examples/shot-002-open-door.blueprint.json"
SHOT03 = REPO / "motion-blueprint/examples/shot-003-step-through.blueprint.json"
MANIFEST = REPO / "pipeline/output/sequence-manifest.json"


def run_cli(*argv):
    return subprocess.run(
        [PY, str(CLI), *[str(a) for a in argv]],
        cwd=REPO, capture_output=True, text=True, timeout=180,
    )


def load_cli():
    spec = importlib.util.spec_from_file_location("cli", CLI)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CliHelpTests(unittest.TestCase):
    def test_help_lists_all_six_subcommands(self):
        res = run_cli("--help")
        self.assertEqual(res.returncode, 0)
        for name in ("validate", "audit", "handoff", "compile",
                     "sequence", "render"):
            self.assertIn(name, res.stdout)

    def test_each_subcommand_help_exits_zero(self):
        for name in ("validate", "audit", "handoff", "compile",
                     "sequence", "render"):
            res = run_cli(name, "--help")
            self.assertEqual(res.returncode, 0, name)

    def test_no_subcommand_exits_nonzero(self):
        self.assertNotEqual(run_cli().returncode, 0)

    def test_unknown_subcommand_exits_nonzero(self):
        self.assertNotEqual(run_cli("frobnicate").returncode, 0)


class ValidateTests(unittest.TestCase):
    def test_validate_pass(self):
        res = run_cli("validate", SHOT02)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("VALID", res.stdout)

    def test_validate_missing_file(self):
        res = run_cli("validate", REPO / "no-such.blueprint.json")
        self.assertEqual(res.returncode, 2)

    def test_validate_schema_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "bad.blueprint.json"
            bad.write_text("{}", encoding="utf-8")
            res = run_cli("validate", bad)
            self.assertEqual(res.returncode, 1)

    def test_validate_malformed_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "bad.blueprint.json"
            bad.write_text("{not json", encoding="utf-8")
            res = run_cli("validate", bad)
            self.assertEqual(res.returncode, 2)

    def test_main_validate_returns_zero(self):
        self.assertEqual(load_cli().main(["validate", str(SHOT01)]), 0)

    def test_main_validate_missing_returns_two(self):
        self.assertEqual(
            load_cli().main(["validate", str(REPO / "no-such.json")]), 2)


class AuditTests(unittest.TestCase):
    def test_audit_pass(self):
        res = run_cli("audit", SHOT02)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_audit_next_audits_transition(self):
        res = run_cli("audit", SHOT01, "--next", SHOT02)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_audit_missing_file(self):
        res = run_cli("audit", REPO / "no-such.blueprint.json")
        self.assertEqual(res.returncode, 2)

    def test_audit_malformed_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "bad.blueprint.json"
            bad.write_text("{not json", encoding="utf-8")
            res = run_cli("audit", bad)
            self.assertEqual(res.returncode, 2)


class HandoffTests(unittest.TestCase):
    def test_handoff_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "handoff-001-to-002.json"
            res = run_cli("handoff", SHOT01, "--target-id",
                          "SCENE_001_SHOT_002", "-o", out)
            self.assertEqual(res.returncode, 0, res.stderr)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["target_shot_id"], "SCENE_001_SHOT_002")
            self.assertEqual(data["source_shot_id"], "SCENE_001_SHOT_001")
            self.assertEqual(
                data["handoff_id"],
                "HANDOFF_SCENE_001_SHOT_001_TO_SCENE_001_SHOT_002")

    def test_handoff_matches_committed_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "handoff-001-to-002.json"
            res = run_cli("handoff", SHOT01, "--target-id",
                          "SCENE_001_SHOT_002", "-o", out)
            self.assertEqual(res.returncode, 0, res.stderr)
            committed = (REPO / "pipeline/output/handoff-001-to-002.json"
                         ).read_text(encoding="utf-8")
            self.assertEqual(out.read_text(encoding="utf-8"), committed)

    def test_handoff_missing_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("handoff", REPO / "no-such.json", "--target-id",
                          "SCENE_001_SHOT_002", "-o",
                          pathlib.Path(tmp) / "out.json")
            self.assertEqual(res.returncode, 2)

    def test_handoff_missing_target_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("handoff", SHOT01, "-o",
                          pathlib.Path(tmp) / "out.json")
            self.assertEqual(res.returncode, 2)


class CompileTests(unittest.TestCase):
    def test_compile_kling(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("compile", SHOT01, "--model", "kling",
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = pathlib.Path(tmp) / "shot-001.render-payload.json"
            request = pathlib.Path(tmp) / "shot-001.kling-request.json"
            self.assertTrue(payload.is_file())
            self.assertTrue(request.is_file())
            self.assertEqual(
                json.loads(request.read_text())["frame_count"], 43)
            self.assertFalse(
                (pathlib.Path(tmp) / "shot-001.wan-request.json").exists())

    def test_compile_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("compile", SHOT03, "--model", "both",
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(
                (pathlib.Path(tmp) / "shot-003.render-payload.json"
                 ).is_file())
            for model in ("kling", "wan"):
                req = pathlib.Path(tmp) / f"shot-003.{model}-request.json"
                self.assertTrue(req.is_file(), model)
                self.assertEqual(
                    json.loads(req.read_text())["frame_count"], 48)

    def test_compile_bad_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("compile", SHOT01, "--model", "sora",
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 2)

    def test_compile_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("compile", REPO / "no-such.json", "--model",
                          "kling", "--output-dir", tmp)
            self.assertEqual(res.returncode, 2)


class SequenceTests(unittest.TestCase):
    def test_sequence_both_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("sequence", SHOT01, SHOT02, SHOT03,
                          "--models", "kling", "wan",
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 0, res.stderr)
            manifest = json.loads(
                (pathlib.Path(tmp) / "sequence-manifest.json"
                 ).read_text(encoding="utf-8"))
            self.assertEqual(manifest["overall_status"], "PASS")
            self.assertEqual(manifest["shot_count"], 3)
            self.assertEqual(manifest["total_frames"], 149)
            self.assertEqual(manifest["models"], ["kling", "wan"])
            self.assertTrue(all(t["strict_match"]
                                for t in manifest["transitions"]))

    def test_sequence_bad_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("sequence", SHOT01, "--models", "sora",
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 2)

    def test_sequence_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("sequence", REPO / "no-such.json",
                          "--output-dir", tmp)
            self.assertNotEqual(res.returncode, 0)


class RenderTests(unittest.TestCase):
    def test_render_dry_run_pass(self):
        res = run_cli("render", MANIFEST, "--model", "kling", "--dry-run")
        self.assertEqual(res.returncode, 0, res.stderr)
        for shot in ("SCENE_001_SHOT_001", "SCENE_001_SHOT_002",
                     "SCENE_001_SHOT_003"):
            self.assertIn(shot, res.stdout)

    def test_render_dry_run_missing_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
            manifest["shots"][0]["request_paths"]["kling"] = (
                str(pathlib.Path(tmp) / "no-such.kling-request.json"))
            broken = pathlib.Path(tmp) / "sequence-manifest.json"
            broken.write_text(json.dumps(manifest), encoding="utf-8")
            res = run_cli("render", broken, "--model", "kling",
                          "--dry-run")
            self.assertEqual(res.returncode, 1)

    def test_render_missing_manifest(self):
        res = run_cli("render", REPO / "no-such-manifest.json",
                      "--model", "kling", "--dry-run")
        self.assertEqual(res.returncode, 2)

    def test_render_without_executor_exits_two(self):
        # Tam thoi: pipeline/render_executor.py chua ton tai (subagent
        # khac dang viet song song). Khi file da co, hanh vi render that
        # thuoc ve test cua executor — bo qua test tam nay.
        if (REPO / "pipeline/render_executor.py").is_file():
            self.skipTest("render_executor.py da ton tai")
        res = run_cli("render", MANIFEST, "--model", "kling")
        self.assertEqual(res.returncode, 2)
        self.assertIn("render_executor", res.stderr)


if __name__ == "__main__":
    unittest.main()
