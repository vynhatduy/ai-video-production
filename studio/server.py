#!/usr/bin/env python3
"""Lightweight Local Web Studio HTTP Server (v2.0.0).

Uses Python stdlib ``http.server.ThreadingHTTPServer`` to expose:
- ``GET  /api/state``   -> current sequence-state.json
- ``GET  /api/preview`` -> timeline/canvas/audio payload from html_preview_generator
- ``POST /api/patch``   -> apply Domain Patch Operations via Safety Loop
- ``POST /api/undo``    -> restore previous state snapshot
- ``POST /api/redo``    -> restore undone state snapshot
- ``POST /api/chat``    -> parse natural language edit request via chat_agent
- ``GET  /`` & ``/static/*`` -> serve studio/static/
"""
from __future__ import annotations

import copy
import importlib.util
import json
import mimetypes
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO / "studio" / "static"
STATE_MANAGER_PATH = REPO / "pipeline" / "state_manager.py"
PATCH_ENGINE_PATH = REPO / "pipeline" / "patch_engine.py"
PREVIEW_GEN_PATH = REPO / "generation-adapter" / "html_preview_generator.py"
AUDIO_ENGINE_PATH = REPO / "pipeline" / "audio_engine.py"
CHAT_AGENT_PATH = REPO / "studio" / "chat_agent.py"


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

    def __init__(self, state_path: str | Path) -> None:
        self.state_path = Path(state_path).resolve()
        if not self.state_path.is_file():
            raise FileNotFoundError(f"Sequence state not found: {self.state_path}")
        self.state_dir = self.state_path.parent
        self.state: dict = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self._lock = threading.Lock()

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
            if path == "/api/preview":
                try:
                    self._send_json(HTTPStatus.OK, session.get_preview())
                except Exception as exc:  # noqa: BLE001
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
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

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})

    return StudioHandler


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def create_studio_server(
    state_path: str | Path,
    host: str = "127.0.0.1",
    port: int = 8080,
    static_dir: str | Path | None = None,
) -> ThreadingHTTPServer:
    """Create and bind a ThreadingHTTPServer for the Local Web Studio."""
    session = StudioSession(state_path)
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
