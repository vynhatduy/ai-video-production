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
    def test_help_lists_all_twelve_subcommands(self):
        res = run_cli("--help")
        self.assertEqual(res.returncode, 0)
        for name in ("validate", "audit", "handoff", "compile",
                     "sequence", "render", "preview", "approve",
                     "render-ffmpeg", "compose", "export-comfyui", "run"):
            self.assertIn(name, res.stdout)

    def test_each_subcommand_help_exits_zero(self):
        for name in ("validate", "audit", "handoff", "compile",
                     "sequence", "render", "preview", "approve",
                     "render-ffmpeg", "compose", "export-comfyui", "run"):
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
        with tempfile.TemporaryDirectory() as tmp:
            report_path = pathlib.Path(tmp) / "render-report.json"
            res = run_cli(
                "render",
                MANIFEST,
                "--model",
                "kling",
                "--dry-run",
                "--output",
                report_path,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(report_path.is_file())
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


SCRIPT_COFFEE = REPO / "composer/examples/office-coffee-break.script.json"


def _load_script(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def _write_script(tmp, script):
    path = pathlib.Path(tmp) / "scene.script.json"
    path.write_text(json.dumps(script, indent=2), encoding="utf-8")
    return path


class ComposeTests(unittest.TestCase):
    def test_compose_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("compose", SCRIPT_COFFEE, "--output-dir", tmp)
            self.assertEqual(res.returncode, 0, res.stderr)
            manifest = json.loads(
                (pathlib.Path(tmp) / "sequence-manifest.json"
                 ).read_text(encoding="utf-8"))
            self.assertEqual(manifest["overall_status"], "PASS")
            self.assertEqual(manifest["shot_count"], 3)
            self.assertEqual(manifest["total_frames"], 138)
            self.assertAlmostEqual(manifest["total_duration_sec"], 5.75)
            self.assertTrue(all(t["strict_match"]
                                for t in manifest["transitions"]))
            for name in ("shot-001-sit_to_stand.blueprint.json",
                         "shot-002-walk_segment.blueprint.json",
                         "shot-003-reach_and_grasp.blueprint.json",
                         "handoff-001-to-002.json",
                         "handoff-002-to-003.json",
                         "shot-001.render-payload.json",
                         "shot-001.kling-request.json",
                         "shot-001.wan-request.json",
                         "shot-002.render-payload.json",
                         "shot-002.kling-request.json",
                         "shot-002.wan-request.json",
                         "shot-003.render-payload.json",
                         "shot-003.kling-request.json",
                         "shot-003.wan-request.json"):
                self.assertTrue((pathlib.Path(tmp) / name).is_file(), name)

    def test_compose_default_output_dir_contains_scene_id(self):
        mod = load_cli()
        default = mod._default_compose_output_dir({"scene_id": "SCENE_002"})
        self.assertEqual(default, REPO / "composer" / "output" / "SCENE_002")

    def test_compose_models_kling_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("compose", SCRIPT_COFFEE, "--models", "kling",
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 0, res.stderr)
            manifest = json.loads(
                (pathlib.Path(tmp) / "sequence-manifest.json"
                 ).read_text(encoding="utf-8"))
            self.assertEqual(manifest["models"], ["kling"])
            self.assertTrue(
                (pathlib.Path(tmp) / "shot-001.kling-request.json").is_file())
            self.assertFalse(
                (pathlib.Path(tmp) / "shot-001.wan-request.json").exists())

    def test_compose_missing_file(self):
        res = run_cli("compose", REPO / "no-such.script.json")
        self.assertEqual(res.returncode, 2)

    def test_compose_malformed_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "bad.script.json"
            bad.write_text("{not json", encoding="utf-8")
            res = run_cli("compose", bad, "--output-dir", tmp)
            self.assertEqual(res.returncode, 2)

    def test_compose_missing_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = _load_script(SCRIPT_COFFEE)
            del script["shots"]
            res = run_cli("compose", _write_script(tmp, script),
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 2, res.stderr)

    def test_compose_unknown_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = _load_script(SCRIPT_COFFEE)
            script["shots"][1]["template"] = "teleport"
            res = run_cli("compose", _write_script(tmp, script),
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 2, res.stderr)

    def test_compose_bad_shot_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = _load_script(SCRIPT_COFFEE)
            script["shots"][0]["shot_id"] = "SCENE_002_SHOT_X"
            res = run_cli("compose", _write_script(tmp, script),
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 2, res.stderr)

    def test_compose_business_error_returns_one(self):
        # Walk ngan lai (2.9 -> 2.0 m): reach bat dau lech 0,90 m
        # so voi root handoff (> nguong delta-shift 0,05 m).
        with tempfile.TemporaryDirectory() as tmp:
            script = _load_script(SCRIPT_COFFEE)
            script["shots"][1]["params"]["distance_m"] = 2.0
            res = run_cli("compose", _write_script(tmp, script),
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 1, res.stderr)


class ExportComfyuiTests(unittest.TestCase):
    def test_export_comfyui_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "comfyui-bundle"
            res = run_cli("export-comfyui", MANIFEST, "--output-dir", out)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(out.is_dir())
            self.assertTrue(any(out.iterdir()))
            self.assertIn("EXPORT-COMFYUI", res.stdout)
            self.assertIn(str(out), res.stdout)
            self.assertIn("SCENE_001", res.stdout)
            bundle_manifest = json.loads(
                (out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(bundle_manifest["sequence_id"], "SCENE_001")
            self.assertEqual(bundle_manifest["total_frames"], 149)

    def test_export_comfyui_twice_without_overwrite_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "comfyui-bundle"
            first = run_cli("export-comfyui", MANIFEST, "--output-dir", out)
            self.assertEqual(first.returncode, 0, first.stderr)
            second = run_cli("export-comfyui", MANIFEST, "--output-dir", out)
            self.assertEqual(second.returncode, 2, second.stderr)

    def test_export_comfyui_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "comfyui-bundle"
            first = run_cli("export-comfyui", MANIFEST, "--output-dir", out)
            self.assertEqual(first.returncode, 0, first.stderr)
            second = run_cli("export-comfyui", MANIFEST, "--output-dir", out,
                             "--overwrite")
            self.assertEqual(second.returncode, 0, second.stderr)

    def test_export_comfyui_default_output_dir(self):
        mod = load_cli()
        self.assertEqual(
            mod._default_export_output_dir(MANIFEST),
            REPO / "pipeline" / "output" / "comfyui-bundle")

    def test_export_comfyui_missing_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("export-comfyui", REPO / "no-such-manifest.json",
                          "--output-dir", tmp)
            self.assertEqual(res.returncode, 2)

    def test_export_comfyui_malformed_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "bad-manifest.json"
            bad.write_text("{not json", encoding="utf-8")
            res = run_cli("export-comfyui", bad, "--output-dir", tmp)
            self.assertEqual(res.returncode, 2)


class RunTests(unittest.TestCase):
    def test_run_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "scene"
            res = run_cli("run", SCRIPT_COFFEE, "--output-dir", out)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue((out / "sequence-manifest.json").is_file())
            html = out / "sequence-preview.html"
            self.assertTrue(html.is_file())
            self.assertIn("sequence-preview.html", res.stdout)
            bundle = out / "comfyui-bundle"
            self.assertTrue(bundle.is_dir())
            self.assertTrue(any(bundle.iterdir()))
            self.assertIn("comfyui-bundle", res.stdout.lower())

    def test_run_default_output_dir_contains_scene_id(self):
        mod = load_cli()
        self.assertEqual(
            mod._default_run_output_dir({"scene_id": "SCENE_002"}),
            REPO / "composer" / "output" / "SCENE_002")

    def test_run_twice_reuses_output_dir(self):
        # Chay lai vao cung thu muc: compose ghi de, preview ghi de,
        # export-comfyui ghi de (overwrite) -- van exit 0.
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "scene"
            first = run_cli("run", SCRIPT_COFFEE, "--output-dir", out)
            self.assertEqual(first.returncode, 0, first.stderr)
            second = run_cli("run", SCRIPT_COFFEE, "--output-dir", out)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertTrue((out / "comfyui-bundle").is_dir())

    def test_run_missing_script(self):
        res = run_cli("run", REPO / "no-such.script.json")
        self.assertEqual(res.returncode, 2)

    def test_run_bad_script_no_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = _load_script(SCRIPT_COFFEE)
            del script["shots"]
            out = pathlib.Path(tmp) / "scene"
            res = run_cli("run", _write_script(tmp, script),
                          "--output-dir", out)
            self.assertEqual(res.returncode, 2, res.stderr)
            self.assertFalse((out / "comfyui-bundle").exists())


PROFILE_EXAMPLE = REPO / "generation-adapter/examples/default.comfyui-profile.json"
DEFAULT_UNET = "wan2.1_i2v_720p_14B_fp8_e4m3fn.safetensors"


def _custom_profile(tmp):
    data = json.loads(PROFILE_EXAMPLE.read_text(encoding="utf-8"))
    data["resolution"] = {"width": 960, "height": 540}
    data["models"]["unet_name"] = "custom-test-unet.safetensors"
    data["sampler"]["steps"] = 25
    data["sampler"]["cfg"] = 7.5
    path = pathlib.Path(tmp) / "custom.comfyui-profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _bad_profile(tmp):
    # Resolution le -> validate_profile raise ValueError (phai chan).
    data = json.loads(PROFILE_EXAMPLE.read_text(encoding="utf-8"))
    data["resolution"] = {"width": 721, "height": 540}
    path = pathlib.Path(tmp) / "bad.comfyui-profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _bundle_manifest(out):
    return json.loads(
        (pathlib.Path(out) / "manifest.json").read_text(encoding="utf-8"))


class ExportComfyuiProfileTests(unittest.TestCase):
    def test_export_comfyui_custom_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "comfyui-bundle"
            res = run_cli("export-comfyui", MANIFEST, "--output-dir", out,
                          "--profile", _custom_profile(tmp))
            self.assertEqual(res.returncode, 0, res.stderr)
            bundle = _bundle_manifest(out)
            self.assertEqual(bundle["resolution"], [960, 540])
            self.assertEqual(bundle["profile"]["resolution"],
                             {"width": 960, "height": 540})
            self.assertEqual(bundle["profile"]["models"]["unet_name"],
                             "custom-test-unet.safetensors")
            self.assertEqual(bundle["profile"]["sampler"]["steps"], 25)
            self.assertEqual(bundle["profile"]["sampler"]["cfg"], 7.5)
            self.assertEqual(bundle["shots"][0]["resolution"], [960, 540])

    def test_export_comfyui_missing_profile_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("export-comfyui", MANIFEST,
                          "--output-dir", pathlib.Path(tmp) / "bundle",
                          "--profile",
                          pathlib.Path(tmp) / "no-such-profile.json")
            self.assertEqual(res.returncode, 2, res.stderr)
            self.assertIn("khong tim thay profile", res.stderr)

    def test_export_comfyui_bad_profile_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_cli("export-comfyui", MANIFEST,
                          "--output-dir", pathlib.Path(tmp) / "bundle",
                          "--profile", _bad_profile(tmp))
            self.assertEqual(res.returncode, 2, res.stderr)
            self.assertIn("phai chan", res.stderr)

    def test_export_comfyui_no_profile_uses_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "comfyui-bundle"
            res = run_cli("export-comfyui", MANIFEST, "--output-dir", out)
            self.assertEqual(res.returncode, 0, res.stderr)
            bundle = _bundle_manifest(out)
            self.assertEqual(bundle["resolution"], [1280, 720])
            self.assertEqual(bundle["profile"]["resolution"],
                             {"width": 1280, "height": 720})
            self.assertEqual(bundle["profile"]["models"]["unet_name"],
                             DEFAULT_UNET)
            self.assertEqual(bundle["profile"]["sampler"]["steps"], 20)


class RunProfileTests(unittest.TestCase):
    def test_run_custom_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "scene"
            res = run_cli("run", SCRIPT_COFFEE, "--output-dir", out,
                          "--profile", _custom_profile(tmp))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue((out / "sequence-manifest.json").is_file())
            self.assertTrue((out / "sequence-preview.html").is_file())
            bundle = _bundle_manifest(out / "comfyui-bundle")
            self.assertEqual(bundle["resolution"], [960, 540])
            self.assertEqual(bundle["profile"]["models"]["unet_name"],
                             "custom-test-unet.safetensors")
            self.assertEqual(bundle["profile"]["sampler"]["steps"], 25)

    def test_run_missing_profile_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "scene"
            res = run_cli("run", SCRIPT_COFFEE, "--output-dir", out,
                          "--profile",
                          pathlib.Path(tmp) / "no-such-profile.json")
            self.assertEqual(res.returncode, 2, res.stderr)
            self.assertIn("khong tim thay profile", res.stderr)
            self.assertFalse((out / "comfyui-bundle").exists())

    def test_run_bad_profile_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "scene"
            res = run_cli("run", SCRIPT_COFFEE, "--output-dir", out,
                          "--profile", _bad_profile(tmp))
            self.assertEqual(res.returncode, 2, res.stderr)
            self.assertIn("phai chan", res.stderr)
            self.assertFalse((out / "comfyui-bundle").exists())

    def test_run_no_profile_uses_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "scene"
            res = run_cli("run", SCRIPT_COFFEE, "--output-dir", out)
            self.assertEqual(res.returncode, 0, res.stderr)
            bundle = _bundle_manifest(out / "comfyui-bundle")
            self.assertEqual(bundle["resolution"], [1280, 720])
            self.assertEqual(bundle["profile"]["models"]["unet_name"],
                             DEFAULT_UNET)
