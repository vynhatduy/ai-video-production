"""TDD RED: chain-continuity tests Shot01 -> Handoff001-002 -> Shot02
-> Handoff002-003 -> Shot03.

Expected values are taken verbatim from:
- motion-blueprint/examples/shot-002-open-door.blueprint.json (Shot 02 t=0)
- motion-blueprint/examples/shot-003-step-through.blueprint.json (Shot 03 t=0)
- motion-blueprint/examples/handoff-002-to-003.json
- continuity-engine/handoff_transformer.py (extract_and_handoff rules)

Strict full-dict equality is required on both links:
handoff-001.start_pose == Shot 02 t=0 and handoff-002.start_pose ==
Shot 03 t=0. The transformer inherits semantic_summary from the source
shot's end pose, and Shot 02 t=0 is POSE_S02_00_START, so no field is
exempted.
"""

import importlib.util
import json
import pathlib
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "motion-blueprint/examples"
SHOT01 = EXAMPLES / "shot-001-walk-approach.blueprint.json"
SHOT02 = EXAMPLES / "shot-002-open-door.blueprint.json"
SHOT03 = EXAMPLES / "shot-003-step-through.blueprint.json"
HANDOFF_001 = EXAMPLES / "handoff-001-to-002.json"
HANDOFF_002 = EXAMPLES / "handoff-002-to-003.json"


def load_module(name, rel_path):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


handoff_transformer = load_module(
    "handoff_transformer", "continuity-engine/handoff_transformer.py")
validate_blueprint = load_module(
    "validate_blueprint", "motion-blueprint/validation/validate_blueprint.py")


def load_json(path):
    with open(path) as f:
        return json.load(f)


def pose_at(shot, t):
    return [p for p in shot["pose_timeline"] if p["timestamp_sec"] == t][0]


def end_pose(shot):
    return max(shot["pose_timeline"], key=lambda p: p["timestamp_sec"])


class TestShot01(unittest.TestCase):
    def test_shot01_validates_zero_errors(self):
        errors = validate_blueprint.validate_file(SHOT01)
        self.assertEqual(errors, [])

    def test_shot01_identity(self):
        shot01 = load_json(SHOT01)
        self.assertEqual(shot01["blueprint_id"], "MB_SCENE_001_SHOT_001")
        self.assertEqual(shot01["schema_version"], "1.1.0")
        meta = shot01["metadata"]
        self.assertEqual(meta["shot_id"], "SCENE_001_SHOT_001")
        self.assertEqual(meta["scene_id"], "SCENE_001")
        self.assertEqual(meta["duration_sec"], 1.8)
        self.assertEqual(meta["fps"], 24)
        self.assertEqual(meta["environment_id"], "ENV_OFFICE_HALLWAY_01")
        self.assertEqual(meta["continuity_type"], "continuous")
        self.assertEqual(
            shot01["physics_constraints"]["physics_level"], "M2")

    def test_shot01_start_pose(self):
        shot01 = load_json(SHOT01)
        start = pose_at(shot01, 0.0)
        self.assertEqual(start["root"]["position"],
                         {"x": 0.0, "y": 0.0, "z": -0.35})
        self.assertEqual(start["root"]["orientation"],
                         {"pitch": 0, "yaw": 0, "roll": 0})
        self.assertEqual(start["character_id"], "CHAR_PROTAGONIST_01")

    def test_shot01_end_pose_stops_before_door(self):
        shot01 = load_json(SHOT01)
        end = end_pose(shot01)
        self.assertEqual(end["timestamp_sec"], 1.8)
        self.assertEqual(end["root"]["position"],
                         {"x": 0.0, "y": 0.0, "z": 1.0})
        self.assertEqual(end["root"]["orientation"],
                         {"pitch": 0, "yaw": 0, "roll": 0})
        self.assertEqual(end["root"]["velocity"],
                         {"x": 0.0, "y": 0.0, "z": 0.0})
        self.assertEqual(end["body"]["posture"], "standing")
        last_motion = max(shot01["motion_timeline"],
                          key=lambda m: m["end_time_sec"])
        self.assertEqual(last_motion["end_pose_id"], end["pose_id"])
        self.assertEqual(last_motion["end_time_sec"], 1.8)

    def test_shot01_door_stays_closed(self):
        shot01 = load_json(SHOT01)
        by_id = {p["object_id"]: p
                 for p in shot01["metadata"]["environment_state"]["props"]}
        door = by_id["PROP_DOOR_01"]
        self.assertEqual(door["initial_state"], "closed_latched")
        self.assertEqual(door["final_state"], "closed_latched")
        self.assertEqual(door["initial_angle_deg"], 0)
        self.assertEqual(door["final_angle_deg"], 0)
        handle = by_id["PROP_DOOR_HANDLE_01"]
        self.assertEqual(handle["initial_state"], "neutral_horizontal")
        self.assertEqual(handle["final_state"], "neutral_horizontal")
        self.assertEqual(handle["initial_angle_deg"], 0)
        self.assertEqual(handle["final_angle_deg"], 0)

    def test_shot01_walk_is_monotonic_and_decelerating(self):
        shot01 = load_json(SHOT01)
        poses = sorted(shot01["pose_timeline"],
                       key=lambda p: p["timestamp_sec"])
        zs = [p["root"]["position"]["z"] for p in poses]
        self.assertEqual(zs[0], -0.35)
        self.assertEqual(zs[-1], 1.0)
        for a, b in zip(zs, zs[1:]):
            self.assertLess(a, b)
        vels = [p["root"]["velocity"]["z"] for p in poses]
        for a, b in zip(vels, vels[1:]):
            self.assertGreaterEqual(a, b)
        self.assertEqual(vels[-1], 0.0)

    def test_shot01_m2_has_no_object_interaction(self):
        # M2 = balance tier: the character never touches the door --
        # no motion event moves a prop and no contact targets it.
        # The door hinge itself IS declared in object_kinematics
        # (same revolute hinge as M3 Shots 02-03), statically locked
        # at 0 deg, so the auditor can check its joint limits and
        # Shot 01 audits with 0 warnings.
        shot01 = load_json(SHOT01)
        physics = shot01["physics_constraints"]
        self.assertIn("gravity", physics)
        self.assertIn("contact_constraints", physics)
        for event in shot01["motion_timeline"]:
            self.assertFalse(event.get("affected_objects"))
        for pose in shot01["pose_timeline"]:
            for contact in pose.get("contacts", []):
                self.assertNotEqual(contact["target_object_id"],
                                    "PROP_DOOR_01")
        kinematics = physics.get("object_kinematics", [])
        self.assertEqual(
            [k["object_id"] for k in kinematics], ["PROP_DOOR_01"])
        door = kinematics[0]
        self.assertEqual(door["joint_type"], "revolute")
        self.assertEqual((door["min_limit"], door["max_limit"]),
                         (0, 105))


class TestHandoff001To002(unittest.TestCase):
    def test_handoff001_ids_and_continuity(self):
        handoff = load_json(HANDOFF_001)
        self.assertEqual(
            handoff["handoff_id"],
            "HANDOFF_SCENE_001_SHOT_001_TO_SCENE_001_SHOT_002")
        self.assertEqual(handoff["source_shot_id"], "SCENE_001_SHOT_001")
        self.assertEqual(handoff["target_shot_id"], "SCENE_001_SHOT_002")
        self.assertEqual(handoff["continuity_type"], "continuous")
        self.assertEqual(handoff["characters"], [
            {"character_id": "CHAR_PROTAGONIST_01",
             "asset_version": "v1.0.0", "role": "primary"}])

    def test_handoff001_start_pose_matches_shot02_t0(self):
        # Strict 100% full-dict equality: no field exempted.
        handoff = load_json(HANDOFF_001)
        shot02 = load_json(SHOT02)
        self.assertEqual(handoff["start_pose"], pose_at(shot02, 0.0))

    def test_shot02_source_handoff_id_matches_handoff001(self):
        handoff = load_json(HANDOFF_001)
        shot02 = load_json(SHOT02)
        self.assertEqual(shot02["metadata"]["source_handoff_id"],
                         handoff["handoff_id"])

    def test_handoff001_env_promotes_door_closed(self):
        handoff = load_json(HANDOFF_001)
        shot02 = load_json(SHOT02)
        env = handoff["environment_state_start"]
        self.assertEqual(env["environment_id"], "ENV_OFFICE_HALLWAY_01")
        self.assertEqual(env["lighting_preset"], "indoor_neutral_daylight")
        self.assertEqual(env["time_of_day"], "morning")
        by_id = {p["object_id"]: p for p in env["props"]}
        door = by_id["PROP_DOOR_01"]
        self.assertEqual(door["initial_state"], "closed_latched")
        self.assertEqual(door["initial_angle_deg"], 0)
        self.assertEqual(door["position"], {"x": -0.45, "y": 0.0, "z": 1.6})
        handle = by_id["PROP_DOOR_HANDLE_01"]
        self.assertEqual(handle["initial_state"], "neutral_horizontal")
        self.assertEqual(handle["initial_angle_deg"], 0)
        self.assertEqual(handle["position"],
                         {"x": 0.35, "y": 1.02, "z": 1.56})
        # Shot 02 initial env must equal what Shot 01 hands off.
        shot02_props = {p["object_id"]: p for p in
                        shot02["metadata"]["environment_state"]["props"]}
        for object_id, prop in by_id.items():
            self.assertEqual(prop["initial_state"],
                             shot02_props[object_id]["initial_state"])
            self.assertEqual(prop["initial_angle_deg"],
                             shot02_props[object_id]["initial_angle_deg"])

    def test_handoff001_regenerated_matches_file(self):
        # The file on disk must be exactly what the transformer produces
        # from Shot 01 (no hand edits to force a match).
        shot01 = load_json(SHOT01)
        regenerated = handoff_transformer.extract_and_handoff(
            shot01, "SCENE_001_SHOT_002")
        self.assertEqual(regenerated, load_json(HANDOFF_001))


class TestHandoff002To003Chain(unittest.TestCase):
    def test_handoff002_start_pose_equals_shot03_t0_full_dict(self):
        handoff = load_json(HANDOFF_002)
        shot03 = load_json(SHOT03)
        self.assertEqual(handoff["start_pose"], pose_at(shot03, 0.0))

    def test_handoff002_regenerated_matches_file(self):
        shot02 = load_json(SHOT02)
        regenerated = handoff_transformer.extract_and_handoff(
            shot02, "SCENE_001_SHOT_003")
        self.assertEqual(regenerated, load_json(HANDOFF_002))


class TestFullChain(unittest.TestCase):
    def test_chain_root_positions_connect(self):
        shot01, shot02, shot03 = (load_json(p) for p in
                                  (SHOT01, SHOT02, SHOT03))
        self.assertEqual(end_pose(shot01)["root"]["position"],
                         pose_at(shot02, 0.0)["root"]["position"])
        self.assertEqual(end_pose(shot02)["root"]["position"],
                         pose_at(shot03, 0.0)["root"]["position"])
        self.assertEqual(end_pose(shot01)["root"]["velocity"],
                         {"x": 0.0, "y": 0.0, "z": 0.0})


if __name__ == "__main__":
    unittest.main()
