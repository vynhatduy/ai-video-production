#!/usr/bin/env python3
"""Build Shot 03 (Character Steps Through Door) from the Shot 02->03 handoff.

Reads ``motion-blueprint/examples/handoff-002-to-003.json`` and emits the
full Shot 03 blueprint (2.0s @ 24fps, physics_level M3) to
``motion-blueprint/examples/shot-003-step-through.blueprint.json``.

Design (all numbers derived from the handoff Start State):
- Phase 1 ``step_through_threshold`` (action_phase ``swing``, 0.0-1.0s):
  right foot swings through the threshold; root z 1.28 -> 2.00.
- Phase 2 ``contact_release`` (action_phase ``release``, 1.0-1.4s):
  ``CNT_S03_RHAND_HANDLE`` goes inactive, grip_strength 0.6 -> 0.0,
  right hand returns to a natural walking position.
- Phase 3 ``door_inertia_swing`` (action_phase ``follow_through``,
  1.4-2.0s): ``PROP_DOOR_01`` keeps swinging on inertia 75 -> 85 deg
  and decelerates (momentum damping_ratio 0.35); root z 2.08 -> 2.15.

The task's phase names are NOT in the motion-event schema's
``action_phase`` enum, so they are carried in ``motion_id`` and
``movement_direction.semantic``; the enum values above are the mapping.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_HANDOFF = REPO / "motion-blueprint/examples/handoff-002-to-003.json"
DEFAULT_OUTPUT = REPO / "motion-blueprint/examples/shot-003-step-through.blueprint.json"

CHARACTER_ID = "CHAR_PROTAGONIST_01"
DOOR_FINAL_ANGLE = 85  # deg; door starts Shot 03 at 75 deg (handoff)
DOOR_DELTA_ANGLE = DOOR_FINAL_ANGLE - 75  # +10 deg on inertia


def _joint(x, y, z, pitch, yaw, roll, state):
    return {
        "position": {"x": x, "y": y, "z": z},
        "rotation": {"pitch": pitch, "yaw": yaw, "roll": roll},
        "state": state,
    }


def _contact(contact_id, body_part, target, ctype, point, active, grip=None,
             surface=None):
    entry = {
        "contact_id": contact_id,
        "body_part": body_part,
        "target_object_id": target,
        "contact_type": ctype,
        "contact_point": {"x": point[0], "y": point[1], "z": point[2]},
        "active": active,
    }
    if surface is not None:
        entry["target_surface"] = surface
    if grip is not None:
        entry["grip_strength"] = grip
    return entry


def _pose(pose_id, t, root_pos, root_yaw, vel_z, posture, torso, weight,
          joints, contacts, summary):
    return {
        "pose_id": pose_id,
        "character_id": CHARACTER_ID,
        "timestamp_sec": t,
        "representation": "hybrid",
        "coordinate_space": "world",
        "root": {
            "position": {"x": root_pos[0], "y": root_pos[1], "z": root_pos[2]},
            "orientation": {"pitch": 0, "yaw": root_yaw, "roll": 0},
            "velocity": {"x": 0.0, "y": 0.0, "z": vel_z},
        },
        "body": {
            "posture": posture,
            "torso_orientation": {
                "pitch": torso[0], "yaw": torso[1], "roll": torso[2],
            },
            "head_orientation": {"pitch": 0, "yaw": 0, "roll": 0},
            "gaze_target": "ENV_INNER_ROOM_CENTER",
            "facial_expression": "attentive",
            "weight_distribution": {
                "left_foot": weight[0], "right_foot": weight[1],
            },
        },
        "joints": joints,
        "contacts": contacts,
        "semantic_summary": summary,
    }


def _motion(motion_id, phase, seq, start, end, start_pose, end_pose,
            vector, semantic, curve, speed, depends_on, transition,
            affected=None):
    event = {
        "motion_id": motion_id,
        "actor_id": CHARACTER_ID,
        "action_name": "step_through_door",
        "action_phase": phase,
        "sequence_index": seq,
        "start_time_sec": start,
        "end_time_sec": end,
        "start_pose_id": start_pose,
        "end_pose_id": end_pose,
        "movement_direction": {
            "vector": {"x": vector[0], "y": vector[1], "z": vector[2]},
            "semantic": semantic,
        },
        "curve": curve,
        "speed": speed,
        "depends_on": depends_on,
        "transition_condition": transition,
    }
    if affected is not None:
        event["affected_objects"] = affected
    return event


def build_shot_003(handoff: dict) -> dict:
    start_pose = copy.deepcopy(handoff["start_pose"])
    env_start = handoff["environment_state_start"]

    # --- Pose keyframes -------------------------------------------------
    # POSE_S03_00_START is the handoff Start State, verbatim.
    mid_step = _pose(
        "POSE_S03_01_MID_STEP", 0.5,
        (0.04, 0.0, 1.55), -3, 0.55, "stepping_through", (6, -4, 0),
        (0.85, 0.15),
        {
            "right_shoulder": _joint(0.22, 1.40, 1.55, 52, -10, -5, "extended"),
            "right_elbow": _joint(0.19, 1.15, 1.95, 12, 0, 0, "extended"),
            "right_hand": _joint(-0.24, 0.98, 2.37, -10, -75, -20, "closed_grip"),
            "left_foot": _joint(-0.12, 0.0, 1.38, 0, 0, 0, "planted"),
            "right_foot": _joint(0.14, 0.12, 1.70, -15, 0, 0, "lifted"),
        },
        [
            _contact("CNT_S03_LFOOT_FLOOR", "left_foot",
                     "ENV_OFFICE_HALLWAY_FLOOR", "ground_support",
                     (-0.12, 0.0, 1.38), True, surface="floor_surface"),
            _contact("CNT_S03_RFOOT_FLOOR", "right_foot",
                     "ENV_OFFICE_HALLWAY_FLOOR", "ground_support",
                     (0.14, 0.12, 1.70), False, surface="floor_surface"),
            _contact("CNT_S03_RHAND_HANDLE", "right_hand",
                     "PROP_DOOR_HANDLE_01", "push",
                     (-0.24, 0.98, 2.37), True, grip=0.6,
                     surface="lever_cylindrical_grip"),
        ],
        "Right foot lifted mid-swing through the threshold; left foot "
        "planted, right hand still pushing the door handle.",
    )
    step_landed = _pose(
        "POSE_S03_02_STEP_LANDED", 1.0,
        (0.04, 0.0, 2.00), -2, 0.35, "stepping_through", (8, -8, 0),
        (0.35, 0.65),
        {
            "right_shoulder": _joint(0.22, 1.40, 2.02, 50, -10, -5, "extended"),
            "right_elbow": _joint(0.19, 1.15, 2.35, 12, 0, 0, "extended"),
            "right_hand": _joint(-0.24, 0.98, 2.37, -10, -75, -20, "closed_grip"),
            "left_foot": _joint(-0.12, 0.0, 1.38, 0, 0, 0, "planted"),
            "right_foot": _joint(0.14, 0.0, 2.05, 0, 0, 0, "planted"),
        },
        [
            _contact("CNT_S03_LFOOT_FLOOR", "left_foot",
                     "ENV_OFFICE_HALLWAY_FLOOR", "ground_support",
                     (-0.12, 0.0, 1.38), True, surface="floor_surface"),
            _contact("CNT_S03_RFOOT_FLOOR", "right_foot",
                     "ENV_OFFICE_HALLWAY_FLOOR", "ground_support",
                     (0.14, 0.0, 2.05), True, surface="floor_surface"),
            _contact("CNT_S03_RHAND_HANDLE", "right_hand",
                     "PROP_DOOR_HANDLE_01", "push",
                     (-0.24, 0.98, 2.37), True, grip=0.6,
                     surface="lever_cylindrical_grip"),
        ],
        "Right foot planted inside the room past the threshold; weight "
        "transferred onto the right foot, hand still on the handle.",
    )
    released = _pose(
        "POSE_S03_03_RELEASED", 1.4,
        (0.04, 0.0, 2.08), 0, 0.20, "walking", (4, -2, 0),
        (0.50, 0.50),
        {
            "right_shoulder": _joint(0.24, 1.41, 2.08, 10, 0, -5, "relaxed"),
            "right_elbow": _joint(0.27, 1.12, 2.00, 25, 0, 0, "flexed"),
            "right_hand": _joint(0.28, 0.90, 1.95, 0, 0, 0, "relaxed"),
            "left_foot": _joint(-0.12, 0.0, 1.38, 0, 0, 0, "planted"),
            "right_foot": _joint(0.14, 0.0, 2.05, 0, 0, 0, "planted"),
        },
        [
            _contact("CNT_S03_LFOOT_FLOOR", "left_foot",
                     "ENV_OFFICE_HALLWAY_FLOOR", "ground_support",
                     (-0.12, 0.0, 1.38), True, surface="floor_surface"),
            _contact("CNT_S03_RFOOT_FLOOR", "right_foot",
                     "ENV_OFFICE_HALLWAY_FLOOR", "ground_support",
                     (0.14, 0.0, 2.05), True, surface="floor_surface"),
            _contact("CNT_S03_RHAND_HANDLE", "right_hand",
                     "PROP_DOOR_HANDLE_01", "push",
                     (0.28, 0.90, 1.95), False, grip=0.0,
                     surface="lever_cylindrical_grip"),
        ],
        "Right hand released from the handle (grip 0.0) and returned to a "
        "natural walking position beside the body.",
    )
    end_pose = _pose(
        "POSE_S03_04_END", 2.0,
        (0.04, 0.0, 2.15), 0, 0.10, "walking", (3, 0, 0),
        (0.50, 0.50),
        {
            "right_shoulder": _joint(0.24, 1.41, 2.15, 8, 0, -5, "relaxed"),
            "right_elbow": _joint(0.27, 1.12, 2.08, 20, 0, 0, "flexed"),
            "right_hand": _joint(0.28, 0.88, 2.20, 0, 0, 0, "relaxed"),
            "left_foot": _joint(-0.12, 0.0, 2.25, 0, 0, 0, "planted"),
            "right_foot": _joint(0.14, 0.0, 2.05, 0, 0, 0, "planted"),
        },
        [
            _contact("CNT_S03_LFOOT_FLOOR", "left_foot",
                     "ENV_OFFICE_HALLWAY_FLOOR", "ground_support",
                     (-0.12, 0.0, 2.25), True, surface="floor_surface"),
            _contact("CNT_S03_RFOOT_FLOOR", "right_foot",
                     "ENV_OFFICE_HALLWAY_FLOOR", "ground_support",
                     (0.14, 0.0, 2.05), True, surface="floor_surface"),
            _contact("CNT_S03_RHAND_HANDLE", "right_hand",
                     "PROP_DOOR_HANDLE_01", "push",
                     (0.28, 0.88, 2.20), False, grip=0.0,
                     surface="lever_cylindrical_grip"),
        ],
        "Left foot stepped forward inside the room; door swung to 85 deg "
        "on inertia and settled; character walking clear of the doorway.",
    )

    # --- Motion events --------------------------------------------------
    motions = [
        _motion(
            "MOT_S03_01_STEP_THROUGH_THRESHOLD", "swing", 0,
            0.0, 1.0, "POSE_S03_00_START", "POSE_S03_02_STEP_LANDED",
            (0.0, 0.0, 0.72), "step_through_threshold_right_foot_forward",
            {"type": "ease_in_out"},
            {"profile": "bell_curve", "magnitude_mps": 0.72, "peak_mps": 1.10},
            [],
            {"type": "pose_reached", "target_ref": "POSE_S03_02_STEP_LANDED"},
        ),
        _motion(
            "MOT_S03_02_CONTACT_RELEASE", "release", 1,
            1.0, 1.4, "POSE_S03_02_STEP_LANDED", "POSE_S03_03_RELEASED",
            (0.52, -0.08, -0.42),
            "contact_release_right_hand_off_handle_to_natural_walk",
            {"type": "ease_out"},
            {"profile": "decelerating", "magnitude_mps": 1.70, "peak_mps": 2.20},
            ["MOT_S03_01_STEP_THROUGH_THRESHOLD"],
            {"type": "contact_released", "target_ref": "CNT_S03_RHAND_HANDLE"},
        ),
        _motion(
            "MOT_S03_03_DOOR_INERTIA_SWING", "follow_through", 2,
            1.4, 2.0, "POSE_S03_03_RELEASED", "POSE_S03_04_END",
            (0.0, 0.0, 0.07),
            "door_inertia_swing_75_to_85_deg_decelerating",
            {"type": "ease_out"},
            {"profile": "decelerating", "magnitude_mps": 0.12,
             "peak_mps": 0.20, "angular_velocity_dps": 16.7},
            ["MOT_S03_02_CONTACT_RELEASE"],
            {"type": "angle_threshold", "target_ref": "PROP_DOOR_01",
             "threshold": 85},
            affected=[{
                "object_id": "PROP_DOOR_01",
                "state_before": "open",
                "state_after": "open",
                "delta_angle_deg": DOOR_DELTA_ANGLE,
            }],
        ),
    ]

    # --- Environment state: handoff initial -> Shot 03 final ------------
    props = []
    for prop in env_start["props"]:
        final_angle = prop["initial_angle_deg"]
        if prop["object_id"] == "PROP_DOOR_01":
            final_angle = DOOR_FINAL_ANGLE
        entry = {
            "object_id": prop["object_id"],
            "initial_state": prop["initial_state"],
            "final_state": prop["initial_state"],
            "initial_angle_deg": prop["initial_angle_deg"],
            "final_angle_deg": final_angle,
        }
        if "position" in prop:
            entry["position"] = copy.deepcopy(prop["position"])
        props.append(entry)

    return {
        "schema_version": "1.1.0",
        "blueprint_id": "MB_SCENE_001_SHOT_003",
        "metadata": {
            "shot_id": "SCENE_001_SHOT_003",
            "scene_id": "SCENE_001",
            "duration_sec": 2.0,
            "fps": 24,
            "characters": copy.deepcopy(handoff["characters"]),
            "environment_id": env_start["environment_id"],
            "environment_state": {
                "lighting_preset": env_start.get("lighting_preset"),
                "time_of_day": env_start.get("time_of_day"),
                "props": props,
            },
            "camera_context": {
                "shot_size": "medium_shot",
                "angle": "eye_level",
                "movement": "tracking",
                "lens_mm": 35,
            },
            "continuity_type": handoff.get("continuity_type", "continuous"),
            "source_handoff_id": handoff["handoff_id"],
        },
        "pose_timeline": [start_pose, mid_step, step_landed, released, end_pose],
        "motion_timeline": motions,
        "physics_constraints": {
            "physics_level": "M3",
            "gravity": {
                "enabled": True,
                "direction": {"x": 0.0, "y": -1.0, "z": 0.0},
                "magnitude_mps2": 9.81,
                "balance": {
                    "maintain_com_in_support_polygon": True,
                    "max_torso_lean_deg": 18,
                },
            },
            "collisions": {
                "prevent_interpenetration": True,
                "body_self_collision": True,
                "pairs": [
                    {
                        "actor_a": "CHAR_PROTAGONIST_01:right_hand",
                        "actor_b": "PROP_DOOR_HANDLE_01",
                        "mode": "contact_allowed",
                        "min_clearance_m": 0.0,
                        "friction_coefficient": 0.75,
                    },
                    {
                        "actor_a": "CHAR_PROTAGONIST_01:torso",
                        "actor_b": "PROP_DOOR_01",
                        "mode": "block",
                        "min_clearance_m": 0.05,
                    },
                    {
                        "actor_a": "PROP_DOOR_01",
                        "actor_b": "ENV_DOOR_FRAME_01",
                        "mode": "hinge_constrained",
                        "min_clearance_m": 0.002,
                    },
                ],
            },
            "contact_constraints": [
                {
                    "constraint_id": "PHY_CNT_LFOOT_PLANTED",
                    "body_part": "left_foot",
                    "target_object_id": "ENV_OFFICE_HALLWAY_FLOOR",
                    "start_time_sec": 0.0,
                    "end_time_sec": 1.4,
                    "lock_type": "no_slip",
                    "max_slip_m": 0.01,
                },
                {
                    "constraint_id": "PHY_CNT_RFOOT_LANDED",
                    "body_part": "right_foot",
                    "target_object_id": "ENV_OFFICE_HALLWAY_FLOOR",
                    "start_time_sec": 1.0,
                    "end_time_sec": 2.0,
                    "lock_type": "no_slip",
                    "max_slip_m": 0.01,
                },
                {
                    "constraint_id": "PHY_CNT_RHAND_HANDLE_LOCK",
                    "body_part": "right_hand",
                    "target_object_id": "PROP_DOOR_HANDLE_01",
                    "start_time_sec": 0.0,
                    "end_time_sec": 1.0,
                    "lock_type": "hinge_follow",
                    "max_slip_m": 0.005,
                    "applied_force_n": 18.0,
                    "applied_torque_nm": 3.5,
                },
            ],
            "momentum_conservation": {
                "enabled": True,
                "max_linear_accel_mps2": 4.5,
                "max_angular_accel_dps2": 360.0,
                "preserve_velocity_across_phases": True,
                "damping_ratio": 0.35,
            },
            "object_kinematics": [
                {
                    "object_id": "PROP_DOOR_HANDLE_01",
                    "joint_type": "revolute",
                    "axis": {"x": 0.0, "y": 0.0, "z": 1.0},
                    "pivot_point": {"x": 0.35, "y": 1.02, "z": 1.56},
                    "min_limit": -45,
                    "max_limit": 0,
                    "mass_kg": 0.4,
                    "latch_release_angle_deg": -35,
                },
                {
                    "object_id": "PROP_DOOR_01",
                    "joint_type": "revolute",
                    "axis": {"x": 0.0, "y": 1.0, "z": 0.0},
                    "pivot_point": {"x": -0.45, "y": 0.0, "z": 1.6},
                    "min_limit": 0,
                    "max_limit": 105,
                    "mass_kg": 22.0,
                },
            ],
            "secondary_motion": [
                {
                    "element": "clothing",
                    "stiffness": 0.4,
                    "drag": 0.5,
                    "follow_through_delay_sec": 0.08,
                },
                {
                    "element": "hair",
                    "stiffness": 0.25,
                    "drag": 0.35,
                    "follow_through_delay_sec": 0.1,
                },
            ],
        },
        "validation": {
            "static_status": "pending",
            "visual_status": "pending",
            "physical_status": "pending",
            "rules": {
                "require_monotonic_timestamps": True,
                "require_valid_pose_refs": True,
                "require_contact_before_object_motion": True,
                "disallow_unconstrained_penetration": True,
                "require_human_approval_on_critical": True,
            },
            "issues": [],
            "human_review_required": True,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build Shot 03 blueprint from the Shot 02->03 handoff."
    )
    parser.add_argument("--handoff", default=str(DEFAULT_HANDOFF))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args(argv)
    try:
        with open(args.handoff, "r", encoding="utf-8") as fh:
            handoff = json.load(fh)
        blueprint = build_shot_003(handoff)
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(blueprint, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"Wrote Shot 03 blueprint: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
