#!/usr/bin/env python3
"""AI Asset Generator (v4.6.1): Prompt-first Draft, Refine & Transparent Cutout support."""
from __future__ import annotations

import base64
import importlib.util
import io
import os
import re
import unicodedata
from collections import deque
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageOps

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ASSETS_DIR = REPO_ROOT / "studio" / "assets"
DEFAULT_IMAGE_MODEL = "gpt-image-1"
VALID_ASSET_TYPES = ("character", "prop", "environment")
ASSET_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")

_TYPE_PREFIX = {
    "character": "CHAR",
    "environment": "ENV",
    "prop": "PROP",
}

_PROMPT_TEMPLATES: dict[str, tuple[str, str]] = {
    "character": (
        "1024x1024",
        "Full-body/medium studio character sheet portrait, clean neutral background, "
        "consistent facial details and outfit, {description}",
    ),
    "environment": (
        "1536x1024",
        "Wide 16:9 cinematic empty background scene, no people, consistent lighting and perspective, "
        "{description}",
    ),
    "prop": (
        "1024x1024",
        "Isolated hero object product shot on clean neutral background, {description}",
    ),
}


class MissingAPIKeyError(ValueError):
    """Raised when OPENAI_API_KEY is not configured."""


class AssetGenerationError(RuntimeError):
    """Raised when OpenAI Images API returns an error or invalid image payload."""


def _load_config_manager():
    cfg_path = REPO_ROOT / "studio" / "config_manager.py"
    spec = importlib.util.spec_from_file_location("studio_config_manager", cfg_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _resolve_openai_settings(dotenv_path: str | Path | None = None) -> tuple[str, str, str]:
    cm = _load_config_manager()
    dotenv = cm.parse_dotenv(Path(dotenv_path)) if dotenv_path is not None else cm.parse_dotenv()
    api_key = cm.resolve_api_key("OPENAI_API_KEY", ("OPENAI_API_KEY",), dotenv=dotenv)
    base_url = (
        cm.resolve_api_key("OPENAI_BASE_URL", ("LLM_BASE_URL",), dotenv=dotenv)
        or "https://api.openai.com/v1"
    ).rstrip("/")
    model = (
        os.environ.get("OPENAI_IMAGE_MODEL", "").strip()
        or str(dotenv.get("OPENAI_IMAGE_MODEL", "")).strip()
        or DEFAULT_IMAGE_MODEL
    )
    return api_key, base_url, model


def infer_asset_metadata(
    prompt: str,
    asset_type: str,
    existing_ids: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict[str, str]:
    """Infer unique asset_id, concise display_name, and trigger_word from a prompt."""
    if asset_type not in VALID_ASSET_TYPES:
        raise ValueError(
            f"asset_type phai la mot trong {VALID_ASSET_TYPES}, got {asset_type!r}"
        )
    raw = (prompt or "").strip()
    if not raw:
        raise ValueError("prompt khong duoc de trong")

    ascii_txt = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    words = [w.upper() for w in re.findall(r"[A-Za-z0-9]+", ascii_txt) if len(w) >= 2]
    slug_parts = words[:2] if words else ["ASSET"]
    slug = "_".join(slug_parts)[:24]
    prefix = _TYPE_PREFIX[asset_type]

    existing = {str(x).strip().upper() for x in (existing_ids or []) if str(x).strip()}
    idx = 1
    while True:
        cand = f"{prefix}_{slug}_{idx:02d}"
        if cand.upper() not in existing:
            asset_id = cand
            break
        idx += 1

    clean_line = re.sub(r"\s+", " ", raw).strip()
    display_name = clean_line[:38].rstrip(" ,.;:") + ("…" if len(clean_line) > 38 else "")
    trigger_word = clean_line[:120].rstrip(" ,.;:")
    return {
        "asset_id": asset_id,
        "display_name": display_name or asset_id,
        "trigger_word": trigger_word,
        "description": clean_line,
        "lighting_hint": "",
    }


def detect_transparency(image_path: str | Path) -> bool:
    """Return True if the image has an alpha channel with any non-opaque pixel (< 250)."""
    p = Path(image_path)
    if not p.is_file():
        return False
    with Image.open(p) as im:
        if im.mode not in ("RGBA", "LA", "PA") and "transparency" not in im.info:
            return False
        alpha = im.convert("RGBA").getchannel("A")
        lo, _ = alpha.getextrema()
        return lo < 250


def remove_solid_background_if_requested(
    image_path: str | Path,
    tolerance: int = 28,
) -> bool:
    """Flood-fill from image borders to remove a uniform solid background into RGBA alpha."""
    p = Path(image_path)
    if not p.is_file():
        return False
    with Image.open(p) as im:
        rgba = im.convert("RGBA")

    w, h = rgba.size
    if w < 2 or h < 2:
        return False

    px = rgba.load()
    corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
    ref_r, ref_g, ref_b, _ = corners[0]

    def _close(c1: tuple[int, int, int, int], c2: tuple[int, int, int]) -> bool:
        return (
            abs(c1[0] - c2[0]) <= tolerance
            and abs(c1[1] - c2[1]) <= tolerance
            and abs(c1[2] - c2[2]) <= tolerance
        )

    bg_ref = (ref_r, ref_g, ref_b)
    visited = bytearray(w * h)
    q: deque[tuple[int, int]] = deque()

    for x in range(w):
        q.append((x, 0))
        q.append((x, h - 1))
    for y in range(1, h - 1):
        q.append((0, y))
        q.append((w - 1, y))

    removed_any = False
    while q:
        cx, cy = q.popleft()
        pos = cy * w + cx
        if visited[pos]:
            continue
        visited[pos] = 1
        cur = px[cx, cy]
        if cur[3] > 0 and _close(cur, bg_ref):
            px[cx, cy] = (cur[0], cur[1], cur[2], 0)
            removed_any = True
            if cx > 0:
                q.append((cx - 1, cy))
            if cx + 1 < w:
                q.append((cx + 1, cy))
            if cy > 0:
                q.append((cx, cy - 1))
            if cy + 1 < h:
                q.append((cx, cy + 1))

    if removed_any:
        rgba.save(p, format="PNG")
    return removed_any


def build_asset_prompt(
    asset_type: str,
    description: str,
    lighting_hint: str = "",
) -> tuple[str, str]:
    """Return (size, normalized_prompt) for the given asset_type."""
    if asset_type not in _PROMPT_TEMPLATES:
        raise ValueError(
            f"asset_type phai la mot trong {VALID_ASSET_TYPES}, got {asset_type!r}"
        )
    desc = (description or "").strip()
    if not desc:
        raise ValueError("description khong duoc de trong khi tao anh AI")
    size, template = _PROMPT_TEMPLATES[asset_type]
    prompt = template.format(description=desc)
    light = (lighting_hint or "").strip()
    if light:
        prompt = f"{prompt}, lighting: {light}"
    return size, prompt


def _extract_image_bytes(resp) -> bytes:
    try:
        data = resp.json()
        item = (data.get("data") or [])[0]
    except Exception as exc:
        raise AssetGenerationError(f"Phan hoi OpenAI Images API khong hop le: {exc}") from exc

    if isinstance(item, dict) and item.get("b64_json"):
        try:
            return base64.b64decode(item["b64_json"])
        except Exception as exc:
            raise AssetGenerationError(f"Giai ma b64_json that bai: {exc}") from exc
    if isinstance(item, dict) and item.get("url"):
        try:
            dl = requests.get(item["url"], timeout=60)
            if getattr(dl, "status_code", 200) >= 400:
                raise AssetGenerationError(f"Tai anh tu URL that bai: HTTP {dl.status_code}")
            return dl.content
        except requests.RequestException as exc:
            raise AssetGenerationError(f"Tai anh tu URL that bai: {exc}") from exc
    raise AssetGenerationError("OpenAI Images API khong tra ve b64_json hoac url")


def _save_png_bytes(img_bytes: bytes, out_path: Path, asset_type: str) -> tuple[int, int, bool]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(img_bytes)) as img:
        rgba = img.convert("RGBA")
        if asset_type == "environment":
            rgba = ImageOps.fit(rgba, (1280, 720), method=Image.Resampling.LANCZOS)
        width, height = rgba.size
        rgba.save(out_path, format="PNG")
    return width, height, detect_transparency(out_path)


def generate_asset_image(
    asset_type: str,
    prompt: str,
    output_path: str | Path,
    *,
    transparent_background: bool | None = None,
    lighting_hint: str = "",
    dotenv_path: str | Path | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    """Generate an asset PNG at output_path with optional transparent background."""
    if asset_type not in VALID_ASSET_TYPES:
        raise ValueError(
            f"asset_type phai la mot trong {VALID_ASSET_TYPES}, got {asset_type!r}"
        )
    if transparent_background is None:
        transparent_background = asset_type in ("character", "prop")

    size, full_prompt = build_asset_prompt(asset_type, prompt, lighting_hint)
    if transparent_background and "transparent" not in full_prompt.lower():
        full_prompt = f"{full_prompt}, isolated on transparent background"

    api_key, base_url, model = _resolve_openai_settings(dotenv_path=dotenv_path)
    if not api_key:
        raise MissingAPIKeyError(
            "Chua cau hinh OPENAI_API_KEY. Vui long nhap OPENAI_API_KEY trong Cai dat (Settings) de tao anh AI."
        )

    endpoint = f"{base_url}/images/generations"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body: dict[str, Any] = {
        "model": model,
        "prompt": full_prompt,
        "size": size,
        "n": 1,
    }
    if transparent_background:
        body["background"] = "transparent"
        body["output_format"] = "png"

    try:
        resp = requests.post(endpoint, headers=headers, json=body, timeout=timeout)
        if getattr(resp, "status_code", 200) == 400 and transparent_background:
            fallback_body = {k: v for k, v in body.items() if k not in ("background", "output_format")}
            resp = requests.post(endpoint, headers=headers, json=fallback_body, timeout=timeout)
    except requests.RequestException as exc:
        raise AssetGenerationError(f"Ket noi OpenAI Images API that bai: {exc}") from exc

    if getattr(resp, "status_code", 200) >= 400:
        detail = getattr(resp, "text", "")[:300]
        raise AssetGenerationError(
            f"OpenAI Images API loi HTTP {resp.status_code}: {detail}"
        )

    img_bytes = _extract_image_bytes(resp)
    out_path = Path(output_path).resolve()
    width, height, has_alpha = _save_png_bytes(img_bytes, out_path, asset_type)
    return {
        "output_path": str(out_path),
        "width": width,
        "height": height,
        "has_transparency": has_alpha,
        "prompt_used": full_prompt,
        "model": model,
    }


def refine_asset_image(
    base_image_path: str | Path,
    edit_instruction: str,
    asset_type: str,
    output_path: str | Path,
    *,
    transparent_background: bool | None = None,
    original_prompt: str = "",
    dotenv_path: str | Path | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    """Refine an existing draft image via OpenAI /images/edits, falling back to /images/generations."""
    base_p = Path(base_image_path)
    if not base_p.is_file():
        raise FileNotFoundError(f"Khong tim thay anh nhap goc: {base_p}")
    instr = (edit_instruction or "").strip()
    if not instr:
        raise ValueError("edit_instruction khong duoc de trong")
    if asset_type not in VALID_ASSET_TYPES:
        raise ValueError(
            f"asset_type phai la mot trong {VALID_ASSET_TYPES}, got {asset_type!r}"
        )
    if transparent_background is None:
        transparent_background = asset_type in ("character", "prop")

    api_key, base_url, model = _resolve_openai_settings(dotenv_path=dotenv_path)
    if not api_key:
        raise MissingAPIKeyError(
            "Chua cau hinh OPENAI_API_KEY. Vui long nhap OPENAI_API_KEY trong Cai dat (Settings) de sua anh AI."
        )

    size, _ = _PROMPT_TEMPLATES[asset_type]
    edit_prompt = instr
    if transparent_background and "transparent" not in edit_prompt.lower():
        edit_prompt = f"{edit_prompt}, keep transparent background"

    edits_url = f"{base_url}/images/edits"
    headers = {"Authorization": f"Bearer {api_key}"}
    data: dict[str, Any] = {
        "model": model,
        "prompt": edit_prompt,
        "size": size,
        "n": "1",
    }
    if transparent_background:
        data["background"] = "transparent"

    try:
        with open(base_p, "rb") as fh:
            files = {"image": (base_p.name, fh, "image/png")}
            resp = requests.post(edits_url, headers=headers, data=data, files=files, timeout=timeout)
        if getattr(resp, "status_code", 200) < 400:
            img_bytes = _extract_image_bytes(resp)
            out_p = Path(output_path).resolve()
            width, height, has_alpha = _save_png_bytes(img_bytes, out_p, asset_type)
            return {
                "output_path": str(out_p),
                "width": width,
                "height": height,
                "has_transparency": has_alpha,
                "prompt_used": edit_prompt,
                "model": model,
                "mode": "edits",
            }
    except requests.RequestException:
        pass

    combined_prompt = f"{original_prompt.strip()}, {instr}".strip(" ,") if original_prompt.strip() else instr
    gen_res = generate_asset_image(
        asset_type=asset_type,
        prompt=combined_prompt,
        output_path=output_path,
        transparent_background=transparent_background,
        dotenv_path=dotenv_path,
        timeout=timeout,
    )
    gen_res["mode"] = "generations_fallback"
    return gen_res


def generate_asset(
    asset_id: str,
    asset_type: str,
    description: str,
    *,
    display_name: str = "",
    lighting_hint: str = "",
    trigger_word: str = "",
    transparent_background: bool | None = None,
    output_dir: str | Path | None = None,
    dotenv_path: str | Path | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    """Generate an asset image via OpenAI Images API, save PNG, and return AssetRegistry metadata."""
    aid = str(asset_id or "").strip()
    if not aid or not ASSET_ID_RE.match(aid):
        raise ValueError("asset_id khong hop le (chi gom A-Z, a-z, 0-9, _, -)")
    target_dir = Path(output_dir) if output_dir is not None else DEFAULT_ASSETS_DIR
    out_path = (target_dir / f"{aid}.png").resolve()

    gen = generate_asset_image(
        asset_type=asset_type,
        prompt=description,
        output_path=out_path,
        transparent_background=transparent_background,
        lighting_hint=lighting_hint,
        dotenv_path=dotenv_path,
        timeout=timeout,
    )
    try:
        ref_path = str(out_path.relative_to(REPO_ROOT))
    except ValueError:
        ref_path = str(out_path)

    return {
        "asset_id": aid,
        "asset_type": asset_type,
        "display_name": (display_name or "").strip() or aid,
        "description": description.strip(),
        "lighting_hint": (lighting_hint or "").strip(),
        "trigger_word": (trigger_word or "").strip() or description.strip(),
        "reference_image_path": ref_path,
        "prompt_used": gen["prompt_used"],
        "model": gen["model"],
        "width": gen["width"],
        "height": gen["height"],
        "has_transparency": gen["has_transparency"],
    }
