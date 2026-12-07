"""TDD RED: tests for pipeline/orchestrate_sequence.py.

The orchestrator does not exist yet, so importing it must fail with
ModuleNotFoundError. That is the expected RED state.

Contract under test (multi-shot sequence Shot 01 -> 02 -> 03):
- Input: the three example blueprints in order + target model
  (kling, wan, or both). Steps per shot: JSON Schema validation,
  physics audit (single shot), render-payload compilation, final
  model request formatting. Steps per transition: generate the
  Handoff with the continuity engine and verify it matches the next
  shot's t=0 start pose STRICTLY (full-dict equality, as in
  continuity-engine/tests/test_shot_chain.py), plus the physics
  handoff audit (velocity / position / prop angle).
- Output: pipeline/output/sequence-manifest.json with shot order,
  total duration (1.8 + 2.4 + 2.0 = 6.2 s), total frames
  (43 + 58 + 48 = 149), paths to every payload/request, and PASS
  status for every validation step. All intermediate files (render
  payloads, handoffs, model requests) are written next to it.
- Failure behaviour: any failed step writes a manifest with
  overall_status FAIL and raises OrchestrationError (CLI exits 1).
"""

import copy
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
ORCHESTRATOR_PATH = REPO / "pipeline/orchestrate_sequence.py"
EXAMPLES = REPO / "motion-blueprint/examples"

BLUEPRINTS = [
    EXAMPLES / "shot-001-walk-approach.blueprint.json",
    EXAMPLES / "shot-002-open-door.blueprint.json",
    EXAMPLES / "shot-003-step-through.blueprint.json",
]


def load_orchestrator():
    if not ORCHESTRATOR_PATH.is_file():
        raise ModuleNotFoundError(
            f"orchestrate_sequence.py not found at {ORCHESTRATOR_PATH} "
            f"(TDD RED)"
        )
    spec = importlib.util.spec_from_file_location(
        "orchestrate_sequence", ORCHESTRATOR_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


orchestrate_sequence = load_orchestrator()


def load_json(path):
    with open(path) as f:
        return json.load(f)


def write_mutated(blueprint, tmp, name, mutate):
    mutated = copy.deepcopy(blueprint)
    mutate(mutated)
    path = pathlib.Path(tmp) / name
    path.write_text(json.dumps(mutated))
    return path


class TestFullSequence(unittest.TestCase):
    def test_kling_sequence_passes_with_expected_totals(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = orchestrate_sequence.orchestrate(
                [str(p) for p in BLUEPRINTS], model="kling",
                output_dir=tmp)
        self.assertEqual(manifest["overall_status"], "PASS")
        self.assertEqual(manifest["shot_count"], 3)
        self.assertEqual([s["shot_id"] for s in manifest["shots"]],
                         ["SCENE_001_SHOT_001", "SCENE_001_SHOT_002",
                          "SCENE_001_SHOT_003"])
        self.assertAlmostEqual(manifest["total_duration_sec"], 6.2)
        self.assertEqual(manifest["total_frames"], 149)
        self.assertEqual(len(manifest["transitions"]), 2)
        for transition in manifest["transitions"]:
            self.assertTrue(transition["strict_match"])
            self.assertEqual(transition["status"], "PASS")

    def test_wan_sequence_passes_and_both_covers_both_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest_wan = orchestrate_sequence.orchestrate(
                [str(p) for p in BLUEPRINTS], model="wan",
                output_dir=tmp)
            self.assertEqual(manifest_wan["overall_status"], "PASS")
            self.assertEqual(manifest_wan["total_frames"], 149)
        with tempfile.TemporaryDirectory() as tmp:
            manifest_both = orchestrate_sequence.orchestrate(
                [str(p) for p in BLUEPRINTS], model="both",
                output_dir=tmp)
            for shot in manifest_both["shots"]:
                self.assertIn("kling", shot["request_paths"])
                self.assertIn("wan", shot["request_paths"])

    def test_manifest_paths_point_to_existing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = orchestrate_sequence.orchestrate(
                [str(p) for p in BLUEPRINTS], model="both",
                output_dir=tmp)
            manifest_path = pathlib.Path(tmp) / "sequence-manifest.json"
            self.assertTrue(manifest_path.is_file())
            for shot in manifest["shots"]:
                self.assertTrue(
                    (pathlib.Path(tmp) / shot["render_payload_path"]).is_file())
                for request_path in shot["request_paths"].values():
                    self.assertTrue((pathlib.Path(tmp) / request_path).is_file())
            for transition in manifest["transitions"]:
                self.assertTrue(
                    (pathlib.Path(tmp) / transition["handoff_path"]).is_file())

    def test_all_validation_steps_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = orchestrate_sequence.orchestrate(
                [str(p) for p in BLUEPRINTS], model="kling",
                output_dir=tmp)
        for shot in manifest["shots"]:
            self.assertEqual(shot["validation"]["schema"]["status"],
                             "PASS")
            self.assertEqual(shot["validation"]["schema"]["errors"], [])
            self.assertEqual(shot["validation"]["physics"]["status"],
                             "PASS")
            self.assertEqual(shot["validation"]["physics"]["errors"], 0)

    def test_generated_handoffs_match_next_shot_start_strictly(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = orchestrate_sequence.orchestrate(
                [str(p) for p in BLUEPRINTS], model="kling",
                output_dir=tmp)
            for transition, target_path in zip(manifest["transitions"],
                                               BLUEPRINTS[1:]):
                handoff = load_json(pathlib.Path(tmp) / transition["handoff_path"])
                target = load_json(target_path)
                start = min(target["pose_timeline"],
                            key=lambda p: p["timestamp_sec"])
                self.assertEqual(handoff["start_pose"], start)

    def test_kling_requests_use_clamped_last_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = orchestrate_sequence.orchestrate(
                [str(p) for p in BLUEPRINTS], model="kling",
                output_dir=tmp)
            expected_last = {"SCENE_001_SHOT_001": 42,
                             "SCENE_001_SHOT_002": 57,
                             "SCENE_001_SHOT_003": 47}
            for shot in manifest["shots"]:
                request = load_json(pathlib.Path(tmp) / shot["request_paths"]["kling"])
                self.assertEqual(
                    request["segments"][-1]["end_frame"],
                    expected_last[shot["shot_id"]])

    def test_render_payloads_carry_initial_state_cue(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = orchestrate_sequence.orchestrate(
                [str(p) for p in BLUEPRINTS], model="kling",
                output_dir=tmp)
            for shot in manifest["shots"]:
                payload = load_json(pathlib.Path(tmp) / shot["render_payload_path"])
                self.assertIn("initial_state_cue",
                              payload["temporal_phase_prompts"][0])


class TestSequenceFailures(unittest.TestCase):
    def test_broken_handoff_raises_and_manifest_fails(self):
        shot03 = load_json(BLUEPRINTS[2])

        def break_start(blueprint):
            pose = min(blueprint["pose_timeline"],
                       key=lambda p: p["timestamp_sec"])
            pose["root"]["position"]["z"] += 1.0

        with tempfile.TemporaryDirectory() as tmp:
            broken = write_mutated(shot03, tmp,
                                   "shot-003-broken.blueprint.json",
                                   break_start)
            with self.assertRaises(
                    orchestrate_sequence.OrchestrationError):
                orchestrate_sequence.orchestrate(
                    [str(BLUEPRINTS[0]), str(BLUEPRINTS[1]), str(broken)],
                    model="kling", output_dir=tmp)
            manifest = load_json(pathlib.Path(tmp)
                                 / "sequence-manifest.json")
            self.assertEqual(manifest["overall_status"], "FAIL")

    def test_physics_violation_raises(self):
        shot02 = load_json(BLUEPRINTS[1])

        def break_door(blueprint):
            for prop in blueprint["metadata"]["environment_state"]["props"]:
                if prop["object_id"] == "PROP_DOOR_01":
                    prop["final_angle_deg"] = 120.0

        with tempfile.TemporaryDirectory() as tmp:
            broken = write_mutated(shot02, tmp,
                                   "shot-002-broken.blueprint.json",
                                   break_door)
            with self.assertRaises(
                    orchestrate_sequence.OrchestrationError):
                orchestrate_sequence.orchestrate(
                    [str(BLUEPRINTS[0]), str(broken), str(BLUEPRINTS[2])],
                    model="kling", output_dir=tmp)

    def test_invalid_blueprint_raises(self):
        shot01 = load_json(BLUEPRINTS[0])

        def break_fps(blueprint):
            blueprint["metadata"]["fps"] = 48  # not in schema enum

        with tempfile.TemporaryDirectory() as tmp:
            broken = write_mutated(shot01, tmp,
                                   "shot-001-broken.blueprint.json",
                                   break_fps)
            with self.assertRaises(
                    orchestrate_sequence.OrchestrationError):
                orchestrate_sequence.orchestrate(
                    [str(broken), str(BLUEPRINTS[1]), str(BLUEPRINTS[2])],
                    model="kling", output_dir=tmp)


class TestOrchestratorCli(unittest.TestCase):
    def test_cli_exits_zero_on_real_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, str(ORCHESTRATOR_PATH),
                 *[str(p) for p in BLUEPRINTS],
                 "--model", "both", "--output-dir", tmp],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            manifest = load_json(pathlib.Path(tmp)
                                 / "sequence-manifest.json")
            self.assertEqual(manifest["overall_status"], "PASS")
            self.assertIn("PASS", proc.stdout)

    def test_cli_rejects_unknown_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, str(ORCHESTRATOR_PATH),
                 *[str(p) for p in BLUEPRINTS],
                 "--model", "runway", "--output-dir", tmp],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
