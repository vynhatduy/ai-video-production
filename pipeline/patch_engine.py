#!/usr/bin/env python3
"""Semantic Patch Engine & Safety Loop for Sequence State (v1.9.0-alpha.1).

Applies structured Domain Patch Operations to ``sequence-state.json`` and
runs the Safety Loop:
    Patch -> Handoff Propagation -> Audio Re-sync -> Physics Audit
with optional ``strict`` rollback on physics violations.
"""
from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STATE_MANAGER_PATH = REPO / "pipeline" / "state_manager.py"
TRANSFORMER_PATH = REPO / "continuity-engine" / "handoff_transformer.py"
AUDITOR_PATH = REPO / "motion-blueprint" / "validation" / "physics_auditor.py"
PACK_MANAGER_PATH = REPO / "prompt-library" / "pack_manager.py"


class PatchError(ValueError):
    """Raised when a patch operation is malformed or references missing items."""


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _find_shot(state: dict, shot_id: str) -> tuple[int, dict]:
    for idx, shot in enumerate(state["tracks"]["shots"]):
        if shot["shot_id"] == shot_id:
            return idx, shot
    raise PatchError(f"Shot not found in sequence state: {shot_id!r}")


def _recompute_timeline(state: dict) -> None:
    fps = float(state["fps"])
    cur_frame = 0
    cur_sec = 0.0
    for shot in state["tracks"]["shots"]:
        dur = float(shot["blueprint"]["metadata"]["duration_sec"])
        frames = round(dur * fps)
        shot["start_frame"] = cur_frame
        shot["end_frame"] = cur_frame + frames
        shot["start_sec"] = round(cur_sec, 4)
        shot["end_sec"] = round(cur_sec + dur, 4)
        cur_frame += frames
        cur_sec += dur
    state["total_frames"] = cur_frame
    state["total_duration_sec"] = round(cur_sec, 4)


def _op_update_event_duration(state: dict, op: dict) -> int:
    shot_idx, shot = _find_shot(state, op["shot_id"])
    bp = shot["blueprint"]
    motion_id = op["motion_id"]
    events = bp.get("motion_timeline", [])
    target_idx = next(
        (i for i, e in enumerate(events) if e["motion_id"] == motion_id), None
    )
    if target_idx is None:
        raise PatchError(
            f"motion_id {motion_id!r} not found in shot {op['shot_id']!r}"
        )
    ev = events[target_idx]
    old_start = float(ev["start_time_sec"])
    old_end = float(ev["end_time_sec"])
    old_dur = old_end - old_start

    if "new_duration_sec" in op:
        new_dur = float(op["new_duration_sec"])
        delta = new_dur - old_dur
    elif "delta_sec" in op:
        delta = float(op["delta_sec"])
        new_dur = old_dur + delta
    else:
        raise PatchError(
            "update_event_duration requires 'new_duration_sec' or 'delta_sec'"
        )
    if new_dur <= 0:
        raise PatchError(f"Event duration must be > 0, got {new_dur}")

    ev["end_time_sec"] = round(old_start + new_dur, 4)
    for later_ev in events[target_idx + 1:]:
        later_ev["start_time_sec"] = round(float(later_ev["start_time_sec"]) + delta, 4)
        later_ev["end_time_sec"] = round(float(later_ev["end_time_sec"]) + delta, 4)

    for pose in bp.get("pose_timeline", []):
        ts = float(pose["timestamp_sec"])
        if ts >= old_end - 1e-9:
            pose["timestamp_sec"] = round(ts + delta, 4)

    bp["metadata"]["duration_sec"] = round(
        float(bp["metadata"]["duration_sec"]) + delta, 4
    )
    return shot_idx


def _op_update_pose_target(state: dict, op: dict) -> int:
    shot_idx, shot = _find_shot(state, op["shot_id"])
    bp = shot["blueprint"]
    pose_id = op.get("pose_id")
    poses = bp.get("pose_timeline", [])
    if not poses:
        raise PatchError(f"Shot {op['shot_id']!r} has empty pose_timeline")
    if pose_id is None or pose_id == "end":
        pose = poses[-1]
    else:
        pose = next((p for p in poses if p["pose_id"] == pose_id), None)
        if pose is None:
            raise PatchError(
                f"pose_id {pose_id!r} not found in shot {op['shot_id']!r}"
            )
    if "position" in op and op["position"] is not None:
        pos = op["position"]
        for axis in ("x", "y", "z"):
            if axis in pos:
                pose["root"]["position"][axis] = float(pos[axis])
    if "yaw" in op and op["yaw"] is not None:
        pose["root"]["orientation"]["yaw"] = float(op["yaw"])
    return shot_idx


def _op_update_prop_kinematics(state: dict, op: dict) -> int:
    shot_idx, shot = _find_shot(state, op["shot_id"])
    bp = shot["blueprint"]
    obj_id = op["object_id"]
    props = bp["metadata"]["environment_state"].get("props", [])
    prop = next((p for p in props if p["object_id"] == obj_id), None)
    if prop is None:
        raise PatchError(
            f"Prop {obj_id!r} not found in shot {op['shot_id']!r}"
        )
    if "final_angle_deg" in op:
        prop["final_angle_deg"] = float(op["final_angle_deg"])
    if "initial_angle_deg" in op:
        prop["initial_angle_deg"] = float(op["initial_angle_deg"])
    if "position" in op and op["position"] is not None:
        for axis in ("x", "y", "z"):
            if axis in op["position"]:
                prop["position"][axis] = float(op["position"][axis])
    return shot_idx


def _op_apply_theme(state: dict, op: dict) -> None:
    pm = _load("pack_manager", PACK_MANAGER_PATH)
    try:
        pack = pm.load_pack(op["theme"])
    except (FileNotFoundError, ValueError) as exc:
        raise PatchError(f"Invalid theme {op.get('theme')!r}: {exc}") from exc
    state["active_theme"] = pack["theme"]
    state["global_locks"]["lighting_preset"] = pack["camera_and_lighting"][
        "lighting_preset"
    ]
    target_ids = op.get("shot_ids")
    if target_ids:
        for shot in state["tracks"]["shots"]:
            if shot["shot_id"] in target_ids:
                shot["theme_override"] = pack["theme"]


def _op_add_audio_cue(state: dict, op: dict) -> None:
    cue = copy.deepcopy(op.get("cue") or {})
    audio_id = cue.get("audio_id")
    if not audio_id:
        raise PatchError("add_audio_cue requires cue.audio_id")
    timeline = state["tracks"]["audio_timeline"]
    if any(c["audio_id"] == audio_id for c in timeline):
        raise PatchError(f"Duplicate audio_id: {audio_id!r}")
    start_sec = float(cue.get("start_sec", 0.0))
    end_sec = float(cue.get("end_sec", start_sec))
    max_dur = float(state["total_duration_sec"])
    if start_sec < 0 or end_sec < start_sec or end_sec > max_dur + 1e-4:
        raise PatchError(
            f"Audio cue {audio_id!r} [{start_sec}, {end_sec}] outside sequence [0, {max_dur}]"
        )
    timeline.append(cue)


def _op_move_audio_cue(state: dict, op: dict) -> None:
    audio_id = op.get("audio_id")
    cue = next(
        (c for c in state["tracks"]["audio_timeline"] if c["audio_id"] == audio_id),
        None,
    )
    if cue is None:
        raise PatchError(f"Audio cue not found: {audio_id!r}")
    start_sec = float(op.get("start_sec", cue["start_sec"]))
    end_sec = float(op.get("end_sec", cue["end_sec"]))
    max_dur = float(state["total_duration_sec"])
    if start_sec < 0 or end_sec < start_sec or end_sec > max_dur + 1e-4:
        raise PatchError(
            f"Audio cue {audio_id!r} [{start_sec}, {end_sec}] outside sequence [0, {max_dur}]"
        )
    cue["start_sec"] = round(start_sec, 4)
    cue["end_sec"] = round(end_sec, 4)
    if "offset_sec" in op:
        cue["offset_sec"] = float(op["offset_sec"])
    if "sync_to_event_id" in op:
        cue["sync_to_event_id"] = op["sync_to_event_id"]


def _op_remove_audio_cue(state: dict, op: dict) -> None:
    audio_id = op.get("audio_id")
    timeline = state["tracks"]["audio_timeline"]
    before = len(timeline)
    state["tracks"]["audio_timeline"] = [
        c for c in timeline if c["audio_id"] != audio_id
    ]
    if len(state["tracks"]["audio_timeline"]) == before:
        raise PatchError(f"Audio cue not found: {audio_id!r}")


def _apply_handoff_to_next_shot(bp_next: dict, handoff: dict, transformer) -> None:
    duration = float(bp_next["metadata"]["duration_sec"])
    fps = bp_next["metadata"]["fps"]
    skeleton = transformer.bootstrap_next_blueprint(handoff, duration, fps)
    new_start = copy.deepcopy(skeleton["pose_timeline"][0])
    old_pose_id = bp_next["pose_timeline"][0]["pose_id"]
    new_pose_id = new_start["pose_id"]
    bp_next["pose_timeline"][0] = new_start
    if old_pose_id != new_pose_id:
        for ev in bp_next.get("motion_timeline", []):
            if ev.get("start_pose_id") == old_pose_id:
                ev["start_pose_id"] = new_pose_id

    handoff_props = {
        p["object_id"]: p
        for p in handoff.get("environment_state_start", {}).get("props", [])
    }
    for prop in bp_next["metadata"]["environment_state"].get("props", []):
        hp = handoff_props.get(prop["object_id"])
        if hp:
            prop["initial_state"] = hp["initial_state"]
            if "initial_angle_deg" in hp:
                prop["initial_angle_deg"] = hp["initial_angle_deg"]
    bp_next["metadata"]["source_handoff_id"] = handoff["handoff_id"]


def apply_patches_with_safety_loop(
    state_dict: dict,
    ops: list[dict],
    strict: bool = False,
) -> tuple[dict, dict]:
    """Apply patch operations and run Safety Loop (Handoff -> Audio -> Audit).

    Returns ``(resulting_state, report)``. When ``strict=True`` and physics
    audit fails, rolls back to the original snapshot.
    """
    sm = _load("state_manager", STATE_MANAGER_PATH)
    transformer = _load("handoff_transformer", TRANSFORMER_PATH)
    auditor = _load("physics_auditor", AUDITOR_PATH)

    snapshot = copy.deepcopy(state_dict)
    old_hash = snapshot["audit_status"]["state_hash"]
    state = copy.deepcopy(state_dict)

    first_modified_shot_idx: int | None = None
    for op in ops:
        op_name = op.get("op")
        if op_name == "update_event_duration":
            idx = _op_update_event_duration(state, op)
            first_modified_shot_idx = (
                idx if first_modified_shot_idx is None else min(first_modified_shot_idx, idx)
            )
        elif op_name == "update_pose_target":
            idx = _op_update_pose_target(state, op)
            first_modified_shot_idx = (
                idx if first_modified_shot_idx is None else min(first_modified_shot_idx, idx)
            )
        elif op_name == "update_prop_kinematics":
            idx = _op_update_prop_kinematics(state, op)
            first_modified_shot_idx = (
                idx if first_modified_shot_idx is None else min(first_modified_shot_idx, idx)
            )
        elif op_name == "apply_theme":
            _op_apply_theme(state, op)
        elif op_name == "add_audio_cue":
            _op_add_audio_cue(state, op)
        elif op_name == "move_audio_cue":
            _op_move_audio_cue(state, op)
        elif op_name == "remove_audio_cue":
            _op_remove_audio_cue(state, op)
        else:
            raise PatchError(f"Unknown patch operation: {op_name!r}")

    # Step 3: Recompute sequence timeline
    _recompute_timeline(state)

    # Step 4: Propagate Handoff from first_modified_shot_idx to end
    shots = state["tracks"]["shots"]
    synced_handoffs: list[str] = []
    if first_modified_shot_idx is not None and len(shots) > 1:
        for i in range(first_modified_shot_idx, len(shots) - 1):
            src_bp = shots[i]["blueprint"]
            tgt_bp = shots[i + 1]["blueprint"]
            src_id = src_bp["metadata"]["shot_id"]
            tgt_id = tgt_bp["metadata"]["shot_id"]
            continuity = src_bp["metadata"].get("continuity_type", "continuous")
            handoff = transformer.extract_and_handoff(
                src_bp, tgt_id, continuity_type=continuity, gap_sec=0.0
            )
            _apply_handoff_to_next_shot(tgt_bp, handoff, transformer)
            synced_handoffs.append(f"{src_id}->{tgt_id}")
            if i < len(state["tracks"]["handoffs"]):
                state["tracks"]["handoffs"][i]["handoff_data"] = handoff
                state["tracks"]["handoffs"][i]["strict_match"] = (
                    handoff.get("start_pose") == tgt_bp["pose_timeline"][0]
                )

    # Step 5: Re-sync Audio cues bound to sync_to_event_id
    synced_audio_cues: list[str] = []
    shot_by_id = {s["shot_id"]: s for s in shots}
    for cue in state["tracks"]["audio_timeline"]:
        ev_id = cue.get("sync_to_event_id")
        if not ev_id:
            continue
        shot = shot_by_id.get(cue["shot_id"])
        if not shot:
            continue
        ev = next(
            (e for e in shot["blueprint"].get("motion_timeline", []) if e["motion_id"] == ev_id),
            None,
        )
        if ev is None:
            continue
        offset = float(cue.get("offset_sec", 0.0))
        new_start = round(float(shot["start_sec"]) + float(ev["start_time_sec"]) + offset, 4)
        new_end = round(float(shot["start_sec"]) + float(ev["end_time_sec"]) + offset, 4)
        if new_start != cue["start_sec"] or new_end != cue["end_sec"]:
            cue["start_sec"] = max(0.0, new_start)
            cue["end_sec"] = max(cue["start_sec"], new_end)
            synced_audio_cues.append(cue["audio_id"])

    # Step 6: Re-audit Physics across full sequence
    audit = auditor.audit_sequence([s["blueprint"] for s in shots])
    errors = int(audit.get("errors", 0))
    warnings = int(audit.get("warnings", 0))
    passed = bool(audit.get("passed", False))

    if strict and not passed:
        report = {
            "rolled_back": True,
            "ops_applied": len(ops),
            "synced_handoffs": synced_handoffs,
            "synced_audio_cues": synced_audio_cues,
            "audit_status": "FAIL",
            "audit_errors": errors,
            "audit_warnings": warnings,
            "state_hash": old_hash,
        }
        return snapshot, report

    state["audit_status"] = {
        "overall_status": "PASS" if passed else "FAIL",
        "errors": errors,
        "warnings": warnings,
        "state_hash": "0" * 64,
    }
    state["audit_status"]["state_hash"] = sm.compute_state_hash(state)
    sm.validate_sequence_state(state)

    report = {
        "rolled_back": False,
        "ops_applied": len(ops),
        "synced_handoffs": synced_handoffs,
        "synced_audio_cues": synced_audio_cues,
        "audit_status": state["audit_status"]["overall_status"],
        "audit_errors": errors,
        "audit_warnings": warnings,
        "state_hash": state["audit_status"]["state_hash"],
    }
    return state, report
