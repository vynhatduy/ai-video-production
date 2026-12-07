#!/usr/bin/env python3
"""Prompt Pack Loader & Applier for v1.8.0 Theme Prompt Pattern Library.

Loads, validates (against ``prompt-library/schemas/prompt-pack.schema.json``),
lists, and applies standardized theme prompt packs to scene scripts and
compiled render payloads without altering physical coordinates, contacts, or
initial state cues.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import jsonschema

REPO = Path(__file__).resolve().parent.parent
DEFAULT_PACKS_DIR = REPO / "prompt-library" / "packs"
DEFAULT_SCHEMA_PATH = REPO / "prompt-library" / "schemas" / "prompt-pack.schema.json"

_SHOT_SUFFIX_RE = re.compile(r"_SHOT_(\d{3})$")


def _load_schema(schema_path: str | Path | None = None) -> dict:
    path = Path(schema_path) if schema_path else DEFAULT_SCHEMA_PATH
    if not path.is_file():
        raise FileNotFoundError(f"Prompt pack schema not found: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_pack(
    pack: dict, schema_path: str | Path | None = None
) -> dict:
    """Validate a prompt pack dict against prompt-pack.schema.json.

    Returns the pack dict if valid, or raises ValueError with details.
    """
    if not isinstance(pack, dict):
        raise ValueError("Prompt pack must be a JSON object")
    schema = _load_schema(schema_path)
    try:
        jsonschema.validate(instance=pack, schema=schema)
    except jsonschema.ValidationError as exc:
        loc = ".".join(str(p) for p in exc.absolute_path) or "<root>"
        raise ValueError(f"Invalid prompt pack at {loc}: {exc.message}") from exc
    return pack


def list_packs(
    packs_dir: str | Path | None = None,
    schema_path: str | Path | None = None,
) -> list[dict]:
    """List and validate all ``*.pack.json`` files sorted by theme."""
    directory = Path(packs_dir) if packs_dir else DEFAULT_PACKS_DIR
    if not directory.is_dir():
        return []
    packs: list[dict] = []
    for path in sorted(directory.glob("*.pack.json")):
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        validate_pack(data, schema_path=schema_path)
        packs.append(data)
    packs.sort(key=lambda p: p["theme"])
    return packs


def load_pack(
    theme_or_pack_id: str,
    packs_dir: str | Path | None = None,
    schema_path: str | Path | None = None,
) -> dict:
    """Load and validate a prompt pack by ``theme`` or ``pack_id``."""
    if not isinstance(theme_or_pack_id, str) or not theme_or_pack_id.strip():
        raise ValueError("theme_or_pack_id must be a non-empty string")
    target = theme_or_pack_id.strip()
    packs = list_packs(packs_dir=packs_dir, schema_path=schema_path)
    for pack in packs:
        if pack["theme"] == target or pack["pack_id"] == target:
            return pack
    available = [p["theme"] for p in packs]
    raise FileNotFoundError(
        f"Prompt pack not found for {target!r} (available: {available})"
    )


def apply_pack_to_script(script_dict: dict, pack: dict) -> dict:
    """Attach theme & prompt pack metadata to a scene-script dict.

    Preserves all geometry, props, camera settings, and shots intact.
    """
    validate_pack(pack)
    enriched = copy.deepcopy(script_dict)
    cam_light = pack["camera_and_lighting"]
    enriched["theme"] = pack["theme"]
    enriched["prompt_pack"] = {
        "pack_id": pack["pack_id"],
        "theme": pack["theme"],
        "lighting_preset": cam_light["lighting_preset"],
        "camera_style": cam_light["camera_style"],
        "visual_style_prefix": cam_light["visual_style_prefix"],
        "recommended_sampler": copy.deepcopy(pack["recommended_sampler"]),
    }
    if "color_grade" in pack:
        enriched["prompt_pack"]["color_grade"] = copy.deepcopy(pack["color_grade"])
        enriched["color_grade"] = copy.deepcopy(pack["color_grade"])
    return enriched


def _resolve_phase_cue(phase_cues: dict, action_phase: str) -> str | None:
    if action_phase in phase_cues:
        return phase_cues[action_phase]
    alias = f"hand_{action_phase}"
    if alias in phase_cues:
        return phase_cues[alias]
    return None


def apply_pack_to_payload(render_payload: dict, pack: dict) -> dict:
    """Enrich a compiled render payload with a theme prompt pack.

    - Adds ``lighting_preset``, ``camera_style``, ``visual_style_prefix``,
      ``theme``, and ``pack_id`` to ``global_scene_lock``.
    - Prepends ``visual_style_prefix`` and appends matching ``phase_style_cues``
      to each phase in ``temporal_phase_prompts`` while preserving all original
      prompt text, coordinates, contacts, and ``initial_state_cue``.
    - Merges ``negative_prompt_base`` into ``physics_negative_constraints``
      without duplicates.
    - Adds ``comfyui_profile_override`` from ``recommended_sampler``.
    """
    validate_pack(pack)
    enriched = copy.deepcopy(render_payload)
    cam_light = pack["camera_and_lighting"]
    prefix = cam_light["visual_style_prefix"]

    gsl = enriched.setdefault("global_scene_lock", {})
    gsl["theme"] = pack["theme"]
    gsl["pack_id"] = pack["pack_id"]
    gsl["lighting_preset"] = cam_light["lighting_preset"]
    gsl["camera_style"] = cam_light["camera_style"]
    gsl["visual_style_prefix"] = prefix

    phase_cues = pack.get("phase_style_cues", {})
    for phase in enriched.get("temporal_phase_prompts", []):
        orig_prompt = phase.get("prompt", "")
        cue = _resolve_phase_cue(phase_cues, phase.get("action_phase", ""))
        parts = [prefix]
        if orig_prompt:
            parts.append(orig_prompt)
        if cue and cue not in orig_prompt:
            parts.append(f"[Style cue: {cue}]")
        phase["prompt"] = " ".join(parts)
        if cue:
            phase["style_cue"] = cue

    existing_constraints = enriched.setdefault("physics_negative_constraints", [])
    seen = {
        c.get("constraint")
        for c in existing_constraints
        if isinstance(c, dict) and c.get("constraint")
    }
    for neg_text in pack.get("negative_prompt_base", []):
        if neg_text not in seen:
            seen.add(neg_text)
            existing_constraints.append({
                "constraint": neg_text,
                "reason": f"Theme prompt pack ({pack['pack_id']}) visual/physical negative constraint.",
                "source": f"prompt_pack.{pack['theme']}",
            })

    sampler = pack["recommended_sampler"]
    sampler_override = {
        "steps": sampler["steps"],
        "cfg": sampler["cfg"],
        "denoise": sampler["denoise"],
    }
    if "sampler_name" in sampler:
        sampler_override["sampler_name"] = sampler["sampler_name"]
    if "scheduler" in sampler:
        sampler_override["scheduler"] = sampler["scheduler"]

    enriched["comfyui_profile_override"] = {
        "pack_id": pack["pack_id"],
        "theme": pack["theme"],
        "sampler": sampler_override,
        "controlnet_strength": sampler["controlnet_strength"],
    }
    return enriched


def generate_starter_script(
    theme_or_pack_id: str,
    output_path: str | Path | None = None,
    **overrides,
) -> dict:
    """Generate a starter ``*.script.json`` from a prompt pack's template."""
    pack = load_pack(theme_or_pack_id)
    script = copy.deepcopy(pack["default_script_template"])
    new_scene_id = overrides.get("scene_id")
    for key, val in overrides.items():
        if val is not None:
            script[key] = val
    if new_scene_id:
        for idx, shot in enumerate(script.get("shots", [])):
            match = _SHOT_SUFFIX_RE.search(shot.get("shot_id", ""))
            suffix = match.group(1) if match else f"{idx + 1:03d}"
            shot["shot_id"] = f"{new_scene_id}_SHOT_{suffix}"
    script = apply_pack_to_script(script, pack)
    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(script, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
    return script
