#!/usr/bin/env python3
"""AI Asset Generator (v4.6.1): Prompt-first Draft, Refine & Transparent Cutout support."""
from __future__ import annotations

import base64
import importlib.util
import io
import os
import re
import shutil
import subprocess
import unicodedata
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageColor, ImageDraw, ImageOps

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ASSETS_DIR = REPO_ROOT / "studio" / "assets"
DEFAULT_IMAGE_MODEL = "gpt-image-1"
DEFAULT_SVG_MODEL = "gpt-4o-mini"
VALID_ASSET_TYPES = ("character", "prop", "environment")
VALID_RENDER_MODES = ("svg_code", "direct_png")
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
    model_override: str | None = None,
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

    api_key, base_url, default_model = _resolve_openai_settings(dotenv_path=dotenv_path)
    chosen_model = (model_override or "").strip() or default_model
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
        "model": chosen_model,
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
        "model": chosen_model,
        "model_used": chosen_model,
    }


def refine_asset_image(
    base_image_path: str | Path,
    edit_instruction: str,
    asset_type: str,
    output_path: str | Path,
    *,
    transparent_background: bool | None = None,
    original_prompt: str = "",
    model_override: str | None = None,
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

    api_key, base_url, default_model = _resolve_openai_settings(dotenv_path=dotenv_path)
    chosen_model = (model_override or "").strip() or default_model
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
        "model": chosen_model,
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
                "model": chosen_model,
                "model_used": chosen_model,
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
        model_override=chosen_model,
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
    model_override: str | None = None,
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
        model_override=model_override,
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
        "model_used": gen["model_used"],
        "width": gen["width"],
        "height": gen["height"],
        "has_transparency": gen["has_transparency"],
    }


_DIRECT_PNG_KEYWORDS = (
    "tả thực", "ta thuc",
    "chân thực", "chan thuc",
    "photorealistic", "photo realistic", "realistic",
    "điện ảnh", "dien anh", "cinematic",
    "người thật", "nguoi that",
    "3d", "ảnh chụp", "anh chup",
    "studio photo", "macro",
)

_SVG_CODE_KEYWORDS = (
    "hoạt hình", "hoat hinh",
    "2d", "vector", "svg", "anime", "cartoon", "chibi",
    "minh họa", "minh hoa",
    "flat", "phác thảo", "phac thao",
    "storyboard", "icon",
)


def _resolve_svg_settings(dotenv_path: str | Path | None = None) -> tuple[str, str, str]:
    cm = _load_config_manager()
    dotenv = cm.parse_dotenv(Path(dotenv_path)) if dotenv_path is not None else cm.parse_dotenv()
    api_key = cm.resolve_api_key("OPENAI_API_KEY", ("OPENAI_API_KEY",), dotenv=dotenv)
    base_url = (
        cm.resolve_api_key("OPENAI_BASE_URL", ("LLM_BASE_URL",), dotenv=dotenv)
        or "https://api.openai.com/v1"
    ).rstrip("/")
    model = (
        os.environ.get("OPENAI_SVG_MODEL", "").strip()
        or str(dotenv.get("OPENAI_SVG_MODEL", "")).strip()
        or os.environ.get("LLM_MODEL", "").strip()
        or str(dotenv.get("LLM_MODEL", "")).strip()
        or DEFAULT_SVG_MODEL
    )
    return api_key, base_url, model


def recommend_render_mode(prompt: str, asset_type: str = "character") -> dict[str, Any]:
    """Analyze prompt & asset_type and recommend either 'svg_code' or 'direct_png' with trade-offs."""
    if asset_type not in VALID_ASSET_TYPES:
        raise ValueError(
            f"asset_type phai la mot trong {VALID_ASSET_TYPES}, got {asset_type!r}"
        )
    raw = (prompt or "").strip()
    low = raw.lower()

    png_hits = [kw for kw in _DIRECT_PNG_KEYWORDS if kw in low]
    svg_hits = [kw for kw in _SVG_CODE_KEYWORDS if kw in low]

    if png_hits and len(png_hits) > len(svg_hits):
        recommended = "direct_png"
        matched = ", ".join(png_hits[:3])
        reason = (
            f"Mô tả có yếu tố tả thực ({matched}) — nên dùng PNG trực tiếp để đạt ánh sáng, "
            "chất liệu da/vải và chiều sâu điện ảnh tốt nhất."
        )
    elif svg_hits:
        recommended = "svg_code"
        matched = ", ".join(svg_hits[:3])
        reason = (
            f"Mô tả phù hợp phong cách đồ họa/2D ({matched}) — Code SVG tiết kiệm ~95% chi phí, "
            "không nền 100% và dễ sửa chi tiết nhiều vòng."
        )
    else:
        recommended = "svg_code"
        reason = (
            "Mô tả trung tính — gợi ý dựng nháp bằng Code SVG để tiết kiệm chi phí thử nghiệm; "
            "nếu cần ảnh tả thực điện ảnh, bạn có thể chọn hoặc nâng cấp sang direct_png bất cứ lúc nào."
        )

    options = [
        {
            "mode": "svg_code",
            "title": "🎨 Code SVG (Dựng PNG tại máy)",
            "cost_estimate": "~$0.002/lượt (Tiết kiệm ~95%)",
            "benefits": [
                "Không nền 100% tự nhiên (PNG RGBA sạch tuyệt đối)",
                "Sửa nhiều vòng giữ nguyên bố cục/nhân vật cũ, không lệch dáng",
                "Sắc nét ở mọi kích thước (vector 1024x1024 / 1280x720)",
            ],
            "best_for": [
                "Hoạt hình 2D, anime, cartoon, chibi",
                "Vector, minh họa flat, icon, phác thảo storyboard",
                "Dựng nháp nhanh chi phí cực thấp trước khi chốt",
            ],
            "limitations": [
                "Không phù hợp ảnh chụp người thật, ánh sáng studio phức tạp hoặc chất liệu tả thực 3D",
            ],
        },
        {
            "mode": "direct_png",
            "title": "📸 PNG Trực tiếp (AI Image)",
            "cost_estimate": "~$0.04–$0.19/lượt",
            "benefits": [
                "Ánh sáng điện ảnh, đổ bóng, chất liệu da/vải chân thực",
                "Chiều sâu 3D tự nhiên cho nhân vật và bối cảnh tả thực",
                "Hỗ trợ hậu kỳ tách nền Alpha PNG cho nhân vật/đạo cụ",
            ],
            "best_for": [
                "Video tả thực, người thật, phong cách điện ảnh / studio photo",
                "Quảng cáo sản phẩm thật, macro, kiến trúc 3D",
            ],
            "limitations": [
                "Chi phí cao hơn ~20–90x mỗi lượt nháp/chỉnh sửa so với Code SVG",
            ],
        },
    ]

    return {
        "recommended_mode": recommended,
        "reason": reason,
        "asset_type": asset_type,
        "options": options,
    }


def sanitize_svg_code(raw_text: str) -> str:
    """Extract <svg>...</svg> block, strip markdown fences, and remove dangerous tags/attributes."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("LLM khong tra ve ma SVG hop le (rong)")

    # Strip markdown code fences if present
    text = re.sub(r"```(?:svg|xml|html)?\s*", "", text, flags=re.IGNORECASE)
    text = text.replace("```", "").strip()

    match = re.search(r"<svg\b[^>]*>.*?</svg>", text, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        raise ValueError("Khong tim thay the <svg>...</svg> hop le trong phan hoi LLM")

    svg = match.group(0).strip()

    # Remove dangerous tags
    svg = re.sub(r"<script\b[^>]*>.*?</script>", "", svg, flags=re.IGNORECASE | re.DOTALL)
    svg = re.sub(r"<script\b[^>]*/>", "", svg, flags=re.IGNORECASE)
    svg = re.sub(r"<foreignObject\b[^>]*>.*?</foreignObject>", "", svg, flags=re.IGNORECASE | re.DOTALL)
    svg = re.sub(r"<foreignObject\b[^>]*/>", "", svg, flags=re.IGNORECASE)

    # Remove inline event handlers (onload=, onclick=, onerror=, ...)
    svg = re.sub(r"""\s+on[a-zA-Z0-9_-]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", "", svg, flags=re.IGNORECASE)

    # Remove javascript: URIs
    svg = re.sub(r"javascript\s*:", "", svg, flags=re.IGNORECASE)

    # Ensure xmlns is declared on root <svg>
    if "xmlns=" not in svg[:200].lower():
        svg = re.sub(r"<svg\b", '<svg xmlns="http://www.w3.org/2000/svg"', svg, count=1, flags=re.IGNORECASE)

    return svg


def _call_svg_chat_completion(
    messages: list[dict[str, str]],
    *,
    model_override: str | None = None,
    dotenv_path: str | Path | None = None,
    timeout: int = 120,
) -> tuple[str, str]:
    api_key, base_url, default_model = _resolve_svg_settings(dotenv_path=dotenv_path)
    chosen_model = (model_override or "").strip() or default_model
    if not api_key:
        raise MissingAPIKeyError(
            "Chua cau hinh OPENAI_API_KEY. Vui long nhap OPENAI_API_KEY trong Cai dat (Settings) de tao SVG bang AI."
        )

    endpoint = f"{base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": chosen_model,
        "messages": messages,
        "temperature": 0.4,
    }
    try:
        resp = requests.post(endpoint, headers=headers, json=body, timeout=timeout)
    except requests.RequestException as exc:
        raise AssetGenerationError(f"Ket noi OpenAI Chat Completions API that bai: {exc}") from exc

    if getattr(resp, "status_code", 200) >= 400:
        detail = getattr(resp, "text", "")[:300]
        raise AssetGenerationError(
            f"OpenAI Chat Completions API loi HTTP {resp.status_code}: {detail}"
        )

    try:
        data = resp.json()
        raw_content = data["choices"][0]["message"]["content"]
    except Exception as exc:
        raise AssetGenerationError(f"Phan hoi Chat Completions khong hop le: {exc}") from exc

    svg_code = sanitize_svg_code(str(raw_content))
    return svg_code, chosen_model


def _svg_dimensions_for_type(asset_type: str) -> tuple[int, int]:
    if asset_type == "environment":
        return 1280, 720
    return 1024, 1024


def generate_svg_code(
    prompt: str,
    asset_type: str = "character",
    transparent_background: bool | None = None,
    *,
    model_override: str | None = None,
    dotenv_path: str | Path | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    """Generate clean vector SVG code for an asset via /v1/chat/completions."""
    if asset_type not in VALID_ASSET_TYPES:
        raise ValueError(
            f"asset_type phai la mot trong {VALID_ASSET_TYPES}, got {asset_type!r}"
        )
    desc = (prompt or "").strip()
    if not desc:
        raise ValueError("prompt khong duoc de trong khi tao SVG")
    if transparent_background is None:
        transparent_background = asset_type in ("character", "prop")

    w, h = _svg_dimensions_for_type(asset_type)
    bg_rule = (
        "Do NOT draw any full-canvas background rectangle or solid background fill — leave the canvas 100% transparent."
        if transparent_background
        else "Draw a complete full-bleed 16:9 background scene filling the entire viewBox."
    )
    sys_msg = (
        "You are an expert vector illustrator. Output ONLY valid, clean SVG markup "
        f'starting with <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}"> and ending with </svg>. '
        "Use rich <defs> linearGradient/radialGradient, structured <g> layers, and clean <path>/<circle>/<rect>/<ellipse>/<polygon> shapes. "
        f"{bg_rule} Never include <script>, <foreignObject>, or event attributes."
    )
    user_msg = f"Asset type: {asset_type}\nDescription: {desc}"
    svg_code, chosen_model = _call_svg_chat_completion(
        [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
        model_override=model_override,
        dotenv_path=dotenv_path,
        timeout=timeout,
    )
    return {
        "svg_code": svg_code,
        "model": chosen_model,
        "model_used": chosen_model,
        "width": w,
        "height": h,
        "view_box": f"0 0 {w} {h}",
    }


def refine_svg_code(
    base_svg_code: str,
    edit_instruction: str,
    asset_type: str = "character",
    transparent_background: bool | None = None,
    *,
    model_override: str | None = None,
    dotenv_path: str | Path | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    """Refine existing SVG code locally according to edit_instruction while preserving layout."""
    if asset_type not in VALID_ASSET_TYPES:
        raise ValueError(
            f"asset_type phai la mot trong {VALID_ASSET_TYPES}, got {asset_type!r}"
        )
    base_svg = (base_svg_code or "").strip()
    if not base_svg:
        raise ValueError("base_svg_code khong duoc de trong")
    instr = (edit_instruction or "").strip()
    if not instr:
        raise ValueError("edit_instruction khong duoc de trong")
    if transparent_background is None:
        transparent_background = asset_type in ("character", "prop")

    w, h = _svg_dimensions_for_type(asset_type)
    bg_rule = (
        "Keep the background 100% transparent (no full-canvas background rectangle)."
        if transparent_background
        else "Keep the full-bleed 16:9 background scene."
    )
    sys_msg = (
        "You are an expert SVG editor. Modify ONLY the requested details in the provided SVG while "
        "preserving the existing character/object composition, proportions, and layers. "
        f"Return ONLY the complete updated <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 {w} {h}\">...</svg>. "
        f"{bg_rule} Never include <script>, <foreignObject>, or event attributes."
    )
    user_msg = f"Existing SVG:\n{base_svg}\n\nEdit instruction:\n{instr}"
    svg_code, chosen_model = _call_svg_chat_completion(
        [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
        model_override=model_override,
        dotenv_path=dotenv_path,
        timeout=timeout,
    )
    return {
        "svg_code": svg_code,
        "model": chosen_model,
        "model_used": chosen_model,
        "width": w,
        "height": h,
        "view_box": f"0 0 {w} {h}",
    }


def _parse_svg_color(val: str | None) -> tuple[int, int, int, int] | None:
    if not val:
        return None
    s = val.strip()
    if not s or s.lower() == "none" or s.lower().startswith("url("):
        return None
    try:
        rgb = ImageColor.getrgb(s)
        if len(rgb) == 4:
            return rgb
        return (rgb[0], rgb[1], rgb[2], 255)
    except Exception:
        return None


def _parse_num(val: str | None, default: float = 0.0) -> float:
    if not val:
        return default
    m = re.search(r"-?\d+(?:\.\d+)?", str(val))
    return float(m.group(0)) if m else default


def _pillow_fallback_rasterize(svg_code: str, out_png: Path, width: int, height: int) -> None:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")
    try:
        root = ET.fromstring(svg_code)
    except ET.ParseError:
        img.save(out_png, format="PNG")
        return

    vb = root.attrib.get("viewBox") or root.attrib.get("viewbox") or ""
    vb_parts = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", vb)]
    if len(vb_parts) == 4 and vb_parts[2] > 0 and vb_parts[3] > 0:
        vx, vy, vw, vh = vb_parts
    else:
        vx, vy, vw, vh = 0.0, 0.0, float(width), float(height)

    sx = width / vw
    sy = height / vh

    def tx(x: float) -> float:
        return (x - vx) * sx

    def ty(y: float) -> float:
        return (y - vy) * sy

    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        fill = _parse_svg_color(elem.attrib.get("fill"))
        stroke = _parse_svg_color(elem.attrib.get("stroke"))
        sw = max(1, int(round(_parse_num(elem.attrib.get("stroke-width"), 1.0) * min(sx, sy)))) if stroke else 0

        if tag == "rect":
            x = tx(_parse_num(elem.attrib.get("x"), 0.0))
            y = ty(_parse_num(elem.attrib.get("y"), 0.0))
            w = _parse_num(elem.attrib.get("width"), 0.0) * sx
            h = _parse_num(elem.attrib.get("height"), 0.0) * sy
            if w > 0 and h > 0:
                draw.rectangle([x, y, x + w, y + h], fill=fill, outline=stroke, width=sw)
        elif tag == "circle":
            cx = tx(_parse_num(elem.attrib.get("cx"), 0.0))
            cy = ty(_parse_num(elem.attrib.get("cy"), 0.0))
            r = _parse_num(elem.attrib.get("r"), 0.0) * min(sx, sy)
            if r > 0:
                draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill, outline=stroke, width=sw)
        elif tag == "ellipse":
            cx = tx(_parse_num(elem.attrib.get("cx"), 0.0))
            cy = ty(_parse_num(elem.attrib.get("cy"), 0.0))
            rx = _parse_num(elem.attrib.get("rx"), 0.0) * sx
            ry = _parse_num(elem.attrib.get("ry"), 0.0) * sy
            if rx > 0 and ry > 0:
                draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=fill, outline=stroke, width=sw)
        elif tag == "polygon":
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", elem.attrib.get("points", ""))]
            pts = [(tx(nums[i]), ty(nums[i + 1])) for i in range(0, len(nums) - 1, 2)]
            if len(pts) >= 3:
                draw.polygon(pts, fill=fill, outline=stroke)
        elif tag == "line":
            x1 = tx(_parse_num(elem.attrib.get("x1"), 0.0))
            y1 = ty(_parse_num(elem.attrib.get("y1"), 0.0))
            x2 = tx(_parse_num(elem.attrib.get("x2"), 0.0))
            y2 = ty(_parse_num(elem.attrib.get("y2"), 0.0))
            draw.line([x1, y1, x2, y2], fill=stroke or fill or (255, 255, 255, 255), width=max(1, sw))

    img.save(out_png, format="PNG")


def rasterize_svg_to_png(
    svg_code: str,
    output_png_path: str | Path,
    width: int = 1024,
    height: int = 1024,
) -> dict[str, Any]:
    """Rasterize SVG to an RGBA PNG locally and save the companion .svg file alongside it."""
    clean_svg = sanitize_svg_code(svg_code)
    out_png = Path(output_png_path).resolve()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    out_svg = out_png.with_suffix(".svg")
    out_svg.write_text(clean_svg, encoding="utf-8")

    rasterizer = ""
    # 1. cairosvg
    try:
        import cairosvg  # type: ignore
        cairosvg.svg2png(
            bytestring=clean_svg.encode("utf-8"),
            write_to=str(out_png),
            output_width=int(width),
            output_height=int(height),
        )
        rasterizer = "cairosvg"
    except Exception:
        pass

    # 2. resvg_py
    if not rasterizer:
        try:
            import resvg_py  # type: ignore
            png_bytes = resvg_py.svg_to_bytes(svg_string=clean_svg, width=int(width), height=int(height))
            out_png.write_bytes(png_bytes)
            rasterizer = "resvg_py"
        except Exception:
            pass

    # 3. rsvg-convert CLI
    if not rasterizer:
        rsvg_bin = shutil.which("rsvg-convert")
        if rsvg_bin:
            try:
                subprocess.run(
                    [rsvg_bin, "-w", str(int(width)), "-h", str(int(height)), "-o", str(out_png), str(out_svg)],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )
                rasterizer = "rsvg-convert"
            except Exception:
                pass

    # 4. Pure-Python Pillow fallback
    if not rasterizer:
        _pillow_fallback_rasterize(clean_svg, out_png, int(width), int(height))
        rasterizer = "pillow_fallback"

    # Normalize to RGBA exact size
    with Image.open(out_png) as im:
        rgba = im.convert("RGBA")
        if rgba.size != (int(width), int(height)):
            rgba = rgba.resize((int(width), int(height)), Image.Resampling.LANCZOS)
        rgba.save(out_png, format="PNG")

    return {
        "png_path": str(out_png),
        "svg_path": str(out_svg),
        "width": int(width),
        "height": int(height),
        "has_transparency": detect_transparency(out_png),
        "rasterizer": rasterizer,
    }
