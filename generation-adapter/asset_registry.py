#!/usr/bin/env python3
"""Asset Registry: character ID -> LoRA asset mapping for ComfyUI workflows."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REGISTRY_PATH = (
    Path(__file__).resolve().parent / "examples" / "asset_registry.json"
)
VALID_ASSET_TYPES = ("character", "prop", "environment")


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _normalize_entry(asset_id: str, entry: dict) -> dict:
    if not isinstance(asset_id, str) or not asset_id.strip():
        raise ValueError("asset_registry key phai la chuoi khong rong")
    if not isinstance(entry, dict):
        raise ValueError(f"asset_registry[{asset_id!r}] phai la object")

    raw_asset_type = entry.get("asset_type")
    if raw_asset_type is None:
        upper_id = asset_id.strip().upper()
        if upper_id.startswith("PROP_"):
            asset_type = "prop"
        elif upper_id.startswith("ENV_"):
            asset_type = "environment"
        else:
            asset_type = "character"
    else:
        if not isinstance(raw_asset_type, str) or raw_asset_type.strip() not in VALID_ASSET_TYPES:
            raise ValueError(
                f"asset_registry[{asset_id!r}].asset_type phai la 'character', 'prop' hoac 'environment'"
            )
        asset_type = raw_asset_type.strip()

    raw_type = entry.get("type")
    raw_lora = entry.get("lora_filename")
    if raw_lora is None:
        raw_lora = entry.get("filename")

    is_legacy_lora_only = (
        raw_type == "lora"
        and "asset_type" not in entry
        and "reference_image_path" not in entry
        and "display_name" not in entry
        and "trigger_word" not in entry
        and "lora_filename" not in entry
    )
    if is_legacy_lora_only:
        if not isinstance(raw_lora, str) or not raw_lora.strip():
            raise ValueError(
                f"asset_registry[{asset_id!r}].filename phai la chuoi khong rong"
            )
    if raw_lora is None:
        lora_filename = ""
    elif not isinstance(raw_lora, str):
        raise ValueError(
            f"asset_registry[{asset_id!r}].lora_filename phai la chuoi"
        )
    else:
        lora_filename = raw_lora.strip()

    if raw_type is None:
        kind = "lora" if lora_filename else "reference"
    else:
        if not isinstance(raw_type, str) or not raw_type.strip():
            raise ValueError(f"asset_registry[{asset_id!r}].type khong hop le")
        kind = raw_type.strip()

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

    display_name = entry.get("display_name")
    if display_name is None or (isinstance(display_name, str) and not display_name.strip()):
        display_name = asset_id.strip()
    elif not isinstance(display_name, str):
        raise ValueError(
            f"asset_registry[{asset_id!r}].display_name phai la chuoi"
        )
    else:
        display_name = display_name.strip()

    ref_img = entry.get("reference_image_path")
    if ref_img is not None:
        if not isinstance(ref_img, str):
            raise ValueError(
                f"asset_registry[{asset_id!r}].reference_image_path phai la chuoi hoac null"
            )
        ref_img = ref_img.strip() or None

    description = entry.get("description", "")
    if description is None:
        description = ""
    if not isinstance(description, str):
        raise ValueError(
            f"asset_registry[{asset_id!r}].description phai la chuoi"
        )

    lighting_hint = entry.get("lighting_hint", "")
    if lighting_hint is None:
        lighting_hint = ""
    if not isinstance(lighting_hint, str):
        raise ValueError(
            f"asset_registry[{asset_id!r}].lighting_hint phai la chuoi"
        )

    norm_out = {
        "asset_id": asset_id.strip(),
        "asset_type": asset_type,
        "display_name": display_name,
        "description": description.strip(),
        "lighting_hint": lighting_hint.strip(),
        "reference_image_path": ref_img,
        "type": kind,
        "filename": lora_filename,
        "lora_filename": lora_filename,
        "strength_model": float(strength_model),
        "strength_clip": float(strength_clip),
        "trigger_word": trigger_word,
    }
    render_mode = entry.get("render_mode")
    if isinstance(render_mode, str) and render_mode.strip():
        norm_out["render_mode"] = render_mode.strip()

    model_3d_path = entry.get("model_3d_path")
    if model_3d_path is not None:
        if not isinstance(model_3d_path, str):
            raise ValueError(
                f"asset_registry[{asset_id!r}].model_3d_path phai la chuoi hoac null"
            )
        if model_3d_path.strip():
            norm_out["model_3d_path"] = model_3d_path.strip()

    model_3d_provider = entry.get("model_3d_provider")
    if model_3d_provider is not None:
        if not isinstance(model_3d_provider, str):
            raise ValueError(
                f"asset_registry[{asset_id!r}].model_3d_provider phai la chuoi hoac null"
            )
        if model_3d_provider.strip():
            norm_out["model_3d_provider"] = model_3d_provider.strip()

    model_3d_stats = entry.get("model_3d_stats")
    if model_3d_stats is not None:
        if not isinstance(model_3d_stats, dict):
            raise ValueError(
                f"asset_registry[{asset_id!r}].model_3d_stats phai la dict hoac null"
            )
        norm_out["model_3d_stats"] = {
            "vertex_count": int(model_3d_stats.get("vertex_count", 0)),
            "triangle_count": int(model_3d_stats.get("triangle_count", 0)),
            "file_size_bytes": int(model_3d_stats.get("file_size_bytes", 0)),
        }
    return norm_out


def validate_asset_registry(registry) -> dict[str, dict]:
    """Validate and normalize an asset registry dict."""
    if not isinstance(registry, dict):
        raise ValueError(
            f"asset_registry phai la JSON object, got {type(registry).__name__}"
        )
    normalized: dict[str, dict] = {}
    for asset_id, entry in registry.items():
        norm = _normalize_entry(asset_id, entry)
        normalized[norm["asset_id"]] = norm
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
    """In-memory and file-backed registry mapping asset IDs to reference & LoRA configs."""

    def __init__(
        self,
        entries: dict[str, dict] | None = None,
        path: str | Path | None = None,
    ) -> None:
        self._entries = (
            validate_asset_registry(entries) if entries is not None else {}
        )
        self._path = Path(path) if path is not None else None

    @classmethod
    def from_file(cls, path: str | Path | None = None) -> "AssetRegistry":
        """Load an AssetRegistry from a JSON file (default: examples/asset_registry.json)."""
        target = Path(path) if path is not None else DEFAULT_REGISTRY_PATH
        return cls(load_asset_registry(target), path=target)

    @property
    def entries(self) -> dict[str, dict]:
        return dict(self._entries)

    def _save_atomic(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._entries, indent=2, ensure_ascii=False) + "\n"
        tmp_fd, tmp_name = tempfile.mkstemp(
            prefix=".asset_registry_",
            suffix=".tmp",
            dir=str(self._path.parent),
        )
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self._path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def list_assets(self, asset_type: str | None = None) -> list[dict]:
        """Return registered assets as a list of dicts, optionally filtered by asset_type."""
        if asset_type is not None:
            if not isinstance(asset_type, str) or asset_type.strip() not in VALID_ASSET_TYPES:
                raise ValueError(
                    f"asset_type phai la 'character', 'prop' hoac 'environment', got {asset_type!r}"
                )
            target_type = asset_type.strip()
            return [
                dict(entry)
                for entry in self._entries.values()
                if entry.get("asset_type") == target_type
            ]
        return [dict(entry) for entry in self._entries.values()]

    def get_asset(self, asset_id: str | None) -> dict | None:
        """Return a single asset entry by asset_id, or None."""
        if not isinstance(asset_id, str) or not asset_id.strip():
            return None
        entry = self._entries.get(asset_id.strip())
        return dict(entry) if entry is not None else None

    def upsert_asset(self, asset_id: str, data: dict) -> dict:
        """Insert or update an asset and persist atomically if backed by a file."""
        if not isinstance(asset_id, str) or not asset_id.strip():
            raise ValueError("asset_id phai la chuoi khong rong")
        if not isinstance(data, dict):
            raise ValueError("data phai la dict")
        aid = asset_id.strip()
        merged = dict(self._entries.get(aid, {}))
        merged.update(data)
        # Keep filename and lora_filename synchronized on update
        if "lora_filename" in data and "filename" not in data:
            merged["filename"] = data["lora_filename"]
        elif "filename" in data and "lora_filename" not in data:
            merged["lora_filename"] = data["filename"]
        normalized = _normalize_entry(aid, merged)
        self._entries[aid] = normalized
        self._save_atomic()
        return dict(normalized)

    def delete_asset(self, asset_id: str) -> bool:
        """Delete an asset from the registry and persist atomically."""
        if not isinstance(asset_id, str) or not asset_id.strip():
            return False
        aid = asset_id.strip()
        if aid not in self._entries:
            return False
        del self._entries[aid]
        self._save_atomic()
        return True

    def get_reference_image(self, asset_id: str | None) -> str | None:
        """Return existing reference image path on disk for asset_id, or None."""
        if not isinstance(asset_id, str) or not asset_id.strip():
            return None
        entry = self._entries.get(asset_id.strip())
        if not entry:
            return None
        ref = entry.get("reference_image_path")
        if not ref:
            return None
        ref_path = Path(ref)
        candidates = []
        if ref_path.is_absolute():
            candidates.append(ref_path)
        else:
            candidates.append(REPO_ROOT / ref_path)
            if self._path is not None:
                candidates.append(self._path.parent / ref_path)
            candidates.append(ref_path)
        for cand in candidates:
            if cand.is_file():
                return str(cand)
        return None

    def get_3d_model(self, asset_id: str | None) -> str | None:
        """Return existing 3D .glb model path on disk for asset_id, or None."""
        if not isinstance(asset_id, str) or not asset_id.strip():
            return None
        entry = self._entries.get(asset_id.strip())
        if not entry:
            return None
        m3d = entry.get("model_3d_path")
        if not m3d:
            return None
        m3d_path = Path(m3d)
        candidates = []
        if m3d_path.is_absolute():
            candidates.append(m3d_path)
        else:
            candidates.append(REPO_ROOT / m3d_path)
            if self._path is not None:
                candidates.append(self._path.parent / m3d_path)
            candidates.append(m3d_path)
        for cand in candidates:
            if cand.is_file():
                return str(cand)
        return None

    def get_lora_config(self, character_id: str | None) -> dict | None:
        """Return LoRA config for character_id, or None if not registered."""
        if not isinstance(character_id, str) or not character_id.strip():
            return None
        entry = self._entries.get(character_id.strip())
        if entry is None or entry.get("type") != "lora" or not entry.get("filename"):
            return None
        return dict(entry)

    def resolve_characters(self, characters: list | None) -> list[dict]:
        """Resolve a list of character dicts/IDs into ordered LoRA specs."""
        return resolve_character_loras(characters, self._entries)

    def sync_environment_to_state(
        self, state_path: str | Path, environment_id: str
    ) -> dict:
        """Sync an environment asset into global_locks of a sequence-state.json file."""
        target = Path(state_path)
        if not target.is_file():
            raise FileNotFoundError(f"khong tim thay sequence-state: {target}")
        aid = str(environment_id or "").strip()
        if not aid:
            raise ValueError("environment_id phai la chuoi khong rong")
        entry = self.get_asset(aid)
        if entry is None:
            raise KeyError(f"khong tim thay environment asset: {aid}")
        if entry.get("asset_type") != "environment":
            raise ValueError(f"asset {aid!r} khong phai loai 'environment'")

        state = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError(f"sequence-state phai la JSON object: {target}")
        locks = state.setdefault("global_locks", {})
        if not isinstance(locks, dict):
            raise ValueError(f"sequence-state.global_locks phai la object: {target}")

        ref_path = self.get_reference_image(aid) or entry.get("reference_image_path")
        locks["environment_id"] = aid
        locks["environment_reference_image"] = ref_path

        payload = json.dumps(state, indent=2, ensure_ascii=False) + "\n"
        tmp_fd, tmp_name = tempfile.mkstemp(
            prefix=".sequence_state_",
            suffix=".tmp",
            dir=str(target.parent),
        )
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, target)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        return state
