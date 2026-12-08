#!/usr/bin/env python3
"""Smart Social Auto-Framer (Pan & Scan) & Vertical Exporter (v3.3.0).

Reads character ``root.position.x`` from ``sequence-state.json`` (both
``pose_timeline`` / ``start_pose`` and ``motion_timeline`` events), maps world
X coordinates to 16:9 pixel space (e.g. 1280x720), and generates a smooth
piecewise-linear FFmpeg ``crop`` filter expression for 9:16 (405x720), 1:1, or
4:5 social exports with TikTok-style subtitles and full audio/BGM muxing.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
AUDIO_ENGINE_PATH = REPO / "pipeline" / "audio_engine.py"
SRT_GENERATOR_PATH = REPO / "pipeline" / "srt_generator.py"
FFMPEG_RENDERER_PATH = REPO / "pipeline" / "ffmpeg_local_renderer.py"

ASPECT_RATIOS: dict[str, tuple[int, int]] = {
    "9:16": (9, 16),
    "1:1": (1, 1),
    "4:5": (4, 5),
}


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class DynamicAutoFramer:
    """Computes smooth FFmpeg dynamic crop expressions from sequence-state.json."""

    def __init__(
        self,
        sequence_state: dict[str, Any] | str | Path,
        *,
        source_width: int = 1280,
        source_height: int = 720,
        target_aspect: str = "9:16",
        world_x_bounds: tuple[float, float] | None = None,
    ) -> None:
        if isinstance(sequence_state, (str, Path)):
            p = Path(sequence_state)
            if not p.is_file():
                raise FileNotFoundError(f"Sequence state not found: {p}")
            self.state: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
        else:
            self.state = sequence_state

        if target_aspect not in ASPECT_RATIOS:
            raise ValueError(
                f"Unsupported aspect format {target_aspect!r}; choose from {list(ASPECT_RATIOS)}"
            )
        self.source_width = int(source_width)
        self.source_height = int(source_height)
        self.target_aspect = target_aspect

        aw, ah = ASPECT_RATIOS[target_aspect]
        self.crop_height = self.source_height
        self.crop_width = min(self.source_width, int(round(self.crop_height * aw / ah)))
        self.max_crop_x = max(0, self.source_width - self.crop_width)

        self.world_min_x, self.world_max_x = (
            world_x_bounds if world_x_bounds is not None else self._compute_world_bounds()
        )

    def _compute_world_bounds(self) -> tuple[float, float]:
        xs: list[float] = []
        for shot in self.state.get("tracks", {}).get("shots", []):
            for _, wx in self.extract_shot_keyframes(shot):
                xs.append(wx)
        if not xs:
            return (-2.0, 2.0)
        lo, hi = min(xs), max(xs)
        if hi - lo < 1e-4:
            return (lo - 1.0, hi + 1.0)
        margin = max(0.5, (hi - lo) * 0.25)
        return (lo - margin, hi + margin)

    @staticmethod
    def _extract_x(obj: Any) -> float | None:
        if not isinstance(obj, dict):
            return None
        root = obj.get("root")
        if isinstance(root, dict):
            pos = root.get("position")
            if isinstance(pos, dict) and "x" in pos:
                return float(pos["x"])
        pos = obj.get("position")
        if isinstance(pos, dict) and "x" in pos:
            return float(pos["x"])
        return None

    def extract_shot_keyframes(self, shot: dict[str, Any]) -> list[tuple[float, float]]:
        """Extract sorted (local_time_sec, world_x) keyframes for one shot."""
        points: dict[float, float] = {}
        bp = shot.get("blueprint") or {}

        # 1. Optional start_pose on shot or blueprint
        for sp_owner in (shot, bp):
            sp = sp_owner.get("start_pose")
            sx = self._extract_x(sp)
            if sx is not None:
                t_val = round(float(sp.get("timestamp_sec", 0.0)), 4)
                points[t_val] = sx

        # 2. pose_timeline (primary source of root.position.x)
        for pose in bp.get("pose_timeline") or []:
            px = self._extract_x(pose)
            if px is not None:
                t_val = round(float(pose.get("timestamp_sec", 0.0)), 4)
                points[t_val] = px

        # 3. motion_timeline events (supplement if they carry root/target position)
        for ev in bp.get("motion_timeline") or []:
            if not isinstance(ev, dict):
                continue
            for key_name, time_key in (
                ("start_pose", "start_sec"),
                ("root", "start_sec"),
                ("target_position", "end_sec"),
                ("end_position", "end_sec"),
            ):
                sub = ev.get(key_name)
                if key_name == "root" and isinstance(sub, dict):
                    val = self._extract_x({"root": sub})
                elif key_name in ("target_position", "end_position") and isinstance(sub, dict):
                    val = float(sub["x"]) if "x" in sub else None
                else:
                    val = self._extract_x(sub)
                if val is not None:
                    t_val = round(float(ev.get(time_key, ev.get("timestamp_sec", 0.0))), 4)
                    points.setdefault(t_val, val)

        if not points:
            return [(0.0, 0.0)]
        return sorted(points.items(), key=lambda item: item[0])

    def extract_global_keyframes(self) -> list[tuple[float, float]]:
        """Extract sorted (global_time_sec, world_x) keyframes across the sequence."""
        global_pts: list[tuple[float, float]] = []
        for shot in sorted(
            self.state.get("tracks", {}).get("shots", []),
            key=lambda s: s.get("order", 0),
        ):
            s_start = float(shot.get("start_sec", 0.0))
            for t_local, wx in self.extract_shot_keyframes(shot):
                t_global = round(s_start + t_local, 4)
                if global_pts and abs(global_pts[-1][0] - t_global) < 1e-4:
                    global_pts[-1] = (t_global, wx)
                else:
                    global_pts.append((t_global, wx))
        return global_pts or [(0.0, 0.0)]

    def world_x_to_crop_x(self, world_x: float) -> float:
        """Map world X coordinate to clamped FFmpeg crop window left-edge pixel."""
        span = self.world_max_x - self.world_min_x
        norm = 0.5 if span <= 0 else (float(world_x) - self.world_min_x) / span
        norm = max(0.0, min(1.0, norm))
        center_px = norm * self.source_width
        crop_x = center_px - (self.crop_width / 2.0)
        return round(max(0.0, min(float(self.max_crop_x), crop_x)), 2)

    def build_crop_expr(self, keyframes: list[tuple[float, float]]) -> str:
        """Build a piecewise-linear FFmpeg ``x`` expression using time ``t``."""
        pts = [(round(float(t), 4), self.world_x_to_crop_x(wx)) for t, wx in keyframes]
        if not pts:
            return f"{round(self.max_crop_x / 2.0, 2)}"

        # Collapse consecutive points with identical crop_x if only static
        unique_x = {px for _, px in pts}
        if len(unique_x) == 1:
            return f"{pts[0][1]:g}"

        segments: list[tuple[float, float, float, float]] = []
        for (t0, x0), (t1, x1) in zip(pts, pts[1:]):
            if t1 > t0 + 1e-4:
                segments.append((t0, t1, x0, x1))

        if not segments:
            return f"{pts[-1][1]:g}"

        expr = f"{segments[-1][3]:g}"
        for t0, t1, x0, x1 in reversed(segments):
            dt = round(t1 - t0, 4)
            dx = round(x1 - x0, 2)
            if abs(dx) < 1e-4:
                seg_expr = f"{x0:g}"
            else:
                sign = "+" if dx >= 0 else "-"
                seg_expr = f"{x0:g}{sign}{abs(dx):g}*(t-{t0:g})/{dt:g}"
            expr = f"if(lt(t,{t1:g}),{seg_expr},{expr})"
        return f"clip({expr},0,{self.max_crop_x})"

    def build_shot_crop_filter(self, shot_id: str) -> str:
        """Return FFmpeg crop filter string for a specific shot_id."""
        for shot in self.state.get("tracks", {}).get("shots", []):
            if shot.get("shot_id") == shot_id:
                kfs = self.extract_shot_keyframes(shot)
                expr = self.build_crop_expr(kfs)
                return f"crop=w={self.crop_width}:h={self.crop_height}:x='{expr}':y=0"
        raise KeyError(f"Shot not found in sequence state: {shot_id}")

    def build_sequence_crop_filter(self) -> str:
        """Return FFmpeg crop filter string across the full sequence timeline."""
        kfs = self.extract_global_keyframes()
        expr = self.build_crop_expr(kfs)
        return f"crop=w={self.crop_width}:h={self.crop_height}:x='{expr}':y=0"


def export_social_video(
    sequence_state_path: str | Path,
    output_dir: str | Path | None = None,
    *,
    target_aspect: str = "9:16",
    script_only: bool = False,
    skip_approval: bool = False,
    lip_sync: bool = False,
    lipsync_client=None,
    lipsync_api_key: str | None = None,
) -> dict[str, Any]:
    """Run full social export: audio/BGM + SRT + DynamicAutoFramer + FFmpeg render."""
    state_path = Path(sequence_state_path)
    if not state_path.is_file():
        raise FileNotFoundError(f"Sequence state not found: {state_path}")
    state_dir = state_path.parent
    out_dir = Path(output_dir) if output_dir is not None else state_dir / "social"
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = state_dir / "sequence-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Sequence manifest not found next to state: {manifest_path}")

    # 1. Ensure audio (including BGM) and SRT subtitles exist
    audio_manifest_path = state_dir / "audio-manifest.json"
    if not audio_manifest_path.is_file():
        ae = _load("audio_engine", AUDIO_ENGINE_PATH)
        ae.synthesize_sequence_audio(state_path, state_dir, write_state=False)

    srt_path = state_dir / "sequence-subtitles.srt"
    if not srt_path.is_file():
        srt_mod = _load("srt_generator", SRT_GENERATOR_PATH)
        srt_mod.generate_srt(state_path, state_dir)

    # 2. Compute dynamic crop filter from sequence-state.json
    framer = DynamicAutoFramer(state_path, target_aspect=target_aspect)
    seq_crop_filter = framer.build_sequence_crop_filter()
    shot_crop_filters = {
        s["shot_id"]: framer.build_shot_crop_filter(s["shot_id"])
        for s in framer.state.get("tracks", {}).get("shots", [])
        if "shot_id" in s
    }

    # 3. Render with crop + TikTok subtitles + full audio
    rend = _load("ffmpeg_local_renderer", FFMPEG_RENDERER_PATH)
    render_report = rend.render(
        manifest_path,
        out_dir,
        script_only=script_only,
        skip_approval=skip_approval,
        audio_manifest=audio_manifest_path if audio_manifest_path.is_file() else None,
        crop_filter=seq_crop_filter,
        subtitle_style="tiktok",
        lip_sync=lip_sync,
        lipsync_client=lipsync_client,
        lipsync_api_key=lipsync_api_key,
    )

    social_report = {
        "sequence_id": framer.state.get("sequence_id"),
        "format": target_aspect,
        "source_resolution": [framer.source_width, framer.source_height],
        "crop_resolution": [framer.crop_width, framer.crop_height],
        "world_x_bounds": [framer.world_min_x, framer.world_max_x],
        "crop_filter": seq_crop_filter,
        "shot_crop_filters": shot_crop_filters,
        "subtitle_style": "tiktok",
        "audio_manifest": str(audio_manifest_path),
        "srt_path": str(srt_path),
        "lip_sync": render_report.get("lip_sync", {"enabled": bool(lip_sync), "synced_shots": []}),
        "render_report": render_report,
    }
    report_path = out_dir / "social-export-report.json"
    report_path.write_text(
        json.dumps(social_report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return social_report
