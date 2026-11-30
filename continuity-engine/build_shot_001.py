#!/usr/bin/env python3
"""Build Shot 01 (Character Walks Down Hallway, Stops Before Door).

Emits the full Shot 01 blueprint (1.8s @ 24fps, physics_level M2) to
``motion-blueprint/examples/shot-001-walk-approach.blueprint.json``.

Design (all numbers derived from the Shot 02 Start State, which this
shot must hand off to):
- Phase 1 ``walk_approach`` (action_phase ``approach``, 0.0-1.2s):
  root z -0.35 -> 0.81 at ~1.0 m/s, two alternating steps.
- Phase 2 ``decelerate_stop`` (action_phase ``recovery``, 1.2-1.8s):
  final step decelerates 0.65 -> 0 m/s; root z 0.81 -> 1.0 and the
  character stops standing square before the closed door.
- The end pose POSE_S01_03_ARRIVED is a verbatim copy of Shot 02s t=0
  pose POSE_S02_00_READY (root, body, joints, contacts), except the
  contact ids carry the S01 tag (the transformer renames S01 -> S02).
  PROP_DOOR_01 stays closed_latched at 0 deg and PROP_DOOR_HANDLE_01
  stays neutral_horizontal at 0 deg for the whole shot: Shot 01 never
  touches the door.
- M2 (balance tier) vs M3 (Shots 02-03): no hand contact, no hinge
  pairs -- the door is never interacted with. The door hinge itself
  IS declared in object_kinematics (same revolute hinge as Shots
  02-03, statically locked at 0 deg) so the auditor can check its
  joint limits.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO / "motion-blueprint/examples/shot-001-walk-approach.blueprint.json"

CHARACTER_ID = "CHAR_PROTAGONIST_01"

# --- End pose: verbatim Shot 02 t=0 (POSE_S02_00_READY) ------------------
# Copied from motion-blueprint/examples/shot-002-open-door.blueprint.json.
# Only the contact-id tag differs (S01 here; the handoff transformer
# renames S01 -> S02) and the pose_id itself (S01_03_ARRIVED).
END_ROOT_POS = (0.0, 0.0, 1.0)
END_JOINTS = {
    "right_shoulder": (0.21, 1.42, 1.0, 5, 0, -8, "relaxed"),
    "right_elbow": (0.25, 1.12, 1.02, 12, 0, 0, "relaxed"),
    "right_hand": (0.28, 0.86, 1.04, 0, 0, 0, "relaxed"),
    "left_foot": (-0.14, 0.0, 1.0, 0, -4, 0, "planted"),
    "right_foot": (0.14, 0.0, 1.02, 0, 4, 0, "planted"),
}
END_SUMMARY = (
    "Standing square in front of closed door, looking toward "
    "the lever handle."
)


def _joint(x, y, z, pitch, yaw, roll, state):
    return {
        "position": {"x": x, "y": y, "z": z},
        "rotation": {"pitch": pitch, "yaw": yaw, "roll": roll},
        "state": state,
    }


def _contact(contact_id, body_part, target, ctype, point, active,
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
    return entry


def _foot_contacts(l_point, l_active, r_point, r_active):
    return [
        _contact("CNT_S01_LFOOT_FLOOR", "left_foot",
                 "ENV_OFFICE_HALLWAY_FLOOR", "ground_support",
                 l_point, l_active, surface="floor_surface"),
        _contact("CNT_S01_RFOOT_FLOOR", "right_foot",
                 "ENV_OFFICE_HALLWAY_FLOOR", "ground_support",
                 r_point, r_active, surface="floor_surface"),
    ]


def _pose(pose_id, t, root_pos, root_yaw, vel_z, posture, torso, head,
          gaze, facial, weight, joints, contacts, summary):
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
            "head_orientation": {
                "pitch": head[0], "yaw": head[1], "roll": head[2],
            },
            "gaze_target": gaze,
            "facial_expression": facial,
            "weight_distribution": {
                "left_foot": weight[0], "right_foot": weight[1],
            },
        },
        "joints": joints,
        "contacts": contacts,
        "semantic_summary": summary,
    }


def _motion(motion_id, phase, seq, start, end, start_pose, end_pose,
            vector, semantic, curve, speed, depends_on, transition):
    return {
        "motion_id": motion_id,
        "actor_id": CHARACTER_ID,
        "action_name": "walk_approach",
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


def _walk_joints(shoulder_pitch, root_z, hand_z, l_foot, r_foot):
    """Right-arm swing + feet for a walking keyframe.

    ``l_foot`` / ``r_foot`` are (x, y, z, pitch, yaw, roll, state) tuples.
    The shoulder stays at the root z; the elbow sits halfway between
    shoulder and hand; the hand swings ahead of / behind the root.
    The right arm swings opposite the right leg. Shoulder/elbow heights
    and hand height match Shot 02.
    """
    elbow_z = round(root_z + (hand_z - root_z) / 2, 2)
    return {
        "right_shoulder": _joint(0.21, 1.42, root_z,
                                 shoulder_pitch, 0, -8, "relaxed"),
        "right_elbow": _joint(0.25, 1.12, elbow_z,
                              15 if shoulder_pitch < 0 else 18,
                              0, 0, "flexed"),
        "right_hand": _joint(0.28, 0.88, hand_z, 0, 0, 0, "relaxed"),
        "left_foot": _joint(*l_foot),
        "right_foot": _joint(*r_foot),
    }


def build_shot_001() -> dict:
    # --- Pose keyframes -------------------------------------------------
    start = _pose(
        "POSE_S01_00_START", 0.0,
        (0.0, 0.0, -0.35), 0, 1.10, "walking", (5, 0, 0), (0, 0, 0),
        "PROP_DOOR_01", "neutral", (0.85, 0.15),
        _walk_joints(
            -10, -0.35, -0.42,
            (-0.14, 0.0, -0.49, 0, -4, 0, "planted"),
            (0.14, 0.10, -0.20, -15, 0, 0, "lifted")),
        _foot_contacts((-0.14, 0.0, -0.49), True,
                       (0.14, 0.10, -0.20), False),
        "Mid-stride walking down the hallway toward the closed door; "
        "left foot planted, right foot swinging forward.",
    )

    mid_step = _pose(
        "POSE_S01_01_MID_STEP", 0.6,
        (0.0, 0.0, 0.30), 0, 1.05, "walking", (5, 0, 0), (0, 0, 0),
        "PROP_DOOR_01", "neutral", (0.15, 0.85),
        _walk_joints(
            12, 0.30, 0.38,
            (-0.14, 0.12, 0.44, -15, 0, 0, "lifted"),
            (0.14, 0.0, 0.16, 0, 4, 0, "planted")),
        _foot_contacts((-0.14, 0.12, 0.44), False,
                       (0.14, 0.0, 0.16), True),
        "Right foot planted, left foot swinging forward; steady "
        "walking pace toward the door.",
    )
    last_step = _pose(
        "POSE_S01_02_LAST_STEP", 1.2,
        (0.0, 0.0, 0.81), 0, 0.65, "walking", (4, 0, 0), (-2, 0, 0),
        "PROP_DOOR_01", "neutral", (0.85, 0.15),
        _walk_joints(
            -10, 0.81, 0.74,
            (-0.14, 0.0, 0.67, 0, -4, 0, "planted"),
            (0.14, 0.08, 0.95, -12, 0, 0, "lifted")),
        _foot_contacts((-0.14, 0.0, 0.67), True,
                       (0.14, 0.08, 0.95), False),
        "Last full step: left foot planted, right foot reaching toward "
        "the door; decelerating.",
    )
    # End pose: verbatim Shot 02 t=0 (see END_JOINTS / END_SUMMARY above).
    end = _pose(
        "POSE_S01_03_ARRIVED", 1.8,
        END_ROOT_POS, 0, 0.0, "standing", (0, 0, 0), (-4, 5, 0),
        "PROP_DOOR_HANDLE_01", "focused_neutral", (0.50, 0.50),
        {name: _joint(*vals) for name, vals in END_JOINTS.items()},
        _foot_contacts((-0.14, 0.0, 1.0), True,
                       (0.14, 0.0, 1.02), True),
        END_SUMMARY,
    )

    # --- Motion events --------------------------------------------------
    motions = [
        _motion(
            "MOT_S01_01_WALK_APPROACH", "approach", 0,
            0.0, 1.2, "POSE_S01_00_START", "POSE_S01_02_LAST_STEP",
            (0.0, 0.0, 1.0), "forward_walk_down_hallway_towards_door",
            {"type": "ease_in_out"},
            {"profile": "bell_curve", "magnitude_mps": 0.95,
             "peak_mps": 1.10},
            [],
            {"type": "pose_reached", "target_ref": "POSE_S01_02_LAST_STEP"},
        ),
        _motion(
            "MOT_S01_02_DECELERATE_STOP", "recovery", 1,
            1.2, 1.8, "POSE_S01_02_LAST_STEP", "POSE_S01_03_ARRIVED",
            (0.0, 0.0, 1.0), "decelerate_final_step_and_stop_before_door",
            {"type": "ease_out"},
            {"profile": "decelerating", "magnitude_mps": 0.32,
             "peak_mps": 0.65},
            ["MOT_S01_01_WALK_APPROACH"],
            {"type": "pose_reached", "target_ref": "POSE_S01_03_ARRIVED"},
        ),
    ]

    # --- Environment state: door untouched for the whole shot -----------
    props = [
        {
            "object_id": "PROP_DOOR_01",
            "initial_state": "closed_latched",
            "final_state": "closed_latched",
            "initial_angle_deg": 0,
            "final_angle_deg": 0,
            "position": {"x": -0.45, "y": 0.0, "z": 1.6},
        },
        {
            "object_id": "PROP_DOOR_HANDLE_01",
            "initial_state": "neutral_horizontal",
            "final_state": "neutral_horizontal",
            "initial_angle_deg": 0,
            "final_angle_deg": 0,
            "position": {"x": 0.35, "y": 1.02, "z": 1.56},
        },
    ]

    return {
        "schema_version": "1.1.0",
        "blueprint_id": "MB_SCENE_001_SHOT_001",
        "metadata": {
            "shot_id": "SCENE_001_SHOT_001",
            "scene_id": "SCENE_001",
            "duration_sec": 1.8,
            "fps": 24,
            "characters": [
                {
                    "character_id": CHARACTER_ID,
                    "asset_version": "v1.0.0",
                    "role": "primary",
                }
            ],
            "environment_id": "ENV_OFFICE_HALLWAY_01",
            "environment_state": {
                "lighting_preset": "indoor_neutral_daylight",
                "time_of_day": "morning",
                "props": copy.deepcopy(props),
            },
            "camera_context": {
                "shot_size": "medium_shot",
                "angle": "eye_level",
                "movement": "tracking",
                "lens_mm": 35,
            },
            "continuity_type": "continuous",
        },
        "pose_timeline": [start, mid_step, last_step, end],
        "motion_timeline": motions,
        "physics_constraints": {
            "physics_level": "M2",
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
                        "actor_a": "CHAR_PROTAGONIST_01:torso",
                        "actor_b": "PROP_DOOR_01",
                        "mode": "block",
                        "min_clearance_m": 0.05,
                    },
                ],
            },

            "contact_constraints": [
                {
                    "constraint_id": "PHY_CNT_LFOOT_PLANTED",
                    "body_part": "left_foot",
                    "target_object_id": "ENV_OFFICE_HALLWAY_FLOOR",
                    "start_time_sec": 0.0,
                    "end_time_sec": 0.6,
                    "lock_type": "no_slip",
                    "max_slip_m": 0.01,
                },
                {
                    "constraint_id": "PHY_CNT_RFOOT_PLANTED",
                    "body_part": "right_foot",
                    "target_object_id": "ENV_OFFICE_HALLWAY_FLOOR",
                    "start_time_sec": 0.6,
                    "end_time_sec": 1.2,
                    "lock_type": "no_slip",
                    "max_slip_m": 0.01,
                },
                {
                    "constraint_id": "PHY_CNT_LFOOT_SETTLED",
                    "body_part": "left_foot",
                    "target_object_id": "ENV_OFFICE_HALLWAY_FLOOR",
                    "start_time_sec": 1.2,
                    "end_time_sec": 1.8,
                    "lock_type": "no_slip",
                    "max_slip_m": 0.01,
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
        description="Build Shot 01 blueprint (walk approach, stop before door)."
    )
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args(argv)
    blueprint = build_shot_001()
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(blueprint, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"Wrote Shot 01 blueprint: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
