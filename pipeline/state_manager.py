#!/usr/bin/env python3
"""Sequence State Manager: unified single source of truth (sequence-state.json).

Packages a ``sequence-manifest.json`` and its linked ``*.blueprint.json``
files into a schema-validated ``sequence-state.json`` (including
``tracks.audio_timeline``), and syncs edited state back to blueprints,
manifests, and render payloads.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

import jsonschema

REPO = Path(__file__).resolve().parent.parent


def _to_portable_path(path: Path | str, base_dir: Path | None = None) -> str:
    """Return a relative path (from REPO if inside repo, else from base_dir)."""
    p = Path(os.path.abspath(path))
    if p.is_relative_to(REPO):
        return p.relative_to(REPO).as_posix()
    if base_dir is not None:
        return Path(os.path.relpath(p, Path(os.path.abspath(base_dir)))).as_posix()
    return Path(os.path.relpath(p, REPO)).as_posix()


def _resolve_portable_path(raw: str | Path, base_dir: Path | None = None) -> Path:
    """Resolve a relative or absolute path via base_dir or REPO."""
    p = Path(raw)
    if p.is_absolute():
        return p
    if base_dir is not None:
        cand = Path(os.path.abspath(Path(base_dir) / p))
        if cand.exists():
            return cand
    repo_cand = Path(os.path.abspath(REPO / p))
    if repo_cand.exists():
        return repo_cand
    if base_dir is not None:
        return Path(os.path.abspath(Path(base_dir) / p))
    return repo_cand
DEFAULT_SCHEMA_PATH = REPO / "pipeline" / "schemas" / "sequence-state.schema.json"
ORCHESTRATOR_PATH = REPO / "pipeline" / "orchestrate_sequence.py"
DEFAULT_AUDIO_MIX_SETTINGS = {
    "enable_auto_ducking": True,
    "ducking_attenuation_db": -12.0,
    "ducking_attack_sec": 0.2,
    "ducking_release_sec": 0.5,
}


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def _load_schema(schema_path: str | Path | None = None) -> dict:
    path = Path(schema_path) if schema_path else DEFAULT_SCHEMA_PATH
    if not path.is_file():
        raise FileNotFoundError(f"Sequence state schema not found: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_sequence_state(
    state_dict: dict, schema_path: str | Path | None = None
) -> dict:
    """Validate a sequence state dict against sequence-state.schema.json."""
    if not isinstance(state_dict, dict):
        raise ValueError("sequence state must be a JSON object")
    schema = _load_schema(schema_path)
    try:
        jsonschema.validate(instance=state_dict, schema=schema)
    except jsonschema.ValidationError as exc:
        loc = ".".join(str(p) for p in exc.absolute_path) or "<root>"
        raise ValueError(f"Invalid sequence state at {loc}: {exc.message}") from exc
    return state_dict


def compute_state_hash(state_dict: dict) -> str:
    """Compute a deterministic SHA-256 hash of the sequence state content."""
    canonical = {
        "schema_version": state_dict.get("schema_version"),
        "sequence_id": state_dict.get("sequence_id"),
        "fps": state_dict.get("fps"),
        "total_frames": state_dict.get("total_frames"),
        "total_duration_sec": state_dict.get("total_duration_sec"),
        "active_theme": state_dict.get("active_theme"),
        "global_locks": state_dict.get("global_locks"),
        "tracks": state_dict.get("tracks"),
    }
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def apply_jl_cut_to_cue(cue: dict, total_duration_sec: float) -> dict:
    """Apply J-Cut lead and L-Cut trail to an audio cue, clamped to [0, total_duration_sec]."""
    out = copy.deepcopy(cue)
    j_lead = max(0.0, float(out.get("j_cut_lead_sec") or 0.0))
    l_trail = max(0.0, float(out.get("l_cut_trail_sec") or 0.0))
    start = max(0.0, float(out.get("start_sec", 0.0)) - j_lead)
    end = min(float(total_duration_sec), float(out.get("end_sec", 0.0)) + l_trail)
    out["start_sec"] = round(start, 4)
    out["end_sec"] = round(max(start, end), 4)
    return out


def _default_audio_cues_for_shot(
    shot_id: str, shot_start_sec: float, blueprint: dict, start_index: int
) -> list[dict]:
    """Generate suggested foley cues for motion events with active contacts."""
    poses = {p["pose_id"]: p for p in blueprint.get("pose_timeline", [])}
    cues: list[dict] = []
    idx = start_index
    for event in blueprint.get("motion_timeline", []):
        end_pose = poses.get(event.get("end_pose_id"), {})
        active_contacts = [
            c for c in end_pose.get("contacts", []) if c.get("active")
        ]
        if not active_contacts:
            continue
        idx += 1
        targets = ", ".join(
            f"{c['body_part']}->{c['target_object_id']}"
            for c in active_contacts
        )
        start_sec = round(shot_start_sec + float(event["start_time_sec"]), 4)
        end_sec = round(shot_start_sec + float(event["end_time_sec"]), 4)
        cues.append({
            "audio_id": f"AUD_{idx:03d}",
            "track_type": "foley",
            "shot_id": shot_id,
            "sync_to_event_id": event["motion_id"],
            "offset_sec": 0.0,
            "start_sec": start_sec,
            "end_sec": max(start_sec, end_sec),
            "cue_prompt": f"Foley for {event['action_name']} ({targets})",
            "tts_text": None,
            "volume_db": -6.0,
            "asset_path": None,
        })
    return cues


def build_sequence_state(
    sequence_manifest_path: str | Path,
    output_state_path: str | Path | None = None,
) -> dict:
    """Build a schema-valid sequence-state.json from sequence-manifest.json."""
    manifest_path = Path(sequence_manifest_path)
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Sequence manifest not found: {manifest_path}")
    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)

    shots_meta = manifest.get("shots", [])
    if not shots_meta:
        raise ValueError("Sequence manifest has no shots")

    tracks_shots: list[dict] = []
    audio_timeline: list[dict] = []
    cur_frame = 0
    cur_sec = 0.0
    first_bp: dict | None = None
    lighting_preset: str | None = None

    base_dir = Path(manifest_path).resolve().parent
    for shot_entry in shots_meta:
        bp_path = _resolve_portable_path(shot_entry["blueprint_path"], base_dir)
        if not bp_path.is_file():
            raise FileNotFoundError(f"Blueprint not found: {bp_path}")
        with open(bp_path, "r", encoding="utf-8") as fh:
            bp = json.load(fh)
        if first_bp is None:
            first_bp = bp

        if lighting_preset is None:
            payload_path_str = shot_entry.get("render_payload_path")
            if payload_path_str:
                resolved_payload = _resolve_portable_path(payload_path_str, base_dir)
                if resolved_payload.is_file():
                    with open(resolved_payload, "r", encoding="utf-8") as pfh:
                        payload = json.load(pfh)
                    lighting_preset = payload.get("global_scene_lock", {}).get(
                        "lighting_preset"
                    )
            if lighting_preset is None:
                lighting_preset = bp["metadata"]["environment_state"].get(
                    "lighting_preset"
                )

        duration = float(shot_entry["duration_sec"])
        frame_count = int(shot_entry["frame_count"])
        start_sec = round(cur_sec, 4)
        end_sec = round(cur_sec + duration, 4)
        start_frame = cur_frame
        end_frame = cur_frame + frame_count

        tracks_shots.append({
            "shot_id": shot_entry["shot_id"],
            "order": int(shot_entry["order"]),
            "start_frame": start_frame,
            "end_frame": end_frame,
            "start_sec": start_sec,
            "end_sec": end_sec,
            "track_level": str(shot_entry.get("track_level") or "V1"),
            "transition": copy.deepcopy(shot_entry.get("transition")) or {"type": "cut", "duration_sec": 0.0},
            "blueprint_ref": _to_portable_path(bp_path, base_dir),
            "blueprint": bp,
        })

        shot_cues = _default_audio_cues_for_shot(
            shot_entry["shot_id"], start_sec, bp, len(audio_timeline)
        )
        audio_timeline.extend(shot_cues)
        cur_frame = end_frame
        cur_sec = end_sec

    # v2.6.0: parallel B-Roll shots on Track V2 aligned to Master shot timing
    master_by_id = {s["shot_id"]: s for s in tracks_shots}
    for b_entry in manifest.get("b_roll_shots") or []:
        master = master_by_id.get(b_entry.get("master_shot_id"))
        if master is None:
            continue
        b_bp_path = _resolve_portable_path(b_entry["blueprint_path"], base_dir)
        if not b_bp_path.is_file():
            raise FileNotFoundError(f"B-Roll blueprint not found: {b_bp_path}")
        with open(b_bp_path, "r", encoding="utf-8") as fh:
            b_bp = json.load(fh)
        tracks_shots.append({
            "shot_id": b_entry["shot_id"],
            "order": master["order"],
            "start_frame": master["start_frame"],
            "end_frame": master["end_frame"],
            "start_sec": master["start_sec"],
            "end_sec": master["end_sec"],
            "track_level": "V2",
            "master_shot_id": master["shot_id"],
            "blueprint_ref": _to_portable_path(b_bp_path, base_dir),
            "blueprint": b_bp,
        })

    handoffs: list[dict] = []
    for tr in manifest.get("transitions", []):
        item = copy.deepcopy(tr)
        h_path = tr.get("handoff_path")
        if h_path:
            resolved_h = _resolve_portable_path(h_path, base_dir)
            if resolved_h.is_file():
                with open(resolved_h, "r", encoding="utf-8") as hfh:
                    item["handoff_data"] = json.load(hfh)
        handoffs.append(item)

    first_meta = first_bp["metadata"]
    fps = first_meta["fps"]
    total_errors = sum(
        int(s.get("validation", {}).get("physics", {}).get("errors", 0))
        for s in shots_meta
    ) + sum(
        int(t.get("physics", {}).get("errors", 0))
        for t in manifest.get("transitions", [])
    )
    total_warnings = sum(
        int(s.get("validation", {}).get("physics", {}).get("warnings", 0))
        for s in shots_meta
    ) + sum(
        int(t.get("physics", {}).get("warnings", 0))
        for t in manifest.get("transitions", [])
    )

    total_dur = round(float(manifest.get("total_duration_sec", cur_sec)), 4)
    audio_timeline = [apply_jl_cut_to_cue(c, total_dur) for c in audio_timeline]

    color_grade = copy.deepcopy(manifest.get("color_grade"))
    if color_grade is None and manifest.get("theme"):
        try:
            pm = _load("pack_manager", REPO / "prompt-library" / "pack_manager.py")
            pack = pm.load_pack(manifest["theme"])
            if "color_grade" in pack:
                color_grade = copy.deepcopy(pack["color_grade"])
        except Exception:
            color_grade = None

    audio_mix_settings = copy.deepcopy(DEFAULT_AUDIO_MIX_SETTINGS)
    if isinstance(manifest.get("audio_mix_settings"), dict):
        audio_mix_settings.update(manifest["audio_mix_settings"])

    state: dict = {
        "schema_version": "1.0",
        "sequence_id": manifest.get("sequence_id"),
        "fps": fps,
        "total_frames": int(manifest.get("total_frames", cur_frame)),
        "total_duration_sec": total_dur,
        "active_theme": manifest.get("theme"),
        "global_locks": {
            "characters": copy.deepcopy(first_meta.get("characters", [])),
            "environment_id": first_meta.get("environment_id"),
            "lighting_preset": lighting_preset,
            "color_grade": color_grade,
            "audio_mix_settings": audio_mix_settings,
        },
        "tracks": {
            "shots": tracks_shots,
            "handoffs": handoffs,
            "audio_timeline": audio_timeline,
        },
        "audit_status": {
            "overall_status": manifest.get("overall_status", "FAIL"),
            "errors": total_errors,
            "warnings": total_warnings,
            "state_hash": "0" * 64,
        },
    }
    state["audit_status"]["state_hash"] = compute_state_hash(state)
    validate_sequence_state(state)

    if output_state_path is not None:
        _write_json(Path(output_state_path), state)
    return state


def sync_state_to_disk(
    state_dict: dict,
    output_dir: str | Path,
    model: str = "both",
) -> Path:
    """Write blueprints, re-orchestrate manifest/payloads, and save sequence-state.json."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    state = copy.deepcopy(state_dict)
    blueprint_paths: list[Path] = []
    for shot in state["tracks"]["shots"]:
        bp_ref = _resolve_portable_path(shot["blueprint_ref"], out_dir)
        if not bp_ref.parent.exists():
            bp_ref = out_dir / bp_ref.name
        shot["blueprint_ref"] = _to_portable_path(bp_ref, out_dir)
        _write_json(bp_ref, shot["blueprint"])
        blueprint_paths.append(bp_ref)

    orch = _load("orchestrate_sequence", ORCHESTRATOR_PATH)
    manifest = orch.orchestrate(
        blueprint_paths,
        model=model,
        output_dir=out_dir,
        theme=state.get("active_theme"),
        write_state=False,
    )

    # Sync handoff entries from fresh manifest while keeping audio_timeline.
    handoffs: list[dict] = []
    for tr in manifest.get("transitions", []):
        item = copy.deepcopy(tr)
        h_path = tr.get("handoff_path")
        if h_path:
            resolved_h = _resolve_portable_path(h_path, out_dir)
            if resolved_h.is_file():
                with open(resolved_h, "r", encoding="utf-8") as hfh:
                    item["handoff_data"] = json.load(hfh)
        handoffs.append(item)
    state["tracks"]["handoffs"] = handoffs

    state["audit_status"]["state_hash"] = compute_state_hash(state)
    validate_sequence_state(state)
    state_path = out_dir / "sequence-state.json"
    _write_json(state_path, state)
    return state_path
