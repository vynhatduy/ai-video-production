"""TDD RED: tests for generation-adapter/blueprint_compiler.py.

The implementation does not exist yet, so importing this module must fail
with ModuleNotFoundError / FileNotFoundError. That is the expected RED state.

Expected values are taken verbatim from:
- motion-blueprint/examples/shot-002-open-door.blueprint.json (Shot 02 data)
- motion-blueprint/schemas/*.schema.json (fps enum 24/25/30/60)

NOTE: the task contract does not pin the inner shape of
``spatial_control_tracks`` (``prop_angle_tracks`` / ``contact_tracks``)
beyond the values they must carry, so the helpers below accept the two
reasonable shapes (dict keyed by id, or list of entries carrying the id)
and check the VALUES (angles, grip) rather than one guessed layout.
"""

import importlib.util
import json
import pathlib
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
SHOT01 = REPO / "motion-blueprint/examples/shot-001-walk-approach.blueprint.json"
SHOT02 = REPO / "motion-blueprint/examples/shot-002-open-door.blueprint.json"
SHOT03 = REPO / "motion-blueprint/examples/shot-003-step-through.blueprint.json"


def load_module(name, rel_path):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


blueprint_compiler = load_module(
    "blueprint_compiler", "generation-adapter/blueprint_compiler.py")


def load_shot01():
    with open(SHOT01) as f:
        return json.load(f)


def load_shot02():
    with open(SHOT02) as f:
        return json.load(f)


def load_shot03():
    with open(SHOT03) as f:
        return json.load(f)


def find_prop(props, object_id):
    """props may be a list of dicts or a dict keyed by object_id."""
    if isinstance(props, dict):
        entry = props.get(object_id)
        return entry if isinstance(entry, dict) else {"object_id": object_id}
    for entry in props:
        if isinstance(entry, dict) and entry.get("object_id") == object_id:
            return entry
        if isinstance(entry, dict) and entry.get("prop_id") == object_id:
            return entry
    raise AssertionError(f"prop {object_id} not found in {props!r}")


def find_track(tracks, object_id):
    """Tracks may be a dict keyed by id or a list of entries with an id."""
    if isinstance(tracks, dict):
        if object_id in tracks:
            return tracks[object_id]
        raise AssertionError(f"track {object_id} not found in {tracks!r}")
    for entry in tracks:
        if isinstance(entry, dict) and entry.get(
                "object_id", entry.get("prop_id", entry.get("contact_id"))) \
                == object_id:
            for key in ("keyframes", "track", "points", "values"):
                if key in entry:
                    return entry[key]
            return entry
    raise AssertionError(f"track {object_id} not found in {tracks!r}")


def angle_of(keyframe):
    if isinstance(keyframe, (int, float)):
        return keyframe
    for key in ("angle_deg", "angle", "value", "degrees"):
        if key in keyframe:
            return keyframe[key]
    raise AssertionError(f"no angle in keyframe {keyframe!r}")


def point_time(point):
    for key in ("timestamp_sec", "time_sec", "time", "t"):
        if key in point:
            return point[key]
    raise AssertionError(f"no timestamp in trajectory point {point!r}")


def point_position(point):
    for key in ("position", "root_position", "pos"):
        if key in point:
            return point[key]
    raise AssertionError(f"no position in trajectory point {point!r}")


def grip_of(entry):
    """Grip strength of a contact track entry (or its last keyframe)."""
    if isinstance(entry, list):
        return grip_of(entry[-1])
    if isinstance(entry, dict):
        for key in ("grip_strength", "final_grip_strength", "grip"):
            if key in entry:
                return entry[key]
        for key in ("keyframes", "track", "points"):
            if key in entry:
                return grip_of(entry[key][-1])
    raise AssertionError(f"no grip_strength in contact entry {entry!r}")


EXPECTED_PHASE_TIMES = [(0.0, 0.5), (0.5, 0.7), (0.7, 0.95),
                        (0.95, 1.35), (1.35, 2.4)]


class TestCompileBlueprint(unittest.TestCase):
    def test_returns_all_four_sections(self):
        result = blueprint_compiler.compile_blueprint(load_shot02())
        self.assertEqual(
            set(result.keys()),
            {"global_scene_lock", "temporal_phase_prompts",
             "spatial_control_tracks", "physics_negative_constraints"})

    def test_global_scene_lock(self):
        lock = blueprint_compiler.compile_blueprint(
            load_shot02())["global_scene_lock"]
        self.assertEqual(lock["shot_id"], "SCENE_001_SHOT_002")
        self.assertEqual(lock["character_id"], "CHAR_PROTAGONIST_01")
        self.assertEqual(lock["asset_version"], "v1.0.0")
        self.assertEqual(lock["lighting_preset"], "indoor_neutral_daylight")
        self.assertEqual(lock["environment_id"], "ENV_OFFICE_HALLWAY_01")
        self.assertEqual(lock["duration_sec"], 2.4)
        self.assertEqual(lock["fps"], 24)
        door = find_prop(lock["props"], "PROP_DOOR_01")
        self.assertEqual(door["initial_angle_deg"], 0)
        self.assertEqual(door["final_angle_deg"], 75)

    def test_temporal_phase_prompts(self):
        phases = blueprint_compiler.compile_blueprint(
            load_shot02())["temporal_phase_prompts"]
        self.assertEqual(len(phases), 5)
        self.assertEqual(
            [(p["start_time_sec"], p["end_time_sec"]) for p in phases],
            EXPECTED_PHASE_TIMES)
        by_id = {p["motion_id"]: p for p in phases}
        self.assertEqual(
            sorted(by_id),
            ["MOT_S02_01_HAND_APPROACH", "MOT_S02_02_HAND_CONTACT",
             "MOT_S02_03_GRIP", "MOT_S02_04_HANDLE_ROTATION",
             "MOT_S02_05_DOOR_MOVEMENT"])
        for phase in phases:
            self.assertIn("action_phase", phase)
            self.assertIsInstance(phase["prompt"], str)
            self.assertTrue(phase["prompt"].strip(),
                            f"empty prompt for {phase['motion_id']}")
        door_prompt = by_id["MOT_S02_05_DOOR_MOVEMENT"]["prompt"]
        self.assertIn("75", door_prompt)
        self.assertIn("door", door_prompt.lower())

    def test_spatial_control_tracks(self):
        tracks = blueprint_compiler.compile_blueprint(
            load_shot02())["spatial_control_tracks"]
        root = tracks["root_trajectory"]
        self.assertEqual(len(root), 6)
        self.assertEqual(point_time(root[0]), 0.0)
        self.assertEqual(point_position(root[0]),
                         {"x": 0.0, "y": 0.0, "z": 1.0})
        self.assertEqual(point_time(root[-1]), 2.4)
        self.assertEqual(point_position(root[-1]),
                         {"x": 0.04, "y": 0.0, "z": 1.28})
        door_track = find_track(tracks["prop_angle_tracks"], "PROP_DOOR_01")
        self.assertEqual(angle_of(door_track[0]), 0)
        self.assertEqual(angle_of(door_track[-1]), 75)
        handle_track = find_track(
            tracks["contact_tracks"], "CNT_S02_RHAND_HANDLE")
        self.assertEqual(grip_of(handle_track), 0.6)

    def test_prop_angle_tracks_follow_motion_windows(self):
        # A prop's delta applies ONLY over the motion event that moves
        # it ([start_time_sec, end_time_sec]): before the window the
        # track holds the initial angle, inside it the driver linearly
        # interpolates between the window keyframes, after it the track
        # holds the final angle. A prop no event touches stays at its
        # initial angle for the whole shot.
        # Shot 02: door moves in MOT_S02_05 [1.35, 2.4] 0->75;
        # handle moves in MOT_S02_04 [0.95, 1.35] 0->-40.
        tracks02 = blueprint_compiler.compile_blueprint(
            load_shot02())["spatial_control_tracks"]["prop_angle_tracks"]
        self.assertEqual(
            [(point_time(k), angle_of(k))
             for k in find_track(tracks02, "PROP_DOOR_01")],
            [(0.0, 0), (1.35, 0), (2.4, 75)])
        self.assertEqual(
            [(point_time(k), angle_of(k))
             for k in find_track(tracks02, "PROP_DOOR_HANDLE_01")],
            [(0.0, 0), (0.95, 0), (1.35, -40)])
        # Shot 03: door moves in MOT_S03_03 [1.4, 2.0] 75->85;
        # handle is untouched (single keyframe, holds -40).
        tracks03 = blueprint_compiler.compile_blueprint(
            load_shot03())["spatial_control_tracks"]["prop_angle_tracks"]
        self.assertEqual(
            [(point_time(k), angle_of(k))
             for k in find_track(tracks03, "PROP_DOOR_01")],
            [(0.0, 75), (1.4, 75), (2.0, 85)])
        self.assertEqual(
            [(point_time(k), angle_of(k))
             for k in find_track(tracks03, "PROP_DOOR_HANDLE_01")],
            [(0.0, -40)])
        # Shot 01: no event touches any prop; both tracks are a
        # single keyframe holding the initial angle (0 deg).
        tracks01 = blueprint_compiler.compile_blueprint(
            load_shot01())["spatial_control_tracks"]["prop_angle_tracks"]
        for object_id in ("PROP_DOOR_01", "PROP_DOOR_HANDLE_01"):
            self.assertEqual(
                [(point_time(k), angle_of(k))
                 for k in find_track(tracks01, object_id)],
                [(0.0, 0)])

    def test_prop_angle_track_accumulates_sequential_events(self):
        # Two events move the same prop in sequence; each delta
        # applies over its own window and the angles accumulate.
        # A final_angle beyond the last event end adds a tail
        # keyframe at duration_sec.
        blueprint = {
            "metadata": {
                "duration_sec": 2.5, "fps": 24,
                "environment_state": {"props": [
                    {"object_id": "PROP_DOOR_01",
                     "initial_angle_deg": 0, "final_angle_deg": 55},
                ]},
            },
            "pose_timeline": [
                {"timestamp_sec": 0.0,
                 "root": {"position": {"x": 0, "y": 0, "z": 0},
                          "orientation": {"pitch": 0, "yaw": 0,
                                          "roll": 0}},
                 "contacts": []},
            ],
            "motion_timeline": [
                {"start_time_sec": 0.5, "end_time_sec": 1.0,
                 "affected_objects": [
                     {"object_id": "PROP_DOOR_01",
                      "delta_angle_deg": 30}]},
                {"start_time_sec": 1.5, "end_time_sec": 2.0,
                 "affected_objects": [
                     {"object_id": "PROP_DOOR_01",
                      "delta_angle_deg": 20}]},
            ],
        }
        track = blueprint_compiler._build_spatial_control_tracks(
            blueprint)["prop_angle_tracks"]["PROP_DOOR_01"]
        self.assertEqual(
            [(point_time(k), angle_of(k)) for k in track],
            [(0.0, 0), (0.5, 0), (1.0, 30),
             (1.5, 30), (2.0, 50), (2.5, 55)])

    def test_physics_negative_constraints(self):
        constraints = blueprint_compiler.compile_blueprint(
            load_shot02())["physics_negative_constraints"]
        self.assertIsInstance(constraints, list)
        self.assertTrue(constraints, "no negative constraints produced")
        texts = []
        for item in constraints:
            self.assertIsInstance(item, dict)
            self.assertIsInstance(item["constraint"], str)
            self.assertTrue(item["constraint"].strip())
            self.assertIn("reason", item)
            texts.append((item["constraint"] + " "
                          + str(item["reason"])).lower())
        joined = " ".join(texts)
        self.assertIn("handle", joined)
        self.assertTrue("penetrat" in joined or "through" in joined,
                        "no constraint forbids the hand passing through "
                        "the handle while grip is active")
        self.assertTrue("slip" in joined or "sliding" in joined,
                        "no constraint forbids foot sliding")
        self.assertTrue("slam" in joined or "close" in joined,
                        "no constraint forbids the door slamming shut "
                        "on its own")

    def test_invalid_blueprint_raises(self):
        bad = load_shot02()
        bad["metadata"]["fps"] = 48  # not in schema enum [24, 25, 30, 60]
        with self.assertRaises(ValueError):
            blueprint_compiler.compile_blueprint(bad)

    def test_compile_blueprint_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = pathlib.Path(tmp) / "compiled.json"
            result = blueprint_compiler.compile_blueprint_file(
                SHOT02, out_path)
            self.assertTrue(out_path.is_file())
            with open(out_path) as f:
                written = json.load(f)
            self.assertEqual(written, result)
            self.assertEqual(
                result["global_scene_lock"]["shot_id"],
                "SCENE_001_SHOT_002")


if __name__ == "__main__":
    unittest.main()
