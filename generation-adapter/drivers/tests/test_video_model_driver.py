"""TDD RED: tests for generation-adapter/drivers/video_model_driver.py.

The driver does not exist yet, so loading it must fail with
ModuleNotFoundError. That is the expected RED state.

Frame-count convention under test (pinned by the task contract):
    frame_count = round(duration_sec * fps)
    frame i covers timestamp t = i / fps, i in 0..N-1.
    The last frame NEVER reaches `duration_sec`:
    Shot 02 frame 57 is at t = 57/24 = 2.375s, not 2.4s.

Interpolation under test: LINEAR between keyframes of
``spatial_control_tracks.root_trajectory`` and ``prop_angle_tracks``
(no spline). Contacts (incl. grip_strength) use hold-last-keyframe
semantics: a frame sees the latest contact keyframe with
``timestamp_sec <= frame timestamp`` (contacts are states, not
continuous values).

Expected values are taken verbatim from the regenerated render
payloads in generation-adapter/examples/shot-00{1,2,3}.render-payload.json:
- Shot 01: 1.8s @ 24fps -> 43 frames, 2 phases.
- Shot 02: 2.4s @ 24fps -> 58 frames, 5 phases.
- Shot 03: 2.0s @ 24fps -> 48 frames, 3 phases.
"""

import copy
import importlib.util
import json
import pathlib
import unittest

REPO = pathlib.Path(__file__).resolve().parents[3]
DRIVER_PATH = REPO / "generation-adapter/drivers/video_model_driver.py"
EXAMPLES = REPO / "generation-adapter/examples"

SHOTS = {
    "001": {"duration_sec": 1.8, "fps": 24, "frames": 43, "phases": 2},
    "002": {"duration_sec": 2.4, "fps": 24, "frames": 58, "phases": 5},
    "003": {"duration_sec": 2.0, "fps": 24, "frames": 48, "phases": 3},
}


def load_driver():
    if not DRIVER_PATH.is_file():
        raise ModuleNotFoundError(
            f"video_model_driver.py not found at {DRIVER_PATH} (TDD RED)"
        )
    spec = importlib.util.spec_from_file_location(
        "video_model_driver", DRIVER_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


driver = load_driver()


def load_payload(shot):
    with open(EXAMPLES / f"shot-{shot}.render-payload.json") as f:
        return json.load(f)


PAYLOADS = {shot: load_payload(shot) for shot in SHOTS}


class TestKlingRequest(unittest.TestCase):
    def test_segment_count_matches_phase_count(self):
        for shot, expected in SHOTS.items():
            with self.subTest(shot=shot):
                req = driver.format_kling_request(PAYLOADS[shot])
                self.assertEqual(len(req["segments"]), expected["phases"])
                self.assertEqual(
                    len(req["segments"]),
                    len(PAYLOADS[shot]["temporal_phase_prompts"]),
                )

    def test_segments_carry_timestamp_and_frame_range(self):
        for shot in SHOTS:
            payload = PAYLOADS[shot]
            req = driver.format_kling_request(payload)
            for segment, phase in zip(
                req["segments"], payload["temporal_phase_prompts"]
            ):
                with self.subTest(shot=shot, motion=phase["motion_id"]):
                    self.assertEqual(segment["motion_id"], phase["motion_id"])
                    self.assertEqual(
                        segment["action_name"], phase["action_name"]
                    )
                    self.assertEqual(
                        segment["action_phase"], phase["action_phase"]
                    )
                    self.assertEqual(
                        segment["sequence_index"], phase["sequence_index"]
                    )
                    self.assertEqual(
                        segment["start_time_sec"], phase["start_time_sec"]
                    )
                    self.assertEqual(
                        segment["end_time_sec"], phase["end_time_sec"]
                    )
                    self.assertEqual(
                        segment["start_frame"], phase["start_frame"]
                    )
                    # Frame indices are 0-based: a payload phase
                    # boundary stamped round(t * fps) that equals
                    # frame_count (the end-of-shot boundary, e.g.
                    # Shot 02: 58) is clamped to frame_count - 1 (57).
                    self.assertEqual(
                        segment["end_frame"],
                        min(phase["end_frame"], req["frame_count"] - 1),
                    )
                    self.assertEqual(segment["prompt"], phase["prompt"])
                    self.assertTrue(segment["prompt"].strip())

    def test_segments_ordered_by_sequence_index(self):
        for shot in SHOTS:
            req = driver.format_kling_request(PAYLOADS[shot])
            seqs = [s["sequence_index"] for s in req["segments"]]
            self.assertEqual(seqs, sorted(seqs))

    def test_camera_control_matches_payload(self):
        for shot in SHOTS:
            payload = PAYLOADS[shot]
            req = driver.format_kling_request(payload)
            camera = payload["global_scene_lock"]["camera_context"]
            self.assertEqual(req["camera_control"]["shot_size"],
                             camera["shot_size"])
            self.assertEqual(req["camera_control"]["angle"],
                             camera["angle"])
            self.assertEqual(req["camera_control"]["movement"],
                             camera["movement"])
            self.assertEqual(req["camera_control"]["lens_mm"],
                             camera["lens_mm"])

    def test_negative_prompt_joins_all_constraints_verbatim(self):
        for shot in SHOTS:
            payload = PAYLOADS[shot]
            req = driver.format_kling_request(payload)
            constraints = payload["physics_negative_constraints"]
            expected = " ".join(c["constraint"] for c in constraints)
            self.assertEqual(req["negative_prompt"], expected)
            for item in constraints:
                self.assertIn(item["constraint"], req["negative_prompt"])

    def test_kling_header_fields(self):
        for shot, expected in SHOTS.items():
            with self.subTest(shot=shot):
                req = driver.format_kling_request(PAYLOADS[shot])
                self.assertEqual(
                    req["shot_id"],
                    PAYLOADS[shot]["global_scene_lock"]["shot_id"],
                )
                self.assertEqual(req["duration_sec"],
                                 expected["duration_sec"])
                self.assertEqual(req["fps"], expected["fps"])
                self.assertEqual(req["frame_count"], expected["frames"])
                json.dumps(req)  # must be JSON-serializable

    def test_kling_shot02_camera_values(self):
        req = driver.format_kling_request(PAYLOADS["002"])
        self.assertEqual(req["camera_control"], {
            "shot_size": "medium_shot",
            "angle": "over_shoulder",
            "movement": "dolly_in",
            "lens_mm": 35,
        })


class TestWanControlNetRequest(unittest.TestCase):
    def test_frame_count_per_shot(self):
        for shot, expected in SHOTS.items():
            with self.subTest(shot=shot):
                req = driver.format_wan_controlnet_request(PAYLOADS[shot])
                self.assertEqual(req["frame_count"], expected["frames"])
                self.assertEqual(len(req["frames"]), expected["frames"])

    def test_frame_timestamps_never_reach_duration(self):
        for shot, expected in SHOTS.items():
            payload = PAYLOADS[shot]
            req = driver.format_wan_controlnet_request(payload)
            fps = expected["fps"]
            duration = expected["duration_sec"]
            for frame in req["frames"]:
                i = frame["frame_index"]
                self.assertAlmostEqual(
                    frame["timestamp_sec"], i / fps, places=6
                )
                self.assertLess(frame["timestamp_sec"], duration)
            last = req["frames"][-1]
            self.assertEqual(last["frame_index"], expected["frames"] - 1)
            self.assertAlmostEqual(
                last["timestamp_sec"], (expected["frames"] - 1) / fps,
                places=6,
            )

    def test_shot02_last_frame_at_2_375_not_2_4(self):
        req = driver.format_wan_controlnet_request(PAYLOADS["002"])
        self.assertEqual(req["frames"][57]["timestamp_sec"], 57 / 24)
        self.assertAlmostEqual(req["frames"][57]["timestamp_sec"], 2.375)

    def test_frame_zero_matches_first_keyframe(self):
        for shot in SHOTS:
            payload = PAYLOADS[shot]
            req = driver.format_wan_controlnet_request(payload)
            frame0 = req["frames"][0]
            root0 = payload["spatial_control_tracks"]["root_trajectory"][0]
            self.assertEqual(frame0["timestamp_sec"], 0.0)
            self.assertEqual(frame0["root"]["position"], root0["position"])
            self.assertEqual(frame0["root"]["orientation"]["yaw"],
                             root0["orientation"]["yaw"])
            for object_id, track in payload["spatial_control_tracks"][
                "prop_angle_tracks"
            ].items():
                self.assertEqual(
                    frame0["prop_angles_deg"][object_id],
                    track[0]["angle_deg"],
                )

    def test_linear_interpolation_midpoints(self):
        # Prop angles follow the motion window that moves the prop:
        # before the window the angle holds its initial value, inside
        # the window it interpolates linearly, after it holds final.
        # Shot 02 door moves only in MOT_S02_05 [1.35s, 2.4s], 0->75.
        # Frames 28/29 (t=1.1667s/1.2083s) are BEFORE the window: 0.0.
        req02 = driver.format_wan_controlnet_request(PAYLOADS["002"])
        self.assertEqual(
            req02["frames"][28]["prop_angles_deg"]["PROP_DOOR_01"], 0.0)
        self.assertEqual(
            req02["frames"][29]["prop_angles_deg"]["PROP_DOOR_01"], 0.0)
        # Frame 41 (t=41/24) is INSIDE the window:
        # 75 * ((41/24 - 1.35) / 1.05) = 25.595238.
        self.assertAlmostEqual(
            req02["frames"][41]["prop_angles_deg"]["PROP_DOOR_01"],
            75 * ((41 / 24 - 1.35) / 1.05), places=4)
        # Frame 57 (t=2.375s) is the last frame, still inside:
        # 75 * ((57/24 - 1.35) / 1.05) = 73.214286 -- it never
        # reaches the 2.4s end keyframe (75).
        self.assertAlmostEqual(
            req02["frames"][57]["prop_angles_deg"]["PROP_DOOR_01"],
            75 * ((57 / 24 - 1.35) / 1.05), places=4)
        # Shot 02 root z: (1.35s, 1.06) -> (2.4s, 1.28); frame 41
        # at t=41/24: 1.06 + ((41/24 - 1.35) / 1.05) * 0.22.
        self.assertAlmostEqual(
            req02["frames"][41]["root"]["position"]["z"],
            1.06 + ((41 / 24 - 1.35) / 1.05) * 0.22, places=4)
        # Shot 02 handle moves only in MOT_S02_04 [0.95s, 1.35s],
        # 0->-40. Frame 16 (t=16/24) is BEFORE the window: 0.0.
        self.assertEqual(
            req02["frames"][16]["prop_angles_deg"]["PROP_DOOR_HANDLE_01"],
            0.0)
        # Frame 28 (t=28/24) is INSIDE the window:
        # -40 * ((28/24 - 0.95) / 0.4) = -21.666667.
        self.assertAlmostEqual(
            req02["frames"][28]["prop_angles_deg"]["PROP_DOOR_HANDLE_01"],
            -40 * ((28 / 24 - 0.95) / 0.4), places=4)
        # Frame 33 (t=1.375s) is AFTER the window: holds -40.
        self.assertEqual(
            req02["frames"][33]["prop_angles_deg"]["PROP_DOOR_HANDLE_01"],
            -40)
        # Shot 03 door moves only in MOT_S03_03 [1.4s, 2.0s], 75->85.
        # Frame 24 (t=1.0s) is BEFORE the window: holds 75.0.
        req03 = driver.format_wan_controlnet_request(PAYLOADS["003"])
        self.assertEqual(
            req03["frames"][24]["prop_angles_deg"]["PROP_DOOR_01"], 75.0)
        # Frame 36 (t=1.5s) is INSIDE the window:
        # 75 + 10 * ((36/24 - 1.4) / 0.6) = 76.666667.
        self.assertAlmostEqual(
            req03["frames"][36]["prop_angles_deg"]["PROP_DOOR_01"],
            75 + 10 * ((36 / 24 - 1.4) / 0.6), places=4)
        # Frame 47 (t=47/24) is the last frame, still inside:
        # 75 + 10 * ((47/24 - 1.4) / 0.6) = 84.305556.
        self.assertAlmostEqual(
            req03["frames"][47]["prop_angles_deg"]["PROP_DOOR_01"],
            75 + 10 * ((47 / 24 - 1.4) / 0.6), places=4)
        # Shot 01 root z: (0s, -0.35) -> (0.6s, 0.3); frame 7 at
        # t=7/24: -0.35 + ((7/24) / 0.6) * 0.65.
        req01 = driver.format_wan_controlnet_request(PAYLOADS["001"])
        self.assertAlmostEqual(
            req01["frames"][7]["root"]["position"]["z"],
            -0.35 + ((7 / 24) / 0.6) * 0.65, places=4)

    def test_frame_last_near_last_keyframe_within_interp_error(self):
        for shot in SHOTS:
            payload = PAYLOADS[shot]
            req = driver.format_wan_controlnet_request(payload)
            last = req["frames"][-1]
            root_last = payload["spatial_control_tracks"][
                "root_trajectory"][-1]
            for axis in ("x", "y", "z"):
                self.assertAlmostEqual(
                    last["root"]["position"][axis],
                    root_last["position"][axis], delta=0.05)
            # Prop angles: the last frame sits 1/24s before the end
            # keyframe, so it may lag the final angle by the travel
            # in that last frame. Worst case is the Shot 02 door:
            # 75 deg over 1.05s means 75 * (1/24) / 1.05 = 1.79 deg
            # short of 75 at frame 57. delta=2.0 covers it.
            for object_id, track in payload["spatial_control_tracks"][
                "prop_angle_tracks"
            ].items():
                self.assertAlmostEqual(
                    last["prop_angles_deg"][object_id],
                    track[-1]["angle_deg"], delta=2.0)

    def test_prop_angle_holds_after_last_keyframe(self):
        # Shot 02 handle ends at t=1.35 (-40deg); later frames hold it.
        req02 = driver.format_wan_controlnet_request(PAYLOADS["002"])
        for i in (33, 40, 57):
            self.assertEqual(
                req02["frames"][i]["prop_angles_deg"]["PROP_DOOR_HANDLE_01"],
                -40)
        # Shot 03 handle has a single keyframe (-40deg) the whole shot.
        req03 = driver.format_wan_controlnet_request(PAYLOADS["003"])
        for frame in req03["frames"]:
            self.assertEqual(
                frame["prop_angles_deg"]["PROP_DOOR_HANDLE_01"], -40)

    def test_contacts_and_grip_hold_last_keyframe(self):
        req02 = driver.format_wan_controlnet_request(PAYLOADS["002"])

        def contacts_by_id(frame):
            return {c["contact_id"]: c for c in frame["contacts"]}

        # Frame 0: feet planted, right hand not yet on the handle.
        frame0 = contacts_by_id(req02["frames"][0])
        self.assertIn("CNT_S02_LFOOT_FLOOR", frame0)
        self.assertIn("CNT_S02_RFOOT_FLOOR", frame0)
        self.assertTrue(frame0["CNT_S02_LFOOT_FLOOR"]["active"])
        self.assertNotIn("CNT_S02_RHAND_HANDLE", frame0)
        # Frame 17 (t=0.7083s): latest hand keyframe is t=0.7,
        # touch with grip 0.15.
        hand17 = contacts_by_id(req02["frames"][17])["CNT_S02_RHAND_HANDLE"]
        self.assertEqual(hand17["contact_type"], "touch")
        self.assertEqual(hand17["grip_strength"], 0.15)
        self.assertTrue(hand17["active"])
        # Frame 32 (t=1.3333s): latest hand keyframe is t=0.95,
        # grip 0.85 (the t=1.35 keyframe is still in the future).
        hand32 = contacts_by_id(req02["frames"][32])["CNT_S02_RHAND_HANDLE"]
        self.assertEqual(hand32["contact_type"], "grip")
        self.assertEqual(hand32["grip_strength"], 0.85)
        # Frame 40 (t=1.6667s): latest hand keyframe is t=1.35,
        # grip 0.9.
        hand40 = contacts_by_id(req02["frames"][40])["CNT_S02_RHAND_HANDLE"]
        self.assertEqual(hand40["grip_strength"], 0.9)
        # Frame 57 (t=2.375s): the final hand keyframe at t=2.4 is
        # never reached, so grip stays 0.9, not the final 0.6.
        hand57 = contacts_by_id(req02["frames"][57])["CNT_S02_RHAND_HANDLE"]
        self.assertEqual(hand57["grip_strength"], 0.9)
        # Shot 01 frame 0: left foot planted, right foot mid-swing.
        req01 = driver.format_wan_controlnet_request(PAYLOADS["001"])
        frame0_01 = contacts_by_id(req01["frames"][0])
        self.assertTrue(frame0_01["CNT_S01_LFOOT_FLOOR"]["active"])
        self.assertFalse(frame0_01["CNT_S01_RFOOT_FLOOR"]["active"])

    def test_yaw_interpolated_linearly(self):
        # Shot 02 yaw: (1.35s, 5) -> (2.4s, -6); frame 41 at
        # t=41/24: 5 + ((41/24 - 1.35) / 1.05) * (-11).
        req02 = driver.format_wan_controlnet_request(PAYLOADS["002"])
        self.assertAlmostEqual(
            req02["frames"][41]["root"]["orientation"]["yaw"],
            5 + ((41 / 24 - 1.35) / 1.05) * (-11), places=4)
        self.assertEqual(req02["frames"][0]["root"]["orientation"]["yaw"], 0)

    def test_wan_prompt_synthesizes_phases_and_scene_lock(self):
        for shot in SHOTS:
            payload = PAYLOADS[shot]
            req = driver.format_wan_controlnet_request(payload)
            lock = payload["global_scene_lock"]
            self.assertIn(lock["character_id"], req["prompt"])
            self.assertIn(lock["environment_id"], req["prompt"])
            for phase in payload["temporal_phase_prompts"]:
                self.assertIn(phase["prompt"], req["prompt"])
            json.dumps(req)  # must be JSON-serializable

    def test_wan_negative_prompt_matches_kling(self):
        for shot in SHOTS:
            payload = PAYLOADS[shot]
            wan = driver.format_wan_controlnet_request(payload)
            kling = driver.format_kling_request(payload)
            self.assertEqual(wan["negative_prompt"],
                             kling["negative_prompt"])

    def test_wan_header_fields(self):
        for shot, expected in SHOTS.items():
            with self.subTest(shot=shot):
                req = driver.format_wan_controlnet_request(PAYLOADS[shot])
                self.assertEqual(
                    req["shot_id"],
                    PAYLOADS[shot]["global_scene_lock"]["shot_id"],
                )
                self.assertEqual(req["duration_sec"],
                                 expected["duration_sec"])
                self.assertEqual(req["fps"], expected["fps"])


class TestInputValidation(unittest.TestCase):
    def test_missing_top_level_key_raises(self):
        for key in ("global_scene_lock", "temporal_phase_prompts",
                    "spatial_control_tracks", "physics_negative_constraints"):
            for fn in (driver.format_kling_request,
                       driver.format_wan_controlnet_request):
                with self.subTest(key=key, fn=fn.__name__):
                    bad = copy.deepcopy(PAYLOADS["002"])
                    del bad[key]
                    with self.assertRaises(ValueError):
                        fn(bad)

    def test_non_dict_raises(self):
        for bad in (None, [], "shot-002", 42):
            for fn in (driver.format_kling_request,
                       driver.format_wan_controlnet_request):
                with self.subTest(bad=repr(bad), fn=fn.__name__):
                    with self.assertRaises(ValueError):
                        fn(bad)

    def test_missing_camera_key_raises(self):
        for key in ("shot_size", "angle", "movement", "lens_mm"):
            with self.subTest(key=key):
                bad = copy.deepcopy(PAYLOADS["002"])
                del bad["global_scene_lock"]["camera_context"][key]
                with self.assertRaises(ValueError):
                    driver.format_kling_request(bad)

    def test_missing_or_invalid_duration_fps_raises(self):
        cases = [
            ("duration_sec", None),  # deleted below via sentinel
            ("fps", None),
        ]
        for key, _ in cases:
            bad = copy.deepcopy(PAYLOADS["002"])
            del bad["global_scene_lock"][key]
            with self.subTest(missing=key):
                with self.assertRaises(ValueError):
                    driver.format_wan_controlnet_request(bad)
        for fps in (0, -24):
            bad = copy.deepcopy(PAYLOADS["002"])
            bad["global_scene_lock"]["fps"] = fps
            with self.subTest(fps=fps):
                with self.assertRaises(ValueError):
                    driver.format_wan_controlnet_request(bad)
        bad = copy.deepcopy(PAYLOADS["002"])
        bad["global_scene_lock"]["duration_sec"] = 0
        with self.assertRaises(ValueError):
            driver.format_wan_controlnet_request(bad)

    def test_empty_phases_raises(self):
        bad = copy.deepcopy(PAYLOADS["002"])
        bad["temporal_phase_prompts"] = []
        with self.assertRaises(ValueError):
            driver.format_kling_request(bad)
        with self.assertRaises(ValueError):
            driver.format_wan_controlnet_request(bad)

    def test_phase_missing_prompt_raises(self):
        bad = copy.deepcopy(PAYLOADS["002"])
        del bad["temporal_phase_prompts"][0]["prompt"]
        with self.assertRaises(ValueError):
            driver.format_kling_request(bad)

    def test_missing_root_trajectory_raises(self):
        bad = copy.deepcopy(PAYLOADS["002"])
        del bad["spatial_control_tracks"]["root_trajectory"]
        with self.assertRaises(ValueError):
            driver.format_wan_controlnet_request(bad)
        bad = copy.deepcopy(PAYLOADS["002"])
        bad["spatial_control_tracks"]["root_trajectory"] = []
        with self.assertRaises(ValueError):
            driver.format_wan_controlnet_request(bad)

    def test_missing_prop_or_contact_tracks_raises(self):
        for key in ("prop_angle_tracks", "contact_tracks"):
            bad = copy.deepcopy(PAYLOADS["002"])
            del bad["spatial_control_tracks"][key]
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    driver.format_wan_controlnet_request(bad)

    def test_constraint_missing_text_raises(self):
        bad = copy.deepcopy(PAYLOADS["002"])
        del bad["physics_negative_constraints"][0]["constraint"]
        with self.assertRaises(ValueError):
            driver.format_kling_request(bad)

    def test_root_keyframe_missing_position_raises(self):
        bad = copy.deepcopy(PAYLOADS["002"])
        del bad["spatial_control_tracks"]["root_trajectory"][0]["position"]
        with self.assertRaises(ValueError):
            driver.format_wan_controlnet_request(bad)

    def test_formatters_do_not_mutate_payload(self):
        for fn in (driver.format_kling_request,
                   driver.format_wan_controlnet_request):
            original = copy.deepcopy(PAYLOADS["002"])
            snapshot = json.dumps(original, sort_keys=True)
            fn(original)
            self.assertEqual(json.dumps(original, sort_keys=True), snapshot)


if __name__ == "__main__":
    unittest.main()
