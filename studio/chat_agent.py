#!/usr/bin/env python3
"""Rule-based AI Chat Agent for Studio (v2.0.0).

Maps natural-language editing requests (Vietnamese with/without diacritics and
English) into structured Domain Patch Operations compatible with
``pipeline/patch_engine.py``.
"""
from __future__ import annotations

import importlib.util
import re
import sys
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NATURAL_PARSER_PATH = REPO / "prompt-library" / "natural_parser.py"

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


def parse_chat_to_patches(message: str, state_dict: dict | None = None) -> dict:
    """Parse a natural language edit request into Domain Patch Operations."""
    if not message or not message.strip():
        return {"matched": False, "ops": [], "explanation": "Yêu cầu trống."}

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
        }

    return {
        "matched": True,
        "ops": ops,
        "explanation": "; ".join(notes),
    }
