#!/usr/bin/env python3
"""Scene Script Generator from Natural Language Prompts (v1.10.0).

Combines ``natural_parser.py`` and ``pack_manager.py`` to assemble a
schema-valid ``scene-script.json`` with continuous A -> B -> C coordinates
so ``scene_composer.py`` and ``handoff_transformer.py`` pass without
geometric discontinuities.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_DEFAULT_SCENE_ID = "SCENE_050"
_STAND_FORWARD_M = 0.35
_REACH_OFFSET_X = 0.35
_REACH_OFFSET_Z = 0.56
_HANDLE_OFFSET_X = 0.80
_HANDLE_OFFSET_Z = -0.04
_CHAIR_HEIGHT_Y = 0.45
_TABLE_TOP_Y = 0.98


def _load_sibling(name: str, filename: str):
    if name in sys.modules:
        return sys.modules[name]
    path = Path(__file__).resolve().parent / filename
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _r4(val: float) -> float:
    return round(float(val), 4)


def generate_script_from_prompt(
    natural_prompt: str,
    output_script_path: str | Path | None = None,
    scene_id: str = _DEFAULT_SCENE_ID,
    use_llm: bool = True,
) -> dict:
    """Compile a natural language prompt into a valid ``scene-script.json`` dict.

    Optionally writes the JSON to ``output_script_path``.
    """
    np_mod = _load_sibling("natural_parser", "natural_parser.py")
    pm_mod = _load_sibling("pack_manager", "pack_manager.py")

    parsed = np_mod.parse_natural_prompt(natural_prompt, use_llm=use_llm)
    pack = pm_mod.load_pack(parsed["theme"])
    template_script = copy.deepcopy(pack["default_script_template"])

    current_x = 0.0
    current_z = 0.0
    current_yaw = 0.0
    cur_sec = 0.0
    shots: list[dict] = []
    props_map: dict[str, dict] = {}
    audio_cues: list[dict] = []
    lens_mm = template_script["camera"].get("lens_mm", 35)

    for idx, action in enumerate(parsed["actions"]):
        shot_id = f"{scene_id}_SHOT_{len(shots) + 1:03d}"
        tmpl = action["template"]
        shot_dur = float(action.get("duration_sec") or 1.5)

        if tmpl == "sit_to_stand":
            chair_id = action.get("chair_id", "PROP_CHAIR_01")
            chair_z = -0.61 if idx == 0 else _r4(current_z - _STAND_FORWARD_M)
            chair_pos = {"x": _r4(current_x), "y": _CHAIR_HEIGHT_Y, "z": _r4(chair_z)}
            current_z = _r4(chair_z + _STAND_FORWARD_M)
            shot_dur = float(action.get("duration_sec") or 1.2)
            props_map[chair_id] = {
                "object_id": chair_id,
                "initial_state": "occupied",
                "position": chair_pos,
            }
            shots.append({
                "shot_id": shot_id,
                "template": "sit_to_stand",
                "params": {"chair_position": chair_pos, "chair_id": chair_id, "duration_sec": shot_dur},
                "camera": {"shot_size": "medium_shot", "angle": "eye_level", "movement": "static", "lens_mm": lens_mm},
            })

        elif tmpl == "stand_to_sit":
            chair_id = action.get("chair_id", "PROP_CHAIR_01")
            chair_pos = {"x": _r4(current_x), "y": _CHAIR_HEIGHT_Y, "z": _r4(current_z - _STAND_FORWARD_M)}
            current_z = _r4(chair_pos["z"])
            shot_dur = float(action.get("duration_sec") or 1.2)
            props_map[chair_id] = {
                "object_id": chair_id,
                "initial_state": "vacant",
                "position": chair_pos,
            }
            shots.append({
                "shot_id": shot_id,
                "template": "stand_to_sit",
                "params": {"chair_position": chair_pos, "chair_id": chair_id, "duration_sec": shot_dur},
                "camera": {"shot_size": "medium_shot", "angle": "eye_level", "movement": "static", "lens_mm": lens_mm},
            })

        elif tmpl == "turn_and_look":
            target_yaw = float(action.get("target_yaw_deg", 0.0))
            # Keep yaw aligned to 0 if the next template requires yaw=0 at start.
            next_tmpl = parsed["actions"][idx + 1]["template"] if idx + 1 < len(parsed["actions"]) else None
            if next_tmpl in ("sit_to_stand", "stand_to_sit", "reach_and_grasp", "open_door", "carry_and_place"):
                target_yaw = 0.0
            gaze_target = action.get("gaze_target", "PROP_TARGET_01")
            shot_dur = float(action.get("duration_sec") or 0.9)
            current_yaw = target_yaw
            shots.append({
                "shot_id": shot_id,
                "template": "turn_and_look",
                "params": {
                    "target_yaw_deg": _r4(target_yaw),
                    "gaze_target": gaze_target,
                    "duration_sec": shot_dur,
                },
                "camera": {"shot_size": "medium_shot", "angle": "eye_level", "movement": "static", "lens_mm": lens_mm},
            })

        elif tmpl == "walk_segment":
            distance_m = float(action.get("distance_m", 2.9))
            target_label = action.get("target_label", "PROP_TARGET_01")
            rad = math.radians(current_yaw)
            current_x = _r4(current_x + distance_m * math.sin(rad))
            current_z = _r4(current_z + distance_m * math.cos(rad))
            shot_dur = max(1, round(distance_m / 0.58)) * 0.6 + 0.6
            if target_label not in props_map:
                props_map[target_label] = {
                    "object_id": target_label,
                    "initial_state": "unchanged",
                    "position": {"x": _r4(current_x), "y": 0.0, "z": _r4(current_z + _REACH_OFFSET_Z)},
                }
            shots.append({
                "shot_id": shot_id,
                "template": "walk_segment",
                "params": {"distance_m": _r4(distance_m), "target_label": target_label},
                "camera": {"shot_size": "medium_shot", "angle": "eye_level", "movement": "tracking", "lens_mm": lens_mm},
            })

        elif tmpl == "reach_and_grasp":
            target_id = action.get("target_object_id", "PROP_TARGET_01")
            target_pos = {"x": _r4(current_x + _REACH_OFFSET_X), "y": _TABLE_TOP_Y, "z": _r4(current_z + _REACH_OFFSET_Z)}
            shot_dur = 0.95
            props_map[target_id] = {"object_id": target_id, "initial_state": "on_table", "position": target_pos}
            shots.append({
                "shot_id": shot_id,
                "template": "reach_and_grasp",
                "params": {
                    "target_object_id": target_id,
                    "target_position": target_pos,
                    "target_state_before": "on_table",
                    "target_state_after": "held_in_hand",
                    "hand": "right_hand",
                },
                "camera": {"shot_size": "medium_shot", "angle": "over_shoulder", "movement": "dolly_in", "lens_mm": lens_mm},
            })

        elif tmpl == "open_door":
            door_id = action.get("door_id", "PROP_DOOR_01")
            open_angle = float(action.get("open_angle_deg", 85.0))
            shot_dur = float(action.get("duration_sec") or 2.0)
            door_pos = {
                "x": _r4(current_x + _REACH_OFFSET_X - _HANDLE_OFFSET_X),
                "y": 0.0,
                "z": _r4(current_z + _REACH_OFFSET_Z - _HANDLE_OFFSET_Z),
            }
            props_map[door_id] = {"object_id": door_id, "initial_state": "closed_latched", "position": door_pos}
            shots.append({
                "shot_id": shot_id,
                "template": "open_door",
                "params": {
                    "door_position": door_pos,
                    "door_id": door_id,
                    "open_angle_deg": _r4(open_angle),
                    "duration_sec": shot_dur,
                },
                "camera": {"shot_size": "medium_shot", "angle": "over_shoulder", "movement": "dolly_in", "lens_mm": lens_mm},
            })

        elif tmpl == "carry_and_place":
            target_id = action.get("target_object_id", "PROP_COFFEE_CUP_01")
            place_pos = {"x": _r4(current_x + _REACH_OFFSET_X), "y": _TABLE_TOP_Y, "z": _r4(current_z + _REACH_OFFSET_Z)}
            shot_dur = float(action.get("duration_sec") or 1.4)
            props_map[target_id] = {"object_id": target_id, "initial_state": "held_in_hand", "position": place_pos}
            shots.append({
                "shot_id": shot_id,
                "template": "carry_and_place",
                "params": {
                    "target_object_id": target_id,
                    "place_position": place_pos,
                    "hand": "right_hand",
                    "duration_sec": shot_dur,
                },
                "camera": {"shot_size": "medium_shot", "angle": "over_shoulder", "movement": "static", "lens_mm": lens_mm},
            })

        elif tmpl == "dialogue_exchange":
            posture = action.get("posture", "standing")
            gaze_target = action.get("gaze_target", "CHAR_LISTENER_01")
            dlg_text = str(action.get("dialogue_text") or "").strip()
            shot_dur = float(action.get("duration_sec") or 2.4)
            shots.append({
                "shot_id": shot_id,
                "template": "dialogue_exchange",
                "params": {
                    "posture": posture,
                    "gaze_target": gaze_target,
                    "dialogue_text": dlg_text,
                    "duration_sec": shot_dur,
                },
                "camera": {"shot_size": "medium_close_up", "angle": "eye_level", "movement": "static", "lens_mm": 50},
            })

        dlg = str(action.get("dialogue_text") or "").strip()
        if dlg:
            audio_cues.append({
                "audio_id": f"AUD_TTS_{len(audio_cues) + 1:03d}",
                "track_type": "tts",
                "shot_id": shot_id,
                "sync_to_event_id": None,
                "offset_sec": 0.0,
                "start_sec": _r4(cur_sec),
                "end_sec": _r4(cur_sec + shot_dur),
                "cue_prompt": dlg,
                "tts_text": dlg,
                "volume_db": -3.0,
                "asset_path": None,
            })
        cur_sec = _r4(cur_sec + shot_dur)

    script = {
        "script_version": "1.0",
        "scene_id": scene_id,
        "scene_name": parsed["scene_name"],
        "environment_id": parsed.get("environment_id") or template_script["environment_id"],
        "fps": template_script.get("fps", 24),
        "character_id": parsed["character_id"],
        "asset_version": template_script.get("asset_version", "v1.0.0"),
        "continuity_type": template_script.get("continuity_type", "continuous"),
        "camera": copy.deepcopy(template_script["camera"]),
        "props": list(props_map.values()),
        "shots": shots,
        "parser_mode": parsed.get("parser_mode", "rule_based"),
    }
    if audio_cues:
        script["audio_cues"] = audio_cues
    script = pm_mod.apply_pack_to_script(script, pack)

    if output_script_path is not None:
        out = Path(output_script_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(script, fh, indent=2, ensure_ascii=False)
            fh.write("\n")

    return script
