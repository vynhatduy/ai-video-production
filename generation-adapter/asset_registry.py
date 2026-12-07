#!/usr/bin/env python3
"""Asset Registry: character ID -> LoRA asset mapping for ComfyUI workflows."""

from __future__ import annotations

import json
from pathlib import Path

DEFAULT_REGISTRY_PATH = (
    Path(__file__).resolve().parent / "examples" / "asset_registry.json"
)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_asset_registry(registry) -> dict[str, dict]:
    """Validate and normalize an asset registry dict."""
    if not isinstance(registry, dict):
        raise ValueError(
            f"asset_registry phai la JSON object, got {type(registry).__name__}"
        )
    normalized: dict[str, dict] = {}
    for asset_id, entry in registry.items():
        if not isinstance(asset_id, str) or not asset_id.strip():
            raise ValueError("asset_registry key phai la chuoi khong rong")
        if not isinstance(entry, dict):
            raise ValueError(f"asset_registry[{asset_id!r}] phai la object")
        asset_type = entry.get("type", "lora")
        if not isinstance(asset_type, str) or not asset_type.strip():
            raise ValueError(f"asset_registry[{asset_id!r}].type khong hop le")
        filename = entry.get("filename")
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError(
                f"asset_registry[{asset_id!r}].filename phai la chuoi khong rong"
            )
        strength_model = entry.get("strength_model", 1.0)
        if not _is_number(strength_model):
            raise ValueError(
                f"asset_registry[{asset_id!r}].strength_model phai la so"
            )
        strength_clip = entry.get("strength_clip", 1.0)
        if not _is_number(strength_clip):
            raise ValueError(
                f"asset_registry[{asset_id!r}].strength_clip phai la so"
            )
        trigger_word = entry.get("trigger_word", "")
        if trigger_word is None:
            trigger_word = ""
        if not isinstance(trigger_word, str):
            raise ValueError(
                f"asset_registry[{asset_id!r}].trigger_word phai la chuoi"
            )
        normalized[asset_id] = {
            "type": asset_type,
            "filename": filename,
            "strength_model": float(strength_model),
            "strength_clip": float(strength_clip),
            "trigger_word": trigger_word,
        }
    return normalized


def load_asset_registry(path: str | Path | None = None) -> dict[str, dict]:
    """Load and validate an asset registry JSON file."""
    target = Path(path) if path is not None else DEFAULT_REGISTRY_PATH
    if not target.is_file():
        raise FileNotFoundError(f"khong tim thay asset registry: {target}")
    data = json.loads(target.read_text(encoding="utf-8"))
    return validate_asset_registry(data)


def extract_character_ids(characters: list | None) -> list[str]:
    """Extract deduplicated character IDs in order from dicts or strings."""
    if not characters:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in characters:
        cid = None
        if isinstance(item, str):
            cid = item.strip()
        elif isinstance(item, dict):
            raw = item.get("character_id")
            if isinstance(raw, str):
                cid = raw.strip()
        if cid and cid not in seen:
            seen.add(cid)
            result.append(cid)
    return result


def resolve_character_loras(
    characters: list | None,
    registry: dict[str, dict] | None = None,
) -> list[dict]:
    """Resolve character list against registry into ordered LoRA specs."""
    if not characters:
        return []
    reg = (
        validate_asset_registry(registry)
        if registry is not None
        else load_asset_registry()
    )
    loras: list[dict] = []
    for cid in extract_character_ids(characters):
        entry = reg.get(cid)
        if entry is None or entry.get("type") != "lora":
            continue
        loras.append({"character_id": cid, **entry})
    return loras


def load_characters_from_state(state_path: str | Path) -> list:
    """Read global_locks.characters from a sequence-state.json file."""
    target = Path(state_path)
    if not target.is_file():
        raise FileNotFoundError(f"khong tim thay sequence-state: {target}")
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"sequence-state phai la JSON object: {target}")
    locks = data.get("global_locks") or {}
    if not isinstance(locks, dict):
        raise ValueError(f"sequence-state.global_locks phai la object: {target}")
    chars = locks.get("characters") or []
    if not isinstance(chars, list):
        raise ValueError(
            f"sequence-state.global_locks.characters phai la list: {target}"
        )
    return chars


class AssetRegistry:
    """In-memory registry mapping character IDs to LoRA configurations."""

    def __init__(self, entries: dict[str, dict] | None = None) -> None:
        self._entries = (
            validate_asset_registry(entries) if entries is not None else {}
        )

    @classmethod
    def from_file(cls, path: str | Path | None = None) -> "AssetRegistry":
        """Load an AssetRegistry from a JSON file (default: examples/asset_registry.json)."""
        return cls(load_asset_registry(path))

    @property
    def entries(self) -> dict[str, dict]:
        return dict(self._entries)

    def get_lora_config(self, character_id: str | None) -> dict | None:
        """Return LoRA config for character_id, or None if not registered."""
        if not isinstance(character_id, str) or not character_id.strip():
            return None
        entry = self._entries.get(character_id.strip())
        if entry is None or entry.get("type") != "lora":
            return None
        return dict(entry)

    def resolve_characters(self, characters: list | None) -> list[dict]:
        """Resolve a list of character dicts/IDs into ordered LoRA specs."""
        return resolve_character_loras(characters, self._entries)
