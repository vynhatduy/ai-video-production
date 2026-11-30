"""TDD RED: tests for motion-blueprint/validation/validate_blueprint.py.

The implementation does not exist yet, so importing this module must fail
with ModuleNotFoundError / FileNotFoundError. That is the expected RED state.

Expected values are taken verbatim from:
- motion-blueprint/examples/shot-002-open-door.blueprint.json (Shot 02 data)
- motion-blueprint/schemas/*.schema.json (fps enum 24/25/30/60;
  physics_constraints is a required root key)

NOTE on paths: this file lives at
``motion-blueprint/validation/tests/test_validate_blueprint.py``, so the
repository root is ``parents[3]`` here, not ``parents[2]`` as in the
other two test files (whose ``tests/`` directory is one level shallower
relative to the repo root). ``parents[2]`` would point at
``motion-blueprint/`` and break the SHOT02 / schema paths below.
"""

import importlib.util
import json
import pathlib
import unittest

REPO = pathlib.Path(__file__).resolve().parents[3]
SHOT02 = REPO / "motion-blueprint/examples/shot-002-open-door.blueprint.json"
SCHEMA_DIR = REPO / "motion-blueprint/schemas"


def load_module(name, rel_path):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


validate_blueprint = load_module(
    "validate_blueprint",
    "motion-blueprint/validation/validate_blueprint.py")


def load_shot02():
    with open(SHOT02) as f:
        return json.load(f)


class TestValidateFile(unittest.TestCase):
    def test_valid_shot02_has_no_errors(self):
        self.assertEqual(validate_blueprint.validate_file(SHOT02), [])

    def test_invalid_fps_reports_fps_error(self):
        bad = load_shot02()
        bad["metadata"]["fps"] = 48  # not in schema enum [24, 25, 30, 60]
        # validate_file takes a path; write the bad copy to a temp file.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = pathlib.Path(tmp) / "bad-fps.blueprint.json"
            with open(bad_path, "w") as f:
                json.dump(bad, f)
            found = validate_blueprint.validate_file(bad_path)
        self.assertIsInstance(found, list)
        self.assertTrue(found, "fps=48 should produce at least one error")
        self.assertTrue(
            any("fps" in str(err) for err in found),
            f"no error mentions fps: {found!r}")

    def test_missing_physics_constraints_reports_errors(self):
        bad = load_shot02()
        del bad["physics_constraints"]
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = pathlib.Path(tmp) / "no-physics.blueprint.json"
            with open(bad_path, "w") as f:
                json.dump(bad, f)
            found = validate_blueprint.validate_file(bad_path)
        self.assertIsInstance(found, list)
        self.assertTrue(
            found, "missing physics_constraints should produce errors")

    def test_nonexistent_path_raises(self):
        missing = REPO / "motion-blueprint/examples/does-not-exist.json"
        with self.assertRaises(FileNotFoundError):
            validate_blueprint.validate_file(missing)


class TestValidateInstance(unittest.TestCase):
    def test_validate_instance_matches_validate_file(self):
        instance = load_shot02()
        self.assertEqual(
            validate_blueprint.validate_instance(instance, SCHEMA_DIR), [])

    def test_validate_instance_flags_invalid_fps(self):
        bad = load_shot02()
        bad["metadata"]["fps"] = 48
        found = validate_blueprint.validate_instance(bad, SCHEMA_DIR)
        self.assertTrue(found)
        self.assertTrue(any("fps" in str(err) for err in found))


if __name__ == "__main__":
    unittest.main()
