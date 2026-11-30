"""Edge-case tests: 0-based frame convention in video_model_driver.py.

TDD RED (before the fix): ``format_kling_request`` copies each phase's
``start_frame`` / ``end_frame`` verbatim from the render payload, so the
last segment of every shot ends at ``round(duration_sec * fps)`` -- one
past the last valid 0-based frame index (``frame_count - 1``):

- Shot 01: frame_count 43, last segment end_frame 43 (max valid 42).
- Shot 02: frame_count 58, last segment end_frame 58 (max valid 57).
- Shot 03: frame_count 48, last segment end_frame 48 (max valid 47).

Frame convention (pinned, see driver docstring):
    frame_count = round(duration_sec * fps)
    valid frame indices are 0..frame_count-1, frame i at t = i / fps.

Middle segments share their boundary frame with the next segment
(end_frame of segment N == start_frame of segment N+1, both equal to
``round(boundary_time * fps)``); that shared boundary is by design and
must NOT change -- only values outside [0, frame_count-1] are clamped.

The Wan request is already correct (``range(frame_count)``, timestamps
``i / fps < duration_sec``); its tests below lock that behaviour so a
later change cannot regress it.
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
    "001": {"duration_sec": 1.8, "fps": 24, "frames": 43, "last_frame": 42},
    "002": {"duration_sec": 2.4, "fps": 24, "frames": 58, "last_frame": 57},
    "003": {"duration_sec": 2.0, "fps": 24, "frames": 48, "last_frame": 47},
}


def load_driver():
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


class TestKlingFrameClamp(unittest.TestCase):
    def test_all_segment_frames_within_zero_based_range(self):
        for shot, expected in SHOTS.items():
            req = driver.format_kling_request(PAYLOADS[shot])
            self.assertEqual(req["frame_count"], expected["frames"])
            for segment in req["segments"]:
                with self.subTest(shot=shot, motion=segment["motion_id"]):
                    self.assertGreaterEqual(segment["start_frame"], 0)
                    self.assertLessEqual(segment["start_frame"],
                                      expected["last_frame"])
                    self.assertGreaterEqual(segment["end_frame"], 0)
                    self.assertLessEqual(segment["end_frame"],
                                      expected["last_frame"])
                    self.assertLessEqual(segment["start_frame"],
                                      segment["end_frame"])

    def test_last_segment_ends_at_frame_count_minus_one(self):
        for shot, expected in SHOTS.items():
            with self.subTest(shot=shot):
                req = driver.format_kling_request(PAYLOADS[shot])
                self.assertEqual(req["segments"][-1]["end_frame"],
                                 expected["last_frame"])

    def test_middle_segments_keep_shared_boundary_frames(self):
        # Only the last segment may change; every other segment keeps
        # the payload's frame range verbatim (shared boundary frames
        # are intentional, not an off-by-one).
        for shot in SHOTS:
            payload = PAYLOADS[shot]
            req = driver.format_kling_request(payload)
            for segment, phase in zip(
                req["segments"][:-1],
                payload["temporal_phase_prompts"][:-1],
            ):
                with self.subTest(shot=shot, motion=phase["motion_id"]):
                    self.assertEqual(segment["start_frame"],
                                     phase["start_frame"])
                    self.assertEqual(segment["end_frame"],
                                     phase["end_frame"])

    def test_clamps_synthetic_out_of_range_frames(self):
        payload = copy.deepcopy(PAYLOADS["002"])
        payload["temporal_phase_prompts"][0]["start_frame"] = -5
        payload["temporal_phase_prompts"][-1]["end_frame"] = 999
        req = driver.format_kling_request(payload)
        self.assertEqual(req["segments"][0]["start_frame"], 0)
        self.assertEqual(req["segments"][-1]["end_frame"], 57)
        # Times and prompts are untouched by the clamp.
        self.assertEqual(req["segments"][-1]["end_time_sec"], 2.4)
        self.assertEqual(
            req["segments"][-1]["prompt"],
            payload["temporal_phase_prompts"][-1]["prompt"],
        )

    def test_frame_count_still_round_duration_times_fps(self):
        for shot, expected in SHOTS.items():
            with self.subTest(shot=shot):
                req = driver.format_kling_request(PAYLOADS[shot])
                self.assertEqual(
                    req["frame_count"],
                    round(expected["duration_sec"] * expected["fps"]),
                )


class TestWanFrameRange(unittest.TestCase):
    def test_wan_frame_indices_within_zero_based_range(self):
        for shot, expected in SHOTS.items():
            with self.subTest(shot=shot):
                req = driver.format_wan_controlnet_request(PAYLOADS[shot])
                indices = [f["frame_index"] for f in req["frames"]]
                self.assertEqual(indices, list(range(expected["frames"])))
                self.assertEqual(indices[-1], expected["last_frame"])
                for frame in req["frames"]:
                    self.assertLess(frame["timestamp_sec"],
                                  expected["duration_sec"])


if __name__ == "__main__":
    unittest.main()
