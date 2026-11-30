"""Timeline model: frame rule, half-open handoff, linear tracks, step contacts."""

import importlib.util
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import video_fixture  # noqa: E402

REPO = HERE.parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tl = load("sequence_timeline", "pipeline/sequence_timeline.py")


class FramesForTests(unittest.TestCase):
    def test_round_half_up_not_bankers(self):
        self.assertEqual(tl.frames_for(2.5, 1), 3)  # banker's rounding would give 2
        self.assertEqual(tl.frames_for(0.5, 1), 1)

    def test_manifest_sample_values(self):
        self.assertEqual(tl.frames_for(1.8, 24), 43)
        self.assertEqual(tl.frames_for(2.4, 24), 58)
        self.assertEqual(tl.frames_for(2.0, 24), 48)


class LerpTests(unittest.TestCase):
    keys = [{"timestamp_sec": 0.0, "v": 0.0}, {"timestamp_sec": 1.0, "v": 10.0}, {"timestamp_sec": 2.0, "v": 10.0}]

    def test_linear_between_hold_outside(self):
        self.assertAlmostEqual(tl.lerp_track(self.keys, 0.5, "v"), 5.0)
        self.assertEqual(tl.lerp_track(self.keys, -1, "v"), 0.0)
        self.assertEqual(tl.lerp_track(self.keys, 9, "v"), 10.0)

    def test_single_key_is_constant_and_empty_uses_default(self):
        self.assertEqual(tl.lerp_track([{"timestamp_sec": 0.0, "v": 3}], 5, "v"), 3.0)
        self.assertEqual(tl.lerp_track([], 5, "v", default=7), 7)

    def test_contact_is_step_function_inactive_before_first_key(self):
        keys = [
            {"timestamp_sec": 0.5, "body_part": "right_hand", "active": True, "contact_point": {"x": 1, "y": 2, "z": 3}},
            {"timestamp_sec": 1.0, "body_part": "right_hand", "active": False, "contact_point": {"x": 1, "y": 2, "z": 3}},
        ]
        self.assertFalse(tl.sample_contact("C", keys, 0.2)["active"])
        self.assertTrue(tl.sample_contact("C", keys, 0.5)["active"])
        self.assertTrue(tl.sample_contact("C", keys, 0.9)["active"])
        self.assertFalse(tl.sample_contact("C", keys, 1.0)["active"])


class BuildTimelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.manifest = video_fixture.write_sequence(self.tmp.name)
        self.t = tl.build_timeline(self.manifest)

    def test_counts_come_from_manifest_not_constants(self):
        self.assertEqual([s["frame_count"] for s in self.t["shots"]], [10, 5])
        self.assertEqual(self.t["total_frames"], 15)
        self.assertEqual(len(self.t["frames"]), 15)
        self.assertEqual([s["start_frame"] for s in self.t["shots"]], [0, 10])
        self.assertEqual(self.t["warnings"], [])

    def test_handoff_frame_is_counted_once_half_open(self):
        shot2_first = self.t["frames"][10]
        self.assertEqual((shot2_first["shot"], shot2_first["k"]), (1, 0))
        self.assertEqual(self.t["transitions"][0]["at_frame"], 10)
        # last frame of shot 1 is t=0.9 (k=9), NOT t=1.0: t=1.0 is shot 2's first frame
        self.assertAlmostEqual(self.t["frames"][9]["tl"], 0.9)
        self.assertAlmostEqual(shot2_first["t"], 1.0)
        self.assertEqual(len({f["g"] for f in self.t["frames"]}), 15)

    def test_global_time_is_frame_based(self):
        self.assertAlmostEqual(self.t["total_duration_sec"], 1.5)
        self.assertAlmostEqual(self.t["frames"][14]["t"], 1.4)

    def test_prop_angle_linear_and_hold(self):
        angle = lambda g: self.t["frames"][g]["props"]["PROP_DOOR_01"]  # noqa: E731
        self.assertEqual(angle(0), 0)
        self.assertEqual(angle(5), 0)          # still closed at t=0.5
        self.assertAlmostEqual(angle(7), 32.0)  # 0.5..1.0 : 0 -> 80, t=0.7
        self.assertEqual(angle(10), 80)         # shot 2 starts at the handoff angle
        self.assertAlmostEqual(angle(14), 88.0)  # shot 2: 80 -> 90 over 0.5 s, k=4 is t=0.4 (end key t=0.5 not sampled: half-open)

    def test_root_and_velocity_from_tracks(self):
        f = self.t["frames"]
        self.assertAlmostEqual(f[0]["z"], 0.0)
        self.assertAlmostEqual(f[5]["z"], 0.5)
        self.assertAlmostEqual(f[3]["v"], 1.0)  # 1 m over 1 s
        self.assertAlmostEqual(f[9]["yaw"], 9.0)

    def test_phase_follows_start_times(self):
        f = self.t["frames"]
        self.assertEqual(f[0]["phase"], 0)
        self.assertEqual(f[4]["phase"], 0)
        self.assertEqual(f[5]["phase"], 1)

    def test_contacts_active_flag_and_points(self):
        c = {c["id"]: c for c in self.t["frames"][6]["contacts"]}
        self.assertTrue(c["CNT_RHAND"]["active"])
        self.assertTrue(c["CNT_LFOOT"]["active"])
        c0 = {c["id"]: c for c in self.t["frames"][2]["contacts"]}
        self.assertFalse(c0["CNT_RHAND"]["active"])

    def test_bounds_cover_data_with_margin(self):
        b = self.t["bounds"]
        self.assertLess(b["min_x"], -0.1)
        self.assertGreater(b["max_x"], 1.8)
        self.assertGreater(b["max_z"], 3.0)

    def test_resolution_default_and_from_manifest(self):
        self.assertEqual(self.t["shots"][0]["resolution"], [1280, 720])
        with tempfile.TemporaryDirectory() as d:
            m = video_fixture.write_sequence(d, manifest_extra={"resolution": "640x360"})
            self.assertEqual(tl.build_timeline(m)["shots"][0]["resolution"], [640, 360])

    def test_frame_count_mismatch_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            m = video_fixture.write_sequence(d, frame_counts=[11, 5], total_frames=15)
            warnings = tl.build_timeline(m)["warnings"]
            self.assertTrue(any("frame_count manifest=11" in w for w in warnings))
            self.assertTrue(any("total_frames" in w for w in warnings))

    def test_fail_status_propagates(self):
        with tempfile.TemporaryDirectory() as d:
            m = video_fixture.write_sequence(d, physics_status=("PASS", "FAIL"))
            self.assertEqual(tl.build_timeline(m)["overall_status"], "FAIL")

    def test_absolute_manifest_path_falls_back_to_manifest_dir(self):
        import json, shutil
        with tempfile.TemporaryDirectory() as d:
            m = video_fixture.write_sequence(pathlib.Path(d) / "a")
            data = json.loads(m.read_text())
            for s in data["shots"]:
                s["render_payload_path"] = "/nonexistent/elsewhere/" + pathlib.Path(s["render_payload_path"]).name
            moved = pathlib.Path(d) / "b"
            shutil.copytree(pathlib.Path(d) / "a", moved)
            (moved / "sequence-manifest.json").write_text(json.dumps(data))
            self.assertEqual(tl.build_timeline(moved / "sequence-manifest.json")["total_frames"], 15)


class FfmpegCommandsTests(unittest.TestCase):
    def test_commands_use_manifest_fps_and_one_encode_per_shot(self):
        with tempfile.TemporaryDirectory() as d:
            for fps in (10, 30):
                m = video_fixture.write_sequence(d, fps=fps)
                cmds = tl.ffmpeg_commands(tl.build_timeline(m), "video")
                self.assertEqual(len(cmds), 3)  # 2 shots + concat
                self.assertIn(f"-framerate {fps} ", cmds[0])
                self.assertIn("-c:v libx264 -pix_fmt yuv420p video/shot-001.mp4", cmds[0])
                self.assertIn("video/frames/shot-002/frame_%04d.png", cmds[1])
                self.assertIn("-f concat -safe 0 -i video/concat.txt -c copy video/final-sequence.mp4", cmds[2])


if __name__ == "__main__":
    unittest.main()
