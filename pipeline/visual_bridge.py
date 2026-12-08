"""Visual Continuity Bridge (v3.5.0): Last-frame extraction and I2V handoff injection."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def extract_last_frame(
    video_path: str | Path,
    output_image_path: str | Path,
) -> dict[str, str]:
    """Extract the final frame of an .mp4 video via ffmpeg and return sha256 metadata."""
    src = Path(video_path)
    dst = Path(output_image_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "ffmpeg",
        "-y",
        "-sseof",
        "-0.1",
        "-i",
        str(src),
        "-update",
        "1",
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg failed extracting last frame from {src} (exit {proc.returncode}): "
            f"{proc.stderr.strip()}"
        )
    if not dst.is_file():
        raise RuntimeError(f"ffmpeg succeeded but output image not found: {dst}")

    return {
        "image_path": str(dst),
        "sha256": _sha256_file(dst),
        "source_video": str(src),
    }


def _matches_target_shot(data: Any, target_shot_id: str | None) -> bool:
    if not target_shot_id or not isinstance(data, dict):
        return True
    shot_id = data.get("shot_id") or (data.get("global_scene_lock") or {}).get("shot_id")
    if not shot_id:
        return True
    return shot_id == target_shot_id


def _find_json_candidates(
    base_dir: Path,
    exact_name: str,
    glob_pattern: str,
) -> list[Path]:
    exact = base_dir / exact_name
    if exact.is_file():
        return [exact]
    return sorted(p for p in base_dir.glob(glob_pattern) if p.is_file())


def inject_visual_handoff(
    shot_payload_dir: str | Path,
    last_frame_info: dict[str, Any],
    target_shot_id: str | None = None,
    source_shot_id: str | None = None,
) -> list[str]:
    """Inject visual_handoff & init_image fields into the next shot's payloads/requests."""
    base_dir = Path(shot_payload_dir)
    if not base_dir.is_dir():
        raise FileNotFoundError(f"shot_payload_dir not found: {base_dir}")

    image_path = last_frame_info.get("image_path") or last_frame_info.get("init_image_path")
    if not image_path:
        raise ValueError("last_frame_info must include 'image_path'")
    sha256 = last_frame_info.get("sha256")
    src_shot = source_shot_id or last_frame_info.get("source_shot_id")

    updated_files: list[str] = []

    for rp_path in _find_json_candidates(base_dir, "render-payload.json", "*.render-payload.json"):
        data = _read_json(rp_path)
        if not _matches_target_shot(data, target_shot_id):
            continue
        data["visual_handoff"] = {
            "init_image_path": str(image_path),
            "source_shot_id": src_shot,
            "sha256": sha256,
        }
        _write_json(rp_path, data)
        updated_files.append(str(rp_path))

    for exact_name, pattern in (
        ("kling-request.json", "*.kling-request.json"),
        ("wan-request.json", "*.wan-request.json"),
    ):
        for req_path in _find_json_candidates(base_dir, exact_name, pattern):
            data = _read_json(req_path)
            if not _matches_target_shot(data, target_shot_id):
                continue
            data["image"] = str(image_path)
            data["init_image"] = str(image_path)
            data["reference_image"] = str(image_path)
            _write_json(req_path, data)
            updated_files.append(str(req_path))

    comfy_files = _find_json_candidates(base_dir, "comfyui.json", "*.comfyui.json")
    for comfy_path in comfy_files:
        if target_shot_id and len(comfy_files) > 1 and target_shot_id not in comfy_path.name:
            continue
        data = _read_json(comfy_path)
        if not isinstance(data, dict):
            continue
        changed = False
        for node in data.values():
            if isinstance(node, dict) and node.get("class_type") == "LoadImage":
                inputs = node.setdefault("inputs", {})
                if isinstance(inputs, dict):
                    inputs["image"] = str(image_path)
                    changed = True
        if changed:
            _write_json(comfy_path, data)
            updated_files.append(str(comfy_path))

    return updated_files
