"""TDD RED: tests for motion-blueprint/validation/physics_auditor.py.

The auditor does not exist yet, so importing it must fail with
ModuleNotFoundError. That is the expected RED state.

Thresholds under test (all grounded in the real Shot 01-03 data,
measured 2026-11-30 before writing the auditor):
- CONTACT_TOLERANCE_M = 0.10 m. Largest real deviation of an active
  hand-handle contact_point from the rigid-body expected handle
  position is ~0.06 m (Shot 02 t=1.35/2.4, Shot 03 t=0: the palm
  sits ~0.04-0.06 m below the handle centreline); blueprint rounding
  is 0.01 m; lever grip radius ~0.02 m. 0.10 passes real data with
  headroom and catches gross detachment.
- MAX_DELTA_V_PER_FRAME_MPS = 2.5 m/s in one frame (24 fps -> 60
  m/s^2, ~13x the blueprint's own max_linear_accel 4.5 m/s^2).
  Largest real per-frame velocity jump is 0.70 m/s (Shot 03 root,
  segment averages 0.9 -> 0.2 m/s), so the threshold fits real data
  with 3.5x headroom and was NOT lowered to fit.
- Implied acceleration is also checked against the blueprint's own
  physics_constraints.momentum_conservation.max_linear_accel_mps2
  (4.5 m/s^2 in all three shots); real max is ~1.75 m/s^2.
- Handoff (continuous) root-velocity jump: real data is exactly
  0.0 m/s on both links (Shot 01 end vel 0 = Shot 02 start vel 0;
  Shot 02 end vel (0.02, 0, 0.25) = Shot 03 start vel).
- Mechanical limits from object_kinematics: door [0, 105] deg
  (real 0 -> 75 -> 85), handle [-45, 0] deg (real 0 -> -40).

Violation tests mutate a deepcopy of a real blueprint (teleport a
contact point, push a prop angle past its hinge limit, teleport the
root, break a handoff) and require an ERROR, not a warning.
"""

import copy
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[3]
AUDITOR_PATH = REPO / "motion-blueprint/validation/physics_auditor.py"
EXAMPLES = REPO / "motion-blueprint/examples"

SHOTS = {
    "001": EXAMPLES / "shot-001-walk-approach.blueprint.json",
    "002": EXAMPLES / "shot-002-open-door.blueprint.json",
    "003": EXAMPLES / "shot-003-step-through.blueprint.json",
}


def load_auditor():
    if not AUDITOR_PATH.is_file():
        raise ModuleNotFoundError(
            f"physics_auditor.py not found at {AUDITOR_PATH} (TDD RED)"
        )
    spec = importlib.util.spec_from_file_location(
        "physics_auditor", AUDITOR_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


auditor = load_auditor()


def load_blueprint(shot):
    with open(SHOTS[shot]) as f:
        return json.load(f)


def pose_at(blueprint, timestamp):
    return [p for p in blueprint["pose_timeline"]
            if p["timestamp_sec"] == timestamp][0]


def errors_of(result, rule=None):
    return [v for v in result["violations"]
            if v["severity"] == "error"
            and (rule is None or v["rule"] == rule)]


class TestRealShotsPass(unittest.TestCase):
    def test_all_three_shots_pass_with_zero_errors(self):
        for shot in SHOTS:
            with self.subTest(shot=shot):
                result = auditor.audit_blueprint(load_blueprint(shot))
                self.assertTrue(result["passed"], result["violations"])
                self.assertEqual(result["errors"], 0)

    def test_output_structure(self):
        result = auditor.audit_blueprint(load_blueprint("002"))
        self.assertEqual(
            set(result["rules"]),
            {"contact_prop_consistency", "velocity_continuity",
             "mechanical_limits"},
        )
        for rule_result in result["rules"].values():
            self.assertIn("passed", rule_result)
            self.assertIn("violations", rule_result)
        for violation in result["violations"]:
            self.assertIn(violation["severity"], ("error", "warning"))
            self.assertIn("rule", violation)
            self.assertTrue(violation["message"].strip())
        self.assertIn("metrics", result)

    def test_real_max_contact_deviation_below_tolerance(self):
        # Pins the measured real deviation: > 0.03 m (the palm really
        # sits off-centre) and < 0.10 m (the chosen tolerance).
        result = auditor.audit_blueprint(load_blueprint("002"))
        max_dist = result["metrics"]["max_contact_distance_m"]
        self.assertIsNotNone(max_dist)
        self.assertGreater(max_dist, 0.03)
        self.assertLess(max_dist, auditor.CONTACT_TOLERANCE_M)

    def test_real_max_per_frame_delta_v_below_threshold(self):
        # Largest real jump is 0.70 m/s (Shot 03, 0.9 -> 0.2 m/s).
        result = auditor.audit_blueprint(load_blueprint("003"))
        max_dv = result["metrics"]["max_delta_v_per_frame_mps"]
        self.assertGreater(max_dv, 0.5)
        self.assertLess(max_dv, auditor.MAX_DELTA_V_PER_FRAME_MPS)

    def test_real_max_accel_below_blueprint_limit(self):
        for shot in SHOTS:
            with self.subTest(shot=shot):
                result = auditor.audit_blueprint(load_blueprint(shot))
                self.assertLess(
                    result["metrics"]["max_implied_accel_mps2"], 4.5)

    def test_shot01_door_kinematics_checked_without_warnings(self):
        # Shot 01 declares object_kinematics for PROP_DOOR_01 (same
        # revolute hinge as Shots 02/03; the door is statically locked
        # at 0 deg in this shot), so Rule 3 can check its limits and
        # the shot audits with 0 errors and 0 warnings.
        result = auditor.audit_blueprint(load_blueprint("001"))
        self.assertTrue(result["passed"])
        self.assertEqual(result["errors"], 0)
        self.assertEqual(result["warnings"], 0)
        self.assertEqual(result["violations"], [])

    def test_handoff_transitions_pass_with_zero_velocity_jump(self):
        for source, target in (("001", "002"), ("002", "003")):
            with self.subTest(source=source, target=target):
                result = auditor.audit_transition(
                    load_blueprint(source), load_blueprint(target))
                self.assertTrue(result["passed"], result["violations"])
                self.assertEqual(result["errors"], 0)
                self.assertAlmostEqual(result["delta_v_mps"], 0.0)

    def test_audit_file_loads_blueprint_json(self):
        result = auditor.audit_file(SHOTS["003"])
        self.assertTrue(result["passed"])
        self.assertEqual(result["shot_id"], "SCENE_001_SHOT_003")


class TestContactRuleViolations(unittest.TestCase):
    def test_contact_point_far_from_handle_is_error(self):
        blueprint = copy.deepcopy(load_blueprint("002"))
        contact = pose_at(blueprint, 2.4)["contacts"][2]
        self.assertEqual(contact["target_object_id"],
                         "PROP_DOOR_HANDLE_01")
        contact["contact_point"]["x"] += 0.5  # hand floating 0.5 m off
        result = auditor.audit_blueprint(blueprint)
        self.assertFalse(result["passed"])
        errs = errors_of(result, "contact_prop_consistency")
        self.assertEqual(len(errs), 1)
        self.assertIn("CNT_S02_RHAND_HANDLE", errs[0]["message"])

    def test_inactive_contact_is_ignored(self):
        blueprint = copy.deepcopy(load_blueprint("003"))
        contact = pose_at(blueprint, 1.4)["contacts"][2]
        self.assertFalse(contact["active"])  # released hand
        contact["contact_point"]["x"] += 5.0
        result = auditor.audit_blueprint(blueprint)
        self.assertTrue(result["passed"], result["violations"])

    def test_contact_to_unknown_prop_is_error(self):
        blueprint = copy.deepcopy(load_blueprint("002"))
        pose_at(blueprint, 0.7)["contacts"][2]["target_object_id"] = (
            "PROP_DOES_NOT_EXIST")
        result = auditor.audit_blueprint(blueprint)
        self.assertFalse(result["passed"])
        self.assertTrue(errors_of(result, "contact_prop_consistency"))


class TestVelocityRuleViolations(unittest.TestCase):
    def test_root_teleport_between_keyframes_is_error(self):
        blueprint = copy.deepcopy(load_blueprint("003"))
        # z 2.0 -> 4.0 at t=1.0: segment velocities +4.9 / -4.8 m/s,
        # per-frame jump ~9.7 m/s, far above the 2.5 m/s threshold.
        pose_at(blueprint, 1.0)["root"]["position"]["z"] = 4.0
        result = auditor.audit_blueprint(blueprint)
        self.assertFalse(result["passed"])
        self.assertTrue(errors_of(result, "velocity_continuity"))

    def test_handoff_velocity_mismatch_is_error(self):
        source = load_blueprint("002")
        target = copy.deepcopy(load_blueprint("003"))
        pose_at(target, 0.0)["root"]["velocity"]["z"] = 5.0
        result = auditor.audit_transition(source, target)
        self.assertFalse(result["passed"])
        self.assertTrue(errors_of(result, "velocity_continuity"))
        self.assertGreater(result["delta_v_mps"], 2.5)

    def test_handoff_position_jump_is_error(self):
        source = load_blueprint("002")
        target = copy.deepcopy(load_blueprint("003"))
        pose_at(target, 0.0)["root"]["position"]["z"] += 1.0
        result = auditor.audit_transition(source, target)
        self.assertFalse(result["passed"])
        self.assertTrue(errors_of(result, "velocity_continuity"))


class TestMechanicalLimitsViolations(unittest.TestCase):
    def _prop(self, blueprint, object_id):
        return next(
            p for p in blueprint["metadata"]["environment_state"]["props"]
            if p["object_id"] == object_id)

    def test_door_angle_beyond_max_limit_is_error(self):
        blueprint = copy.deepcopy(load_blueprint("002"))
        self._prop(blueprint, "PROP_DOOR_01")["final_angle_deg"] = 120.0
        result = auditor.audit_blueprint(blueprint)
        self.assertFalse(result["passed"])
        errs = errors_of(result, "mechanical_limits")
        self.assertEqual(len(errs), 1)
        self.assertIn("PROP_DOOR_01", errs[0]["message"])

    def test_handle_angle_below_min_limit_is_error(self):
        blueprint = copy.deepcopy(load_blueprint("002"))
        self._prop(blueprint, "PROP_DOOR_HANDLE_01")["final_angle_deg"] = -50.0
        result = auditor.audit_blueprint(blueprint)
        self.assertFalse(result["passed"])
        self.assertTrue(errors_of(result, "mechanical_limits"))

    def test_handoff_door_angle_mismatch_is_error(self):
        source = load_blueprint("002")
        target = copy.deepcopy(load_blueprint("003"))
        self._prop(target, "PROP_DOOR_01")["initial_angle_deg"] = 60.0
        result = auditor.audit_transition(source, target)
        self.assertFalse(result["passed"])
        self.assertTrue(errors_of(result, "mechanical_limits"))


class TestAuditorCli(unittest.TestCase):
    def _run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(AUDITOR_PATH), *args],
            capture_output=True, text=True, timeout=60)

    def test_cli_passes_real_shot_with_exit_zero(self):
        proc = self._run_cli(str(SHOTS["002"]))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("PASS", proc.stdout)

    def test_cli_fails_violating_shot_with_exit_one(self):
        blueprint = copy.deepcopy(load_blueprint("002"))
        self._prop_angle(blueprint, 120.0)
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "bad.blueprint.json"
            bad.write_text(json.dumps(blueprint))
            proc = self._run_cli(str(bad))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL", proc.stdout)

    @staticmethod
    def _prop_angle(blueprint, angle):
        for prop in blueprint["metadata"]["environment_state"]["props"]:
            if prop["object_id"] == "PROP_DOOR_01":
                prop["final_angle_deg"] = angle


if __name__ == "__main__":
    unittest.main()
