"""Conditioning & Reference Frame Renderer (Phase 4 - Step 1).

Renders top-down conditioning frames and a light-background reference
frame from a Wan request + a render payload, for ControlNet-style
conditioning input. Stdlib + Pillow only; no new dependency.

Inputs (real sample shapes, Shot 01):
- wan-request.json: ``shot_id``, ``frame_count``, ``frames``; each frame
  has ``frame_index``, ``timestamp_sec`` (``= frame_index / fps``),
  ``root`` (``position {x, y, z}``, ``orientation {pitch, yaw, roll}``),
  ``prop_angles_deg`` (``{PROP_DOOR_01, PROP_DOOR_HANDLE_01}``) and
  ``contacts`` (``contact_id``, ``body_part``, ``target_object_id``,
  ``contact_type``, ``contact_point {x, y, z}``, ``active``).
  There are NO joints in a wan-request, so no skeleton is drawn: only
  the root point + yaw arrow and the contact points are rendered.
- render-payload.json: ``global_scene_lock`` (props with ``position``
  and ``initial/final_angle_deg``) and ``spatial_control_tracks``.

World -> screen (top-down): world +x maps to screen +x, world +z maps
to screen -y (the door, at high z, is at the top). Yaw 0 faces +z
(toward the door, i.e. up on screen). The door leaf rotates in the XZ
plane from the +x axis by its current angle in degrees.

BANG MAU (colour table - the ONLY colours used for data marks,
identical in every frame; inactive contacts are the same colour
faded to 40% towards the background):
- root: white (255, 255, 255), black outline, + yaw arrow in white.
- right_hand: red (255, 60, 60); left_hand: orange (255, 150, 40).
- left_foot: green (60, 200, 90); right_foot: blue (70, 120, 255).
- any other body_part: white (255, 255, 255) (same as root).
- prop track / door leaf / handle: yellow (255, 220, 0).
- root trajectory (path so far): light grey (170, 170, 170) on dark,
  mid grey (140, 140, 140) on light.
- contact active: full colour, filled; contact inactive: same colour
  faded to 40% towards the background.
- reference background (light): (245, 245, 240); cond background
  (dark): (16, 16, 20). Labels: dark (30, 30, 30) on light,
  white (235, 235, 235) on dark.

Every image carries at least the root marker + a text label, so no
image is ever empty. Font: DejaVuSans if present, else Pillow's
default bitmap font (never fails on a missing font).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
DOOR_LENGTH_M = 0.9
BOUNDS_MARGIN_M = 0.6

ROOT_COLOR = (255, 255, 255)
PROP_COLOR = (255, 220, 0)
BODY_PART_COLORS = {
    "right_hand": (255, 60, 60),
    "left_hand": (255, 150, 40),
    "left_foot": (60, 200, 90),
    "right_foot": (70, 120, 255),
}
LIGHT_BG = (245, 245, 240)
LIGHT_FLOOR = (228, 230, 232)
LIGHT_WALL = (110, 110, 110)
LIGHT_TEXT = (30, 30, 30)
LIGHT_TRAJECTORY = (140, 140, 140)
DARK_BG = (16, 16, 20)
DARK_FLOOR = (34, 36, 44)
DARK_WALL = (95, 100, 115)
DARK_TEXT = (235, 235, 235)
DARK_TRAJECTORY = (170, 170, 170)
OUTLINE = (0, 0, 0)


def _load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _load_font(size):
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except (OSError, IOError):
        return ImageFont.load_default()


def _fade(color, bg, alpha):
    """Blend ``color`` towards ``bg``; alpha=1 keeps the colour."""
    return tuple(int(round(alpha * c + (1.0 - alpha) * b))
                 for c, b in zip(color, bg))


def _sorted_frames(wan):
    frames = wan.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError("wan-request has no non-empty 'frames' list")
    return sorted(frames, key=lambda f: f.get("frame_index", 0))


def _shot_id(wan, payload):
    shot_id = wan.get("shot_id")
    lock = (payload or {}).get("global_scene_lock") or {}
    lock_id = lock.get("shot_id")
    if shot_id and lock_id and shot_id != lock_id:
        raise ValueError(
            "shot_id mismatch: wan %r != render-payload %r"
            % (shot_id, lock_id))
    if not shot_id:
        shot_id = lock_id
    if not shot_id:
        raise ValueError("no shot_id in wan-request or render-payload")
    return shot_id


def _validate_frame_count(wan):
    frames = _sorted_frames(wan)
    declared = wan.get("frame_count")
    if declared is not None and int(declared) != len(frames):
        raise ValueError(
            "frame_count mismatch: header frame_count=%s but "
            "len(frames)=%d" % (declared, len(frames)))
    return frames


def _bounds(wan, payload):
    """World (x, z) bounds covering root, contacts and props."""
    xs, zs = [], []
    for frame in _sorted_frames(wan):
        pos = (frame.get("root") or {}).get("position") or {}
        if "x" in pos and "z" in pos:
            xs.append(float(pos["x"]))
            zs.append(float(pos["z"]))
        for contact in frame.get("contacts") or []:
            pt = contact.get("contact_point") or {}
            if "x" in pt and "z" in pt:
                xs.append(float(pt["x"]))
                zs.append(float(pt["z"]))
    props = ((payload or {}).get("global_scene_lock") or {}).get("props") or {}
    for prop in props.values():
        pos = (prop or {}).get("position") or {}
        if "x" in pos and "z" in pos:
            xs.append(float(pos["x"]))
            zs.append(float(pos["z"]))
    if not xs:
        xs, zs = [0.0], [0.0]
    xmin, xmax = min(xs) - BOUNDS_MARGIN_M, max(xs) + BOUNDS_MARGIN_M
    zmin, zmax = min(zs) - BOUNDS_MARGIN_M, max(zs) + BOUNDS_MARGIN_M
    if xmax - xmin < 1.0:
        mid = (xmin + xmax) / 2.0
        xmin, xmax = mid - 0.5, mid + 0.5
    if zmax - zmin < 1.0:
        mid = (zmin + zmax) / 2.0
        zmin, zmax = mid - 0.5, mid + 0.5
    return (xmin, xmax, zmin, zmax)


class _Projector:
    """World (x, z) -> screen (px, py); +z is up on screen."""

    def __init__(self, bounds, width, height):
        xmin, xmax, zmin, zmax = bounds
        self.margin = max(4, int(round(min(width, height) * 0.08)))
        self.sx = (width - 2 * self.margin) / (xmax - xmin)
        self.sy = (height - 2 * self.margin) / (zmax - zmin)
        self.xmin, self.zmax = xmin, zmax
        self.width, self.height = width, height

    def xy(self, x, z):
        px = self.margin + (x - self.xmin) * self.sx
        py = self.margin + (self.zmax - z) * self.sy
        return (px, py)

    def rect(self, bounds):
        xmin, xmax, zmin, zmax = bounds
        x0, y0 = self.xy(xmin, zmax)
        x1, y1 = self.xy(xmax, zmin)
        return [x0, y0, x1, y1]


def _draw_door(draw, proj, payload, frame, width):
    props = ((payload or {}).get("global_scene_lock") or {}).get("props") or {}
    angles = (frame or {}).get("prop_angles_deg") or {}
    leaf_w = max(2, width // 320)
    for prop_id, prop in props.items():
        pos = (prop or {}).get("position") or {}
        if "x" not in pos or "z" not in pos:
            continue
        hx, hz = float(pos["x"]), float(pos["z"])
        cx, cy = proj.xy(hx, hz)
        if prop_id == "PROP_DOOR_01":
            angle = float(angles.get(
                prop_id, prop.get("initial_angle_deg", 0) or 0))
            rad = math.radians(angle)
            ex = hx + DOOR_LENGTH_M * math.cos(rad)
            ez = hz + DOOR_LENGTH_M * math.sin(rad)
            ex_px, ey_px = proj.xy(ex, ez)
            draw.line([cx, cy, ex_px, ey_px], fill=PROP_COLOR,
                      width=leaf_w)
            r = max(4, width // 160)
            draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                         fill=PROP_COLOR, outline=OUTLINE)
        else:
            r = max(3, width // 200)
            draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                         fill=PROP_COLOR, outline=OUTLINE)


def _draw_contacts(draw, proj, frame, bg, width):
    for contact in frame.get("contacts") or []:
        pt = contact.get("contact_point") or {}
        if "x" not in pt or "z" not in pt:
            continue
        color = BODY_PART_COLORS.get(
            contact.get("body_part"), ROOT_COLOR)
        if not contact.get("active", False):
            color = _fade(color, bg, 0.4)
        cx, cy = proj.xy(float(pt["x"]), float(pt["z"]))
        r = max(5, width // 140)
        if "hand" in str(contact.get("body_part", "")):
            draw.rectangle([cx - r, cy - r, cx + r, cy + r],
                           fill=color, outline=OUTLINE)
        else:
            draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                         fill=color, outline=OUTLINE)


def _draw_root(draw, proj, frame, width):
    root = frame.get("root") or {}
    pos = root.get("position") or {}
    ori = root.get("orientation") or {}
    if "x" not in pos or "z" not in pos:
        return
    cx, cy = proj.xy(float(pos["x"]), float(pos["z"]))
    yaw = math.radians(float(ori.get("yaw", 0) or 0))
    # Yaw 0 faces +z (up on screen): screen dir (sin, -cos).
    tip = proj.xy(float(pos["x"]) + 0.35 * math.sin(yaw),
                  float(pos["z"]) + 0.35 * math.cos(yaw))
    draw.line([cx, cy, tip[0], tip[1]], fill=ROOT_COLOR,
              width=max(2, width // 360))
    r = max(6, width // 110)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                 fill=ROOT_COLOR, outline=OUTLINE, width=2)


def _draw_scene(wan, payload, frame, resolution, light):
    width, height = int(resolution[0]), int(resolution[1])
    if width <= 0 or height <= 0:
        raise ValueError("resolution must be positive: %r" % (resolution,))
    bg = LIGHT_BG if light else DARK_BG
    floor = LIGHT_FLOOR if light else DARK_FLOOR
    wall = LIGHT_WALL if light else DARK_WALL
    text_color = LIGHT_TEXT if light else DARK_TEXT
    traj_color = LIGHT_TRAJECTORY if light else DARK_TRAJECTORY
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    bounds = _bounds(wan, payload)
    proj = _Projector(bounds, width, height)
    draw.rectangle(proj.rect(bounds), fill=floor, outline=wall,
                   width=max(2, width // 480))
    frames = _sorted_frames(wan)
    upto = int(frame.get("frame_index", 0))
    path = []
    for other in frames:
        if int(other.get("frame_index", 0)) > upto:
            break
        pos = (other.get("root") or {}).get("position") or {}
        if "x" in pos and "z" in pos:
            path.append(proj.xy(float(pos["x"]), float(pos["z"])))
    if len(path) >= 2:
        draw.line(path, fill=traj_color, width=max(1, width // 640))
    _draw_door(draw, proj, payload, frame, width)
    _draw_contacts(draw, proj, frame, bg, width)
    _draw_root(draw, proj, frame, width)
    font = _load_font(max(11, width // 64))
    small = _load_font(max(10, width // 80))
    shot_id = _shot_id(wan, payload)
    root = frame.get("root") or {}
    pos = root.get("position") or {}
    ori = root.get("orientation") or {}
    angles = frame.get("prop_angles_deg") or {}
    tag = "REFERENCE" if light else "CONDITIONING"
    x0 = proj.margin
    y0 = max(2, proj.margin // 3)
    lines = [
        "%s  %s  frame %d  t=%.3fs" % (
            shot_id, tag, int(frame.get("frame_index", 0)),
            float(frame.get("timestamp_sec", 0) or 0)),
        "root=(%.2f, %.2f, %.2f) yaw=%.1f deg" % (
            float(pos.get("x", 0) or 0), float(pos.get("y", 0) or 0),
            float(pos.get("z", 0) or 0), float(ori.get("yaw", 0) or 0)),
    ]
    if angles:
        lines.append("  ".join("%s: %.1f deg" % (k, float(v))
                               for k, v in sorted(angles.items())))
    for i, line in enumerate(lines):
        draw.text((x0, y0 + i * (font.size + 2)), line,
                  fill=text_color, font=font if i == 0 else small)
    return img


def render_cond_frame(frame, wan, payload, resolution=(1280, 720)):
    """Render one dark-background conditioning frame (PIL Image).

    ``frame`` is a single wan-request frame dict; ``wan``/``payload``
    are the full loaded dicts (used for bounds, trajectory and props).
    """
    _validate_frame_count(wan)
    return _draw_scene(wan, payload, frame, resolution, light=False)


def render_reference(wan, payload, output_path, resolution=(1280, 720)):
    """Render the light-background t=0 reference frame to ``output_path``.

    Returns the absolute path (str) of the written PNG.
    """
    frames = _validate_frame_count(wan)
    img = _draw_scene(wan, payload, frames[0], resolution, light=True)
    out = Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, format="PNG")
    return str(out)


def render_conditioning(payload_path, wan_path, output_dir,
                        resolution=(1280, 720)):
    """Render reference + one cond frame per wan frame into ``output_dir``.

    Returns ``{"shot_id", "reference_png", "cond_frames",
    "frame_count", "resolution"}`` with absolute PNG paths; ``resolution``
    is ``[width, height]``. Raises ``ValueError`` when the wan header
    ``frame_count`` disagrees with ``len(frames)``.
    """
    wan = _load_json(wan_path)
    payload = _load_json(payload_path)
    frames = _validate_frame_count(wan)
    shot_id = _shot_id(wan, payload)
    width, height = int(resolution[0]), int(resolution[1])
    out_dir = Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ref_path = render_reference(
        wan, payload, out_dir / ("%s_reference.png" % shot_id),
        resolution=(width, height))
    cond_frames = []
    for frame in frames:
        idx = int(frame.get("frame_index", 0))
        path = out_dir / ("cond_%04d.png" % idx)
        render_cond_frame(frame, wan, payload,
                          resolution=(width, height)).save(path,
                                                          format="PNG")
        cond_frames.append(str(path.resolve()))
    return {
        "shot_id": shot_id,
        "reference_png": ref_path,
        "cond_frames": cond_frames,
        "frame_count": len(frames),
        "resolution": [width, height],
    }
