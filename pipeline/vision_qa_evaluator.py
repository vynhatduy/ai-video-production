#!/usr/bin/env python3
"""Vision-based Quality Assurance Evaluator (v3.1.0).

Extracts evenly spaced frames from a rendered ``.mp4`` shot using ``ffmpeg``,
encodes them as Base64 data URIs, and sends a multimodal QC inspection request
to an OpenAI-compatible Vision LLM endpoint (configured via ``LLM_API_KEY``,
``LLM_BASE_URL``, and ``LLM_MODEL``) to verify compliance with
``physics_negative_constraints`` and ``visual_prompt``.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

REPO = Path(__file__).resolve().parent.parent
DEFAULT_ENV_PATH = REPO / ".env"
DEFAULT_LLM_BASE_URL = "https://api.openai.com/v1"
DEFAULT_LLM_MODEL = "gpt-4o-mini"

VISION_QA_SYSTEM_PROMPT = """You are a Senior Video Physics & Continuity QC Engineer.
Your job is to inspect evenly spaced frames extracted from a rendered AI video shot and verify whether the video obeys the shot's visual prompt and physics negative constraints.

Check carefully for physical hallucinations and continuity defects, including:
- Body-part or prop interpenetration / clipping through solid surfaces (e.g., hands or torso passing through doors, walls, or furniture).
- Foot sliding, floating characters, or teleportation / sudden spatial jumps between frames.
- Unmotivated prop state changes (e.g., doors snapping shut/open, handles detaching, objects disappearing or morphing).
- Severe anatomical distortion or visual artifacts that contradict the visual prompt.

CRITICAL OUTPUT RULES:
- Return ONLY a single valid JSON object with no markdown fences and no extra text.
- Use this exact schema:
  {"status": "PASS" | "FAIL", "reason": "<concise explanation>", "confidence": <float 0.0-1.0>}
- Output "FAIL" if any physics negative constraint is violated or a clear hallucination/clipping defect is visible; otherwise output "PASS".
"""


def _read_dotenv(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            values[key] = val
    return values


def load_llm_config(env_path: Path | None = None) -> dict[str, str]:
    """Load LLM_API_KEY (fallback OPENAI_API_KEY), LLM_BASE_URL (fallback OPENAI_BASE_URL), and LLM_MODEL."""
    dotenv = _read_dotenv(env_path or DEFAULT_ENV_PATH)
    try:
        from studio.config_manager import resolve_api_key
    except ImportError:
        import importlib.util
        cfg_path = REPO / "studio" / "config_manager.py"
        spec = importlib.util.spec_from_file_location("config_manager", cfg_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        resolve_api_key = mod.resolve_api_key

    api_key = resolve_api_key("LLM_API_KEY", ("OPENAI_API_KEY",), dotenv=dotenv)
    base_url = (
        resolve_api_key("LLM_BASE_URL", ("OPENAI_BASE_URL",), dotenv=dotenv)
        or DEFAULT_LLM_BASE_URL
    ).strip().rstrip("/")
    model = (
        os.environ.get("LLM_MODEL")
        or dotenv.get("LLM_MODEL")
        or DEFAULT_LLM_MODEL
    ).strip()
    return {
        "api_key": api_key,
        "base_url": base_url,
        "model": model,
    }


def _parse_qa_json(raw_text: str) -> dict[str, Any]:
    text = (raw_text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("Vision LLM response must be a JSON object")
    status = str(parsed.get("status", "")).strip().upper()
    if status not in ("PASS", "FAIL"):
        raise ValueError(f"Vision LLM status must be 'PASS' or 'FAIL', got {status!r}")
    reason = str(parsed.get("reason") or "").strip() or (
        "Passed visual QC inspection" if status == "PASS" else "Failed visual QC inspection"
    )
    raw_conf = parsed.get("confidence", 0.5)
    try:
        confidence = float(raw_conf)
    except (TypeError, ValueError):
        confidence = 0.5
    confidence = max(0.0, min(1.0, confidence))
    return {
        "status": status,
        "reason": reason,
        "confidence": confidence,
    }


def _format_constraints(constraints: list[Any] | None) -> list[str]:
    if not constraints:
        return []
    lines: list[str] = []
    for item in constraints:
        if isinstance(item, dict):
            c_text = str(item.get("constraint") or "").strip()
            r_text = str(item.get("reason") or "").strip()
            if c_text and r_text:
                lines.append(f"- {c_text} (Reason: {r_text})")
            elif c_text:
                lines.append(f"- {c_text}")
        else:
            text = str(item).strip()
            if text:
                lines.append(f"- {text}")
    return lines


class VisionQAEvaluator:
    """Evaluates rendered shot MP4s against physics negative constraints via Vision LLM."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        num_frames: int = 4,
        timeout: float = 60.0,
        env_path: Path | None = None,
    ) -> None:
        cfg = load_llm_config(env_path=env_path)
        self.api_key = (cfg["api_key"] if api_key is None else api_key).strip()
        self.base_url = (base_url or cfg["base_url"] or DEFAULT_LLM_BASE_URL).strip().rstrip("/")
        self.model = (model or cfg["model"] or DEFAULT_LLM_MODEL).strip()
        self.num_frames = max(1, min(8, int(num_frames)))
        self.timeout = float(timeout)

    def _probe_duration(self, video_path: Path) -> float | None:
        try:
            proc = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                dur = float(proc.stdout.strip())
                if dur > 0:
                    return dur
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return None

    def extract_frames_base64(
        self,
        video_path: str | Path,
        num_frames: int | None = None,
    ) -> list[str]:
        """Extract evenly spaced JPEG frames from ``video_path`` and encode as Base64."""
        path = Path(video_path)
        if not path.is_file():
            raise FileNotFoundError(f"Video file not found: {path}")

        count = max(1, int(num_frames or self.num_frames))
        duration = self._probe_duration(path)

        with tempfile.TemporaryDirectory() as tmp_dir:
            out_pattern = str(Path(tmp_dir) / "frame_%02d.jpg")
            cmd = ["ffmpeg", "-y", "-i", str(path)]
            if duration and duration > 0:
                fps_val = max(0.1, count / duration)
                cmd.extend(["-vf", f"fps={fps_val:.4f}"])
            cmd.extend(["-frames:v", str(count), "-q:v", "2", out_pattern])

            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"ffmpeg frame extraction failed (exit {proc.returncode}): {proc.stderr.strip()}"
                )

            frame_files = sorted(Path(tmp_dir).glob("frame_*.jpg"))
            if not frame_files:
                raise RuntimeError(f"ffmpeg produced no frames for {path}")

            return [
                base64.b64encode(fp.read_bytes()).decode("ascii")
                for fp in frame_files[:count]
            ]

    def build_user_prompt(
        self,
        physics_negative_constraints: list[Any] | None = None,
        visual_prompt: str = "",
        shot_id: str = "",
    ) -> str:
        """Build the structured QC inspection prompt for the Vision LLM."""
        parts: list[str] = []
        if shot_id:
            parts.append(f"Shot ID: {shot_id}")
        parts.append(
            f"Visual Prompt:\n{visual_prompt.strip() or '(not provided)'}"
        )
        formatted_constraints = _format_constraints(physics_negative_constraints)
        if formatted_constraints:
            parts.append(
                "Physics Negative Constraints (MUST NOT be violated):\n"
                + "\n".join(formatted_constraints)
            )
        else:
            parts.append("Physics Negative Constraints:\n(none specified)")
        parts.append(
            "Inspect the attached evenly spaced video frames in chronological order "
            "and respond ONLY with the JSON object."
        )
        return "\n\n".join(parts)

    def evaluate(
        self,
        video_path: str | Path,
        physics_negative_constraints: list[Any] | None = None,
        visual_prompt: str = "",
        shot_id: str = "",
    ) -> dict[str, Any]:
        """Extract frames and evaluate the shot via the configured Vision LLM."""
        if not self.api_key:
            raise ValueError("LLM_API_KEY is not configured")
        if requests is None:
            raise RuntimeError("requests package is required for Vision LLM calls")

        frames_b64 = self.extract_frames_base64(video_path)
        user_text = self.build_user_prompt(
            physics_negative_constraints=physics_negative_constraints,
            visual_prompt=visual_prompt,
            shot_id=shot_id,
        )
        user_content: list[dict[str, Any]] = [{"type": "text", "text": user_text}]
        for b64 in frames_b64:
            user_content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                }
            )

        endpoint = f"{self.base_url}/chat/completions"
        resp = requests.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "temperature": 0.0,
                "messages": [
                    {"role": "system", "content": VISION_QA_SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
            },
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        raw_content = data["choices"][0]["message"]["content"]
        parsed = _parse_qa_json(raw_content)
        parsed["frames_analyzed"] = len(frames_b64)
        return parsed
