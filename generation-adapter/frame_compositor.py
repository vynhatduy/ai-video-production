#!/usr/bin/env python3
"""Frame Compositor (v4.6.0): composite 1280x720 staged-ref.png & spatial layout descriptions."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

REPO_ROOT = Path(__file__).resolve().parent.parent
CANVAS_WIDTH = 1280
CANVAS_HEIGHT = 720
DEFAULT_CANVAS_BG = (28, 32, 42, 255)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def normalize_frame_casting(raw: dict | None) -> dict[str, Any]:
    """Validate and normalize a shot's frame_casting dict."""
    if not isinstance(raw, dict):
        return {"environment_id": None, "placements": [], "staged_reference_path": None}

    env_id = raw.get("environment_id")
    if isinstance(env_id, str):
        env_id = env_id.strip() or None
    else:
        env_id = None

    staged_path = raw.get("staged_reference_path")
    if isinstance(staged_path, str):
        staged_path = staged_path.strip() or None
    else:
        staged_path = None

    placements_out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw.get("placements") or []):
        if not isinstance(item, dict):
            continue
        aid = str(item.get("asset_id") or "").strip()
        if not aid:
            continue
        atype = str(item.get("asset_type") or "").strip()
        if atype not in ("character", "prop"):
            atype = "prop" if aid.upper().startswith("PROP_") else "character"
        try:
            x_norm = _clamp(float(item.get("x_norm", 0.5)), 0.0, 1.0)
        except (TypeError, ValueError):
            x_norm = 0.5
        try:
            y_norm = _clamp(float(item.get("y_norm", 0.5)), 0.0, 1.0)
        except (TypeError, ValueError):
            y_norm = 0.5
        try:
            scale = _clamp(float(item.get("scale", 0.7)), 0.05, 3.0)
        except (TypeError, ValueError):
            scale = 0.7
        try:
            z_order = int(item.get("z_order", idx))
        except (TypeError, ValueError):
            z_order = idx
        flip_x = bool(item.get("flip_x", False))

        placements_out.append({
            "asset_id": aid,
            "asset_type": atype,
            "x_norm": round(x_norm, 4),
            "y_norm": round(y_norm, 4),
            "scale": round(scale, 4),
            "flip_x": flip_x,
            "z_order": z_order,
            "auto_remove_bg": bool(item.get("auto_remove_bg", False)),
        })

    return {
        "environment_id": env_id,
        "placements": placements_out,
        "staged_reference_path": staged_path,
    }


def _strip_white_studio_bg(img: Image.Image) -> Image.Image:
    """Remove near-white studio background only when all 4 corners are near-white and opaque."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    if w < 2 or h < 2:
        return rgba
    corners = [
        rgba.getpixel((0, 0)),
        rgba.getpixel((w - 1, 0)),
        rgba.getpixel((0, h - 1)),
        rgba.getpixel((w - 1, h - 1)),
    ]
    if not all(r > 235 and g > 235 and b > 235 and a > 240 for r, g, b, a in corners):
        return rgba

    px = rgba.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if r > 238 and g > 238 and b > 238:
                px[x, y] = (r, g, b, 0)
    return rgba


def _position_label(x_norm: float, y_norm: float) -> str:
    horiz = "left" if x_norm < 0.38 else ("right" if x_norm > 0.62 else "center")
    vert = "upper" if y_norm < 0.38 else ("lower" if y_norm > 0.68 else "middle")
    if horiz == "center" and vert == "middle":
        return "center"
    return f"{vert}-{horiz}" if vert != "middle" else horiz


def describe_spatial_layout(
    frame_casting: dict | None,
    registry=None,
) -> str:
    """Generate a concise natural-language spatial layout description for prompt injection."""
    casting = normalize_frame_casting(frame_casting)
    env_id = casting.get("environment_id")
    placements = casting.get("placements") or []
    parts: list[str] = []

    if env_id:
        env_entry = registry.get_asset(env_id) if registry is not None else None
        if isinstance(env_entry, dict):
            env_name = env_entry.get("display_name") or env_id
            env_desc = (env_entry.get("description") or "").strip()
            light = (env_entry.get("lighting_hint") or "").strip()
            text = f"Setting: {env_name}"
            if env_desc and env_desc.lower() not in env_name.lower():
                text += f" ({env_desc})"
            if light:
                text += f", lighting: {light}"
            parts.append(text + ".")
        else:
            parts.append(f"Setting: {env_id}.")

    if placements:
        ordered = sorted(
            enumerate(placements),
            key=lambda pair: (pair[1]["z_order"], pair[0]),
        )
        desc_items: list[str] = []
        for _, p in ordered:
            aid = p["asset_id"]
            entry = registry.get_asset(aid) if registry is not None else None
            label = (entry.get("display_name") if isinstance(entry, dict) else None) or aid
            tw = (entry.get("trigger_word") if isinstance(entry, dict) else "") or ""
            pos = _position_label(p["x_norm"], p["y_norm"])
            item_txt = f"{label}"
            if tw and tw.lower() not in label.lower():
                item_txt += f" ({tw})"
            item_txt += f" at {pos} (x={p['x_norm']:.2f}, y={p['y_norm']:.2f}, scale={p['scale']:.2f}"
            if p.get("flip_x"):
                item_txt += ", flipped horizontally"
            item_txt += ")"
            desc_items.append(item_txt)
        parts.append("Spatial staging: " + "; ".join(desc_items) + ".")

    return " ".join(parts).strip()


def compose_frame(
    frame_casting: dict | None,
    registry,
    output_path: str | Path,
    canvas_size: tuple[int, int] = (CANVAS_WIDTH, CANVAS_HEIGHT),
    remove_studio_bg: bool = True,
) -> dict[str, Any]:
    """Composite environment + sorted placements into a 1280x720 PNG reference frame."""
    casting = normalize_frame_casting(frame_casting)
    cw, ch = canvas_size
    out_path = Path(output_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    env_id = casting.get("environment_id")
    env_ref = registry.get_reference_image(env_id) if (registry is not None and env_id) else None
    if env_ref and Path(env_ref).is_file():
        with Image.open(env_ref) as env_im:
            canvas = ImageOps.fit(
                env_im.convert("RGBA"),
                (cw, ch),
                method=Image.Resampling.LANCZOS,
            )
    else:
        canvas = Image.new("RGBA", (cw, ch), DEFAULT_CANVAS_BG)

    rendered_placements: list[dict[str, Any]] = []
    skipped_assets: list[str] = []

    ordered = sorted(
        enumerate(casting.get("placements") or []),
        key=lambda pair: (pair[1]["z_order"], pair[0]),
    )

    for _, p in ordered:
        aid = p["asset_id"]
        ref = registry.get_reference_image(aid) if registry is not None else None
        if not ref or not Path(ref).is_file():
            skipped_assets.append(aid)
            continue

        with Image.open(ref) as raw_im:
            rgba_im = raw_im.convert("RGBA")
            alpha_lo, _ = rgba_im.getchannel("A").getextrema()
            has_existing_alpha = alpha_lo < 250
            if not has_existing_alpha and (p.get("auto_remove_bg") or remove_studio_bg):
                asset_im = _strip_white_studio_bg(rgba_im)
            else:
                asset_im = rgba_im

        if p.get("flip_x"):
            asset_im = asset_im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

        target_h = max(1, int(round(ch * p["scale"])))
        src_w, src_h = asset_im.size
        aspect = src_w / max(1, src_h)
        target_w = max(1, int(round(target_h * aspect)))
        resized = asset_im.resize((target_w, target_h), Image.Resampling.LANCZOS)

        cx = int(round(p["x_norm"] * cw))
        cy = int(round(p["y_norm"] * ch))
        paste_x = cx - target_w // 2
        paste_y = cy - target_h // 2

        layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        layer.paste(resized, (paste_x, paste_y), resized)
        canvas = Image.alpha_composite(canvas, layer)
        rendered_placements.append(dict(p))

    canvas.save(out_path, format="PNG")

    try:
        rel_path = str(out_path.relative_to(REPO_ROOT))
    except ValueError:
        rel_path = str(out_path)

    casting["staged_reference_path"] = rel_path
    spatial_desc = describe_spatial_layout(casting, registry)

    return {
        "staged_reference_path": rel_path,
        "width": cw,
        "height": ch,
        "environment_id": env_id,
        "rendered_placements": rendered_placements,
        "skipped_assets": skipped_assets,
        "spatial_description": spatial_desc,
    }
