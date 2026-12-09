#!/usr/bin/env python3
"""AI Chat Agent for Studio (v2.1.0).

Supports OpenAI-compatible LLM REST API calls (via ``requests``) to translate
arbitrary natural-language editing requests into Domain Patch Operations
compatible with ``pipeline/patch_engine.py``, with automatic fallback to the
deterministic rule-based parser when no ``LLM_API_KEY`` is configured or when the
LLM request fails.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

REPO = Path(__file__).resolve().parent.parent
NATURAL_PARSER_PATH = REPO / "prompt-library" / "natural_parser.py"
DEFAULT_ENV_PATH = REPO / ".env"
DEFAULT_LLM_BASE_URL = "https://api.openai.com/v1"
DEFAULT_LLM_MODEL = "gpt-4o-mini"

PATCH_OPS_SYSTEM_PROMPT = """You are an AI Video Production Patch Agent.
Convert the user's natural-language editing request (Vietnamese or English) into a JSON array of Domain Patch Operations.

CRITICAL OUTPUT RULES:
- Return ONLY a valid JSON array (e.g. [{"op": "..."}]). Do not include markdown fences or explanatory prose.
- If the request is not an editing command or cannot be mapped, return [].
- Use exact shot_id, motion_id, object_id, and audio_id values from the provided Sequence State context when available.

JSON Schema of supported Domain Patch Operations:
1. update_event_duration:
   {"op": "update_event_duration", "shot_id": "<string>", "motion_id": "<string>", "delta_sec": <number>}
   OR {"op": "update_event_duration", "shot_id": "<string>", "motion_id": "<string>", "new_duration_sec": <number>}
2. update_pose_target:
   {"op": "update_pose_target", "shot_id": "<string>", "pose_id": "end" | "<string>", "yaw": <number, optional>, "position": {"x": <number>, "y": <number>, "z": <number>} (optional)}
3. update_prop_kinematics:
   {"op": "update_prop_kinematics", "shot_id": "<string>", "object_id": "<string>", "final_angle_deg": <number, optional>, "initial_angle_deg": <number, optional>, "position": {"x": <number>, "y": <number>, "z": <number>} (optional)}
4. apply_theme:
   {"op": "apply_theme", "theme": "commercial-product" | "cinematic-atmospheric" | "dynamic-action" | "indoor-lifestyle", "shot_ids": ["<string>", ...] (optional)}
5. add_audio_cue:
   {"op": "add_audio_cue", "cue": {"audio_id": "<string>", "track_type": "foley" | "sfx" | "tts" | "bgm", "start_sec": <number>, "end_sec": <number>}}
6. move_audio_cue:
   {"op": "move_audio_cue", "audio_id": "<string>", "start_sec": <number>, "end_sec": <number>}
7. remove_audio_cue:
   {"op": "remove_audio_cue", "audio_id": "<string>"}
"""

_THEME_NAMES = (
    "commercial-product",
    "cinematic-atmospheric",
    "dynamic-action",
    "indoor-lifestyle",
)

_ACTION_ALIASES: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("dung day", "dung len", "sit_to_stand", "stand up", "stand"), ("sit_to_stand", "stand")),
    (("buoc di", "di bo", "di toi", "walk_segment", "walk"), ("walk_segment", "walk")),
    (("voi tay", "cam", "nhac", "reach_and_grasp", "reach", "grasp"), ("reach_and_grasp", "reach", "grasp")),
    (("mo cua", "open_door", "door"), ("open_door", "door")),
]

_PROP_ALIASES: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("coc", "ly", "ca phe", "coffee", "cup"), ("PROP_COFFEE_CUP_01", "CUP", "COFFEE")),
    (("tay nam", "handle"), ("PROP_DOOR_HANDLE_01", "HANDLE")),
    (("cua", "door"), ("PROP_DOOR_01", "DOOR")),
]


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _fold(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.lower()


def _shots_from_state(state_dict: dict | None) -> list[dict]:
    if not isinstance(state_dict, dict):
        return []
    return state_dict.get("tracks", {}).get("shots", []) or []


def _resolve_shot_by_mention(folded: str, shots: list[dict]) -> dict | None:
    m_id = re.search(r"\b(scene_\d+_shot_\d+)\b", folded)
    if m_id:
        target = m_id.group(1).upper()
        for s in shots:
            if s.get("shot_id", "").upper() == target:
                return s
    m_num = re.search(r"\bshot\s*#?\s*(\d+)\b", folded)
    if m_num:
        idx = int(m_num.group(1)) - 1
        if 0 <= idx < len(shots):
            return shots[idx]
    return None


def _resolve_shot_and_event(folded: str, state_dict: dict | None) -> tuple[str, str]:
    shots = _shots_from_state(state_dict)
    explicit_shot = _resolve_shot_by_mention(folded, shots)
    search_shots = [explicit_shot] if explicit_shot else shots

    for triggers, keywords in _ACTION_ALIASES:
        if any(t in folded for t in triggers):
            for shot in search_shots:
                for ev in shot.get("blueprint", {}).get("motion_timeline", []):
                    hay = f"{ev.get('action_name', '')} {ev.get('action_phase', '')} {ev.get('motion_id', '')}".lower()
                    if any(kw in hay for kw in keywords):
                        return shot["shot_id"], ev["motion_id"]

    if explicit_shot:
        events = explicit_shot.get("blueprint", {}).get("motion_timeline", [])
        if events:
            return explicit_shot["shot_id"], events[0]["motion_id"]
        return explicit_shot["shot_id"], "MOT_001"

    if shots:
        events = shots[0].get("blueprint", {}).get("motion_timeline", [])
        if events:
            return shots[0]["shot_id"], events[0]["motion_id"]
        return shots[0]["shot_id"], "MOT_001"

    return "SHOT_001", "MOT_001"


def _resolve_prop(folded: str, state_dict: dict | None) -> tuple[str, str]:
    shots = _shots_from_state(state_dict)
    explicit_shot = _resolve_shot_by_mention(folded, shots)
    search_shots = [explicit_shot] if explicit_shot else shots

    m_prop = re.search(r"\b(prop_[a-z0-9_]+)\b", folded)
    if m_prop:
        obj_id = m_prop.group(1).upper()
        for shot in search_shots:
            for p in shot.get("blueprint", {}).get("metadata", {}).get("environment_state", {}).get("props", []):
                if p.get("object_id", "").upper() == obj_id:
                    return shot["shot_id"], p["object_id"]
        shot_id = search_shots[0]["shot_id"] if search_shots else "SHOT_001"
        return shot_id, obj_id

    for triggers, candidates in _PROP_ALIASES:
        if any(re.search(rf"\b{re.escape(t)}\b", folded) for t in triggers):
            for shot in search_shots:
                props = shot.get("blueprint", {}).get("metadata", {}).get("environment_state", {}).get("props", [])
                for p in props:
                    pid = p.get("object_id", "").upper()
                    if any(c in pid for c in candidates):
                        return shot["shot_id"], p["object_id"]
            shot_id = search_shots[0]["shot_id"] if search_shots else "SHOT_001"
            return shot_id, candidates[0]

    for shot in search_shots:
        props = shot.get("blueprint", {}).get("metadata", {}).get("environment_state", {}).get("props", [])
        if props:
            return shot["shot_id"], props[0]["object_id"]
    return (search_shots[0]["shot_id"] if search_shots else "SHOT_001"), "PROP_COFFEE_CUP_01"


def _detect_theme(folded: str) -> str | None:
    for name in _THEME_NAMES:
        if name in folded:
            return name
    np = _load("natural_parser", NATURAL_PARSER_PATH)
    for theme, keywords in np._THEME_RULES:
        for kw in keywords:
            if kw in folded:
                return theme
    return None


def _parse_dotenv(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        values[key] = val
    return values


def load_llm_config(env_path: Path | None = None) -> dict[str, str]:
    """Load LLM_API_KEY (fallback OPENAI_API_KEY), LLM_BASE_URL (fallback OPENAI_BASE_URL), and LLM_MODEL."""
    dotenv = _parse_dotenv(env_path or DEFAULT_ENV_PATH)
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
    ).strip()
    model = (
        os.environ.get("LLM_MODEL")
        or dotenv.get("LLM_MODEL")
        or DEFAULT_LLM_MODEL
    ).strip()
    return {"api_key": api_key, "base_url": base_url, "model": model}


def _summarize_state_for_llm(state_dict: dict | None) -> str:
    if not isinstance(state_dict, dict):
        return "{}"
    summary: dict = {
        "sequence_id": state_dict.get("sequence_id"),
        "active_theme": state_dict.get("active_theme"),
        "total_duration_sec": state_dict.get("total_duration_sec"),
        "shots": [],
        "audio_timeline": [
            {
                "audio_id": c.get("audio_id"),
                "track_type": c.get("track_type"),
                "start_sec": c.get("start_sec"),
                "end_sec": c.get("end_sec"),
            }
            for c in state_dict.get("tracks", {}).get("audio_timeline", [])
        ],
    }
    for shot in _shots_from_state(state_dict):
        bp = shot.get("blueprint", {})
        summary["shots"].append(
            {
                "shot_id": shot.get("shot_id"),
                "duration_sec": bp.get("metadata", {}).get("duration_sec"),
                "motions": [
                    {
                        "motion_id": ev.get("motion_id"),
                        "action_name": ev.get("action_name"),
                        "action_phase": ev.get("action_phase"),
                        "start_time_sec": ev.get("start_time_sec"),
                        "end_time_sec": ev.get("end_time_sec"),
                    }
                    for ev in bp.get("motion_timeline", [])
                ],
                "props": [
                    {
                        "object_id": p.get("object_id"),
                        "initial_angle_deg": p.get("initial_angle_deg"),
                        "final_angle_deg": p.get("final_angle_deg"),
                    }
                    for p in bp.get("metadata", {})
                    .get("environment_state", {})
                    .get("props", [])
                ],
            }
        )
    return json.dumps(summary, ensure_ascii=False)


def _extract_json_ops(raw_text: str) -> list[dict]:
    text = (raw_text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    parsed = json.loads(text)
    if isinstance(parsed, dict) and isinstance(parsed.get("ops"), list):
        parsed = parsed["ops"]
    if not isinstance(parsed, list):
        raise ValueError("LLM response JSON must be a list of patch operations")
    for item in parsed:
        if not isinstance(item, dict) or not isinstance(item.get("op"), str):
            raise ValueError(f"Invalid patch operation item from LLM: {item!r}")
    return parsed


def call_llm_for_patches(
    message: str,
    state_dict: dict | None = None,
    *,
    config: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> list[dict]:
    """Call an OpenAI-compatible /chat/completions endpoint to generate patch ops."""
    if requests is None:
        raise RuntimeError("requests package is required for LLM API calls")
    cfg = config or load_llm_config()
    api_key = cfg.get("api_key", "")
    if not api_key:
        raise ValueError("LLM_API_KEY is not configured")

    base_url = (cfg.get("base_url") or DEFAULT_LLM_BASE_URL).rstrip("/")
    model = cfg.get("model") or DEFAULT_LLM_MODEL
    endpoint = f"{base_url}/chat/completions"

    state_ctx = _summarize_state_for_llm(state_dict)
    user_prompt = (
        f"Current Sequence State:\n{state_ctx}\n\n"
        f"User Edit Request:\n{message.strip()}"
    )

    resp = requests.post(
        endpoint,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "temperature": 0.0,
            "messages": [
                {"role": "system", "content": PATCH_OPS_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    return _extract_json_ops(content)


def _rule_based_parse(message: str, state_dict: dict | None = None) -> dict:
    """Deterministic rule-based fallback parser for Domain Patch Operations."""
    folded = _fold(message.strip())
    ops: list[dict] = []
    notes: list[str] = []

    # 1. Theme change
    if any(w in folded for w in ("theme", "phong cach", "style", "doi sang", "chuyen sang")):
        theme = _detect_theme(folded)
        if theme:
            ops.append({"op": "apply_theme", "theme": theme})
            notes.append(f"Áp dụng theme '{theme}'")

    # 2. Audio cue removal / addition
    m_rem_aud = re.search(r"(?:xoa|bo|remove|delete)\s+(?:audio|am thanh|cue)\s+([a-z0-9_]+)", folded)
    if m_rem_aud:
        aud_id = m_rem_aud.group(1).upper()
        ops.append({"op": "remove_audio_cue", "audio_id": aud_id})
        notes.append(f"Xóa audio cue '{aud_id}'")

    # 3. Duration adjustment (shorten / extend / set)
    m_dur = re.search(r"(\d+(?:\.\d+)?)\s*(?:s|sec|giay)\b", folded)
    is_shorten = any(w in folded for w in ("rut ngan", "giam", "bot", "shorten", "reduce", "decrease", "trim"))
    is_extend = any(w in folded for w in ("keo dai", "tang", "them", "extend", "lengthen", "increase"))
    is_set_dur = any(w in folded for w in ("dat thoi luong", "set duration", "thanh")) and "thoi luong" in folded or "duration" in folded
    if m_dur and (is_shorten or is_extend or is_set_dur):
        val = float(m_dur.group(1))
        shot_id, motion_id = _resolve_shot_and_event(folded, state_dict)
        if is_shorten:
            ops.append({
                "op": "update_event_duration",
                "shot_id": shot_id,
                "motion_id": motion_id,
                "delta_sec": round(-abs(val), 4),
            })
            notes.append(f"Rút ngắn {motion_id} ({shot_id}) đi {val}s")
        elif is_extend:
            ops.append({
                "op": "update_event_duration",
                "shot_id": shot_id,
                "motion_id": motion_id,
                "delta_sec": round(abs(val), 4),
            })
            notes.append(f"Kéo dài {motion_id} ({shot_id}) thêm {val}s")
        else:
            ops.append({
                "op": "update_event_duration",
                "shot_id": shot_id,
                "motion_id": motion_id,
                "new_duration_sec": round(abs(val), 4),
            })
            notes.append(f"Đặt thời lượng {motion_id} ({shot_id}) thành {val}s")

    # 4. Character yaw / position vs Prop kinematics
    m_deg = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:do|deg|°)", folded)
    is_char_pose = any(w in folded for w in ("nhan vat", "character", "xoay mat", "huong mat", "yaw"))
    if m_deg and is_char_pose:
        deg = float(m_deg.group(1))
        shots = _shots_from_state(state_dict)
        shot = _resolve_shot_by_mention(folded, shots) or (shots[0] if shots else None)
        shot_id = shot["shot_id"] if shot else "SHOT_001"
        ops.append({
            "op": "update_pose_target",
            "shot_id": shot_id,
            "pose_id": "end",
            "yaw": deg,
        })
        notes.append(f"Xoay nhân vật ({shot_id}) góc {deg}°")
    elif m_deg and any(w in folded for w in ("goc", "quay", "xoay", "mo", "angle", "rotate", "open", "coc", "ly", "cua", "cup", "door", "prop")):
        deg = float(m_deg.group(1))
        shot_id, obj_id = _resolve_prop(folded, state_dict)
        ops.append({
            "op": "update_prop_kinematics",
            "shot_id": shot_id,
            "object_id": obj_id,
            "final_angle_deg": deg,
        })
        notes.append(f"Cập nhật góc {obj_id} ({shot_id}) thành {deg}°")

    if not ops:
        return {
            "matched": False,
            "ops": [],
            "explanation": "Chưa nhận diện được thao tác chỉnh sửa. Hãy thử: 'Đổi sang theme quảng cáo', 'Rút ngắn hành động đứng dậy đi 0.2s', hoặc 'Đổi góc quay cốc 45 độ'.",
            "provider": "rule_based",
        }

    return {
        "matched": True,
        "ops": ops,
        "explanation": "; ".join(notes),
        "provider": "rule_based",
    }


def parse_chat_to_patches(
    message: str,
    state_dict: dict | None = None,
    *,
    env_path: Path | None = None,
) -> dict:
    """Parse a natural language edit request into Domain Patch Operations.

    Uses an OpenAI-compatible LLM when ``LLM_API_KEY`` is configured (via
    environment variable or ``.env``), falling back to the deterministic
    rule-based parser if no key is set or if the LLM call fails.
    """
    if not message or not message.strip():
        return {"matched": False, "ops": [], "explanation": "Yêu cầu trống."}

    cfg = load_llm_config(env_path=env_path)
    if cfg["api_key"]:
        try:
            ops = call_llm_for_patches(message, state_dict, config=cfg)
            if ops:
                return {
                    "matched": True,
                    "ops": ops,
                    "explanation": f"LLM ({cfg['model']}) sinh {len(ops)} patch operation(s)",
                    "provider": "llm",
                }
            return {
                "matched": False,
                "ops": [],
                "explanation": "LLM không tìm thấy thao tác chỉnh sửa phù hợp.",
                "provider": "llm",
            }
        except Exception as exc:  # noqa: BLE001
            fallback = _rule_based_parse(message, state_dict)
            fallback["fallback_reason"] = str(exc)
            return fallback

    return _rule_based_parse(message, state_dict)
