#!/usr/bin/env python3
"""Verified Delivery Packager (v4.0.0).

Packages Multi-Scene Project or Single-Scene outputs into a standardized
delivery layout (``video/``, ``subtitles/``, ``reports/``, ``nle/``, ``social/``)
with SHA-256 checksums (``delivery-manifest.json`` & ``SHA256SUMS.txt``),
optional ``.zip`` archiving, and integrity verification.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

_SINGLE_FILE_SPECS: tuple[tuple[str, str, str], ...] = (
    # (relative source path, target subdir, category)
    ("master-film.mp4", "video", "video"),
    ("video/final-sequence.mp4", "video", "video"),
    ("master-subtitles.srt", "subtitles", "subtitles"),
    ("sequence-subtitles.srt", "subtitles", "subtitles"),
    ("project-report.json", "reports", "reports"),
    ("render-report.json", "reports", "reports"),
)

_DIR_SPECS: tuple[tuple[str, str, str], ...] = (
    # (relative source dir, target subdir, category)
    ("nle-export", "nle", "nle"),
    ("social", "social", "social"),
)

_PROJECT_INDICATORS = {"master-film.mp4", "master-subtitles.srt", "project-report.json"}


class DeliveryPackageError(Exception):
    """Raised when delivery packaging or verification cannot proceed."""


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_text(target_path: Path, text: str) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}-",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _copy_artifact(src_file: Path, dest_file: Path, rel_dest: str, category: str) -> dict:
    dest_file.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_file, dest_file)
    return {
        "path": rel_dest,
        "category": category,
        "size_bytes": dest_file.stat().st_size,
        "sha256": _compute_sha256(dest_file),
    }


def package_delivery(
    source_dir: str | Path,
    dest_dir: str | Path,
    create_zip: bool = False,
) -> dict:
    """Collect deliverables from ``source_dir`` into ``dest_dir`` with SHA-256 manifest."""
    src_root = Path(source_dir).resolve()
    if not src_root.is_dir():
        raise DeliveryPackageError(f"Source directory not found: {src_root}")

    dest_root = Path(dest_dir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    artifacts: list[dict] = []
    seen_targets: set[str] = set()
    is_project = False

    for rel_src, target_subdir, category in _SINGLE_FILE_SPECS:
        src_file = src_root / rel_src
        if not src_file.is_file():
            continue
        if rel_src in _PROJECT_INDICATORS:
            is_project = True
        rel_dest = f"{target_subdir}/{src_file.name}"
        if rel_dest in seen_targets:
            continue
        seen_targets.add(rel_dest)
        artifacts.append(_copy_artifact(src_file, dest_root / rel_dest, rel_dest, category))

    for rel_dir, target_subdir, category in _DIR_SPECS:
        src_sub = src_root / rel_dir
        if not src_sub.is_dir():
            continue
        for item in sorted(src_sub.rglob("*")):
            if not item.is_file():
                continue
            rel_inside = item.relative_to(src_sub).as_posix()
            rel_dest = f"{target_subdir}/{rel_inside}"
            if rel_dest in seen_targets:
                continue
            seen_targets.add(rel_dest)
            artifacts.append(_copy_artifact(item, dest_root / rel_dest, rel_dest, category))

    artifacts.sort(key=lambda a: a["path"])
    package_type = "multi_scene_project" if is_project else "single_scene"
    total_bytes = sum(a["size_bytes"] for a in artifacts)

    sums_text = "".join(f"{a['sha256']}  {a['path']}\n" for a in artifacts)
    _atomic_write_text(dest_root / "SHA256SUMS.txt", sums_text)

    zip_path_str: str | None = None
    zip_target = Path(f"{dest_root}.zip")

    manifest = {
        "schema_version": "1.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "package_type": package_type,
        "source_dir": str(src_root),
        "dest_dir": str(dest_root),
        "artifact_count": len(artifacts),
        "total_bytes": total_bytes,
        "zip_path": str(zip_target) if create_zip else None,
        "artifacts": artifacts,
    }
    _atomic_write_text(
        dest_root / "delivery-manifest.json",
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
    )

    if create_zip:
        with zipfile.ZipFile(zip_target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(dest_root.rglob("*")):
                if item.is_file():
                    zf.write(item, arcname=item.relative_to(dest_root.parent).as_posix())
        zip_path_str = str(zip_target)
        manifest["zip_path"] = zip_path_str

    return manifest


def verify_delivery_package(package_dir: str | Path) -> dict:
    """Verify existence and SHA-256 integrity of every artifact in ``delivery-manifest.json``."""
    pkg_root = Path(package_dir).resolve()
    if not pkg_root.is_dir():
        raise DeliveryPackageError(f"Package directory not found: {pkg_root}")

    manifest_path = pkg_root / "delivery-manifest.json"
    if not manifest_path.is_file():
        return {
            "status": "FAIL",
            "checked_count": 0,
            "missing": ["delivery-manifest.json"],
            "corrupted": [],
            "package_dir": str(pkg_root),
        }

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DeliveryPackageError(f"Invalid delivery-manifest.json: {exc}") from exc

    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise DeliveryPackageError("delivery-manifest.json 'artifacts' must be a list")

    missing: list[str] = []
    corrupted: list[str] = []

    for art in artifacts:
        rel_path = art.get("path", "")
        expected_sha = art.get("sha256", "")
        target = pkg_root / rel_path
        if not rel_path or not target.is_file():
            missing.append(rel_path)
            continue
        actual_sha = _compute_sha256(target)
        if actual_sha != expected_sha:
            corrupted.append(rel_path)

    status = "PASS" if not missing and not corrupted else "FAIL"
    return {
        "status": status,
        "checked_count": len(artifacts),
        "missing": missing,
        "corrupted": corrupted,
        "package_dir": str(pkg_root),
    }
