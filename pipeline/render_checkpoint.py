#!/usr/bin/env python3
"""Render Checkpoint Manager: atomic resumable state for cloud rendering (v3.7.0).

Manages ``render-checkpoint.json`` so interrupted cloud render sessions
(BUDGET_EXCEEDED, HTTP 503/timeout, or manual stop) can resume from the
exact incomplete shot without re-rendering unchanged completed shots.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_CHECKPOINT_NAME = "render-checkpoint.json"
REUSABLE_STATUSES = frozenset({"COMPLETED", "PASS"})


def compute_file_sha256(file_path: str | Path) -> str:
    """Compute hex SHA-256 digest of a file using chunked reads."""
    h = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _empty_state() -> dict:
    return {
        "version": "1.0",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total_spent_usd": 0.0,
        "shots": {},
    }


class CheckpointManager:
    """Thread-safe, atomic manager for ``render-checkpoint.json``."""

    def __init__(self, checkpoint_path: str | Path) -> None:
        self.checkpoint_path = Path(checkpoint_path)
        self._lock = threading.Lock()
        self._data = self._load()

    def _load(self) -> dict:
        if not self.checkpoint_path.is_file():
            return _empty_state()
        try:
            with open(self.checkpoint_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("shots"), dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return _empty_state()

    def _save_locked(self) -> None:
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".render-checkpoint-",
            suffix=".tmp",
            dir=str(self.checkpoint_path.parent),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.checkpoint_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    @staticmethod
    def compute_payload_hash(payload_dict: dict) -> str:
        """Compute canonical SHA-256 hash of a shot payload (sorted keys)."""
        canonical = json.dumps(
            payload_dict,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @property
    def total_spent_usd(self) -> float:
        with self._lock:
            return float(self._data.get("total_spent_usd") or 0.0)

    def get_shot(self, shot_id: str) -> dict | None:
        with self._lock:
            entry = self._data.get("shots", {}).get(shot_id)
            return dict(entry) if isinstance(entry, dict) else None

    def get_summary(self) -> dict:
        """Return checkpoint summary for CLI / Web Studio inspection."""
        with self._lock:
            shots = self._data.get("shots", {})
            completed = [
                sid
                for sid, info in shots.items()
                if str(info.get("status", "")).upper() in REUSABLE_STATUSES
            ]
            pending = [
                sid
                for sid, info in shots.items()
                if str(info.get("status", "")).upper() not in REUSABLE_STATUSES
            ]
            return {
                "exists": self.checkpoint_path.is_file(),
                "checkpoint_path": str(self.checkpoint_path),
                "completed_shots": completed,
                "pending_shots": pending,
                "total_spent_usd": round(float(self._data.get("total_spent_usd") or 0.0), 6),
                "updated_at": self._data.get("updated_at"),
            }

    def record_shot(
        self,
        shot_id: str,
        status: str,
        payload_hash: str,
        video_path: str | Path | None = None,
        video_sha256: str | None = None,
        qa_status: str | None = None,
        last_frame_info: dict | None = None,
        spent_usd: float = 0.0,
        engine_used: str | None = None,
        fallback_triggered: bool = False,
    ) -> dict:
        """Record a shot's status and atomically persist ``render-checkpoint.json``."""
        v_path_str = str(video_path) if video_path is not None else None
        resolved_sha = video_sha256
        if resolved_sha is None and v_path_str and Path(v_path_str).is_file():
            resolved_sha = compute_file_sha256(v_path_str)

        now = datetime.now(timezone.utc).isoformat()
        entry = {
            "shot_id": shot_id,
            "status": str(status),
            "payload_hash": str(payload_hash),
            "video_path": v_path_str,
            "video_sha256": resolved_sha,
            "qa_status": qa_status,
            "last_frame_info": last_frame_info,
            "spent_usd": round(float(spent_usd or 0.0), 6),
            "engine_used": engine_used,
            "fallback_triggered": bool(fallback_triggered),
            "updated_at": now,
        }
        with self._lock:
            shots = self._data.setdefault("shots", {})
            shots[shot_id] = entry
            self._data["total_spent_usd"] = round(
                sum(float(s.get("spent_usd") or 0.0) for s in shots.values()),
                6,
            )
            self._data["updated_at"] = now
            self._save_locked()
            return dict(entry)

    def can_reuse_shot(self, shot_id: str, expected_payload_hash: str) -> bool:
        """Return True iff shot completed, payload hash matches, and video SHA-256 verifies."""
        with self._lock:
            entry = self._data.get("shots", {}).get(shot_id)
            if not isinstance(entry, dict):
                return False
            if str(entry.get("status", "")).upper() not in REUSABLE_STATUSES:
                return False
            if entry.get("payload_hash") != expected_payload_hash:
                return False
            video_path = entry.get("video_path")
            expected_vid_sha = entry.get("video_sha256")
            if not video_path or not expected_vid_sha:
                return False
        vp = Path(video_path)
        if not vp.is_file():
            return False
        try:
            actual_sha = compute_file_sha256(vp)
        except OSError:
            return False
        return actual_sha == expected_vid_sha

    def clear(self) -> bool:
        """Remove the checkpoint file and reset in-memory state."""
        with self._lock:
            existed = self.checkpoint_path.is_file()
            self._data = _empty_state()
            self.checkpoint_path.unlink(missing_ok=True)
            return existed
