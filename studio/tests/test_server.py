#!/usr/bin/env python3
"""TDD unit & integration tests for studio/server.py."""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SERVER_PATH = REPO / "studio" / "server.py"
COMPOSER_PATH = REPO / "composer" / "scene_composer.py"
STATE_MANAGER_PATH = REPO / "pipeline" / "state_manager.py"
SCRIPT02_PATH = REPO / "composer" / "examples" / "office-coffee-break.script.json"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _http_json(url: str, method: str = "GET", payload: dict | list | None = None) -> tuple[int, dict]:
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class TestStudioServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.composer = _load("scene_composer", COMPOSER_PATH)
        cls.sm = _load("state_manager", STATE_MANAGER_PATH)

    def _create_state_file(self, tmp: str) -> Path:
        out_dir = Path(tmp) / "SCENE_002"
        self.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
        state_path = out_dir / "sequence-state.json"
        if not state_path.is_file():
            self.sm.build_sequence_state(out_dir / "sequence-manifest.json", state_path)
        return state_path

    def test_get_state_patch_undo_redo_and_chat_endpoints(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            server = srv_mod.create_studio_server(state_path, port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"

                # 1. GET /api/state
                code, state = _http_json(f"{base}/api/state")
                self.assertEqual(code, 200)
                self.assertEqual(state["sequence_id"], "SCENE_002")
                orig_hash = state["audit_status"]["state_hash"]
                orig_frames = state["total_frames"]
                shot1_ev = state["tracks"]["shots"][0]["blueprint"]["motion_timeline"][0]["motion_id"]

                # 2. GET /api/preview
                code_prev, preview = _http_json(f"{base}/api/preview")
                self.assertEqual(code_prev, 200)
                self.assertEqual(preview["sequence_id"], "SCENE_002")
                self.assertIn("frames", preview)

                # 3. POST /api/patch
                ops = [
                    {
                        "op": "update_event_duration",
                        "shot_id": "SCENE_002_SHOT_001",
                        "motion_id": shot1_ev,
                        "delta_sec": 0.5,
                    }
                ]
                code_p, res_p = _http_json(
                    f"{base}/api/patch", method="POST", payload={"ops": ops, "strict": True}
                )
                self.assertEqual(code_p, 200)
                self.assertEqual(res_p["status"], "ok")
                self.assertFalse(res_p["report"]["rolled_back"])
                self.assertEqual(res_p["state"]["total_frames"], orig_frames + 12)
                self.assertTrue(res_p["can_undo"])
                self.assertFalse(res_p["can_redo"])
                patched_hash = res_p["state"]["audit_status"]["state_hash"]
                self.assertNotEqual(patched_hash, orig_hash)

                # 4. POST /api/undo
                code_u, res_u = _http_json(f"{base}/api/undo", method="POST", payload={})
                self.assertEqual(code_u, 200)
                self.assertEqual(res_u["state"]["audit_status"]["state_hash"], orig_hash)
                self.assertEqual(res_u["state"]["total_frames"], orig_frames)
                self.assertFalse(res_u["can_undo"])
                self.assertTrue(res_u["can_redo"])

                # 5. POST /api/redo
                code_r, res_r = _http_json(f"{base}/api/redo", method="POST", payload={})
                self.assertEqual(code_r, 200)
                self.assertEqual(res_r["state"]["audit_status"]["state_hash"], patched_hash)
                self.assertEqual(res_r["state"]["total_frames"], orig_frames + 12)
                self.assertTrue(res_r["can_undo"])
                self.assertFalse(res_r["can_redo"])

                # 6. POST /api/chat
                code_c, res_c = _http_json(
                    f"{base}/api/chat",
                    method="POST",
                    payload={"message": "Đổi sang theme quảng cáo"},
                )
                self.assertEqual(code_c, 200)
                self.assertTrue(res_c["matched"])
                self.assertEqual(
                    res_c["ops"], [{"op": "apply_theme", "theme": "commercial-product"}]
                )
            finally:
                server.shutdown()
                server.server_close()

    def test_static_index_served_at_root(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            server = srv_mod.create_studio_server(state_path, port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    html = resp.read().decode("utf-8")
                    self.assertIn("<!doctype html>", html.lower())
                    self.assertIn("ai-chat", html)
            finally:
                server.shutdown()
                server.server_close()

    def test_cli_studio_missing_state_returns_two(self):
        import subprocess
        cli_path = REPO / "cli.py"
        res = subprocess.run(
            [sys.executable, str(cli_path), "studio", str(REPO / "no-such-state.json")],
            cwd=str(REPO),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 2)

    def test_cli_studio_starts_server_and_responds(self):
        import subprocess
        import time
        cli_path = REPO / "cli.py"
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            proc = subprocess.Popen(
                [sys.executable, str(cli_path), "studio", str(state_path), "--port", "18765"],
                cwd=str(REPO),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                ok = False
                for _ in range(30):
                    try:
                        code, data = _http_json("http://127.0.0.1:18765/api/state")
                        if code == 200 and data.get("sequence_id") == "SCENE_002":
                            ok = True
                            break
                    except Exception:
                        time.sleep(0.1)
                self.assertTrue(ok, "cli.py studio did not respond on port 18765")
            finally:
                proc.terminate()
                proc.wait(timeout=5)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()

    def test_render_and_render_status_endpoints(self):
        import time

        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            fake_mp4 = Path(tmp) / "fake_final.mp4"
            fake_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

            def fake_render_runner(session_obj, job_id, update_cb):
                total = int(session_obj.state.get("total_frames", 138))
                update_cb(stage="comfyui", progress=35, current_frame=10, total_frames=total, message="Đang sinh frame 10/138")
                time.sleep(0.05)
                update_cb(stage="ffmpeg_mux", progress=85, current_frame=total, total_frames=total, message="Đang mux audio...")
                return fake_mp4

            server = srv_mod.create_studio_server(
                state_path, port=0, render_runner=fake_render_runner
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"

                # Idle before any job
                code_idle, st_idle = _http_json(f"{base}/api/render-status")
                self.assertEqual(code_idle, 200)
                self.assertEqual(st_idle["status"], "idle")

                # Start render
                code_start, res_start = _http_json(
                    f"{base}/api/render", method="POST", payload={}
                )
                self.assertEqual(code_start, 202)
                self.assertIn("job_id", res_start)
                job_id = res_start["job_id"]

                # Poll until done
                final_st = None
                for _ in range(40):
                    code_s, st = _http_json(f"{base}/api/render-status?job_id={job_id}")
                    self.assertEqual(code_s, 200)
                    self.assertEqual(st["job_id"], job_id)
                    if st["status"] == "done":
                        final_st = st
                        break
                    time.sleep(0.05)
                self.assertIsNotNone(final_st)
                self.assertEqual(final_st["progress"], 100)
                self.assertIn("video_url", final_st)

                # Fetch rendered video bytes
                with urllib.request.urlopen(f"{base}{final_st['video_url']}", timeout=5) as vresp:
                    self.assertEqual(vresp.status, 200)
                    self.assertEqual(vresp.read(), b"\x00\x00\x00\x18ftypmp42")

                # Unknown job_id -> 404
                code_404, _ = _http_json(f"{base}/api/render-status?job_id=nonexistent")
                self.assertEqual(code_404, 404)
            finally:
                server.shutdown()
                server.server_close()

    def test_index_html_has_render_button_and_video_overlay_logic(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            server = srv_mod.create_studio_server(state_path, port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
                    html = resp.read().decode("utf-8")
                self.assertIn("btn-render", html)
                self.assertIn("Render Real Video", html)
                self.assertIn("render-engine", html)
                self.assertIn("cloud_kling", html)
                self.assertIn("cloud_wan", html)
                self.assertIn("/api/render", html)
                self.assertIn("/api/render-status", html)
                self.assertIn("ai-video-overlay", html)
            finally:
                server.shutdown()
                server.server_close()

    def test_cloud_render_missing_api_key_returns_400(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            server = srv_mod.create_studio_server(state_path, port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with mock.patch.dict(os.environ, {}, clear=True):
                    code_k, res_k = _http_json(
                        f"{base}/api/render",
                        method="POST",
                        payload={"engine": "cloud_kling"},
                    )
                    self.assertEqual(code_k, 400)
                    self.assertIn("KLING_API_KEY", res_k["error"])

                    code_w, res_w = _http_json(
                        f"{base}/api/render",
                        method="POST",
                        payload={"engine": "cloud_wan"},
                    )
                    self.assertEqual(code_w, 400)
                    self.assertIn("WAN_API_KEY", res_w["error"])

                    code_bad, _ = _http_json(
                        f"{base}/api/render",
                        method="POST",
                        payload={"engine": "unknown_engine"},
                    )
                    self.assertEqual(code_bad, 400)
            finally:
                server.shutdown()
                server.server_close()

    def test_cloud_render_reports_per_shot_progress(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            out_mp4 = pathlib.Path(tmp) / "cloud-final.mp4"

            def fake_cloud_runner(session_obj, job_id, update_cb):
                update_cb(
                    stage="cloud_poll",
                    progress=55,
                    shots_progress=[
                        {"shot_id": "SHOT_001", "status": "running", "progress": 45},
                        {"shot_id": "SHOT_002", "status": "completed", "progress": 100},
                    ],
                    message="Shot 1: 45% - Shot 2: 100%",
                )
                time.sleep(0.05)
                out_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
                return out_mp4

            server = srv_mod.create_studio_server(
                state_path, port=0, render_runner=fake_cloud_runner
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with mock.patch.dict(os.environ, {"KLING_API_KEY": "secret-kling"}):
                    code_start, res_start = _http_json(
                        f"{base}/api/render",
                        method="POST",
                        payload={"engine": "cloud_kling"},
                    )
                self.assertEqual(code_start, 202)
                job_id = res_start["job_id"]
                self.assertEqual(res_start["engine"], "cloud_kling")

                seen_shot_msg = False
                final_st = None
                for _ in range(40):
                    code_s, st = _http_json(f"{base}/api/render-status?job_id={job_id}")
                    self.assertEqual(code_s, 200)
                    if "Shot 1: 45%" in st.get("message", ""):
                        seen_shot_msg = True
                    if st["status"] == "done":
                        final_st = st
                        break
                    time.sleep(0.02)
                self.assertIsNotNone(final_st)
                self.assertTrue(seen_shot_msg)
                self.assertEqual(final_st["engine"], "cloud_kling")
                self.assertEqual(len(final_st.get("shots_progress", [])), 2)
            finally:
                server.shutdown()
                server.server_close()

    def test_render_report_endpoint_returns_qa_status(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)

            def fake_cloud_runner(session, job_id, update_cb):
                out_dir = session.state_dir / "video"
                out_dir.mkdir(parents=True, exist_ok=True)
                final_mp4 = out_dir / "final.mp4"
                final_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
                report = {
                    "executor_version": "1.1.0",
                    "mode": "cloud",
                    "engine": "cloud_kling",
                    "overall_status": "PASS",
                    "shots": [
                        {"shot_id": "SCENE_001_SHOT_001", "status": "completed", "qa_status": "PASS", "qa_retries": 1},
                        {"shot_id": "SCENE_001_SHOT_002", "status": "completed", "qa_status": "FAIL", "qa_retries": 2},
                    ],
                }
                (out_dir / "render-report.json").write_text(json.dumps(report), encoding="utf-8")
                update_cb(
                    stage="done",
                    progress=100,
                    shots_progress=report["shots"],
                    render_report=report,
                    message="Done",
                )
                return final_mp4

            server = srv_mod.create_studio_server(
                state_path,
                port=0,
                render_runner=fake_cloud_runner,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with mock.patch.dict(os.environ, {"KLING_API_KEY": "secret-kling"}):
                    code_start, res_start = _http_json(
                        f"{base}/api/render",
                        method="POST",
                        payload={"engine": "cloud_kling"},
                    )
                self.assertEqual(code_start, 202)
                job_id = res_start["job_id"]
                for _ in range(40):
                    _, st = _http_json(f"{base}/api/render-status?job_id={job_id}")
                    if st["status"] == "done":
                        break
                    time.sleep(0.02)
                code_rep, rep = _http_json(f"{base}/api/render-report?job_id={job_id}")
                self.assertEqual(code_rep, 200)
                self.assertEqual(rep["shots"][0]["qa_status"], "PASS")
                self.assertEqual(rep["shots"][1]["qa_status"], "FAIL")
                self.assertEqual(rep["shots"][1]["qa_retries"], 2)
            finally:
                server.shutdown()
                server.server_close()

    def test_audio_endpoint_serves_generated_cloud_audio(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            state_data = json.loads(state_path.read_text(encoding="utf-8"))
            scene_id = state_data.get("sequence_id") or "SCENE_001"
            raw_mp3 = state_path.parent / scene_id / "audio" / "raw" / "AUD_CLOUD_01.mp3"
            raw_mp3.parent.mkdir(parents=True, exist_ok=True)
            raw_mp3.write_bytes(b"ID3CLOUDMP3DATA")
            state_data.setdefault("tracks", {}).setdefault("audio_timeline", []).append({
                "audio_id": "AUD_CLOUD_01",
                "track_type": "tts",
                "start_sec": 0.0,
                "end_sec": 1.0,
                "asset_path": f"{scene_id}/audio/raw/AUD_CLOUD_01.mp3",
            })
            state_path.write_text(json.dumps(state_data), encoding="utf-8")

            server = srv_mod.create_studio_server(state_path, port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/api/audio?audio_id=AUD_CLOUD_01") as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "audio/mpeg")
                    self.assertEqual(resp.read(), b"ID3CLOUDMP3DATA")
            finally:
                server.shutdown()
                server.server_close()

    def test_studio_ui_has_lip_sync_checkbox_and_api_render_forwards_flag(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            observed_flags = []
            out_mp4 = pathlib.Path(tmp) / "ls-final.mp4"

            def fake_runner(session_obj, job_id, update_cb):
                observed_flags.append(session_obj.render_jobs[job_id].get("lip_sync"))
                out_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
                return out_mp4

            server = srv_mod.create_studio_server(
                state_path, port=0, render_runner=fake_runner
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
                    html = resp.read().decode("utf-8")
                self.assertIn("enable-lip-sync", html)
                self.assertIn("Enable Lip-Sync", html)

                code, res = _http_json(
                    f"{base}/api/render",
                    method="POST",
                    payload={"engine": "local_comfyui", "lip_sync": True},
                )
                self.assertEqual(code, 202)
                self.assertTrue(res.get("lip_sync"))
                time.sleep(0.1)
                self.assertEqual(observed_flags, [True])
            finally:
                server.shutdown()
                server.server_close()

    def test_estimate_endpoint_and_max_budget_pass_through(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            observed_budgets = []
            out_mp4 = pathlib.Path(tmp) / "budget-final.mp4"

            def fake_runner(session_obj, job_id, update_cb):
                observed_budgets.append(session_obj.render_jobs[job_id].get("max_budget_usd"))
                out_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
                return out_mp4

            server = srv_mod.create_studio_server(
                state_path, port=0, render_runner=fake_runner
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
                    html = resp.read().decode("utf-8")
                self.assertIn("cost-estimate-badge", html)
                self.assertIn("max-budget-input", html)

                code_est, est = _http_json(
                    f"{base}/api/estimate?engine=kling&lip_sync=true&vision_qa=true&max_retries=2"
                )
                self.assertEqual(code_est, 200)
                self.assertEqual(est["engine"], "kling")
                self.assertIn("breakdown", est)
                self.assertIn("estimated_min_usd", est)
                self.assertIn("estimated_max_usd", est)

                code_r, res_r = _http_json(
                    f"{base}/api/render",
                    method="POST",
                    payload={"engine": "local_comfyui", "max_budget_usd": 1.25},
                )
                self.assertEqual(code_r, 202)
                self.assertAlmostEqual(res_r.get("max_budget_usd"), 1.25)
                time.sleep(0.1)
                self.assertEqual(observed_budgets, [1.25])
            finally:
                server.shutdown()
                server.server_close()

    def test_checkpoint_endpoint_and_resume_pass_through(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            video_dir = state_path.parent / "video"
            video_dir.mkdir(parents=True, exist_ok=True)
            cp_file = video_dir / "render-checkpoint.json"
            cp_file.write_text(
                json.dumps(
                    {
                        "version": "1.0",
                        "total_spent_usd": 0.42,
                        "shots": {
                            "shot-001": {"shot_id": "shot-001", "status": "COMPLETED", "spent_usd": 0.42},
                            "shot-002": {"shot_id": "shot-002", "status": "BUDGET_EXCEEDED", "spent_usd": 0.0},
                        },
                    }
                ),
                encoding="utf-8",
            )

            observed_resumes = []
            out_mp4 = pathlib.Path(tmp) / "resumed-final.mp4"

            def fake_runner(session_obj, job_id, update_cb):
                observed_resumes.append(session_obj.render_jobs[job_id].get("resume"))
                out_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
                return out_mp4

            server = srv_mod.create_studio_server(
                state_path, port=0, render_runner=fake_runner
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
                    html = resp.read().decode("utf-8")
                self.assertIn("resume-checkpoint-checkbox", html)

                code_cp, cp_data = _http_json(f"{base}/api/checkpoint")
                self.assertEqual(code_cp, 200)
                self.assertTrue(cp_data["exists"])
                self.assertEqual(cp_data["completed_shots"], ["shot-001"])
                self.assertEqual(cp_data["pending_shots"], ["shot-002"])
                self.assertAlmostEqual(cp_data["total_spent_usd"], 0.42)

                code_r, res_r = _http_json(
                    f"{base}/api/render",
                    method="POST",
                    payload={"engine": "local_comfyui", "resume": True},
                )
                self.assertEqual(code_r, 202)
                self.assertTrue(res_r.get("resume"))
                time.sleep(0.1)
                self.assertEqual(observed_resumes, [True])
            finally:
                server.shutdown()
                server.server_close()

    def test_api_render_accepts_and_validates_fallback_engine(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            out_mp4 = pathlib.Path(tmp) / "out.mp4"
            observed_fallbacks = []

            def fake_runner(session_obj, job_id, update_cb):
                observed_fallbacks.append(session_obj.render_jobs[job_id].get("fallback_engine"))
                out_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
                return out_mp4

            server = srv_mod.create_studio_server(
                state_path, port=0, render_runner=fake_runner
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
                    html = resp.read().decode("utf-8")
                self.assertIn("fallback-engine", html)
                self.assertIn("Fallback:", html)

                with mock.patch.dict(os.environ, {"KLING_API_KEY": "k", "WAN_API_KEY": "w"}):
                    code_ok, res_ok = _http_json(
                        f"{base}/api/render",
                        method="POST",
                        payload={"engine": "cloud_kling", "fallback_engine": "cloud_wan"},
                    )
                    self.assertEqual(code_ok, 202)
                    self.assertEqual(res_ok.get("fallback_engine"), "cloud_wan")

                    code_bad, _ = _http_json(
                        f"{base}/api/render",
                        method="POST",
                        payload={"engine": "cloud_kling", "fallback_engine": "bad_engine"},
                    )
                    self.assertEqual(code_bad, 400)
                time.sleep(0.1)
                self.assertEqual(observed_fallbacks, ["cloud_wan"])
            finally:
                server.shutdown()
                server.server_close()

    def test_render_overwrites_existing_nonempty_comfyui_bundle(self):
        """Re-rendering an existing scene must pass overwrite=True to export_comfyui_bundle."""
        srv_mod = _load("studio_server", SERVER_PATH)
        exporter_mod = _load("comfyui_exporter", srv_mod.COMFYUI_EXPORTER_PATH)
        renderer_mod = _load("ffmpeg_local_renderer", srv_mod.FFMPEG_RENDERER_PATH)

        with tempfile.TemporaryDirectory() as tmp:
            state_path = self._create_state_file(tmp)
            bundle_dir = state_path.parent / "comfyui-bundle"
            bundle_dir.mkdir(parents=True, exist_ok=True)
            (bundle_dir / "stale.txt").write_text("previous render artifact", encoding="utf-8")

            def fake_ffmpeg_render(manifest_path, video_dir, skip_approval=True, lip_sync=False):
                Path(video_dir).mkdir(parents=True, exist_ok=True)
                (Path(video_dir) / "final.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")

            with (
                mock.patch.object(
                    exporter_mod,
                    "export_comfyui_bundle",
                    wraps=exporter_mod.export_comfyui_bundle,
                ) as spy_export,
                mock.patch.object(
                    srv_mod.subprocess,
                    "run",
                    return_value=mock.Mock(returncode=1, stdout="", stderr=""),
                ),
                mock.patch.object(
                    renderer_mod,
                    "render",
                    side_effect=fake_ffmpeg_render,
                ),
            ):
                server = srv_mod.create_studio_server(state_path, port=0)
                port = server.server_address[1]
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    base = f"http://127.0.0.1:{port}"
                    code_start, res_start = _http_json(
                        f"{base}/api/render", method="POST", payload={"engine": "local_comfyui"}
                    )
                    self.assertEqual(code_start, 202)
                    job_id = res_start["job_id"]

                    final_st = None
                    for _ in range(300):
                        code_s, st = _http_json(f"{base}/api/render-status?job_id={job_id}")
                        self.assertEqual(code_s, 200)
                        if st["status"] in ("done", "error"):
                            final_st = st
                            break
                        time.sleep(0.05)

                    self.assertIsNotNone(final_st, "Render job did not finish in time")
                    self.assertEqual(
                        final_st["status"],
                        "done",
                        f"Expected render to succeed, got: {final_st}",
                    )
                    self.assertTrue(spy_export.called)
                    self.assertTrue(spy_export.call_args.kwargs.get("overwrite"))
                finally:
                    server.shutdown()
                    server.server_close()


class TestStudioServerProjectMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.composer = _load("scene_composer", COMPOSER_PATH)
        cls.sm = _load("state_manager", STATE_MANAGER_PATH)

    def _create_project_dir(self, tmp: str) -> Path:
        root = Path(tmp)
        s1_dir = root / "scenes" / "SCENE_002"
        self.composer.compose_scene(SCRIPT02_PATH, s1_dir, "both")
        s1_state = s1_dir / "sequence-state.json"
        if not s1_state.is_file():
            self.sm.build_sequence_state(s1_dir / "sequence-manifest.json", s1_state)

        # Second scene with distinct sequence_id
        s2_dir = root / "scenes" / "SCENE_003"
        s2_dir.mkdir(parents=True, exist_ok=True)
        state2 = json.loads(s1_state.read_text(encoding="utf-8"))
        state2["sequence_id"] = "SCENE_003"
        s2_state = s2_dir / "sequence-state.json"
        s2_state.write_text(json.dumps(state2, indent=2), encoding="utf-8")
        self.sm.sync_state_to_disk(state2, s2_dir)

        project = {
            "schema_version": "1.0",
            "project_id": "PROJ_STUDIO_TEST",
            "project_name": "Studio Multi-Scene Test",
            "fps": 24,
            "project_budget_usd": 10.0,
            "scenes": [
                {
                    "scene_id": "SCENE_001",
                    "order": 1,
                    "source_type": "state",
                    "source_path": "scenes/SCENE_001/sequence-state.json",
                    "transition_to_next": "cut",
                },
                {
                    "scene_id": "SCENE_002",
                    "order": 2,
                    "source_type": "state",
                    "source_path": "scenes/SCENE_002/sequence-state.json",
                    "transition_to_next": "cut",
                },
                {
                    "scene_id": "SCENE_003",
                    "order": 3,
                    "source_type": "state",
                    "source_path": "scenes/SCENE_003/sequence-state.json",
                    "transition_to_next": "cut",
                },
            ],
        }
        proj_path = root / "project.json"
        proj_path.write_text(json.dumps(project, indent=2), encoding="utf-8")

        report = {
            "schema_version": "1.0",
            "project_id": "PROJ_STUDIO_TEST",
            "project_name": "Studio Multi-Scene Test",
            "overall_status": "COMPLETED",
            "project_budget_usd": 10.0,
            "total_spent_usd": 2.5,
            "remaining_budget_usd": 7.5,
            "scenes": [
                {"scene_id": "SCENE_001", "order": 1, "status": "PENDING"},
                {"scene_id": "SCENE_002", "order": 2, "status": "COMPLETED"},
                {"scene_id": "SCENE_003", "order": 3, "status": "COMPLETED"},
            ],
        }
        (root / "project-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (root / "master-film.mp4").write_bytes(b"FAKE_MASTER_MP4")
        return proj_path

    def test_single_scene_mode_reports_single_scene_on_api_project(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            self.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
            state_path = out_dir / "sequence-state.json"
            if not state_path.is_file():
                self.sm.build_sequence_state(out_dir / "sequence-manifest.json", state_path)
            server = srv_mod.create_studio_server(state_path, port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                code, proj = _http_json(f"http://127.0.0.1:{port}/api/project")
                self.assertEqual(code, 200)
                self.assertEqual(proj["mode"], "single_scene")
                self.assertEqual(proj["active_scene_id"], "SCENE_002")
            finally:
                server.shutdown()
                server.server_close()

    def test_project_mode_endpoints_and_ui_elements(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            proj_path = self._create_project_dir(tmp)
            server = srv_mod.create_studio_server(proj_path, port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. HTML contains Project Bar elements
                with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
                    html = resp.read().decode("utf-8")
                self.assertIn("project-bar", html)
                self.assertIn("scene-switcher", html)
                self.assertIn("project-budget-badge", html)
                self.assertIn("btn-package-delivery", html)

                # 2. GET /api/project auto-selects first scene with sequence-state.json (SCENE_002)
                code, proj = _http_json(f"{base}/api/project")
                self.assertEqual(code, 200)
                self.assertEqual(proj["mode"], "project")
                self.assertEqual(proj["project_id"], "PROJ_STUDIO_TEST")
                self.assertEqual(proj["project_name"], "Studio Multi-Scene Test")
                self.assertEqual(proj["active_scene_id"], "SCENE_002")
                self.assertEqual(proj["project_budget_usd"], 10.0)
                self.assertEqual(proj["total_spent_usd"], 2.5)
                self.assertEqual(proj["remaining_budget_usd"], 7.5)
                self.assertEqual(len(proj["scenes"]), 3)
                self.assertFalse(proj["scenes"][0]["state_available"])
                self.assertTrue(proj["scenes"][1]["state_available"])
                self.assertTrue(proj["scenes"][2]["state_available"])

                # 3. GET /api/state reflects SCENE_002
                code_s1, st1 = _http_json(f"{base}/api/state")
                self.assertEqual(code_s1, 200)
                self.assertEqual(st1["sequence_id"], "SCENE_002")

                # 4. POST /api/project/select-scene -> SCENE_003
                code_sel, sel_res = _http_json(
                    f"{base}/api/project/select-scene",
                    method="POST",
                    payload={"scene_id": "SCENE_003"},
                )
                self.assertEqual(code_sel, 200)
                self.assertEqual(sel_res["active_scene_id"], "SCENE_003")

                code_s2, st2 = _http_json(f"{base}/api/state")
                self.assertEqual(code_s2, 200)
                self.assertEqual(st2["sequence_id"], "SCENE_003")

                # Selecting unavailable scene returns 400
                code_bad, _ = _http_json(
                    f"{base}/api/project/select-scene",
                    method="POST",
                    payload={"scene_id": "SCENE_001"},
                )
                self.assertEqual(code_bad, 400)

                # 5. POST /api/project/package
                pkg_dest = Path(tmp) / "delivered"
                code_pkg, pkg_res = _http_json(
                    f"{base}/api/project/package",
                    method="POST",
                    payload={"dest_dir": str(pkg_dest), "create_zip": True},
                )
                self.assertEqual(code_pkg, 200)
                self.assertEqual(pkg_res["package_type"], "multi_scene_project")
                self.assertGreaterEqual(pkg_res["artifact_count"], 2)
                self.assertTrue((pkg_dest / "delivery-manifest.json").is_file())
                self.assertTrue((Path(tmp) / "delivered.zip").is_file())
            finally:
                server.shutdown()
                server.server_close()


class TestStudioServerSettings(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.composer = _load("scene_composer", COMPOSER_PATH)
        cls.sm = _load("state_manager", STATE_MANAGER_PATH)

    def test_settings_endpoints_and_ui_elements(self):
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "SCENE_002"
            self.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
            state_path = out_dir / "sequence-state.json"
            if not state_path.is_file():
                self.sm.build_sequence_state(out_dir / "sequence-manifest.json", state_path)

            env_file = Path(tmp) / ".env"
            env_file.write_text("LLM_API_KEY=sk-initial-secret-9999\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {}, clear=True):
                server = srv_mod.create_studio_server(state_path, port=0, env_path=env_file)
                port = server.server_address[1]
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    # 1. HTML contains Settings modal & UI polish elements
                    with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
                        html = resp.read().decode("utf-8")
                    self.assertIn("btn-settings", html)
                    self.assertIn("settings-modal", html)
                    self.assertIn("controls-row-1", html)
                    self.assertIn("controls-row-2", html)
                    self.assertIn("computeContentBounds", html)

                    # 2. GET /api/settings masks secrets
                    code_get, get_res = _http_json(f"{base}/api/settings")
                    self.assertEqual(code_get, 200)
                    self.assertNotIn("sk-initial-secret-9999", json.dumps(get_res))
                    flat = {f["key"]: f for g in get_res["groups"] for f in g["fields"]}
                    self.assertTrue(flat["LLM_API_KEY"]["is_set"])
                    self.assertIn("••••", flat["LLM_API_KEY"]["masked_value"])

                    # 3. POST /api/settings writes .env & hot-reloads os.environ
                    code_post, post_res = _http_json(
                        f"{base}/api/settings",
                        method="POST",
                        payload={
                            "values": {
                                "KLING_API_KEY": "kling-hot-reload-5678",
                                "DEFAULT_RENDER_ENGINE": "cloud_kling",
                            },
                            "clear_keys": [],
                        },
                    )
                    self.assertEqual(code_post, 200)
                    self.assertEqual(post_res["status"], "saved")
                    self.assertEqual(os.environ.get("KLING_API_KEY"), "kling-hot-reload-5678")
                    self.assertIn("KLING_API_KEY=kling-hot-reload-5678", env_file.read_text(encoding="utf-8"))

                    # 4. POST /api/settings/test (mocked ComfyUI)
                    class _FakeResp:
                        status = 200
                        def __enter__(self):
                            return self
                        def __exit__(self, *args):
                            return False
                        def read(self):
                            return b'{"system": {"os": "linux"}}'

                    real_urlopen = urllib.request.urlopen

                    def _fake_urlopen_ok(req, *args, **kwargs):
                        url_str = req.full_url if hasattr(req, "full_url") else str(req)
                        if "/system_stats" in url_str:
                            return _FakeResp()
                        return real_urlopen(req, *args, **kwargs)

                    def _fake_urlopen_fail(req, *args, **kwargs):
                        url_str = req.full_url if hasattr(req, "full_url") else str(req)
                        if "/system_stats" in url_str:
                            raise OSError("refused")
                        return real_urlopen(req, *args, **kwargs)

                    with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen_ok):
                        code_t1, t1 = _http_json(
                            f"{base}/api/settings/test",
                            method="POST",
                            payload={"target": "comfyui", "config": {"COMFYUI_URL": "http://127.0.0.1:8188"}},
                        )
                        self.assertEqual(code_t1, 200)
                        self.assertTrue(t1["ok"])

                    # 5. POST /api/settings/test with target="openai" & UI checks
                    def _fake_urlopen_openai(req, *args, **kwargs):
                        url_str = req.full_url if hasattr(req, "full_url") else str(req)
                        if "/v1/models" in url_str:
                            return _FakeResp()
                        return real_urlopen(req, *args, **kwargs)

                    with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen_openai):
                        code_oai, oai_res = _http_json(
                            f"{base}/api/settings/test",
                            method="POST",
                            payload={"target": "openai", "config": {"OPENAI_API_KEY": "sk-test-oai"}},
                        )
                        self.assertEqual(code_oai, 200)
                        self.assertTrue(oai_res["ok"])

                    html_text = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")
                    self.assertIn('value="cloud_openai"', html_text)
                    self.assertIn("unified-openai-card", html_text)
                    self.assertIn("advanced-keys-details", html_text)
                    self.assertIn("OpenAI Ready", html_text)

                    with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen_fail):
                        code_t2, t2 = _http_json(
                            f"{base}/api/settings/test",
                            method="POST",
                            payload={"target": "comfyui", "config": {"COMFYUI_URL": "http://127.0.0.1:8188"}},
                        )
                        self.assertEqual(code_t2, 200)
                        self.assertFalse(t2["ok"])
                finally:
                    server.shutdown()
                    server.server_close()

    def test_settings_modal_dom_ids_and_groups_schema(self):
        import re
        cfg_mgr = _load("config_manager", REPO / "studio" / "config_manager.py")
        html = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")

        # 1. Every static ID referenced by $("...") or getElementById("...") must exist in HTML
        # (including dynamic cfg-<KEY> inputs created by renderSettingsModal)
        settings_payload = cfg_mgr.load_settings(env_path=REPO / ".nonexistent.env")
        ids_in_dom = set(re.findall(r"""\bid=["']([^"']+)["']""", html))
        for g in settings_payload["groups"]:
            for f in g["fields"]:
                ids_in_dom.add(f"cfg-{f['key']}")
        refs = set(re.findall(r"""\$\(\s*["']([^"']+)["']\s*\)""", html))
        refs |= set(re.findall(r"""getElementById\(\s*["']([^"']+)["']\s*\)""", html))
        missing_ids = sorted(refs - ids_in_dom)
        self.assertEqual(missing_ids, [], f"Missing DOM IDs referenced in JS: {missing_ids}")

        # 2. Settings JS must consume data.groups & unified_ready (matching config_manager.load_settings)
        group_ids = [g["id"] for g in settings_payload["groups"]]
        self.assertIn("unified_openai", group_ids)
        self.assertIn("ai_brain", group_ids)
        self.assertIn("cloud_video", group_ids)
        self.assertIn("audio_lipsync", group_ids)
        self.assertIn("local_render", group_ids)

        self.assertIn("data.groups", html)
        self.assertIn("unified_ready", html)
        self.assertNotIn("data.fields", html)
        self.assertNotIn("unified_openai_ready", html)

        # 3. Required Settings Modal controls across all 3 tabs
        for required_token in (
            "unified-openai-card",
            "btn-test-openai",
            "advanced-keys-details",
            "btn-test-comfyui",
            "cfg-input-wrap",
            "masked_value",
            "local_render",
            "COMFYUI_URL",
            "DEFAULT_RENDER_ENGINE",
        ):
            self.assertIn(required_token, html, f"Missing expected Settings UI token: {required_token}")
        self.assertNotIn("advDetails.open = true", html)


class TestStudioServerSceneCreationAndProUI(unittest.TestCase):
    composer = _load("composer_for_scene_ui_tests", COMPOSER_PATH)

    def _create_state_file(self, tmpdir: str) -> Path:
        out_dir = Path(tmpdir) / "scene"
        self.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
        return out_dir / "sequence-state.json"

    def test_scene_create_list_load_and_traversal_guard(self):
        import shutil
        srv_mod = _load("studio_server", SERVER_PATH)
        created_dirs: list[Path] = []
        with tempfile.TemporaryDirectory() as tmp:
            initial_state_path = self._create_state_file(tmp)
            server = srv_mod.create_studio_server(initial_state_path, port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. Invalid empty prompt -> 400
                code_bad, err_bad = _http_json(
                    f"{base}/api/scene/create",
                    method="POST",
                    payload={"prompt": "   ", "theme": "cinematic-atmospheric"},
                )
                self.assertEqual(code_bad, 400)
                self.assertIn("error", err_bad)

                # 2. POST /api/scene/create -> creates scene, synthesizes audio, switches active state
                code_cr, cr = _http_json(
                    f"{base}/api/scene/create",
                    method="POST",
                    payload={
                        "prompt": "Một người đứng dậy, đi tới bàn và cầm cốc",
                        "theme": "commercial-product",
                        "scene_name": "TDD Web Scene",
                    },
                )
                self.assertEqual(code_cr, 200, f"Unexpected response: {cr}")
                self.assertEqual(cr["status"], "ok")
                self.assertTrue(cr["scene_id"].startswith("SCENE_"))
                self.assertGreaterEqual(cr["shot_count"], 1)
                self.assertGreater(cr["duration_sec"], 0.0)
                self.assertIn(cr.get("parser_mode"), ("llm", "rule_based"))
                self.assertIsInstance(cr.get("templates_used"), list)
                self.assertGreaterEqual(len(cr["templates_used"]), 1)
                created_state = Path(cr["state_path"])
                if not created_state.is_absolute():
                    created_state = (REPO / created_state).resolve()
                self.assertTrue(created_state.is_file())
                created_dirs.append(created_state.parent)

                # Active state switched & undo stack reset
                code_st, st = _http_json(f"{base}/api/state")
                self.assertEqual(code_st, 200)
                self.assertEqual(st["sequence_id"], cr["scene_id"])
                self.assertEqual(st.get("active_theme"), "commercial-product")

                code_undo, _ = _http_json(f"{base}/api/undo", method="POST", payload={})
                self.assertEqual(code_undo, 400)

                # 3. GET /api/scenes lists the newly created scene
                code_ls, ls = _http_json(f"{base}/api/scenes")
                self.assertEqual(code_ls, 200)
                self.assertIn("scenes", ls)
                scene_ids = [s["scene_id"] for s in ls["scenes"]]
                self.assertIn(cr["scene_id"], scene_ids)

                # 4. POST /api/scene/load rejects path traversal outside workspace
                code_trav, _ = _http_json(
                    f"{base}/api/scene/load",
                    method="POST",
                    payload={"state_path": "../../etc/passwd"},
                )
                self.assertIn(code_trav, (400, 403))

                outside_file = Path(tmp) / "outside-state.json"
                outside_file.write_text(initial_state_path.read_text(encoding="utf-8"), encoding="utf-8")
                code_out, _ = _http_json(
                    f"{base}/api/scene/load",
                    method="POST",
                    payload={"state_path": str(outside_file)},
                )
                self.assertIn(code_out, (400, 403))

                # 5. POST /api/scene/load hot-loads a valid workspace scene
                code_ld, ld = _http_json(
                    f"{base}/api/scene/load",
                    method="POST",
                    payload={"state_path": cr["state_path"]},
                )
                self.assertEqual(code_ld, 200)
                self.assertEqual(ld["status"], "ok")
                self.assertEqual(ld["scene_id"], cr["scene_id"])
            finally:
                server.shutdown()
                server.server_close()
                for d in created_dirs:
                    shutil.rmtree(d, ignore_errors=True)

    def test_pro_nle_ui_elements_present_in_index_html(self):
        html_text = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")
        required_markers = [
            "+ Tạo cảnh mới",
            "btn-create-scene",
            "create-scene-modal",
            "AI Đạo diễn",
            "Chi tiết Shot",
            "tl-playhead",
            "tl-zoom-in",
            "tl-zoom-out",
            "resize-handle",
            "studio-toast",
            "/api/scene/create",
            "/api/scenes",
            "/api/scene/load",
        ]
        for marker in required_markers:
            self.assertIn(marker, html_text, f"Missing UI marker: {marker}")


class TestStudioServerAssetStudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.composer = _load("scene_composer", COMPOSER_PATH)
        cls.sm = _load("state_manager", STATE_MANAGER_PATH)

    def _create_state_file(self, tmp: str) -> Path:
        out_dir = Path(tmp) / "SCENE_002"
        self.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
        state_path = out_dir / "sequence-state.json"
        if not state_path.is_file():
            self.sm.build_sequence_state(out_dir / "sequence-manifest.json", state_path)
        return state_path

    def test_asset_studio_crud_upload_traversal_and_ui(self):
        import base64
        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_path = self._create_state_file(tmp)
            reg_path = tmp_path / "asset_registry.json"
            reg_path.write_text("{}", encoding="utf-8")
            assets_dir = tmp_path / "studio_assets"

            server = srv_mod.create_studio_server(
                state_path,
                port=0,
                asset_registry_path=reg_path,
                assets_dir=assets_dir,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"

                # 1. GET /api/assets initially
                code_get, data_get = _http_json(f"{base}/api/assets")
                self.assertEqual(code_get, 200)
                self.assertEqual(data_get["assets"], [])
                self.assertIn("CHAR_PROTAGONIST_01", [c["asset_id"] for c in data_get["scene_characters"]])

                # 2. POST /api/assets with real PNG base64
                png_bytes = (
                    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
                    b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00"
                    b"\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x00\x03\x00\x01"
                    b"\x00\x18\xdd\x8d\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
                )
                b64_uri = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
                code_post, data_post = _http_json(
                    f"{base}/api/assets",
                    method="POST",
                    payload={
                        "asset_id": "CHAR_PROTAGONIST_01",
                        "asset_type": "character",
                        "display_name": "Protagonist",
                        "trigger_word": "young Vietnamese woman in beige blazer",
                        "lora_filename": "protagonist_v1.safetensors",
                        "strength_model": 0.85,
                        "image_base64": b64_uri,
                        "image_filename": "protagonist.png",
                    },
                )
                self.assertEqual(code_post, 200)
                self.assertEqual(data_post["status"], "saved")
                self.assertTrue(data_post["locked_in_scene"])
                self.assertTrue((assets_dir / "CHAR_PROTAGONIST_01.png").is_file())

                # Verify global_locks in sequence-state.json on disk
                saved_state = json.loads(state_path.read_text(encoding="utf-8"))
                chars = saved_state["global_locks"]["characters"]
                matched = [c for c in chars if isinstance(c, dict) and c.get("character_id") == "CHAR_PROTAGONIST_01"]
                self.assertEqual(len(matched), 1)
                self.assertEqual(matched[0]["trigger_word"], "young Vietnamese woman in beige blazer")
                self.assertTrue(matched[0]["reference_image_path"])

                # 3. GET /api/assets shows locked: true
                code_get2, data_get2 = _http_json(f"{base}/api/assets")
                self.assertEqual(code_get2, 200)
                self.assertEqual(len(data_get2["assets"]), 1)
                self.assertTrue(data_get2["assets"][0]["locked"])

                # 4. GET /api/assets/file/<name> -> 200; traversal -> 403
                with urllib.request.urlopen(f"{base}/api/assets/file/CHAR_PROTAGONIST_01.png", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.read(), png_bytes)

                req_trav = urllib.request.Request(f"{base}/api/assets/file/..%2F..%2Fetc%2Fpasswd")
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req_trav, timeout=5)
                self.assertEqual(ctx.exception.code, 403)

                # 5. DELETE /api/assets/<id>
                code_del, data_del = _http_json(f"{base}/api/assets/CHAR_PROTAGONIST_01", method="DELETE")
                self.assertEqual(code_del, 200)
                self.assertEqual(data_del["status"], "deleted")
                saved_state_after = json.loads(state_path.read_text(encoding="utf-8"))
                matched_after = [
                    c for c in saved_state_after["global_locks"]["characters"]
                    if isinstance(c, dict) and c.get("character_id") == "CHAR_PROTAGONIST_01"
                ]
                self.assertNotIn("reference_image_path", matched_after[0])
            finally:
                server.shutdown()
                server.server_close()

        # 6. Verify index.html has Asset Studio tab and DOM IDs
        html_text = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")
        for marker in [
            "👤 Tài sản",
            'data-sb-tab="assets"',
            'data-sb-pane="assets"',
            "asset-list",
            "asset-form",
            "asset-id-input",
            "asset-file-input",
            "asset-save-btn",
            "/api/assets",
        ]:
            self.assertIn(marker, html_text, f"Missing Asset Studio UI marker: {marker}")

    def test_ui_full_feature_parity_v2_to_v4_5(self):
        import re

        html_text = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")

        # 1. All core controls & features from v2.0 to v4.5.1
        required_markers = [
            # Nhóm 1: Header & Project Mode
            "chk-strict",
            "Strict Safety Loop",
            "project-bar",
            "project-name-label",
            "scene-switcher",
            "project-budget-badge",
            "btn-package-delivery",
            "project_budget_usd",
            # Nhóm 2: Canvas & Video/Subtitle/Color Grade
            "D.environment_id",
            "D.bounds",
            "D.color_grade_css",
            "ai-video-overlay",
            "subtitle-overlay",
            "btn-view-2d",
            "btn-view-video",
            "btn-view-split",
            # Nhóm 3: Playback & Audio Mixer
            "btn-play",
            "btn-prev",
            "btn-next",
            'value="1.5"',
            "btn-mute",
            "volume-slider",
            'class="track-toggle" value="foley"',
            'class="track-toggle" value="sfx"',
            'class="track-toggle" value="tts"',
            'class="track-toggle" value="bgm"',
            "/api/audio?audio_id=",
            # Nhóm 4: Render Controls & Status
            "render-engine",
            "fallback-engine",
            "enable-lip-sync",
            "resume-checkpoint-checkbox",
            "cost-estimate-badge",
            "max-budget-input",
            "min-width:130px",
            "btn-render",
            "/api/render-status",
            "shots_progress",
            "Vision: PASS",
            "Fallback:",
            "BUDGET_EXCEEDED",
            # Nhóm 5: Sidebar & Modals
            "✨ AI Đạo diễn",
            "Theme quảng cáo",
            "Rút ngắn đứng dậy -0.2s",
            "Góc quay cốc 45°",
            "Quay nhân vật 90°",
            "🎬 Chi tiết Shot",
            "btn-copy-hash",
            "👤 Tài sản",
            "create-scene-modal",
            "settings-modal",
            "tab-keys",
            "tab-endpoints",
            "tab-defaults",
            "unified-openai-card",
            "advanced-keys-details",
            # Nhóm 6: Multi-Track Timeline
            "lane-v2",
            "lane-shots",
            "lane-phases",
            "lane-audio",
            "Dissolve",
            "[J-Cut]",
            "[L-Cut]",
            "🔗 Visual I2V Chain",
            "tl-playhead",
            "tl-zoom-in",
            "tl-zoom-out",
            "resize-handle",
            "start_time_sec",
        ]
        for marker in required_markers:
            self.assertIn(marker, html_text, f"Missing UI parity marker: {marker}")

        # 2. Zero orphan DOM IDs in JS: every document.getElementById("...") or $("...") must exist in HTML
        # (excluding dynamic cfg-* inputs created via inp.id = "cfg-" + f.key)
        html_part, js_part = html_text.split("<script>", 1)
        html_ids = set(re.findall(r'\bid=["\']([^"\']+)["\']', html_part))
        dynamic_cfg = 'inp.id = "cfg-" + f.key' in js_part
        js_ids = set(re.findall(r'document\.getElementById\(["\']([^"\']+)["\']\)', js_part))
        js_ids |= set(re.findall(r'\$\(["\']([^"\']+)["\']\)', js_part))
        orphan_ids = sorted(
            i for i in (js_ids - html_ids)
            if not (dynamic_cfg and i.startswith("cfg-"))
        )
        self.assertEqual(orphan_ids, [], f"Orphan DOM IDs referenced in JS: {orphan_ids}")


class TestStudioServerAssetGenAndFrameStaging(unittest.TestCase):
    composer = _load("composer_for_staging_tests", COMPOSER_PATH)

    def _create_state_file(self, tmpdir: str) -> Path:
        out_dir = Path(tmpdir) / "scene"
        self.composer.compose_scene(SCRIPT02_PATH, out_dir, "both")
        return out_dir / "sequence-state.json"

    def test_generate_asset_and_stage_shot_endpoints(self):
        import base64
        import io
        from PIL import Image

        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_path = self._create_state_file(tmp)
            reg_path = tmp_path / "asset_registry.json"
            reg_path.write_text("{}", encoding="utf-8")
            assets_dir = tmp_path / "assets"
            env_path = tmp_path / ".env"
            env_path.write_text("", encoding="utf-8")

            server = srv_mod.create_studio_server(
                state_path,
                port=0,
                env_path=env_path,
                asset_registry_path=reg_path,
                assets_dir=assets_dir,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. Missing OPENAI_API_KEY -> 400
                with mock.patch.dict(os.environ, {}, clear=True):
                    code_err, res_err = _http_json(
                        f"{base}/api/assets/generate",
                        method="POST",
                        payload={
                            "asset_id": "ENV_CAFE_01",
                            "asset_type": "environment",
                            "description": "Warm Saigon cafe interior",
                        },
                    )
                self.assertEqual(code_err, 400)
                self.assertIn("OPENAI_API_KEY", res_err.get("error", ""))

                # 2. Generate environment & character via mocked OpenAI Images API
                def _png_b64(w, h, color):
                    buf = io.BytesIO()
                    Image.new("RGBA", (w, h), color).save(buf, format="PNG")
                    return base64.b64encode(buf.getvalue()).decode("ascii")

                env_resp = mock.MagicMock()
                env_resp.status_code = 200
                env_resp.json.return_value = {"data": [{"b64_json": _png_b64(1536, 1024, (30, 70, 120, 255))}]}

                char_resp = mock.MagicMock()
                char_resp.status_code = 200
                char_resp.json.return_value = {"data": [{"b64_json": _png_b64(1024, 1024, (220, 60, 60, 255))}]}

                with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-123"}, clear=True):
                    with mock.patch("requests.post", side_effect=[env_resp, char_resp]):
                        code_env, res_env = _http_json(
                            f"{base}/api/assets/generate",
                            method="POST",
                            payload={
                                "asset_id": "ENV_CAFE_01",
                                "asset_type": "environment",
                                "display_name": "Saigon Cafe",
                                "description": "Warm Saigon cafe interior",
                                "lighting_hint": "morning sunlight",
                                "lock_in_scene": True,
                            },
                        )
                        self.assertEqual(code_env, 200, res_env)
                        self.assertEqual(res_env["asset"]["asset_type"], "environment")
                        self.assertTrue((assets_dir / "ENV_CAFE_01.png").is_file())

                        code_ch, res_ch = _http_json(
                            f"{base}/api/assets/generate",
                            method="POST",
                            payload={
                                "asset_id": "CHAR_PROTAGONIST_01",
                                "asset_type": "character",
                                "display_name": "Linh",
                                "description": "young woman in beige blazer",
                            },
                        )
                        self.assertEqual(code_ch, 200, res_ch)
                        self.assertTrue((assets_dir / "CHAR_PROTAGONIST_01.png").is_file())

                # Verify global_locks synced environment_id
                _, state_json = _http_json(f"{base}/api/state")
                self.assertEqual(state_json["global_locks"]["environment_id"], "ENV_CAFE_01")
                shot_id = state_json["tracks"]["shots"][0]["shot_id"]

                # 3. Stage Shot 01 via POST /api/shots/<shot_id>/staging
                code_st, res_st = _http_json(
                    f"{base}/api/shots/{shot_id}/staging",
                    method="POST",
                    payload={
                        "environment_id": "ENV_CAFE_01",
                        "placements": [
                            {
                                "asset_id": "CHAR_PROTAGONIST_01",
                                "asset_type": "character",
                                "x_norm": 0.35,
                                "y_norm": 0.62,
                                "scale": 0.75,
                                "flip_x": False,
                                "z_order": 1,
                            }
                        ],
                    },
                )
                self.assertEqual(code_st, 200, res_st)
                self.assertEqual(res_st["status"], "staged")
                self.assertIn("Saigon Cafe", res_st["spatial_description"])
                self.assertTrue(res_st["staged_image_url"].startswith("/api/staging/file/"))

                # 4. Fetch staged image via GET /api/staging/file/...
                with urllib.request.urlopen(f"{base}{res_st['staged_image_url']}", timeout=5) as img_resp:
                    self.assertEqual(img_resp.status, 200)
                    raw_img = img_resp.read()
                    with Image.open(io.BytesIO(raw_img)) as im:
                        self.assertEqual(im.size, (1280, 720))

                # 5. Filter GET /api/assets?asset_type=environment
                code_lst, res_lst = _http_json(f"{base}/api/assets?asset_type=environment")
                self.assertEqual(code_lst, 200)
                self.assertEqual(len(res_lst["assets"]), 1)
                self.assertEqual(res_lst["assets"][0]["asset_id"], "ENV_CAFE_01")
            finally:
                server.shutdown()
                server.server_close()

    def test_staging_and_ai_gen_ui_markers_present(self):
        html_text = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")
        for marker in (
            "btn-ai-gen-asset",
            "asset-prompt-input",
            "asset-advanced-fields",
            "draft-workspace",
            "draft-refine-input",
            "btn-draft-refine",
            "btn-draft-commit",
            "btn-draft-discard",
            "asset-upload-btn",
            "staging-env-select",
            "btn-stage-shot",
            "staging-preview-img",
        ):
            self.assertIn(marker, html_text, f"Missing v4.6.1 UI marker: {marker}")

    def test_draft_generate_refine_commit_and_upload_alpha_lifecycle(self):
        import base64
        import io
        from PIL import Image

        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_path = self._create_state_file(tmp)
            reg_path = tmp_path / "asset_registry.json"
            reg_path.write_text("{}", encoding="utf-8")
            assets_dir = tmp_path / "assets"
            env_path = tmp_path / ".env"
            env_path.write_text("", encoding="utf-8")

            server = srv_mod.create_studio_server(
                state_path,
                port=0,
                env_path=env_path,
                asset_registry_path=reg_path,
                assets_dir=assets_dir,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                def _alpha_png_b64(color):
                    im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
                    for y in range(16, 48):
                        for x in range(16, 48):
                            im.putpixel((x, y), color)
                    buf = io.BytesIO()
                    im.save(buf, format="PNG")
                    return base64.b64encode(buf.getvalue()).decode("ascii")

                v1_resp = mock.MagicMock()
                v1_resp.status_code = 200
                v1_resp.json.return_value = {"data": [{"b64_json": _alpha_png_b64((200, 50, 50, 255))}]}

                v2_resp = mock.MagicMock()
                v2_resp.status_code = 200
                v2_resp.json.return_value = {"data": [{"b64_json": _alpha_png_b64((50, 200, 50, 255))}]}

                with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-123"}, clear=True):
                    with mock.patch("requests.post", side_effect=[v1_resp, v2_resp]):
                        # 1. Draft generate (v1) -> NOT in GET /api/assets yet
                        c1, d1 = _http_json(
                            f"{base}/api/assets/draft/generate",
                            method="POST",
                            payload={
                                "asset_type": "character",
                                "prompt": "Young woman in beige blazer",
                            },
                        )
                        self.assertEqual(c1, 200, d1)
                        self.assertEqual(d1["version"], 1)
                        self.assertTrue(d1["has_transparency"])
                        self.assertTrue(d1["suggested_metadata"]["asset_id"].startswith("CHAR_"))
                        draft_id = d1["draft_id"]

                        _, assets_mid1 = _http_json(f"{base}/api/assets")
                        self.assertEqual(len(assets_mid1["assets"]), 0)

                        # 2. Draft refine (v2) -> still NOT in GET /api/assets
                        c2, d2 = _http_json(
                            f"{base}/api/assets/draft/refine",
                            method="POST",
                            payload={
                                "draft_id": draft_id,
                                "edit_prompt": "add a red scarf",
                            },
                        )
                        self.assertEqual(c2, 200, d2)
                        self.assertEqual(d2["version"], 2)
                        self.assertEqual(len(d2["history"]), 2)
                        self.assertTrue(d2["has_transparency"])

                        _, assets_mid2 = _http_json(f"{base}/api/assets")
                        self.assertEqual(len(assets_mid2["assets"]), 0)

                        # 3. Path traversal guard on /api/assets/draft/file/
                        try:
                            with urllib.request.urlopen(f"{base}/api/assets/draft/file/..%2F..%2Fsecret.txt", timeout=5) as r_trav:
                                code_trav = r_trav.status
                        except urllib.error.HTTPError as exc:
                            code_trav = exc.code
                        self.assertEqual(code_trav, 403)

                        # 4. Commit draft -> now in GET /api/assets, draft files cleaned up
                        c3, d3 = _http_json(
                            f"{base}/api/assets/draft/commit",
                            method="POST",
                            payload={
                                "draft_id": draft_id,
                                "asset_id": "CHAR_PROTAGONIST_01",
                                "display_name": "Linh",
                                "lock_in_scene": True,
                            },
                        )
                        self.assertEqual(c3, 200, d3)
                        self.assertEqual(d3["status"], "committed")
                        self.assertTrue(d3["asset"]["has_transparency"])
                        self.assertTrue((assets_dir / "CHAR_PROTAGONIST_01.png").is_file())
                        self.assertFalse((assets_dir / "_drafts" / f"{draft_id}_v1.png").exists())
                        self.assertFalse((assets_dir / "_drafts" / f"{draft_id}_v2.png").exists())

                        _, assets_after = _http_json(f"{base}/api/assets")
                        self.assertEqual(len(assets_after["assets"]), 1)
                        self.assertEqual(assets_after["assets"][0]["asset_id"], "CHAR_PROTAGONIST_01")
                        self.assertTrue(assets_after["assets"][0]["has_transparency"])

                # 5. Draft upload with RGBA PNG -> preserves alpha 100%
                c4, d4 = _http_json(
                    f"{base}/api/assets/draft/upload",
                    method="POST",
                    payload={
                        "asset_type": "prop",
                        "image_base64": "data:image/png;base64," + _alpha_png_b64((40, 80, 220, 255)),
                        "image_filename": "coffee_cup.png",
                    },
                )
                self.assertEqual(c4, 200, d4)
                self.assertTrue(d4["has_transparency"])
                with urllib.request.urlopen(f"{base}{d4['preview_url']}", timeout=5) as prev_resp:
                    with Image.open(io.BytesIO(prev_resp.read())) as prev_im:
                        self.assertEqual(prev_im.mode, "RGBA")
                        self.assertEqual(prev_im.getpixel((0, 0))[3], 0)
                        self.assertEqual(prev_im.getpixel((32, 32))[3], 255)

                # 6. Discard upload draft -> 200 & file removed
                req_del = urllib.request.Request(f"{base}/api/assets/draft/{d4['draft_id']}", method="DELETE")
                with urllib.request.urlopen(req_del, timeout=5) as del_resp:
                    self.assertEqual(del_resp.status, 200)
                self.assertFalse((assets_dir / "_drafts" / f"{d4['draft_id']}_v1.png").exists())
            finally:
                server.shutdown()
                server.server_close()

    def test_recommend_mode_endpoint_and_svg_draft_lifecycle(self):
        import base64
        import io
        from PIL import Image

        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_path = self._create_state_file(tmp)
            reg_path = tmp_path / "asset_registry.json"
            reg_path.write_text("{}", encoding="utf-8")
            assets_dir = tmp_path / "assets"
            env_path = tmp_path / ".env"
            env_path.write_text("", encoding="utf-8")

            server = srv_mod.create_studio_server(
                state_path,
                port=0,
                env_path=env_path,
                asset_registry_path=reg_path,
                assets_dir=assets_dir,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. Recommend mode endpoint
                c_rec1, d_rec1 = _http_json(
                    f"{base}/api/assets/draft/recommend-mode",
                    method="POST",
                    payload={"prompt": "Cô bé hoạt hình 2D anime mặc váy vàng", "asset_type": "character"},
                )
                self.assertEqual(c_rec1, 200, d_rec1)
                self.assertEqual(d_rec1["recommended_mode"], "svg_code")

                c_rec2, d_rec2 = _http_json(
                    f"{base}/api/assets/draft/recommend-mode",
                    method="POST",
                    payload={"prompt": "Chàng trai người thật tả thực điện ảnh studio photo", "asset_type": "character"},
                )
                self.assertEqual(c_rec2, 200, d_rec2)
                self.assertEqual(d_rec2["recommended_mode"], "direct_png")

                svg_v1 = (
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
                    '<circle cx="512" cy="420" r="160" fill="#fbbf24"/>'
                    '<rect x="380" y="580" width="264" height="300" fill="#2563eb"/>'
                    '</svg>'
                )
                svg_v2 = (
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
                    '<circle cx="512" cy="420" r="160" fill="#fbbf24"/>'
                    '<rect x="380" y="580" width="264" height="300" fill="#dc2626"/>'
                    '</svg>'
                )
                r1 = mock.MagicMock()
                r1.status_code = 200
                r1.json.return_value = {"choices": [{"message": {"content": svg_v1}}]}
                r2 = mock.MagicMock()
                r2.status_code = 200
                r2.json.return_value = {"choices": [{"message": {"content": svg_v2}}]}

                with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-svg"}, clear=True):
                    with mock.patch("requests.post", side_effect=[r1, r2]) as post_mock:
                        # 2. Generate SVG draft
                        c_gen, d_gen = _http_json(
                            f"{base}/api/assets/draft/generate",
                            method="POST",
                            payload={
                                "asset_type": "character",
                                "prompt": "Cô bé hoạt hình 2D mặc áo xanh",
                                "render_mode": "svg_code",
                            },
                        )
                        self.assertEqual(c_gen, 200, d_gen)
                        self.assertEqual(d_gen["render_mode"], "svg_code")
                        self.assertTrue(d_gen["svg_url"].endswith("_v1.svg"))
                        self.assertTrue(d_gen["preview_url"].endswith("_v1.png"))
                        self.assertTrue(d_gen["has_transparency"])
                        draft_id = d_gen["draft_id"]

                        # 3. GET .svg draft file
                        with urllib.request.urlopen(f"{base}{d_gen['svg_url']}", timeout=5) as svg_resp:
                            self.assertEqual(svg_resp.status, 200)
                            self.assertIn("image/svg+xml", svg_resp.headers.get("Content-Type", ""))
                            self.assertIn("<circle", svg_resp.read().decode("utf-8"))

                        # 4. Refine SVG draft -> v2.svg + v2.png
                        c_ref, d_ref = _http_json(
                            f"{base}/api/assets/draft/refine",
                            method="POST",
                            payload={
                                "draft_id": draft_id,
                                "edit_prompt": "đổi áo sang màu đỏ",
                            },
                        )
                        self.assertEqual(c_ref, 200, d_ref)
                        self.assertEqual(d_ref["version"], 2)
                        self.assertEqual(d_ref["render_mode"], "svg_code")
                        self.assertTrue(d_ref["svg_url"].endswith("_v2.svg"))
                        self.assertIn("#2563eb", str(post_mock.call_args_list[1].kwargs["json"]["messages"]))

                        # 5. Sync PNG from browser canvas
                        im_sync = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
                        im_sync.putpixel((64, 64), (220, 38, 38, 255))
                        buf = io.BytesIO()
                        im_sync.save(buf, format="PNG")
                        sync_b64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
                        c_sync, d_sync = _http_json(
                            f"{base}/api/assets/draft/sync-png",
                            method="POST",
                            payload={
                                "draft_id": draft_id,
                                "version": 2,
                                "image_base64": sync_b64,
                            },
                        )
                        self.assertEqual(c_sync, 200, d_sync)
                        self.assertTrue(d_sync["has_transparency"])

                        # 6. Commit SVG draft -> saves both .png & .svg, records render_mode
                        c_com, d_com = _http_json(
                            f"{base}/api/assets/draft/commit",
                            method="POST",
                            payload={
                                "draft_id": draft_id,
                                "asset_id": "CHAR_ANIME_01",
                                "display_name": "Anime Girl",
                            },
                        )
                        self.assertEqual(c_com, 200, d_com)
                        self.assertTrue((assets_dir / "CHAR_ANIME_01.png").is_file())
                        self.assertTrue((assets_dir / "CHAR_ANIME_01.svg").is_file())
                        self.assertEqual(d_com["asset"].get("render_mode"), "svg_code")
                        self.assertFalse((assets_dir / "_drafts" / f"{draft_id}_v1.svg").exists())
                        self.assertFalse((assets_dir / "_drafts" / f"{draft_id}_v2.svg").exists())

                        with urllib.request.urlopen(f"{base}/api/assets/file/CHAR_ANIME_01.svg", timeout=5) as committed_svg:
                            self.assertEqual(committed_svg.status, 200)
                            self.assertIn("image/svg+xml", committed_svg.headers.get("Content-Type", ""))
            finally:
                server.shutdown()
                server.server_close()

    def test_style_advisor_ui_markers_and_zero_orphan_ids(self):
        import re
        html_text = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")
        for marker in (
            "asset-style-advisor",
            "btn-choose-svg-mode",
            "btn-choose-png-mode",
            "btn-draft-upgrade-png",
        ):
            self.assertIn(marker, html_text, f"Missing v4.6.2 UI marker: {marker}")

        # Verify 0 orphan DOM IDs referenced via $("...") or document.getElementById("...")
        html_part, js_part = html_text.split("<script>", 1)
        html_ids = set(re.findall(r'\bid=["\']([^"\']+)["\']', html_part))
        dynamic_cfg = 'inp.id = "cfg-" + f.key' in js_part
        js_ids = set(re.findall(r'document\.getElementById\(["\']([^"\']+)["\']\)', js_part))
        js_ids |= set(re.findall(r'\$\(["\']([^"\']+)["\']\)', js_part))
        orphan_ids = sorted(
            i for i in (js_ids - html_ids)
            if not (dynamic_cfg and i.startswith("cfg-"))
        )
        self.assertEqual(orphan_ids, [], f"Orphan DOM IDs in index.html: {orphan_ids}")

    def test_models_endpoints_and_model_selection_flow(self):
        import base64
        import io
        from PIL import Image

        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_path = self._create_state_file(tmp)
            env_path = tmp_path / ".env"
            env_path.write_text("OPENAI_API_KEY=sk-test-models-flow\n", encoding="utf-8")
            reg_path = tmp_path / "assets.json"
            reg_path.write_text("{}", encoding="utf-8")
            assets_dir = tmp_path / "assets"

            server = srv_mod.create_studio_server(
                state_path,
                host="127.0.0.1",
                port=0,
                env_path=env_path,
                asset_registry_path=reg_path,
                assets_dir=assets_dir,
                render_runner=lambda _s, _jid, _cb: tmp_path / "dummy.mp4",
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                fake_models_resp = mock.MagicMock()
                fake_models_resp.status_code = 200
                fake_models_resp.json.return_value = {
                    "data": [
                        {"id": "gpt-image-1"},
                        {"id": "dall-e-3"},
                        {"id": "gpt-4o"},
                        {"id": "gpt-4o-mini"},
                        {"id": "sora-2"},
                        {"id": "text-embedding-3-small"},
                    ]
                }
                with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-models-flow"}, clear=False):
                    with mock.patch("requests.get", return_value=fake_models_resp):
                        c_m, d_m = _http_json(f"{base}/api/models?provider=openai")
                        self.assertEqual(c_m, 200, d_m)
                        self.assertTrue(d_m["ok"])
                        self.assertIn("dall-e-3", d_m["categorized"]["image"])
                        self.assertIn("gpt-4o", d_m["categorized"]["svg_chat"])
                        self.assertIn("sora-2", d_m["categorized"]["video"])

                        c_disc, d_disc = _http_json(
                            f"{base}/api/models/discover",
                            method="POST",
                            payload={
                                "provider": "openai",
                                "api_key": "sk-pasted-key",
                                "base_url": "https://api.openai.com/v1",
                            },
                        )
                        self.assertEqual(c_disc, 200, d_disc)
                        self.assertTrue(d_disc["ok"])

                c_bad, _ = _http_json(f"{base}/api/models?provider=unknown")
                self.assertEqual(c_bad, 400)

                # Test draft/generate (direct_png with dall-e-3) + draft/generate (svg_code with gpt-4o) -> draft/refine inherits gpt-4o
                buf = io.BytesIO()
                Image.new("RGBA", (64, 64), (10, 20, 30, 255)).save(buf, format="PNG")
                png_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

                img_resp = mock.MagicMock()
                img_resp.status_code = 200
                img_resp.json.return_value = {"data": [{"b64_json": png_b64}]}

                svg_resp = mock.MagicMock()
                svg_resp.status_code = 200
                svg_resp.json.return_value = {
                    "choices": [{"message": {"content": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><circle cx="512" cy="512" r="120" fill="#2563eb"/></svg>'}}]
                }

                with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-models-flow"}, clear=False):
                    with mock.patch("requests.post", return_value=img_resp) as post_png:
                        c_png, d_png = _http_json(
                            f"{base}/api/assets/draft/generate",
                            method="POST",
                            payload={
                                "asset_type": "character",
                                "prompt": "portrait",
                                "render_mode": "direct_png",
                                "model": "dall-e-3",
                            },
                        )
                    self.assertEqual(c_png, 200, d_png)
                    self.assertEqual(d_png["model_used"], "dall-e-3")
                    self.assertEqual(post_png.call_args.kwargs["json"]["model"], "dall-e-3")

                    with mock.patch("requests.post", return_value=svg_resp) as post_svg:
                        c_svg, d_svg = _http_json(
                            f"{base}/api/assets/draft/generate",
                            method="POST",
                            payload={
                                "asset_type": "character",
                                "prompt": "2d cartoon",
                                "render_mode": "svg_code",
                                "model": "gpt-4o",
                            },
                        )
                        self.assertEqual(c_svg, 200, d_svg)
                        self.assertEqual(d_svg["model_used"], "gpt-4o")

                        c_ref, d_ref = _http_json(
                            f"{base}/api/assets/draft/refine",
                            method="POST",
                            payload={
                                "draft_id": d_svg["draft_id"],
                                "edit_prompt": "change color to green",
                            },
                        )
                        self.assertEqual(c_ref, 200, d_ref)
                        self.assertEqual(d_ref["model_used"], "gpt-4o")
                        self.assertEqual(post_svg.call_args_list[0].kwargs["json"]["model"], "gpt-4o")
                        self.assertEqual(post_svg.call_args_list[1].kwargs["json"]["model"], "gpt-4o")

                    # Test POST /api/render with video_model for cloud_openai
                    c_ren, d_ren = _http_json(
                        f"{base}/api/render",
                        method="POST",
                        payload={
                            "engine": "cloud_openai",
                            "video_model": "sora-2-pro",
                        },
                    )
                    self.assertEqual(c_ren, 202, d_ren)
                    self.assertEqual(d_ren["video_model"], "sora-2-pro")
            finally:
                server.shutdown()
                server.server_close()

    def test_dynamic_model_selector_ui_markers_and_zero_orphan_ids(self):
        import re
        html_text = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")
        for marker in (
            "btn-load-openai-models",
            "btn-fetch-asset-models",
            "asset-model-select",
            "openai-models-status",
            "render-video-model",
            "btn-refresh-models-endpoint",
            "discovered-models-datalist",
            "video-models-datalist",
            "draft-model-badge",
        ):
            self.assertIn(marker, html_text, f"Missing v4.7.0 UI marker: {marker}")

        html_part, js_part = html_text.split("<script>", 1)
        html_ids = set(re.findall(r'\bid=["\']([^"\']+)["\']', html_part))
        dynamic_cfg = 'inp.id = "cfg-" + f.key' in js_part
        js_ids = set(re.findall(r'document\.getElementById\(["\']([^"\']+)["\']\)', js_part))
        js_ids |= set(re.findall(r'\$\(["\']([^"\']+)["\']\)', js_part))
        orphan_ids = sorted(
            i for i in (js_ids - html_ids)
            if not (dynamic_cfg and i.startswith("cfg-"))
        )
        self.assertEqual(orphan_ids, [], f"Orphan DOM IDs in index.html: {orphan_ids}")


class TestStudioServer3DReconstruction(unittest.TestCase):
    def test_generate_3d_endpoint_serves_glb_and_blocks_traversal(self):
        import base64
        import io
        import json
        from PIL import Image, ImageDraw

        srv_mod = _load("studio_server", SERVER_PATH)
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            state_path = td_path / "sequence-state.json"
            state_path.write_text(
                json.dumps({"sequence_id": "SEQ_3D_TEST", "fps": 24, "tracks": {"shots": []}}),
                encoding="utf-8",
            )
            reg_path = td_path / "asset_registry.json"
            reg_path.write_text("{}", encoding="utf-8")
            assets_dir = td_path / "assets"
            assets_dir.mkdir(parents=True, exist_ok=True)
            env_path = td_path / ".env"
            env_path.write_text("", encoding="utf-8")

            # Create a 64x64 RGBA PNG with transparent border and colored subject
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            ImageDraw.Draw(img).ellipse((14, 14, 50, 50), fill=(90, 180, 240, 255))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            b64_png = base64.b64encode(buf.getvalue()).decode("ascii")

            server = srv_mod.create_studio_server(
                state_path,
                port=0,
                asset_registry_path=reg_path,
                assets_dir=assets_dir,
                env_path=env_path,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. Create asset with 2D RGBA image
                c_up, d_up = _http_json(
                    f"{base}/api/assets",
                    method="POST",
                    payload={
                        "asset_id": "PROP_ORB_3D",
                        "asset_type": "prop",
                        "display_name": "Crystal Orb",
                        "image_base64": b64_png,
                        "image_filename": "orb.png",
                    },
                )
                self.assertEqual(c_up, 200, d_up)

                # 2. Generate 3D via local_relief
                c_3d, d_3d = _http_json(
                    f"{base}/api/assets/PROP_ORB_3D/generate-3d",
                    method="POST",
                    payload={
                        "provider": "local_relief",
                        "depth_scale": 0.18,
                        "thickness": 0.08,
                        "grid_size": 24,
                    },
                )
                self.assertEqual(c_3d, 200, d_3d)
                self.assertEqual(d_3d["status"], "ok")
                self.assertEqual(d_3d["asset_id"], "PROP_ORB_3D")
                self.assertEqual(d_3d["provider"], "local_relief")
                self.assertEqual(d_3d["model_3d_url"], "/api/assets/3d/PROP_ORB_3D.glb")
                self.assertGreater(d_3d["stats"]["vertex_count"], 0)
                self.assertGreater(d_3d["stats"]["triangle_count"], 0)
                self.assertGreater(d_3d["stats"]["file_size_bytes"], 28)

                # 3. GET /api/assets includes model_3d_url & model_3d_provider
                c_list, d_list = _http_json(f"{base}/api/assets")
                self.assertEqual(c_list, 200)
                orb = next(a for a in d_list["assets"] if a["asset_id"] == "PROP_ORB_3D")
                self.assertEqual(orb["model_3d_url"], "/api/assets/3d/PROP_ORB_3D.glb")
                self.assertEqual(orb["model_3d_provider"], "local_relief")

                # 4. GET /api/assets/3d/PROP_ORB_3D.glb returns model/gltf-binary
                with urllib.request.urlopen(f"{base}/api/assets/3d/PROP_ORB_3D.glb", timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "model/gltf-binary")
                    glb_bytes = resp.read()
                    self.assertEqual(glb_bytes[:4], b"glTF")

                # 5. Path traversal is blocked with 403
                req_trav = urllib.request.Request(f"{base}/api/assets/3d/..%2Fsecret.glb")
                try:
                    urllib.request.urlopen(req_trav, timeout=5)
                    self.fail("Expected HTTP 403 for path traversal")
                except urllib.error.HTTPError as err:
                    self.assertEqual(err.code, 403)

                # 6. Missing TRIPO_API_KEY returns HTTP 400
                with mock.patch.dict(os.environ, {"TRIPO_API_KEY": ""}, clear=False):
                    c_err, d_err = _http_json(
                        f"{base}/api/assets/PROP_ORB_3D/generate-3d",
                        method="POST",
                        payload={"provider": "cloud_tripo"},
                    )
                    self.assertEqual(c_err, 400, d_err)
                    self.assertIn("TRIPO_API_KEY", d_err["error"])
            finally:
                server.shutdown()
                server.server_close()

    def test_3d_studio_ui_markers_and_zero_orphan_ids(self):
        import re
        html_text = (REPO / "studio" / "static" / "index.html").read_text(encoding="utf-8")
        for marker in (
            "asset-3d-studio-panel",
            "asset-3d-canvas",
            "asset-3d-provider-select",
            "btn-generate-3d",
            "btn-download-3d",
        ):
            self.assertIn(marker, html_text, f"Missing v4.8.0 3D UI marker: {marker}")

        html_part, js_part = html_text.split("<script>", 1)
        html_ids = set(re.findall(r'\bid=["\']([^"\']+)["\']', html_part))
        dynamic_cfg = 'inp.id = "cfg-" + f.key' in js_part
        js_ids = set(re.findall(r'document\.getElementById\(["\']([^"\']+)["\']\)', js_part))
        js_ids |= set(re.findall(r'\$\(["\']([^"\']+)["\']\)', js_part))
        orphan_ids = sorted(
            i for i in (js_ids - html_ids)
            if not (dynamic_cfg and i.startswith("cfg-"))
        )
        self.assertEqual(orphan_ids, [], f"Orphan DOM IDs in index.html: {orphan_ids}")


if __name__ == "__main__":
    unittest.main()
