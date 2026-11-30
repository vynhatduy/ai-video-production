"""TDD RED: tests for continuity-engine/handoff_transformer.py.

The implementation does not exist yet, so importing this module must fail
with ModuleNotFoundError / FileNotFoundError. That is the expected RED state.

Expected values are taken verbatim from:
- shot-system/state-handoff.md (handoff contract, section 2-3)
- motion-blueprint/examples/shot-002-open-door.blueprint.json (Shot 02 data)
- motion-blueprint/schemas/*.schema.json (Draft 2020-12)

NOTE on a contradiction in the source doc: state-handoff.md section 2
pseudo-code step 4 computes ``dt = gap_sec if continuity_type ==
"continuous" else 0.0`` (continuous extrapolates, everything else does
not). That contradicts the prose in section 1.3 ("continuous cut (zero
frame-gap)", micro-gap advances by ``v * dt``) and the task contract.
These tests follow the PROSE / task contract: only a non-continuous
type (e.g. "matching") with a declared gap extrapolates; "continuous"
always keeps the end pose position unchanged.
"""

import copy
import importlib.util
import json
import pathlib
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
SHOT02 = REPO / "motion-blueprint/examples/shot-002-open-door.blueprint.json"
SCHEMA_DIR = REPO / "motion-blueprint/schemas"
TARGET_SHOT = "SCENE_001_SHOT_003"


def load_module(name, rel_path):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


handoff_transformer = load_module(
    "handoff_transformer", "continuity-engine/handoff_transformer.py")


def load_shot02():
    with open(SHOT02) as f:
        return json.load(f)


def end_pose(shot02):
    return max(shot02["pose_timeline"], key=lambda p: p["timestamp_sec"])


def make_validator():
    """Draft202012Validator for the root schema, refs resolved from disk."""
    from jsonschema import Draft202012Validator
    from jsonschema.validators import RefResolver

    schemas = {}
    for name in ("motion-blueprint.schema.json", "pose.schema.json",
                 "motion-event.schema.json", "physics-constraints.schema.json"):
        with open(SCHEMA_DIR / name) as f:
            schemas[name] = json.load(f)
    base = SCHEMA_DIR.as_uri() + "/"
    store = {base + name: schema for name, schema in schemas.items()}
    for schema in schemas.values():
        store[schema["$id"]] = schema
    resolver = RefResolver(
        base_uri=base,
        referrer=schemas["motion-blueprint.schema.json"],
        store=store)
    return Draft202012Validator(
        schemas["motion-blueprint.schema.json"], resolver=resolver)


class TestExtractAndHandoff(unittest.TestCase):
    def test_handoff_ids_and_continuity_type(self):
        result = handoff_transformer.extract_and_handoff(
            load_shot02(), TARGET_SHOT)
        self.assertEqual(
            result["handoff_id"],
            "HANDOFF_SCENE_001_SHOT_002_TO_SCENE_001_SHOT_003")
        self.assertEqual(result["source_shot_id"], "SCENE_001_SHOT_002")
        self.assertEqual(result["target_shot_id"], TARGET_SHOT)
        self.assertEqual(result["continuity_type"], "continuous")

    def test_identity_lock(self):
        result = handoff_transformer.extract_and_handoff(
            load_shot02(), TARGET_SHOT)
        self.assertEqual(result["characters"], [
            {"character_id": "CHAR_PROTAGONIST_01",
             "asset_version": "v1.0.0", "role": "primary"}])

    def test_prop_promotion(self):
        result = handoff_transformer.extract_and_handoff(
            load_shot02(), TARGET_SHOT)
        env = result["environment_state_start"]
        self.assertEqual(env["environment_id"], "ENV_OFFICE_HALLWAY_01")
        self.assertEqual(env["lighting_preset"], "indoor_neutral_daylight")
        self.assertEqual(env["time_of_day"], "morning")
        by_id = {p["object_id"]: p for p in env["props"]}
        door = by_id["PROP_DOOR_01"]
        self.assertEqual(door["initial_state"], "open")
        self.assertEqual(door["initial_angle_deg"], 75)
        self.assertEqual(door["position"], {"x": -0.45, "y": 0.0, "z": 1.6})
        handle = by_id["PROP_DOOR_HANDLE_01"]
        self.assertEqual(handle["initial_state"], "depressed_unlatched")
        self.assertEqual(handle["initial_angle_deg"], -40)
        self.assertEqual(handle["position"],
                         {"x": 0.35, "y": 1.02, "z": 1.56})

    def test_start_pose_inherits_end_pose(self):
        shot02 = load_shot02()
        result = handoff_transformer.extract_and_handoff(shot02, TARGET_SHOT)
        start = result["start_pose"]
        end = end_pose(shot02)
        self.assertEqual(start["pose_id"], "POSE_S03_00_START")
        self.assertEqual(start["timestamp_sec"], 0.0)
        self.assertEqual(start["representation"], "hybrid")
        self.assertEqual(start["coordinate_space"], "world")
        # Continuous cut: root inherited directly, zero frame-gap.
        self.assertEqual(start["root"]["position"],
                         {"x": 0.04, "y": 0.0, "z": 1.28})
        self.assertEqual(start["root"]["orientation"],
                         {"pitch": 0, "yaw": -6, "roll": 0})
        self.assertEqual(start["root"]["velocity"],
                         {"x": 0.02, "y": 0.0, "z": 0.25})
        self.assertEqual(start["body"]["posture"], "stepping_through")
        for joint in ("right_shoulder", "right_elbow", "right_hand",
                      "left_foot", "right_foot"):
            self.assertIn(joint, start["joints"])
            self.assertEqual(start["joints"][joint], end["joints"][joint])

    def test_contacts_carry_over_with_renamed_ids(self):
        result = handoff_transformer.extract_and_handoff(
            load_shot02(), TARGET_SHOT)
        contacts = result["start_pose"]["contacts"]
        self.assertEqual(len(contacts), 3)
        self.assertEqual(
            [c["contact_id"] for c in contacts],
            ["CNT_S03_LFOOT_FLOOR", "CNT_S03_RFOOT_FLOOR",
             "CNT_S03_RHAND_HANDLE"])
        self.assertTrue(all(c["active"] is True for c in contacts))
        rhand = contacts[2]
        self.assertEqual(rhand["grip_strength"], 0.6)
        self.assertEqual(rhand["contact_point"],
                         {"x": -0.24, "y": 0.98, "z": 2.37})

    def test_micro_gap_matching_extrapolates_by_velocity(self):
        result = handoff_transformer.extract_and_handoff(
            load_shot02(), TARGET_SHOT,
            continuity_type="matching", gap_sec=0.5)
        pos = result["start_pose"]["root"]["position"]
        # z: 1.28 + 0.25 * 0.5 == 1.405 ; x: 0.04 + 0.02 * 0.5 == 0.05
        self.assertAlmostEqual(pos["z"], 1.405, places=4)
        self.assertAlmostEqual(pos["x"], 0.05, places=4)
        self.assertAlmostEqual(pos["y"], 0.0, places=4)

    def test_continuous_ignores_gap(self):
        result = handoff_transformer.extract_and_handoff(
            load_shot02(), TARGET_SHOT,
            continuity_type="continuous", gap_sec=0.5)
        self.assertEqual(result["start_pose"]["root"]["position"],
                         {"x": 0.04, "y": 0.0, "z": 1.28})

    def test_terminal_pose_mismatch_raises(self):
        bad = load_shot02()
        bad["motion_timeline"][-1]["end_pose_id"] = "POSE_S02_00_READY"
        with self.assertRaisesRegex(ValueError, "Terminal pose mismatch"):
            handoff_transformer.extract_and_handoff(bad, TARGET_SHOT)

    def test_invalid_continuity_type_raises(self):
        with self.assertRaises(ValueError):
            handoff_transformer.extract_and_handoff(
                load_shot02(), TARGET_SHOT, continuity_type="teleport")

    def test_missing_keys_raise_value_error_not_key_error(self):
        for missing in ("pose_timeline", "motion_timeline", "metadata"):
            with self.subTest(missing=missing):
                bad = load_shot02()
                del bad[missing]
                with self.assertRaises(ValueError):
                    handoff_transformer.extract_and_handoff(bad, TARGET_SHOT)

    def test_input_blueprint_is_not_mutated(self):
        shot02 = load_shot02()
        before = copy.deepcopy(shot02)
        handoff_transformer.extract_and_handoff(shot02, TARGET_SHOT)
        self.assertEqual(shot02, before)


class TestBootstrapNextBlueprint(unittest.TestCase):
    def _bootstrap(self, **kwargs):
        shot02 = load_shot02()
        handoff = handoff_transformer.extract_and_handoff(shot02, TARGET_SHOT)
        kwargs.setdefault("target_duration_sec", 2.0)
        kwargs.setdefault("fps", 24)
        blueprint = handoff_transformer.bootstrap_next_blueprint(
            handoff, **kwargs)
        return handoff, blueprint

    def test_bootstrap_skeleton_fields(self):
        handoff, bp = self._bootstrap()
        self.assertEqual(bp["schema_version"], "1.1.0")
        self.assertEqual(bp["blueprint_id"], "MB_SCENE_001_SHOT_003")
        self.assertEqual(bp["metadata"]["shot_id"], TARGET_SHOT)
        self.assertEqual(bp["metadata"]["scene_id"], "SCENE_001")
        self.assertEqual(bp["metadata"]["duration_sec"], 2.0)
        self.assertEqual(bp["metadata"]["fps"], 24)
        self.assertEqual(bp["metadata"]["source_handoff_id"],
                         handoff["handoff_id"])
        first_prop = bp["metadata"]["environment_state"]["props"][0]
        self.assertEqual(first_prop["initial_state"], "open")
        self.assertEqual(first_prop["final_state"], "open")
        self.assertEqual(bp["pose_timeline"][0], handoff["start_pose"])
        self.assertEqual(bp["pose_timeline"][0]["pose_id"],
                         "POSE_S03_00_START")
        self.assertEqual(bp["pose_timeline"][0]["timestamp_sec"], 0.0)
        self.assertGreaterEqual(len(bp["pose_timeline"]), 2)
        self.assertGreaterEqual(len(bp["motion_timeline"]), 1)
        first_motion = bp["motion_timeline"][0]
        self.assertEqual(first_motion["start_pose_id"],
                         bp["pose_timeline"][0]["pose_id"])
        self.assertEqual(first_motion["end_pose_id"],
                         bp["pose_timeline"][-1]["pose_id"])
        self.assertEqual(bp["physics_constraints"]["physics_level"], "M3")
        self.assertIs(bp["validation"]["human_review_required"], True)

    def test_bootstrap_skeleton_valid_against_schema(self):
        _, bp = self._bootstrap()
        errors = sorted(make_validator().iter_errors(bp),
                        key=lambda e: list(e.path))
        self.assertEqual(
            [f"{list(e.path)}: {e.message}" for e in errors], [])


if __name__ == "__main__":
    unittest.main()
