"""Timeline model shared by the HTML preview and the local FFmpeg renderer.

Reads ``sequence-manifest.json`` plus the ``render-payload.json`` files it
links, and produces ONE per-frame state list for the whole sequence. The
preview page and the animatic renderer both draw from this list, so what
the user approves in the HTML is exactly what is rendered.

Nothing about the shots is hard-coded: shot count, durations, fps,
door/handle angles, contact points, phase windows and statuses all come
from the manifest and payloads.

Frame rules (documented in README / CHANGELOG):

* frames per shot = ``round(duration_sec * fps)``, half-up
  (2.5 -> 3, not banker's rounding). The manifest's ``frame_count`` is
  authoritative; a mismatch with the rule is reported in ``warnings``.
* HALF-OPEN sampling: shot frame ``k`` (0 <= k < n) is sampled at
  ``t = k / fps``. The first frame of shot N+1 is the handoff state
  (t = end of shot N), so the handoff frame exists ONCE on the global
  timeline and the total is the plain sum (43 + 58 + 48 = 149), equal to
  the manifest ``total_frames``.
* Tracks use LINEAR interpolation between keyframes (the Wan driver and
  ``physics_auditor`` convention), held before the first / after the
  last keyframe. Contact ``active`` is a step function (last keyframe at
  or before t; inactive before the first one).
"""

from __future__ import annotations

import hashlib
import json
import math
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_RESOLUTION = (1280, 720)
EPS = 1e-9
MARGIN_M = 0.6  # visual padding around the data extents (schematic only)


def frames_for(duration_sec: float, fps: float) -> int:
    """round(duration * fps), half-up."""
    value = Decimal(str(duration_sec)) * Decimal(str(fps))
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def resolve_path(raw: str, base_dir: Path) -> Path:
    """Resolve a path stored in a manifest.

    Manifests written on another checkout carry absolute paths; fall back to
    ``base_dir/<raw>``, ``base_dir/<basename>`` and ``REPO/<raw>``.
    """
    candidate = Path(raw)
    tried = [candidate, Path(base_dir) / raw, Path(base_dir) / candidate.name, REPO / raw]
    for path in tried:
        if path.is_file():
            return path
    raise FileNotFoundError(f"khong tim thay file {raw!r}; da thu: {[str(p) for p in tried]}")


def read_resolution(manifest: dict, shot: dict, payload: dict) -> tuple[int, int]:
    """Resolution from manifest -> shot -> payload scene lock, else 1280x720."""
    for source in (shot, manifest, payload.get("global_scene_lock", {})):
        value = source.get("resolution") if isinstance(source, dict) else None
        if isinstance(value, str) and "x" in value.lower():
            w, _, h = value.lower().partition("x")
            return int(w), int(h)
        if isinstance(value, dict) and "width" in value and "height" in value:
            return int(value["width"]), int(value["height"])
        if isinstance(value, (list, tuple)) and len(value) == 2:
            return int(value[0]), int(value[1])
    return DEFAULT_RESOLUTION


# --------------------------------------------------------------- sampling
def lerp_track(keys: list[dict], t: float, field: str, default: float = 0.0) -> float:
    """Linear interpolation over ``timestamp_sec`` keys, held outside the range."""
    pts = sorted((k for k in keys if field in k), key=lambda k: k["timestamp_sec"])
    if not pts:
        return default
    if t <= pts[0]["timestamp_sec"] + EPS:
        return float(pts[0][field])
    if t >= pts[-1]["timestamp_sec"] - EPS:
        return float(pts[-1][field])
    for a, b in zip(pts, pts[1:]):
        if a["timestamp_sec"] - EPS <= t <= b["timestamp_sec"] + EPS:
            span = b["timestamp_sec"] - a["timestamp_sec"]
            u = 0.0 if span <= 0 else (t - a["timestamp_sec"]) / span
            return float(a[field]) + (float(b[field]) - float(a[field])) * u
    return float(pts[-1][field])


def _flat(keys: list[dict], section: str, axis: str) -> list[dict]:
    return [
        {"timestamp_sec": k["timestamp_sec"], axis: k[section][axis]}
        for k in keys
        if section in k and axis in k[section]
    ]


def sample_root(keys: list[dict], t: float) -> dict:
    return {
        "x": lerp_track(_flat(keys, "position", "x"), t, "x"),
        "z": lerp_track(_flat(keys, "position", "z"), t, "z"),
        "yaw": lerp_track(_flat(keys, "orientation", "yaw"), t, "yaw"),
    }


def sample_contact(name: str, keys: list[dict], t: float) -> dict:
    pts = sorted(keys, key=lambda k: k["timestamp_sec"])
    current = None
    for key in pts:
        if key["timestamp_sec"] <= t + EPS:
            current = key
    key = current or pts[0]
    point = key.get("contact_point", {})
    return {
        "id": name,
        "part": key.get("body_part", ""),
        "target": key.get("target_object_id", ""),
        "type": key.get("contact_type", ""),
        "active": bool(current and current.get("active", False)),
        "x": point.get("x", 0.0),
        "y": point.get("y", 0.0),
        "z": point.get("z", 0.0),
    }


def _round(v: float) -> float:
    return round(float(v), 4)


# --------------------------------------------------------------- timeline
def build_timeline(manifest_path: Path) -> dict:
    manifest_path = Path(manifest_path)
    manifest = load_json(manifest_path)
    base = manifest_path.parent
    warnings: list[str] = []
    shots: list[dict] = []
    frames: list[dict] = []
    start_frame = 0
    start_time = 0.0
    bounds: list[tuple[float, float]] = []

    for index, entry in enumerate(sorted(manifest["shots"], key=lambda s: s.get("order", 0))):
        payload = load_json(resolve_path(entry["render_payload_path"], base))
        lock = payload.get("global_scene_lock", {})
        fps = entry.get("fps") or lock.get("fps")
        duration = entry.get("duration_sec", lock.get("duration_sec"))
        computed = frames_for(duration, fps)
        n = int(entry.get("frame_count", computed))
        if n != computed:
            warnings.append(
                f"{entry['shot_id']}: frame_count manifest={n} != round(duration*fps)={computed}"
            )
        tracks = payload.get("spatial_control_tracks", {})
        root = tracks.get("root_trajectory", [])
        prop_tracks = tracks.get("prop_angle_tracks", {})
        contact_tracks = tracks.get("contact_tracks", {})
        props = lock.get("props", {})
        phases = payload.get("temporal_phase_prompts", [])
        validation = entry.get("validation", {})
        shot = {
            "shot_id": entry["shot_id"],
            "order": entry.get("order", index + 1),
            "duration_sec": duration,
            "fps": fps,
            "frame_count": n,
            "computed_frame_count": computed,
            "start_frame": start_frame,
            "start_time_sec": _round(start_time),
            "resolution": list(read_resolution(manifest, entry, payload)),
            "environment_id": lock.get("environment_id", ""),
            "props": {
                pid: {
                    "x": p.get("position", {}).get("x", 0.0),
                    "y": p.get("position", {}).get("y", 0.0),
                    "z": p.get("position", {}).get("z", 0.0),
                    "initial_angle_deg": p.get("initial_angle_deg", 0),
                    "final_angle_deg": p.get("final_angle_deg", 0),
                    "initial_state": p.get("initial_state", ""),
                    "final_state": p.get("final_state", ""),
                }
                for pid, p in props.items()
            },
            "phases": [
                {
                    "motion_id": ph.get("motion_id", ""),
                    "action_name": ph.get("action_name", ""),
                    "action_phase": ph.get("action_phase", ""),
                    "start_time_sec": ph.get("start_time_sec", 0.0),
                    "end_time_sec": ph.get("end_time_sec", duration),
                    "start_frame": ph.get("start_frame"),
                    "end_frame": ph.get("end_frame"),
                    "prompt": ph.get("prompt", ""),
                    "initial_state_cue": ph.get("initial_state_cue", ""),
                }
                for ph in phases
            ],
            "constraints": [
                {
                    "constraint": c.get("constraint", ""),
                    "reason": c.get("reason", ""),
                    "source": c.get("source", ""),
                }
                for c in payload.get("physics_negative_constraints", [])
            ],
            "validation": {
                "schema": validation.get("schema", {}).get("status", "N/A"),
                "physics": validation.get("physics", {}).get("status", "N/A"),
                "physics_errors": validation.get("physics", {}).get("errors", 0),
                "physics_warnings": validation.get("physics", {}).get("warnings", 0),
            },
        }
        shots.append(shot)

        previous = None
        for k in range(n):
            t = k / fps
            r = sample_root(root, t)
            if previous is not None:
                speed = math.hypot(r["x"] - previous["x"], r["z"] - previous["z"]) * fps
            else:
                nxt = sample_root(root, (k + 1) / fps) if n > 1 else r
                speed = math.hypot(nxt["x"] - r["x"], nxt["z"] - r["z"]) * fps
            previous = r
            phase_idx = 0
            for i, ph in enumerate(phases):
                if ph.get("start_time_sec", 0.0) <= t + EPS:
                    phase_idx = i
            angles = {}
            for pid, p in props.items():
                keys = prop_tracks.get(pid)
                angles[pid] = _round(
                    lerp_track(keys, t, "angle_deg", p.get("initial_angle_deg", 0))
                    if keys
                    else p.get("initial_angle_deg", 0)
                )
            contacts = [sample_contact(cid, keys, t) for cid, keys in contact_tracks.items() if keys]
            frame = {
                "g": start_frame + k,
                "shot": index,
                "k": k,
                "t": _round(start_time + t),
                "tl": _round(t),
                "x": _round(r["x"]),
                "z": _round(r["z"]),
                "yaw": _round(r["yaw"]),
                "v": _round(speed),
                "phase": phase_idx,
                "props": angles,
                "contacts": [{**c, "x": _round(c["x"]), "y": _round(c["y"]), "z": _round(c["z"])} for c in contacts],
            }
            frames.append(frame)
            bounds.append((frame["x"], frame["z"]))
            for c in frame["contacts"]:
                bounds.append((c["x"], c["z"]))
        for p in shot["props"].values():
            bounds.append((p["x"], p["z"]))
        start_frame += n
        start_time += n / fps

    transitions = []
    for tr in manifest.get("transitions", []):
        target = next((s for s in shots if s["shot_id"] == tr.get("target_shot_id")), None)
        continuity_type = tr.get("continuity_type")
        if not continuity_type and tr.get("handoff_path"):
            hp = Path(tr["handoff_path"])
            if not hp.is_absolute():
                cand = base / hp
                hp = cand if cand.is_file() else REPO / hp
            if hp.is_file():
                try:
                    continuity_type = load_json(hp).get("continuity_type")
                except (OSError, json.JSONDecodeError):
                    continuity_type = None
        transitions.append(
            {
                "source_shot_id": tr.get("source_shot_id"),
                "target_shot_id": tr.get("target_shot_id"),
                "status": tr.get("status", "N/A"),
                "strict_match": tr.get("strict_match"),
                "continuity_type": continuity_type,
                "at_frame": target["start_frame"] if target else None,
                "at_time_sec": target["start_time_sec"] if target else None,
                "physics": tr.get("physics", {}),
            }
        )

    manifest_total = manifest.get("total_frames")
    if manifest_total is not None and manifest_total != start_frame:
        warnings.append(f"total_frames manifest={manifest_total} != tong cac shot={start_frame}")

    xs = [b[0] for b in bounds] or [0.0]
    zs = [b[1] for b in bounds] or [0.0]
    statuses = [s["validation"]["schema"] for s in shots] + [s["validation"]["physics"] for s in shots]
    statuses += [t["status"] for t in transitions]
    overall = manifest.get("overall_status", "N/A")
    if any(s == "FAIL" for s in statuses):
        overall = "FAIL"
    return {
        "sequence_id": manifest.get("sequence_id", ""),
        "manifest_sha256": sha256_file(manifest_path),
        "environment_id": shots[0]["environment_id"] if shots else "",
        "shots": shots,
        "transitions": transitions,
        "frames": frames,
        "total_frames": start_frame,
        "total_duration_sec": _round(start_time),
        "manifest_total_frames": manifest_total,
        "manifest_total_duration_sec": manifest.get("total_duration_sec"),
        "overall_status": overall,
        "warnings": warnings,
        "bounds": {
            "min_x": _round(min(xs) - MARGIN_M),
            "max_x": _round(max(xs) + MARGIN_M),
            "min_z": _round(min(zs) - MARGIN_M),
            "max_z": _round(max(zs) + MARGIN_M),
        },
    }


# --------------------------------------------------------------- ffmpeg commands
def shot_name(shot: dict) -> str:
    return f"shot-{int(shot['order']):03d}"


def ffmpeg_commands(timeline: dict, video_dir: str = "video") -> list[str]:
    """The exact ffmpeg commands (relative paths) the renderer / script runs.

    One encode per shot from ``frame_%04d.png`` at the manifest fps, then the
    concat. ``concat -c copy`` is the planned path; the renderer switches to a
    re-encode (and says so) when the shots' parameters differ.
    """
    cmds = []
    for shot in timeline["shots"]:
        name = shot_name(shot)
        cmds.append(
            f"ffmpeg -y -framerate {shot['fps']} -i {video_dir}/frames/{name}/frame_%04d.png "
            f"-c:v libx264 -pix_fmt yuv420p {video_dir}/{name}.mp4"
        )
    cmds.append(f"ffmpeg -y -f concat -safe 0 -i {video_dir}/concat.txt -c copy {video_dir}/final-sequence.mp4")
    return cmds
