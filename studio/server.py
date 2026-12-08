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

import copy
import importlib.util
import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REPO = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO / "studio" / "static"
STATE_MANAGER_PATH = REPO / "pipeline" / "state_manager.py"
PATCH_ENGINE_PATH = REPO / "pipeline" / "patch_engine.py"
PREVIEW_GEN_PATH = REPO / "generation-adapter" / "html_preview_generator.py"
AUDIO_ENGINE_PATH = REPO / "pipeline" / "audio_engine.py"
CHAT_AGENT_PATH = REPO / "studio" / "chat_agent.py"
COMFYUI_EXPORTER_PATH = REPO / "generation-adapter" / "drivers" / "comfyui_exporter.py"
FFMPEG_RENDERER_PATH = REPO / "pipeline" / "ffmpeg_local_renderer.py"
RENDER_EXECUTOR_PATH = REPO / "pipeline" / "render_executor.py"
RENDER_CHECKPOINT_PATH = REPO / "pipeline" / "render_checkpoint.py"
COST_ESTIMATOR_PATH = REPO / "pipeline" / "cost_estimator.py"

SUPPORTED_ENGINES = ("local_comfyui", "cloud_kling", "cloud_wan")
CLOUD_ENGINES = {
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

    def __init__(self, state_path: str | Path, render_runner=None) -> None:
        self.state_path = Path(state_path).resolve()
        if not self.state_path.is_file():
            raise FileNotFoundError(f"Sequence state not found: {self.state_path}")
        self.state_dir = self.state_path.parent
        self.state: dict = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self._lock = threading.Lock()
        self.render_jobs: dict[str, dict] = {}
        self.latest_render_job_id: str | None = None
        self._render_runner = render_runner or self._default_render_runner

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
        exporter.export_comfyui_bundle(manifest_path, bundle_dir)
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

        job_id = f"render_{uuid.uuid4().hex[:8]}"
        with self._lock:
            total_frames = int(self.state.get("total_frames", 0))
            job = {
                "job_id": job_id,
                "engine": engine,
                "fallback_engine": norm_fallback,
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

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        return {
            "job_id": job_id,
            "status": "queued",
            "engine": engine,
            "fallback_engine": norm_fallback,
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


def _make_handler(session: StudioSession, static_root: Path):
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
            if path == "/api/state":
                self._send_json(HTTPStatus.OK, session.get_state())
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
                    )
                    self._send_json(HTTPStatus.ACCEPTED, res)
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
) -> ThreadingHTTPServer:
    """Create and bind a ThreadingHTTPServer for the Local Web Studio."""
    session = StudioSession(state_path, render_runner=render_runner)
    static_root = Path(static_dir) if static_dir else STATIC_DIR
    handler = _make_handler(session, static_root)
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
