#!/usr/bin/env python3
"""Generation Adapter: compile a Motion Blueprint into a Render Payload.

Takes a schema-valid ``*.blueprint.json`` and produces a normalized
``render-payload.json`` for video generation models (Kling / Runway /
Wan / ControlNet-Video) with exactly four top-level sections:

- ``global_scene_lock``: character / asset / lighting / environment /
  camera identity that must stay fixed across the whole shot.
- ``temporal_phase_prompts``: one visual prompt per motion event, with
  exact timestamps, translated from technical fields (action_phase,
  posture, contacts, grip_strength) into concise visual directions.
  The first phase also carries ``initial_state_cue`` -- the t=0 pose
  ``semantic_summary`` inherited from the previous shot via handoff --
  prepended to its prompt, so the shot's starting state is explicit.
- ``spatial_control_tracks``: per-keyframe ``root.position`` /
  orientation, contact points and prop angles as motion/pose
  trajectory signals. Prop angle keyframes pin the [start, end]
  window of the motion event that moves the prop (see
  ``_build_spatial_control_tracks``); between keyframes the driver
  interpolates linearly, which is the documented approximation for
  the blueprint's declared (but analytically undefined) speed
  profiles such as ``bell_curve``.
- ``physics_negative_constraints``: prohibitions derived from the
  blueprint's physics (no hand-through-handle while gripping, no foot
  sliding while planted, no door slamming shut, ...).

Input blueprints are validated first (via
``motion-blueprint/validation/validate_blueprint.py``); an invalid
blueprint raises ``ValueError`` instead of producing a payload.

Usage:
    python3 blueprint_compiler.py shot-002-open-door.blueprint.json \\
        --output generation-adapter/examples/shot-002.render-payload.json
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA_DIR = REPO / "motion-blueprint/schemas"
VALIDATOR_PATH = REPO / "motion-blueprint/validation/validate_blueprint.py"
PACK_MANAGER_PATH = REPO / "prompt-library/pack_manager.py"
TARGET_MODELS = ["kling", "runway", "wan", "controlnet-video"]


def _load_validator():
    """Load validate_blueprint.py by file path (no package import)."""
    if not VALIDATOR_PATH.is_file():
        raise RuntimeError(f"validator not found: {VALIDATOR_PATH}")
    spec = importlib.util.spec_from_file_location(
        "motion_blueprint_validator", VALIDATOR_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _validate(blueprint: dict, schema_dir: Path | None = None) -> None:
    validator = _load_validator()
    errors = validator.validate_instance(
        blueprint, schema_dir or DEFAULT_SCHEMA_DIR
    )
    if errors:
        raise ValueError(
            "Invalid blueprint ("
            f"{len(errors)} schema error(s)): " + "; ".join(errors)
        )


def _pose_by_id(blueprint: dict) -> dict:
    return {p["pose_id"]: p for p in blueprint["pose_timeline"]}


def _fmt_vec(vec: dict) -> str:
    return f"({vec['x']:.2f}, {vec['y']:.2f}, {vec['z']:.2f})"


def _contacts_text(pose: dict) -> str:
    active = [c for c in pose.get("contacts", []) if c.get("active")]
    if not active:
        return "no active contacts"
    parts = []
    for c in active:
        text = (
            f"{c['body_part']} in {c['contact_type']} contact with "
            f"{c['target_object_id']}"
        )
        if c.get("grip_strength") is not None:
            text += f" (grip_strength {c['grip_strength']})"
        parts.append(text)
    return "; ".join(parts)


def _build_global_scene_lock(blueprint: dict) -> dict:
    metadata = blueprint["metadata"]
    env_state = metadata["environment_state"]
    characters = metadata["characters"]
    primary = next(
        (c for c in characters if c.get("role") == "primary"), characters[0]
    )
    props = {}
    for prop in env_state.get("props", []):
        props[prop["object_id"]] = {
            "object_id": prop["object_id"],
            "initial_state": prop["initial_state"],
            "final_state": prop["final_state"],
            "initial_angle_deg": prop.get("initial_angle_deg", 0),
            "final_angle_deg": prop.get(
                "final_angle_deg", prop.get("initial_angle_deg", 0)
            ),
            "position": copy.deepcopy(prop["position"])
            if "position" in prop
            else None,
        }
    return {
        "shot_id": metadata["shot_id"],
        "scene_id": metadata["scene_id"],
        "source_blueprint_id": blueprint["blueprint_id"],
        "schema_version": blueprint["schema_version"],
        "character_id": primary["character_id"],
        "asset_version": primary["asset_version"],
        "role": primary["role"],
        "characters": copy.deepcopy(characters),
        "environment_id": metadata["environment_id"],
        "lighting_preset": env_state.get("lighting_preset"),
        "time_of_day": env_state.get("time_of_day"),
        "props": props,
        "camera_context": copy.deepcopy(metadata["camera_context"]),
        "continuity_type": metadata["continuity_type"],
        "duration_sec": metadata["duration_sec"],
        "fps": metadata["fps"],
        "target_models": list(TARGET_MODELS),
    }


def _build_temporal_phase_prompts(blueprint: dict) -> list[dict]:
    poses = _pose_by_id(blueprint)
    # Inherited start state: the t=0 pose summary comes from the
    # previous shot via handoff (e.g. Shot 03: door already open 75
    # deg, right hand still on the handle). It must reach the first
    # phase prompt, otherwise the model re-invents the shot's
    # initial state. Only the first phase carries it.
    first_pose = blueprint["pose_timeline"][0]
    initial_state_cue = first_pose.get("semantic_summary") or None
    phases = []
    for index, event in enumerate(blueprint["motion_timeline"]):
        start_pose = poses[event["start_pose_id"]]
        end_pose = poses[event["end_pose_id"]]
        lines = [
            f"{event['action_name'].replace('_', ' ')} — "
            f"{event['action_phase']} phase "
            f"({event['start_time_sec']:.2f}s–{event['end_time_sec']:.2f}s): "
            f"{event['movement_direction']['semantic'].replace('_', ' ')}.",
            f"Posture changes from {start_pose['body']['posture']} to "
            f"{end_pose['body']['posture']}; "
            f"root moves from {_fmt_vec(start_pose['root']['position'])} "
            f"to {_fmt_vec(end_pose['root']['position'])}.",
            f"Contacts at end of phase: {_contacts_text(end_pose)}.",
        ]
        speed = event["speed"]
        lines.append(
            f"Speed profile {speed['profile']} "
            f"({speed['magnitude_mps']} m/s"
            + (
                f", peak {speed['peak_mps']} m/s"
                if speed.get("peak_mps") is not None
                else ""
            )
            + (
                f", angular velocity {speed['angular_velocity_dps']} deg/s"
                if speed.get("angular_velocity_dps") is not None
                else ""
            )
            + ")."
        )
        for affected in event.get("affected_objects", []):
            delta = affected.get("delta_angle_deg")
            lines.append(
                f"{affected['object_id']} changes from "
                f"{affected['state_before']} to {affected['state_after']}"
                + (
                    f" (rotates by {delta} degrees)"
                    if delta is not None
                    else ""
                )
                + "."
            )
        if end_pose.get("semantic_summary"):
            lines.append(end_pose["semantic_summary"])
        phase = {
            "motion_id": event["motion_id"],
            "action_name": event["action_name"],
            "action_phase": event["action_phase"],
            "sequence_index": event["sequence_index"],
            "start_time_sec": event["start_time_sec"],
            "end_time_sec": event["end_time_sec"],
            "start_frame": round(event["start_time_sec"] * blueprint["metadata"]["fps"]),
            "end_frame": round(event["end_time_sec"] * blueprint["metadata"]["fps"]),
            "start_pose_id": event["start_pose_id"],
            "end_pose_id": event["end_pose_id"],
            "prompt": " ".join(lines),
        }
        if index == 0 and initial_state_cue:
            # First phase only: state the inherited t=0 state up
            # front in the prompt AND as a machine-readable field,
            # so drivers (which copy the prompt verbatim) carry it.
            phase["initial_state_cue"] = initial_state_cue
            phase["prompt"] = (
                f"Initial state: {initial_state_cue} " + phase["prompt"]
            )
        phases.append(phase)
    return phases


def _build_spatial_control_tracks(blueprint: dict) -> dict:
    fps = blueprint["metadata"]["fps"]
    poses = sorted(
        blueprint["pose_timeline"], key=lambda p: p["timestamp_sec"]
    )
    root_trajectory = [
        {
            "timestamp_sec": p["timestamp_sec"],
            "frame": round(p["timestamp_sec"] * fps),
            "position": copy.deepcopy(p["root"]["position"]),
            "orientation": copy.deepcopy(p["root"]["orientation"]),
        }
        for p in poses
    ]

    # Prop angle tracks: a motion's delta_angle_deg applies ONLY over
    # that motion's [start_time_sec, end_time_sec] -- the motion
    # timeline is the authoritative motion data (the contact points
    # agree: e.g. Shot 02's hand stays at the handle rest position
    # until t=1.35, when the door_movement motion starts). Each
    # affecting event therefore contributes TWO keyframes: one at its
    # start (angle still at its pre-event value) and one at its end
    # (angle + delta). Before the first window the track holds the
    # initial angle; after the last window it holds the final angle.
    # A prop no event touches keeps a single keyframe at its initial
    # angle for the whole shot. This mirrors
    # physics_auditor._prop_angle_track, so the compiler track and
    # the auditor's reference track now agree.
    #
    # Interpolation WITHIN a window is LINEAR (the Wan driver's
    # documented contract: linear between keyframes). The blueprint
    # declares speed profiles (bell_curve for the Shot 02 door and
    # handle motions, decelerating for the Shot 03 inertia swing)
    # but defines no analytic curve for them -- only magnitude /
    # peak / angular velocity -- so no bell-shaped sampling can be
    # derived from the blueprint and none is fabricated. Linear
    # between the exact window endpoints is the documented
    # approximation; the endpoints themselves are exact.
    prop_tracks: dict[str, list[dict]] = {}
    env_props = {
        p["object_id"]: p
        for p in blueprint["metadata"]["environment_state"].get("props", [])
    }
    deltas: dict[str, list[tuple[float, float, float]]] = {}
    for event in blueprint["motion_timeline"]:
        for affected in event.get("affected_objects", []):
            if affected.get("delta_angle_deg") is not None:
                deltas.setdefault(affected["object_id"], []).append(
                    (event["start_time_sec"], event["end_time_sec"],
                     affected["delta_angle_deg"])
                )
    for object_id, prop in env_props.items():
        angle = prop.get("initial_angle_deg", 0)
        keyframes = [{
            "timestamp_sec": 0.0,
            "frame": 0,
            "angle_deg": angle,
        }]
        for start_time, end_time, delta in sorted(
                deltas.get(object_id, [])):
            if start_time > keyframes[-1]["timestamp_sec"]:
                keyframes.append({
                    "timestamp_sec": start_time,
                    "frame": round(start_time * fps),
                    "angle_deg": angle,
                })
            angle = round(angle + delta, 4)
            keyframes.append({
                "timestamp_sec": end_time,
                "frame": round(end_time * fps),
                "angle_deg": angle,
            })
        final_angle = prop.get("final_angle_deg", angle)
        if not keyframes or keyframes[-1]["angle_deg"] != final_angle:
            keyframes.append({
                "timestamp_sec": blueprint["metadata"]["duration_sec"],
                "frame": round(blueprint["metadata"]["duration_sec"] * fps),
                "angle_deg": final_angle,
            })
        prop_tracks[object_id] = keyframes

    # Contact tracks: one keyframe per pose in which the contact appears.
    contact_tracks: dict[str, list[dict]] = {}
    for pose in poses:
        for contact in pose.get("contacts", []):
            entry = {
                "timestamp_sec": pose["timestamp_sec"],
                "frame": round(pose["timestamp_sec"] * fps),
                "body_part": contact["body_part"],
                "target_object_id": contact["target_object_id"],
                "contact_type": contact["contact_type"],
                "contact_point": copy.deepcopy(contact["contact_point"]),
                "active": contact["active"],
            }
            if contact.get("grip_strength") is not None:
                entry["grip_strength"] = contact["grip_strength"]
            contact_tracks.setdefault(contact["contact_id"], []).append(entry)

    return {
        "root_trajectory": root_trajectory,
        "prop_angle_tracks": prop_tracks,
        "contact_tracks": contact_tracks,
    }


def _build_physics_negative_constraints(blueprint: dict) -> list[dict]:
    physics = blueprint["physics_constraints"]
    poses = _pose_by_id(blueprint)
    constraints: list[dict] = []

    # Hand / grip contacts: never penetrate or detach while active.
    seen_hand = set()
    for pose in blueprint["pose_timeline"]:
        for contact in pose.get("contacts", []):
            if contact["contact_type"] in ("grip", "push", "pull", "touch"):
                key = (contact["body_part"], contact["target_object_id"])
                if key in seen_hand or not contact.get("active"):
                    continue
                seen_hand.add(key)
                grip = contact.get("grip_strength")
                constraints.append({
                    "constraint": (
                        f"Do not let the {contact['body_part']} pass through "
                        f"or penetrate {contact['target_object_id']}: while "
                        f"the grip is active the hand must stay visibly in "
                        f"contact with the handle surface, never clipping "
                        f"through it or floating detached from it"
                        + (
                            f" (grip_strength {grip})"
                            if grip is not None
                            else ""
                        )
                        + "."
                    ),
                    "reason": (
                        "Contact is active with a locked grip; penetration "
                        "or detachment would break the hand-handle "
                        "interaction established by the blueprint."
                    ),
                    "source": contact["contact_id"],
                })

    # Ground support: planted feet must not slide.
    seen_feet = set()
    for pose in blueprint["pose_timeline"]:
        for contact in pose.get("contacts", []):
            if contact["contact_type"] != "ground_support":
                continue
            key = contact["body_part"]
            if key in seen_feet or not contact.get("active"):
                continue
            seen_feet.add(key)
            max_slip = None
            for cc in physics.get("contact_constraints", []):
                if cc["body_part"] == key and cc["lock_type"] == "no_slip":
                    max_slip = cc["max_slip_m"]
                    break
            constraints.append({
                "constraint": (
                    f"No foot sliding: the {key} must stay planted at its "
                    f"ground contact point while ground_support is active; "
                    f"do not let the foot slip or slide across the floor"
                    + (
                        f" (max slip {max_slip} m)"
                        if max_slip is not None
                        else ""
                    )
                    + "."
                ),
                "reason": (
                    "Planted feet anchor the character's balance; sliding "
                    "feet would break the no-slip contact constraint and "
                    "the weight-transfer continuity."
                ),
                "source": contact["contact_id"],
            })

    # Door / hinged props: never slam shut or move on their own.
    for prop in blueprint["metadata"]["environment_state"].get("props", []):
        kinematics = next(
            (
                k
                for k in physics.get("object_kinematics", [])
                if k["object_id"] == prop["object_id"]
            ),
            None,
        )
        if kinematics is None or kinematics.get("joint_type") != "revolute":
            continue
        lo, hi = kinematics["min_limit"], kinematics["max_limit"]
        is_door = "HANDLE" not in prop["object_id"]
        if is_door:
            action = (
                f"Do not let {prop['object_id']} slam shut or close on its "
                f"own: the door must only rotate on its hinge within "
                f"[{lo}, {hi}] degrees, following the keyframed angle "
                f"track from {prop.get('initial_angle_deg', 0)} to "
                f"{prop.get('final_angle_deg', 0)} degrees, and must never "
                f"swing back, snap closed, or detach from its hinge."
            )
        else:
            action = (
                f"Do not let {prop['object_id']} snap back on its own: "
                f"the lever must only rotate on its hinge within "
                f"[{lo}, {hi}] degrees, following the keyframed angle "
                f"track from {prop.get('initial_angle_deg', 0)} to "
                f"{prop.get('final_angle_deg', 0)} degrees, and must never "
                f"spring back past its rest position or detach."
            )
        constraints.append({
            "constraint": action,
            "reason": (
                "The door is hinge-constrained with inertia and damping; "
                "an unmotivated slam would violate momentum conservation "
                "and the door's kinematic limits."
            ),
            "source": prop["object_id"],
        })

    # Generic guards derived from the physics block.
    if physics.get("collisions", {}).get("prevent_interpenetration"):
        constraints.append({
            "constraint": (
                "Do not let any body part interpenetrate the environment "
                "or props: keep the torso clear of the door "
                "(minimum clearance 0.05 m) and never show limbs passing "
                "through solid surfaces."
            ),
            "reason": (
                "The blueprint requires prevent_interpenetration and "
                "body_self_collision for the whole shot."
            ),
            "source": "physics_constraints.collisions",
        })
    constraints.append({
        "constraint": (
            "Do not teleport the character: the root must follow the "
            "root_trajectory continuously, with no jumps between "
            "keyframes."
        ),
        "reason": (
            "Momentum conservation requires velocity continuity across "
            "phases (preserve_velocity_across_phases)."
        ),
        "source": "physics_constraints.momentum_conservation",
    })
    return constraints


def _load_pack_manager():
    """Load prompt-library/pack_manager.py by file path (no package import)."""
    if not PACK_MANAGER_PATH.is_file():
        raise RuntimeError(f"pack_manager not found: {PACK_MANAGER_PATH}")
    if "pack_manager" in sys.modules:
        return sys.modules["pack_manager"]
    spec = importlib.util.spec_from_file_location(
        "pack_manager", PACK_MANAGER_PATH
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["pack_manager"] = module
    spec.loader.exec_module(module)
    return module


def compile_blueprint(
    blueprint: dict,
    schema_dir: str | Path | None = None,
    theme: str | dict | None = None,
) -> dict:
    """Compile one validated blueprint dict into a render payload.

    Raises ``ValueError`` if the blueprint fails schema validation or
    if ``theme`` is unknown/invalid.
    """
    if not isinstance(blueprint, dict):
        raise ValueError("blueprint must be a JSON object")
    _validate(
        blueprint, Path(schema_dir) if schema_dir else None
    )
    payload = {
        "global_scene_lock": _build_global_scene_lock(blueprint),
        "temporal_phase_prompts": _build_temporal_phase_prompts(blueprint),
        "spatial_control_tracks": _build_spatial_control_tracks(blueprint),
        "physics_negative_constraints": _build_physics_negative_constraints(
            blueprint
        ),
    }
    if theme is not None:
        pm = _load_pack_manager()
        try:
            pack = pm.load_pack(theme) if isinstance(theme, str) else pm.validate_pack(theme)
        except FileNotFoundError as exc:
            raise ValueError(str(exc)) from exc
        payload = pm.apply_pack_to_payload(payload, pack)
    return payload


def compile_blueprint_file(
    input_path: str | Path,
    output_path: str | Path,
    schema_dir: str | Path | None = None,
    theme: str | dict | None = None,
) -> dict:
    """Compile a ``*.blueprint.json`` file and write the payload JSON."""
    with open(input_path, "r", encoding="utf-8") as fh:
        blueprint = json.load(fh)
    payload = compile_blueprint(blueprint, schema_dir, theme=theme)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compile a Motion Blueprint into a Render Payload."
    )
    parser.add_argument("blueprint", help="input *.blueprint.json")
    parser.add_argument("--output", required=True,
                        help="render-payload.json output path")
    parser.add_argument("--schema-dir", default=None)
    parser.add_argument("--theme", default=None,
                        help="optional theme prompt pack name or pack_id")
    args = parser.parse_args(argv)
    try:
        compile_blueprint_file(
            args.blueprint, args.output, args.schema_dir, theme=args.theme
        )
    except (ValueError, OSError, json.JSONDecodeError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote render payload: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
