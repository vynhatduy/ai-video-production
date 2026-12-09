#!/usr/bin/env python3
"""Lightweight Local Web Studio HTTP Server (v2.1.0).

Uses Python stdlib ``http.server.ThreadingHTTPServer`` to expose:
- ``GET  /api/state``         -> current sequence-state.json
- ``GET  /api/preview``       -> timeline/canvas/audio payload from html_preview_generator
- ``POST /api/patch``         -> apply Domain Patch Operations via Safety Loop
- ``POST /api/undo``          -> restore previous state snapshot
- ``POST /api/redo``          -> restore undone state snapshot
- ``POST /api/chat``          -> parse natural language edit request via chat_agent
- ``POST /api/render``        -> start background ComfyUI + FFmpeg render job
- ``GET  /api/render-status`` -> poll render job progress
- ``GET  /api/render-video``  -> stream rendered MP4 video
- ``GET  /`` & ``/static/*`` -> serve studio/static/
"""
from __future__ import annotations

import base64
import binascii
import copy
import importlib.util
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

REPO = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO / "studio" / "static"
STATE_MANAGER_PATH = REPO / "pipeline" / "state_manager.py"
PATCH_ENGINE_PATH = REPO / "pipeline" / "patch_engine.py"
PREVIEW_GEN_PATH = REPO / "generation-adapter" / "html_preview_generator.py"
AUDIO_ENGINE_PATH = REPO / "pipeline" / "audio_engine.py"
CHAT_AGENT_PATH = REPO / "studio" / "chat_agent.py"
CONFIG_MANAGER_PATH = REPO / "studio" / "config_manager.py"
COMFYUI_EXPORTER_PATH = REPO / "generation-adapter" / "drivers" / "comfyui_exporter.py"
FFMPEG_RENDERER_PATH = REPO / "pipeline" / "ffmpeg_local_renderer.py"
RENDER_EXECUTOR_PATH = REPO / "pipeline" / "render_executor.py"
RENDER_CHECKPOINT_PATH = REPO / "pipeline" / "render_checkpoint.py"
COST_ESTIMATOR_PATH = REPO / "pipeline" / "cost_estimator.py"
DELIVERY_PACKAGER_PATH = REPO / "pipeline" / "delivery_packager.py"
SCRIPT_GENERATOR_PATH = REPO / "prompt-library" / "script_generator.py"
SCENE_COMPOSER_PATH = REPO / "composer" / "scene_composer.py"
ASSET_REGISTRY_MODULE_PATH = REPO / "generation-adapter" / "asset_registry.py"
ASSET_GENERATOR_MODULE_PATH = REPO / "generation-adapter" / "asset_generator.py"
MESH_GENERATOR_MODULE_PATH = REPO / "generation-adapter" / "mesh_generator.py"
FRAME_COMPOSITOR_MODULE_PATH = REPO / "generation-adapter" / "frame_compositor.py"
DEFAULT_ASSET_REGISTRY_PATH = REPO / "generation-adapter" / "examples" / "asset_registry.json"
DEFAULT_ASSETS_DIR = REPO / "studio" / "assets"
MAX_ASSET_IMAGE_BYTES = 8 * 1024 * 1024
ALLOWED_ASSET_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
ASSET_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")

VALID_THEMES = (
    "cinematic-atmospheric",
    "commercial-product",
    "dynamic-action",
    "indoor-lifestyle",
)

SUPPORTED_ENGINES = ("local_comfyui", "cloud_openai", "cloud_kling", "cloud_wan")
CLOUD_ENGINES = {
    "cloud_openai": ("openai_sora", "OPENAI_API_KEY"),
    "cloud_kling": ("kling", "KLING_API_KEY"),
    "cloud_wan": ("wan", "WAN_API_KEY"),
}


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class StudioSession:
    """Thread-safe in-memory state + undo/redo snapshots backed by disk."""

    def __init__(
        self,
        state_path: str | Path,
        render_runner=None,
        asset_registry_path: str | Path | None = None,
        assets_dir: str | Path | None = None,
    ) -> None:
        input_path = Path(state_path).resolve()
        if not input_path.is_file():
            raise FileNotFoundError(f"Sequence state or project manifest not found: {input_path}")
        raw = json.loads(input_path.read_text(encoding="utf-8"))
        is_project = (
            isinstance(raw, dict)
            and isinstance(raw.get("scenes"), list)
            and "project_id" in raw
            and "tracks" not in raw
        )
        if is_project:
            self.mode = "project"
            self.project_path: Path | None = input_path
            self.project_dir: Path | None = input_path.parent
            self.project_data: dict | None = raw
            self.project_scenes: list[dict] = self._resolve_project_scenes(raw)
            first_ready = next((s for s in self.project_scenes if s["state_available"]), None)
            if first_ready is None:
                raise FileNotFoundError(
                    f"No scene with sequence-state.json found in project: {input_path}"
                )
            self.active_scene_id: str | None = first_ready["scene_id"]
            self.state_path = Path(first_ready["state_path"])
            self.state_dir = self.state_path.parent
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        else:
            self.mode = "single_scene"
            self.project_path = None
            self.project_dir = None
            self.project_data = None
            self.project_scenes = []
            self.state_path = input_path
            self.state_dir = input_path.parent
            self.state = raw
            self.active_scene_id = self.state.get("sequence_id")

        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self._lock = threading.Lock()
        self.render_jobs: dict[str, dict] = {}
        self.latest_render_job_id: str | None = None
        self._render_runner = render_runner or self._default_render_runner
        self.asset_registry_path = (
            Path(asset_registry_path).resolve()
            if asset_registry_path is not None
            else DEFAULT_ASSET_REGISTRY_PATH
        )
        self.assets_dir = (
            Path(assets_dir).resolve()
            if assets_dir is not None
            else DEFAULT_ASSETS_DIR
        )
        self.staging_dir = (self.assets_dir.parent / "staging").resolve()
        self.drafts_dir = (self.assets_dir / "_drafts").resolve()
        self.assets_3d_dir = (self.assets_dir / "3d").resolve()
        self.asset_drafts: dict[str, dict] = {}

    def _resolve_scene_state_path(self, scene: dict) -> Path | None:
        scene_id = str(scene.get("scene_id", ""))
        source_type = str(scene.get("source_type", ""))
        source_path_str = str(scene.get("source_path", ""))
        candidates: list[Path] = []
        if source_path_str:
            cand = Path(source_path_str)
            if cand.is_absolute():
                resolved = cand
            else:
                rel_proj = (self.project_dir / cand).resolve() if self.project_dir else cand.resolve()
                rel_repo = (REPO / cand).resolve()
                resolved = rel_proj if rel_proj.exists() else (rel_repo if rel_repo.exists() else rel_proj)
            if source_type == "state":
                candidates.append(resolved)
            elif source_type == "manifest":
                candidates.append(resolved.parent / "sequence-state.json")
            elif source_type == "script":
                candidates.append(resolved.parent / "sequence-state.json")
        if self.project_dir and scene_id:
            candidates.append(self.project_dir / "scenes" / scene_id / "sequence-state.json")
        for p in candidates:
            if p.is_file():
                return p.resolve()
        return None

    def _resolve_project_scenes(self, project_data: dict) -> list[dict]:
        scenes = sorted(project_data.get("scenes", []), key=lambda s: int(s.get("order", 0)))
        resolved_list: list[dict] = []
        for scene in scenes:
            st_path = self._resolve_scene_state_path(scene)
            resolved_list.append(
                {
                    "scene_id": scene["scene_id"],
                    "order": int(scene.get("order", 0)),
                    "state_available": st_path is not None,
                    "state_path": str(st_path) if st_path is not None else None,
                }
            )
        return resolved_list

    def _load_project_status_map(self) -> tuple[dict[str, str], float, float | None]:
        status_by_scene: dict[str, str] = {}
        total_spent = 0.0
        remaining: float | None = None
        if not self.project_dir:
            return status_by_scene, total_spent, remaining
        report_path = self.project_dir / "project-report.json"
        cp_path = self.project_dir / "project-checkpoint.json"
        if report_path.is_file():
            try:
                rep = json.loads(report_path.read_text(encoding="utf-8"))
                total_spent = float(rep.get("total_spent_usd", 0.0) or 0.0)
                if rep.get("remaining_budget_usd") is not None:
                    remaining = float(rep["remaining_budget_usd"])
                for sc in rep.get("scenes", []):
                    if isinstance(sc, dict) and sc.get("scene_id"):
                        status_by_scene[sc["scene_id"]] = str(sc.get("status", "UNKNOWN"))
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                pass
        elif cp_path.is_file():
            try:
                cp = json.loads(cp_path.read_text(encoding="utf-8"))
                total_spent = float(cp.get("total_spent_usd", 0.0) or 0.0)
                for sid, sc in (cp.get("scenes") or {}).items():
                    if isinstance(sc, dict):
                        status_by_scene[sid] = str(sc.get("status", "UNKNOWN"))
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                pass
        return status_by_scene, total_spent, remaining

    def get_project_info(self) -> dict:
        with self._lock:
            if self.mode != "project" or not self.project_data:
                return {
                    "mode": "single_scene",
                    "project_id": None,
                    "project_name": None,
                    "active_scene_id": self.state.get("sequence_id"),
                    "scenes": [],
                    "project_budget_usd": None,
                    "total_spent_usd": 0.0,
                    "remaining_budget_usd": None,
                }
            status_map, total_spent, rem_from_report = self._load_project_status_map()
            budget = self.project_data.get("project_budget_usd")
            budget_val = float(budget) if budget is not None else None
            if rem_from_report is not None:
                remaining_val = rem_from_report
            elif budget_val is not None:
                remaining_val = round(budget_val - total_spent, 6)
            else:
                remaining_val = None
            scenes_out = []
            for sc in self.project_scenes:
                sid = sc["scene_id"]
                default_status = "READY" if sc["state_available"] else "PENDING"
                scenes_out.append(
                    {
                        "scene_id": sid,
                        "order": sc["order"],
                        "status": status_map.get(sid, default_status),
                        "state_available": sc["state_available"],
                    }
                )
            return {
                "mode": "project",
                "project_id": self.project_data.get("project_id"),
                "project_name": self.project_data.get("project_name"),
                "active_scene_id": self.active_scene_id,
                "scenes": scenes_out,
                "project_budget_usd": budget_val,
                "total_spent_usd": total_spent,
                "remaining_budget_usd": remaining_val,
            }

    def select_scene(self, scene_id: str) -> dict:
        with self._lock:
            if self.mode != "project":
                raise ValueError("Server is not running in project mode")
            target = next((s for s in self.project_scenes if s["scene_id"] == scene_id), None)
            if target is None:
                raise ValueError(f"Unknown scene_id: {scene_id}")
            if not target["state_available"] or not target["state_path"]:
                raise ValueError(f"Scene {scene_id} has no available sequence-state.json")
            st_path = Path(target["state_path"])
            if not st_path.is_file():
                raise ValueError(f"Scene state file not found: {st_path}")
            self.active_scene_id = scene_id
            self.state_path = st_path
            self.state_dir = st_path.parent
            self.state = json.loads(st_path.read_text(encoding="utf-8"))
            self.undo_stack.clear()
            self.redo_stack.clear()
            return {
                "status": "ok",
                "active_scene_id": self.active_scene_id,
                "state": copy.deepcopy(self.state),
            }

    def package_project(
        self,
        dest_dir: str | Path | None = None,
        create_zip: bool = True,
        source_dir: str | Path | None = None,
    ) -> dict:
        dp = _load("delivery_packager", DELIVERY_PACKAGER_PATH)
        with self._lock:
            src = (
                Path(source_dir)
                if source_dir
                else (self.project_dir if self.mode == "project" and self.project_dir else self.state_dir)
            )
            dest = Path(dest_dir) if dest_dir else (src / "delivery-package")
        return dp.package_delivery(src, dest, create_zip=create_zip)

    def _next_scene_id(self) -> str:
        composer_out = REPO / "composer" / "output"
        max_num = 0
        if composer_out.is_dir():
            for item in composer_out.iterdir():
                if item.is_dir() and item.name.startswith("SCENE_"):
                    suffix = item.name[len("SCENE_"):]
                    if suffix.isdigit():
                        max_num = max(max_num, int(suffix))
        candidate = max_num + 1
        while (composer_out / f"SCENE_{candidate:03d}").exists():
            candidate += 1
        return f"SCENE_{candidate:03d}"

    def create_scene(
        self,
        prompt: str,
        theme: str | None = None,
        scene_name: str | None = None,
    ) -> dict:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("'prompt' must be a non-empty string")
        clean_theme = theme.strip() if isinstance(theme, str) and theme.strip() else None
        if clean_theme is not None and clean_theme not in VALID_THEMES:
            raise ValueError(f"Unsupported theme: {clean_theme!r}. Must be one of {VALID_THEMES}")

        script_gen = _load("script_generator", SCRIPT_GENERATOR_PATH)
        composer = _load("scene_composer", SCENE_COMPOSER_PATH)
        audio_mod = _load("audio_engine", AUDIO_ENGINE_PATH)

        scene_id = self._next_scene_id()
        out_dir = REPO / "composer" / "output" / scene_id
        out_dir.mkdir(parents=True, exist_ok=True)
        script_path = out_dir / "scene-script.json"

        script = script_gen.generate_script_from_prompt(
            prompt.strip(),
            output_script_path=script_path,
            scene_id=scene_id,
        )
        if isinstance(scene_name, str) and scene_name.strip():
            script["scene_name"] = scene_name.strip()
            script_path.write_text(
                json.dumps(script, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

        composer.compose_scene(
            script_path,
            output_dir=out_dir,
            model="both",
            theme=clean_theme,
        )
        state_path = (out_dir / "sequence-state.json").resolve()
        if not state_path.is_file():
            raise RuntimeError(f"compose_scene did not produce {state_path}")
        audio_mod.synthesize_sequence_audio(state_path, output_dir=out_dir, write_state=True)
        new_state = json.loads(state_path.read_text(encoding="utf-8"))

        with self._lock:
            self.mode = "single_scene"
            self.project_path = None
            self.project_dir = None
            self.project_data = None
            self.project_scenes = []
            self.state_path = state_path
            self.state_dir = out_dir.resolve()
            self.state = new_state
            self.active_scene_id = new_state.get("sequence_id") or scene_id
            self.undo_stack = []
            self.redo_stack = []

        rel_path = str(state_path.relative_to(REPO.resolve()))
        return {
            "status": "ok",
            "scene_id": self.active_scene_id,
            "state_path": rel_path,
            "shot_count": len(new_state.get("tracks", {}).get("shots", [])),
            "duration_sec": float(new_state.get("total_duration_sec", 0.0)),
            "parser_mode": script.get("parser_mode", "rule_based"),
            "templates_used": [s.get("template") for s in script.get("shots", []) if s.get("template")],
        }

    def list_scenes(self) -> dict:
        repo_resolved = REPO.resolve()
        search_roots = [
            ("composer/output", repo_resolved / "composer" / "output"),
            ("pipeline/output", repo_resolved / "pipeline" / "output"),
        ]
        found: list[dict] = []
        seen: set[Path] = set()
        with self._lock:
            active_resolved = self.state_path.resolve()

        for source_label, root in search_roots:
            if not root.is_dir():
                continue
            candidates = [root / "sequence-state.json"]
            for sub in sorted(root.iterdir()):
                if sub.is_dir():
                    candidates.append(sub / "sequence-state.json")
            for cand in candidates:
                if not cand.is_file():
                    continue
                resolved = cand.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                try:
                    data = json.loads(resolved.read_text(encoding="utf-8"))
                    if not isinstance(data, dict) or "tracks" not in data:
                        continue
                except Exception:  # noqa: BLE001
                    continue
                rel = str(resolved.relative_to(repo_resolved))
                found.append({
                    "scene_id": data.get("sequence_id") or resolved.parent.name,
                    "scene_name": data.get("scene_name") or data.get("sequence_id") or resolved.parent.name,
                    "theme": data.get("active_theme") or data.get("theme") or "cinematic-atmospheric",
                    "state_path": rel,
                    "shot_count": len(data.get("tracks", {}).get("shots", [])),
                    "duration_sec": float(data.get("total_duration_sec", 0.0)),
                    "source": source_label,
                    "active": resolved == active_resolved,
                })

        active_rel = (
            str(active_resolved.relative_to(repo_resolved))
            if repo_resolved in active_resolved.parents
            else str(active_resolved)
        )
        return {"scenes": found, "active_state_path": active_rel}

    def load_scene(self, state_path_str: str) -> dict:
        if not isinstance(state_path_str, str) or not state_path_str.strip():
            raise ValueError("'state_path' must be a non-empty string")
        repo_resolved = REPO.resolve()
        raw = Path(state_path_str.strip())
        target = (repo_resolved / raw).resolve() if not raw.is_absolute() else raw.resolve()
        if repo_resolved not in target.parents:
            raise PermissionError("Access denied: state_path must be inside workspace")
        if not target.is_file():
            raise ValueError(f"Scene state file not found: {state_path_str}")
        try:
            new_state = json.loads(target.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Invalid JSON in state file: {exc}") from exc
        if not isinstance(new_state, dict) or "tracks" not in new_state:
            raise ValueError("File is not a valid sequence-state.json")

        with self._lock:
            self.mode = "single_scene"
            self.project_path = None
            self.project_dir = None
            self.project_data = None
            self.project_scenes = []
            self.state_path = target
            self.state_dir = target.parent
            self.state = new_state
            self.active_scene_id = new_state.get("sequence_id") or target.parent.name
            self.undo_stack = []
            self.redo_stack = []

        return {
            "status": "ok",
            "scene_id": self.active_scene_id,
            "state_path": str(target.relative_to(repo_resolved)),
            "shot_count": len(new_state.get("tracks", {}).get("shots", [])),
            "duration_sec": float(new_state.get("total_duration_sec", 0.0)),
        }

    def _sync_disk(self) -> None:
        sm = _load("state_manager", STATE_MANAGER_PATH)
        sm.sync_state_to_disk(self.state, self.state_dir)
        audio_manifest = self.state_dir / "audio-manifest.json"
        if audio_manifest.is_file() and self.state.get("tracks", {}).get("audio_timeline"):
            ae = _load("audio_engine", AUDIO_ENGINE_PATH)
            ae.synthesize_sequence_audio(self.state_path, self.state_dir)

    def get_state(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.state)

    def get_preview(self) -> dict:
        with self._lock:
            manifest_path = self.state_dir / "sequence-manifest.json"
            if not manifest_path.is_file():
                sm = _load("state_manager", STATE_MANAGER_PATH)
                sm.sync_state_to_disk(self.state, self.state_dir)
            gen = _load("html_preview_generator", PREVIEW_GEN_PATH)
            return gen.build_payload(manifest_path, manifest_display=str(manifest_path))

    def apply_patch(self, ops: list[dict], strict: bool = False) -> dict:
        pe = _load("patch_engine", PATCH_ENGINE_PATH)
        with self._lock:
            new_state, report = pe.apply_patches_with_safety_loop(
                self.state, ops, strict=strict
            )
            if not report["rolled_back"]:
                self.undo_stack.append(copy.deepcopy(self.state))
                self.redo_stack.clear()
                self.state = new_state
                self._sync_disk()
            return {
                "status": "rolled_back" if report["rolled_back"] else "ok",
                "state": copy.deepcopy(self.state),
                "report": report,
                "can_undo": bool(self.undo_stack),
                "can_redo": bool(self.redo_stack),
            }

    def undo(self) -> dict:
        with self._lock:
            if not self.undo_stack:
                raise ValueError("Nothing to undo")
            self.redo_stack.append(copy.deepcopy(self.state))
            self.state = self.undo_stack.pop()
            self._sync_disk()
            return {
                "status": "ok",
                "state": copy.deepcopy(self.state),
                "can_undo": bool(self.undo_stack),
                "can_redo": bool(self.redo_stack),
            }

    def redo(self) -> dict:
        with self._lock:
            if not self.redo_stack:
                raise ValueError("Nothing to redo")
            self.undo_stack.append(copy.deepcopy(self.state))
            self.state = self.redo_stack.pop()
            self._sync_disk()
            return {
                "status": "ok",
                "state": copy.deepcopy(self.state),
                "can_undo": bool(self.undo_stack),
                "can_redo": bool(self.redo_stack),
            }

    def chat(self, message: str) -> dict:
        agent = _load("chat_agent", CHAT_AGENT_PATH)
        with self._lock:
            return agent.parse_chat_to_patches(message, self.state)

    def _update_render_job(self, job_id: str, **fields) -> None:
        with self._lock:
            job = self.render_jobs.get(job_id)
            if job is not None:
                job.update(fields)

    def _default_render_runner(self, _session, job_id: str, update_cb) -> Path:
        with self._lock:
            self._sync_disk()
            manifest_path = self.state_dir / "sequence-manifest.json"
            total_frames = int(self.state.get("total_frames", 0))
            job_meta = self.render_jobs.get(job_id, {})
            engine = job_meta.get("engine", "local_comfyui")
            lip_sync = bool(job_meta.get("lip_sync", False))

        video_dir = self.state_dir / "video"
        if engine in CLOUD_ENGINES:
            update_cb(
                stage="cloud_init",
                progress=10,
                current_frame=0,
                total_frames=total_frames,
                message=f"Đang gửi job lên {engine}...",
            )
            render_exec = _load("render_executor", RENDER_EXECUTOR_PATH)
            with self._lock:
                max_budget_usd = self.render_jobs.get(job_id, {}).get("max_budget_usd")
                resume = bool(self.render_jobs.get(job_id, {}).get("resume", False))
                fallback_engine = self.render_jobs.get(job_id, {}).get("fallback_engine")
            report = render_exec.execute_cloud_render(
                manifest_path,
                engine=engine,
                output_dir=video_dir,
                progress_cb=lambda **kw: update_cb(**kw),
                lip_sync=lip_sync,
                max_budget_usd=max_budget_usd,
                resume=resume,
                fallback_engine=fallback_engine,
            )
            update_cb(
                shots_progress=report.get("shots", []),
                render_report=report,
            )
            if report.get("overall_status") != "PASS":
                errs = "; ".join(report.get("errors") or [])
                raise RuntimeError(errs or f"Cloud render ({engine}) thất bại")
            shot_mp4s = [
                Path(s["local_video_path"])
                for s in report.get("shots", [])
                if s.get("local_video_path") and Path(s["local_video_path"]).is_file()
            ]
            update_cb(
                stage="ffmpeg_mux",
                progress=90,
                current_frame=total_frames,
                total_frames=total_frames,
                message="Đang ghép video & mux audio bằng FFmpeg...",
            )
            final_mp4 = video_dir / "final.mp4"
            if shot_mp4s:
                self._mux_cloud_shots(manifest_path, shot_mp4s, final_mp4)
            if not final_mp4.is_file():
                mp4s = sorted(video_dir.glob("*.mp4"))
                if not mp4s:
                    raise FileNotFoundError(f"Không tìm thấy file video .mp4 trong {video_dir}")
                final_mp4 = mp4s[0]
            return final_mp4

        update_cb(
            stage="exporting",
            progress=15,
            current_frame=0,
            total_frames=total_frames,
            message="Đang xuất ComfyUI bundle...",
        )
        bundle_dir = self.state_dir / "comfyui-bundle"
        exporter = _load("comfyui_exporter", COMFYUI_EXPORTER_PATH)
        exporter.export_comfyui_bundle(manifest_path, bundle_dir, overwrite=True)
        batch_script = bundle_dir / "run_comfyui_batch.py"

        comfyui_url = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").strip()
        check_res = subprocess.run(
            [sys.executable, str(batch_script), "--check", "--comfyui-url", comfyui_url],
            cwd=str(REPO),
            capture_output=True,
            text=True,
        )

        if check_res.returncode == 0:
            update_cb(
                stage="comfyui",
                progress=30,
                current_frame=0,
                total_frames=total_frames,
                message=f"Đang gửi workflow tới ComfyUI ({comfyui_url})...",
            )
            proc = subprocess.Popen(
                [
                    sys.executable,
                    str(batch_script),
                    "--comfyui-url",
                    comfyui_url,
                    "--output-dir",
                    str(video_dir),
                ],
                cwd=str(REPO),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            frames_root = bundle_dir / "frames"
            while proc.poll() is None:
                done_frames = len(list(frames_root.glob("shot-*/*.png"))) if frames_root.is_dir() else 0
                pct = 30 + int(50 * min(1.0, done_frames / max(1, total_frames)))
                update_cb(
                    stage="comfyui",
                    progress=pct,
                    current_frame=min(done_frames, total_frames),
                    total_frames=total_frames,
                    message=f"Đang sinh frame {min(done_frames, total_frames)}/{total_frames}...",
                )
                time.sleep(0.5)
            _, stderr = proc.communicate()
            if proc.returncode != 0:
                raise RuntimeError(f"run_comfyui_batch.py failed ({proc.returncode}): {stderr.strip()}")
        else:
            update_cb(
                stage="ffmpeg_mux",
                progress=65,
                current_frame=total_frames,
                total_frames=total_frames,
                message="ComfyUI offline — đang render local + mux audio bằng FFmpeg...",
            )
            renderer = _load("ffmpeg_local_renderer", FFMPEG_RENDERER_PATH)
            renderer.render(manifest_path, video_dir, skip_approval=True, lip_sync=lip_sync)

        update_cb(
            stage="ffmpeg_mux",
            progress=90,
            current_frame=total_frames,
            total_frames=total_frames,
            message="Đang hoàn thiện file video MP4...",
        )
        final_mp4 = video_dir / "final.mp4"
        if not final_mp4.is_file():
            mp4s = sorted(video_dir.glob("*.mp4"))
            if not mp4s:
                raise FileNotFoundError(f"Không tìm thấy file video .mp4 trong {video_dir}")
            final_mp4 = mp4s[0]
        return final_mp4

    def _mux_cloud_shots(self, manifest_path: Path, shot_mp4s: list[Path], final_mp4: Path) -> None:
        """Concatenate downloaded cloud shot MP4s and mux audio using FFmpeg if available."""
        import shutil

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            if shot_mp4s and not final_mp4.exists():
                shutil.copy2(shot_mp4s[0], final_mp4)
            return

        renderer = _load("ffmpeg_local_renderer", FFMPEG_RENDERER_PATH)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        shots = manifest.get("shots", [])
        fps = shots[0].get("fps", 24) if shots else 24
        color_grade, transitions_by_shot = renderer._load_editorial_metadata(manifest_path)
        master_audio, audio_manifest, _ = renderer._resolve_master_audio(manifest_path)
        concat_out = (final_mp4.parent / "silent-sequence.mp4") if master_audio is not None else final_mp4
        concat_txt_path = final_mp4.parent / "concat.txt"
        concat_lines = []
        for sf in shot_mp4s:
            try:
                rel = os.path.relpath(Path(sf).resolve(), final_mp4.parent.resolve()).replace(os.sep, "/")
            except ValueError:
                rel = Path(sf).as_posix()
            concat_lines.append(f"file '{rel}'\n")
        concat_txt_path.write_text("".join(concat_lines), encoding="utf-8")
        cmd = renderer.build_editorial_concat_cmd(
            ffmpeg,
            shot_mp4s,
            shots,
            concat_out,
            fps,
            color_grade=color_grade,
            transitions_by_shot=transitions_by_shot,
            concat_txt=concat_txt_path,
            mode="concat",
        )
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg concat lỗi: {res.stderr.strip()}")
        if master_audio is not None:
            audio_cues, audio_mix_settings = renderer._load_audio_mix_metadata(manifest_path, audio_manifest)
            mux_cmd = renderer.build_audio_mux_cmd(
                ffmpeg,
                concat_out,
                final_mp4,
                master_audio=master_audio,
                audio_cues=audio_cues,
                audio_mix_settings=audio_mix_settings,
                base_dir=manifest_path.parent,
            )
            mux_res = subprocess.run(mux_cmd, capture_output=True, text=True)
            if mux_res.returncode != 0:
                raise RuntimeError(f"FFmpeg mux audio lỗi: {mux_res.stderr.strip()}")

    def estimate_cost(
        self,
        engine: str = "kling",
        lip_sync: bool = False,
        vision_qa: bool = True,
        max_retries: int = 2,
    ) -> dict:
        if engine == "local_comfyui":
            shots = (self.state.get("tracks") or {}).get("shots") or []
            total_sec = float(self.state.get("total_duration_sec") or 0.0)
            return {
                "engine": "local_comfyui",
                "total_video_sec": round(total_sec, 4),
                "shot_count": len(shots),
                "breakdown": {
                    "video_usd": 0.0,
                    "vision_qa_usd": 0.0,
                    "audio_usd": 0.0,
                    "lipsync_usd": 0.0,
                },
                "estimated_min_usd": 0.0,
                "estimated_max_usd": 0.0,
                "estimated_eta_sec": 0.0,
                "missing_api_keys": [],
            }
        ce = _load("cost_estimator", COST_ESTIMATOR_PATH)
        return ce.estimate_sequence_cost(
            self.state_path,
            engine=engine,
            enable_vision_qa=vision_qa,
            enable_lipsync=lip_sync,
            max_retries=max_retries,
        )

    def get_checkpoint_status(self) -> dict:
        cp_mod = _load("render_checkpoint", RENDER_CHECKPOINT_PATH)
        cp_path = self.state_dir / "video" / cp_mod.DEFAULT_CHECKPOINT_NAME
        return cp_mod.CheckpointManager(cp_path).get_summary()

    def start_render(
        self,
        engine: str = "local_comfyui",
        lip_sync: bool = False,
        max_budget_usd: float | None = None,
        resume: bool = False,
        fallback_engine: str | None = None,
        video_model: str | None = None,
    ) -> dict:
        if engine not in SUPPORTED_ENGINES:
            raise ValueError(f"Render engine không hợp lệ: {engine!r}")
        norm_fallback = (
            None
            if fallback_engine is None or str(fallback_engine).strip().lower() in ("", "none")
            else str(fallback_engine).strip()
        )
        if norm_fallback is not None and norm_fallback not in CLOUD_ENGINES:
            raise ValueError(f"Fallback engine không hợp lệ: {fallback_engine!r}")
        if engine in CLOUD_ENGINES:
            _, env_key = CLOUD_ENGINES[engine]
            if not os.environ.get(env_key, "").strip():
                raise ValueError(f"Thiếu {env_key} trong file .env")

        chosen_video_model = str(video_model or "").strip() if engine == "cloud_openai" else ""

        job_id = f"render_{uuid.uuid4().hex[:8]}"
        with self._lock:
            total_frames = int(self.state.get("total_frames", 0))
            job = {
                "job_id": job_id,
                "engine": engine,
                "fallback_engine": norm_fallback,
                "video_model": chosen_video_model,
                "lip_sync": bool(lip_sync),
                "max_budget_usd": max_budget_usd,
                "resume": bool(resume),
                "status": "queued",
                "stage": "queued",
                "progress": 0,
                "current_frame": 0,
                "total_frames": total_frames,
                "shots_progress": [],
                "message": "Đã xếp hàng render...",
                "video_url": None,
                "video_path": None,
                "error": None,
            }
            self.render_jobs[job_id] = job
            self.latest_render_job_id = job_id

        def _worker() -> None:
            self._update_render_job(job_id, status="running", stage="starting", progress=5, message="Bắt đầu render...")
            prev_video_model = os.environ.get("OPENAI_VIDEO_MODEL")
            if chosen_video_model:
                os.environ["OPENAI_VIDEO_MODEL"] = chosen_video_model
            try:
                video_path = self._render_runner(
                    self,
                    job_id,
                    lambda **kw: self._update_render_job(job_id, status="running", **kw),
                )
                with self._lock:
                    tot = int(self.state.get("total_frames", 0))
                    self.render_jobs[job_id].update(
                        {
                            "status": "done",
                            "stage": "done",
                            "progress": 100,
                            "current_frame": tot,
                            "total_frames": tot,
                            "message": "Hoàn tất render video!",
                            "video_path": str(video_path),
                            "video_url": f"/api/render-video?job_id={job_id}",
                            "error": None,
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                self._update_render_job(
                    job_id,
                    status="error",
                    stage="error",
                    error=str(exc),
                    message=f"Lỗi render: {exc}",
                )
            finally:
                if chosen_video_model:
                    if prev_video_model is None:
                        os.environ.pop("OPENAI_VIDEO_MODEL", None)
                    else:
                        os.environ["OPENAI_VIDEO_MODEL"] = prev_video_model

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        return {
            "job_id": job_id,
            "status": "queued",
            "engine": engine,
            "fallback_engine": norm_fallback,
            "video_model": chosen_video_model,
            "lip_sync": bool(lip_sync),
            "resume": bool(resume),
            "max_budget_usd": max_budget_usd,
        }

    def get_render_status(self, job_id: str | None = None) -> dict | None:
        with self._lock:
            if job_id is None:
                if self.latest_render_job_id is None:
                    return {
                        "job_id": None,
                        "engine": "local_comfyui",
                        "status": "idle",
                        "stage": "idle",
                        "progress": 0,
                        "current_frame": 0,
                        "total_frames": int(self.state.get("total_frames", 0)),
                        "shots_progress": [],
                        "message": "Chưa có tiến trình render.",
                        "video_url": None,
                        "error": None,
                    }
                job_id = self.latest_render_job_id
            job = self.render_jobs.get(job_id)
            if job is None:
                return None
            return {k: v for k, v in job.items() if k != "video_path"}

    def get_render_video_path(self, job_id: str | None = None) -> Path | None:
        with self._lock:
            jid = job_id or self.latest_render_job_id
            if not jid or jid not in self.render_jobs:
                return None
            vp = self.render_jobs[jid].get("video_path")
            return Path(vp) if vp else None

    def get_render_report(self, job_id: str | None = None) -> dict | None:
        with self._lock:
            jid = job_id or self.latest_render_job_id
            if jid and jid in self.render_jobs:
                rep = self.render_jobs[jid].get("render_report")
                if rep is not None:
                    return rep
        report_path = self.state_dir / "video" / "render-report.json"
        if report_path.is_file():
            try:
                return json.loads(report_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None
        return None

    def get_audio_asset_path(self, audio_id: str | None) -> Path | None:
        if not audio_id:
            return None
        with self._lock:
            timeline = self.state.get("tracks", {}).get("audio_timeline", [])
            asset_raw = None
            for cue in timeline:
                if cue.get("audio_id") == audio_id:
                    asset_raw = cue.get("asset_path")
                    break
        candidates: list[Path] = []
        if asset_raw:
            p = Path(asset_raw)
            candidates.append(p if p.is_absolute() else self.state_dir / p)
            if not p.is_absolute():
                candidates.append(REPO / p)
        scene_id = str(self.state.get("sequence_id") or "SCENE_001")
        candidates.extend([
            self.state_dir / scene_id / "audio" / "raw" / f"{audio_id}.mp3",
            self.state_dir / scene_id / "audio" / "raw" / f"{audio_id}.wav",
            self.state_dir / "audio" / f"{audio_id}.wav",
        ])
        for cand in candidates:
            resolved = cand.resolve()
            if resolved.is_file():
                return resolved
        return None

    def _load_asset_registry(self):
        ar_mod = _load("asset_registry", ASSET_REGISTRY_MODULE_PATH)
        if self.asset_registry_path.is_file():
            return ar_mod.AssetRegistry.from_file(self.asset_registry_path)
        return ar_mod.AssetRegistry({}, path=self.asset_registry_path)

    def _extract_scene_assets(self, state: dict) -> tuple[list[dict], list[dict]]:
        locks = state.get("global_locks") or {}
        chars_map: dict[str, dict] = {}
        props_map: dict[str, dict] = {}

        def _add_char(item, from_lock: bool = False) -> None:
            if isinstance(item, str) and item.strip():
                cid = item.strip()
                entry = chars_map.setdefault(cid, {"asset_id": cid, "role": "character", "locked": False})
                if from_lock:
                    entry["locked"] = True
            elif isinstance(item, dict):
                cid = str(item.get("character_id") or item.get("asset_id") or "").strip()
                if not cid:
                    return
                entry = chars_map.setdefault(cid, {"asset_id": cid, "role": item.get("role") or "character", "locked": False})
                if from_lock and (item.get("locked") or item.get("reference_image_path") or item.get("trigger_word")):
                    entry["locked"] = True
                if item.get("reference_image_path"):
                    entry["reference_image_path"] = item["reference_image_path"]
                if item.get("trigger_word"):
                    entry["trigger_word"] = item["trigger_word"]

        def _add_prop(item, from_lock: bool = False) -> None:
            if isinstance(item, str) and item.strip():
                pid = item.strip()
                entry = props_map.setdefault(pid, {"asset_id": pid, "role": "prop", "locked": False})
                if from_lock:
                    entry["locked"] = True
            elif isinstance(item, dict):
                pid = str(item.get("prop_id") or item.get("asset_id") or "").strip()
                if not pid:
                    return
                entry = props_map.setdefault(pid, {"asset_id": pid, "role": item.get("role") or "prop", "locked": False})
                if from_lock and (item.get("locked") or item.get("reference_image_path") or item.get("trigger_word")):
                    entry["locked"] = True
                if item.get("reference_image_path"):
                    entry["reference_image_path"] = item["reference_image_path"]
                if item.get("trigger_word"):
                    entry["trigger_word"] = item["trigger_word"]

        for c in (locks.get("characters") or []):
            _add_char(c, from_lock=True)
        for p in (locks.get("props") or []):
            _add_prop(p, from_lock=True)

        for shot in (state.get("tracks") or {}).get("shots") or []:
            bp = shot.get("blueprint") or {}
            for c in (bp.get("characters") or []):
                _add_char(c, from_lock=False)
            for p in (bp.get("props") or []):
                _add_prop(p, from_lock=False)

        return list(chars_map.values()), list(props_map.values())

    def list_assets(self, asset_type: str | None = None) -> dict:
        with self._lock:
            state_snap = copy.deepcopy(self.state)
            registry = self._load_asset_registry()

        scene_chars, scene_props = self._extract_scene_assets(state_snap)
        locks = state_snap.get("global_locks") or {}
        scene_env_id = locks.get("environment_id")
        locked_ids = {
            item["asset_id"]
            for item in (scene_chars + scene_props)
            if item.get("locked")
        }
        if isinstance(scene_env_id, str) and scene_env_id.strip():
            locked_ids.add(scene_env_id.strip())
        ag_mod = _load("asset_generator", ASSET_GENERATOR_MODULE_PATH)
        assets_out = []
        for entry in registry.list_assets(asset_type=asset_type):
            aid = entry["asset_id"]
            ref_path = entry.get("reference_image_path")
            resolved_ref = registry.get_reference_image(aid)
            image_url = None
            has_trans = False
            if resolved_ref:
                image_url = f"/api/assets/file/{Path(resolved_ref).name}"
                has_trans = ag_mod.detect_transparency(resolved_ref)
            elif ref_path and (self.assets_dir / Path(ref_path).name).is_file():
                fallback_f = self.assets_dir / Path(ref_path).name
                image_url = f"/api/assets/file/{fallback_f.name}"
                has_trans = ag_mod.detect_transparency(fallback_f)
            resolved_3d = registry.get_3d_model(aid)
            model_3d_url = None
            if resolved_3d:
                model_3d_url = f"/api/assets/3d/{Path(resolved_3d).name}"
            elif (self.assets_3d_dir / f"{aid}.glb").is_file():
                model_3d_url = f"/api/assets/3d/{aid}.glb"
            assets_out.append({
                **entry,
                "locked": aid in locked_ids,
                "image_url": image_url,
                "has_transparency": has_trans,
                "model_3d_url": model_3d_url,
                "model_3d_provider": entry.get("model_3d_provider") if model_3d_url else None,
            })
        return {
            "assets": assets_out,
            "scene_characters": scene_chars,
            "scene_props": scene_props,
            "scene_environment_id": scene_env_id,
        }

    def upsert_asset(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object")
        asset_id = str(payload.get("asset_id") or "").strip()
        if not asset_id or not ASSET_ID_RE.match(asset_id):
            raise ValueError("Invalid asset_id: must match [A-Za-z0-9_-]+")

        asset_type = payload.get("asset_type")
        if asset_type is None:
            upper_id = asset_id.upper()
            if upper_id.startswith("PROP_"):
                asset_type = "prop"
            elif upper_id.startswith("ENV_"):
                asset_type = "environment"
            else:
                asset_type = "character"
        if asset_type not in ("character", "prop", "environment"):
            raise ValueError("asset_type must be 'character', 'prop', or 'environment'")

        ref_image_path = payload.get("reference_image_path")
        image_b64 = payload.get("image_base64")
        if isinstance(image_b64, str) and image_b64.strip():
            raw_b64 = image_b64.strip()
            ext = ""
            if raw_b64.startswith("data:"):
                header, _, b64_part = raw_b64.partition(",")
                if ";base64" not in header.lower() or not b64_part:
                    raise ValueError("Invalid data URI for image_base64")
                mime = header[5:].split(";")[0].strip().lower()
                mime_to_ext = {
                    "image/png": ".png",
                    "image/jpeg": ".jpg",
                    "image/jpg": ".jpg",
                    "image/webp": ".webp",
                }
                ext = mime_to_ext.get(mime, "")
                raw_b64 = b64_part
            img_name = str(payload.get("image_filename") or "").strip()
            if not ext and img_name:
                ext = Path(img_name).suffix.lower()
            if ext not in ALLOWED_ASSET_IMAGE_EXTS:
                raise ValueError("Unsupported image format: allowed .png, .jpg, .jpeg, .webp")
            try:
                img_bytes = base64.b64decode(raw_b64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ValueError(f"Invalid base64 image data: {exc}") from exc
            if len(img_bytes) > MAX_ASSET_IMAGE_BYTES:
                raise ValueError("Image size exceeds 8MB limit")
            self.assets_dir.mkdir(parents=True, exist_ok=True)
            dest = (self.assets_dir / f"{asset_id}{ext}").resolve()
            dest.write_bytes(img_bytes)
            try:
                ref_image_path = str(dest.relative_to(REPO))
            except ValueError:
                ref_image_path = str(dest)

        with self._lock:
            registry = self._load_asset_registry()
            existing = registry.get_asset(asset_id) or {}
            if ref_image_path is None:
                ref_image_path = existing.get("reference_image_path")

            update_data = {
                "asset_type": asset_type,
                "display_name": str(payload.get("display_name") or existing.get("display_name") or asset_id).strip(),
                "description": str(payload.get("description") if payload.get("description") is not None else existing.get("description", "")).strip(),
                "lighting_hint": str(payload.get("lighting_hint") if payload.get("lighting_hint") is not None else existing.get("lighting_hint", "")).strip(),
                "trigger_word": str(payload.get("trigger_word") if payload.get("trigger_word") is not None else existing.get("trigger_word", "")),
                "lora_filename": str(payload.get("lora_filename") if payload.get("lora_filename") is not None else existing.get("lora_filename", "")).strip(),
                "strength_model": float(payload.get("strength_model") if payload.get("strength_model") is not None else existing.get("strength_model", 0.85)),
                "strength_clip": float(payload.get("strength_clip") if payload.get("strength_clip") is not None else existing.get("strength_clip", 0.85)),
                "reference_image_path": ref_image_path,
            }
            rm = str(payload.get("render_mode") or existing.get("render_mode") or "").strip()
            if rm:
                update_data["render_mode"] = rm
            saved = registry.upsert_asset(asset_id, update_data)

            # Sync reference_image_path & trigger_word into global_locks if asset_id is in the scene
            locks = self.state.setdefault("global_locks", {})
            scene_chars, scene_props = self._extract_scene_assets(self.state)
            in_chars = any(c["asset_id"] == asset_id for c in scene_chars)
            in_props = any(p["asset_id"] == asset_id for p in scene_props)
            locked_in_scene = False

            if in_chars or (asset_type == "character" and any(
                (isinstance(c, dict) and c.get("character_id") == asset_id) or c == asset_id
                for c in (locks.get("characters") or [])
            )):
                chars_list = locks.setdefault("characters", [])
                updated = False
                for idx, item in enumerate(chars_list):
                    if isinstance(item, str) and item.strip() == asset_id:
                        chars_list[idx] = {
                            "character_id": asset_id,
                            "reference_image_path": saved.get("reference_image_path"),
                            "trigger_word": saved.get("trigger_word", ""),
                            "locked": True,
                        }
                        updated = True
                        break
                    if isinstance(item, dict) and item.get("character_id") == asset_id:
                        item["reference_image_path"] = saved.get("reference_image_path")
                        item["trigger_word"] = saved.get("trigger_word", "")
                        item["locked"] = True
                        updated = True
                        break
                if not updated and in_chars:
                    chars_list.append({
                        "character_id": asset_id,
                        "reference_image_path": saved.get("reference_image_path"),
                        "trigger_word": saved.get("trigger_word", ""),
                        "locked": True,
                    })
                locked_in_scene = True

            if in_props or (asset_type == "prop" and any(
                (isinstance(p, dict) and p.get("prop_id") == asset_id) or p == asset_id
                for p in (locks.get("props") or [])
            )):
                props_list = locks.setdefault("props", [])
                updated = False
                for idx, item in enumerate(props_list):
                    if isinstance(item, str) and item.strip() == asset_id:
                        props_list[idx] = {
                            "prop_id": asset_id,
                            "reference_image_path": saved.get("reference_image_path"),
                            "trigger_word": saved.get("trigger_word", ""),
                            "locked": True,
                        }
                        updated = True
                        break
                    if isinstance(item, dict) and item.get("prop_id") == asset_id:
                        item["reference_image_path"] = saved.get("reference_image_path")
                        item["trigger_word"] = saved.get("trigger_word", "")
                        item["locked"] = True
                        updated = True
                        break
                if not updated and in_props:
                    props_list.append({
                        "prop_id": asset_id,
                        "reference_image_path": saved.get("reference_image_path"),
                        "trigger_word": saved.get("trigger_word", ""),
                        "locked": True,
                    })
                locked_in_scene = True

            if asset_type == "environment" and (
                bool(payload.get("lock_in_scene")) or locks.get("environment_id") == asset_id
            ):
                locks["environment_id"] = asset_id
                locks["environment_reference_image"] = saved.get("reference_image_path")
                locked_in_scene = True

            if locked_in_scene:
                self._sync_disk()

        image_url = f"/api/assets/file/{Path(ref_image_path).name}" if ref_image_path else None
        ag_mod = _load("asset_generator", ASSET_GENERATOR_MODULE_PATH)
        has_trans = False
        if ref_image_path:
            cand = Path(ref_image_path) if Path(ref_image_path).is_absolute() else (REPO / ref_image_path)
            if not cand.is_file():
                cand = self.assets_dir / Path(ref_image_path).name
            if cand.is_file():
                has_trans = ag_mod.detect_transparency(cand)
        return {
            "status": "saved",
            "asset": {**saved, "locked": locked_in_scene, "image_url": image_url, "has_transparency": has_trans},
            "locked_in_scene": locked_in_scene,
        }

    def delete_asset(self, asset_id: str) -> dict:
        aid = str(asset_id or "").strip()
        if not aid or not ASSET_ID_RE.match(aid):
            raise ValueError("Invalid asset_id")
        with self._lock:
            registry = self._load_asset_registry()
            deleted = registry.delete_asset(aid)
            if not deleted:
                raise KeyError(f"Asset not found: {aid}")
            locks = self.state.get("global_locks") or {}
            changed = False
            for key, id_field in (("characters", "character_id"), ("props", "prop_id")):
                items = locks.get(key)
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict) and item.get(id_field) == aid:
                            for rm_key in ("reference_image_path", "trigger_word", "locked"):
                                if rm_key in item:
                                    del item[rm_key]
                                    changed = True
            if changed:
                self._sync_disk()
        return {"status": "deleted", "asset_id": aid}

    def generate_asset_with_ai(self, payload: dict, env_path: Path | None = None) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object")
        ag_mod = _load("asset_generator", ASSET_GENERATOR_MODULE_PATH)
        asset_id = str(payload.get("asset_id") or "").strip()
        asset_type = str(payload.get("asset_type") or "").strip()
        description = str(payload.get("description") or "").strip()
        display_name = str(payload.get("display_name") or "").strip()
        lighting_hint = str(payload.get("lighting_hint") or "").strip()
        trigger_word = str(payload.get("trigger_word") or "").strip()
        model_override = str(payload.get("model") or "").strip() or None

        meta = ag_mod.generate_asset(
            asset_id=asset_id,
            asset_type=asset_type,
            description=description,
            display_name=display_name,
            lighting_hint=lighting_hint,
            trigger_word=trigger_word,
            model_override=model_override,
            output_dir=self.assets_dir,
            dotenv_path=env_path,
        )
        saved_res = self.upsert_asset({
            **meta,
            "lock_in_scene": bool(payload.get("lock_in_scene", asset_type == "environment")),
        })
        return {
            "status": "generated",
            "asset": saved_res["asset"],
            "locked_in_scene": saved_res["locked_in_scene"],
            "generation": meta,
            "model_used": meta.get("model_used") or meta.get("model", ""),
        }

    def _decode_base64_image(self, image_b64: str, image_filename: str = "") -> tuple[bytes, str]:
        raw_b64 = str(image_b64 or "").strip()
        if not raw_b64:
            raise ValueError("image_base64 khong duoc de trong")
        ext = ""
        if raw_b64.startswith("data:"):
            header, _, b64_part = raw_b64.partition(",")
            if ";base64" not in header.lower() or not b64_part:
                raise ValueError("Invalid data URI for image_base64")
            mime = header[5:].split(";")[0].strip().lower()
            mime_to_ext = {
                "image/png": ".png",
                "image/jpeg": ".jpg",
                "image/jpg": ".jpg",
                "image/webp": ".webp",
            }
            ext = mime_to_ext.get(mime, "")
            raw_b64 = b64_part
        img_name = str(image_filename or "").strip()
        if not ext and img_name:
            ext = Path(img_name).suffix.lower()
        if ext not in ALLOWED_ASSET_IMAGE_EXTS:
            raise ValueError("Unsupported image format: allowed .png, .jpg, .jpeg, .webp")
        try:
            img_bytes = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"Invalid base64 image data: {exc}") from exc
        if len(img_bytes) > MAX_ASSET_IMAGE_BYTES:
            raise ValueError("Image size exceeds 8MB limit")
        return img_bytes, ext

    def draft_recommend_mode(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object")
        prompt = str(payload.get("prompt") or "").strip()
        asset_type = str(payload.get("asset_type") or "character").strip()
        if asset_type not in ("character", "prop", "environment"):
            raise ValueError("asset_type must be 'character', 'prop', or 'environment'")
        ag_mod = _load("asset_generator", ASSET_GENERATOR_MODULE_PATH)
        return ag_mod.recommend_render_mode(prompt, asset_type)

    def draft_generate_asset(self, payload: dict, env_path: Path | None = None) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object")
        asset_type = str(payload.get("asset_type") or "character").strip()
        prompt = str(payload.get("prompt") or "").strip()
        render_mode = str(payload.get("render_mode") or "direct_png").strip()
        model_override = str(payload.get("model") or "").strip() or None
        if asset_type not in ("character", "prop", "environment"):
            raise ValueError("asset_type must be 'character', 'prop', or 'environment'")
        if render_mode not in ("svg_code", "direct_png"):
            raise ValueError("render_mode must be 'svg_code' or 'direct_png'")
        if not prompt:
            raise ValueError("prompt khong duoc de trong")

        transparent_bg = payload.get("transparent_background")
        if transparent_bg is None:
            transparent_bg = asset_type in ("character", "prop")
        else:
            transparent_bg = bool(transparent_bg)

        ag_mod = _load("asset_generator", ASSET_GENERATOR_MODULE_PATH)
        with self._lock:
            registry = self._load_asset_registry()
            existing_ids = set(registry.entries.keys())
        suggested = ag_mod.infer_asset_metadata(prompt, asset_type, existing_ids=existing_ids)

        draft_id = f"draft_{uuid.uuid4().hex[:10]}"
        self.drafts_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{draft_id}_v1.png"
        out_path = (self.drafts_dir / fname).resolve()

        svg_fname = ""
        svg_path_str = ""
        svg_url = ""
        model_used = ""
        if render_mode == "svg_code":
            svg_res = ag_mod.generate_svg_code(
                prompt=prompt,
                asset_type=asset_type,
                transparent_background=transparent_bg,
                model_override=model_override,
                dotenv_path=env_path,
            )
            rast = ag_mod.rasterize_svg_to_png(
                svg_res["svg_code"],
                out_path,
                width=svg_res["width"],
                height=svg_res["height"],
            )
            svg_fname = f"{draft_id}_v1.svg"
            svg_path_str = rast["svg_path"]
            svg_url = f"/api/assets/draft/file/{svg_fname}"
            has_alpha = bool(rast["has_transparency"])
            model_used = str(svg_res.get("model_used") or svg_res.get("model") or "")
        else:
            gen = ag_mod.generate_asset_image(
                asset_type=asset_type,
                prompt=prompt,
                output_path=out_path,
                transparent_background=transparent_bg,
                model_override=model_override,
                dotenv_path=env_path,
            )
            has_alpha = bool(gen["has_transparency"])
            model_used = str(gen.get("model_used") or gen.get("model") or "")

        entry = {
            "version": 1,
            "render_mode": render_mode,
            "model": model_used,
            "filename": fname,
            "path": str(out_path),
            "preview_url": f"/api/assets/draft/file/{fname}",
            "svg_filename": svg_fname,
            "svg_path": svg_path_str,
            "svg_url": svg_url,
            "has_transparency": has_alpha,
            "prompt": prompt,
        }
        with self._lock:
            self.asset_drafts[draft_id] = {
                "draft_id": draft_id,
                "asset_type": asset_type,
                "render_mode": render_mode,
                "model": model_used,
                "original_prompt": prompt,
                "transparent_background": transparent_bg,
                "suggested_metadata": suggested,
                "history": [entry],
            }
        hist_item = {
            "version": 1,
            "render_mode": render_mode,
            "model_used": model_used,
            "preview_url": entry["preview_url"],
            "has_transparency": has_alpha,
        }
        if svg_url:
            hist_item["svg_url"] = svg_url
        resp = {
            "draft_id": draft_id,
            "asset_type": asset_type,
            "render_mode": render_mode,
            "model_used": model_used,
            "version": 1,
            "preview_url": entry["preview_url"],
            "has_transparency": has_alpha,
            "suggested_metadata": suggested,
            "history": [hist_item],
        }
        if svg_url:
            resp["svg_url"] = svg_url
        return resp

    def draft_upload_asset(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object")
        asset_type = str(payload.get("asset_type") or "character").strip()
        if asset_type not in ("character", "prop", "environment"):
            raise ValueError("asset_type must be 'character', 'prop', or 'environment'")

        img_bytes, _ = self._decode_base64_image(
            payload.get("image_base64") or "",
            payload.get("image_filename") or "",
        )
        prompt = str(payload.get("prompt") or payload.get("display_name") or "").strip()
        if not prompt:
            stem = Path(str(payload.get("image_filename") or "uploaded_asset")).stem
            prompt = stem.replace("_", " ").replace("-", " ").strip() or "uploaded asset"

        ag_mod = _load("asset_generator", ASSET_GENERATOR_MODULE_PATH)
        with self._lock:
            registry = self._load_asset_registry()
            existing_ids = set(registry.entries.keys())
        suggested = ag_mod.infer_asset_metadata(prompt, asset_type, existing_ids=existing_ids)

        draft_id = f"draft_{uuid.uuid4().hex[:10]}"
        self.drafts_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{draft_id}_v1.png"
        out_path = (self.drafts_dir / fname).resolve()

        from PIL import Image, ImageOps
        import io as _io
        with Image.open(_io.BytesIO(img_bytes)) as im:
            rgba = im.convert("RGBA")
            if asset_type == "environment":
                rgba = ImageOps.fit(rgba, (1280, 720), method=Image.Resampling.LANCZOS)
            rgba.save(out_path, format="PNG")

        if bool(payload.get("remove_background", False)):
            ag_mod.remove_solid_background_if_requested(out_path)

        has_alpha = ag_mod.detect_transparency(out_path)
        entry = {
            "version": 1,
            "filename": fname,
            "path": str(out_path),
            "preview_url": f"/api/assets/draft/file/{fname}",
            "has_transparency": has_alpha,
            "prompt": prompt,
        }
        with self._lock:
            self.asset_drafts[draft_id] = {
                "draft_id": draft_id,
                "asset_type": asset_type,
                "original_prompt": prompt,
                "transparent_background": has_alpha or (asset_type in ("character", "prop")),
                "suggested_metadata": suggested,
                "history": [entry],
            }
        return {
            "draft_id": draft_id,
            "asset_type": asset_type,
            "version": 1,
            "preview_url": entry["preview_url"],
            "has_transparency": has_alpha,
            "suggested_metadata": suggested,
            "history": [
                {"version": 1, "preview_url": entry["preview_url"], "has_transparency": has_alpha}
            ],
        }

    def draft_refine_asset(self, payload: dict, env_path: Path | None = None) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object")
        draft_id = str(payload.get("draft_id") or "").strip()
        edit_prompt = str(payload.get("edit_prompt") or payload.get("prompt") or "").strip()
        req_mode = str(payload.get("render_mode") or "").strip()
        if req_mode and req_mode not in ("svg_code", "direct_png"):
            raise ValueError("render_mode must be 'svg_code' or 'direct_png'")
        if not draft_id:
            raise ValueError("draft_id khong duoc de trong")

        with self._lock:
            draft = self.asset_drafts.get(draft_id)
            if not draft:
                raise KeyError(f"Draft not found: {draft_id}")
            history = draft["history"]
            base_ver = payload.get("base_version")
            if base_ver is not None:
                base_entry = next((h for h in history if h["version"] == int(base_ver)), history[-1])
            else:
                base_entry = history[-1]
            next_ver = max(h["version"] for h in history) + 1
            asset_type = draft["asset_type"]
            orig_prompt = draft["original_prompt"]
            base_mode = base_entry.get("render_mode") or draft.get("render_mode") or "direct_png"
            target_mode = req_mode or base_mode
            trans_bg = payload.get("transparent_background")
            if trans_bg is None:
                trans_bg = draft["transparent_background"]
            else:
                trans_bg = bool(trans_bg)

        if not edit_prompt:
            if req_mode == "direct_png" and base_mode == "svg_code":
                edit_prompt = orig_prompt or "photorealistic upgrade"
            else:
                raise ValueError("edit_prompt khong duoc de trong")

        req_model = str(payload.get("model") or "").strip() or None
        if target_mode != base_mode and req_model is None:
            chosen_model = None
        else:
            chosen_model = req_model or str(base_entry.get("model") or draft.get("model") or "").strip() or None

        ag_mod = _load("asset_generator", ASSET_GENERATOR_MODULE_PATH)
        fname = f"{draft_id}_v{next_ver}.png"
        out_path = (self.drafts_dir / fname).resolve()
        svg_fname = ""
        svg_path_str = ""
        svg_url = ""
        mode_label = "edits"
        model_used = ""

        if target_mode == "svg_code":
            base_svg_file = Path(base_entry.get("svg_path") or Path(base_entry["path"]).with_suffix(".svg"))
            if not base_svg_file.is_file():
                raise FileNotFoundError(f"Khong tim thay file SVG nhap goc: {base_svg_file}")
            base_svg_code = base_svg_file.read_text(encoding="utf-8")
            svg_res = ag_mod.refine_svg_code(
                base_svg_code=base_svg_code,
                edit_instruction=edit_prompt,
                asset_type=asset_type,
                transparent_background=trans_bg,
                model_override=chosen_model,
                dotenv_path=env_path,
            )
            rast = ag_mod.rasterize_svg_to_png(
                svg_res["svg_code"],
                out_path,
                width=svg_res["width"],
                height=svg_res["height"],
            )
            svg_fname = f"{draft_id}_v{next_ver}.svg"
            svg_path_str = rast["svg_path"]
            svg_url = f"/api/assets/draft/file/{svg_fname}"
            has_alpha = bool(rast["has_transparency"])
            mode_label = "svg_refine"
            model_used = str(svg_res.get("model_used") or svg_res.get("model") or "")
        else:
            ref_res = ag_mod.refine_asset_image(
                base_image_path=base_entry["path"],
                edit_instruction=edit_prompt,
                asset_type=asset_type,
                output_path=out_path,
                transparent_background=trans_bg,
                original_prompt=orig_prompt,
                model_override=chosen_model,
                dotenv_path=env_path,
            )
            has_alpha = bool(ref_res["has_transparency"])
            mode_label = ref_res.get("mode", "edits")
            model_used = str(ref_res.get("model_used") or ref_res.get("model") or "")

        new_entry = {
            "version": next_ver,
            "render_mode": target_mode,
            "model": model_used,
            "filename": fname,
            "path": str(out_path),
            "preview_url": f"/api/assets/draft/file/{fname}",
            "svg_filename": svg_fname,
            "svg_path": svg_path_str,
            "svg_url": svg_url,
            "has_transparency": has_alpha,
            "prompt": edit_prompt,
        }
        with self._lock:
            draft = self.asset_drafts[draft_id]
            draft["render_mode"] = target_mode
            draft["model"] = model_used
            draft["history"].append(new_entry)
            draft["original_prompt"] = f"{draft['original_prompt']}, {edit_prompt}".strip(" ,")
            hist_view = []
            for h in draft["history"]:
                item = {
                    "version": h["version"],
                    "render_mode": h.get("render_mode", target_mode),
                    "model_used": h.get("model", ""),
                    "preview_url": h["preview_url"],
                    "has_transparency": h["has_transparency"],
                }
                if h.get("svg_url"):
                    item["svg_url"] = h["svg_url"]
                hist_view.append(item)

        resp = {
            "draft_id": draft_id,
            "asset_type": asset_type,
            "render_mode": target_mode,
            "model_used": model_used,
            "version": next_ver,
            "preview_url": new_entry["preview_url"],
            "has_transparency": new_entry["has_transparency"],
            "suggested_metadata": draft["suggested_metadata"],
            "history": hist_view,
            "mode": mode_label,
        }
        if svg_url:
            resp["svg_url"] = svg_url
        return resp

    def draft_sync_png(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object")
        draft_id = str(payload.get("draft_id") or "").strip()
        if not draft_id:
            raise ValueError("draft_id khong duoc de trong")
        img_bytes, _ = self._decode_base64_image(
            payload.get("image_base64") or "",
            payload.get("image_filename") or "sync.png",
        )
        with self._lock:
            draft = self.asset_drafts.get(draft_id)
            if not draft:
                raise KeyError(f"Draft not found: {draft_id}")
            history = draft["history"]
            ver = payload.get("version")
            entry = next((h for h in history if h["version"] == int(ver)), history[-1]) if ver is not None else history[-1]
            asset_type = draft["asset_type"]
            out_path = Path(entry["path"]).resolve()

        from PIL import Image, ImageOps
        import io as _io
        with Image.open(_io.BytesIO(img_bytes)) as im:
            rgba = im.convert("RGBA")
            if asset_type == "environment" and rgba.size != (1280, 720):
                rgba = ImageOps.fit(rgba, (1280, 720), method=Image.Resampling.LANCZOS)
            rgba.save(out_path, format="PNG")

        ag_mod = _load("asset_generator", ASSET_GENERATOR_MODULE_PATH)
        has_alpha = ag_mod.detect_transparency(out_path)
        with self._lock:
            entry["has_transparency"] = has_alpha
        return {
            "status": "synced",
            "draft_id": draft_id,
            "version": entry["version"],
            "preview_url": entry["preview_url"],
            "has_transparency": has_alpha,
        }

    def draft_commit_asset(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object")
        draft_id = str(payload.get("draft_id") or "").strip()
        if not draft_id:
            raise ValueError("draft_id khong duoc de trong")

        with self._lock:
            draft = self.asset_drafts.get(draft_id)
            if not draft:
                raise KeyError(f"Draft not found: {draft_id}")
            history = draft["history"]
            ver = payload.get("version")
            chosen = next((h for h in history if h["version"] == int(ver)), history[-1]) if ver is not None else history[-1]
            suggested = draft["suggested_metadata"]
            asset_type = draft["asset_type"]
            render_mode = chosen.get("render_mode") or draft.get("render_mode") or "direct_png"

        asset_id = str(payload.get("asset_id") or suggested["asset_id"]).strip()
        if not asset_id or not ASSET_ID_RE.match(asset_id):
            raise ValueError("Invalid asset_id: must match [A-Za-z0-9_-]+")

        self.assets_dir.mkdir(parents=True, exist_ok=True)
        final_path = (self.assets_dir / f"{asset_id}.png").resolve()
        shutil.copyfile(chosen["path"], final_path)

        svg_src = Path(chosen.get("svg_path") or "")
        if render_mode == "svg_code" and svg_src.is_file():
            final_svg = (self.assets_dir / f"{asset_id}.svg").resolve()
            shutil.copyfile(svg_src, final_svg)

        try:
            rel_path = str(final_path.relative_to(REPO))
        except ValueError:
            rel_path = str(final_path)

        saved_res = self.upsert_asset({
            "asset_id": asset_id,
            "asset_type": asset_type,
            "render_mode": render_mode,
            "display_name": str(payload.get("display_name") or suggested.get("display_name") or asset_id).strip(),
            "description": str(payload.get("description") if payload.get("description") is not None else suggested.get("description", "")).strip(),
            "lighting_hint": str(payload.get("lighting_hint") if payload.get("lighting_hint") is not None else suggested.get("lighting_hint", "")).strip(),
            "trigger_word": str(payload.get("trigger_word") if payload.get("trigger_word") is not None else suggested.get("trigger_word", "")).strip(),
            "lora_filename": str(payload.get("lora_filename") or "").strip(),
            "strength_model": float(payload.get("strength_model") if payload.get("strength_model") is not None else 0.85),
            "strength_clip": float(payload.get("strength_clip") if payload.get("strength_clip") is not None else 0.85),
            "reference_image_path": rel_path,
            "lock_in_scene": bool(payload.get("lock_in_scene", True)),
        })

        self.draft_discard_asset(draft_id)
        return {
            "status": "committed",
            "asset": saved_res["asset"],
            "locked_in_scene": saved_res["locked_in_scene"],
        }

    def draft_discard_asset(self, draft_id: str) -> dict:
        did = str(draft_id or "").strip()
        with self._lock:
            draft = self.asset_drafts.pop(did, None)
        if draft:
            for h in draft.get("history") or []:
                for k in ("path", "svg_path"):
                    raw_p = h.get(k, "")
                    if raw_p:
                        p = Path(raw_p)
                        if p.is_file():
                            p.unlink(missing_ok=True)
        elif self.drafts_dir.is_dir():
            for pat in (f"{did}_v*.png", f"{did}_v*.svg"):
                for p in self.drafts_dir.glob(pat):
                    p.unlink(missing_ok=True)
        return {"status": "discarded", "draft_id": did}

    def stage_shot(self, shot_id: str, payload: dict) -> dict:
        sid = str(shot_id or "").strip()
        if not sid:
            raise ValueError("shot_id khong hop le")
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object")
        fc_mod = _load("frame_compositor", FRAME_COMPOSITOR_MODULE_PATH)
        casting = fc_mod.normalize_frame_casting(payload)

        with self._lock:
            shots = (self.state.get("tracks") or {}).get("shots") or []
            target_shot = next(
                (s for s in shots if isinstance(s, dict) and s.get("shot_id") == sid),
                None,
            )
            if target_shot is None:
                raise KeyError(f"Shot not found: {sid}")
            registry = self._load_asset_registry()
            out_file = self.staging_dir / f"{sid}_staged.png"
            comp_res = fc_mod.compose_frame(casting, registry, out_file)

            casting["staged_reference_path"] = comp_res["staged_reference_path"]
            target_shot["frame_casting"] = casting

            locks = self.state.setdefault("global_locks", {})
            env_id = casting.get("environment_id")
            if env_id and not locks.get("environment_id"):
                env_entry = registry.get_asset(env_id)
                locks["environment_id"] = env_id
                if isinstance(env_entry, dict):
                    locks["environment_reference_image"] = (
                        registry.get_reference_image(env_id)
                        or env_entry.get("reference_image_path")
                    )
            self._sync_disk()

        return {
            "status": "staged",
            "shot_id": sid,
            "frame_casting": casting,
            "staged_image_url": f"/api/staging/file/{out_file.name}",
            "spatial_description": comp_res["spatial_description"],
            "skipped_assets": comp_res["skipped_assets"],
        }

    def generate_asset_3d(
        self,
        asset_id: str,
        payload: dict,
        env_path: Path | None = None,
    ) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("Expected JSON object")
        aid = (asset_id or "").strip()
        if not aid or not ASSET_ID_RE.match(aid):
            raise ValueError("Invalid asset_id: must match [A-Za-z0-9_-]+")

        registry = self._load_asset_registry()
        entry = registry.get_asset(aid)
        if entry is None:
            raise KeyError(f"Asset not found: {aid}")

        ref_img = registry.get_reference_image(aid)
        if not ref_img:
            raw_ref = entry.get("reference_image_path")
            if raw_ref and (self.assets_dir / Path(raw_ref).name).is_file():
                ref_img = str(self.assets_dir / Path(raw_ref).name)
        if not ref_img:
            raise ValueError(f"Asset {aid} chua co anh 2D (reference_image_path) de dung 3D")

        cfg_mgr = _load("config_manager", CONFIG_MANAGER_PATH)
        dotenv = cfg_mgr.parse_dotenv(env_path) if env_path is not None else cfg_mgr.parse_dotenv()
        default_provider = (
            os.environ.get("DEFAULT_3D_PROVIDER", "").strip()
            or str(dotenv.get("DEFAULT_3D_PROVIDER", "")).strip()
            or "local_relief"
        )
        provider = str(payload.get("provider") or default_provider).strip()

        mg_mod = _load("mesh_generator", MESH_GENERATOR_MODULE_PATH)
        self.assets_3d_dir.mkdir(parents=True, exist_ok=True)
        out_glb = self.assets_3d_dir / f"{aid}.glb"

        options = {
            "depth_scale": float(payload.get("depth_scale", 0.18)),
            "thickness": float(payload.get("thickness", 0.08)),
            "grid_size": int(payload.get("grid_size", 48)),
            "dotenv_path": env_path,
        }
        res = mg_mod.generate_3d_from_image(
            ref_img,
            out_glb,
            provider=provider,
            options=options,
        )

        stats = {
            "vertex_count": int(res.get("vertex_count", 0)),
            "triangle_count": int(res.get("triangle_count", 0)),
            "file_size_bytes": int(res.get("file_size_bytes", out_glb.stat().st_size)),
        }
        try:
            rel_glb = str(out_glb.relative_to(REPO))
        except ValueError:
            rel_glb = str(out_glb)

        registry.upsert_asset(
            aid,
            {
                "model_3d_path": rel_glb,
                "model_3d_provider": res.get("provider", provider),
                "model_3d_stats": stats,
            },
        )

        return {
            "status": "ok",
            "asset_id": aid,
            "provider": res.get("provider", provider),
            "model_3d_url": f"/api/assets/3d/{out_glb.name}",
            "stats": stats,
        }


def _make_handler(session: StudioSession, static_root: Path, env_path: Path | None = None):
    cfg_mgr = _load("config_manager", CONFIG_MANAGER_PATH)

    class StudioHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict | list:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def _serve_file(self, file_path: Path) -> None:
            if not file_path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return
            ctype, _ = mimetypes.guess_type(str(file_path))
            data = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/api/settings":
                self._send_json(HTTPStatus.OK, cfg_mgr.load_settings(env_path=env_path))
                return
            if path == "/api/models":
                qs = parse_qs(parsed.query)
                prov = str(qs.get("provider", ["openai"])[0] or "openai").strip().lower()
                if prov not in ("openai", "llm"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"Invalid provider: {prov}"})
                    return
                self._send_json(HTTPStatus.OK, cfg_mgr.fetch_available_models(provider=prov))
                return
            if path == "/api/assets":
                qs = parse_qs(parsed.query)
                atype = qs.get("asset_type", [None])[0]
                try:
                    self._send_json(HTTPStatus.OK, session.list_assets(asset_type=atype))
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return
            if path.startswith("/api/staging/file/"):
                raw_name = path[len("/api/staging/file/"):]
                decoded_name = unquote(raw_name)
                if (
                    not decoded_name
                    or ".." in raw_name
                    or ".." in decoded_name
                    or "/" in decoded_name
                    or "\\" in decoded_name
                ):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                staging_root = session.staging_dir.resolve()
                target = (staging_root / decoded_name).resolve()
                if target.parent != staging_root:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                if not target.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Staged file not found"})
                    return
                data = target.read_bytes()
                ctype = "image/svg+xml; charset=utf-8" if target.suffix.lower() == ".svg" else "image/png"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            if path.startswith("/api/assets/draft/file/"):
                raw_name = path[len("/api/assets/draft/file/"):]
                decoded_name = unquote(raw_name)
                if (
                    not decoded_name
                    or ".." in raw_name
                    or ".." in decoded_name
                    or "/" in decoded_name
                    or "\\" in decoded_name
                ):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                drafts_root = session.drafts_dir.resolve()
                target = (drafts_root / decoded_name).resolve()
                if target.parent != drafts_root:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                if not target.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Draft file not found"})
                    return
                data = target.read_bytes()
                ctype = "image/svg+xml; charset=utf-8" if target.suffix.lower() == ".svg" else "image/png"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            if path.startswith("/api/assets/3d/"):
                raw_name = path[len("/api/assets/3d/"):]
                decoded_name = unquote(raw_name)
                if (
                    not decoded_name
                    or ".." in raw_name
                    or ".." in decoded_name
                    or "/" in decoded_name
                    or "\\" in decoded_name
                ):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                assets_3d_root = session.assets_3d_dir.resolve()
                target = (assets_3d_root / decoded_name).resolve()
                if target.parent != assets_3d_root:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                if not target.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "3D model file not found"})
                    return
                data = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "model/gltf-binary")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            if path.startswith("/api/assets/file/"):
                raw_name = path[len("/api/assets/file/"):]
                decoded_name = unquote(raw_name)
                if (
                    not decoded_name
                    or ".." in raw_name
                    or ".." in decoded_name
                    or "/" in decoded_name
                    or "\\" in decoded_name
                ):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                assets_root = session.assets_dir.resolve()
                target = (assets_root / decoded_name).resolve()
                if target.parent != assets_root:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                if not target.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Asset file not found"})
                    return
                ctype, _ = mimetypes.guess_type(str(target))
                if target.suffix.lower() == ".svg":
                    ctype = "image/svg+xml; charset=utf-8"
                data = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/state":
                self._send_json(HTTPStatus.OK, session.get_state())
                return
            if path == "/api/project":
                self._send_json(HTTPStatus.OK, session.get_project_info())
                return
            if path == "/api/scenes":
                self._send_json(HTTPStatus.OK, session.list_scenes())
                return
            if path == "/api/estimate":
                qs = parse_qs(parsed.query)
                engine = qs.get("engine", ["kling"])[0]
                lip_sync = qs.get("lip_sync", ["false"])[0].strip().lower() in ("1", "true", "yes")
                vision_qa = qs.get("vision_qa", ["true"])[0].strip().lower() in ("1", "true", "yes")
                try:
                    max_retries = int(qs.get("max_retries", ["2"])[0])
                    est = session.estimate_cost(
                        engine=engine,
                        lip_sync=lip_sync,
                        vision_qa=vision_qa,
                        max_retries=max_retries,
                    )
                    self._send_json(HTTPStatus.OK, est)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            if path == "/api/preview":
                try:
                    self._send_json(HTTPStatus.OK, session.get_preview())
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return
            if path == "/api/checkpoint":
                self._send_json(HTTPStatus.OK, session.get_checkpoint_status())
                return
            if path == "/api/render-status":
                qs = parse_qs(parsed.query)
                job_id = qs.get("job_id", [None])[0]
                st = session.get_render_status(job_id)
                if st is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown job_id: {job_id}"})
                    return
                self._send_json(HTTPStatus.OK, st)
                return
            if path == "/api/render-report":
                qs = parse_qs(parsed.query)
                job_id = qs.get("job_id", [None])[0]
                rep = session.get_render_report(job_id)
                if rep is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Render report not found"})
                    return
                self._send_json(HTTPStatus.OK, rep)
                return
            if path == "/api/audio":
                qs = parse_qs(parsed.query)
                audio_id = qs.get("audio_id", [None])[0]
                ap = session.get_audio_asset_path(audio_id)
                if ap is None or not ap.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Audio asset not found: {audio_id}"})
                    return
                ctype = "audio/mpeg" if ap.suffix.lower() == ".mp3" else "audio/wav"
                data = ap.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/render-video":
                qs = parse_qs(parsed.query)
                job_id = qs.get("job_id", [None])[0]
                vp = session.get_render_video_path(job_id)
                if vp is None or not vp.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Rendered video not found"})
                    return
                data = vp.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            if path in ("/", "/index.html"):
                self._serve_file(static_root / "index.html")
                return
            if path.startswith("/static/"):
                rel = path[len("/static/"):].lstrip("/")
                target = (static_root / rel).resolve()
                if static_root.resolve() not in target.parents and target != static_root.resolve():
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                self._serve_file(target)
                return
            if path == "/api/settings":
                if not isinstance(body, dict):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected JSON object"})
                    return
                values = body.get("values") if isinstance(body.get("values"), dict) else {}
                clear_keys = body.get("clear_keys") if isinstance(body.get("clear_keys"), list) else []
                try:
                    updated = cfg_mgr.save_settings(values, env_path=env_path, clear_keys=clear_keys)
                    self._send_json(HTTPStatus.OK, {"status": "saved", "settings": updated})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/settings/test":
                if not isinstance(body, dict) or not isinstance(body.get("target"), str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected {target: 'comfyui'|'llm'}"})
                    return
                res = cfg_mgr.test_connection(
                    body["target"],
                    config=body.get("config") if isinstance(body.get("config"), dict) else None,
                    env_path=env_path,
                )
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/project/select-scene":
                if not isinstance(body, dict) or not isinstance(body.get("scene_id"), str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected {scene_id: '...'}"})
                    return
                try:
                    res = session.select_scene(body["scene_id"])
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/project/package":
                if not isinstance(body, dict):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected JSON object"})
                    return
                dest_dir = body.get("dest_dir")
                source_dir = body.get("source_dir")
                create_zip = bool(body.get("create_zip", True))
                try:
                    res = session.package_project(
                        dest_dir=dest_dir,
                        create_zip=create_zip,
                        source_dir=source_dir,
                    )
                    self._send_json(HTTPStatus.OK, res)
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/scene/create":
                if not isinstance(body, dict) or not isinstance(body.get("prompt"), str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected {prompt: '...'}"})
                    return
                try:
                    res = session.create_scene(
                        prompt=body["prompt"],
                        theme=body.get("theme"),
                        scene_name=body.get("scene_name"),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/scene/load":
                if not isinstance(body, dict) or not isinstance(body.get("state_path"), str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected {state_path: '...'}"})
                    return
                try:
                    res = session.load_scene(body["state_path"])
                    self._send_json(HTTPStatus.OK, res)
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/assets":
                try:
                    res = session.upsert_asset(body)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/recommend-mode":
                try:
                    res = session.draft_recommend_mode(body)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/sync-png":
                try:
                    res = session.draft_sync_png(body)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/generate":
                try:
                    res = session.draft_generate_asset(body, env_path=env_path)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/upload":
                try:
                    res = session.draft_upload_asset(body)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/refine":
                try:
                    res = session.draft_refine_asset(body, env_path=env_path)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/commit":
                try:
                    res = session.draft_commit_asset(body)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/generate":
                try:
                    res = session.generate_asset_with_ai(body, env_path=env_path)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path.startswith("/api/assets/") and path.endswith("/generate-3d"):
                asset_id = unquote(path[len("/api/assets/"):-len("/generate-3d")]).strip("/")
                try:
                    res = session.generate_asset_3d(asset_id, body, env_path=env_path)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path.startswith("/api/shots/") and path.endswith("/staging"):
                shot_id = unquote(path[len("/api/shots/"):-len("/staging")]).strip("/")
                try:
                    res = session.stage_shot(shot_id, body)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/assets/draft/"):
                draft_id = unquote(path[len("/api/assets/draft/"):]).strip("/")
                res = session.draft_discard_asset(draft_id)
                self._send_json(HTTPStatus.OK, res)
                return
            if path.startswith("/api/assets/"):
                asset_id = unquote(path[len("/api/assets/"):]).strip("/")
                try:
                    res = session.delete_asset(asset_id)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json()
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON: {exc}"})
                return

            if path == "/api/patch":
                if isinstance(body, list):
                    ops = body
                    strict = False
                elif isinstance(body, dict):
                    ops = body.get("ops")
                    strict = bool(body.get("strict", False))
                else:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected list or {ops: [...]}"})
                    return
                if not isinstance(ops, list):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'ops' must be a list"})
                    return
                try:
                    res = session.apply_patch(ops, strict=strict)
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/undo":
                try:
                    self._send_json(HTTPStatus.OK, session.undo())
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/redo":
                try:
                    self._send_json(HTTPStatus.OK, session.redo())
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/chat":
                if not isinstance(body, dict) or not isinstance(body.get("message"), str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected {message: '...'}"})
                    return
                res = session.chat(body["message"])
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/render":
                engine = body.get("engine", "local_comfyui") if isinstance(body, dict) else "local_comfyui"
                fallback_engine = body.get("fallback_engine") if isinstance(body, dict) else None
                video_model = body.get("video_model") if isinstance(body, dict) else None
                lip_sync = bool(body.get("lip_sync", False)) if isinstance(body, dict) else False
                resume = bool(body.get("resume", False)) if isinstance(body, dict) else False
                raw_budget = body.get("max_budget_usd") if isinstance(body, dict) else None
                max_budget_usd = None
                if raw_budget is not None and raw_budget != "":
                    try:
                        max_budget_usd = float(raw_budget)
                    except (TypeError, ValueError):
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "max_budget_usd must be a number"})
                        return
                try:
                    res = session.start_render(
                        engine=engine,
                        lip_sync=lip_sync,
                        max_budget_usd=max_budget_usd,
                        resume=resume,
                        fallback_engine=fallback_engine,
                        video_model=video_model,
                    )
                    self._send_json(HTTPStatus.ACCEPTED, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/models/discover":
                if not isinstance(body, dict):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected JSON object"})
                    return
                prov = str(body.get("provider") or "openai").strip().lower()
                if prov not in ("openai", "llm"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"Invalid provider: {prov}"})
                    return
                res = cfg_mgr.fetch_available_models(
                    provider=prov,
                    api_key=body.get("api_key"),
                    base_url=body.get("base_url"),
                )
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/settings":
                if not isinstance(body, dict):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected JSON object"})
                    return
                values = body.get("values") if isinstance(body.get("values"), dict) else {}
                clear_keys = body.get("clear_keys") if isinstance(body.get("clear_keys"), list) else []
                try:
                    updated = cfg_mgr.save_settings(values, env_path=env_path, clear_keys=clear_keys)
                    self._send_json(HTTPStatus.OK, {"status": "saved", "settings": updated})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/settings/test":
                if not isinstance(body, dict) or not isinstance(body.get("target"), str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected {target: 'comfyui'|'llm'}"})
                    return
                res = cfg_mgr.test_connection(
                    body["target"],
                    config=body.get("config") if isinstance(body.get("config"), dict) else None,
                    env_path=env_path,
                )
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/project/select-scene":
                if not isinstance(body, dict) or not isinstance(body.get("scene_id"), str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected {scene_id: '...'}"})
                    return
                try:
                    res = session.select_scene(body["scene_id"])
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/project/package":
                if not isinstance(body, dict):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected JSON object"})
                    return
                dest_dir = body.get("dest_dir")
                source_dir = body.get("source_dir")
                create_zip = bool(body.get("create_zip", True))
                try:
                    res = session.package_project(
                        dest_dir=dest_dir,
                        create_zip=create_zip,
                        source_dir=source_dir,
                    )
                    self._send_json(HTTPStatus.OK, res)
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/scene/create":
                if not isinstance(body, dict) or not isinstance(body.get("prompt"), str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected {prompt: '...'}"})
                    return
                try:
                    res = session.create_scene(
                        prompt=body["prompt"],
                        theme=body.get("theme"),
                        scene_name=body.get("scene_name"),
                    )
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/scene/load":
                if not isinstance(body, dict) or not isinstance(body.get("state_path"), str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected {state_path: '...'}"})
                    return
                try:
                    res = session.load_scene(body["state_path"])
                    self._send_json(HTTPStatus.OK, res)
                except PermissionError as exc:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/assets":
                try:
                    res = session.upsert_asset(body)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/recommend-mode":
                try:
                    res = session.draft_recommend_mode(body)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/sync-png":
                try:
                    res = session.draft_sync_png(body)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/generate":
                try:
                    res = session.draft_generate_asset(body, env_path=env_path)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/upload":
                try:
                    res = session.draft_upload_asset(body)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/refine":
                try:
                    res = session.draft_refine_asset(body, env_path=env_path)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/draft/commit":
                try:
                    res = session.draft_commit_asset(body)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path == "/api/assets/generate":
                try:
                    res = session.generate_asset_with_ai(body, env_path=env_path)
                    self._send_json(HTTPStatus.OK, res)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path.startswith("/api/assets/") and path.endswith("/generate-3d"):
                asset_id = unquote(path[len("/api/assets/"):-len("/generate-3d")]).strip("/")
                try:
                    res = session.generate_asset_3d(asset_id, body, env_path=env_path)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            if path.startswith("/api/shots/") and path.endswith("/staging"):
                shot_id = unquote(path[len("/api/shots/"):-len("/staging")]).strip("/")
                try:
                    res = session.stage_shot(shot_id, body)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/assets/draft/"):
                draft_id = unquote(path[len("/api/assets/draft/"):]).strip("/")
                res = session.draft_discard_asset(draft_id)
                self._send_json(HTTPStatus.OK, res)
                return
            if path.startswith("/api/assets/"):
                asset_id = unquote(path[len("/api/assets/"):]).strip("/")
                try:
                    res = session.delete_asset(asset_id)
                    self._send_json(HTTPStatus.OK, res)
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})

    return StudioHandler


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def create_studio_server(
    state_path: str | Path,
    host: str = "127.0.0.1",
    port: int = 8080,
    static_dir: str | Path | None = None,
    render_runner=None,
    env_path: str | Path | None = None,
    asset_registry_path: str | Path | None = None,
    assets_dir: str | Path | None = None,
) -> ThreadingHTTPServer:
    """Create and bind a ThreadingHTTPServer for the Local Web Studio."""
    resolved_env_path = Path(env_path) if env_path is not None else (REPO / ".env")
    cfg_mgr = _load("config_manager", CONFIG_MANAGER_PATH)
    cfg_mgr.load_dotenv_into_environ(env_path=resolved_env_path, override=False)
    session = StudioSession(
        state_path,
        render_runner=render_runner,
        asset_registry_path=asset_registry_path,
        assets_dir=assets_dir,
    )
    static_root = Path(static_dir) if static_dir else STATIC_DIR
    handler = _make_handler(session, static_root, env_path=resolved_env_path)
    return _ReusableThreadingHTTPServer((host, int(port)), handler)


def serve_studio(
    state_path: str | Path,
    host: str = "127.0.0.1",
    port: int = 8080,
) -> int:
    """Start the Studio server and block until interrupted."""
    server = create_studio_server(state_path, host=host, port=port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    print(f"STUDIO: Dang chay Local Web Studio tai {url}", flush=True)
    print(f"  Sequence state: {Path(state_path).resolve()}", flush=True)
    print(f"  Mo trinh duyet tai: {url}", flush=True)
    print("  Nhan Ctrl+C de dung server.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
    return 0
