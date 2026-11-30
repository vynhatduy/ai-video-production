"""TDD RED: tests for composer/scene_composer.py (Phase 2, Buoc 2).

Scene Composer: ghep nhieu template motion-library thanh mot scene
lien tuc (handoff shot N -> shot N+1), roi chay orchestrate_sequence
de validate -> audit -> handoff -> compile -> manifest.

Chay: .venv/bin/python -m unittest discover -s composer/tests -t composer/tests

Kich ban mau: composer/examples/office-coffee-break.script.json
  shot 1 sit_to_stand (ghe z=-0.61, dung z=-0.26, 1.2 s)
  shot 2 walk_segment 2.9 m toi ban (3.6 s) -> root dich z=2.64
  shot 3 reach_and_grasp coc (0.35, 0.98, 3.2) (0.95 s)
  tong 5.75 s = 138 frames @ 24 fps.
"""

import copy
import importlib.util
import json
import pathlib
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
COMPOSER = REPO / "composer" / "scene_composer.py"
EXAMPLE_SCRIPT = REPO / "composer" / "examples" / "office-coffee-break.script.json"
SCHEMA_DIR = REPO / "motion-blueprint" / "schemas"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


composer = load_module("scene_composer", COMPOSER)
validate_mod = load_module(
    "composer_validate_blueprint",
    REPO / "motion-blueprint/validation/validate_blueprint.py")
auditor_mod = load_module(
    "composer_physics_auditor",
    REPO / "motion-blueprint/validation/physics_auditor.py")

ComposerError = composer.ComposerError


def _errors_of(audit_result):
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


def _warnings_of(audit_result):
    found = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("severity") == "warning":
                found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(audit_result)
    return found


def _load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _props_by_id(blueprint):
    return {p["object_id"]: p
            for p in blueprint["metadata"]["environment_state"]["props"]}


def _start_pose(blueprint):
    return min(blueprint["pose_timeline"],
               key=lambda p: p["timestamp_sec"])


def _end_pose(blueprint):
    return max(blueprint["pose_timeline"],
               key=lambda p: p["timestamp_sec"])


class ExampleSceneTests(unittest.TestCase):
    """Kich ban mau 3 shot phai compose thanh manifest PASS."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out_dir = pathlib.Path(cls._tmp.name) / "out"
        cls.manifest = composer.compose_scene(
            EXAMPLE_SCRIPT, cls.out_dir, model="both")
        cls.blueprints = [
            _load_json(p) for p in sorted(cls.out_dir.glob("*.blueprint.json"))
        ]
        assert len(cls.blueprints) == 3, cls.blueprints

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_manifest_pass_and_totals(self):
        self.assertEqual(self.manifest["overall_status"], "PASS")
        self.assertEqual(self.manifest["shot_count"], 3)
        self.assertEqual(self.manifest["sequence_id"], "SCENE_002")
        self.assertAlmostEqual(self.manifest["total_duration_sec"], 5.75)
        self.assertEqual(self.manifest["total_frames"], 138)
        self.assertEqual(len(self.manifest["transitions"]), 2)
        for transition in self.manifest["transitions"]:
            self.assertTrue(transition["strict_match"])
            self.assertEqual(transition["status"], "PASS")
            self.assertEqual(transition["physics"]["errors"], 0)

    def test_start_pose_equals_handoff_start_pose(self):
        for src, tgt in ((0, 1), (1, 2)):
            handoff = _load_json(
                self.out_dir / f"handoff-00{src + 1}-to-00{tgt + 1}.json")
            self.assertEqual(_start_pose(self.blueprints[tgt]),
                             handoff["start_pose"])
            self.assertEqual(
                self.blueprints[tgt]["metadata"]["source_handoff_id"],
                handoff["handoff_id"])

    def test_props_final_to_initial(self):
        shot1, shot2, shot3 = self.blueprints
        p1, p2, p3 = (_props_by_id(b) for b in self.blueprints)
        # Ghe: shot 1 occupied -> vacant; shot 2/3 giu vacant.
        self.assertEqual(p1["PROP_CHAIR_01"]["initial_state"], "occupied")
        self.assertEqual(p1["PROP_CHAIR_01"]["final_state"], "vacant")
        self.assertEqual(p2["PROP_CHAIR_01"]["initial_state"], "vacant")
        self.assertEqual(p3["PROP_CHAIR_01"]["initial_state"], "vacant")
        # Coc: shot 1/2 on_table; shot 3 on_table -> held_in_hand.
        self.assertEqual(p1["PROP_COFFEE_CUP_01"]["initial_state"], "on_table")
        self.assertEqual(p2["PROP_COFFEE_CUP_01"]["initial_state"], "on_table")
        self.assertEqual(p3["PROP_COFFEE_CUP_01"]["initial_state"], "on_table")
        self.assertEqual(p3["PROP_COFFEE_CUP_01"]["final_state"], "held_in_hand")
        self.assertEqual(p3["PROP_COFFEE_CUP_01"]["position"],
                         {"x": 0.35, "y": 0.98, "z": 3.2})
        # Ban khong doi trang thai xuyen scene.
        self.assertEqual(p2["PROP_TABLE_01"]["initial_state"], "unchanged")
        self.assertEqual(p3["PROP_TABLE_01"]["initial_state"], "unchanged")

    def test_root_continuity_values(self):
        shot1, shot2, shot3 = self.blueprints
        self.assertEqual(_end_pose(shot1)["root"]["position"],
                         {"x": 0.0, "y": 0.0, "z": -0.26})
        self.assertEqual(_end_pose(shot2)["root"]["position"],
                         {"x": 0.0, "y": 0.0, "z": 2.64})
        self.assertEqual(_start_pose(shot3)["root"]["position"],
                         {"x": 0.0, "y": 0.0, "z": 2.64})
        # Tay nam coc dung vi tri coc o GRIP.
        grip = _end_pose(shot3)
        self.assertEqual(grip["joints"]["right_hand"]["position"],
                         {"x": 0.35, "y": 0.98, "z": 3.2})

    def test_blueprints_schema_and_audit_zero_errors(self):
        for blueprint in self.blueprints:
            errors = validate_mod.validate_instance(blueprint, SCHEMA_DIR)
            self.assertEqual(errors, [], f"schema errors: {errors}")
            audit = auditor_mod.audit_blueprint(blueprint)
            self.assertEqual(
                _errors_of(audit), [],
                f"audit errors: {json.dumps(audit, indent=1)}")
            self.assertTrue(audit["passed"])
            # Chi con warning Rule 3: khong co object_kinematics nao
            # (template chi khai kinematics cho cua/tay nam; ghe/ban/coc
            # la prop cung khong co joint limit de kiem tra).
            warnings = _warnings_of(audit)
            self.assertEqual(len(warnings), 1)
            self.assertIn("No object_kinematics", warnings[0]["message"])


class ScriptErrorTests(unittest.TestCase):
    """Script loi phai raise ComposerError ro rang, truoc khi compose."""

    def _compose_variant(self, mutate):
        script = _load_json(EXAMPLE_SCRIPT)
        mutate(script)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "variant.script.json"
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(script, fh)
            with self.assertRaises(ComposerError):
                composer.compose_scene(path, pathlib.Path(tmp) / "out",
                                       model="kling")

    def test_unknown_template_raises(self):
        def mutate(script):
            script["shots"][1]["template"] = "fly_away"
        self._compose_variant(mutate)

    def test_bad_shot_id_pattern_raises(self):
        def mutate(script):
            script["shots"][1]["shot_id"] = "SCENE_002_SHOT_2"
        self._compose_variant(mutate)

    def test_shot_scene_mismatch_raises(self):
        def mutate(script):
            script["shots"][1]["shot_id"] = "SCENE_003_SHOT_002"
        self._compose_variant(mutate)

    def test_missing_top_field_raises(self):
        def mutate(script):
            del script["shots"]
        self._compose_variant(mutate)

    def test_missing_scene_id_raises(self):
        def mutate(script):
            del script["scene_id"]
        self._compose_variant(mutate)

    def test_missing_required_param_raises(self):
        def mutate(script):
            del script["shots"][1]["params"]["distance_m"]
        self._compose_variant(mutate)

    def test_duplicate_shot_id_raises(self):
        def mutate(script):
            script["shots"][2]["shot_id"] = script["shots"][1]["shot_id"]
        self._compose_variant(mutate)

    def test_bad_fps_raises(self):
        def mutate(script):
            script["fps"] = 23
        self._compose_variant(mutate)


class DeltaShiftTests(unittest.TestCase):
    """Delta nho (sai so lam tron) duoc dich chuyen; lech lon thi raise."""

    def _variant_path(self, tmp, cup_z):
        script = _load_json(EXAMPLE_SCRIPT)
        script["props"][2]["position"]["z"] = cup_z
        script["shots"][2]["params"]["target_position"]["z"] = cup_z
        path = pathlib.Path(tmp) / "variant.script.json"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(script, fh)
        return path

    def test_small_residue_is_shifted(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "out"
            manifest = composer.compose_scene(
                self._variant_path(tmp, 3.22), out, model="kling")
            self.assertEqual(manifest["overall_status"], "PASS")
            shot3 = _load_json(
                out / "shot-003-reach_and_grasp.blueprint.json")
            # Ca coc va tay deu dich -0.02 m ve root handoff (z=2.64).
            self.assertEqual(
                _props_by_id(shot3)["PROP_COFFEE_CUP_01"]["position"],
                {"x": 0.35, "y": 0.98, "z": 3.2})
            self.assertEqual(
                _end_pose(shot3)["joints"]["right_hand"]["position"],
                {"x": 0.35, "y": 0.98, "z": 3.2})

    def test_large_mismatch_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ComposerError):
                composer.compose_scene(
                    self._variant_path(tmp, 4.0),
                    pathlib.Path(tmp) / "out", model="kling")


if __name__ == "__main__":
    unittest.main()
