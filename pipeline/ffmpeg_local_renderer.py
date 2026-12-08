#!/usr/bin/env python3
"""Local FFmpeg renderer for a shot sequence (no cloud API).

Flow (Preview-Before-Render):

1. ``approve`` -- after the user looked at ``sequence-preview.html`` -- writes
   ``preview-approved.json`` next to the manifest with the sha256 of
   ``sequence-manifest.json``. ``render`` refuses to run unless that hash
   matches the CURRENT manifest (a changed manifest needs a new approval).
   ``skip_approval`` exists for special cases and prints a warning.
2. Per shot: technical-animatic PNG frames (Pillow: character, door, contact
   points, HUD with angles / speed / phase), ``frame_0000.png`` ...
   ``frame_<n-1>.png``; resolution and fps come from the manifest (default
   1280x720 @ 24 only when the manifest has none). A complete existing frame
   directory is reused. With ``frames_dir`` the renderer instead uses REAL
   frames (e.g. AI-generated) from ``<frames-dir>/shot-001/frame_0000.png``...
   after ``verify_frames_dir`` checks them (expected counts are recomputed
   with ``tl.frames_for``, never trusted from the manifest; a gap fails fast
   because image2 stops silently at a missing frame). Encode with
   ``ffmpeg -framerate <fps> -i frame_%04d.png -c:v libx264 -pix_fmt yuv420p``.
   ``hud_overlay`` adds a HUD: ``static`` via ffmpeg drawtext, ``dynamic``
   by compositing the per-frame HUD strip (Pillow) onto each real frame.
3. Concat in manifest order. Before ``-c copy`` every shot is probed
   (ffprobe: codec, size, fps, pix_fmt); any difference -> re-encode on
   concat, reported in ``render-report.json``. Without ffprobe the decision
   uses the manifest plan (fps / resolution) and a warning says so.
4. ``render_local_ffmpeg.sh`` (relative paths, ``set -euo pipefail``, checks
   ffmpeg first, re-checks the approval) is always written, so the render can
   run on any machine without this tool or any third-party API.

ffmpeg missing -> only frames + script + concat.txt are produced and the
status is ``script_only``. Frame math and the handoff rule are in
``sequence_timeline`` (half-open sampling: handoff frame exists once).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import wave
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
APPROVAL_NAME = "preview-approved.json"
SCRIPT_NAME = "render_local_ffmpeg.sh"
REPORT_NAME = "render-report.json"
FINAL_NAME = "final-sequence.mp4"
PROBE_FIELDS = ("codec_name", "width", "height", "pix_fmt", "r_frame_rate")
HUD_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
HUD_OVERLAYS = ("none", "static", "dynamic")


def _load(name: str, rel: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tl = _load("sequence_timeline", "pipeline/sequence_timeline.py")


class ApprovalError(RuntimeError):
    """The manifest has not been approved (or changed since)."""


class RenderError(RuntimeError):
    """ffmpeg / Pillow / data problem during render."""


# ------------------------------------------------------------------ approval
def approval_path(manifest_path: Path) -> Path:
    return Path(manifest_path).parent / APPROVAL_NAME


def approve(manifest_path: Path, approved_by: str | None = None) -> Path:
    manifest_path = Path(manifest_path)
    data = {
        "manifest": manifest_path.name,
        "manifest_sha256": tl.sha256_file(manifest_path),
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "approved_by": approved_by or os.environ.get("USER", ""),
    }
    path = approval_path(manifest_path)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def check_approval(manifest_path: Path) -> tuple[bool, str]:
    path = approval_path(manifest_path)
    if not path.is_file():
        return False, f"chua co {APPROVAL_NAME} (chay: python3 cli.py approve {manifest_path} sau khi xem HTML)"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, f"{APPROVAL_NAME} hong hoac khong doc duoc"
    current = tl.sha256_file(Path(manifest_path))
    if data.get("manifest_sha256") != current:
        return False, (
            f"ma bam sha256 cua manifest da doi (da duyet {str(data.get('manifest_sha256'))[:12]}..., "
            f"hien tai {current[:12]}...); can duyet lai"
        )
    return True, "da duyet"


# ------------------------------------------------------------------ ffprobe / concat decision
def _fraction(value: str) -> Fraction:
    try:
        return Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def decide_concat(probes: list[dict]) -> tuple[str, list[str]]:
    """('copy', []) when every shot has identical parameters, else ('reencode', reasons)."""
    reasons: list[str] = []
    first = probes[0]
    for i, probe in enumerate(probes[1:], start=2):
        for key in PROBE_FIELDS:
            a, b = first.get(key), probe.get(key)
            same = _fraction(a) == _fraction(b) if key == "r_frame_rate" else a == b
            if not same:
                reasons.append(f"{key} khac nhau: shot 1 = {a}, shot {i} = {b}")
    return ("reencode" if reasons else "copy"), reasons


def _probe(path: Path, runner, ffprobe: str) -> dict:
    cmd = [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
           "stream=codec_name,width,height,pix_fmt,r_frame_rate,nb_frames,duration", "-of", "json", str(path)]
    result = runner(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RenderError(f"ffprobe loi tren {path}: {result.stderr}")
    return json.loads(result.stdout)["streams"][0]


def _planned(shot: dict) -> dict:
    return {"codec_name": "h264", "width": shot["resolution"][0], "height": shot["resolution"][1],
            "pix_fmt": "yuv420p", "r_frame_rate": f"{shot['fps']}/1"}


# ------------------------------------------------------------------ frames (Pillow)
def _font(size: int):
    from PIL import ImageFont

    for candidate in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def _rot(dx: float, dz: float, deg: float) -> tuple[float, float]:
    import math

    a = math.radians(deg)
    return dx * math.cos(a) - dz * math.sin(a), dx * math.sin(a) + dz * math.cos(a)


def _hud_lines(timeline: dict, frame: dict) -> list[str]:
    """HUD text lines for one frame (shared by draw_frame and dynamic HUD)."""
    shot = timeline["shots"][frame["shot"]]
    phase = shot["phases"][frame["phase"]] if shot["phases"] else {}
    return [
        f"shot frame {frame['k']}/{shot['frame_count'] - 1} @ {shot['fps']} fps",
        f"phase: {phase.get('action_phase', '-')}",
        f"motion: {phase.get('motion_id', '-')}",
        "",
        f"yaw   {frame['yaw']:7.1f} deg",
        f"speed {frame['v']:7.2f} m/s",
        f"x {frame['x']:.2f}  z {frame['z']:.2f}",
        "",
    ] + [f"{pid}: {frame['props'].get(pid, 0.0):.1f} deg" for pid in shot["props"]] + [""] + [
        f"{'[ON ]' if c['active'] else '[off]'} {c['part']}" for c in frame["contacts"]
    ]


def draw_frame(timeline: dict, frame: dict, size: tuple[int, int]):
    """Technical animatic frame (same conventions as the HTML preview)."""
    import math

    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGB", (w, h), (11, 15, 20))
    d = ImageDraw.Draw(img)
    big, small = _font(max(12, h // 40)), _font(max(10, h // 54))
    shot = timeline["shots"][frame["shot"]]
    b = timeline["bounds"]
    plan_w = int(w * 0.68)
    pad = 16
    s = min((plan_w - 2 * pad) / (b["max_x"] - b["min_x"]), (h - 2 * pad - 40) / (b["max_z"] - b["min_z"]))
    ox = (plan_w - s * (b["max_x"] - b["min_x"])) / 2
    oz = 40 + ((h - 40) - s * (b["max_z"] - b["min_z"])) / 2

    def X(x):
        return ox + (x - b["min_x"]) * s

    def Z(z):
        return h - (oz - 40 + (z - b["min_z"]) * s) - 0  # +z up

    d.rectangle([X(b["min_x"] + 0.3), Z(b["max_z"] - 0.3), X(b["max_x"] - 0.3), Z(b["min_z"] + 0.3)],
                outline=(59, 70, 88), width=2)
    d.text((X(b["min_x"]) + 4, Z(b["max_z"]) + 4), f"{timeline['environment_id']} (schematic)", fill=(88, 99, 118), font=small)

    ids = list(shot["props"])
    door = next((i for i in ids if "DOOR" in i.upper() and "HANDLE" not in i.upper()), None)
    handle = next((i for i in ids if "HANDLE" in i.upper()), None)
    for pid in ids:
        p, ang = shot["props"][pid], frame["props"].get(pid, 0.0)
        if pid == door:
            length, cx, cz = 0.9, 1.0, 0.0
            if handle:
                hp = shot["props"][handle]
                length = math.hypot(hp["x"] - p["x"], hp["z"] - p["z"]) or length
                cx, cz = (hp["x"] - p["x"]) / length, (hp["z"] - p["z"]) / length
            dx, dz = _rot(cx, cz, ang)
            end = (X(p["x"] + dx * length), Z(p["z"] + dz * length))
            d.line([(X(p["x"]), Z(p["z"])), end], fill=(200, 164, 107), width=6)
            d.ellipse([X(p["x"]) - 4, Z(p["z"]) - 4, X(p["x"]) + 4, Z(p["z"]) + 4], fill=(200, 164, 107))
            d.text((X(p["x"]), Z(p["z"]) + 8), f"{pid} {ang:.1f}deg", fill=(200, 164, 107), font=small)
            if handle:
                ha = frame["props"].get(handle, 0.0)
                tx, tz = _rot(0, 1, ha)
                d.ellipse([end[0] - 5, end[1] - 5, end[0] + 5, end[1] + 5], fill=(224, 179, 74))
                d.line([end, (end[0] + tx * 18, end[1] - tz * 18)], fill=(224, 179, 74), width=3)
                d.text((end[0] + 8, end[1] - 14), f"{handle} {ha:.1f}deg", fill=(224, 179, 74), font=small)
        elif pid != handle:
            d.rectangle([X(p["x"]) - 4, Z(p["z"]) - 4, X(p["x"]) + 4, Z(p["z"]) + 4], fill=(125, 133, 144))
            d.text((X(p["x"]) + 8, Z(p["z"]) - 6), f"{pid} {ang:.1f}deg", fill=(125, 133, 144), font=small)

    for c in frame["contacts"]:
        col = (46, 160, 67) if c["active"] else (75, 85, 99)
        r = 6 if c["active"] else 4
        d.ellipse([X(c["x"]) - r, Z(c["z"]) - r, X(c["x"]) + r, Z(c["z"]) + r], fill=col)
        d.text((X(c["x"]) + 8, Z(c["z"]) - 6), f"{c['part']} {'ON' if c['active'] else 'off'}",
               fill=(126, 231, 135) if c["active"] else (139, 152, 168), font=small)

    cx0, cz0, r = X(frame["x"]), Z(frame["z"]), max(4.0, 0.18 * s)
    yaw = math.radians(frame["yaw"])
    d.ellipse([cx0 - r, cz0 - r, cx0 + r, cz0 + r], fill=(88, 166, 255))
    d.line([(cx0, cz0), (cx0 + math.sin(yaw) * r * 2.4, cz0 - math.cos(yaw) * r * 2.4)], fill=(255, 255, 255), width=3)

    d.text((12, 8), f"{shot['shot_id']}  frame {frame['g']}/{timeline['total_frames'] - 1}  t {frame['t']:.3f}s", fill=(230, 237, 243), font=big)
    d.line([(plan_w, 0), (plan_w, h)], fill=(45, 55, 69), width=1)
    hud = _hud_lines(timeline, frame)
    y = 60
    for line in hud:
        d.text((plan_w + 14, y), line, fill=(201, 209, 217), font=small)
        y += int(small.size * 1.5) if hasattr(small, "size") else 16
    return img


def write_shot_frames(timeline: dict, shot_index: int, frames_dir: Path) -> bool:
    """Draw the shot's frames; returns True when an existing complete dir was reused."""
    shot = timeline["shots"][shot_index]
    n = shot["frame_count"]
    frames_dir = Path(frames_dir)
    if frames_dir.is_dir() and all((frames_dir / f"frame_{k:04d}.png").is_file() for k in range(n)):
        return True
    frames_dir.mkdir(parents=True, exist_ok=True)
    size = tuple(shot["resolution"])
    for frame in timeline["frames"][shot["start_frame"]: shot["start_frame"] + n]:
        draw_frame(timeline, frame, size).save(frames_dir / f"frame_{frame['k']:04d}.png")
    return False


# ------------------------------------------------------------------ external (real AI) frames
def verify_frames_dir(timeline: dict, frames_dir, verify_pixels: bool = False) -> list[str]:
    """Check <frames-dir>/shot-XXX/frame_NNNN.png against recomputed counts.

    Expected counts come from ``tl.frames_for(duration, fps)`` -- the
    manifest's ``frame_count`` is NOT trusted. Missing / 0-byte frames raise
    ``RenderError`` (fail-fast: image2 stops silently at a gap, so the
    encode would otherwise succeed with a short shot). Extra frames only
    warn; the first n frames are used. Returns the warnings.
    """
    frames_dir = Path(frames_dir)
    warnings: list[str] = []
    for shot in timeline["shots"]:
        name = tl.shot_name(shot)
        n = tl.frames_for(shot["duration_sec"], shot["fps"])
        sub = frames_dir / name
        if not sub.is_dir():
            raise RenderError(
                f"thieu thu muc {name} trong {frames_dir} "
                f"(can {n} frame frame_0000.png..frame_{n - 1:04d}.png)"
            )
        missing, zero = [], []
        present = 0
        for k in range(n):
            path = sub / f"frame_{k:04d}.png"
            if not path.is_file():
                missing.append(path.name)
            elif path.stat().st_size == 0:
                zero.append(path.name)
            else:
                present += 1
        if verify_pixels and not missing and not zero:
            from PIL import Image

            for k in range(n):
                path = sub / f"frame_{k:04d}.png"
                try:
                    with Image.open(path) as im:
                        im.verify()
                except Exception as exc:
                    raise RenderError(f"{name} {path.name} khong doc duoc (PNG hong?): {exc}") from exc
        if missing or zero:
            parts = []
            if missing:
                shown = ", ".join(missing[:10])
                if len(missing) > 10:
                    shown += f", ... (+{len(missing) - 10} file nua)"
                parts.append(f"thieu {len(missing)} frame: {shown}")
            if zero:
                parts.append(f"{len(zero)} file 0 byte: {', '.join(zero[:10])}")
            raise RenderError(f"{name} {'; '.join(parts)} (can {n} frame, co {present})")
        extra = []
        for path in sorted(sub.glob("frame_*.png")):
            m = re.fullmatch(r"frame_(\d+)\.png", path.name)
            if m and int(m.group(1)) >= n:
                extra.append(path.name)
        if extra:
            shown = ", ".join(extra[:5])
            if len(extra) > 5:
                shown += f", ... (+{len(extra) - 5} file nua)"
            warnings.append(f"{name} thua {len(extra)} frame (chi dung {n} frame dau): {shown}")
    return warnings


# ------------------------------------------------------------------ HUD overlay
def _hud_available(ffmpeg, runner=subprocess.run) -> bool:
    """True when ffmpeg has drawtext (libfreetype) and the HUD font exists.

    Runs ``ffmpeg -filters`` once per render; the caller decides the
    fallback (HUD is decoration: drop it, warn, keep rendering).
    """
    if not ffmpeg or not Path(HUD_FONT).is_file():
        return False
    try:
        result = runner([ffmpeg, "-filters"], capture_output=True, text=True)
    except OSError:
        return False
    return result.returncode == 0 and "drawtext" in (result.stdout or "")


def _static_hud_filter(shot_id: str) -> str:
    """drawtext filter for one shot (list-arg form, never through a shell)."""
    text = f"SHOT {shot_id} | frame %{{n}} | t=%{{pts\\:hms}}"
    return (f"drawtext=fontfile={HUD_FONT}:text='{text}':fontsize=24:fontcolor=white:"
            f"box=1:boxcolor=black@0.5:x=10:y=10")


def _encode_cmd(ffmpeg, fps, pattern, out, hud_filter: str | None = None) -> list:
    """Per-shot image2 encode; same command as before when hud_filter is None."""
    cmd = [ffmpeg, "-y", "-framerate", str(fps), "-i", str(pattern)]
    if hud_filter:
        cmd += ["-vf", hud_filter]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)]
    return cmd


def _composite_dynamic_hud(timeline: dict, shot_index: int, src_dir, dst_dir) -> Path:
    """Composite the per-frame HUD strip onto each real frame (Pillow).

    Reuses the same HUD lines as draw_frame(); the strip is a translucent
    box at the top-left, sized to the text, truncated to fit small frames.
    Font falls back to ImageFont.load_default() via _font().
    """
    from PIL import Image, ImageDraw

    src_dir, dst_dir = Path(src_dir), Path(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    shot = timeline["shots"][shot_index]
    for frame in timeline["frames"][shot["start_frame"]: shot["start_frame"] + shot["frame_count"]]:
        src = src_dir / f"frame_{frame['k']:04d}.png"
        if not src.is_file():
            raise RenderError(f"thieu frame {tl.shot_name(shot)} {src.name} khi ghep HUD dynamic")
        img = Image.open(src).convert("RGBA")
        w, h = img.size
        font = _font(max(10, h // 54))
        line_h = int(font.size * 1.5) if hasattr(font, "size") else 16
        lines = [ln for ln in _hud_lines(timeline, frame) if ln]
        max_lines = max(1, (h - 16) // line_h)
        lines = lines[:max_lines]
        overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        box_w = max(10, min(int(max((od.textlength(ln, font=font) for ln in lines), default=0)) + 20, w - 8))
        box_h = len(lines) * line_h + 12
        od.rectangle([4, 4, 4 + box_w, 4 + box_h], fill=(0, 0, 0, 128))
        img = Image.alpha_composite(img, overlay)
        d = ImageDraw.Draw(img)
        y = 10
        for ln in lines:
            d.text((10, y), ln, fill=(255, 255, 255, 255), font=font)
            y += line_h
        img.convert("RGB").save(dst_dir / f"frame_{frame['k']:04d}.png")
    return dst_dir


# ------------------------------------------------------------------ script
def _planned_mode(timeline: dict) -> str:
    return decide_concat([_planned(s) for s in timeline["shots"]])[0]


def _resolve_master_audio(
    manifest_path: Path, audio_manifest: str | Path | None = None
) -> tuple[Path | None, float]:
    base_dir = manifest_path.parent
    am_path = Path(audio_manifest) if audio_manifest else (base_dir / "audio-manifest.json")
    if am_path.is_file():
        data = json.loads(am_path.read_text(encoding="utf-8"))
        if data.get("cue_count", 0) > 0:
            raw_wav = data["master_wav_path"]
            wav = Path(raw_wav)
            if not wav.is_file():
                for cand in (am_path.parent / raw_wav, base_dir / raw_wav, REPO / raw_wav):
                    if cand.is_file():
                        wav = cand
                        break
            if wav.is_file():
                return wav, float(data.get("total_duration_sec", 0.0))
        return None, 0.0
    fallback_wav = base_dir / "audio" / "master-audio.wav"
    if fallback_wav.is_file():
        try:
            with wave.open(str(fallback_wav), "rb") as wf:
                dur = wf.getnframes() / float(wf.getframerate() or 44100)
            return fallback_wav, round(dur, 4)
        except wave.Error:
            return None, 0.0
    return None, 0.0


def build_script(timeline: dict, manifest_name: str, video_rel: str,
                 frames_rel: str | None = None, hud_overlay: str = "none",
                 audio_rel: str | None = None) -> str:
    mode = _planned_mode(timeline)
    cmds = tl.ffmpeg_commands(timeline, video_rel)
    encodes, concat = cmds[:-1], cmds[-1]
    frames_base = frames_rel if frames_rel is not None else f"{video_rel}/frames"
    if frames_rel is not None or hud_overlay == "static":
        encodes = []
        for shot in timeline["shots"]:
            name = tl.shot_name(shot)
            vf = f' -vf "{_static_hud_filter(name)}"' if hud_overlay == "static" else ""
            encodes.append(
                f"ffmpeg -y -framerate {shot['fps']} -i {frames_base}/{name}/frame_%04d.png{vf} "
                f"-c:v libx264 -pix_fmt yuv420p {video_rel}/{name}.mp4"
            )
    fps0 = timeline["shots"][0]["fps"]
    concat_target = f"{video_rel}/silent-sequence.mp4" if audio_rel else f"{video_rel}/{FINAL_NAME}"
    concat_copy = concat.replace(f"{video_rel}/{FINAL_NAME}", concat_target)
    concat_re = (f"ffmpeg -y -f concat -safe 0 -i {video_rel}/concat.txt -c:v libx264 -pix_fmt yuv420p "
                 f"-r {fps0} {concat_target}")
    lines = [
        "#!/usr/bin/env bash",
        f"# Render cuc bo bang FFmpeg cho {timeline['sequence_id']} (sinh boi ffmpeg_local_renderer.py).",
        "# Khong goi API ben thu ba. Chay lai bat cu luc nao: bash render_local_ffmpeg.sh",
        "# Bo qua chot duyet (khong khuyen khich): BO_QUA_DUYET=1 bash render_local_ffmpeg.sh",
        "set -euo pipefail",
        'cd "$(dirname "$0")"',
        "",
        "if ! command -v ffmpeg >/dev/null 2>&1; then",
        '  echo "Khong tim thay ffmpeg. Cai ffmpeg roi chay lai script nay." >&2',
        "  exit 127",
        "fi",
        "",
        "# Chot duyet: preview-approved.json phai khop sha256 cua manifest hien tai",
        'if [ "${BO_QUA_DUYET:-0}" != "1" ]; then',
        f'  [ -f {APPROVAL_NAME} ] || {{ echo "Chua duyet: thieu {APPROVAL_NAME} (python3 cli.py approve ...)" >&2; exit 3; }}',
        "  if command -v sha256sum >/dev/null 2>&1; then",
        f'    ACTUAL="$(sha256sum {manifest_name} | cut -d" " -f1)"',
        "  else",
        f'    ACTUAL="$(shasum -a 256 {manifest_name} | cut -d" " -f1)"',
        "  fi",
        f'  grep -Eq "\\"manifest_sha256\\": *\\"$ACTUAL\\"" {APPROVAL_NAME} || {{ echo "Manifest da doi sau khi duyet: can duyet lai" >&2; exit 3; }}',
        "else",
        '  echo "CANH BAO: bo qua chot duyet (BO_QUA_DUYET=1)" >&2',
        "fi",
        "",
    ]
    for shot in timeline["shots"]:
        name = tl.shot_name(shot)
        hint = "chay python3 cli.py render-ffmpeg --script-only de ve lai" if frames_rel is None else "kiem tra --frames-dir"
        lines.append(f'[ -f {frames_base}/{name}/frame_0000.png ] || {{ echo "Thieu frame {name}: {hint}" >&2; exit 4; }}')
    lines.append("")
    if hud_overlay == "dynamic":
        lines.append("# HUD dynamic chi co khi render bang cli.py (Pillow composite); script nay render frame goc khong HUD")
    lines += encodes
    lines.append("")
    if mode == "copy":
        lines += [
            "# Cac shot cung codec/fps/do phan giai/pix_fmt (theo manifest): ghep khong nen lai; neu that bai thi nen lai",
            f"{concat_copy} || {concat_re}",
        ]
    else:
        lines += ["# Cac shot lech thong so (fps/do phan giai): nen lai khi ghep", concat_re]
    if audio_rel:
        lines += [
            "",
            "# Mux audio master vao video cuoi",
            f"ffmpeg -y -i {concat_target} -i {audio_rel} -c:v copy -c:a aac -b:a 192k -shortest {video_rel}/{FINAL_NAME}",
        ]
    lines += ["", f'echo "Xong: {video_rel}/{FINAL_NAME}"', ""]
    return "\n".join(lines)


def _load_editorial_metadata(manifest_path: Path) -> tuple[dict | None, dict[str, dict]]:
    """Load color_grade and per-shot transitions from sequence-state.json or manifest."""
    color_grade = None
    transitions: dict[str, dict] = {}
    state_path = manifest_path.parent / "sequence-state.json"
    if state_path.is_file():
        st = json.loads(state_path.read_text(encoding="utf-8"))
        color_grade = (st.get("global_locks") or {}).get("color_grade")
        for s in (st.get("tracks") or {}).get("shots") or []:
            if s.get("transition"):
                transitions[s["shot_id"]] = s["transition"]
    if manifest_path.is_file():
        m_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if color_grade is None and m_data.get("color_grade"):
            color_grade = m_data["color_grade"]
        for s in m_data.get("shots") or []:
            if s.get("shot_id") not in transitions and s.get("transition"):
                transitions[s["shot_id"]] = s["transition"]
    return color_grade, transitions


def _load_audio_mix_metadata(
    manifest_path: Path, audio_manifest: str | Path | None = None
) -> tuple[list[dict], dict | None]:
    """Load audio cues and audio_mix_settings from sequence-state.json or audio-manifest.json."""
    base_dir = manifest_path.parent
    cues: list[dict] = []
    mix_settings: dict | None = None
    state_path = base_dir / "sequence-state.json"
    if state_path.is_file():
        st = json.loads(state_path.read_text(encoding="utf-8"))
        mix_settings = (st.get("global_locks") or {}).get("audio_mix_settings")
        cues = list((st.get("tracks") or {}).get("audio_timeline") or [])
    if not cues:
        am_path = Path(audio_manifest) if audio_manifest else (base_dir / "audio-manifest.json")
        if am_path.is_file():
            am_data = json.loads(am_path.read_text(encoding="utf-8"))
            cues = list(am_data.get("cues") or [])
    return cues, mix_settings


def _resolve_cue_wav(cue: dict, base_dir: Path | None = None) -> Path | None:
    """Resolve the WAV file path for an audio cue."""
    for key in ("wav_path", "asset_path"):
        raw = cue.get(key)
        if not raw:
            continue
        p = Path(raw)
        if p.is_file():
            return p
        candidates = [REPO / raw]
        if base_dir is not None:
            candidates.insert(0, base_dir / p.name)
            candidates.insert(0, base_dir / raw)
        for cand in candidates:
            if cand.is_file():
                return cand
    return None


def build_audio_mux_cmd(
    ffmpeg: str,
    video_in: Path,
    final_out: Path,
    *,
    master_audio: Path | None = None,
    audio_cues: list[dict] | None = None,
    audio_mix_settings: dict | None = None,
    base_dir: Path | None = None,
) -> list[str]:
    """Build FFmpeg audio mux command, applying sidechaincompress ducking when enabled."""
    mix_cfg = audio_mix_settings or {}
    enable_ducking = bool(mix_cfg.get("enable_auto_ducking", True))
    if enable_ducking and audio_cues:
        tts_items: list[tuple[dict, Path]] = []
        bgm_items: list[tuple[dict, Path]] = []
        other_items: list[tuple[dict, Path]] = []
        for cue in audio_cues:
            wav = _resolve_cue_wav(cue, base_dir)
            if wav is None:
                continue
            ttype = (cue.get("track_type") or "").lower()
            if ttype == "tts":
                tts_items.append((cue, wav))
            elif ttype == "bgm":
                bgm_items.append((cue, wav))
            else:
                other_items.append((cue, wav))

        if tts_items and bgm_items:
            all_items = tts_items + bgm_items + other_items
            cmd = [ffmpeg, "-y", "-i", str(video_in)]
            for _, wav in all_items:
                cmd += ["-i", str(wav)]

            filter_parts: list[str] = []
            tts_labels: list[str] = []
            bgm_labels: list[str] = []
            other_labels: list[str] = []
            for idx, (cue, _) in enumerate(all_items, start=1):
                delay_ms = max(0, round(float(cue.get("start_sec", 0.0)) * 1000.0))
                lbl = f"[a{idx}]"
                if delay_ms > 0:
                    filter_parts.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms}{lbl}")
                else:
                    filter_parts.append(f"[{idx}:a]anull{lbl}")
                if idx <= len(tts_items):
                    tts_labels.append(lbl)
                elif idx <= len(tts_items) + len(bgm_items):
                    bgm_labels.append(lbl)
                else:
                    other_labels.append(lbl)

            if len(tts_labels) == 1:
                filter_parts.append(f"{tts_labels[0]}asplit=2[tts_sc][tts_mix]")
            else:
                filter_parts.append(
                    f"{''.join(tts_labels)}amix=inputs={len(tts_labels)}:duration=longest:normalize=0[tts_raw]"
                )
                filter_parts.append("[tts_raw]asplit=2[tts_sc][tts_mix]")

            if len(bgm_labels) == 1:
                bgm_in = bgm_labels[0]
            else:
                filter_parts.append(
                    f"{''.join(bgm_labels)}amix=inputs={len(bgm_labels)}:duration=longest:normalize=0[bgm_raw]"
                )
                bgm_in = "[bgm_raw]"

            attack_ms = max(0.01, round(float(mix_cfg.get("ducking_attack_sec", 0.2)) * 1000.0, 2))
            release_ms = max(0.01, round(float(mix_cfg.get("ducking_release_sec", 0.5)) * 1000.0, 2))
            attenuation_db = float(mix_cfg.get("ducking_attenuation_db", -12.0))
            ratio = max(1.0, min(20.0, round(abs(attenuation_db) / 3.0, 2)))
            filter_parts.append(
                f"{bgm_in}[tts_sc]sidechaincompress=threshold=0.08:ratio={ratio:g}:attack={attack_ms:g}:release={release_ms:g}[bgm_ducked]"
            )

            mix_inputs = ["[bgm_ducked]", "[tts_mix]"] + other_labels
            filter_parts.append(
                f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=longest:normalize=0[aout]"
            )
            cmd += [
                "-filter_complex", ";".join(filter_parts),
                "-map", "0:v", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(final_out),
            ]
            return cmd

    return [
        ffmpeg, "-y", "-i", str(video_in), "-i", str(master_audio),
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(final_out),
    ]


def escape_ffmpeg_filter_path(path: Path | str) -> str:
    """Escape special characters in a file path for FFmpeg libavfilter subtitles."""
    s = str(path).replace("\\", "\\\\").replace(":", "\\\\:").replace("'", "\\\\\\'")
    for ch in ("[", "]", ",", ";"):
        s = s.replace(ch, f"\\{ch}")
    return s


TIKTOK_SUBTITLE_STYLE = (
    "FontSize=24,Bold=1,PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,Outline=2,Alignment=2,MarginV=40"
)


def build_subtitle_filter(srt_path: Path | str | None, style: str | None = None) -> str | None:
    """Build FFmpeg subtitles filter expression from an .srt file path."""
    if not srt_path:
        return None
    escaped = escape_ffmpeg_filter_path(srt_path)
    if style == "tiktok":
        return f"subtitles={escaped}:force_style='{TIKTOK_SUBTITLE_STYLE}'"
    return f"subtitles={escaped}"


def build_color_grade_filter(color_grade: dict | None) -> str | None:
    """Build FFmpeg eq + colorbalance filter chain from color_grade dict."""
    if not color_grade or not isinstance(color_grade, dict):
        return None
    contrast = float(color_grade.get("contrast", 1.0))
    saturation = float(color_grade.get("saturation", 1.0))
    warmth = float(color_grade.get("warmth", 0.0))
    parts = [f"eq=contrast={contrast:g}:saturation={saturation:g}"]
    if abs(warmth) > 1e-6:
        parts.append(f"colorbalance=rs={warmth:g}:bs={-warmth:g}")
    return ",".join(parts)


def build_editorial_concat_cmd(
    ffmpeg: str,
    shot_files: list[Path],
    shots: list[dict],
    out_path: Path,
    fps: int,
    *,
    color_grade: dict | None = None,
    transitions_by_shot: dict[str, dict] | None = None,
    concat_txt: Path | None = None,
    mode: str = "copy",
    srt_path: Path | str | None = None,
    crop_filter: str | None = None,
    subtitle_style: str | None = None,
) -> list[str]:
    """Build FFmpeg concat command with optional crop, xfade, color grading, and subtitles."""
    transitions_by_shot = transitions_by_shot or {}
    cg_filter = build_color_grade_filter(color_grade)
    sub_filter = build_subtitle_filter(srt_path, style=subtitle_style)
    post_filters = [f for f in (crop_filter, cg_filter, sub_filter) if f]
    post_chain = ",".join(post_filters) if post_filters else None
    has_dissolve = len(shot_files) >= 2 and any(
        (transitions_by_shot.get(s["shot_id"]) or {}).get("type") == "cross_dissolve"
        and float((transitions_by_shot.get(s["shot_id"]) or {}).get("duration_sec") or 0.0) > 0
        for s in shots[:-1]
    )
    if has_dissolve:
        cmd = [ffmpeg, "-y"]
        for sf in shot_files:
            cmd += ["-i", str(sf)]
        filter_parts: list[str] = []
        prev_label = "[0:v]"
        offset = 0.0
        for idx in range(len(shots) - 1):
            s = shots[idx]
            dur_s = float(s.get("duration_sec", 0.0))
            tr = transitions_by_shot.get(s["shot_id"]) or {}
            tr_dur = float(tr.get("duration_sec") or 0.0) if tr.get("type") == "cross_dissolve" else 0.0
            if tr_dur <= 0:
                tr_dur = 0.001
            offset = round(max(0.0, offset + dur_s - tr_dur), 4)
            is_last = idx == len(shots) - 2
            out_label = "[vx]" if (is_last and post_chain) else ("[vout]" if is_last else f"[v{idx + 1}]")
            filter_parts.append(
                f"{prev_label}[{idx + 1}:v]xfade=transition=fade:duration={tr_dur:g}:offset={offset:g}{out_label}"
            )
            prev_label = out_label
        if post_chain:
            filter_parts.append(f"[vx]{post_chain}[vout]")
        cmd += ["-filter_complex", ";".join(filter_parts), "-map", "[vout]",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps), str(out_path)]
        return cmd

    if post_chain:
        return [
            ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-vf", post_chain, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps), str(out_path),
        ]

    if mode == "copy":
        return [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(out_path)]
    return [
        ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps), str(out_path),
    ]


def find_shot_tts_audio(manifest_path: Path, shot_id: str, audio_manifest=None) -> Path | None:
    """Locate an existing TTS audio file (.wav/.mp3) for ``shot_id`` next to the manifest."""
    base_dir = Path(manifest_path).resolve().parent
    cues: list[dict] = []
    am_path = Path(audio_manifest) if audio_manifest else (base_dir / "audio-manifest.json")
    if am_path.is_file():
        try:
            am_data = json.loads(am_path.read_text(encoding="utf-8"))
            cues.extend(am_data.get("cues") or [])
        except (OSError, json.JSONDecodeError):
            pass
    state_path = base_dir / "sequence-state.json"
    if not cues and state_path.is_file():
        try:
            st_data = json.loads(state_path.read_text(encoding="utf-8"))
            cues.extend(st_data.get("tracks", {}).get("audio_timeline") or [])
        except (OSError, json.JSONDecodeError):
            pass
    for cue in cues:
        if cue.get("track_type") != "tts" or cue.get("shot_id") != shot_id:
            continue
        for key in ("wav_path", "asset_path"):
            raw = cue.get(key)
            if not raw:
                continue
            p = Path(raw)
            for cand in ([p] if p.is_absolute() else [base_dir / p, REPO / p]):
                if cand.is_file():
                    return cand
        audio_id = cue.get("audio_id")
        if audio_id:
            fallback_wav = base_dir / "audio" / f"{audio_id}.wav"
            if fallback_wav.is_file():
                return fallback_wav
    return None


def write_concat(timeline: dict, video_dir: Path, shot_files: list[Path] | None = None) -> Path:
    video_dir = Path(video_dir)
    path = video_dir / "concat.txt"
    if shot_files is None:
        lines = [f"file '{tl.shot_name(s)}.mp4'\n" for s in timeline["shots"]]
    else:
        lines = []
        for sf in shot_files:
            try:
                rel = os.path.relpath(Path(sf).resolve(), video_dir.resolve()).replace(os.sep, "/")
            except ValueError:
                rel = Path(sf).as_posix()
            lines.append(f"file '{rel}'\n")
    path.write_text("".join(lines), encoding="utf-8")
    return path


# ------------------------------------------------------------------ main entry
def render(manifest_path: Path, output_dir: Path, script_only: bool = False, skip_approval: bool = False,
           runner=subprocess.run, which=shutil.which, frames_dir=None, hud_overlay: str = "none",
           audio_manifest=None, crop_filter: str | None = None, subtitle_style: str | None = None,
           lip_sync: bool = False, lipsync_client=None, lipsync_api_key: str | None = None) -> dict:
    manifest_path, output_dir = Path(manifest_path), Path(output_dir)
    warnings: list[str] = []
    if hud_overlay not in HUD_OVERLAYS:
        raise RenderError(f"hud-overlay khong hop le: {hud_overlay!r} (chon: {', '.join(HUD_OVERLAYS)})")
    if frames_dir is not None:
        frames_dir = Path(frames_dir)
    approved, reason = check_approval(manifest_path)
    if not approved and not script_only:
        if not skip_approval:
            raise ApprovalError(f"Khong the render vi chua duyet (hoac manifest da doi): {reason}")
        warnings.append("BO QUA DUYET: render khi chua duyet / manifest da doi — chi dung cho truong hop dac biet")
        print("CANH BAO: " + warnings[-1], file=sys.stderr)

    timeline = tl.build_timeline(manifest_path)
    warnings += [f"du lieu: {w}" for w in timeline["warnings"]]
    output_dir.mkdir(parents=True, exist_ok=True)
    script_dir = manifest_path.parent
    try:
        video_rel = os.path.relpath(output_dir.resolve(), script_dir.resolve()).replace(os.sep, "/")
    except ValueError:
        video_rel = output_dir.as_posix()

    frames_source = "generated"
    frames_rel = None
    if frames_dir is not None:
        warnings += verify_frames_dir(timeline, frames_dir)
        frames_source = f"external:{frames_dir}"
        try:
            frames_rel = os.path.relpath(frames_dir.resolve(), script_dir.resolve()).replace(os.sep, "/")
        except ValueError:
            frames_rel = frames_dir.as_posix()

    ffmpeg_bin = which("ffmpeg")
    hud_effective = hud_overlay
    if hud_overlay != "none" and not _hud_available(ffmpeg_bin, runner):
        msg = (f"HUD {hud_overlay} khong dung duoc (thieu drawtext hoac font {HUD_FONT}): "
               f"bo HUD, render tiep")
        warnings.append(msg)
        print("CANH BAO: " + msg, file=sys.stderr)
        hud_effective = "none"
    if hud_effective == "dynamic" and script_only:
        warnings.append("HUD dynamic chi ap dung khi chay ffmpeg qua cli.py; script .sh render frame goc (khong HUD)")

    try:
        import PIL  # noqa: F401
    except ImportError as exc:
        raise RenderError("Can Pillow de ve frame: .venv/bin/pip install pillow") from exc

    shots_report = []
    for i, shot in enumerate(timeline["shots"]):
        name = tl.shot_name(shot)
        if frames_dir is not None:
            reused = False  # frame that: khong ve lai, da verify o tren
        else:
            reused = write_shot_frames(timeline, i, output_dir / "frames" / name)
        shots_report.append({"shot_id": shot["shot_id"], "name": name, "frame_count": shot["frame_count"],
                             "fps": shot["fps"], "duration_sec": shot["duration_sec"],
                             "resolution": shot["resolution"], "frames_reused": reused,
                             "frames_source": frames_source})
    master_audio, audio_dur = _resolve_master_audio(manifest_path, audio_manifest)
    audio_rel = None
    if master_audio is not None:
        try:
            audio_rel = os.path.relpath(master_audio.resolve(), script_dir.resolve()).replace(os.sep, "/")
        except ValueError:
            audio_rel = master_audio.as_posix()

    write_concat(timeline, output_dir)
    script_path = script_dir / SCRIPT_NAME
    script_path.write_text(build_script(timeline, manifest_path.name, video_rel,
                                        frames_rel=frames_rel, hud_overlay=hud_effective,
                                        audio_rel=audio_rel), encoding="utf-8")
    try:
        script_path.chmod(script_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)
    except PermissionError:
        # File khong thuoc ve user hien tai (vi du: chu moma, shell chay
        # quyen muse): chmod can quyen chu so huu nen that bai, nhung ghi
        # file van duoc (ACL). Bo qua co chu y: script van chay duoc neu
        # da co quyen thuc thi, hoac user chmod tay.
        msg = (f"khong chmod duoc {script_path} (khong phai chu file): bo qua; "
               "chay 'chmod +x render_local_ffmpeg.sh' tay neu can")
        warnings.append(msg)
        print("CANH BAO: " + msg, file=sys.stderr)

    report = {
        "sequence_id": timeline["sequence_id"], "approved": approved, "status": "script_only",
        "message": "", "total_frames": timeline["total_frames"],
        "total_duration_sec": timeline["total_duration_sec"], "shots": shots_report,
        "script": str(script_path), "warnings": warnings, "concat": {"mode": None, "reasons": []},
        "frames_source": frames_source, "hud_overlay": hud_effective,
        "has_audio": master_audio is not None,
        "audio_codec": "aac" if master_audio is not None else None,
        "audio_duration_sec": audio_dur if master_audio is not None else 0.0,
    }
    ffmpeg = ffmpeg_bin
    if script_only or not ffmpeg:
        report["message"] = ("Chi xuat frame + script (--script-only)." if script_only else
                             "Khong tim thay ffmpeg tren may nay: chi xuat frame + script. "
                             f"Cai ffmpeg roi chay: bash {script_path}")
        _write_report(output_dir, report)
        return report

    hud_tmp = None
    if hud_effective == "dynamic":
        hud_tmp = Path(tempfile.mkdtemp(prefix="hud-dynamic-", dir=str(output_dir)))
        for i, shot in enumerate(timeline["shots"]):
            name = tl.shot_name(shot)
            src = frames_dir / name if frames_dir is not None else output_dir / "frames" / name
            _composite_dynamic_hud(timeline, i, src, hud_tmp / name)
    try:
        for shot in timeline["shots"]:
            name = tl.shot_name(shot)
            if hud_tmp is not None:
                pattern = hud_tmp / name / "frame_%04d.png"
            elif frames_dir is not None:
                pattern = frames_dir / name / "frame_%04d.png"
            else:
                pattern = output_dir / "frames" / name / "frame_%04d.png"
            hud_filter = _static_hud_filter(name) if hud_effective == "static" else None
            cmd = _encode_cmd(ffmpeg, shot["fps"], pattern, output_dir / f"{name}.mp4", hud_filter)
            result = runner(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                raise RenderError(f"ffmpeg loi o {name}: {result.stderr}")
    finally:
        if hud_tmp is not None:
            shutil.rmtree(hud_tmp, ignore_errors=True)

    shot_files = [output_dir / f"{tl.shot_name(s)}.mp4" for s in timeline["shots"]]
    synced_shots: list[str] = []
    if lip_sync:
        ls_client = lipsync_client
        if ls_client is None:
            ls_mod = _load("lipsync_clients", "generation-adapter/drivers/lipsync_clients.py")
            ls_client = ls_mod.SyncLabsClient()
        for idx, (shot, entry) in enumerate(zip(timeline["shots"], shots_report)):
            shot_id = shot["shot_id"]
            tts_audio = find_shot_tts_audio(manifest_path, shot_id, audio_manifest=audio_manifest)
            if tts_audio is not None:
                synced_out = output_dir / "raw" / f"{shot_id}_lipsync.mp4"
                synced_path = ls_client.sync(
                    shot_files[idx],
                    tts_audio,
                    output_path=synced_out,
                    api_key=lipsync_api_key,
                )
                shot_files[idx] = Path(synced_path)
                entry["lip_sync_applied"] = True
                entry["lip_sync_video_path"] = str(synced_path)
                entry["lip_sync_audio_path"] = str(tts_audio)
                synced_shots.append(shot_id)
            else:
                entry["lip_sync_applied"] = False
        if synced_shots:
            write_concat(timeline, output_dir, shot_files=shot_files)
    else:
        for entry in shots_report:
            entry["lip_sync_applied"] = False

    ffprobe = which("ffprobe")
    if ffprobe:
        probes = [_probe(sf, runner, ffprobe) for sf in shot_files]
        for entry, probe in zip(shots_report, probes):
            entry["probe"] = {k: probe.get(k) for k in (*PROBE_FIELDS, "nb_frames", "duration")}
    else:
        warnings.append("khong co ffprobe: quyet dinh concat dua tren ke hoach trong manifest (fps/do phan giai)")
        probes = [_planned(s) for s in timeline["shots"]]
    mode, reasons = decide_concat(probes)
    color_grade, transitions_by_shot = _load_editorial_metadata(manifest_path)
    srt_file = None
    for candidate in (manifest_path.parent / "sequence-subtitles.srt", output_dir / "sequence-subtitles.srt"):
        if candidate.is_file() and candidate.stat().st_size > 0:
            srt_file = candidate
            break
    final = output_dir / FINAL_NAME
    concat_out = (output_dir / "silent-sequence.mp4") if master_audio is not None else final
    cmd = build_editorial_concat_cmd(
        ffmpeg,
        shot_files,
        timeline["shots"],
        concat_out,
        timeline["shots"][0]["fps"],
        color_grade=color_grade,
        transitions_by_shot=transitions_by_shot,
        concat_txt=output_dir / "concat.txt",
        mode=mode,
        srt_path=srt_file,
        crop_filter=crop_filter,
        subtitle_style=subtitle_style,
    )
    result = runner(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RenderError(f"ffmpeg loi o buoc concat: {result.stderr}")
    if master_audio is not None:
        audio_cues, audio_mix_settings = _load_audio_mix_metadata(manifest_path, audio_manifest)
        mux_cmd = build_audio_mux_cmd(
            ffmpeg,
            concat_out,
            final,
            master_audio=master_audio,
            audio_cues=audio_cues,
            audio_mix_settings=audio_mix_settings,
            base_dir=manifest_path.parent,
        )
        mux_res = runner(mux_cmd, capture_output=True, text=True)
        if mux_res.returncode != 0:
            raise RenderError(f"ffmpeg loi o buoc mux audio: {mux_res.stderr}")
        report["audio_ducking"] = "-filter_complex" in mux_cmd
    report.update({"status": "rendered", "concat": {"mode": mode, "reasons": reasons},
                   "final": str(final), "message": f"Da render {final}",
                   "lip_sync": {"enabled": bool(lip_sync), "synced_shots": synced_shots}})
    if ffprobe:
        report["final_probe"] = _probe(final, runner, ffprobe)
    _write_report(output_dir, report)
    return report


def _write_report(output_dir: Path, report: dict) -> None:
    (Path(output_dir) / REPORT_NAME).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
