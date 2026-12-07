#!/usr/bin/env python3
"""Multi-Shot Sequence Orchestrator: run a whole shot chain end to end.

Takes ordered Motion Blueprints (Shot 01 -> 02 -> 03) and a target
model (kling, wan, or both) and, per shot in order:

1. validates the blueprint against the JSON Schemas,
2. runs the Pre-Render Physics Auditor on the single shot,
3. generates the Handoff to the next shot with the Continuity Engine
   and verifies it matches the next shot's t=0 start pose STRICTLY
   (full-dict equality, as in ``test_shot_chain.py``) plus the
   physics handoff audit (velocity / position / prop angle),
4. compiles the render payload with the Generation Adapter,
5. formats the final model request(s) with the Model Driver.

Then writes ``sequence-manifest.json`` into the output directory:
shot order, total duration, total frames, the path of every payload
and request, and the PASS/FAIL status of every validation step.

This module writes NO new logic for the steps above: it reuses
``validate_blueprint``, ``physics_auditor``, ``handoff_transformer``,
``blueprint_compiler`` and ``video_model_driver``. The only logic
owned here is sequencing, file naming, manifest assembly and
failure handling. Modules are loaded by file path (``importlib``),
the same pattern the test suites use -- the repo has hyphenated
directory names (``motion-blueprint/``, ``generation-adapter/``)
that cannot be imported as packages, so no ``sys.path`` surgery
is needed or done.

Failure behaviour: the first failed step stops the run, a manifest
with ``overall_status`` FAIL (and the failure recorded) is still
written, and ``OrchestrationError`` is raised (CLI exits 1).
Warnings alone never fail a run -- a shot whose physics audit
carries only warnings still passes.

Usage:
    python3 pipeline/orchestrate_sequence.py \\
        motion-blueprint/examples/shot-001-walk-approach.blueprint.json \\
        motion-blueprint/examples/shot-002-open-door.blueprint.json \\
        motion-blueprint/examples/shot-003-step-through.blueprint.json \\
        --model both --output-dir pipeline/output
Exit code: 0 PASS, 1 FAIL (manifest written), 2 usage error.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _to_portable_path(path: Path | str, base_dir: Path | None = None) -> str:
    """Return a relative path (from REPO if inside repo, else from base_dir)."""
    p = Path(os.path.abspath(path))
    if p.is_relative_to(REPO):
        return p.relative_to(REPO).as_posix()
    if base_dir is not None:
        return Path(os.path.relpath(p, Path(os.path.abspath(base_dir)))).as_posix()
    return Path(os.path.relpath(p, REPO)).as_posix()
DEFAULT_OUTPUT_DIR = REPO / "pipeline/output"
MANIFEST_NAME = "sequence-manifest.json"

VALIDATOR_PATH = REPO / "motion-blueprint/validation/validate_blueprint.py"
AUDITOR_PATH = REPO / "motion-blueprint/validation/physics_auditor.py"
TRANSFORMER_PATH = REPO / "continuity-engine/handoff_transformer.py"
COMPILER_PATH = REPO / "generation-adapter/blueprint_compiler.py"
DRIVER_PATH = REPO / "generation-adapter/drivers/video_model_driver.py"

MODEL_FORMATTERS = ("kling", "wan")


class OrchestrationError(ValueError):
    """Raised when any sequence step fails (manifest still written)."""


_MODULES: dict[str, object] = {}


def _load_module(name: str, path: Path):
    """Load a sibling module by file path (no package import)."""
    if name in _MODULES:
        return _MODULES[name]
    if not path.is_file():
        raise OrchestrationError(f"required module not found: {path}")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _MODULES[name] = module
    return module


def _modules():
    return {
        "validator": _load_module("validate_blueprint", VALIDATOR_PATH),
        "auditor": _load_module("physics_auditor", AUDITOR_PATH),
        "transformer": _load_module("handoff_transformer",
                                    TRANSFORMER_PATH),
        "compiler": _load_module("blueprint_compiler", COMPILER_PATH),
        "driver": _load_module("video_model_driver", DRIVER_PATH),
    }


def _write_json(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return path


def _shot_tag(shot_id: str, order: int) -> str:
    """Short tag for file names, e.g. '001' for SCENE_001_SHOT_001."""
    parts = str(shot_id).split("_")
    if parts and parts[-1].isdigit():
        return parts[-1].zfill(3)
    return f"{order + 1:03d}"


def _start_pose(blueprint: dict) -> dict:
    return min(blueprint["pose_timeline"],
               key=lambda p: p["timestamp_sec"])


def verify_handoff(handoff: dict, target_blueprint: dict) -> bool:
    """Strict check: handoff start_pose == target shot's t=0 pose.

    Full-dict equality, no field exempted -- the same bar as
    ``continuity-engine/tests/test_shot_chain.py``.
    """
    return handoff.get("start_pose") == _start_pose(target_blueprint)


def _frame_count(duration_sec: float, fps: float) -> int:
    return round(duration_sec * fps)

def _process_shot(modules, blueprint_path: Path, blueprint: dict,
                  order: int, models: list, output_dir: Path,
                  theme: str | dict | None = None) -> dict:
    """Steps 1-2 + 4-5 for one shot; raises OrchestrationError on failure."""
    metadata = blueprint["metadata"]
    shot_id = metadata["shot_id"]
    tag = _shot_tag(shot_id, order)
    duration = float(metadata["duration_sec"])
    fps = metadata["fps"]
    entry = {
        "shot_id": shot_id,
        "order": order + 1,
        "blueprint_path": _to_portable_path(blueprint_path, output_dir),
        "duration_sec": duration,
        "fps": fps,
        "frame_count": _frame_count(duration, fps),
        "render_payload_path": None,
        "request_paths": {},
        "validation": {
            "schema": {"status": "PENDING", "errors": []},
            "physics": {"status": "PENDING", "errors": 0,
                        "warnings": 0, "metrics": {}},
        },
    }
    # 1. JSON Schema validation (reuses validate_blueprint).
    schema_errors = modules["validator"].validate_file(blueprint_path)
    entry["validation"]["schema"] = {
        "status": "PASS" if not schema_errors else "FAIL",
        "errors": schema_errors,
    }
    if schema_errors:
        raise OrchestrationError(
            f"{shot_id}: schema validation failed with "
            f"{len(schema_errors)} error(s): {schema_errors[0]}")
    # 2. Pre-render physics audit (single shot).
    audit = modules["auditor"].audit_blueprint(blueprint)
    entry["validation"]["physics"] = {
        "status": "PASS" if audit["passed"] else "FAIL",
        "errors": audit["errors"],
        "warnings": audit["warnings"],
        "metrics": audit["metrics"],
    }
    if not audit["passed"]:
        first = audit["violations"][0]
        raise OrchestrationError(
            f"{shot_id}: physics audit failed ({audit['errors']} "
            f"error(s)); first: [{first['rule']}] {first['message']}")
    # 4. Compile the render payload (reuses blueprint_compiler).
    payload_path = output_dir / f"shot-{tag}.render-payload.json"
    try:
        payload = modules["compiler"].compile_blueprint_file(
            blueprint_path, payload_path, theme=theme)
    except (ValueError, OSError) as exc:
        raise OrchestrationError(
            f"{shot_id}: render-payload compilation failed: {exc}") from exc
    entry["render_payload_path"] = _to_portable_path(payload_path, output_dir)
    # 5. Format the final model request(s) (reuses video_model_driver).
    driver = modules["driver"]
    formatters = {
        "kling": driver.format_kling_request,
        "wan": driver.format_wan_controlnet_request,
    }
    for model in models:
        try:
            request = formatters[model](payload)
        except ValueError as exc:
            raise OrchestrationError(
                f"{shot_id}: {model} request formatting failed: "
                f"{exc}") from exc
        request_path = output_dir / f"shot-{tag}.{model}-request.json"
        _write_json(request_path, request)
        entry["request_paths"][model] = _to_portable_path(request_path, output_dir)
        entry["frame_count"] = int(request["frame_count"])
    return entry


def _process_transition(modules, source: dict, target: dict,
                        output_dir: Path) -> dict:
    """Step 3 for one Shot N -> Shot N+1 link."""
    source_id = source["metadata"]["shot_id"]
    target_id = target["metadata"]["shot_id"]
    source_tag = _shot_tag(source_id, 0)
    target_tag = _shot_tag(target_id, 0)
    continuity = source["metadata"].get("continuity_type", "continuous")
    handoff_path = output_dir / (
        f"handoff-{source_tag}-to-{target_tag}.json")
    try:
        handoff = modules["transformer"].extract_and_handoff(
            source, target_id, continuity_type=continuity, gap_sec=0.0)
    except ValueError as exc:
        raise OrchestrationError(
            f"Handoff {source_id} -> {target_id} failed: {exc}") from exc
    _write_json(handoff_path, handoff)
    strict_match = verify_handoff(handoff, target)
    transition_audit = modules["auditor"].audit_transition(source, target)
    entry = {
        "source_shot_id": source_id,
        "target_shot_id": target_id,
        "handoff_path": _to_portable_path(handoff_path, output_dir),
        "strict_match": strict_match,
        "status": ("PASS" if strict_match and transition_audit["passed"]
                   else "FAIL"),
        "physics": {
            "status": "PASS" if transition_audit["passed"] else "FAIL",
            "errors": transition_audit["errors"],
            "warnings": transition_audit["warnings"],
            "delta_v_mps": transition_audit["delta_v_mps"],
            "position_delta_m": transition_audit["position_delta_m"],
            "prop_angle_deltas_deg": (
                transition_audit["prop_angle_deltas_deg"]),
        },
    }
    if not strict_match:
        raise OrchestrationError(
            f"Handoff {source_id} -> {target_id}: generated start_pose "
            f"does NOT strictly match {target_id} t=0.0.")
    if not transition_audit["passed"]:
        first = transition_audit["violations"][0]
        raise OrchestrationError(
            f"Handoff {source_id} -> {target_id}: physics audit failed "
            f"({transition_audit['errors']} error(s)); first: "
            f"[{first['rule']}] {first['message']}")
    return entry

def orchestrate(blueprint_paths, model: str = "both",
               output_dir: str | Path | None = None,
               manifest_name: str = MANIFEST_NAME,
               theme: str | dict | None = None,
               write_state: bool = True,
               b_roll_specs: list[dict] | None = None,
               color_grade: dict | None = None,
               shot_transitions: dict[str, dict] | None = None) -> dict:
    """Run the full sequence; returns the manifest dict.

    ``blueprint_paths`` are ordered shot files. ``model`` is
    ``kling``, ``wan`` or ``both``. On any failed step a manifest
    with ``overall_status`` FAIL is written and
    ``OrchestrationError`` is raised.
    """
    if model not in ("kling", "wan", "both"):
        raise OrchestrationError(
            f"model must be 'kling', 'wan' or 'both', got {model!r}")
    models = list(MODEL_FORMATTERS) if model == "both" else [model]
    out_dir = Path(output_dir) if output_dir is not None else DEFAULT_OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / manifest_name
    paths = [Path(p) for p in blueprint_paths]
    if not paths:
        raise OrchestrationError("at least one blueprint is required")
    modules = _modules()
    manifest = {
        "sequence_id": None,
        "model": model,
        "models": models,
        "shots": [],
        "transitions": [],
        "total_duration_sec": 0.0,
        "total_frames": 0,
        "shot_count": len(paths),
        "overall_status": "FAIL",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    if theme is not None:
        manifest["theme"] = theme if isinstance(theme, str) else theme.get("theme")
    if color_grade is not None:
        manifest["color_grade"] = color_grade
    elif isinstance(theme, dict) and theme.get("color_grade"):
        manifest["color_grade"] = theme["color_grade"]
    blueprints: list[dict] = []
    try:
        for order, path in enumerate(paths):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    blueprint = json.load(fh)
            except (OSError, json.JSONDecodeError) as exc:
                raise OrchestrationError(
                    f"cannot read blueprint {path}: {exc}") from exc
            blueprints.append(blueprint)
            s_entry = _process_shot(
                modules, path, blueprint, order, models, out_dir, theme=theme)
            if shot_transitions and s_entry["shot_id"] in shot_transitions:
                s_entry["transition"] = shot_transitions[s_entry["shot_id"]]
            manifest["shots"].append(s_entry)
        scene_ids = {b["metadata"].get("scene_id")
                     for b in blueprints}
        manifest["sequence_id"] = (
            scene_ids.pop() if len(scene_ids) == 1 else None)
        manifest["total_duration_sec"] = round(sum(
            s["duration_sec"] for s in manifest["shots"]), 4)
        manifest["total_frames"] = sum(
            s["frame_count"] for s in manifest["shots"])
        for source, target in zip(blueprints, blueprints[1:]):
            manifest["transitions"].append(_process_transition(
                modules, source, target, out_dir))
        if b_roll_specs:
            b_roll_entries: list[dict] = []
            for b_idx, spec in enumerate(b_roll_specs):
                b_path = Path(spec["blueprint_path"])
                try:
                    with open(b_path, "r", encoding="utf-8") as fh:
                        b_bp = json.load(fh)
                except (OSError, json.JSONDecodeError) as exc:
                    raise OrchestrationError(
                        f"cannot read B-Roll blueprint {b_path}: {exc}") from exc
                b_entry = _process_shot(
                    modules, b_path, b_bp, len(paths) + b_idx,
                    models, out_dir, theme=theme)
                b_entry["track_level"] = "V2"
                b_entry["master_shot_id"] = spec["master_shot_id"]
                b_roll_entries.append(b_entry)
            manifest["b_roll_shots"] = b_roll_entries
    except OrchestrationError as exc:
        manifest["error"] = str(exc)
        manifest["generated_at"] = datetime.now(timezone.utc).isoformat()
        _write_json(manifest_path, manifest)
        raise
    manifest["overall_status"] = "PASS"
    manifest["generated_at"] = datetime.now(timezone.utc).isoformat()
    _write_json(manifest_path, manifest)
    if write_state:
        sm = _load_module("state_manager", REPO / "pipeline" / "state_manager.py")
        sm.build_sequence_state(manifest_path, out_dir / "sequence-state.json")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Orchestrate a multi-shot sequence end to end: "
                    "validate, physics-audit, handoff, compile, "
                    "format model requests, write the manifest.")
    parser.add_argument("blueprints", nargs="+",
                        help="blueprint files in shot order")
    parser.add_argument("--model", choices=["kling", "wan", "both"],
                        default="both",
                        help="target video model (default: both)")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR),
                        help="output directory for payloads, requests, "
                             "handoffs and the manifest "
                             "(default: pipeline/output)")
    parser.add_argument("--manifest-name", default=MANIFEST_NAME)
    args = parser.parse_args(argv)
    try:
        manifest = orchestrate(
            args.blueprints, model=args.model,
            output_dir=args.output_dir, manifest_name=args.manifest_name)
    except OrchestrationError as exc:
        print(f"SEQUENCE: FAIL -- {exc}", file=sys.stderr)
        print(f"Manifest (FAIL) written to: "
              f"{Path(args.output_dir) / args.manifest_name}")
        return 1
    print(f"SEQUENCE: PASS -- {manifest['shot_count']} shots, "
          f"{manifest['total_duration_sec']}s, "
          f"{manifest['total_frames']} frames, "
          f"model(s): {', '.join(manifest['models'])}")
    for shot in manifest["shots"]:
        print(f"  {shot['shot_id']}: schema "
              f"{shot['validation']['schema']['status']}, physics "
              f"{shot['validation']['physics']['status']} "
              f"({shot['validation']['physics']['warnings']} warnings), "
              f"{shot['frame_count']} frames")
    for transition in manifest["transitions"]:
        print(f"  {transition['source_shot_id']} -> "
              f"{transition['target_shot_id']}: strict_match="
              f"{transition['strict_match']}, physics "
              f"{transition['physics']['status']}")
    print(f"Manifest written to: "
          f"{Path(args.output_dir) / args.manifest_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
