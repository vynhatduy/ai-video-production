#!/usr/bin/env python3
"""Multi-Scene Project Orchestrator & Master Assembly (v3.9.0).

Coordinates multiple scenes defined in ``project.json`` with:
- JSON Schema validation (``pipeline/schemas/project-manifest.schema.json``)
- Shared Budget Pool across scenes
- Project-level resumable checkpoints (``project-checkpoint.json``)
- Master subtitle merging with cumulative timecode offsets (``master-subtitles.srt``)
- Master video assembly via FFmpeg concat (``master-film.mp4``)
- Unified project summary report (``project-report.json``)
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import jsonschema

REPO_ROOT = Path(__file__).resolve().parents[1]
PROJECT_SCHEMA_PATH = REPO_ROOT / "pipeline" / "schemas" / "project-manifest.schema.json"

_SRT_TIME_RE = re.compile(
    r"^\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)


class ProjectOrchestrationError(Exception):
    """Raised when project validation, orchestration, or master assembly fails."""


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _atomic_write_json(target_path: Path, data: dict) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}-",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def validate_project_manifest(project_path: str | Path) -> dict:
    """Load and validate project.json against project-manifest.schema.json."""
    path = Path(project_path)
    if not path.is_file():
        raise ProjectOrchestrationError(f"Project manifest not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectOrchestrationError(f"Failed to parse project manifest {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ProjectOrchestrationError("Project manifest must be a JSON object")

    try:
        schema = json.loads(PROJECT_SCHEMA_PATH.read_text(encoding="utf-8"))
        jsonschema.validate(instance=data, schema=schema)
    except jsonschema.ValidationError as exc:
        raise ProjectOrchestrationError(f"Invalid project manifest: {exc.message}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectOrchestrationError(f"Failed to load project schema: {exc}") from exc

    return data


def _hms_ms_to_sec(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600.0 + int(m) * 60.0 + int(s) + int(ms) / 1000.0


def _parse_srt_blocks(content: str) -> list[dict]:
    """Parse SubRip (.srt) text into a list of {start, end, text} dicts."""
    normalized = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    raw_blocks = re.split(r"\n\s*\n", normalized)
    cues: list[dict] = []
    for block in raw_blocks:
        lines = [line for line in block.split("\n") if line.strip() != ""]
        if not lines:
            continue
        time_line_idx = None
        match = None
        for idx, line in enumerate(lines):
            m = _SRT_TIME_RE.match(line)
            if m:
                time_line_idx = idx
                match = m
                break
        if match is None or time_line_idx is None:
            continue
        start_sec = _hms_ms_to_sec(*match.groups()[:4])
        end_sec = _hms_ms_to_sec(*match.groups()[4:])
        text = "\n".join(lines[time_line_idx + 1 :]).strip()
        if text:
            cues.append({"start": start_sec, "end": end_sec, "text": text})
    return cues


def merge_srt_files(
    srt_entries: list[tuple[str | Path | None, float]],
    output_srt_path: str | Path,
) -> dict:
    """Merge per-scene SRT files with cumulative duration offsets and renumbering.

    ``srt_entries`` is a list of ``(srt_path, scene_duration_sec)``.
    If ``srt_path`` is ``None`` or missing, ``cumulative_offset_sec`` still
    advances by ``scene_duration_sec`` so subsequent scenes align accurately.
    """
    srt_mod = _load_module("srt_generator", REPO_ROOT / "pipeline" / "srt_generator.py")
    out_path = Path(output_srt_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    merged_cues: list[dict] = []
    cumulative_offset_sec = 0.0
    cue_index = 1

    for srt_path, scene_duration_sec in srt_entries:
        if srt_path is not None:
            p = Path(srt_path)
            if p.is_file():
                raw_text = p.read_text(encoding="utf-8")
                for cue in _parse_srt_blocks(raw_text):
                    merged_cues.append(
                        {
                            "index": cue_index,
                            "start": round(cue["start"] + cumulative_offset_sec, 6),
                            "end": round(cue["end"] + cumulative_offset_sec, 6),
                            "text": cue["text"],
                        }
                    )
                    cue_index += 1
        cumulative_offset_sec += max(0.0, float(scene_duration_sec or 0.0))

    srt_content = srt_mod.render_srt(merged_cues)
    out_path.write_text(srt_content, encoding="utf-8")

    return {
        "srt_path": str(out_path),
        "cue_count": len(merged_cues),
        "total_duration_sec": round(cumulative_offset_sec, 6),
    }


def assemble_master_video(
    scene_video_paths: list[str | Path],
    output_video_path: str | Path,
    transitions: list[str] | None = None,
) -> dict:
    """Assemble per-scene videos into master-film.mp4 using FFmpeg concat."""
    if not scene_video_paths:
        raise ProjectOrchestrationError("No scene video paths provided for master assembly")

    paths = [Path(p) for p in scene_video_paths]
    out_path = Path(output_video_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    concat_txt = out_path.parent / "master-concat.txt"
    lines = []
    for p in paths:
        escaped = str(p.resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_txt),
        "-c",
        "copy",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise ProjectOrchestrationError(
            f"FFmpeg master assembly failed (exit {proc.returncode}): {proc.stderr}"
        )

    return {
        "video_path": str(out_path),
        "scene_count": len(paths),
        "concat_txt": str(concat_txt),
        "transitions": list(transitions or []),
        "command": cmd,
    }


def _resolve_source_path(source_path: str, project_dir: Path) -> Path:
    candidate = Path(source_path)
    if candidate.is_absolute():
        return candidate
    rel_to_project = (project_dir / candidate).resolve()
    if rel_to_project.exists():
        return rel_to_project
    rel_to_repo = (REPO_ROOT / candidate).resolve()
    if rel_to_repo.exists():
        return rel_to_repo
    return rel_to_project


def _default_scene_runner(
    scene: dict,
    scene_output_dir: Path,
    engine: str,
    fallback_engine: str | None,
    max_budget_usd: float | None,
    dry_run: bool,
    project_dir: Path,
    default_theme: str | None = None,
) -> dict[str, Any]:
    """Default runner executing a single scene from script, manifest, or state."""
    scene_output_dir.mkdir(parents=True, exist_ok=True)
    source_type = scene["source_type"]
    source_path = _resolve_source_path(scene["source_path"], project_dir)
    if not source_path.is_file():
        raise ProjectOrchestrationError(
            f"Scene {scene['scene_id']} source not found: {source_path}"
        )

    manifest_path: Path | None = None
    state_path: Path | None = None

    if source_type == "script":
        comp = _load_module("scene_composer", REPO_ROOT / "composer" / "scene_composer.py")
        comp.compose_scene(source_path, scene_output_dir, model="both", theme=default_theme)
        manifest_path = scene_output_dir / "sequence-manifest.json"
        if (scene_output_dir / "sequence-state.json").is_file():
            state_path = scene_output_dir / "sequence-state.json"
    elif source_type == "manifest":
        manifest_path = source_path
        sibling_state = source_path.parent / "sequence-state.json"
        if sibling_state.is_file():
            state_path = sibling_state
    elif source_type == "state":
        state_path = source_path
        sibling_manifest = source_path.parent / "sequence-manifest.json"
        if sibling_manifest.is_file():
            manifest_path = sibling_manifest
    else:
        raise ProjectOrchestrationError(f"Unsupported source_type: {source_type!r}")

    srt_path: str | None = None
    duration_sec = 0.0
    if state_path is not None and state_path.is_file():
        state_data = json.loads(state_path.read_text(encoding="utf-8"))
        duration_sec = float(state_data.get("total_duration_sec") or 0.0)
        srt_mod = _load_module("srt_generator", REPO_ROOT / "pipeline" / "srt_generator.py")
        srt_res = srt_mod.generate_srt(state_path, output_dir=scene_output_dir)
        if srt_res.get("cue_count", 0) > 0:
            srt_path = srt_res["srt_path"]

    spent_usd = 0.0
    fallback_count = 0
    video_path: str | None = None
    status = "COMPLETED"

    if manifest_path is not None and manifest_path.is_file():
        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if duration_sec <= 0.0:
            duration_sec = float(
                manifest_data.get("total_duration_sec")
                or sum(float(s.get("duration_sec", 0.0)) for s in manifest_data.get("shots", []))
            )

        re_mod = _load_module("render_executor", REPO_ROOT / "pipeline" / "render_executor.py")
        report_path = scene_output_dir / "render-report.json"

        if dry_run or engine == "dry_run":
            models = manifest_data.get("models") or ["kling"]
            model = "kling" if "kling" in models else models[0]
            report = re_mod.execute(
                manifest_path,
                model=model,
                mode="dry-run",
                output_path=report_path,
                max_budget_usd=max_budget_usd,
            )
        else:
            report = re_mod.execute(
                manifest_path,
                engine=engine,
                output_dir=scene_output_dir,
                output_path=report_path,
                max_budget_usd=max_budget_usd,
                fallback_engine=fallback_engine,
            )

        budget_guard = report.get("budget_guard") or {}
        spent_usd = float(budget_guard.get("spent_usd", report.get("total_cost_usd", 0.0)) or 0.0)
        shots = report.get("shots") or []
        fallback_count = sum(1 for s in shots if s.get("fallback_triggered"))
        overall = report.get("overall_status", "PASS")
        if overall == "BUDGET_EXCEEDED" or budget_guard.get("halted"):
            status = "BUDGET_EXCEEDED"
        elif overall != "PASS":
            status = "FAILED"
        final_vid = scene_output_dir / "final-sequence.mp4"
        if final_vid.is_file():
            video_path = str(final_vid)

    return {
        "status": status,
        "duration_sec": round(duration_sec, 6),
        "spent_usd": round(spent_usd, 6),
        "video_path": video_path,
        "srt_path": srt_path,
        "fallback_count": fallback_count,
    }


def _load_checkpoint(checkpoint_path: Path, project_id: str) -> dict:
    if checkpoint_path.is_file():
        try:
            data = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("scenes"), dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "version": "1.0",
        "project_id": project_id,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total_spent_usd": 0.0,
        "scenes": {},
    }


def run_project(
    project_path: str | Path,
    output_dir: str | Path,
    engine: str = "dry_run",
    fallback_engine: str | None = None,
    max_budget_usd: float | None = None,
    resume: bool = False,
    dry_run: bool = False,
    scene_runner: Callable[..., dict] | None = None,
) -> dict:
    """Orchestrate a multi-scene project with shared budget, resume, and master assembly."""
    proj_file = Path(project_path).resolve()
    project = validate_project_manifest(proj_file)
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    effective_dry_run = bool(dry_run or engine == "dry_run")
    budget_limit = (
        float(max_budget_usd)
        if max_budget_usd is not None
        else (
            float(project["project_budget_usd"])
            if project.get("project_budget_usd") is not None
            else None
        )
    )

    scenes = sorted(project["scenes"], key=lambda s: int(s["order"]))
    checkpoint_path = out_root / "project-checkpoint.json"
    checkpoint = (
        _load_checkpoint(checkpoint_path, project["project_id"])
        if resume
        else {
            "version": "1.0",
            "project_id": project["project_id"],
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "total_spent_usd": 0.0,
            "scenes": {},
        }
    )

    cumulative_spent_usd = 0.0
    scene_results: list[dict] = []
    budget_halted = False

    for scene in scenes:
        scene_id = scene["scene_id"]
        scene_out_dir = out_root / "scenes" / scene_id
        saved = checkpoint["scenes"].get(scene_id) if resume else None

        if saved and saved.get("status") == "COMPLETED":
            spent = float(saved.get("spent_usd", 0.0))
            cumulative_spent_usd = round(cumulative_spent_usd + spent, 6)
            rem_after = (
                round(budget_limit - cumulative_spent_usd, 6)
                if budget_limit is not None
                else None
            )
            entry = {
                "scene_id": scene_id,
                "order": scene["order"],
                "status": "COMPLETED",
                "duration_sec": float(saved.get("duration_sec", 0.0)),
                "spent_usd": spent,
                "remaining_budget_after_usd": rem_after,
                "video_path": saved.get("video_path"),
                "srt_path": saved.get("srt_path"),
                "fallback_count": int(saved.get("fallback_count", 0)),
                "transition_to_next": scene.get("transition_to_next", "cut"),
                "resumed_from_checkpoint": True,
            }
            scene_results.append(entry)
            continue

        remaining_budget = (
            round(budget_limit - cumulative_spent_usd, 6)
            if budget_limit is not None
            else None
        )

        if budget_halted or (remaining_budget is not None and remaining_budget <= 0):
            budget_halted = True
            entry = {
                "scene_id": scene_id,
                "order": scene["order"],
                "status": "BUDGET_EXCEEDED",
                "duration_sec": 0.0,
                "spent_usd": 0.0,
                "remaining_budget_after_usd": max(0.0, remaining_budget or 0.0) if budget_limit is not None else None,
                "video_path": None,
                "srt_path": None,
                "fallback_count": 0,
                "transition_to_next": scene.get("transition_to_next", "cut"),
                "resumed_from_checkpoint": False,
            }
            scene_results.append(entry)
            checkpoint["scenes"][scene_id] = entry
            checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
            checkpoint["total_spent_usd"] = cumulative_spent_usd
            _atomic_write_json(checkpoint_path, checkpoint)
            continue

        if scene_runner is not None:
            res = scene_runner(
                scene,
                scene_output_dir=scene_out_dir,
                engine=engine,
                fallback_engine=fallback_engine,
                max_budget_usd=remaining_budget,
                dry_run=effective_dry_run,
            )
        else:
            res = _default_scene_runner(
                scene,
                scene_output_dir=scene_out_dir,
                engine=engine,
                fallback_engine=fallback_engine,
                max_budget_usd=remaining_budget,
                dry_run=effective_dry_run,
                project_dir=proj_file.parent,
                default_theme=project.get("default_theme"),
            )

        spent = float(res.get("spent_usd", 0.0) or 0.0)
        cumulative_spent_usd = round(cumulative_spent_usd + spent, 6)
        rem_after = (
            round(budget_limit - cumulative_spent_usd, 6)
            if budget_limit is not None
            else None
        )
        scene_status = res.get("status", "COMPLETED")
        if scene_status == "BUDGET_EXCEEDED":
            budget_halted = True

        entry = {
            "scene_id": scene_id,
            "order": scene["order"],
            "status": scene_status,
            "duration_sec": float(res.get("duration_sec", 0.0) or 0.0),
            "spent_usd": spent,
            "remaining_budget_after_usd": rem_after,
            "video_path": res.get("video_path"),
            "srt_path": res.get("srt_path"),
            "fallback_count": int(res.get("fallback_count", 0) or 0),
            "transition_to_next": scene.get("transition_to_next", "cut"),
            "resumed_from_checkpoint": False,
        }
        scene_results.append(entry)
        checkpoint["scenes"][scene_id] = entry
        checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
        checkpoint["total_spent_usd"] = cumulative_spent_usd
        _atomic_write_json(checkpoint_path, checkpoint)

    completed_scenes = sum(1 for s in scene_results if s["status"] == "COMPLETED")
    total_duration_sec = round(sum(s["duration_sec"] for s in scene_results), 6)
    fallback_count = sum(s["fallback_count"] for s in scene_results)

    if any(s["status"] == "BUDGET_EXCEEDED" for s in scene_results):
        overall_status = "BUDGET_EXCEEDED"
    elif any(s["status"] != "COMPLETED" for s in scene_results):
        overall_status = "FAILED"
    else:
        overall_status = "COMPLETED"

    # Master subtitles assembly
    master_srt_path: str | None = None
    has_srt = any(
        s.get("srt_path") and Path(s["srt_path"]).is_file()
        for s in scene_results
        if s["status"] == "COMPLETED"
    )
    if has_srt:
        srt_entries = [
            (s.get("srt_path") if s["status"] == "COMPLETED" else None, s["duration_sec"])
            for s in scene_results
        ]
        srt_res = merge_srt_files(srt_entries, out_root / "master-subtitles.srt")
        master_srt_path = srt_res["srt_path"]

    # Master video assembly
    master_video_path: str | None = None
    if not effective_dry_run:
        video_paths = [
            s["video_path"]
            for s in scene_results
            if s["status"] == "COMPLETED" and s.get("video_path") and Path(s["video_path"]).is_file()
        ]
        if video_paths:
            transitions = [s.get("transition_to_next", "cut") for s in scene_results if s["status"] == "COMPLETED"]
            vid_res = assemble_master_video(
                video_paths,
                out_root / "master-film.mp4",
                transitions=transitions,
            )
            master_video_path = vid_res["video_path"]

    remaining_budget_usd = (
        round(budget_limit - cumulative_spent_usd, 6)
        if budget_limit is not None
        else None
    )

    report = {
        "schema_version": "1.0",
        "project_id": project["project_id"],
        "project_name": project["project_name"],
        "engine": engine,
        "fallback_engine": fallback_engine,
        "dry_run": effective_dry_run,
        "overall_status": overall_status,
        "total_scenes": len(scene_results),
        "completed_scenes": completed_scenes,
        "total_duration_sec": total_duration_sec,
        "project_budget_usd": budget_limit,
        "total_spent_usd": cumulative_spent_usd,
        "remaining_budget_usd": remaining_budget_usd,
        "fallback_count": fallback_count,
        "master_video_path": master_video_path,
        "master_srt_path": master_srt_path,
        "checkpoint_path": str(checkpoint_path),
        "scenes": scene_results,
    }
    _atomic_write_json(out_root / "project-report.json", report)
    return report
