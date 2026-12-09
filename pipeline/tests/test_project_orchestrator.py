#!/usr/bin/env python3
"""TDD tests for Multi-Scene Project Orchestrator & Master Assembly (v3.9.0)."""

import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

import jsonschema

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "pipeline" / "schemas" / "project-manifest.schema.json"
EXAMPLE_PROJECT_PATH = REPO_ROOT / "pipeline" / "examples" / "office-day-short.project.json"
ORCH_PATH = REPO_ROOT / "pipeline" / "project_orchestrator.py"
CLI_PATH = REPO_ROOT / "cli.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_project_json(
    directory: Path,
    budget_usd: float | None = 1.0,
    scenes: list[dict] | None = None,
) -> Path:
    if scenes is None:
        s1_manifest = directory / "scene1" / "sequence-manifest.json"
        s2_manifest = directory / "scene2" / "sequence-manifest.json"
        s1_manifest.parent.mkdir(parents=True, exist_ok=True)
        s2_manifest.parent.mkdir(parents=True, exist_ok=True)
        s1_manifest.write_text(json.dumps({"sequence_id": "SCENE_001", "shots": []}), encoding="utf-8")
        s2_manifest.write_text(json.dumps({"sequence_id": "SCENE_002", "shots": []}), encoding="utf-8")
        scenes = [
            {
                "scene_id": "SCENE_001",
                "order": 1,
                "source_type": "manifest",
                "source_path": str(s1_manifest),
                "transition_to_next": "cut",
            },
            {
                "scene_id": "SCENE_002",
                "order": 2,
                "source_type": "manifest",
                "source_path": str(s2_manifest),
                "transition_to_next": "cut",
            },
        ]
    proj = {
        "schema_version": "1.0",
        "project_id": "TEST_PROJECT_001",
        "project_name": "Test Multi-Scene Project",
        "fps": 24,
        "default_theme": "cinematic_office_warm",
        "project_budget_usd": budget_usd,
        "global_locks": {
            "characters": ["CHAR_PROTAGONIST_01"],
            "style_theme": "cinematic_office_warm",
        },
        "scenes": scenes,
    }
    proj_path = directory / "test.project.json"
    proj_path.write_text(json.dumps(proj, indent=2), encoding="utf-8")
    return proj_path


class TestProjectSchemaAndExample(unittest.TestCase):
    def test_schema_is_valid_draft_2020_12_and_example_validates(self):
        self.assertTrue(SCHEMA_PATH.is_file(), f"Missing schema: {SCHEMA_PATH}")
        self.assertTrue(EXAMPLE_PROJECT_PATH.is_file(), f"Missing example: {EXAMPLE_PROJECT_PATH}")

        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(schema.get("$schema"), "https://json-schema.org/draft/2020-12/schema")
        jsonschema.Draft202012Validator.check_schema(schema)

        example = json.loads(EXAMPLE_PROJECT_PATH.read_text(encoding="utf-8"))
        jsonschema.validate(instance=example, schema=schema)
        self.assertGreaterEqual(len(example["scenes"]), 2)
        for scene in example["scenes"]:
            self.assertFalse(Path(scene["source_path"]).is_absolute())

    def test_invalid_project_rejected(self):
        po = _load("project_orchestrator_schema", ORCH_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "bad.project.json"
            bad_path.write_text(json.dumps({"schema_version": "1.0"}), encoding="utf-8")
            with self.assertRaises(po.ProjectOrchestrationError):
                po.validate_project_manifest(bad_path)


class TestMergeSrtFiles(unittest.TestCase):
    def test_merge_srt_files_offsets_timestamps_and_renumbers(self):
        po = _load("project_orchestrator_srt", ORCH_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            srt1 = tmp_dir / "scene1.srt"
            srt2 = tmp_dir / "scene2.srt"
            out_srt = tmp_dir / "master-subtitles.srt"

            srt1.write_text(
                "1\n00:00:01,000 --> 00:00:02,500\nFirst line in scene one.\n",
                encoding="utf-8",
            )
            srt2.write_text(
                "1\n00:00:00,500 --> 00:00:01,800\nFirst line in scene two.\n",
                encoding="utf-8",
            )

            result = po.merge_srt_files(
                [(srt1, 6.20), (srt2, 4.00)],
                out_srt,
            )

            self.assertTrue(out_srt.is_file())
            self.assertEqual(result["cue_count"], 2)
            content = out_srt.read_text(encoding="utf-8")
            expected = (
                "1\n"
                "00:00:01,000 --> 00:00:02,500\n"
                "First line in scene one.\n\n"
                "2\n"
                "00:00:06,700 --> 00:00:08,000\n"
                "First line in scene two.\n"
            )
            self.assertEqual(content, expected)

    def test_merge_srt_handles_none_entry_while_preserving_offset(self):
        po = _load("project_orchestrator_srt_none", ORCH_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            srt2 = tmp_dir / "scene2.srt"
            out_srt = tmp_dir / "master-subtitles.srt"
            srt2.write_text(
                "1\n00:00:00,500 --> 00:00:01,800\nScene two cue.\n",
                encoding="utf-8",
            )

            result = po.merge_srt_files([(None, 6.20), (srt2, 3.00)], out_srt)
            self.assertEqual(result["cue_count"], 1)
            content = out_srt.read_text(encoding="utf-8")
            self.assertIn("1\n00:00:06,700 --> 00:00:08,000\nScene two cue.", content)


class TestAssembleMasterVideo(unittest.TestCase):
    def test_assemble_master_video_invokes_ffmpeg_concat(self):
        po = _load("project_orchestrator_vid", ORCH_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            v1 = tmp_dir / "scene1.mp4"
            v2 = tmp_dir / "scene2.mp4"
            v1.write_bytes(b"fake-mp4-1")
            v2.write_bytes(b"fake-mp4-2")
            out_mp4 = tmp_dir / "master-film.mp4"

            mock_proc = MagicMock(returncode=0, stdout="", stderr="")
            with patch("subprocess.run", return_value=mock_proc) as run_mock:
                res = po.assemble_master_video([v1, v2], out_mp4, transitions=["cut", "cut"])

            run_mock.assert_called_once()
            cmd = run_mock.call_args[0][0]
            self.assertEqual(cmd[0], "ffmpeg")
            self.assertIn("-f", cmd)
            self.assertIn("concat", cmd)
            self.assertEqual(cmd[-1], str(out_mp4))
            self.assertEqual(res["scene_count"], 2)
            self.assertTrue((tmp_dir / "master-concat.txt").is_file())


class TestProjectOrchestratorBudgetAndResume(unittest.TestCase):
    def test_shared_budget_pool_passes_remaining_budget(self):
        po = _load("project_orchestrator_budget", ORCH_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            proj_path = _make_project_json(tmp_dir, budget_usd=1.00)
            out_dir = tmp_dir / "out"

            seen_budgets = []

            def fake_runner(scene, scene_output_dir, engine, fallback_engine, max_budget_usd, dry_run):
                seen_budgets.append((scene["scene_id"], max_budget_usd))
                if scene["scene_id"] == "SCENE_001":
                    return {
                        "status": "COMPLETED",
                        "duration_sec": 6.20,
                        "spent_usd": 0.65,
                        "video_path": None,
                        "srt_path": None,
                        "fallback_count": 0,
                    }
                return {
                    "status": "COMPLETED",
                    "duration_sec": 4.00,
                    "spent_usd": 0.30,
                    "video_path": None,
                    "srt_path": None,
                    "fallback_count": 0,
                }

            report = po.run_project(
                proj_path,
                out_dir,
                engine="cloud_kling",
                max_budget_usd=1.00,
                dry_run=True,
                scene_runner=fake_runner,
            )

            self.assertEqual(seen_budgets[0], ("SCENE_001", 1.00))
            self.assertEqual(seen_budgets[1][0], "SCENE_002")
            self.assertAlmostEqual(seen_budgets[1][1], 0.35, places=4)
            self.assertEqual(report["overall_status"], "COMPLETED")
            self.assertAlmostEqual(report["total_spent_usd"], 0.95, places=4)
            self.assertAlmostEqual(report["remaining_budget_usd"], 0.05, places=4)
            self.assertEqual(report["completed_scenes"], 2)

    def test_shared_budget_pool_halts_when_exhausted(self):
        po = _load("project_orchestrator_halt", ORCH_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            proj_path = _make_project_json(tmp_dir, budget_usd=1.00)
            out_dir = tmp_dir / "out"

            called_scenes = []

            def fake_runner(scene, scene_output_dir, engine, fallback_engine, max_budget_usd, dry_run):
                called_scenes.append(scene["scene_id"])
                return {
                    "status": "COMPLETED",
                    "duration_sec": 6.20,
                    "spent_usd": 1.00,
                    "video_path": None,
                    "srt_path": None,
                    "fallback_count": 0,
                }

            report = po.run_project(
                proj_path,
                out_dir,
                engine="cloud_kling",
                max_budget_usd=1.00,
                dry_run=True,
                scene_runner=fake_runner,
            )

            self.assertEqual(called_scenes, ["SCENE_001"])
            self.assertEqual(report["overall_status"], "BUDGET_EXCEEDED")
            self.assertEqual(report["completed_scenes"], 1)
            self.assertEqual(report["scenes"][1]["status"], "BUDGET_EXCEEDED")
            self.assertAlmostEqual(report["remaining_budget_usd"], 0.0, places=4)

    def test_project_resume_skips_completed_scene_and_assembles_outputs(self):
        po = _load("project_orchestrator_resume", ORCH_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            proj_path = _make_project_json(tmp_dir, budget_usd=1.00)
            out_dir = tmp_dir / "out"

            srt1 = tmp_dir / "s1.srt"
            srt2 = tmp_dir / "s2.srt"
            srt1.write_text("1\n00:00:01,000 --> 00:00:02,000\nScene 1 line\n", encoding="utf-8")
            srt2.write_text("1\n00:00:00,500 --> 00:00:01,800\nScene 2 line\n", encoding="utf-8")

            v1 = tmp_dir / "s1.mp4"
            v2 = tmp_dir / "s2.mp4"
            v1.write_bytes(b"mp4-1")
            v2.write_bytes(b"mp4-2")

            # Run 1: Scene 1 completes and spends $1.00, Scene 2 halts on budget
            calls_run1 = []

            def runner_1(scene, scene_output_dir, engine, fallback_engine, max_budget_usd, dry_run):
                calls_run1.append(scene["scene_id"])
                return {
                    "status": "COMPLETED",
                    "duration_sec": 6.20,
                    "spent_usd": 1.00,
                    "video_path": str(v1),
                    "srt_path": str(srt1),
                    "fallback_count": 0,
                }

            mock_proc = MagicMock(returncode=0, stdout="", stderr="")
            with patch("subprocess.run", return_value=mock_proc) as run1_mock:
                r1 = po.run_project(
                    proj_path,
                    out_dir,
                    engine="cloud_kling",
                    max_budget_usd=1.00,
                    resume=False,
                    dry_run=False,
                    scene_runner=runner_1,
                )
            self.assertEqual(calls_run1, ["SCENE_001"])
            # The ffmpeg mock must not hide what run 1 assembles: one concat, completed scene only.
            run1_mock.assert_called_once()
            concat_run1 = (out_dir / "master-concat.txt").read_text(encoding="utf-8")
            self.assertEqual(concat_run1, f"file '{v1.resolve()}'\n")
            self.assertEqual(r1["overall_status"], "BUDGET_EXCEEDED")
            self.assertTrue((out_dir / "project-checkpoint.json").is_file())

            # Run 2: Resume with higher budget -> Scene 1 skipped, Scene 2 runs + master assembly
            calls_run2 = []

            def runner_2(scene, scene_output_dir, engine, fallback_engine, max_budget_usd, dry_run):
                calls_run2.append(scene["scene_id"])
                return {
                    "status": "COMPLETED",
                    "duration_sec": 4.00,
                    "spent_usd": 0.40,
                    "video_path": str(v2),
                    "srt_path": str(srt2),
                    "fallback_count": 1,
                }

            mock_proc = MagicMock(returncode=0, stdout="", stderr="")
            with patch("subprocess.run", return_value=mock_proc) as run_mock:
                r2 = po.run_project(
                    proj_path,
                    out_dir,
                    engine="cloud_kling",
                    max_budget_usd=2.00,
                    resume=True,
                    dry_run=False,
                    scene_runner=runner_2,
                )

            self.assertEqual(calls_run2, ["SCENE_002"])
            self.assertTrue(r2["scenes"][0]["resumed_from_checkpoint"])
            self.assertFalse(r2["scenes"][1]["resumed_from_checkpoint"])
            self.assertEqual(r2["overall_status"], "COMPLETED")
            self.assertAlmostEqual(r2["total_spent_usd"], 1.40, places=4)
            self.assertAlmostEqual(r2["remaining_budget_usd"], 0.60, places=4)
            self.assertEqual(r2["fallback_count"], 1)
            run_mock.assert_called_once()
            master_srt = (out_dir / "master-subtitles.srt").read_text(encoding="utf-8")
            self.assertIn("00:00:06,700 --> 00:00:08,000", master_srt)


class TestProjectCliSubcommand(unittest.TestCase):
    def test_cli_project_dry_run_success(self):
        cli = _load("video_cli_project", CLI_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "project_out"
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main([
                    "project",
                    str(EXAMPLE_PROJECT_PATH),
                    "--output-dir",
                    str(out_dir),
                    "--engine",
                    "dry_run",
                    "--max-budget-usd",
                    "5.0",
                ])
            self.assertEqual(code, 0, msg=f"stderr={err.getvalue()}")
            self.assertTrue((out_dir / "project-report.json").is_file())
            report = json.loads((out_dir / "project-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["total_scenes"], 2)
            self.assertEqual(report["completed_scenes"], 2)
            self.assertIn("project-report.json", out.getvalue())

    def test_cli_project_missing_file_returns_2(self):
        cli = _load("video_cli_project_missing", CLI_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main([
                    "project",
                    str(Path(tmp) / "missing.project.json"),
                    "--output-dir",
                    str(Path(tmp) / "out"),
                ])
            self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
