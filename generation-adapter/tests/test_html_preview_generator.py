"""TDD RED: generation-adapter/html_preview_generator.py (sequence-preview.html).

Contract: one self-contained HTML file (inline CSS/JS, no CDN), built only from
sequence-manifest.json + the linked render payloads; text from data goes into
the page through an escaped JSON blob + textContent (never innerHTML).
"""

import importlib.util
import json
import pathlib
import re
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "pipeline/tests"))
import video_fixture  # noqa: E402


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


gen = load("html_preview_generator", "generation-adapter/html_preview_generator.py")


def data_blob(html):
    m = re.search(r'<script type="application/json" id="seq-data">(.*?)</script>', html, re.S)
    assert m, "khong co khoi du lieu seq-data"
    return json.loads(m.group(1))


class HtmlPreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.manifest = video_fixture.write_sequence(self.tmp.name)
        self.html = gen.generate_html(self.manifest)

    def test_single_self_contained_file_no_cdn(self):
        self.assertTrue(self.html.lstrip().lower().startswith("<!doctype html"))
        self.assertNotRegex(self.html, r"<script[^>]+src=")
        self.assertNotRegex(self.html, r"<link[^>]+href=")
        self.assertNotRegex(self.html, r"https?://")
        self.assertNotRegex(self.html, r"@import")

    def test_required_ui_elements(self):
        for needle in ('<canvas id="plan"', 'id="btn-play"', 'id="timeline"', 'id="readout"',
                       'id="status-banner"', 'id="ffmpeg-cmd"', 'id="btn-copy"', 'id="phase-prompt"',
                       'id="constraints"', 'id="handoff-markers"'):
            self.assertIn(needle, self.html, needle)

    def test_embedded_data_matches_manifest_not_constants(self):
        d = data_blob(self.html)
        self.assertEqual(d["total_frames"], 15)
        self.assertEqual(len(d["frames"]), 15)
        self.assertEqual([s["frame_count"] for s in d["shots"]], [10, 5])
        self.assertEqual(d["transitions"][0]["at_frame"], 10)  # handoff marker position
        self.assertEqual(d["environment_id"], "ENV_TEST_CORRIDOR")

    def test_numbers_change_with_the_manifest(self):
        with tempfile.TemporaryDirectory() as other:
            m = video_fixture.write_sequence(other, fps=20, durations=(2.0, 1.0))
            d = data_blob(gen.generate_html(m))
            self.assertEqual(d["total_frames"], 60)
            self.assertEqual(d["shots"][0]["fps"], 20)

    def test_data_text_is_escaped_never_raw_html(self):
        # fixture phase prompt / constraint contain <script> and <img onerror>
        self.assertEqual(self.html.lower().count("<script"), 2)  # data blob + app only
        self.assertNotIn("<img src=x", self.html)
        self.assertNotIn("<b>still</b>", self.html)
        self.assertIn("\\u003cscript\\u003e", self.html)
        # the blob still round-trips to the original text
        d = data_blob(self.html)
        self.assertIn("<script>alert(1)</script>", d["shots"][0]["phases"][0]["prompt"])

    def test_app_js_never_uses_innerhtml_family(self):
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(banned, self.html)

    def test_ffmpeg_box_uses_manifest_fps_and_has_copy_button(self):
        with tempfile.TemporaryDirectory() as other:
            m = video_fixture.write_sequence(other, fps=30)
            d = data_blob(gen.generate_html(m))
            joined = "\n".join(d["ffmpeg_commands"])
            self.assertIn("-framerate 30 ", joined)
            self.assertIn("libx264", joined)
            self.assertIn("concat", joined)

    def test_fail_status_is_embedded_for_the_prominent_banner(self):
        with tempfile.TemporaryDirectory() as other:
            m = video_fixture.write_sequence(other, physics_status=("PASS", "FAIL"))
            html = gen.generate_html(m)
            d = data_blob(html)
            self.assertEqual(d["overall_status"], "FAIL")
            self.assertEqual(d["shots"][1]["validation"]["physics"], "FAIL")
            self.assertIn(".banner.fail", html)  # CSS rule for the red banner

    def test_warnings_are_surfaced(self):
        with tempfile.TemporaryDirectory() as other:
            m = video_fixture.write_sequence(other, frame_counts=[11, 5], total_frames=16)
            self.assertTrue(data_blob(gen.generate_html(m))["warnings"])

    def test_write_preview_creates_parent_and_file(self):
        out = pathlib.Path(self.tmp.name) / "deep" / "dir" / "sequence-preview.html"
        gen.write_preview(self.manifest, out)
        self.assertTrue(out.is_file())
        self.assertEqual(out.read_text(encoding="utf-8"), self.html)

    def test_runs_on_the_real_sample_manifest_if_present(self):
        real = REPO / "pipeline/output/sequence-manifest.json"
        if not real.is_file():
            self.skipTest("no sample manifest")
        d = data_blob(gen.generate_html(real))
        self.assertEqual(d["total_frames"], d["manifest_total_frames"])
        self.assertEqual(len(d["frames"]), d["total_frames"])

    def test_v2_b_roll_lane_rendered_in_html(self):
        with tempfile.TemporaryDirectory() as other:
            m = video_fixture.write_sequence(other)
            state_path = pathlib.Path(other) / "sequence-state.json"
            state_path.write_text(json.dumps({
                "schema_version": "1.0",
                "sequence_id": "SCENE_TEST",
                "fps": 24,
                "total_frames": 48,
                "total_duration_sec": 2.0,
                "active_theme": None,
                "global_locks": {"characters": [], "environment_id": None, "lighting_preset": None},
                "tracks": {
                    "shots": [
                        {
                            "shot_id": "SEQ_TEST_SHOT_001",
                            "order": 1,
                            "start_frame": 0,
                            "end_frame": 24,
                            "start_sec": 0.0,
                            "end_sec": 1.0,
                            "track_level": "V1",
                            "blueprint_ref": "s1.json",
                            "blueprint": {},
                        },
                        {
                            "shot_id": "SCENE_TEST_SHOT_901",
                            "order": 1,
                            "start_frame": 0,
                            "end_frame": 24,
                            "start_sec": 0.0,
                            "end_sec": 1.0,
                            "track_level": "V2",
                            "master_shot_id": "SCENE_TEST_SHOT_001",
                            "blueprint_ref": "s1-broll.json",
                            "blueprint": {
                                "metadata": {
                                    "camera_context": {
                                        "shot_size": "extreme_close_up",
                                        "angle": "eye_level",
                                        "movement": "static",
                                        "lens_mm": 85,
                                    }
                                }
                            },
                        },
                    ],
                    "handoffs": [],
                    "audio_timeline": [],
                },
                "audit_status": {"overall_status": "PASS", "errors": 0, "warnings": 0, "state_hash": "0" * 64},
            }), encoding="utf-8")
            html = gen.generate_html(m)
            self.assertIn("Video Track 2 (B-Roll)", html)
            self.assertIn('id="v2-lane"', html)
            d = data_blob(html)
            self.assertEqual(len(d.get("b_roll_shots", [])), 1)
            self.assertEqual(d["b_roll_shots"][0]["shot_id"], "SCENE_TEST_SHOT_901")
            self.assertEqual(d["b_roll_shots"][0]["track_level"], "V2")

    def test_editorial_transitions_jl_cut_badges_and_color_grade_css(self):
        with tempfile.TemporaryDirectory() as other:
            m = video_fixture.write_sequence(other)
            state_path = pathlib.Path(other) / "sequence-state.json"
            state_path.write_text(json.dumps({
                "schema_version": "1.0",
                "sequence_id": "SCENE_TEST",
                "fps": 24,
                "total_frames": 48,
                "total_duration_sec": 2.0,
                "active_theme": "cinematic-atmospheric",
                "global_locks": {
                    "characters": [],
                    "environment_id": None,
                    "lighting_preset": None,
                    "color_grade": {
                        "lut_name": "cinematic_warm_film",
                        "contrast": 1.12,
                        "saturation": 0.95,
                        "warmth": 0.08,
                    },
                },
                "tracks": {
                    "shots": [
                        {
                            "shot_id": "SEQ_TEST_SHOT_001",
                            "order": 1,
                            "start_frame": 0,
                            "end_frame": 24,
                            "start_sec": 0.0,
                            "end_sec": 1.0,
                            "track_level": "V1",
                            "transition": {"type": "cross_dissolve", "duration_sec": 0.25},
                            "blueprint_ref": "s1.json",
                            "blueprint": {},
                        },
                        {
                            "shot_id": "SEQ_TEST_SHOT_002",
                            "order": 2,
                            "start_frame": 24,
                            "end_frame": 48,
                            "start_sec": 1.0,
                            "end_sec": 2.0,
                            "track_level": "V1",
                            "transition": {"type": "cut", "duration_sec": 0.0},
                            "blueprint_ref": "s2.json",
                            "blueprint": {},
                        },
                    ],
                    "handoffs": [],
                    "audio_timeline": [
                        {
                            "audio_id": "AUD_001",
                            "track_type": "foley",
                            "shot_id": "SEQ_TEST_SHOT_002",
                            "sync_to_event_id": None,
                            "offset_sec": 0.0,
                            "start_sec": 0.7,
                            "end_sec": 2.0,
                            "j_cut_lead_sec": 0.3,
                            "l_cut_trail_sec": 0.2,
                            "cue_prompt": "Door creak",
                            "tts_text": None,
                            "volume_db": -6.0,
                            "asset_path": None,
                        }
                    ],
                },
                "audit_status": {"overall_status": "PASS", "errors": 0, "warnings": 0, "state_hash": "0" * 64},
            }), encoding="utf-8")
            html = gen.generate_html(m)
            d = data_blob(html)
            self.assertEqual(d["color_grade"]["contrast"], 1.12)
            self.assertIn("Dissolve 0.25s", html)
            self.assertIn("J-Cut", html)
            self.assertIn("L-Cut", html)
            self.assertIn("contrast(1.12)", html)
            self.assertIn("saturate(0.95)", html)

    def test_subtitles_embedded_and_typography_overlay_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            m = video_fixture.write_sequence(tmp)
            (t / "sequence-state.json").write_text(json.dumps({
                "schema_version": "1.0",
                "sequence_id": "SEQ_TEST",
                "fps": 24,
                "total_frames": 48,
                "total_duration_sec": 2.0,
                "tracks": {
                    "shots": [],
                    "handoffs": [],
                    "audio_timeline": [
                        {
                            "audio_id": "AUD_TTS_1",
                            "track_type": "tts",
                            "shot_id": "SEQ_TEST_SHOT_001",
                            "sync_to_event_id": None,
                            "offset_sec": 0.0,
                            "start_sec": 0.2,
                            "end_sec": 1.6,
                            "cue_prompt": "line 1",
                            "tts_text": "Hello from the preview studio.",
                            "volume_db": 0.0,
                            "asset_path": None,
                        },
                        {
                            "audio_id": "AUD_BGM_1",
                            "track_type": "bgm",
                            "shot_id": None,
                            "sync_to_event_id": None,
                            "offset_sec": 0.0,
                            "start_sec": 0.0,
                            "end_sec": 2.0,
                            "cue_prompt": "music",
                            "tts_text": None,
                            "volume_db": -12.0,
                            "asset_path": None,
                        },
                    ],
                },
                "audit_status": {"overall_status": "PASS", "errors": 0, "warnings": 0, "state_hash": "0" * 64},
            }), encoding="utf-8")
            html = gen.generate_html(m)
            d = data_blob(html)
            self.assertEqual(d["subtitles"], [
                {"start": 0.2, "end": 1.6, "text": "Hello from the preview studio."}
            ])
            self.assertIn('id="subtitle-overlay"', html)
            self.assertIn("D.subtitles", html)
            studio_html = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")
            self.assertIn('id="subtitle-overlay"', studio_html)
            self.assertIn("D.subtitles", studio_html)




if __name__ == "__main__":
    unittest.main()
