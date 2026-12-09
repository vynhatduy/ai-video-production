#!/usr/bin/env python3
"""LLM-powered & rule-based NLP parser for converting natural language prompts
into structured scene metadata (theme, ordered motion templates, character & props).

Supports Unified OpenAI API Key (``OPENAI_API_KEY`` / ``LLM_API_KEY``) with
automatic fallback to rule-based Vietnamese/English keyword matching.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import unicodedata
from pathlib import Path

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

REPO = Path(__file__).resolve().parent.parent
DEFAULT_THEME = "indoor-lifestyle"
DEFAULT_CHARACTER_ID = "CHAR_PROTAGONIST_01"
DEFAULT_ENVIRONMENT_ID = "ENV_OFFICE_HALLWAY_01"
DEFAULT_WALK_DISTANCE_M = 2.9
VALID_THEMES = {
    "indoor-lifestyle",
    "cinematic-atmospheric",
    "commercial-product",
    "dynamic-action",
}
VALID_TEMPLATES = {
    "sit_to_stand",
    "walk_segment",
    "reach_and_grasp",
    "stand_to_sit",
    "turn_and_look",
    "open_door",
    "carry_and_place",
    "dialogue_exchange",
}

_SYSTEM_PROMPT = """You are an AI Film Director & Motion Script Compiler.
Convert the user's natural language scene description (Vietnamese or English) into a strict JSON object.
Valid themes: "indoor-lifestyle", "cinematic-atmospheric", "commercial-product", "dynamic-action".
Valid motion templates (ONLY use these exact names):
1. "sit_to_stand": stand up from a chair. params: {"chair_id": "PROP_CHAIR_01", "duration_sec": 1.2}
2. "walk_segment": walk forward. params: {"distance_m": 2.9, "target_label": "PROP_TARGET_01"}
3. "reach_and_grasp": reach and pick up an object. params: {"target_object_id": "PROP_COFFEE_CUP_01"}
4. "stand_to_sit": sit down onto a chair. params: {"chair_id": "PROP_CHAIR_01", "duration_sec": 1.2}
5. "turn_and_look": turn body/head to look at a target. params: {"target_yaw_deg": 45.0, "gaze_target": "PROP_DOOR_01", "duration_sec": 0.9}
6. "open_door": approach and open a door. params: {"door_id": "PROP_DOOR_01", "open_angle_deg": 85.0, "duration_sec": 2.0}
7. "carry_and_place": place a held object down onto a surface. params: {"target_object_id": "PROP_COFFEE_CUP_01", "duration_sec": 1.4}
8. "dialogue_exchange": stand or sit while speaking/conversing with gestures. params: {"posture": "standing", "gaze_target": "CHAR_LISTENER_01", "duration_sec": 2.4}

Return ONLY valid JSON matching:
{
  "theme": "<valid theme>",
  "character_id": "CHAR_PROTAGONIST_01",
  "environment_id": "ENV_OFFICE_HALLWAY_01",
  "actions": [
    {"template": "<valid template>", "params": {...}, "dialogue_text": null}
  ]
}
If the prompt includes spoken dialogue, put the exact spoken line in "dialogue_text" on the corresponding "dialogue_exchange" action."""

# Ordered by specificity so explicit theme phrases win cleanly.
_THEME_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "cinematic-atmospheric",
        (
            "cinematic",
            "dien anh",
            "atmospheric",
            "golden hour",
            "hoang hon",
            "moody",
            "volumetric",
            "film",
            "phim",
        ),
    ),
    (
        "commercial-product",
        (
            "commercial",
            "quang cao",
            "product",
            "san pham",
            "showcase",
            "studio",
            "thuong mai",
            "luxury",
        ),
    ),
    (
        "dynamic-action",
        (
            "dynamic",
            "nang dong",
            "action",
            "hanh dong",
            "kinetic",
            "the thao",
            "sport",
            "fast-paced",
        ),
    ),
    (
        "indoor-lifestyle",
        (
            "indoor",
            "lifestyle",
            "trong nha",
            "doi thuong",
            "am cung",
            "cozy",
            "van phong",
            "office",
        ),
    ),
]

# Action patterns matched against accent-folded lowercase text.
# Each entry: (template_name, tuple_of_regex_patterns)
_ACTION_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    (
        "sit_to_stand",
        (
            r"\bdung\s+day\b",
            r"\bdung\s+len\b",
            r"\bngoi\s+day\b",
            r"\broi\s+ghe\b",
            r"\bsit[\s_-]+to[\s_-]+stand\b",
            r"\bstand\s+up\b",
            r"\bget\s+up\b",
            r"\brise\s+from\b",
        ),
    ),
    (
        "walk_segment",
        (
            r"\bdi\s+bo\b",
            r"\bdi\s+toi\b",
            r"\bdi\s+den\b",
            r"\bdi\s+lai\b",
            r"\btien\s+toi\b",
            r"\btien\s+den\b",
            r"\bbuoc\s+toi\b",
            r"\bbuoc\s+den\b",
            r"\bbuoc\s+nhanh\b",
            r"\bwalk(?:ing)?\b",
            r"\bapproach(?:ing)?\b",
            r"\bstep\s+(?:toward|forward)\b",
            r"\bmove\s+toward\b",
            r"\bhead\s+to\b",
        ),
    ),
    (
        "stand_to_sit",
        (
            r"\bngoi\s+xuong\b",
            r"\bngoi\s+vao\s+ghe\b",
            r"\bsit\s+down\b",
            r"\bstand[\s_-]+to[\s_-]+sit\b",
            r"\btake\s+a\s+seat\b",
        ),
    ),
    (
        "open_door",
        (
            r"\bmo\s+cua\b",
            r"\bopen\s+(?:the\s+)?door\b",
            r"\bopen[\s_-]+door\b",
        ),
    ),
    (
        "carry_and_place",
        (
            r"\bdat\b.{0,24}\bxuong\b",
            r"\bdat\s+xuong\b",
            r"\bde\s+xuong\b",
            r"\bput\s+down\b",
            r"\bput\b.{0,20}\bdown\b",
            r"\bplace\b",
            r"\bset\s+down\b",
            r"\bcarry[\s_-]+and[\s_-]+place\b",
        ),
    ),
    (
        "turn_and_look",
        (
            r"\bquay\s+lai\b",
            r"\bxoay\s+nguoi\b",
            r"\bnhin\b",
            r"\bturn\b",
            r"\blook\s+at\b",
            r"\bturn[\s_-]+and[\s_-]+look\b",
        ),
    ),
    (
        "dialogue_exchange",
        (
            r"\bnoi\b",
            r"\btro\s+chuyen\b",
            r"\bhoi\s+thoai\b",
            r"\bsay\b",
            r"\bspeak\b",
            r"\btalk\b",
            r"\bdialogue[\s_-]+exchange\b",
        ),
    ),
    (
        "reach_and_grasp",
        (
            r"\bcam\s+lay\b",
            r"\bcam\b",
            r"\bcham\s+vao\b",
            r"\bcham\b",
            r"\bnam\s+lay\b",
            r"\bvoi\s+tay\b",
            r"\bnhac\s+len\b",
            r"\bnhat\b",
            r"\blay\b",
            r"\breach\b",
            r"\bgrasp\b",
            r"\bgrab\b",
            r"\bpick\s+up\b",
            r"\btouch\b",
            r"\bhold\b",
        ),
    ),
]

# Prop keyword rules matched against accent-folded lowercase text.
_PROP_RULES: list[tuple[str, str, tuple[str, ...]]] = [
    ("PROP_CHAIR_01", "chair", (r"\bghe\b", r"\bchair\b", r"\bsofa\b", r"\barmchair\b")),
    ("PROP_TABLE_01", "surface", (r"\bban\b", r"\btable\b", r"\bdesk\b", r"\bquay\b")),
    (
        "PROP_COFFEE_CUP_01",
        "grasp_target",
        (r"\bcoc\b", r"\bly\b", r"\btach\b", r"\bcup\b", r"\bmug\b", r"\bcoffee\b", r"\bca\s+phe\b"),
    ),
    ("PROP_DOOR_01", "door", (r"\bcua\b", r"\bdoor\b", r"\btay\s+nam\b", r"\bhandle\b")),
    (
        "PROP_PRODUCT_01",
        "grasp_target",
        (r"\bsan\s+pham\b", r"\bproduct\b", r"\bchai\b", r"\bbottle\b", r"\bhop\b", r"\bbox\b"),
    ),
    ("PROP_LETTER_01", "grasp_target", (r"\bthu\b", r"\bletter\b")),
    ("PROP_BOOK_01", "grasp_target", (r"\bsach\b", r"\bbook\b")),
]

_DISTANCE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:m|met|meter|meters)\b"
)
_QUOTED_DIALOGUE_RE = re.compile(r'["“]([^"”]+)["”]')
_CLAUSE_SPLIT_RE = re.compile(
    r"\s*(?:,|;|(?<!\d)\.(?!\d)|/|\n|\bva\b|\broi\b|\bsau\s+do\b|\btiep\s+theo\b|\bthen\b|\band\b)\s*"
)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _resolve_llm_config() -> tuple[str, str, str]:
    """Resolve (api_key, base_url, model) using studio/config_manager.py if available."""
    cfg_path = REPO / "studio" / "config_manager.py"
    api_key = ""
    if cfg_path.is_file():
        spec = importlib.util.spec_from_file_location("studio_config_manager", cfg_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        api_key = mod.resolve_api_key("LLM_API_KEY", fallback_vars=("OPENAI_API_KEY",))
    else:  # pragma: no cover
        api_key = (os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip()
    base_url = (
        os.environ.get("LLM_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or "https://api.openai.com/v1"
    ).strip().rstrip("/")
    model = (os.environ.get("LLM_MODEL") or "gpt-4o-mini").strip()
    return api_key, base_url, model


def _fold_accents(text: str) -> str:
    """Fold Vietnamese/Latin diacritics to ASCII lowercase for robust matching."""
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_str.lower()).strip()


def _detect_theme(folded: str) -> str:
    for theme, keywords in _THEME_RULES:
        for kw in keywords:
            if re.search(rf"\b{re.escape(kw)}\b", folded):
                return theme
    return DEFAULT_THEME


def _extract_props_from_text(folded: str) -> list[dict]:
    found: list[dict] = []
    seen: set[str] = set()
    for object_id, role, patterns in _PROP_RULES:
        for pat in patterns:
            if re.search(pat, folded):
                if object_id not in seen:
                    seen.add(object_id)
                    found.append({"object_id": object_id, "role": role})
                break
    return found


def _find_clause_actions(clause_folded: str, raw_clause: str) -> list[dict]:
    matches: list[tuple[int, str]] = []
    for template, patterns in _ACTION_PATTERNS:
        earliest: int | None = None
        for pat in patterns:
            m = re.search(pat, clause_folded)
            if m and (earliest is None or m.start() < earliest):
                earliest = m.start()
        if earliest is not None:
            matches.append((earliest, template))
    matches.sort(key=lambda item: item[0])

    clause_props = _extract_props_from_text(clause_folded)
    dist_match = _DISTANCE_RE.search(clause_folded)
    distance_m = float(dist_match.group(1)) if dist_match else None

    actions: list[dict] = []
    for _, template in matches:
        entry: dict = {
            "template": template,
            "raw_clause": raw_clause.strip(),
        }
        if template == "walk_segment":
            entry["distance_m"] = (
                distance_m if distance_m and distance_m > 0 else DEFAULT_WALK_DISTANCE_M
            )
            surface = next(
                (p["object_id"] for p in clause_props if p["role"] in ("surface", "door", "grasp_target")),
                None,
            )
            if surface:
                entry["target_label"] = surface
        elif template == "reach_and_grasp":
            grasp = next(
                (p["object_id"] for p in clause_props if p["role"] == "grasp_target"),
                None,
            )
            if not grasp and clause_props:
                grasp = clause_props[-1]["object_id"]
            entry["target_object_id"] = grasp or "PROP_TARGET_01"
        elif template == "sit_to_stand":
            chair = next(
                (p["object_id"] for p in clause_props if p["role"] == "chair"),
                "PROP_CHAIR_01",
            )
            entry["chair_id"] = chair
        elif template == "stand_to_sit":
            chair = next(
                (p["object_id"] for p in clause_props if p["role"] == "chair"),
                "PROP_CHAIR_01",
            )
            entry["chair_id"] = chair
        elif template == "turn_and_look":
            target = next(
                (p["object_id"] for p in clause_props),
                "PROP_TARGET_01",
            )
            entry["target_yaw_deg"] = 0.0
            entry["gaze_target"] = target
        elif template == "open_door":
            door = next(
                (p["object_id"] for p in clause_props if p["role"] == "door"),
                "PROP_DOOR_01",
            )
            entry["door_id"] = door
            entry["open_angle_deg"] = 85.0
        elif template == "carry_and_place":
            obj = next(
                (p["object_id"] for p in clause_props if p["role"] == "grasp_target"),
                "PROP_COFFEE_CUP_01",
            )
            entry["target_object_id"] = obj
        elif template == "dialogue_exchange":
            q = _QUOTED_DIALOGUE_RE.search(raw_clause)
            entry["dialogue_text"] = q.group(1).strip() if q else ""
            entry["posture"] = "sitting" if "ngoi" in clause_folded or "sit" in clause_folded else "standing"
            entry["gaze_target"] = "CHAR_LISTENER_01"
        actions.append(entry)
    return actions


def _parse_rule_based(raw: str) -> dict:
    folded = _fold_accents(raw)
    theme = _detect_theme(folded)

    # Split into clauses (preserving decimal dots like 3.5) and collect ordered actions.
    raw_clauses = [
        c.strip()
        for c in re.split(r"(?:[,;\n]|(?<!\d)\.(?!\d))+", raw)
        if c.strip()
    ]
    actions: list[dict] = []
    for raw_c in raw_clauses:
        folded_c = _fold_accents(raw_c)
        sub_clauses = [s for s in _CLAUSE_SPLIT_RE.split(folded_c) if s]
        for sub in sub_clauses:
            actions.extend(_find_clause_actions(sub, raw_c))

    if not actions:
        actions.append({
            "template": "walk_segment",
            "raw_clause": raw,
            "distance_m": DEFAULT_WALK_DISTANCE_M,
            "target_label": "PROP_TARGET_01",
        })

    # Collect global props and ensure required props for matched templates exist.
    props = _extract_props_from_text(folded)
    prop_ids = {p["object_id"] for p in props}
    for act in actions:
        if act["template"] in ("sit_to_stand", "stand_to_sit"):
            cid = act.get("chair_id", "PROP_CHAIR_01")
            if cid not in prop_ids:
                props.insert(0, {"object_id": cid, "role": "chair"})
                prop_ids.add(cid)
        elif act["template"] == "open_door":
            did = act.get("door_id", "PROP_DOOR_01")
            if did not in prop_ids:
                props.append({"object_id": did, "role": "door"})
                prop_ids.add(did)
        elif act["template"] == "walk_segment":
            lbl = act.get("target_label")
            if not lbl:
                fallback_lbl = next(
                    (p["object_id"] for p in props if p["role"] in ("surface", "door", "grasp_target")),
                    "PROP_TARGET_01",
                )
                act["target_label"] = fallback_lbl
                lbl = fallback_lbl
            if lbl not in prop_ids:
                props.append({"object_id": lbl, "role": "surface"})
                prop_ids.add(lbl)
        elif act["template"] in ("reach_and_grasp", "carry_and_place"):
            tid = act.get("target_object_id", "PROP_TARGET_01")
            if tid not in prop_ids:
                props.append({"object_id": tid, "role": "grasp_target"})
                prop_ids.add(tid)

    return {
        "prompt": raw,
        "scene_name": raw[:80],
        "theme": theme,
        "character_id": DEFAULT_CHARACTER_ID,
        "environment_id": DEFAULT_ENVIRONMENT_ID,
        "actions": actions,
        "props": props,
        "parser_mode": "rule_based",
    }


def _parse_with_llm(raw: str) -> dict | None:
    """Call OpenAI-compatible chat/completions API and validate/clamp output."""
    if requests is None:
        return None
    api_key, base_url, model = _resolve_llm_config()
    if not api_key:
        return None

    try:
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "temperature": 0.1,
                "messages": [
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": raw},
                ],
            },
            timeout=15,
        )
        if getattr(resp, "status_code", 0) != 200:
            return None
        payload = resp.json()
        content = payload["choices"][0]["message"]["content"].strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.DOTALL).strip()
        data = json.loads(content)
        if not isinstance(data, dict):
            return None
    except Exception:
        return None

    raw_actions = data.get("actions")
    if not isinstance(raw_actions, list):
        return None

    actions: list[dict] = []
    for item in raw_actions:
        if not isinstance(item, dict):
            continue
        tmpl = item.get("template")
        if tmpl not in VALID_TEMPLATES:
            continue
        p = item.get("params") if isinstance(item.get("params"), dict) else {}
        entry: dict = {"template": tmpl, "raw_clause": raw}
        if tmpl == "walk_segment":
            entry["distance_m"] = _clamp(float(p.get("distance_m", DEFAULT_WALK_DISTANCE_M)), 0.5, 20.0)
            entry["target_label"] = str(p.get("target_label") or "PROP_TARGET_01")
        elif tmpl in ("sit_to_stand", "stand_to_sit"):
            entry["chair_id"] = str(p.get("chair_id") or "PROP_CHAIR_01")
            if "duration_sec" in p:
                entry["duration_sec"] = _clamp(float(p["duration_sec"]), 0.6, 5.0)
        elif tmpl in ("reach_and_grasp", "carry_and_place"):
            entry["target_object_id"] = str(p.get("target_object_id") or "PROP_COFFEE_CUP_01")
            if "duration_sec" in p:
                entry["duration_sec"] = _clamp(float(p["duration_sec"]), 0.6, 5.0)
        elif tmpl == "turn_and_look":
            entry["target_yaw_deg"] = _clamp(float(p.get("target_yaw_deg", 0.0)), -180.0, 180.0)
            entry["gaze_target"] = str(p.get("gaze_target") or "PROP_TARGET_01")
            if "duration_sec" in p:
                entry["duration_sec"] = _clamp(float(p["duration_sec"]), 0.4, 5.0)
        elif tmpl == "open_door":
            entry["door_id"] = str(p.get("door_id") or "PROP_DOOR_01")
            entry["open_angle_deg"] = _clamp(float(p.get("open_angle_deg", 85.0)), 15.0, 105.0)
            if "duration_sec" in p:
                entry["duration_sec"] = _clamp(float(p["duration_sec"]), 0.8, 6.0)
        elif tmpl == "dialogue_exchange":
            posture = str(p.get("posture") or "standing").lower()
            entry["posture"] = posture if posture in ("standing", "sitting") else "standing"
            entry["gaze_target"] = str(p.get("gaze_target") or "CHAR_LISTENER_01")
            dlg = item.get("dialogue_text") or p.get("dialogue_text") or ""
            entry["dialogue_text"] = str(dlg).strip()
            if "duration_sec" in p:
                entry["duration_sec"] = _clamp(float(p["duration_sec"]), 0.8, 15.0)
        actions.append(entry)

    if not actions:
        return None

    theme = data.get("theme") if data.get("theme") in VALID_THEMES else _detect_theme(_fold_accents(raw))
    char_id = str(data.get("character_id") or DEFAULT_CHARACTER_ID)
    env_id = str(data.get("environment_id") or DEFAULT_ENVIRONMENT_ID)
    props = _extract_props_from_text(_fold_accents(raw))
    return {
        "prompt": raw,
        "scene_name": raw[:80],
        "theme": theme,
        "character_id": char_id,
        "environment_id": env_id,
        "actions": actions,
        "props": props,
        "parser_mode": "llm",
    }


def parse_natural_prompt(prompt: str, use_llm: bool = True) -> dict:
    """Parse a natural language prompt into theme, ordered actions, character, and props."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Natural prompt must be a non-empty string")

    raw = prompt.strip()
    if use_llm:
        llm_res = _parse_with_llm(raw)
        if llm_res is not None:
            return llm_res
    return _parse_rule_based(raw)
