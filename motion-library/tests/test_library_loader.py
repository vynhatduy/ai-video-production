"""TDD RED: tests for motion-library/library_loader.py (Phase 2, Buoc 1).

Motion Library: 3 JSON templates (walk_segment, sit_to_stand,
reach_and_grasp) + loader (list/load/render/build) + 3 builders.

Chay: .venv/bin/python -m unittest discover -s motion-library/tests -t motion-library/tests

Gia tri goc lay tu:
- motion-blueprint/examples/shot-001-walk-approach.blueprint.json (di bo)
- motion-blueprint/examples/shot-002-open-door.blueprint.json (reach_and_grasp)
- motion-blueprint/schemas/*.schema.json (v1.1.0)
- continuity-engine/handoff_transformer.py (_shot_tag -> 'S04' cho SHOT_004)

Cac hang so di bo (da tinh lai tu Shot 01):
  STEP_DURATION_SEC=0.6, CRUISE_SPEED_MPS=0.95, PEAK_SPEED_MPS=1.1,
  STEP_LENGTH_M=0.58, SETTLE_DURATION_SEC=0.6, FOOT_LIFT_M=0.10,
  n_steps = max(1, round(distance_m / 0.58));
  duration = n_steps * 0.6 + 0.6  (D=1.35 -> n=2 -> 1.8s, khop Shot 01).
"""

import importlib.util
import json
import pathlib
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
LIBRARY = REPO / "motion-library" / "library_loader.py"
TEMPLATE_DIR = REPO / "motion-library" / "templates"
SCHEMA_DIR = REPO / "motion-blueprint" / "schemas"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


loader = load_module("motion_library_loader", LIBRARY)
validate_mod = load_module(
    "motion_validate_blueprint",
    REPO / "motion-blueprint/validation/validate_blueprint.py")
auditor_mod = load_module(
    "motion_physics_auditor",
    REPO / "motion-blueprint/validation/physics_auditor.py")

TemplateError = loader.TemplateError


def _errors_of(audit_result):
    """Collect every severity=='error' violation, whatever the shape."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("severity") == "error":
                found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(audit_result)
    return found


def _assert_clean(testcase, blueprint):
    errors = validate_mod.validate_instance(blueprint, SCHEMA_DIR)
    testcase.assertEqual(errors, [], f"schema errors: {errors}")
    audit = auditor_mod.audit_blueprint(blueprint)
    testcase.assertEqual(
        _errors_of(audit), [], f"audit errors: {json.dumps(audit, indent=1)}")
    testcase.assertTrue(audit["passed"])


class ListLoadTests(unittest.TestCase):
    def test_list_templates_returns_eight_names(self):
        self.assertEqual(
            sorted(loader.list_templates()),
            [
                "carry_and_place",
                "dialogue_exchange",
                "open_door",
                "reach_and_grasp",
                "sit_to_stand",
                "stand_to_sit",
                "turn_and_look",
                "walk_segment",
            ],
        )

    def test_list_templates_empty_dir_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(loader.list_templates(template_dir=tmp), [])

    def test_load_template_raw_keeps_placeholders(self):
        raw = loader.load_template("walk_segment")
        self.assertEqual(raw["template_name"], "walk_segment")
        fragment = json.dumps(raw["fragment"])
        self.assertIn("{{pose_timeline}}", fragment)
        self.assertIn("{{motion_timeline}}", fragment)
        self.assertIn("{{physics_constraints}}", fragment)

    def test_load_template_unknown_raises(self):
        with self.assertRaises(TemplateError):
            loader.load_template("no_such_template")

    def test_sit_to_stand_template_is_provisional(self):
        raw = loader.load_template("sit_to_stand")
        self.assertIs(raw["provisional"], True)
        self.assertIs(loader.load_template("walk_segment")["provisional"],
                      False)
        self.assertIs(loader.load_template("reach_and_grasp")["provisional"],
                      False)


class RenderTests(unittest.TestCase):
    def _minimal_fragment_params(self):
        pose_a = {
            "pose_id": "POSE_S04_00_START",
            "character_id": "CHAR_PROTAGONIST_01",
            "timestamp_sec": 0.0,
            "representation": "hybrid",
            "coordinate_space": "world",
            "root": {"position": {"x": 0.0, "y": 0.0, "z": 0.0},
                     "orientation": {"pitch": 0, "yaw": 0, "roll": 0}},
            "body": {"posture": "standing",
                     "torso_orientation": {"pitch": 0, "yaw": 0, "roll": 0},
                     "head_orientation": {"pitch": 0, "yaw": 0, "roll": 0},
                     "weight_distribution": {"left_foot": 0.5,
                                             "right_foot": 0.5}},
            "joints": {"right_hand": {
                "position": {"x": 0.28, "y": 0.86, "z": 0.04},
                "rotation": {"pitch": 0, "yaw": 0, "roll": 0}}},
            "contacts": [],
        }
        pose_b = dict(json.loads(json.dumps(pose_a)))
        pose_b["pose_id"] = "POSE_S04_01_END"
        pose_b["timestamp_sec"] = 0.6
        motion = {
            "motion_id": "MOT_S04_01_TEST",
            "actor_id": "CHAR_PROTAGONIST_01",
            "action_name": "test",
            "action_phase": "custom",
            "sequence_index": 0,
            "start_time_sec": 0.0,
            "end_time_sec": 0.6,
            "start_pose_id": "POSE_S04_00_START",
            "end_pose_id": "POSE_S04_01_END",
            "movement_direction": {"vector": {"x": 0.0, "y": 0.0, "z": 0.0},
                                   "semantic": "hold"},
            "curve": {"type": "linear"},
            "speed": {"profile": "hold", "magnitude_mps": 0.0},
        }
        return {
            "props": [],
            "pose_timeline": [pose_a, pose_b],
            "motion_timeline": [motion],
            "physics_constraints": {
                "physics_level": "M2",
                "gravity": {
                    "enabled": True,
                    "direction": {"x": 0.0, "y": -1.0, "z": 0.0},
                    "magnitude_mps2": 9.81,
                    "balance": {"maintain_com_in_support_polygon": True,
                                "max_torso_lean_deg": 18}},
                "collisions": {"prevent_interpenetration": True,
                               "body_self_collision": True, "pairs": []},
                "contact_constraints": [],
                "momentum_conservation": {
                    "enabled": True, "max_linear_accel_mps2": 4.5,
                    "max_angular_accel_dps2": 360.0,
                    "preserve_velocity_across_phases": True},
            },
        }

    def test_render_missing_placeholder_raises(self):
        with self.assertRaises(TemplateError):
            loader.render_template("walk_segment", {})

    def test_render_extra_param_raises(self):
        params = self._minimal_fragment_params()
        params["tham_so_thua"] = 1
        with self.assertRaises(TemplateError):
            loader.render_template("walk_segment", params)

    def test_render_minimal_fragment_ok(self):
        rendered = loader.render_template(
            "walk_segment", self._minimal_fragment_params())
        self.assertEqual(len(rendered["pose_timeline"]), 2)
        self.assertNotIn("{{", json.dumps(rendered))

    def test_render_bad_pose_ref_raises(self):
        params = self._minimal_fragment_params()
        params["motion_timeline"][0]["end_pose_id"] = "POSE_S04_99_MISSING"
        with self.assertRaises(TemplateError):
            loader.render_template("walk_segment", params)

    def test_render_non_monotonic_timestamp_raises(self):
        params = self._minimal_fragment_params()
        params["pose_timeline"][1]["timestamp_sec"] = 0.0
        with self.assertRaises(TemplateError):
            loader.render_template("walk_segment", params)

    def test_render_bad_pose_id_raises(self):
        params = self._minimal_fragment_params()
        params["pose_timeline"][0]["pose_id"] = "bad-id"
        with self.assertRaises(TemplateError):
            loader.render_template("walk_segment", params)


class WalkTests(unittest.TestCase):
    def test_walk_d135_matches_shot01(self):
        bp = loader.build_walk_segment(
            shot_id="SCENE_001_SHOT_001", distance_m=1.35,
            start_x=0.0, start_z=-0.35, yaw_deg=0.0)
        self.assertEqual(len(bp["pose_timeline"]), 4)
        self.assertEqual(len(bp["motion_timeline"]), 2)
        self.assertAlmostEqual(bp["metadata"]["duration_sec"], 1.8)
        poses = bp["pose_timeline"]
        self.assertEqual(poses[0]["pose_id"], "POSE_S01_00_START")
        self.assertAlmostEqual(poses[0]["root"]["position"]["z"], -0.35)
        self.assertAlmostEqual(poses[-1]["root"]["position"]["z"], 1.0)
        self.assertEqual(
            [p["timestamp_sec"] for p in poses], [0.0, 0.6, 1.2, 1.8])
        m1, m2 = bp["motion_timeline"]
        self.assertEqual(m1["action_phase"], "approach")
        self.assertEqual((m1["start_time_sec"], m1["end_time_sec"]),
                         (0.0, 1.2))
        self.assertEqual(m1["speed"]["magnitude_mps"], 0.95)
        self.assertEqual(m1["speed"]["peak_mps"], 1.1)
        self.assertEqual(m2["action_phase"], "recovery")
        self.assertEqual((m2["start_time_sec"], m2["end_time_sec"]),
                         (1.2, 1.8))
        self.assertEqual(m2["speed"]["magnitude_mps"], 0.32)
        self.assertEqual(m2["depends_on"], [m1["motion_id"]])
        self.assertEqual(bp["physics_constraints"]["physics_level"], "M2")

    def test_walk_d29_five_steps(self):
        bp = loader.build_walk_segment(
            shot_id="SCENE_001_SHOT_004", distance_m=2.9)
        self.assertAlmostEqual(bp["metadata"]["duration_sec"], 3.6)
        self.assertEqual(len(bp["pose_timeline"]), 7)
        self.assertEqual(len(bp["motion_timeline"]), 2)
        self.assertEqual(bp["motion_timeline"][0]["end_time_sec"], 3.0)
        self.assertAlmostEqual(
            bp["pose_timeline"][-1]["root"]["position"]["z"], 2.9)
        self.assertEqual(bp["pose_timeline"][0]["pose_id"],
                         "POSE_S04_00_START")

    def test_walk_short_distance_one_step(self):
        bp = loader.build_walk_segment(
            shot_id="SCENE_001_SHOT_004", distance_m=0.3)
        self.assertAlmostEqual(bp["metadata"]["duration_sec"], 1.2)
        self.assertEqual(len(bp["pose_timeline"]), 3)

    def test_walk_yaw90_vector(self):
        bp = loader.build_walk_segment(
            shot_id="SCENE_001_SHOT_004", distance_m=1.35, yaw_deg=90.0)
        vec = bp["motion_timeline"][0]["movement_direction"]["vector"]
        self.assertAlmostEqual(vec["x"], 1.0)
        self.assertAlmostEqual(vec["y"], 0.0)
        self.assertAlmostEqual(vec["z"], 0.0, places=6)
        last = bp["pose_timeline"][-1]["root"]["position"]
        self.assertAlmostEqual(last["x"], 1.35)
        self.assertAlmostEqual(last["z"], 0.0, places=6)

    def test_walk_invalid_distance_raises(self):
        with self.assertRaises(TemplateError):
            loader.build_walk_segment(
                shot_id="SCENE_001_SHOT_004", distance_m=0.0)
        with self.assertRaises(TemplateError):
            loader.build_walk_segment(
                shot_id="SCENE_001_SHOT_004", distance_m=-1.0)


class SitToStandTests(unittest.TestCase):
    def test_sit_to_stand_structure(self):
        bp = loader.build_sit_to_stand(
            shot_id="SCENE_001_SHOT_004",
            chair_position={"x": 0.0, "y": 0.45, "z": 0.0},
            chair_id="PROP_CHAIR_01", stand_target_z=0.35)
        poses = bp["pose_timeline"]
        self.assertEqual(len(poses), 4)
        self.assertEqual([p["body"]["posture"] for p in poses],
                         ["sitting", "leaning_forward", "leaning_forward",
                          "standing"])
        self.assertEqual([p["timestamp_sec"] for p in poses],
                         [0.0, 0.4, 0.8, 1.2])
        self.assertAlmostEqual(bp["metadata"]["duration_sec"], 1.2)
        # Torso: chi dung hang so hien co (ngoi 10 -> RISING 18 -> 0).
        self.assertEqual(
            [p["body"]["torso_orientation"]["pitch"] for p in poses],
            [10, 18, 18, 0])
        motions = bp["motion_timeline"]
        self.assertEqual(len(motions), 3)
        # Ten phase lean_forward/lift_off/stabilize nam trong motion_id;
        # action_phase lay gia tri enum gan nhat (schema khong co 3 ten
        # do): weight_transfer / preparation / recovery.
        self.assertEqual([m["motion_id"] for m in motions],
                         ["MOT_S04_01_LEAN_FORWARD", "MOT_S04_02_LIFT_OFF",
                          "MOT_S04_03_STABILIZE"])
        self.assertEqual([m["action_phase"] for m in motions],
                         ["weight_transfer", "preparation", "recovery"])
        self.assertEqual(
            [(m["start_time_sec"], m["end_time_sec"]) for m in motions],
            [(0.0, 0.4), (0.4, 0.8), (0.8, 1.2)])
        self.assertEqual(motions[0]["speed"]["magnitude_mps"], 0.3)
        self.assertEqual(motions[0]["speed"]["peak_mps"], 0.5)
        self.assertEqual(motions[1]["speed"]["magnitude_mps"], 0.3)
        self.assertEqual(motions[1]["speed"]["peak_mps"], 0.5)
        self.assertEqual(motions[2]["speed"]["magnitude_mps"], 0.3)
        self.assertEqual(
            bp["physics_constraints"]["physics_level"], "M2")
        self.assertEqual(
            bp["physics_constraints"]["gravity"]["balance"]
            ["max_torso_lean_deg"], 25)
        # Lean contact: active khi ngoi, false sau khi dung.
        lean = [c for p in poses for c in p["contacts"]
                if c["contact_type"] == "lean"]
        self.assertEqual(len(lean), 4)
        self.assertEqual([c["active"] for c in lean],
                         [True, False, False, False])
        self.assertTrue(all(c["target_object_id"] == "PROP_CHAIR_01"
                            for c in lean))
        # 'provisional' chi o template, KHONG duoc lot vao blueprint.
        self.assertNotIn("provisional", bp)
        self.assertNotIn("provisional", bp["metadata"])
        # Root y giu 0.0 (root la hinh chieu pelvis).
        self.assertTrue(all(p["root"]["position"]["y"] == 0.0
                            for p in poses))

    def test_sit_to_stand_missing_chair_position_raises(self):
        with self.assertRaises(TemplateError):
            loader.build_sit_to_stand(shot_id="SCENE_001_SHOT_004")


class ReachTests(unittest.TestCase):
    def test_reach_handle_structure(self):
        bp = loader.build_reach_and_grasp(
            shot_id="SCENE_001_SHOT_004",
            target_object_id="PROP_DOOR_HANDLE_01",
            target_position={"x": 0.35, "y": 1.02, "z": 1.56},
            target_state_before="neutral_horizontal",
            target_state_after="depressed_unlatched")
        poses = bp["pose_timeline"]
        self.assertEqual(len(poses), 4)
        self.assertEqual([p["timestamp_sec"] for p in poses],
                         [0.0, 0.5, 0.7, 0.95])
        self.assertAlmostEqual(bp["metadata"]["duration_sec"], 0.95)
        # Tay o APPROACH = dich - (0.01, 0, 0.08); CONTACT/GRIP = dich.
        self.assertEqual(poses[1]["joints"]["right_hand"]["position"],
                         {"x": 0.34, "y": 1.02, "z": 1.48})
        self.assertEqual(poses[2]["joints"]["right_hand"]["position"],
                         {"x": 0.35, "y": 1.02, "z": 1.56})
        self.assertEqual(poses[3]["joints"]["right_hand"]["position"],
                         {"x": 0.35, "y": 1.02, "z": 1.56})
        self.assertEqual(poses[2]["joints"]["right_hand"]["state"],
                         "pre_grip")
        self.assertEqual(poses[3]["joints"]["right_hand"]["state"],
                         "closed_grip")
        motions = bp["motion_timeline"]
        self.assertEqual(len(motions), 3)
        self.assertEqual([m["action_phase"] for m in motions],
                         ["hand_approach", "hand_contact", "grip"])
        self.assertEqual(motions[0]["speed"]["magnitude_mps"], 0.95)
        self.assertEqual(motions[0]["speed"]["peak_mps"], 1.35)
        self.assertEqual(motions[1]["speed"]["magnitude_mps"], 0.4)
        self.assertEqual(motions[2]["speed"]["magnitude_mps"], 0.0)
        self.assertEqual(motions[2]["speed"]["profile"], "hold")
        self.assertEqual(
            motions[0]["transition_condition"]["type"], "pose_reached")
        self.assertEqual(
            motions[1]["transition_condition"]["type"],
            "contact_established")
        self.assertEqual(
            motions[2]["transition_condition"]["type"], "grip_locked")
        self.assertEqual(
            motions[2]["transition_condition"]["threshold"], 0.85)
        # Contact tay: touch 0.15 -> grip 0.85.
        hand_contacts = [c for p in poses for c in p["contacts"]
                         if c["body_part"] == "right_hand"]
        self.assertEqual(
            [(c["contact_type"], c["grip_strength"]) for c in hand_contacts],
            [("touch", 0.15), ("grip", 0.85)])
        # affected_objects o event grip, khong delta_angle.
        grip = motions[2]
        self.assertEqual(grip["affected_objects"], [{
            "object_id": "PROP_DOOR_HANDLE_01",
            "state_before": "neutral_horizontal",
            "state_after": "depressed_unlatched"}])
        self.assertEqual(bp["physics_constraints"]["physics_level"], "M3")
        locks = {c["lock_type"] for c in
                 bp["physics_constraints"]["contact_constraints"]
                 if c["body_part"] == "right_hand"}
        self.assertEqual(locks, {"hinge_follow", "magnetic_grip"})
        self.assertTrue(all(
            c["max_slip_m"] == 0.005
            for c in bp["physics_constraints"]["contact_constraints"]
            if c["body_part"] == "right_hand"))

    def test_reach_missing_target_raises(self):
        with self.assertRaises(TemplateError):
            loader.build_reach_and_grasp(shot_id="SCENE_001_SHOT_004")
        with self.assertRaises(TemplateError):
            loader.build_reach_and_grasp(
                shot_id="SCENE_001_SHOT_004",
                target_object_id="PROP_MUG_01")


class BlueprintTests(unittest.TestCase):
    def test_build_blueprint_wraps_full_schema(self):
        bp = loader.build_blueprint(
            "walk_segment",
            {"distance_m": 1.35, "start_x": 0.0, "start_z": -0.35,
             "yaw_deg": 0.0},
            shot_id="SCENE_001_SHOT_004")
        self.assertEqual(bp["schema_version"], "1.1.0")
        self.assertEqual(bp["blueprint_id"], "MB_SCENE_001_SHOT_004")
        self.assertEqual(bp["metadata"]["shot_id"], "SCENE_001_SHOT_004")
        self.assertEqual(bp["metadata"]["scene_id"], "SCENE_001")
        self.assertEqual(bp["metadata"]["fps"], 24)
        self.assertEqual(bp["metadata"]["characters"],
                         [{"character_id": "CHAR_PROTAGONIST_01",
                           "asset_version": "v1.0.0", "role": "primary"}])
        self.assertEqual(bp["metadata"]["environment_id"],
                         "ENV_OFFICE_HALLWAY_01")
        self.assertNotIn("physics_level", bp["metadata"])
        val = bp["validation"]
        self.assertEqual(
            (val["static_status"], val["visual_status"],
             val["physical_status"]),
            ("pending", "pending", "pending"))
        self.assertEqual(val["rules"], {
            "require_monotonic_timestamps": True,
            "require_valid_pose_refs": True,
            "require_contact_before_object_motion": True,
            "disallow_unconstrained_penetration": True,
            "require_human_approval_on_critical": True})
        self.assertIs(val["human_review_required"], True)

    def test_build_blueprint_bad_shot_id_raises(self):
        with self.assertRaises(TemplateError):
            loader.build_blueprint("walk_segment", {"distance_m": 1.0},
                                   shot_id="BAD_ID")

    def test_build_blueprint_bad_fps_raises(self):
        with self.assertRaises(TemplateError):
            loader.build_blueprint("walk_segment", {"distance_m": 1.0},
                                   shot_id="SCENE_001_SHOT_004", fps=12)

    def test_generated_blueprints_validate_and_audit_clean(self):
        cases = [
            loader.build_walk_segment(
                shot_id="SCENE_001_SHOT_004", distance_m=1.35,
                start_x=0.0, start_z=-0.35, yaw_deg=0.0),
            loader.build_walk_segment(
                shot_id="SCENE_001_SHOT_004", distance_m=2.9),
            loader.build_walk_segment(
                shot_id="SCENE_001_SHOT_004", distance_m=1.35,
                yaw_deg=90.0),
            loader.build_sit_to_stand(
                shot_id="SCENE_001_SHOT_004",
                chair_position={"x": 0.0, "y": 0.45, "z": 0.0},
                chair_id="PROP_CHAIR_01", stand_target_z=0.35),
            loader.build_reach_and_grasp(
                shot_id="SCENE_001_SHOT_004",
                target_object_id="PROP_DOOR_HANDLE_01",
                target_position={"x": 0.35, "y": 1.02, "z": 1.56},
                target_state_before="neutral_horizontal",
                target_state_after="depressed_unlatched"),
            loader.build_reach_and_grasp(
                shot_id="SCENE_001_SHOT_004",
                target_object_id="PROP_MUG_01",
                target_position={"x": 0.5, "y": 1.0, "z": 1.2},
                target_state_before="on_table",
                target_state_after="in_hand"),
        ]
        for bp in cases:
            with self.subTest(shot=bp["metadata"]["shot_id"],
                              poses=len(bp["pose_timeline"])):
                _assert_clean(self, bp)


class StaticKinematicsTests(unittest.TestCase):
    """Phase 3 Buoc 1: build_blueprint tu khai object_kinematics cho
    moi prop cua shot (tinh [0, 0] cho ghe/ban/coc; giu nguyen logic
    cu cho cua/tay nam) + props co initial/final_angle_deg = 0, de
    audit Rule 3 het warning. mass_kg prop tinh la GIA DINH chua do.
    """

    def _warnings_of(self, audit):
        return [v for v in audit.get("violations", [])
                if v.get("severity") == "warning"]

    def _assert_audit_zero_warnings(self, bp):
        errors = validate_mod.validate_instance(bp, SCHEMA_DIR)
        self.assertEqual(errors, [], f"schema errors: {errors}")
        audit = auditor_mod.audit_blueprint(bp)
        self.assertEqual(
            _errors_of(audit), [],
            f"audit errors: {json.dumps(audit, indent=1)}")
        self.assertTrue(audit["passed"])
        self.assertEqual(
            self._warnings_of(audit), [],
            f"audit warnings: {json.dumps(audit, indent=1)}")

    def test_walk_static_target_fixed_kinematics(self):
        bp = loader.build_walk_segment(
            shot_id="SCENE_001_SHOT_004", distance_m=2.9,
            start_x=0.0, start_z=0.0, yaw_deg=0.0,
            target_label="PROP_TABLE_01")
        kinematics = bp["physics_constraints"]["object_kinematics"]
        self.assertEqual(len(kinematics), 1)
        entry = kinematics[0]
        self.assertEqual(entry["object_id"], "PROP_TABLE_01")
        self.assertEqual(entry["joint_type"], "fixed")
        self.assertEqual(entry["axis"], {"x": 0.0, "y": 1.0, "z": 0.0})
        # Pivot = diem dung truoc vat (loader khong nhan position cua
        # target trong walk_segment); khong phai vi tri khao sat cua ban.
        self.assertEqual(entry["pivot_point"],
                         {"x": 0.0, "y": 0.0, "z": 2.9})
        self.assertEqual((entry["min_limit"], entry["max_limit"]), (0, 0))
        self.assertEqual(entry["mass_kg"], 15.0)
        prop = bp["metadata"]["environment_state"]["props"][0]
        self.assertEqual(prop["object_id"], "PROP_TABLE_01")
        self.assertEqual(prop["initial_angle_deg"], 0)
        self.assertEqual(prop["final_angle_deg"], 0)
        self._assert_audit_zero_warnings(bp)

    def test_walk_door_kinematics_unchanged(self):
        bp = loader.build_walk_segment(
            shot_id="SCENE_001_SHOT_001", distance_m=1.35,
            start_x=0.0, start_z=-0.35, yaw_deg=0.0)
        kinematics = bp["physics_constraints"]["object_kinematics"]
        self.assertEqual(len(kinematics), 1)
        entry = kinematics[0]
        self.assertEqual(entry["object_id"], "PROP_DOOR_01")
        self.assertEqual(entry["joint_type"], "revolute")
        self.assertEqual((entry["min_limit"], entry["max_limit"]),
                         (0, 105))
        self.assertEqual(entry["mass_kg"], 22.0)
        self._assert_audit_zero_warnings(bp)

    def test_sit_chair_fixed_kinematics(self):
        bp = loader.build_sit_to_stand(
            shot_id="SCENE_001_SHOT_004",
            chair_position={"x": 0.0, "y": 0.45, "z": -0.61},
            chair_id="PROP_CHAIR_01")
        kinematics = bp["physics_constraints"]["object_kinematics"]
        self.assertEqual(len(kinematics), 1)
        entry = kinematics[0]
        self.assertEqual(entry["object_id"], "PROP_CHAIR_01")
        self.assertEqual(entry["joint_type"], "fixed")
        self.assertEqual(entry["axis"], {"x": 0.0, "y": 1.0, "z": 0.0})
        self.assertEqual(entry["pivot_point"],
                         {"x": 0.0, "y": 0.45, "z": -0.61})
        self.assertEqual((entry["min_limit"], entry["max_limit"]), (0, 0))
        self.assertEqual(entry["mass_kg"], 8.0)
        prop = bp["metadata"]["environment_state"]["props"][0]
        self.assertEqual(prop["initial_angle_deg"], 0)
        self.assertEqual(prop["final_angle_deg"], 0)
        self.assertEqual(prop["initial_state"], "occupied")
        self.assertEqual(prop["final_state"], "vacant")
        self._assert_audit_zero_warnings(bp)

    def test_reach_static_target_fixed_kinematics(self):
        bp = loader.build_reach_and_grasp(
            shot_id="SCENE_001_SHOT_004",
            target_object_id="PROP_COFFEE_CUP_01",
            target_position={"x": 0.35, "y": 0.98, "z": 3.2},
            target_state_before="on_table",
            target_state_after="held_in_hand")
        kinematics = bp["physics_constraints"]["object_kinematics"]
        self.assertEqual(len(kinematics), 1)
        entry = kinematics[0]
        self.assertEqual(entry["object_id"], "PROP_COFFEE_CUP_01")
        self.assertEqual(entry["joint_type"], "fixed")
        self.assertEqual(entry["pivot_point"],
                         {"x": 0.35, "y": 0.98, "z": 3.2})
        self.assertEqual((entry["min_limit"], entry["max_limit"]), (0, 0))
        self.assertEqual(entry["mass_kg"], 0.3)
        prop = bp["metadata"]["environment_state"]["props"][0]
        self.assertEqual(prop["initial_angle_deg"], 0)
        self.assertEqual(prop["final_angle_deg"], 0)
        # Sau grip van giu fixed [0, 0]: blueprint khong co position
        # timeline cho prop / delta_angle_deg cho coc.
        self.assertNotIn("delta_angle_deg",
                         json.dumps(bp["motion_timeline"]))
        self._assert_audit_zero_warnings(bp)

    def test_reach_unknown_static_target_default_mass(self):
        bp = loader.build_reach_and_grasp(
            shot_id="SCENE_001_SHOT_004",
            target_object_id="PROP_MUG_01",
            target_position={"x": 0.5, "y": 1.0, "z": 1.2},
            target_state_before="on_table",
            target_state_after="in_hand")
        entry = bp["physics_constraints"]["object_kinematics"][0]
        self.assertEqual(entry["joint_type"], "fixed")
        self.assertEqual(entry["mass_kg"], 1.0)
        self._assert_audit_zero_warnings(bp)

    def test_reach_handle_kinematics_unchanged(self):
        bp = loader.build_reach_and_grasp(
            shot_id="SCENE_001_SHOT_004",
            target_object_id="PROP_DOOR_HANDLE_01",
            target_position={"x": 0.35, "y": 1.02, "z": 1.56},
            target_state_before="neutral_horizontal",
            target_state_after="depressed_unlatched")
        by_id = {k["object_id"]: k for k in
                 bp["physics_constraints"]["object_kinematics"]}
        self.assertEqual(set(by_id), {"PROP_DOOR_HANDLE_01", "PROP_DOOR_01"})
        handle = by_id["PROP_DOOR_HANDLE_01"]
        self.assertEqual(handle["joint_type"], "revolute")
        self.assertEqual((handle["min_limit"], handle["max_limit"]),
                         (-45, 0))
        self.assertEqual(handle["mass_kg"], 0.4)
        self.assertEqual(handle["latch_release_angle_deg"], -35)
        self.assertEqual(by_id["PROP_DOOR_01"]["mass_kg"], 22.0)
        self._assert_audit_zero_warnings(bp)


class ExpandedTemplatesTests(unittest.TestCase):
    def _assert_valid_and_zero_warnings(self, bp):
        errors = validate_mod.validate_instance(bp, SCHEMA_DIR)
        self.assertEqual(errors, [], f"Schema validation failed: {errors}")
        res = auditor_mod.audit_blueprint(bp)
        self.assertTrue(res["passed"], f"Auditor failed: {res}")
        self.assertEqual(res["errors"], 0, f"Auditor errors: {res['violations']}")
        self.assertEqual(res["warnings"], 0, f"Auditor warnings: {res['violations']}")

    def test_stand_to_sit_validates_and_audits_clean(self):
        bp = loader.build_stand_to_sit(
            shot_id="SCENE_010_SHOT_001",
            chair_position={"x": 0.0, "y": 0.45, "z": 1.2},
            chair_id="PROP_CHAIR_01",
        )
        self._assert_valid_and_zero_warnings(bp)
        self.assertTrue(bp["pose_timeline"][-1]["contacts"][-1]["active"])

    def test_turn_and_look_validates_and_audits_clean(self):
        bp = loader.build_turn_and_look(
            shot_id="SCENE_010_SHOT_002",
            target_yaw_deg=90.0,
            gaze_target="PROP_DOOR_01",
        )
        self._assert_valid_and_zero_warnings(bp)
        self.assertEqual(bp["pose_timeline"][-1]["root"]["orientation"]["yaw"], 90.0)

    def test_open_door_validates_and_audits_clean(self):
        bp = loader.build_open_door(
            shot_id="SCENE_010_SHOT_003",
            door_position={"x": -0.45, "y": 0.0, "z": 1.6},
            open_angle_deg=85.0,
        )
        self._assert_valid_and_zero_warnings(bp)
        props = {p["object_id"]: p for p in bp["metadata"]["environment_state"]["props"]}
        self.assertEqual(props["PROP_DOOR_01"]["final_angle_deg"], 85.0)

    def test_carry_and_place_validates_and_audits_clean(self):
        bp = loader.build_carry_and_place(
            shot_id="SCENE_010_SHOT_004",
            target_object_id="PROP_COFFEE_CUP_01",
            place_position={"x": 0.35, "y": 0.98, "z": 2.0},
        )
        self._assert_valid_and_zero_warnings(bp)
        end_contacts = [c for c in bp["pose_timeline"][-1]["contacts"] if c["target_object_id"] == "PROP_COFFEE_CUP_01"]
        self.assertTrue(end_contacts and not end_contacts[0]["active"])

    def test_dialogue_exchange_validates_and_audits_clean(self):
        bp = loader.build_dialogue_exchange(
            shot_id="SCENE_010_SHOT_005",
            posture="standing",
            gaze_target="CHAR_LISTENER_01",
            dialogue_text="Xin chao, moi ban vao phong hop.",
        )
        self._assert_valid_and_zero_warnings(bp)


if __name__ == "__main__":
    unittest.main()
