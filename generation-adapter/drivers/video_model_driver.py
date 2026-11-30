#!/usr/bin/env python3
"""Model Driver: render payload -> per-model video-generation requests.

Converts a normalized render payload (see
``generation-adapter/blueprint_compiler.py``) into the request shape
each video model needs:

- :func:`format_kling_request` -- Kling multi-keyframe request: one
  prompt segment per motion phase (``temporal_phase_prompts``), camera
  control parameters copied from
  ``global_scene_lock.camera_context``, and a negative prompt joined
  verbatim from ``physics_negative_constraints`` (no constraint is
  invented or dropped).
- :func:`format_wan_controlnet_request` -- Wan / ControlNet-Video
  request: one synthesized prompt plus a frame-by-frame conditioning
  array (root trajectory, prop angles, contact/grip state) covering
  every frame of the shot.

Frame-count convention (pinned -- do not change without updating the
tests in ``drivers/tests/test_video_model_driver.py``)::

    frame_count = round(duration_sec * fps)
    frame i covers timestamp t = i / fps, for i in 0..N-1.

So Shot 01 (1.8s @ 24fps) has 43 frames, Shot 02 (2.4s @ 24fps) has
58 frames and Shot 03 (2.0s @ 24fps) has 48 frames. The last frame
NEVER reaches ``duration_sec``: Shot 02 frame 57 is at t = 2.375s,
not 2.4s. A keyframe stamped exactly at ``duration_sec`` (e.g. the
final Shot 02 hand keyframe at t = 2.4s) is therefore never sampled
by any frame; frames hold the previous keyframe's values instead.

Kling segments carry inclusive 0-based frame indices, so a payload
phase boundary stamped ``round(t * fps)`` that equals ``frame_count``
(the end-of-shot boundary instant, e.g. Shot 02 end_frame 58) is
clamped to ``frame_count - 1`` (57) by ``_clamp_frame``. Middle
segments are unaffected: their shared boundary frames lie strictly
inside [0, frame_count-1]. The Wan request needs no clamp: it emits
``frame_count`` frames with indices ``range(frame_count)``.

Interpolation convention: LINEAR interpolation between keyframes of
``spatial_control_tracks.root_trajectory`` (position x/y/z and
orientation pitch/yaw/roll) and ``prop_angle_tracks`` (angle_deg).
No spline is used. Values outside the keyframed range are clamped to
the nearest keyframe. Contacts (``contact_tracks``) are states, not
continuous values, so a frame sees the latest contact keyframe with
``timestamp_sec <= frame timestamp`` (hold-last-keyframe semantics),
including its ``grip_strength`` when present.

Both formatters validate their input and raise ``ValueError`` naming
the missing/invalid key when the render payload lacks a required key.

Usage (generate the example request files)::

    python3 video_model_driver.py <render-payload.json>
        --kling <shot-00N.kling-request.json>
        --wan <shot-00N.wan-request.json>
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

REQUIRED_TOP_KEYS = (
    "global_scene_lock",
    "temporal_phase_prompts",
    "spatial_control_tracks",
    "physics_negative_constraints",
)
REQUIRED_LOCK_KEYS = (
    "shot_id",
    "character_id",
    "environment_id",
    "duration_sec",
    "fps",
    "camera_context",
)
REQUIRED_CAMERA_KEYS = ("shot_size", "angle", "movement", "lens_mm")
REQUIRED_PHASE_KEYS = (
    "motion_id",
    "action_name",
    "action_phase",
    "sequence_index",
    "start_time_sec",
    "end_time_sec",
    "prompt",
)


def _fail(message: str) -> None:
    raise ValueError(message)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require_keys(mapping: dict, keys, where: str) -> None:
    if not isinstance(mapping, dict):
        _fail(f"render_payload: expected an object at {where}, "
              f"got {type(mapping).__name__}")
    for key in keys:
        if key not in mapping:
            _fail(f"render_payload missing required key: {where}.{key}")


def _require_number(mapping: dict, key: str, where: str) -> float:
    value = mapping.get(key)
    if not _is_number(value):
        _fail(f"render_payload: {where}.{key} must be a number, "
              f"got {value!r}")
    return value


def _frame_count(duration_sec: float, fps: float) -> int:
    """frame_count = round(duration_sec * fps) (see module docstring)."""
    return round(duration_sec * fps)


def _clamp_frame(frame: int, frame_count: int) -> int:
    """Clamp a frame index to the valid 0-based range [0, frame_count-1].

    Render payloads stamp phase boundaries with ``round(t * fps)``;
    the last phase therefore ends at ``frame_count`` (the end-of-shot
    boundary instant, e.g. Shot 02: 58), which is NOT a real frame.
    Kling segments carry inclusive 0-based frame indices, so that
    boundary marker must be clamped to ``frame_count - 1`` (57).
    Middle segments are unaffected: their end frames are shared
    boundary frames strictly inside the range and pass through
    unchanged. Values already inside the range are untouched.
    """
    return max(0, min(int(frame), frame_count - 1))


def _validate_payload(render_payload: dict) -> dict:
    """Validate the render payload; return its global_scene_lock."""
    if not isinstance(render_payload, dict):
        _fail("render_payload must be a JSON object (dict), "
              f"got {type(render_payload).__name__}")
    _require_keys(render_payload, REQUIRED_TOP_KEYS, "render_payload")

    lock = render_payload["global_scene_lock"]
    _require_keys(lock, REQUIRED_LOCK_KEYS, "global_scene_lock")
    duration = _require_number(lock, "duration_sec", "global_scene_lock")
    fps = _require_number(lock, "fps", "global_scene_lock")
    if duration <= 0:
        _fail("render_payload: global_scene_lock.duration_sec must be > 0, "
              f"got {duration}")
    if fps <= 0:
        _fail("render_payload: global_scene_lock.fps must be > 0, "
              f"got {fps}")
    camera = lock["camera_context"]
    _require_keys(camera, REQUIRED_CAMERA_KEYS,
                  "global_scene_lock.camera_context")
    _require_number(camera, "lens_mm",
                    "global_scene_lock.camera_context")

    phases = render_payload["temporal_phase_prompts"]
    if not isinstance(phases, list) or not phases:
        _fail("render_payload: temporal_phase_prompts must be a "
              "non-empty list")
    for index, phase in enumerate(phases):
        where = f"temporal_phase_prompts[{index}]"
        _require_keys(phase, REQUIRED_PHASE_KEYS, where)
        _require_number(phase, "start_time_sec", where)
        _require_number(phase, "end_time_sec", where)
        if not isinstance(phase["prompt"], str) or not phase["prompt"].strip():
            _fail(f"render_payload: {where}.prompt must be a non-empty "
                  "string")

    tracks = render_payload["spatial_control_tracks"]
    if not isinstance(tracks, dict):
        _fail("render_payload: spatial_control_tracks must be an object")
    _require_keys(tracks, ("root_trajectory", "prop_angle_tracks",
                           "contact_tracks"), "spatial_control_tracks")
    root = tracks["root_trajectory"]
    if not isinstance(root, list) or not root:
        _fail("render_payload: spatial_control_tracks.root_trajectory "
              "must be a non-empty list")
    for index, point in enumerate(root):
        where = f"spatial_control_tracks.root_trajectory[{index}]"
        _require_keys(point, ("timestamp_sec", "position"), where)
        _require_number(point, "timestamp_sec", where)
        position = point["position"]
        _require_keys(position, ("x", "y", "z"), where + ".position")
        for axis in ("x", "y", "z"):
            _require_number(position, axis, where + ".position")
        if "orientation" in point and point["orientation"] is not None:
            _require_keys(point["orientation"], ("pitch", "yaw", "roll"),
                          where + ".orientation")

    prop_tracks = tracks["prop_angle_tracks"]
    if not isinstance(prop_tracks, dict):
        _fail("render_payload: spatial_control_tracks.prop_angle_tracks "
              "must be an object")
    for object_id, track in prop_tracks.items():
        where = (f"spatial_control_tracks.prop_angle_tracks"
                 f"[{object_id!r}]")
        if not isinstance(track, list) or not track:
            _fail(f"render_payload: {where} must be a non-empty list")
        for index, keyframe in enumerate(track):
            _require_keys(keyframe, ("timestamp_sec", "angle_deg"),
                          f"{where}[{index}]")
            _require_number(keyframe, "timestamp_sec",
                            f"{where}[{index}]")
            _require_number(keyframe, "angle_deg", f"{where}[{index}]")

    contact_tracks = tracks["contact_tracks"]
    if not isinstance(contact_tracks, dict):
        _fail("render_payload: spatial_control_tracks.contact_tracks "
              "must be an object")
    for contact_id, track in contact_tracks.items():
        where = (f"spatial_control_tracks.contact_tracks"
                 f"[{contact_id!r}]")
        if not isinstance(track, list):
            _fail(f"render_payload: {where} must be a list")
        for index, keyframe in enumerate(track):
            _require_keys(keyframe, ("timestamp_sec", "body_part",
                                     "target_object_id", "contact_type",
                                     "active"), f"{where}[{index}]")
            _require_number(keyframe, "timestamp_sec",
                            f"{where}[{index}]")

    constraints = render_payload["physics_negative_constraints"]
    if not isinstance(constraints, list):
        _fail("render_payload: physics_negative_constraints must be a list")
    for index, item in enumerate(constraints):
        where = f"physics_negative_constraints[{index}]"
        _require_keys(item, ("constraint",), where)
        if not isinstance(item["constraint"], str) \
                or not item["constraint"].strip():
            _fail(f"render_payload: {where}.constraint must be a "
                  "non-empty string")
    return lock


def _negative_prompt(render_payload: dict) -> str:
    """Join every physics constraint verbatim; invent nothing."""
    return " ".join(
        item["constraint"]
        for item in render_payload["physics_negative_constraints"]
    )


def _scene_sentence(lock: dict) -> str:
    """One scene-lock sentence, derived only from the payload."""
    sentence = (
        f"Character {lock['character_id']} "
        f"(asset {lock.get('asset_version', 'unknown')}) "
        f"in {lock['environment_id']}"
    )
    if lock.get("lighting_preset"):
        sentence += f", lighting {lock['lighting_preset']}"
    if lock.get("time_of_day"):
        sentence += f", {lock['time_of_day']}"
    return sentence + "."


def _lerp(start: float, end: float, alpha: float) -> float:
    return start + alpha * (end - start)


def _round6(value: float) -> float:
    return round(float(value), 6)


def _sorted_keyframes(track: list) -> list:
    return sorted(track, key=lambda kf: kf["timestamp_sec"])


def _bracket(track: list, timestamp: float):
    """Keyframes bracketing `timestamp` (clamped at the ends).

    Returns (earlier, later, alpha) with alpha in [0, 1]; when the
    timestamp is outside the track, both ends are the same keyframe
    and alpha is 0.
    """
    keyframes = _sorted_keyframes(track)
    if timestamp <= keyframes[0]["timestamp_sec"]:
        return keyframes[0], keyframes[0], 0.0
    if timestamp >= keyframes[-1]["timestamp_sec"]:
        return keyframes[-1], keyframes[-1], 0.0
    for earlier, later in zip(keyframes, keyframes[1:]):
        if earlier["timestamp_sec"] <= timestamp <= later["timestamp_sec"]:
            span = later["timestamp_sec"] - earlier["timestamp_sec"]
            alpha = 0.0 if span == 0 else (
                (timestamp - earlier["timestamp_sec"]) / span
            )
            return earlier, later, alpha
    return keyframes[-1], keyframes[-1], 0.0  # pragma: no cover


def _interp_scalar(track: list, timestamp: float, key: str) -> float:
    earlier, later, alpha = _bracket(track, timestamp)
    return _round6(_lerp(earlier[key], later[key], alpha))


def _interp_position(track: list, timestamp: float) -> dict:
    earlier, later, alpha = _bracket(track, timestamp)
    return {
        axis: _round6(_lerp(earlier["position"][axis],
                            later["position"][axis], alpha))
        for axis in ("x", "y", "z")
    }


def _interp_orientation(track: list, timestamp: float) -> dict | None:
    earlier, later, alpha = _bracket(track, timestamp)
    start = earlier.get("orientation")
    end = later.get("orientation")
    if start is None and end is None:
        return None
    if start is None:
        return dict(end)
    if end is None:
        return dict(start)
    return {
        axis: _round6(_lerp(start[axis], end[axis], alpha))
        for axis in ("pitch", "yaw", "roll")
    }


def _contacts_at_time(contact_tracks: dict, timestamp: float) -> list:
    """Latest contact keyframe at or before `timestamp`, per contact.

    Hold-last-keyframe semantics: a contact that has not started yet
    (no keyframe at or before the frame timestamp) is absent.
    """
    contacts = []
    for contact_id in sorted(contact_tracks):
        track = _sorted_keyframes(contact_tracks[contact_id])
        current = None
        for keyframe in track:
            if keyframe["timestamp_sec"] <= timestamp:
                current = keyframe
            else:
                break
        if current is None:
            continue
        entry = {
            "contact_id": contact_id,
            "body_part": current["body_part"],
            "target_object_id": current["target_object_id"],
            "contact_type": current["contact_type"],
            "contact_point": copy.deepcopy(current["contact_point"])
            if "contact_point" in current else None,
            "active": current["active"],
        }
        if current.get("grip_strength") is not None:
            entry["grip_strength"] = current["grip_strength"]
        contacts.append(entry)
    return contacts


def format_kling_request(render_payload: dict) -> dict:
    """Build a Kling multi-keyframe request from a render payload.

    One segment per motion phase (``temporal_phase_prompts``), each
    carrying its timestamp range, prompt verbatim, and frame range
    clamped to the valid 0-based indices [0, frame_count-1] (see
    ``_clamp_frame``; only the last segment's end_frame changes).
    ``camera_control`` copies ``global_scene_lock.camera_context``
    (shot_size / angle / movement / lens_mm). ``negative_prompt`` is
    the payload's ``physics_negative_constraints`` joined with spaces
    -- no constraint is added or invented.
    """
    lock = _validate_payload(render_payload)
    duration = lock["duration_sec"]
    fps = lock["fps"]
    total_frames = _frame_count(duration, fps)
    segments = [
        {
            "sequence_index": phase["sequence_index"],
            "motion_id": phase["motion_id"],
            "action_name": phase["action_name"],
            "action_phase": phase["action_phase"],
            "start_time_sec": phase["start_time_sec"],
            "end_time_sec": phase["end_time_sec"],
            "start_frame": _clamp_frame(phase["start_frame"],
                                       total_frames),
            "end_frame": _clamp_frame(phase["end_frame"], total_frames),
            "prompt": phase["prompt"],
        }
        for phase in render_payload["temporal_phase_prompts"]
    ]
    return {
        "model": "kling",
        "shot_id": lock["shot_id"],
        "duration_sec": duration,
        "fps": fps,
        "frame_count": total_frames,
        "scene_prompt": _scene_sentence(lock),
        "camera_control": {
            key: lock["camera_context"][key]
            for key in REQUIRED_CAMERA_KEYS
        },
        "segments": segments,
        "negative_prompt": _negative_prompt(render_payload),
        "global_scene_lock": copy.deepcopy(lock),
    }


def format_wan_controlnet_request(render_payload: dict) -> dict:
    """Build a Wan / ControlNet-Video request from a render payload.

    ``prompt`` synthesizes the scene lock sentence plus every phase
    prompt, in order. ``frames`` holds one conditioning entry per
    frame (``frame_count = round(duration_sec * fps)``; frame i is at
    ``t = i / fps`` and the last frame never reaches ``duration_sec``).
    Each frame carries the linearly interpolated root position and
    orientation, the linearly interpolated prop angles, and the
    contact/grip state held from the latest contact keyframe.
    """
    lock = _validate_payload(render_payload)
    duration = lock["duration_sec"]
    fps = lock["fps"]
    count = _frame_count(duration, fps)
    tracks = render_payload["spatial_control_tracks"]
    prompt = _scene_sentence(lock) + " " + " ".join(
        phase["prompt"]
        for phase in render_payload["temporal_phase_prompts"]
    )
    frames = []
    for i in range(count):
        timestamp = i / fps
        root = {"position": _interp_position(
            tracks["root_trajectory"], timestamp)}
        orientation = _interp_orientation(
            tracks["root_trajectory"], timestamp)
        if orientation is not None:
            root["orientation"] = orientation
        frames.append({
            "frame_index": i,
            "timestamp_sec": _round6(timestamp),
            "root": root,
            "prop_angles_deg": {
                object_id: _interp_scalar(track, timestamp, "angle_deg")
                for object_id, track
                in tracks["prop_angle_tracks"].items()
            },
            "contacts": _contacts_at_time(
                tracks["contact_tracks"], timestamp),
        })
    return {
        "model": "wan-controlnet",
        "shot_id": lock["shot_id"],
        "duration_sec": duration,
        "fps": fps,
        "frame_count": count,
        "prompt": prompt,
        "negative_prompt": _negative_prompt(render_payload),
        "global_scene_lock": copy.deepcopy(lock),
        "frames": frames,
    }


def _write_request(path: str, request: dict) -> None:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(request, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Format a render payload into Kling / Wan requests.")
    parser.add_argument("payload", help="input *.render-payload.json")
    parser.add_argument("--kling", default=None,
                        help="output *.kling-request.json")
    parser.add_argument("--wan", default=None,
                        help="output *.wan-request.json")
    args = parser.parse_args(argv)
    if not args.kling and not args.wan:
        parser.error("at least one of --kling / --wan is required")
    try:
        with open(args.payload, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        if args.kling:
            _write_request(args.kling, format_kling_request(payload))
            print(f"Wrote Kling request: {args.kling}")
        if args.wan:
            _write_request(args.wan, format_wan_controlnet_request(payload))
            print(f"Wrote Wan request: {args.wan}")
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
