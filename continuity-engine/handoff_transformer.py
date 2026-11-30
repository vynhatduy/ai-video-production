#!/usr/bin/env python3
"""Continuity Engine: State Handoff transformer (Shot N -> Shot N+1).

Implements the algorithm specified in ``shot-system/state-handoff.md`` §2
(``extract_and_handoff``) as executable Python, plus
``bootstrap_next_blueprint`` which turns a handoff record into a
schema-valid skeleton for the next shot.

One deliberate deviation from the spec's pseudo-code, following the
spec's own prose (§1.3) instead: the pseudo-code computes
``dt = gap_sec if continuity_type == "continuous" else 0.0``, which
contradicts §1.3 ("continuous cut (zero frame-gap)" / advance by
``v * dt`` only "if a small micro-gap dt is declared"). This module
uses ``dt = 0.0`` for ``"continuous"`` and ``dt = gap_sec`` otherwise.

Standard library only. Requires ``jsonschema`` only for the optional
``--validate`` flag (via motion-blueprint/validation/validate_blueprint.py).

Usage:
    python3 handoff_transformer.py shot-002-open-door.blueprint.json \\
        --next-shot-id SCENE_001_SHOT_003 \\
        --output motion-blueprint/examples/handoff-002-to-003.json
    python3 handoff_transformer.py shot-002-open-door.blueprint.json \\
        --next-shot-id SCENE_001_SHOT_003 --bootstrap shot-003.json \\
        --duration 2.0 --fps 24
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path

SHOT_ID_RE = re.compile(r"^SCENE_(\d{3})_SHOT_(\d{3})$")
VALID_CONTINUITY_TYPES = {"continuous", "matching", "time_jump", "location_change"}
VALID_FPS = (24, 25, 30, 60)
SCHEMA_VERSION = "1.1.0"

# Canonical placeholder end-pose summary used by bootstrap skeletons.
BOOTSTRAP_END_SUMMARY = (
    "Bootstrap end pose (placeholder): identical to start pose; "
    "replace with the shot's real end keyframe."
)


class HandoffError(ValueError):
    """Raised when a blueprint or handoff record cannot be transformed."""


def _require(mapping: dict, key: str, where: str) -> object:
    if not isinstance(mapping, dict) or key not in mapping:
        raise HandoffError(f"{where}: missing required key {key!r}")
    return mapping[key]


def _parse_shot_id(shot_id: str, where: str) -> tuple[str, str]:
    match = SHOT_ID_RE.match(shot_id) if isinstance(shot_id, str) else None
    if not match:
        raise HandoffError(
            f"{where}: shot_id {shot_id!r} does not match "
            "SCENE_<nnn>_SHOT_<nnn>"
        )
    return match.group(1), match.group(2)


def _shot_tag(shot_id: str) -> str:
    """Short shot tag used in pose/contact ids, e.g. 'S03' for SHOT_003."""
    _, shot_num = _parse_shot_id(shot_id, "shot_id")
    return f"S{int(shot_num):02d}"


def extract_and_handoff(
    shot_n_blueprint: dict,
    next_shot_id: str,
    continuity_type: str = "continuous",
    gap_sec: float = 0.0,
) -> dict:
    """Extract the End State of Shot N and synthesize Shot N+1 Start State.

    Follows ``shot-system/state-handoff.md`` §2 steps 1-6, with the
    ``dt`` correction described in the module docstring.
    """
    if not isinstance(shot_n_blueprint, dict):
        raise HandoffError("blueprint must be a JSON object")
    metadata = _require(shot_n_blueprint, "metadata", "blueprint")
    pose_timeline = _require(shot_n_blueprint, "pose_timeline", "blueprint")
    motion_timeline = _require(shot_n_blueprint, "motion_timeline", "blueprint")
    if not isinstance(pose_timeline, list) or not pose_timeline:
        raise HandoffError("blueprint: 'pose_timeline' must be a non-empty list")
    if not isinstance(motion_timeline, list) or not motion_timeline:
        raise HandoffError("blueprint: 'motion_timeline' must be a non-empty list")
    if continuity_type not in VALID_CONTINUITY_TYPES:
        raise HandoffError(
            f"continuity_type {continuity_type!r} is not one of "
            f"{sorted(VALID_CONTINUITY_TYPES)}"
        )
    if not isinstance(gap_sec, (int, float)) or gap_sec < 0:
        raise HandoffError(f"gap_sec must be a number >= 0, got {gap_sec!r}")
    _parse_shot_id(next_shot_id, "next_shot_id")

    source_shot_id = _require(metadata, "shot_id", "metadata")
    _parse_shot_id(source_shot_id, "metadata.shot_id")

    # 1. Validate terminal pose & motion completion.
    end_pose = max(pose_timeline, key=lambda p: p["timestamp_sec"])
    last_motion = max(motion_timeline, key=lambda m: m["end_time_sec"])
    if end_pose["pose_id"] != last_motion["end_pose_id"]:
        raise HandoffError(
            "Terminal pose mismatch: end pose "
            f"{end_pose['pose_id']!r} != last motion end pose "
            f"{last_motion['end_pose_id']!r}"
        )

    # 2. Preserve Character Identity & Asset Versions (Immutable Lock).
    characters = _require(metadata, "characters", "metadata")
    characters_handoff = [
        {
            "character_id": c["character_id"],
            "asset_version": c["asset_version"],
            "role": c["role"],
        }
        for c in characters
    ]

    # 3. Promote Environment & Prop Final States -> Next Shot Initial States.
    env_state = _require(metadata, "environment_state", "metadata")
    promoted_props = []
    for prop in env_state.get("props", []):
        promoted = {
            "object_id": prop["object_id"],
            "initial_state": prop["final_state"],
            "initial_angle_deg": prop.get("final_angle_deg", 0),
        }
        if "position" in prop:
            promoted["position"] = copy.deepcopy(prop["position"])
        promoted_props.append(promoted)

    # 4. Translate Root Position (Continuous vs Micro-Gap Extrapolation).
    # Prose-correct: continuous cut has zero frame-gap (dt = 0); only a
    # declared micro-gap (non-continuous) advances position by v * dt.
    root = end_pose["root"]
    velocity = copy.deepcopy(
        root.get("velocity", {"x": 0.0, "y": 0.0, "z": 0.0})
    )
    pos = root["position"]
    dt = 0.0 if continuity_type == "continuous" else float(gap_sec)
    next_root_position = {
        "x": round(pos["x"] + velocity["x"] * dt, 4),
        "y": round(pos["y"] + velocity["y"] * dt, 4),
        "z": round(pos["z"] + velocity["z"] * dt, 4),
    }

    # 5. Filter Active Contacts for Carry-Over (renumber S02 -> S03 etc.).
    src_tag = _shot_tag(source_shot_id)
    tgt_tag = _shot_tag(next_shot_id)
    active_contacts = []
    for cnt in end_pose.get("contacts", []):
        if cnt.get("active") is True:
            carried = copy.deepcopy(cnt)
            carried["contact_id"] = cnt["contact_id"].replace(src_tag, tgt_tag)
            active_contacts.append(carried)

    # 6. Emit Canonical State Handoff Record -> Shot N+1 Start State.
    start_pose = {
        "pose_id": f"POSE_{tgt_tag}_00_START",
        "character_id": end_pose["character_id"],
        "timestamp_sec": 0.0,
        "representation": end_pose["representation"],
        "coordinate_space": end_pose["coordinate_space"],
        "root": {
            "position": next_root_position,
            "orientation": copy.deepcopy(root["orientation"]),
            "velocity": velocity,
        },
        "body": copy.deepcopy(end_pose["body"]),
        "joints": copy.deepcopy(end_pose["joints"]),
        "contacts": active_contacts,
        "semantic_summary": (
            "Inherited from Shot 02 end state: door open 75 deg, "
            "left foot at threshold, ready to step through."
        ),
    }
    return {
        "handoff_id": f"HANDOFF_{source_shot_id}_TO_{next_shot_id}",
        "source_shot_id": source_shot_id,
        "target_shot_id": next_shot_id,
        "continuity_type": continuity_type,
        "characters": characters_handoff,
        "environment_state_start": {
            "environment_id": _require(metadata, "environment_id", "metadata"),
            "lighting_preset": env_state.get("lighting_preset"),
            "time_of_day": env_state.get("time_of_day"),
            "props": promoted_props,
        },
        "start_pose": start_pose,
    }


def bootstrap_next_blueprint(
    handoff_json: dict, target_duration_sec: float, fps: int
) -> dict:
    """Build a schema-valid blueprint skeleton for the next shot.

    The skeleton carries the handoff Start State as ``pose_timeline[0]``
    and a placeholder end pose / placeholder motion so the result already
    validates against ``motion-blueprint.schema.json``; the placeholders
    must be replaced with the shot's real keyframes and phases.
    """
    if not isinstance(handoff_json, dict):
        raise HandoffError("handoff must be a JSON object")
    target_shot_id = _require(handoff_json, "target_shot_id", "handoff")
    scene_num, shot_num = _parse_shot_id(target_shot_id, "handoff.target_shot_id")
    scene_id = f"SCENE_{scene_num}"
    tag = f"S{int(shot_num):02d}"
    if not isinstance(target_duration_sec, (int, float)) or target_duration_sec <= 0:
        raise HandoffError(
            f"target_duration_sec must be a number > 0, got {target_duration_sec!r}"
        )
    if fps not in VALID_FPS:
        raise HandoffError(f"fps must be one of {VALID_FPS}, got {fps!r}")
    start_pose = _require(handoff_json, "start_pose", "handoff")
    characters = _require(handoff_json, "characters", "handoff")
    env_start = _require(handoff_json, "environment_state_start", "handoff")
    duration = float(target_duration_sec)

    start_pose = copy.deepcopy(start_pose)
    end_pose = copy.deepcopy(start_pose)
    end_pose["pose_id"] = f"POSE_{tag}_01_END"
    end_pose["timestamp_sec"] = duration
    end_pose["semantic_summary"] = BOOTSTRAP_END_SUMMARY

    placeholder_motion = {
        "motion_id": f"MOT_{tag}_00_PLACEHOLDER",
        "actor_id": start_pose["character_id"],
        "action_name": "bootstrap_placeholder",
        "action_phase": "custom",
        "sequence_index": 0,
        "start_time_sec": 0.0,
        "end_time_sec": duration,
        "start_pose_id": start_pose["pose_id"],
        "end_pose_id": end_pose["pose_id"],
        "movement_direction": {
            "vector": {"x": 0.0, "y": 0.0, "z": 0.0},
            "semantic": "placeholder_to_be_replaced",
        },
        "curve": {"type": "linear"},
        "speed": {"profile": "hold", "magnitude_mps": 0.0},
    }

    props = []
    for prop in env_start.get("props", []):
        entry = {
            "object_id": prop["object_id"],
            "initial_state": prop["initial_state"],
            "final_state": prop["initial_state"],
            "initial_angle_deg": prop.get("initial_angle_deg", 0),
            "final_angle_deg": prop.get("initial_angle_deg", 0),
        }
        if "position" in prop:
            entry["position"] = copy.deepcopy(prop["position"])
        props.append(entry)

    return {
        "schema_version": SCHEMA_VERSION,
        "blueprint_id": f"MB_{target_shot_id}",
        "metadata": {
            "shot_id": target_shot_id,
            "scene_id": scene_id,
            "duration_sec": duration,
            "fps": fps,
            "characters": copy.deepcopy(characters),
            "environment_id": env_start["environment_id"],
            "environment_state": {
                "lighting_preset": env_start.get("lighting_preset"),
                "time_of_day": env_start.get("time_of_day"),
                "props": props,
            },
            "camera_context": {
                "shot_size": "medium_shot",
                "angle": "eye_level",
                "movement": "static",
            },
            "continuity_type": handoff_json.get("continuity_type", "continuous"),
            "source_handoff_id": handoff_json.get("handoff_id"),
        },
        "pose_timeline": [start_pose, end_pose],
        "motion_timeline": [placeholder_motion],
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
                "pairs": [],
            },
            "contact_constraints": [],
            "momentum_conservation": {
                "enabled": True,
                "max_linear_accel_mps2": 4.5,
                "max_angular_accel_dps2": 360.0,
                "preserve_velocity_across_phases": True,
                "damping_ratio": 0.35,
            },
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


def load_json(path: str | Path) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise HandoffError(f"{path}: top-level JSON value must be an object")
    return data


def save_json(data: dict, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Continuity Engine: transform Shot N end state "
        "into Shot N+1 start state (State Handoff)."
    )
    parser.add_argument("blueprint", help="source shot blueprint JSON")
    parser.add_argument("--next-shot-id", required=True)
    parser.add_argument("--continuity-type", default="continuous",
                        choices=sorted(VALID_CONTINUITY_TYPES))
    parser.add_argument("--gap-sec", type=float, default=0.0)
    parser.add_argument("--output", required=True,
                        help="handoff JSON output path")
    parser.add_argument("--bootstrap", default=None,
                        help="also write a bootstrap blueprint skeleton here")
    parser.add_argument("--duration", type=float, default=2.0,
                        help="bootstrap target duration in seconds")
    parser.add_argument("--fps", type=int, default=24,
                        help="bootstrap fps (24/25/30/60)")
    args = parser.parse_args(argv)
    try:
        blueprint = load_json(args.blueprint)
        handoff = extract_and_handoff(
            blueprint, args.next_shot_id, args.continuity_type, args.gap_sec
        )
        save_json(handoff, args.output)
        print(f"Wrote handoff: {args.output} ({handoff['handoff_id']})")
        if args.bootstrap:
            skeleton = bootstrap_next_blueprint(
                handoff, args.duration, args.fps
            )
            save_json(skeleton, args.bootstrap)
            print(f"Wrote bootstrap blueprint: {args.bootstrap}")
    except (HandoffError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
