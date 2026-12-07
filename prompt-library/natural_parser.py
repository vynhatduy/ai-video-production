#!/usr/bin/env python3
"""Rule-based NLP parser for converting natural language prompts into
structured scene metadata (theme, ordered motion templates, character & props).

No external LLM API is required; supports Vietnamese (with or without
diacritics) and English prompts.
"""
from __future__ import annotations

import re
import unicodedata

DEFAULT_THEME = "indoor-lifestyle"
DEFAULT_CHARACTER_ID = "CHAR_PROTAGONIST_01"
DEFAULT_WALK_DISTANCE_M = 2.9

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
_CLAUSE_SPLIT_RE = re.compile(
    r"\s*(?:,|;|(?<!\d)\.(?!\d)|/|\n|\bva\b|\broi\b|\bsau\s+do\b|\btiep\s+theo\b|\bthen\b|\band\b)\s*"
)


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
        actions.append(entry)
    return actions


def parse_natural_prompt(prompt: str) -> dict:
    """Parse a natural language prompt into theme, ordered actions, character, and props."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Natural prompt must be a non-empty string")

    raw = prompt.strip()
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
        if act["template"] == "sit_to_stand":
            cid = act.get("chair_id", "PROP_CHAIR_01")
            if cid not in prop_ids:
                props.insert(0, {"object_id": cid, "role": "chair"})
                prop_ids.add(cid)
        elif act["template"] == "walk_segment":
            lbl = act.get("target_label")
            if not lbl:
                # Prefer a surface or grasp_target if mentioned globally.
                fallback_lbl = next(
                    (p["object_id"] for p in props if p["role"] in ("surface", "door", "grasp_target")),
                    "PROP_TARGET_01",
                )
                act["target_label"] = fallback_lbl
                lbl = fallback_lbl
            if lbl not in prop_ids:
                props.append({"object_id": lbl, "role": "surface"})
                prop_ids.add(lbl)
        elif act["template"] == "reach_and_grasp":
            tid = act.get("target_object_id", "PROP_TARGET_01")
            if tid not in prop_ids:
                props.append({"object_id": tid, "role": "grasp_target"})
                prop_ids.add(tid)

    return {
        "prompt": raw,
        "scene_name": raw[:80],
        "theme": theme,
        "character_id": DEFAULT_CHARACTER_ID,
        "actions": actions,
        "props": props,
    }
