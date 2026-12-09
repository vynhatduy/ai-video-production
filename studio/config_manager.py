#!/usr/bin/env python3
"""Studio Config & .env Manager (v4.1.0).

Stdlib-only module for safely loading, masking, updating, and hot-reloading
environment configuration backed by the repository root ``.env`` file.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

REPO = Path(__file__).resolve().parent.parent
DEFAULT_ENV_PATH = REPO / ".env"

SETTINGS_GROUPS: list[dict[str, Any]] = [
    {
        "id": "unified_openai",
        "label": "OpenAI All-in-One (Single-Key Mode)",
        "fields": [
            {
                "key": "OPENAI_API_KEY",
                "label": "OpenAI API Key (All-in-One)",
                "secret": True,
                "type": "secret",
                "default": "",
                "placeholder": "sk-...",
            },
            {
                "key": "OPENAI_BASE_URL",
                "label": "OpenAI Base URL",
                "secret": False,
                "type": "url",
                "default": "https://api.openai.com/v1",
                "placeholder": "https://api.openai.com/v1",
            },
            {
                "key": "OPENAI_VIDEO_MODEL",
                "label": "OpenAI Video Model (Sora)",
                "secret": False,
                "type": "text",
                "default": "sora-2",
                "placeholder": "sora-2",
            },
            {
                "key": "OPENAI_IMAGE_MODEL",
                "label": "OpenAI Image Model (Asset Gen)",
                "secret": False,
                "type": "text",
                "default": "gpt-image-1",
                "placeholder": "gpt-image-1",
            },
            {
                "key": "OPENAI_SVG_MODEL",
                "label": "OpenAI SVG Model (Vector Drafts)",
                "secret": False,
                "type": "text",
                "default": "gpt-4o-mini",
                "placeholder": "gpt-4o-mini",
            },
        ],
    },
    {
        "id": "ai_brain",
        "label": "AI Brain & Vision QA",
        "fields": [
            {
                "key": "LLM_API_KEY",
                "label": "LLM API Key (Chat & Vision QA)",
                "secret": True,
                "type": "secret",
                "default": "",
                "placeholder": "sk-...",
            },
            {
                "key": "LLM_BASE_URL",
                "label": "LLM Base URL",
                "secret": False,
                "type": "url",
                "default": "https://api.openai.com/v1",
                "placeholder": "https://api.openai.com/v1",
            },
            {
                "key": "LLM_MODEL",
                "label": "LLM Model",
                "secret": False,
                "type": "text",
                "default": "gpt-4o-mini",
                "placeholder": "gpt-4o-mini",
            },
        ],
    },
    {
        "id": "cloud_video",
        "label": "Cloud Video Engines",
        "fields": [
            {
                "key": "KLING_API_KEY",
                "label": "Kling API Key",
                "secret": True,
                "type": "secret",
                "default": "",
                "placeholder": "kling-...",
            },
            {
                "key": "KLING_API_BASE_URL",
                "label": "Kling API Base URL",
                "secret": False,
                "type": "url",
                "default": "https://api.klingai.com",
                "placeholder": "https://api.klingai.com",
            },
            {
                "key": "WAN_API_KEY",
                "label": "Wan API Key",
                "secret": True,
                "type": "secret",
                "default": "",
                "placeholder": "wan-...",
            },
            {
                "key": "WAN_API_BASE_URL",
                "label": "Wan API Base URL",
                "secret": False,
                "type": "url",
                "default": "https://dashscope.aliyuncs.com/api/v1",
                "placeholder": "https://dashscope.aliyuncs.com/api/v1",
            },
        ],
    },
    {
        "id": "audio_lipsync",
        "label": "Audio, BGM & Lip-Sync",
        "fields": [
            {
                "key": "OPENAI_API_BASE_URL",
                "label": "OpenAI TTS Base URL",
                "secret": False,
                "type": "url",
                "default": "https://api.openai.com/v1",
                "placeholder": "https://api.openai.com/v1",
            },
            {
                "key": "ELEVENLABS_API_KEY",
                "label": "ElevenLabs SFX API Key",
                "secret": True,
                "type": "secret",
                "default": "",
                "placeholder": "el-...",
            },
            {
                "key": "ELEVENLABS_API_BASE_URL",
                "label": "ElevenLabs Base URL",
                "secret": False,
                "type": "url",
                "default": "https://api.elevenlabs.io/v1",
                "placeholder": "https://api.elevenlabs.io/v1",
            },
            {
                "key": "MUSIC_API_KEY",
                "label": "Music / BGM API Key",
                "secret": True,
                "type": "secret",
                "default": "",
                "placeholder": "suno-...",
            },
            {
                "key": "MUSIC_API_BASE_URL",
                "label": "Music / BGM Base URL",
                "secret": False,
                "type": "url",
                "default": "https://api.suno.ai/v1",
                "placeholder": "https://api.suno.ai/v1",
            },
            {
                "key": "LIPSYNC_API_KEY",
                "label": "Lip-Sync API Key (SyncLabs)",
                "secret": True,
                "type": "secret",
                "default": "",
                "placeholder": "sync-...",
            },
            {
                "key": "LIPSYNC_API_BASE_URL",
                "label": "Lip-Sync Base URL",
                "secret": False,
                "type": "url",
                "default": "https://api.synclabs.so/v2",
                "placeholder": "https://api.synclabs.so/v2",
            },
        ],
    },
    {
        "id": "local_render",
        "label": "Local ComfyUI & Render Defaults",
        "fields": [
            {
                "key": "COMFYUI_URL",
                "label": "ComfyUI URL",
                "secret": False,
                "type": "url",
                "default": "http://127.0.0.1:8188",
                "placeholder": "http://127.0.0.1:8188",
            },
            {
                "key": "DEFAULT_RENDER_ENGINE",
                "label": "Default Render Engine",
                "secret": False,
                "type": "select",
                "default": "local_comfyui",
                "options": ["local_comfyui", "cloud_openai", "cloud_kling", "cloud_wan"],
            },
            {
                "key": "DEFAULT_FALLBACK_ENGINE",
                "label": "Default Fallback Engine",
                "secret": False,
                "type": "select",
                "default": "none",
                "options": ["none", "cloud_openai", "cloud_wan", "cloud_kling"],
            },
            {
                "key": "DEFAULT_MAX_BUDGET_USD",
                "label": "Default Max Budget ($)",
                "secret": False,
                "type": "number",
                "default": "",
                "placeholder": "e.g. 2.50",
            },
            {
                "key": "ENABLE_UPSCALE",
                "label": "Enable Upscale by Default",
                "secret": False,
                "type": "boolean",
                "default": "false",
            },
            {
                "key": "ENABLE_INTERPOLATION",
                "label": "Enable RIFE Interpolation by Default",
                "secret": False,
                "type": "boolean",
                "default": "false",
            },
        ],
    },
    {
        "id": "studio_3d",
        "label": "2D-to-3D Reconstruction (GLB Studio)",
        "fields": [
            {
                "key": "DEFAULT_3D_PROVIDER",
                "label": "Default 3D Engine",
                "secret": False,
                "type": "select",
                "default": "local_relief",
                "options": ["local_relief", "comfyui_3d", "cloud_tripo", "cloud_meshy"],
            },
            {
                "key": "TRIPO_API_KEY",
                "label": "Tripo3D API Key",
                "secret": True,
                "type": "secret",
                "default": "",
                "placeholder": "tsk_...",
            },
            {
                "key": "MESHY_API_KEY",
                "label": "Meshy API Key",
                "secret": True,
                "type": "secret",
                "default": "",
                "placeholder": "msy_...",
            },
        ],
    },
]

_FIELD_BY_KEY: dict[str, dict[str, Any]] = {
    field["key"]: field
    for group in SETTINGS_GROUPS
    for field in group["fields"]
}


def mask_secret(value: str) -> str:
    """Return a masked representation of a secret string, never the full raw value."""
    val = str(value or "").strip()
    if not val:
        return ""
    if len(val) <= 4:
        return "••••"
    if len(val) <= 8:
        return f"{val[:2]}••••{val[-2:]}"
    return f"{val[:3]}••••{val[-4:]}"


def _strip_quotes(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def parse_dotenv(env_path: Path | None = None) -> dict[str, str]:
    """Parse key=value pairs from a .env file."""
    path = Path(env_path) if env_path is not None else DEFAULT_ENV_PATH
    result: dict[str, str] = {}
    if not path.is_file():
        return result
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        k = key.strip()
        if k:
            result[k] = _strip_quotes(val)
    return result


def load_dotenv_into_environ(env_path: Path | None = None, override: bool = False) -> dict[str, str]:
    """Load variables from .env into os.environ (without clobbering existing env by default)."""
    parsed = parse_dotenv(env_path)
    loaded: dict[str, str] = {}
    for key, val in parsed.items():
        if not val:
            continue
        if override or not os.environ.get(key, "").strip():
            os.environ[key] = val
            loaded[key] = val
    return loaded


def resolve_api_key(
    primary_env_var: str,
    fallback_vars: tuple[str, ...] = ("OPENAI_API_KEY",),
    dotenv: dict[str, str] | None = None,
) -> str:
    """Resolve an API key from primary_env_var, falling back to fallback_vars (e.g. OPENAI_API_KEY)."""
    src = dotenv or {}
    primary = (os.environ.get(primary_env_var, "") or src.get(primary_env_var, "")).strip()
    if primary:
        return primary
    for fb in fallback_vars:
        val = (os.environ.get(fb, "") or src.get(fb, "")).strip()
        if val:
            return val
    return ""


def _effective_values(env_path: Path | None = None) -> dict[str, str]:
    dotenv_vals = parse_dotenv(env_path)
    effective: dict[str, str] = {}
    for key, field in _FIELD_BY_KEY.items():
        env_val = os.environ.get(key, "").strip()
        file_val = dotenv_vals.get(key, "").strip()
        effective[key] = env_val or file_val or str(field.get("default", ""))
    return effective


def load_settings(env_path: Path | None = None) -> dict[str, Any]:
    """Return grouped settings metadata with masked secrets and configuration counts."""
    effective = _effective_values(env_path)
    groups_out: list[dict[str, Any]] = []
    configured_keys_count = 0
    total_keys_count = 0

    for group in SETTINGS_GROUPS:
        fields_out: list[dict[str, Any]] = []
        for field in group["fields"]:
            key = field["key"]
            raw_val = effective.get(key, "")
            entry = copy.deepcopy(field)
            if field.get("secret"):
                total_keys_count += 1
                is_set = bool(raw_val)
                if is_set:
                    configured_keys_count += 1
                entry["is_set"] = is_set
                entry["masked_value"] = mask_secret(raw_val) if is_set else ""
            else:
                entry["value"] = raw_val
            fields_out.append(entry)
        groups_out.append({
            "id": group["id"],
            "label": group["label"],
            "fields": fields_out,
        })

    return {
        "groups": groups_out,
        "configured_keys_count": configured_keys_count,
        "total_keys_count": total_keys_count,
        "unified_ready": bool(effective.get("OPENAI_API_KEY", "").strip()),
    }


def _format_env_value(value: str) -> str:
    if any(ch in value for ch in (" ", "#", '"', "'")):
        escaped = value.replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _write_dotenv_atomic(env_path: Path, updates: dict[str, str], clear_set: set[str]) -> None:
    env_path.parent.mkdir(parents=True, exist_ok=True)
    existing_lines: list[str] = []
    if env_path.is_file():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    handled: set[str] = set()
    new_lines: list[str] = []
    for raw_line in existing_lines:
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(raw_line)
            continue
        key, _ = stripped.split("=", 1)
        k = key.strip()
        if k in clear_set:
            handled.add(k)
            continue
        if k in updates:
            handled.add(k)
            new_lines.append(f"{k}={_format_env_value(updates[k])}")
        else:
            new_lines.append(raw_line)

    for k, v in updates.items():
        if k not in handled and k not in clear_set:
            new_lines.append(f"{k}={_format_env_value(v)}")

    content = "\n".join(new_lines) + ("\n" if new_lines else "")
    fd, tmp_name = tempfile.mkstemp(prefix=".env.tmp.", dir=str(env_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_name, env_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def save_settings(
    updates: dict[str, Any] | None,
    env_path: Path | None = None,
    clear_keys: list[str] | None = None,
) -> dict[str, Any]:
    """Validate and atomically persist settings to .env, hot-reloading os.environ."""
    path = Path(env_path) if env_path is not None else DEFAULT_ENV_PATH
    updates_dict = updates if isinstance(updates, dict) else {}
    clear_set = {str(k).strip() for k in (clear_keys or []) if str(k).strip() in _FIELD_BY_KEY}

    to_write: dict[str, str] = {}
    for key, raw_val in updates_dict.items():
        if key not in _FIELD_BY_KEY or key in clear_set:
            continue
        field = _FIELD_BY_KEY[key]
        val = "" if raw_val is None else str(raw_val).strip()

        if field.get("secret"):
            # Do not overwrite existing secret if blank or still masked.
            if not val or "••••" in val:
                continue
            to_write[key] = val
            os.environ[key] = val
        elif field.get("type") == "boolean":
            norm = "true" if val.lower() in ("1", "true", "yes", "on") else "false"
            to_write[key] = norm
            os.environ[key] = norm
        else:
            to_write[key] = val
            if val:
                os.environ[key] = val
            else:
                os.environ.pop(key, None)

    for key in clear_set:
        os.environ.pop(key, None)

    _write_dotenv_atomic(path, to_write, clear_set)
    return load_settings(env_path=path)


def _is_valid_http_url(url: str) -> bool:
    parsed = urlparse(url.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def test_connection(
    target: str,
    config: dict[str, Any] | None = None,
    env_path: Path | None = None,
) -> dict[str, Any]:
    """Check connectivity for ComfyUI or validate configuration for LLM / Cloud engines."""
    tgt = str(target or "").strip().lower()
    cfg = config if isinstance(config, dict) else {}
    effective = _effective_values(env_path)

    def _val(key: str) -> str:
        override = str(cfg.get(key, "") or "").strip()
        if override and "••••" not in override:
            return override
        return effective.get(key, "")

    if tgt == "comfyui":
        url = _val("COMFYUI_URL") or "http://127.0.0.1:8188"
        if not _is_valid_http_url(url):
            return {"ok": False, "target": tgt, "message": f"URL ComfyUI không hợp lệ: {url}"}
        endpoint = f"{url.rstrip('/')}/system_stats"
        try:
            with urllib.request.urlopen(endpoint, timeout=3) as resp:
                status = getattr(resp, "status", 200)
                body = resp.read().decode("utf-8", errors="replace")
                detail = ""
                try:
                    parsed = json.loads(body)
                    sys_info = parsed.get("system", {})
                    os_name = sys_info.get("os", "")
                    if os_name:
                        detail = f" (OS: {os_name})"
                except Exception:  # noqa: BLE001
                    pass
                return {
                    "ok": 200 <= status < 400,
                    "target": tgt,
                    "message": f"Kết nối ComfyUI thành công tại {url}{detail}",
                }
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            return {
                "ok": False,
                "target": tgt,
                "message": f"Không thể kết nối ComfyUI ({url}): {exc}",
            }

    if tgt == "openai":
        url = (_val("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        key = _val("OPENAI_API_KEY")
        if not _is_valid_http_url(url):
            return {"ok": False, "target": tgt, "message": f"OPENAI_BASE_URL không hợp lệ: {url}"}
        if not key:
            return {"ok": False, "target": tgt, "message": "Chưa cấu hình OPENAI_API_KEY."}
        endpoint = f"{url}/models"
        req = urllib.request.Request(
            endpoint,
            headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                status = getattr(resp, "status", 200)
                if 200 <= status < 300:
                    return {
                        "ok": True,
                        "target": tgt,
                        "message": f"Kết nối OpenAI API thành công ({url}) — sẵn sàng cho Chat, Vision QA, Sora & TTS.",
                    }
                return {
                    "ok": False,
                    "target": tgt,
                    "message": f"OpenAI API trả về HTTP {status}.",
                }
        except urllib.error.HTTPError as exc:
            return {
                "ok": False,
                "target": tgt,
                "message": f"OpenAI API lỗi HTTP {exc.code}: Kiểm tra lại OPENAI_API_KEY.",
            }
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            return {
                "ok": False,
                "target": tgt,
                "message": f"Không thể kết nối OpenAI API ({url}): {exc}",
            }

    if tgt == "llm":
        url = _val("LLM_BASE_URL") or _val("OPENAI_BASE_URL")
        key = _val("LLM_API_KEY") or _val("OPENAI_API_KEY")
        if not _is_valid_http_url(url):
            return {"ok": False, "target": tgt, "message": f"LLM_BASE_URL không hợp lệ: {url}"}
        if not key:
            return {"ok": False, "target": tgt, "message": "Chưa cấu hình LLM_API_KEY hoặc OPENAI_API_KEY."}
        return {"ok": True, "target": tgt, "message": f"Cấu hình LLM hợp lệ ({url})."}

    if tgt in ("cloud", "kling", "wan"):
        checks = []
        if tgt in ("cloud", "kling"):
            k_url = _val("KLING_API_BASE_URL")
            k_key = _val("KLING_API_KEY")
            if _is_valid_http_url(k_url) and k_key:
                checks.append("Kling")
        if tgt in ("cloud", "wan"):
            w_url = _val("WAN_API_BASE_URL")
            w_key = _val("WAN_API_KEY")
            if _is_valid_http_url(w_url) and w_key:
                checks.append("Wan")
        if checks:
            return {"ok": True, "target": tgt, "message": f"Cấu hình Cloud hợp lệ: {', '.join(checks)}."}
        return {"ok": False, "target": tgt, "message": "Chưa cấu hình API Key hoặc URL hợp lệ cho Cloud Engine."}

    return {"ok": False, "target": tgt, "message": f"Target kiểm tra không được hỗ trợ: {target}"}


_IMAGE_INCLUDE_KW = (
    "gpt-image", "dall-e", "flux", "sdxl", "stable-diffusion",
    "imagen", "ideogram", "recraft", "image",
)
_IMAGE_EXCLUDE_KW = ("embedding", "tts", "whisper")
_VIDEO_INCLUDE_KW = (
    "sora", "kling", "wan", "veo", "runway", "luma", "hailuo", "minimax", "video",
)
_SVG_CHAT_INCLUDE_KW = (
    "gpt-4", "gpt-5", "o1", "o3", "o4", "claude", "gemini",
    "deepseek", "qwen", "llama", "mistral", "sonnet", "opus", "haiku", "flash", "pro",
)
_SVG_CHAT_EXCLUDE_KW = (
    "embedding", "tts", "whisper", "dall-e", "gpt-image",
    "sora", "moderation", "realtime", "audio",
)


def _categorize_models(model_ids: list[str]) -> dict[str, list[str]]:
    image_models: list[str] = []
    svg_chat_models: list[str] = []
    video_models: list[str] = []
    for mid in model_ids:
        low = mid.lower()
        if any(k in low for k in _IMAGE_INCLUDE_KW) and not any(k in low for k in _IMAGE_EXCLUDE_KW):
            image_models.append(mid)
        if any(k in low for k in _VIDEO_INCLUDE_KW):
            video_models.append(mid)
        if any(k in low for k in _SVG_CHAT_INCLUDE_KW) and not any(k in low for k in _SVG_CHAT_EXCLUDE_KW):
            svg_chat_models.append(mid)
    return {
        "image": image_models,
        "svg_chat": svg_chat_models,
        "video": video_models,
    }


def fetch_available_models(
    provider: str = "openai",
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int = 8,
) -> dict[str, Any]:
    """Fetch available models from GET {base_url}/models and categorize them by task."""
    prov = str(provider or "openai").strip().lower()
    if prov not in ("openai", "llm"):
        return {
            "ok": False,
            "error_code": "invalid_provider",
            "message": f"Provider không hợp lệ: {provider}",
            "all_models": [],
            "categorized": {"image": [], "svg_chat": [], "video": []},
        }

    raw_key = str(api_key or "").strip()
    if not raw_key or "••••" in raw_key:
        raw_key = ""

    if prov == "openai":
        resolved_key = raw_key or resolve_api_key("OPENAI_API_KEY")
        resolved_url = (
            str(base_url or "").strip()
            or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
            or "https://api.openai.com/v1"
        )
    else:
        resolved_key = raw_key or resolve_api_key("LLM_API_KEY", fallback_vars=("OPENAI_API_KEY",))
        resolved_url = (
            str(base_url or "").strip()
            or os.environ.get("LLM_BASE_URL", "").strip()
            or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
            or "https://api.openai.com/v1"
        )

    resolved_url = resolved_url.rstrip("/")
    if not resolved_key:
        return {
            "ok": False,
            "error_code": "missing_key",
            "message": "Chưa cấu hình API Key.",
            "all_models": [],
            "categorized": {"image": [], "svg_chat": [], "video": []},
        }

    if not _is_valid_http_url(resolved_url):
        return {
            "ok": False,
            "error_code": "invalid_url",
            "message": f"Base URL không hợp lệ: {resolved_url}",
            "all_models": [],
            "categorized": {"image": [], "svg_chat": [], "video": []},
        }

    endpoint = f"{resolved_url}/models"
    try:
        resp = requests.get(
            endpoint,
            headers={"Authorization": f"Bearer {resolved_key}", "Accept": "application/json"},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        return {
            "ok": False,
            "error_code": "connection_error",
            "message": f"Không thể kết nối tới {endpoint}: {exc}",
            "all_models": [],
            "categorized": {"image": [], "svg_chat": [], "video": []},
        }

    status = getattr(resp, "status_code", 200)
    if status in (401, 403):
        return {
            "ok": False,
            "error_code": "unauthorized",
            "message": f"API Key không hợp lệ hoặc không có quyền truy cập (HTTP {status}).",
            "all_models": [],
            "categorized": {"image": [], "svg_chat": [], "video": []},
        }
    if status >= 400:
        detail = str(getattr(resp, "text", "") or "")[:200]
        return {
            "ok": False,
            "error_code": "http_error",
            "message": f"Endpoint trả về lỗi HTTP {status}: {detail}".strip(),
            "all_models": [],
            "categorized": {"image": [], "svg_chat": [], "video": []},
        }

    try:
        payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "invalid_json",
            "message": f"Phản hồi /models không phải JSON hợp lệ: {exc}",
            "all_models": [],
            "categorized": {"image": [], "svg_chat": [], "video": []},
        }

    raw_items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(raw_items, list) and isinstance(payload, dict):
        raw_items = payload.get("models")
    if not isinstance(raw_items, list):
        raw_items = []

    seen: set[str] = set()
    for item in raw_items:
        if isinstance(item, dict):
            mid = str(item.get("id") or "").strip()
        elif isinstance(item, str):
            mid = item.strip()
        else:
            mid = ""
        if mid:
            seen.add(mid)

    all_models = sorted(seen)
    categorized = _categorize_models(all_models)
    return {
        "ok": True,
        "provider": prov,
        "base_url": resolved_url,
        "total": len(all_models),
        "all_models": all_models,
        "categorized": categorized,
        "selected": {
            "OPENAI_IMAGE_MODEL": os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-1").strip() or "gpt-image-1",
            "OPENAI_SVG_MODEL": os.environ.get("OPENAI_SVG_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
            "OPENAI_VIDEO_MODEL": os.environ.get("OPENAI_VIDEO_MODEL", "sora-2").strip() or "sora-2",
            "LLM_MODEL": os.environ.get("LLM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
        },
    }
