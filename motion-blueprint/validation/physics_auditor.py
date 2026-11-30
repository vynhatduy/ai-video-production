#!/usr/bin/env python3
"""Pre-Render Physics Auditor: check a Motion Blueprint for physical
plausibility BEFORE it is compiled into a render payload.

Runs standalone (CLI) and imports as a module. Output is structured:
every rule reports pass/fail plus its violations, each violation is
marked ``error`` (fails the audit) or ``warning`` (passes, but needs
a human look). Warnings never fail an audit.

Three rules:

1. ``contact_prop_consistency`` -- Contact-Prop Spatial Consistency.
   Every ACTIVE contact whose ``target_object_id`` is a prop must sit
   on that prop's valid position at that timestamp:
   - ``PROP_DOOR_HANDLE_01`` rides on the door: its expected position
     is the door hinge pivot plus the handle's rest offset rotated by
     the door angle at that time (rigid-body rotation about the hinge
     Y axis; see ``_expected_handle_position``).
   - ``PROP_DOOR_01`` itself: the contact point must lie on the door
     panel plane, within the hinge-to-handle width.
   - Any other prop: the contact point must sit on the prop's
     declared ``position``.
   Threshold ``CONTACT_TOLERANCE_M = 0.10`` m. Why 0.10: blueprint
   coordinates are rounded to 0.01 m; the largest deviation measured
   on the real Shot 01-03 data is ~0.06 m (the palm sits 0.04-0.06 m
   below the handle centreline while gripping, e.g. Shot 02 t=1.35
   and t=2.4, Shot 03 t=0); a lever grip radius is ~0.02 m. 0.10 m
   passes all real contacts with headroom and still catches gross
   detachment (a hand floating 0.5 m off the handle). Inactive
   contacts are skipped: a released hand is allowed to be anywhere.

2. ``velocity_continuity`` -- Velocity & Acceleration Continuity.
   Root velocity is checked two ways: finite differences of the root
   positions between consecutive pose keyframes (the sampled velocity
   the Wan driver interpolates), and the poses' own instantaneous
   ``root.velocity`` fields when present.
   - Per-frame jump: the sampled velocity may change by at most
     ``MAX_DELTA_V_PER_FRAME_MPS = 2.5`` m/s in one frame. At 24 fps
     that is 60 m/s^2 -- about 13x the blueprint's own
     ``max_linear_accel_mps2`` (4.5 m/s^2) -- i.e. physically absurd
     for a walking human. Measured on the real data BEFORE choosing
     the threshold, the largest jump is 0.70 m/s (Shot 03 root,
     segment averages 0.9 -> 0.2 m/s), so 2.5 fits the real data
     with 3.5x headroom and was NOT lowered to fit anything.
   - Implied acceleration: ``|dv| / dt`` between segment midpoints
     (and between instantaneous velocity fields) must stay within the
     blueprint's own ``physics_constraints.momentum_conservation
     .max_linear_accel_mps2`` (4.5 m/s^2 in all three shots; default
     4.5 when the block is absent). Real max is ~1.75 m/s^2.
   - Handoff (``audit_transition``): for a ``continuous`` cut the
     target shot's start velocity must match the source shot's end
     velocity (error above 2.5 m/s, warning above 0.5 m/s), the root
     position must not jump (error above 0.05 m -- a jump is an
     infinite velocity), and each prop angle must continue (error
     above 0.5 deg). Real data: velocity jump exactly 0.0 m/s and
     position jump 0.0 m on both links (001->002, 002->003).

3. ``mechanical_limits`` -- Joint & Prop Mechanical Limits.
   Every keyframe of a prop angle track (initial angle, each
   ``delta_angle_deg`` applied over its motion's [start_time,
   end_time], final angle) must stay inside ``[min_limit,
   max_limit]`` declared in ``physics_constraints.object_kinematics``.
   NOTE: the angle track here is built from the motion timeline --
   the same window keyframes ``blueprint_compiler`` now emits (see
   ``_prop_angle_track``); the two tracks agree. Real data: door
   [0, 105] deg (0 -> 75 -> 85), handle [-45, 0] deg (0 -> -40).

Known limits (documented, not silently worked around):
- The blueprints carry NO prop dimensions (no door height/width, no
  handle size -- ``asset-management/prop-bible.md`` has none either),
  so the door check verifies the contact lies on the door panel
  plane within the hinge-to-handle width, but cannot verify its
  height (y) against a real door height, and cannot detect a hand
  penetrating THROUGH a prop (distance ~0 in both cases). What the
  distance check catches is detachment / a hand in the wrong place.
- Prop angular velocity at a handoff is NOT checked from the angle
  tracks: those tracks are linear interpolations, while the motions
  use ``bell_curve`` profiles whose endpoint velocity is ~0, so a
  track-average jump (e.g. door 31.25 -> 5 deg/s across 002->003)
  is an artefact of the coarse keyframing, not physical evidence.
  Root velocity (which the poses carry as instantaneous fields) IS
  checked at handoffs.
- Shot 01 declares ``object_kinematics`` for PROP_DOOR_01 (same
  revolute hinge as Shots 02/03; the door is statically locked at
  0 deg in this shot), so Rule 3 checks its limits like the others.

Usage:
    python3 physics_auditor.py shot-002-open-door.blueprint.json
    python3 physics_auditor.py shot-001.blueprint.json \\
        shot-002.blueprint.json shot-003.blueprint.json
    python3 physics_auditor.py shot-002.blueprint.json --json
Exit code: 0 pass, 1 any error, 2 usage / unreadable input.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from pathlib import Path

RULE_CONTACT = "contact_prop_consistency"
RULE_VELOCITY = "velocity_continuity"
RULE_MECHANICAL = "mechanical_limits"
ALL_RULES = (RULE_CONTACT, RULE_VELOCITY, RULE_MECHANICAL)

CONTACT_TOLERANCE_M = 0.10
MAX_DELTA_V_PER_FRAME_MPS = 2.5
HANDOFF_VELOCITY_WARNING_MPS = 0.5
HANDOFF_POSITION_TOLERANCE_M = 0.05
HANDOFF_ANGLE_TOLERANCE_DEG = 0.5
DEFAULT_MAX_LINEAR_ACCEL_MPS2 = 4.5

DOOR_ID = "PROP_DOOR_01"
HANDLE_ID = "PROP_DOOR_HANDLE_01"


def _vec(point: dict) -> tuple[float, float, float]:
    return (float(point["x"]), float(point["y"]), float(point["z"]))


def _dist(a: tuple, b: tuple) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _mag(v: tuple) -> float:
    return math.sqrt(sum(x * x for x in v))


def _sub(a: tuple, b: tuple) -> tuple:
    return tuple(x - y for x, y in zip(a, b))


def _sorted_poses(blueprint: dict) -> list[dict]:
    poses = blueprint.get("pose_timeline")
    if not isinstance(poses, list) or not poses:
        raise ValueError("blueprint: 'pose_timeline' must be a non-empty list")
    return sorted(poses, key=lambda p: p["timestamp_sec"])


def _props_by_id(blueprint: dict) -> dict:
    env = blueprint.get("metadata", {}).get("environment_state", {})
    return {p["object_id"]: p for p in env.get("props", [])}


def _kinematics_by_id(blueprint: dict) -> dict:
    physics = blueprint.get("physics_constraints", {})
    entries = physics.get("object_kinematics") or []
    return {k["object_id"]: k for k in entries}


def _max_linear_accel(blueprint: dict) -> float:
    momentum = blueprint.get("physics_constraints", {}).get(
        "momentum_conservation", {})
    value = momentum.get("max_linear_accel_mps2")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return DEFAULT_MAX_LINEAR_ACCEL_MPS2


def _prop_angle_track(blueprint: dict, object_id: str) -> list | None:
    """Angle keyframes [(t, angle_deg)] for a prop.

    A motion's ``delta_angle_deg`` applies over THAT motion's
    [start_time_sec, end_time_sec] -- the door only turns while the
    door_movement motion runs (Shot 02: 1.35-2.4s), not from t=0.
    ``blueprint_compiler`` emits the same window keyframes (it used
    to stamp the delta at the motion's end time only and linearly
    interpolate from t=0, implying the door drifts open before the
    character even touches it -- contradicted by the contact points,
    which stay at the handle rest position until t=1.35). The motion
    timeline is the authoritative motion data, so the auditor uses it.
    Returns None when the prop declares no angle.
    """
    props = _props_by_id(blueprint)
    prop = props.get(object_id)
    if prop is None or "initial_angle_deg" not in prop:
        return None
    angle = float(prop["initial_angle_deg"])
    keyframes = [(0.0, angle)]
    deltas = []
    for event in blueprint.get("motion_timeline", []):
        for affected in event.get("affected_objects", []):
            if (affected.get("object_id") == object_id
                    and affected.get("delta_angle_deg") is not None):
                deltas.append((float(event["start_time_sec"]),
                               float(event["end_time_sec"]),
                               float(affected["delta_angle_deg"])))
    for start_time, end_time, delta in sorted(deltas):
        if start_time > keyframes[-1][0]:
            keyframes.append((start_time, angle))
        angle = round(angle + delta, 4)
        keyframes.append((end_time, angle))
    final_angle = float(prop.get("final_angle_deg", angle))
    if keyframes[-1][1] != final_angle:
        duration = float(blueprint["metadata"]["duration_sec"])
        keyframes.append((duration, final_angle))
    return keyframes


def _angle_at(track: list, timestamp: float) -> float:
    """Linear interpolation of an angle track (same as the Wan driver)."""
    if timestamp <= track[0][0]:
        return track[0][1]
    if timestamp >= track[-1][0]:
        return track[-1][1]
    for (t0, a0), (t1, a1) in zip(track, track[1:]):
        if t0 <= timestamp <= t1:
            alpha = 0.0 if t1 == t0 else (timestamp - t0) / (t1 - t0)
            return a0 + alpha * (a1 - a0)
    return track[-1][1]  # pragma: no cover


def _rot_y_xz(x: float, z: float, phi_deg: float) -> tuple[float, float]:
    """Rotate (x, z) about +Y by phi degrees (right-hand rule).

    The door angle convention is verified against the real data:
    door angle +75 deg rotates the handle offset (0.80, -0.04) to
    (0.246, 0.763), i.e. world (-0.204, 2.363) vs the blueprint's
    contact point (-0.24, 0.98, 2.37) -- within 0.06 m. So a door
    angle of +theta means phi = -theta about +Y.
    """
    phi = math.radians(phi_deg)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    return (x * cos_p + z * sin_p, -x * sin_p + z * cos_p)


def _door_pivot(blueprint: dict) -> tuple | None:
    kinematics = _kinematics_by_id(blueprint).get(DOOR_ID)
    if kinematics is not None and "pivot_point" in kinematics:
        return _vec(kinematics["pivot_point"])
    door = _props_by_id(blueprint).get(DOOR_ID)
    if door is not None and "position" in door:
        return _vec(door["position"])
    return None


def _expected_handle_position(
    blueprint: dict, timestamp: float
) -> tuple | None:
    """Where the door handle must be at `timestamp` (rigid body).

    The handle is fixed to the door: its rest position (door closed,
    angle 0) rotates with the door about the hinge pivot. Returns
    None when the pivot, the handle rest position, or the door angle
    track is missing from the blueprint.
    """
    props = _props_by_id(blueprint)
    handle = props.get(HANDLE_ID)
    if handle is None or "position" not in handle:
        return None
    pivot = _door_pivot(blueprint)
    if pivot is None:
        return None
    door_track = _prop_angle_track(blueprint, DOOR_ID)
    if door_track is None:
        return None
    rest = _vec(handle["position"])
    offset = _sub(rest, pivot)
    door_angle = _angle_at(door_track, timestamp)
    rx, rz = _rot_y_xz(offset[0], offset[2], -door_angle)
    return (pivot[0] + rx, rest[1], pivot[2] + rz)


def _door_panel_check(
    blueprint: dict, contact_point: tuple, timestamp: float
) -> tuple[float | None, float | None, float | None, str | None]:
    """Distance of a contact point to the door panel.

    Returns (distance_to_plane_m, along_width_m, door_width_m, note).
    The panel is the vertical plane through the hinge axis and the
    rotated hinge-to-handle direction; the width is the horizontal
    hinge-to-handle distance (0.80 m in the real data). Height (y)
    cannot be verified: the blueprints declare no door height.
    """
    props = _props_by_id(blueprint)
    handle = props.get(HANDLE_ID)
    pivot = _door_pivot(blueprint)
    door_track = _prop_angle_track(blueprint, DOOR_ID)
    if handle is None or "position" not in handle:
        return None, None, None, "no handle rest position to derive door width"
    if pivot is None:
        return None, None, None, "no door pivot declared"
    if door_track is None:
        return None, None, None, "no door angle track"
    rest = _vec(handle["position"])
    offset = _sub(rest, pivot)
    width = math.hypot(offset[0], offset[2])
    if width == 0:
        return None, None, None, "door width is zero (pivot == handle)"
    door_angle = _angle_at(door_track, timestamp)
    wx, wz = _rot_y_xz(offset[0], offset[2], -door_angle)
    wx, wz = wx / width, wz / width  # unit width direction (xz)
    nx, nz = wz, -wx  # unit panel normal (xz)
    rel = _sub(contact_point, pivot)
    distance = abs(rel[0] * nx + rel[2] * nz)
    along = rel[0] * wx + rel[2] * wz
    return distance, along, width, None

def _violation(rule, severity, message, details=None):
    entry = {"rule": rule, "severity": severity, "message": message}
    if details:
        entry["details"] = details
    return entry


def _check_contact_rule(blueprint: dict):
    """Rule 1: active prop contacts must sit on their prop."""
    violations = []
    props = _props_by_id(blueprint)
    max_distance = None
    checked = 0
    for pose in _sorted_poses(blueprint):
        timestamp = float(pose["timestamp_sec"])
        for contact in pose.get("contacts", []):
            if not contact.get("active"):
                continue  # a released hand may be anywhere
            target = contact.get("target_object_id")
            if target not in props:
                if isinstance(target, str) and target.startswith("PROP_"):
                    violations.append(_violation(
                        RULE_CONTACT, "error",
                        f"Contact {contact.get('contact_id')} at "
                        f"t={timestamp}s targets unknown prop "
                        f"{target!r} (not in metadata props).",
                        {"contact_id": contact.get("contact_id"),
                         "pose_id": pose.get("pose_id"),
                         "timestamp_sec": timestamp,
                         "target_object_id": target}))
                continue  # ENV_* targets (floor, ...) are out of scope
            point = _vec(contact["contact_point"])
            base = {"contact_id": contact.get("contact_id"),
                    "pose_id": pose.get("pose_id"),
                    "timestamp_sec": timestamp,
                    "target_object_id": target,
                    "contact_point": list(point)}
            if target == HANDLE_ID:
                expected = _expected_handle_position(blueprint, timestamp)
                if expected is None:
                    violations.append(_violation(
                        RULE_CONTACT, "warning",
                        f"Cannot verify handle contact "
                        f"{contact.get('contact_id')} at t={timestamp}s: "
                        f"pivot, handle rest position or door angle "
                        f"track missing from blueprint.", dict(base)))
                    continue
                distance = _dist(point, expected)
                checked += 1
                max_distance = distance if max_distance is None else max(
                    max_distance, distance)
                if distance > CONTACT_TOLERANCE_M:
                    violations.append(_violation(
                        RULE_CONTACT, "error",
                        f"Contact {contact.get('contact_id')} at "
                        f"t={timestamp}s is {distance:.3f} m from the "
                        f"handle (tolerance "
                        f"{CONTACT_TOLERANCE_M:.2f} m): hand detached "
                        f"from {target} or placed in the wrong spot.",
                        dict(base, distance_m=round(distance, 4),
                             threshold_m=CONTACT_TOLERANCE_M,
                             expected_position=[round(v, 4)
                                                for v in expected])))
            elif target == DOOR_ID:
                distance, along, width, note = _door_panel_check(
                    blueprint, point, timestamp)
                if note is not None:
                    violations.append(_violation(
                        RULE_CONTACT, "warning",
                        f"Cannot verify door contact "
                        f"{contact.get('contact_id')} at t={timestamp}s: "
                        f"{note}.", dict(base)))
                    continue
                checked += 1
                max_distance = distance if max_distance is None else max(
                    max_distance, distance)
                if (distance > CONTACT_TOLERANCE_M
                        or along < -CONTACT_TOLERANCE_M
                        or along > width + CONTACT_TOLERANCE_M):
                    violations.append(_violation(
                        RULE_CONTACT, "error",
                        f"Contact {contact.get('contact_id')} at "
                        f"t={timestamp}s is off the door panel "
                        f"(plane distance {distance:.3f} m, along-width "
                        f"{along:.3f} m of {width:.3f} m; tolerance "
                        f"{CONTACT_TOLERANCE_M:.2f} m).",
                        dict(base, distance_to_plane_m=round(distance, 4),
                             along_width_m=round(along, 4),
                             door_width_m=round(width, 4),
                             threshold_m=CONTACT_TOLERANCE_M)))
            else:
                prop = props[target]
                if "position" not in prop:
                    violations.append(_violation(
                        RULE_CONTACT, "warning",
                        f"Cannot verify contact "
                        f"{contact.get('contact_id')} at t={timestamp}s: "
                        f"prop {target} declares no position.",
                        dict(base)))
                    continue
                expected = _vec(prop["position"])
                distance = _dist(point, expected)
                checked += 1
                max_distance = distance if max_distance is None else max(
                    max_distance, distance)
                if distance > CONTACT_TOLERANCE_M:
                    violations.append(_violation(
                        RULE_CONTACT, "error",
                        f"Contact {contact.get('contact_id')} at "
                        f"t={timestamp}s is {distance:.3f} m from prop "
                        f"{target} (tolerance "
                        f"{CONTACT_TOLERANCE_M:.2f} m).",
                        dict(base, distance_m=round(distance, 4),
                             threshold_m=CONTACT_TOLERANCE_M,
                             expected_position=[round(v, 4)
                                                for v in expected])))
    return violations, max_distance, checked


def _segment_velocities(poses: list) -> list:
    """Finite-difference root velocities between consecutive poses."""
    segments = []
    for earlier, later in zip(poses, poses[1:]):
        t0 = float(earlier["timestamp_sec"])
        t1 = float(later["timestamp_sec"])
        dt = t1 - t0
        if dt <= 0:
            continue
        velocity = tuple(
            (later["root"]["position"][axis]
             - earlier["root"]["position"][axis]) / dt
            for axis in ("x", "y", "z"))
        segments.append({"t0": t0, "t1": t1, "dt": dt,
                         "mid": (t0 + t1) / 2.0, "velocity": velocity,
                         "speed": _mag(velocity)})
    return segments


def _check_velocity_rule(blueprint: dict):
    """Rule 2: no unphysical velocity jump / acceleration."""
    violations = []
    poses = _sorted_poses(blueprint)
    accel_limit = _max_linear_accel(blueprint)
    max_delta_v = 0.0
    max_accel = 0.0
    segments = _segment_velocities(poses)
    for prev, cur in zip(segments, segments[1:]):
        delta_v = _mag(_sub(cur["velocity"], prev["velocity"]))
        max_delta_v = max(max_delta_v, delta_v)
        dt_mid = cur["mid"] - prev["mid"]
        accel = delta_v / dt_mid if dt_mid > 0 else float("inf")
        max_accel = max(max_accel, accel)
        if delta_v > MAX_DELTA_V_PER_FRAME_MPS:
            violations.append(_violation(
                RULE_VELOCITY, "error",
                f"Root velocity jumps by {delta_v:.2f} m/s in one "
                f"frame at t={cur['t0']}s (limit "
                f"{MAX_DELTA_V_PER_FRAME_MPS:.1f} m/s/frame): "
                f"{prev['speed']:.2f} -> {cur['speed']:.2f} m/s.",
                {"timestamp_sec": cur["t0"],
                 "delta_v_mps": round(delta_v, 4),
                 "threshold_mps": MAX_DELTA_V_PER_FRAME_MPS,
                 "speed_before_mps": round(prev["speed"], 4),
                 "speed_after_mps": round(cur["speed"], 4)}))
        if accel > accel_limit:
            violations.append(_violation(
                RULE_VELOCITY, "error",
                f"Implied root acceleration {accel:.2f} m/s^2 at "
                f"t={cur['t0']}s exceeds the blueprint limit "
                f"{accel_limit:.1f} m/s^2 "
                f"(max_linear_accel_mps2).",
                {"timestamp_sec": cur["t0"],
                 "accel_mps2": round(accel, 4),
                 "limit_mps2": accel_limit,
                 "delta_v_mps": round(delta_v, 4)}))
    # Instantaneous velocity fields, when the poses carry them.
    for earlier, later in zip(poses, poses[1:]):
        v0 = earlier.get("root", {}).get("velocity")
        v1 = later.get("root", {}).get("velocity")
        if v0 is None or v1 is None:
            continue
        dt = float(later["timestamp_sec"]) - float(earlier["timestamp_sec"])
        if dt <= 0:
            continue
        delta_v = _mag(_sub(_vec(v1), _vec(v0)))
        max_delta_v = max(max_delta_v, delta_v)
        accel = delta_v / dt
        max_accel = max(max_accel, accel)
        if delta_v > MAX_DELTA_V_PER_FRAME_MPS:
            violations.append(_violation(
                RULE_VELOCITY, "error",
                f"Instantaneous root velocity jumps by {delta_v:.2f} "
                f"m/s between t={earlier['timestamp_sec']}s and "
                f"t={later['timestamp_sec']}s (limit "
                f"{MAX_DELTA_V_PER_FRAME_MPS:.1f} m/s).",
                {"timestamp_sec": float(later["timestamp_sec"]),
                 "delta_v_mps": round(delta_v, 4),
                 "threshold_mps": MAX_DELTA_V_PER_FRAME_MPS}))
        if accel > accel_limit:
            violations.append(_violation(
                RULE_VELOCITY, "error",
                f"Instantaneous root acceleration {accel:.2f} m/s^2 "
                f"between t={earlier['timestamp_sec']}s and "
                f"t={later['timestamp_sec']}s exceeds the blueprint "
                f"limit {accel_limit:.1f} m/s^2.",
                {"timestamp_sec": float(later["timestamp_sec"]),
                 "accel_mps2": round(accel, 4),
                 "limit_mps2": accel_limit}))
    return violations, max_delta_v, max_accel


def _check_mechanical_rule(blueprint: dict):
    """Rule 3: prop angles inside declared joint limits."""
    violations = []
    kinematics = _kinematics_by_id(blueprint)
    if not kinematics:
        violations.append(_violation(
            RULE_MECHANICAL, "warning",
            "No object_kinematics declared in physics_constraints: "
            "joint limits cannot be checked for this shot.", {}))
        return violations
    for object_id, entry in sorted(kinematics.items()):
        if "min_limit" not in entry or "max_limit" not in entry:
            violations.append(_violation(
                RULE_MECHANICAL, "warning",
                f"Kinematics entry for {object_id} declares no "
                f"[min_limit, max_limit]; limits unchecked.",
                {"object_id": object_id}))
            continue
        track = _prop_angle_track(blueprint, object_id)
        if track is None:
            violations.append(_violation(
                RULE_MECHANICAL, "warning",
                f"No angle data for {object_id} (no initial_angle_deg "
                f"in metadata props); limits unchecked.",
                {"object_id": object_id}))
            continue
        lo, hi = float(entry["min_limit"]), float(entry["max_limit"])
        for timestamp, angle in track:
            if angle < lo or angle > hi:
                violations.append(_violation(
                    RULE_MECHANICAL, "error",
                    f"{object_id} angle {angle:.2f} deg at "
                    f"t={timestamp}s is outside its joint limits "
                    f"[{lo:.1f}, {hi:.1f}] deg.",
                    {"object_id": object_id,
                     "timestamp_sec": timestamp,
                     "angle_deg": angle,
                     "min_limit_deg": lo,
                     "max_limit_deg": hi}))
    return violations

def _summarize(shot_id, rule_violations):
    violations = [v for rule in ALL_RULES for v in rule_violations[rule]]
    errors = sum(1 for v in violations if v["severity"] == "error")
    warnings = sum(1 for v in violations if v["severity"] == "warning")
    rules = {
        rule: {"passed": not any(
            v["severity"] == "error" for v in rule_violations[rule]),
                 "violations": rule_violations[rule]}
        for rule in ALL_RULES
    }
    return {
        "shot_id": shot_id,
        "passed": errors == 0,
        "errors": errors,
        "warnings": warnings,
        "rules": rules,
        "violations": violations,
    }


def audit_blueprint(blueprint: dict) -> dict:
    """Audit one blueprint dict; returns the structured result."""
    if not isinstance(blueprint, dict):
        raise ValueError("blueprint must be a JSON object")
    metadata = blueprint.get("metadata")
    if not isinstance(metadata, dict) or "shot_id" not in metadata:
        raise ValueError("blueprint: metadata.shot_id is required")
    contact_violations, max_distance, checked = _check_contact_rule(
        blueprint)
    velocity_violations, max_delta_v, max_accel = _check_velocity_rule(
        blueprint)
    mechanical_violations = _check_mechanical_rule(blueprint)
    result = _summarize(metadata["shot_id"], {
        RULE_CONTACT: contact_violations,
        RULE_VELOCITY: velocity_violations,
        RULE_MECHANICAL: mechanical_violations,
    })
    result["metrics"] = {
        "checked_prop_contacts": checked,
        "max_contact_distance_m": (
            round(max_distance, 4) if max_distance is not None else None),
        "max_delta_v_per_frame_mps": round(max_delta_v, 4),
        "max_implied_accel_mps2": round(max_accel, 4),
        "max_linear_accel_limit_mps2": _max_linear_accel(blueprint),
        "contact_tolerance_m": CONTACT_TOLERANCE_M,
        "max_delta_v_per_frame_limit_mps": MAX_DELTA_V_PER_FRAME_MPS,
    }
    return result


def audit_file(path: str | Path) -> dict:
    """Audit a ``*.blueprint.json`` file; returns the structured result."""
    with open(path, "r", encoding="utf-8") as fh:
        blueprint = json.load(fh)
    return audit_blueprint(blueprint)


def _end_pose(blueprint: dict) -> dict:
    return _sorted_poses(blueprint)[-1]


def _start_pose(blueprint: dict) -> dict:
    return _sorted_poses(blueprint)[0]


def _boundary_velocity(blueprint: dict, which: str) -> tuple:
    """Instantaneous root velocity at a shot boundary.

    Prefers the pose's own ``root.velocity`` field; falls back to the
    adjacent segment's finite-difference velocity when the field is
    absent (both are present in the real Shot 01-03 data).
    """
    poses = _sorted_poses(blueprint)
    pose = _end_pose(blueprint) if which == "end" else _start_pose(blueprint)
    velocity = pose.get("root", {}).get("velocity")
    if velocity is not None:
        return _vec(velocity)
    segments = _segment_velocities(poses)
    if not segments:
        return (0.0, 0.0, 0.0)
    return segments[-1]["velocity"] if which == "end" else segments[0]["velocity"]


def audit_transition(source: dict, target: dict) -> dict:
    """Audit a Shot N -> Shot N+1 boundary (continuous cut).

    Checks root-velocity continuity, root-position continuity (a
    jump is an infinite velocity) and per-prop angle continuity.
    """
    for name, blueprint in (("source", source), ("target", target)):
        if not isinstance(blueprint, dict):
            raise ValueError(f"{name} blueprint must be a JSON object")
    source_id = source["metadata"]["shot_id"]
    target_id = target["metadata"]["shot_id"]
    violations = []
    v_source = _boundary_velocity(source, "end")
    v_target = _boundary_velocity(target, "start")
    delta_v = _mag(_sub(v_target, v_source))
    if delta_v > MAX_DELTA_V_PER_FRAME_MPS:
        severity = "error"
    elif delta_v > HANDOFF_VELOCITY_WARNING_MPS:
        severity = "warning"
    else:
        severity = None
    if severity is not None:
        violations.append(_violation(
            RULE_VELOCITY, severity,
            f"Handoff {source_id} -> {target_id}: root velocity jumps "
            f"by {delta_v:.2f} m/s (warning above "
            f"{HANDOFF_VELOCITY_WARNING_MPS:.1f}, error above "
            f"{MAX_DELTA_V_PER_FRAME_MPS:.1f} m/s).",
            {"delta_v_mps": round(delta_v, 4),
             "source_velocity": [round(v, 4) for v in v_source],
             "target_velocity": [round(v, 4) for v in v_target]}))
    pos_source = _vec(_end_pose(source)["root"]["position"])
    pos_target = _vec(_start_pose(target)["root"]["position"])
    position_delta = _dist(pos_target, pos_source)
    if position_delta > HANDOFF_POSITION_TOLERANCE_M:
        violations.append(_violation(
            RULE_VELOCITY, "error",
            f"Handoff {source_id} -> {target_id}: root position jumps "
            f"by {position_delta:.3f} m (tolerance "
            f"{HANDOFF_POSITION_TOLERANCE_M:.2f} m): the character "
            f"teleports across the cut.",
            {"position_delta_m": round(position_delta, 4),
             "threshold_m": HANDOFF_POSITION_TOLERANCE_M,
             "source_position": [round(v, 4) for v in pos_source],
             "target_position": [round(v, 4) for v in pos_target]}))
    angle_deltas = {}
    for object_id in sorted(set(_props_by_id(source))
                            & set(_props_by_id(target))):
        source_track = _prop_angle_track(source, object_id)
        target_track = _prop_angle_track(target, object_id)
        if source_track is None or target_track is None:
            continue
        delta = target_track[0][1] - source_track[-1][1]
        angle_deltas[object_id] = round(delta, 4)
        if abs(delta) > HANDOFF_ANGLE_TOLERANCE_DEG:
            violations.append(_violation(
                RULE_MECHANICAL, "error",
                f"Handoff {source_id} -> {target_id}: {object_id} "
                f"angle jumps by {delta:.2f} deg "
                f"({source_track[-1][1]:.2f} -> {target_track[0][1]:.2f}; "
                f"tolerance {HANDOFF_ANGLE_TOLERANCE_DEG:.1f} deg).",
                {"object_id": object_id,
                 "delta_deg": round(delta, 4),
                 "source_angle_deg": source_track[-1][1],
                 "target_angle_deg": target_track[0][1]}))
    errors = sum(1 for v in violations if v["severity"] == "error")
    warnings = sum(1 for v in violations if v["severity"] == "warning")
    return {
        "source_shot_id": source_id,
        "target_shot_id": target_id,
        "passed": errors == 0,
        "errors": errors,
        "warnings": warnings,
        "violations": violations,
        "delta_v_mps": round(delta_v, 4),
        "position_delta_m": round(position_delta, 4),
        "prop_angle_deltas_deg": angle_deltas,
    }


def audit_sequence(blueprints: list) -> dict:
    """Audit shots in order plus every consecutive transition."""
    if len(blueprints) < 1:
        raise ValueError("audit_sequence needs at least one blueprint")
    shots = [audit_blueprint(b) for b in blueprints]
    transitions = [audit_transition(a, b)
                   for a, b in zip(blueprints, blueprints[1:])]
    errors = sum(s["errors"] for s in shots) + sum(
        t["errors"] for t in transitions)
    warnings = sum(s["warnings"] for s in shots) + sum(
        t["warnings"] for t in transitions)
    return {
        "passed": errors == 0,
        "errors": errors,
        "warnings": warnings,
        "shots": shots,
        "transitions": transitions,
    }


def _print_human(result: dict) -> None:
    if "shots" in result:  # sequence result
        for shot in result["shots"]:
            _print_human(shot)
        for transition in result["transitions"]:
            status = "PASS" if transition["passed"] else "FAIL"
            print(f"HANDOFF {transition['source_shot_id']} -> "
                  f"{transition['target_shot_id']}: {status} "
                  f"({transition['errors']} errors, "
                  f"{transition['warnings']} warnings; "
                  f"delta_v={transition['delta_v_mps']} m/s, "
                  f"position_delta="
                  f"{transition['position_delta_m']} m)")
            for v in transition["violations"]:
                print(f"  {v['severity'].upper()} [{v['rule']}] "
                      f"{v['message']}")
        print(f"SEQUENCE: {'PASS' if result['passed'] else 'FAIL'} "
              f"({result['errors']} errors, {result['warnings']} warnings)")
        return
    status = "PASS" if result["passed"] else "FAIL"
    print(f"{result['shot_id']}: {status} "
          f"({result['errors']} errors, {result['warnings']} warnings)")
    for rule in ALL_RULES:
        rule_result = result["rules"][rule]
        print(f"  [{'PASS' if rule_result['passed'] else 'FAIL'}] {rule}: "
              f"{len(rule_result['violations'])} violation(s)")
        for v in rule_result["violations"]:
            print(f"    {v['severity'].upper()}: {v['message']}")
    metrics = result.get("metrics", {})
    if metrics:
        print(f"  metrics: max_contact_distance="
              f"{metrics.get('max_contact_distance_m')} m, "
              f"max_delta_v_per_frame="
              f"{metrics.get('max_delta_v_per_frame_mps')} m/s, "
              f"max_implied_accel="
              f"{metrics.get('max_implied_accel_mps2')} m/s^2")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pre-render physics audit for Motion Blueprints.")
    parser.add_argument("blueprints", nargs="+",
                        help="one or more *.blueprint.json files, in "
                             "shot order (several files audit the "
                             "sequence incl. handoffs)")
    parser.add_argument("--json", action="store_true",
                        help="print only the structured JSON result")
    args = parser.parse_args(argv)
    try:
        blueprints = []
        for path in args.blueprints:
            with open(path, "r", encoding="utf-8") as fh:
                blueprints.append(json.load(fh))
        result = (audit_blueprint(blueprints[0]) if len(blueprints) == 1
                  else audit_sequence(blueprints))
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        _print_human(result)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
