"""Tests: compiler carries the inherited t=0 state into phase 1.

TDD RED (before the fix): ``blueprint_compiler.compile_blueprint``
only appends each phase's END pose ``semantic_summary`` to its prompt.
The START pose summary at t=0.0 -- the state inherited from the
previous shot via handoff (e.g. Shot 03: door already open 75 deg,
right hand still on the handle) -- never reaches the render payload,
so the first phase prompt does not state the shot's initial state.

Fix contract: the first phase of ``temporal_phase_prompts`` gains
``initial_state_cue`` equal to ``pose_timeline[0].semantic_summary``,
and that cue text is also prepended to the first phase's ``prompt``
(so Kling/Wan prompts, which copy the prompt verbatim, carry it).
Later phases must NOT gain the field. When pose 0 has no summary,
the field is omitted and compilation still succeeds.

Expected summaries are taken verbatim from the blueprints:
- Shot 01: "Mid-stride walking down the hallway toward the closed
  door; left foot planted, right foot swinging forward."
- Shot 02: "Standing square in front of closed door, looking toward
  the lever handle."
- Shot 03: "Door pushed open to 75 degrees; left foot steps forward
  to threshold with forward momentum ready for Shot 03."
"""

import copy
import importlib.util
import json
import pathlib
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "motion-blueprint/examples"

SHOTS = {
    "001": "shot-001-walk-approach.blueprint.json",
    "002": "shot-002-open-door.blueprint.json",
    "003": "shot-003-step-through.blueprint.json",
}

EXPECTED_CUES = {
    "001": ("Mid-stride walking down the hallway toward the closed "
            "door; left foot planted, right foot swinging forward."),
    "002": ("Standing square in front of closed door, looking toward "
            "the lever handle."),
    "003": ("Door pushed open to 75 degrees; left foot steps forward "
            "to threshold with forward momentum ready for Shot 03."),
}


def load_module(name, rel_path):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


blueprint_compiler = load_module(
    "blueprint_compiler", "generation-adapter/blueprint_compiler.py"
)


def load_blueprint(shot):
    with open(EXAMPLES / SHOTS[shot]) as f:
        return json.load(f)


class TestInitialStateCue(unittest.TestCase):
    def test_first_phase_has_initial_state_cue(self):
        for shot, expected in EXPECTED_CUES.items():
            with self.subTest(shot=shot):
                phases = blueprint_compiler.compile_blueprint(
                    load_blueprint(shot))["temporal_phase_prompts"]
                self.assertIn("initial_state_cue", phases[0])
                self.assertEqual(phases[0]["initial_state_cue"], expected)

    def test_first_phase_prompt_contains_initial_state_cue(self):
        for shot, expected in EXPECTED_CUES.items():
            with self.subTest(shot=shot):
                phases = blueprint_compiler.compile_blueprint(
                    load_blueprint(shot))["temporal_phase_prompts"]
                self.assertIn(expected, phases[0]["prompt"])

    def test_later_phases_have_no_initial_state_cue(self):
        for shot in SHOTS:
            phases = blueprint_compiler.compile_blueprint(
                load_blueprint(shot))["temporal_phase_prompts"]
            for phase in phases[1:]:
                with self.subTest(shot=shot, motion=phase["motion_id"]):
                    self.assertNotIn("initial_state_cue", phase)

    def test_shot03_cue_is_the_inherited_handoff_summary(self):
        # Shot 03 t=0 summary is inherited from Shot 02's end pose
        # via handoff-002-to-003; the cue must carry it verbatim so
        # the model does not re-invent the door/hand starting state.
        phases = blueprint_compiler.compile_blueprint(
            load_blueprint("003"))["temporal_phase_prompts"]
        self.assertIn("75 degrees", phases[0]["initial_state_cue"])
        self.assertIn("75 degrees", phases[0]["prompt"])

    def test_missing_pose0_summary_omits_cue_without_error(self):
        blueprint = load_blueprint("002")
        blueprint = copy.deepcopy(blueprint)
        del blueprint["pose_timeline"][0]["semantic_summary"]
        phases = blueprint_compiler.compile_blueprint(blueprint)[
            "temporal_phase_prompts"]
        self.assertNotIn("initial_state_cue", phases[0])
        self.assertTrue(phases[0]["prompt"].strip())

    def test_cue_matches_pose_timeline_first_entry(self):
        for shot in SHOTS:
            blueprint = load_blueprint(shot)
            phases = blueprint_compiler.compile_blueprint(blueprint)[
                "temporal_phase_prompts"]
            self.assertEqual(
                phases[0]["initial_state_cue"],
                blueprint["pose_timeline"][0]["semantic_summary"],
            )


if __name__ == "__main__":
    unittest.main()
