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
   directory is reused. Encode with
   ``ffmpeg -framerate <fps> -i frame_%04d.png -c:v libx264 -pix_fmt yuv420p``.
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
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
APPROVAL_NAME = "preview-approved.json"
SCRIPT_NAME = "render_local_ffmpeg.sh"
REPORT_NAME = "render-report.json"
FINAL_NAME = "final-sequence.mp4"
PROBE_FIELDS = ("codec_name", "width", "height", "pix_fmt", "r_frame_rate")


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

    phase = shot["phases"][frame["phase"]] if shot["phases"] else {}
    d.text((12, 8), f"{shot['shot_id']}  frame {frame['g']}/{timeline['total_frames'] - 1}  t {frame['t']:.3f}s", fill=(230, 237, 243), font=big)
    d.line([(plan_w, 0), (plan_w, h)], fill=(45, 55, 69), width=1)
    hud = [
        f"shot frame {frame['k']}/{shot['frame_count'] - 1} @ {shot['fps']} fps",
        f"phase: {phase.get('action_phase', '-')}",
        f"motion: {phase.get('motion_id', '-')}",
        "",
        f"yaw   {frame['yaw']:7.1f} deg",
        f"speed {frame['v']:7.2f} m/s",
        f"x {frame['x']:.2f}  z {frame['z']:.2f}",
        "",
    ] + [f"{pid}: {frame['props'].get(pid, 0.0):.1f} deg" for pid in ids] + [""] + [
        f"{'[ON ]' if c['active'] else '[off]'} {c['part']}" for c in frame["contacts"]
    ]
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


# ------------------------------------------------------------------ script
def _planned_mode(timeline: dict) -> str:
    return decide_concat([_planned(s) for s in timeline["shots"]])[0]


def build_script(timeline: dict, manifest_name: str, video_rel: str) -> str:
    mode = _planned_mode(timeline)
    cmds = tl.ffmpeg_commands(timeline, video_rel)
    encodes, concat = cmds[:-1], cmds[-1]
    fps0 = timeline["shots"][0]["fps"]
    concat_copy = concat
    concat_re = (f"ffmpeg -y -f concat -safe 0 -i {video_rel}/concat.txt -c:v libx264 -pix_fmt yuv420p "
                 f"-r {fps0} {video_rel}/{FINAL_NAME}")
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
        lines.append(f'[ -f {video_rel}/frames/{name}/frame_0000.png ] || {{ echo "Thieu frame {name}: chay python3 cli.py render-ffmpeg --script-only de ve lai" >&2; exit 4; }}')
    lines.append("")
    lines += encodes
    lines.append("")
    if mode == "copy":
        lines += [
            "# Cac shot cung codec/fps/do phan giai/pix_fmt (theo manifest): ghep khong nen lai; neu that bai thi nen lai",
            f"{concat_copy} || {concat_re}",
        ]
    else:
        lines += ["# Cac shot lech thong so (fps/do phan giai): nen lai khi ghep", concat_re]
    lines += ["", f'echo "Xong: {video_rel}/{FINAL_NAME}"', ""]
    return "\n".join(lines)


def write_concat(timeline: dict, video_dir: Path) -> Path:
    path = Path(video_dir) / "concat.txt"
    path.write_text("".join(f"file '{tl.shot_name(s)}.mp4'\n" for s in timeline["shots"]), encoding="utf-8")
    return path


# ------------------------------------------------------------------ main entry
def render(manifest_path: Path, output_dir: Path, script_only: bool = False, skip_approval: bool = False,
           runner=subprocess.run, which=shutil.which) -> dict:
    manifest_path, output_dir = Path(manifest_path), Path(output_dir)
    warnings: list[str] = []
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

    try:
        import PIL  # noqa: F401
    except ImportError as exc:
        raise RenderError("Can Pillow de ve frame: .venv/bin/pip install pillow") from exc

    shots_report = []
    for i, shot in enumerate(timeline["shots"]):
        name = tl.shot_name(shot)
        reused = write_shot_frames(timeline, i, output_dir / "frames" / name)
        shots_report.append({"shot_id": shot["shot_id"], "name": name, "frame_count": shot["frame_count"],
                             "fps": shot["fps"], "duration_sec": shot["duration_sec"],
                             "resolution": shot["resolution"], "frames_reused": reused})
    write_concat(timeline, output_dir)
    script_path = script_dir / SCRIPT_NAME
    script_path.write_text(build_script(timeline, manifest_path.name, video_rel), encoding="utf-8")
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
    }
    ffmpeg = which("ffmpeg")
    if script_only or not ffmpeg:
        report["message"] = ("Chi xuat frame + script (--script-only)." if script_only else
                             "Khong tim thay ffmpeg tren may nay: chi xuat frame + script. "
                             f"Cai ffmpeg roi chay: bash {script_path}")
        _write_report(output_dir, report)
        return report

    for shot in timeline["shots"]:
        name = tl.shot_name(shot)
        cmd = [ffmpeg, "-y", "-framerate", str(shot["fps"]), "-i", str(output_dir / "frames" / name / "frame_%04d.png"),
               "-c:v", "libx264", "-pix_fmt", "yuv420p", str(output_dir / f"{name}.mp4")]
        result = runner(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RenderError(f"ffmpeg loi o {name}: {result.stderr}")

    ffprobe = which("ffprobe")
    if ffprobe:
        probes = [_probe(output_dir / f"{tl.shot_name(s)}.mp4", runner, ffprobe) for s in timeline["shots"]]
        for entry, probe in zip(shots_report, probes):
            entry["probe"] = {k: probe.get(k) for k in (*PROBE_FIELDS, "nb_frames", "duration")}
    else:
        warnings.append("khong co ffprobe: quyet dinh concat dua tren ke hoach trong manifest (fps/do phan giai)")
        probes = [_planned(s) for s in timeline["shots"]]
    mode, reasons = decide_concat(probes)
    final = output_dir / FINAL_NAME
    if mode == "copy":
        cmd = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(output_dir / "concat.txt"), "-c", "copy", str(final)]
    else:
        cmd = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(output_dir / "concat.txt"), "-c:v", "libx264",
               "-pix_fmt", "yuv420p", "-r", str(timeline["shots"][0]["fps"]), str(final)]
    result = runner(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RenderError(f"ffmpeg loi o buoc concat: {result.stderr}")
    report.update({"status": "rendered", "concat": {"mode": mode, "reasons": reasons},
                   "final": str(final), "message": f"Da render {final}"})
    if ffprobe:
        report["final_probe"] = _probe(final, runner, ffprobe)
    _write_report(output_dir, report)
    return report


def _write_report(output_dir: Path, report: dict) -> None:
    (Path(output_dir) / REPORT_NAME).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
