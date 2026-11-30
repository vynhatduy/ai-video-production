#!/usr/bin/env python3
"""Motion Library: reusable motion-segment templates + loader (Phase 2, Buoc 1).

Mot noi dung don gian: moi template la mot doan chuyen dong (walk / sit to
stand / reach and grasp) dang JSON voi placeholder ``{{ten}}``; loader
render template thanh fragment (pose_timeline / motion_timeline /
physics_constraints / props) roi boc thanh blueprint day du, dung schema
Motion Blueprint v1.1.0. Loader KHONG ghi file, chi tra dict.

API public:
    list_templates(template_dir=None) -> list[str]
    load_template(name, template_dir=None) -> dict            (tho, con {{...}})
    render_template(name, params, template_dir=None) -> dict (fragment da render)
    build_blueprint(template_name, params, shot_id, scene_id=None,
                    duration_sec=None, fps=24,
                    character_id="CHAR_PROTAGONIST_01",
                    asset_version="v1.0.0",
                    environment_id="ENV_OFFICE_HALLWAY_01",
                    template_dir=None) -> dict
    build_walk_segment(*, shot_id, distance_m, ...) -> dict
    build_sit_to_stand(*, shot_id, chair_position, ...) -> dict
    build_reach_and_grasp(*, shot_id, target_object_id, ...) -> dict

Quy tac placeholder: chi dung ``{{ten}}`` (regex stdlib, KHONG dung ``$``);
placeholder chi o vi tri value. ``render_template`` raise ``TemplateError``
khi con ``{{...}}`` chua resolve (thieu tham so) hoac co tham so thua.
Loader chi kiem tra: ID dung pattern, timestamp don dieu (tang chat),
pose ref ton tai. Validate day du (schema) va audit vat ly la viec cua
caller (``motion-blueprint/validation/validate_blueprint.py`` va
``physics_auditor.py``).

ID theo tag shot, khop ``continuity-engine/handoff_transformer._shot_tag``:
``SCENE_001_SHOT_004`` -> tag ``S04`` -> ``POSE_S04_00_START`` ...

Nguon so lieu:
- walk_segment / reach_and_grasp: do lai tu Shot 01 / Shot 02
  (``motion-blueprint/examples/shot-001-*.json``,
  ``shot-002-open-door.blueprint.json``). Hang so nam trong tung template
  (khoa ``constants``).
- sit_to_stand: CANH BAO - khong co du lieu do ngoi-dung nao trong
  Shot 01-03; moi hang so la khoi diem PROVISIONAL - CHUA DO (xem
  ``sit_to_stand.template.json``: ``provisional: true`` + ghi chu, va
  ``motion-library/README.md``). Field ``provisional`` chi ton tai o cap
  template, KHONG bao gio duoc dua vao blueprint (schema cam
  additionalProperties).
- Prop tinh (Phase 3, Buoc 1): build_blueprint tu khai
  ``object_kinematics`` cho moi prop cua shot — joint "fixed"
  [0, 0] cho prop tinh (ghe/ban/coc), giu nguyen revolute cho cua /
  tay nam; props luon co initial/final_angle_deg = 0 de Rule 3 cua
  auditor kiem duoc (0 warning). mass_kg prop tinh la GIA DINH CHUA
  DO (xem ``_STATIC_PROP_MASS_KG`` / ``_static_kinematics``).

Quy uoc toa do: world, Y-up, met; yaw=0 di +Z, vector huong di =
(sin yaw, 0, cos yaw); root y giu 0.0 (root la hinh chieu pelvis).
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

__all__ = [
    "TemplateError",
    "list_templates",
    "load_template",
    "render_template",
    "build_blueprint",
    "build_walk_segment",
    "build_sit_to_stand",
    "build_reach_and_grasp",
]

SCHEMA_VERSION = "1.1.0"
VALID_FPS = (24, 25, 30, 60)
VALID_CONTINUITY_TYPES = ("continuous", "matching", "time_jump",
                          "location_change")

PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
POSE_ID_RE = re.compile(r"^POSE_[A-Z0-9_]+$")
MOTION_ID_RE = re.compile(r"^MOT_[A-Z0-9_]+$")
CONTACT_ID_RE = re.compile(r"^CNT_[A-Z0-9_]+$")
CONSTRAINT_ID_RE = re.compile(r"^PHY_CNT_[A-Z0-9_]+$")
SHOT_ID_RE = re.compile(r"^SCENE_(\d{3})_SHOT_(\d{3})$")
SCENE_ID_RE = re.compile(r"^SCENE_[0-9]{3}$")
CHARACTER_ID_RE = re.compile(r"^CHAR_[A-Z0-9_]+$")
ENVIRONMENT_ID_RE = re.compile(r"^ENV_[A-Z0-9_]+$")
BLUEPRINT_ID_RE = re.compile(r"^MB_[A-Z0-9_]+$")

TEMPLATE_NAMES = ("walk_segment", "sit_to_stand", "reach_and_grasp")

# Tham so nguoi dung duoc phep truyen vao build_blueprint cho tung template.
# (character_id / asset_version / environment_id / fps / scene_id /
# duration_sec la tham so cua build_blueprint, khong nam trong params.)
TEMPLATE_USER_PARAMS = {
    "walk_segment": {"distance_m", "start_x", "start_z", "yaw_deg",
                     "target_label"},
    "sit_to_stand": {"chair_position", "chair_id", "stand_target_z",
                     "duration_sec"},
    "reach_and_grasp": {"target_object_id", "target_position",
                        "target_state_before", "target_state_after", "hand",
                        "duration_approach_sec", "duration_contact_sec",
                        "duration_grip_sec", "grip_strength"},
}

# Hang so mac dinh (phong khi template thieu khoa constants); gia tri that
# nam trong template, day chi la luoi an toan.
_FALLBACK_CONSTANTS = {
    "step_duration_sec": 0.6,
    "cruise_speed_mps": 0.95,
    "peak_speed_mps": 1.1,
    "step_length_m": 0.58,
    "settle_duration_sec": 0.6,
    "foot_lift_m": 0.10,
    "foot_lateral_m": 0.14,
    "settle_distance_m": 0.19,
    "recovery_speed_mps": 0.32,
    "recovery_peak_mps": 0.65,
    "max_torso_lean_deg": 18,
    "max_linear_accel_mps2": 4.5,
    "max_angular_accel_dps2": 360.0,
    "damping_ratio": 0.35,
    "physics_level": "M2",
    "duration_sec": 1.2,
    "rise_torso_pitch_deg": 18,
    "sit_torso_pitch_deg": 10,
    "stand_forward_m": 0.35,
    "weight_transfer_speed_mps": 0.3,
    "weight_transfer_peak_mps": 0.5,
    "preparation_speed_mps": 0.3,
    "preparation_peak_mps": 0.5,
    "duration_approach_sec": 0.5,
    "duration_contact_sec": 0.2,
    "duration_grip_sec": 0.25,
    "grip_strength": 0.85,
    "touch_grip_strength": 0.15,
    "hand_approach_speed_mps": 0.95,
    "hand_approach_peak_mps": 1.35,
    "hand_contact_speed_mps": 0.4,
    "hand_contact_peak_mps": 0.65,
    "hand_max_slip_m": 0.005,
    "hand_friction": 0.75,
}

# Khoi luong prop TINH (GIA DINH CHUA DO — xem _static_kinematics).
# Khong co so do khoi luong nao trong repo (ke ca prop-bible.md); cac
# gia tri nay chi de thoa schema (mass_kg > 0), KHONG phai so do.
_STATIC_PROP_MASS_KG = {
    "PROP_CHAIR_01": 8.0,
    "PROP_TABLE_01": 15.0,
    "PROP_COFFEE_CUP_01": 0.3,
}
_STATIC_PROP_MASS_DEFAULT_KG = 1.0


class TemplateError(ValueError):
    """Template/param loi: placeholder thieu/thua, ID sai, tham so vo ly."""


# ---------------------------------------------------------------- helpers
def _default_template_dir() -> Path:
    return Path(__file__).resolve().parent / "templates"


def _resolve_template_dir(template_dir=None) -> Path:
    if template_dir is None:
        return _default_template_dir()
    return Path(template_dir)


def _r4(value: float) -> float:
    return round(float(value), 4)


def _vec3(x: float, y: float, z: float) -> dict:
    return {"x": _r4(x), "y": _r4(y), "z": _r4(z)}


def _euler(pitch: float, yaw: float, roll: float) -> dict:
    return {"pitch": _r4(pitch), "yaw": _r4(yaw), "roll": _r4(roll)}


def _direction_vector(yaw_deg: float) -> dict:
    """Huong di: yaw=0 -> +Z; vector = (sin yaw, 0, cos yaw)."""
    rad = math.radians(float(yaw_deg))
    return _vec3(math.sin(rad), 0.0, math.cos(rad))


def _rotate_lateral_forward(lateral: float, forward: float,
                            yaw_deg: float) -> tuple[float, float]:
    """Doi offset cuc bo (lateral phai, forward) sang world (x, z).

    yaw=0: right=(1,0,0), forward=(0,0,1). yaw=90: right=(0,0,-1),
    forward=(1,0,0). Cong thuc: x = l*cos + f*sin; z = f*cos - l*sin.
    """
    rad = math.radians(float(yaw_deg))
    cos_y, sin_y = math.cos(rad), math.sin(rad)
    return (lateral * cos_y + forward * sin_y,
            forward * cos_y - lateral * sin_y)


def _point_from_root(root: dict, yaw_deg: float, lateral: float, y: float,
                    forward: float) -> dict:
    dx, dz = _rotate_lateral_forward(lateral, forward, yaw_deg)
    return _vec3(root["x"] + dx, y, root["z"] + dz)


def _parse_shot_id(shot_id: str, where: str = "shot_id") -> tuple[str, str]:
    match = SHOT_ID_RE.match(shot_id) if isinstance(shot_id, str) else None
    if not match:
        raise TemplateError(
            f"{where}: {shot_id!r} khong khop SCENE_<nnn>_SHOT_<nnn>")
    return match.group(1), match.group(2)


def _shot_tag(shot_id: str) -> str:
    """Tag shot dung trong ID pose/motion, khop handoff_transformer.

    Vi du: 'SCENE_001_SHOT_004' -> 'S04'.
    """
    _, shot_num = _parse_shot_id(shot_id)
    return f"S{int(shot_num):02d}"


def _require_number(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TemplateError(f"{name}: can so, nhan {value!r}")
    return float(value)


def _require_vec3(value, name: str) -> dict:
    if (not isinstance(value, dict)
            or not all(k in value for k in ("x", "y", "z"))):
        raise TemplateError(f"{name}: can dict {{x, y, z}}, nhan {value!r}")
    return _vec3(_require_number(value["x"], f"{name}.x"),
                 _require_number(value["y"], f"{name}.y"),
                 _require_number(value["z"], f"{name}.z"))


def _constants(template: dict) -> dict:
    merged = dict(_FALLBACK_CONSTANTS)
    merged.update(template.get("constants") or {})
    return merged


# ------------------------------------------------------------ template IO
def list_templates(template_dir=None) -> list[str]:
    """Ten template co san (ten file *.template.json, khong duoi)."""
    directory = _resolve_template_dir(template_dir)
    if not directory.is_dir():
        return []
    return sorted(p.stem.replace(".template", "")
                  for p in directory.glob("*.template.json"))


def load_template(name: str, template_dir=None) -> dict:
    """Doc template tho (con placeholder {{...}}), khong render."""
    if (not isinstance(name, str) or not name or "/" in name
            or "\\" in name or ".." in name):
        raise TemplateError(f"template name khong hop le: {name!r}")
    path = _resolve_template_dir(template_dir) / f"{name}.template.json"
    if not path.is_file():
        raise TemplateError(f"khong tim thay template: {path}")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise TemplateError(f"khong doc duoc template {name}: {exc}") from exc
    if not isinstance(data, dict) or data.get("template_name") != name:
        raise TemplateError(
            f"template {name}: 'template_name' khong khop ten file")
    return data


def _placeholders(text: str) -> set[str]:
    return set(PLACEHOLDER_RE.findall(text))


def _check_fragment(fragment: dict, where: str = "fragment") -> None:
    """Kiem tra nhe cua loader: ID dung pattern, timestamp don dieu,
    pose ref ton tai. Validate schema / audit vat ly la viec cua caller."""
    if not isinstance(fragment, dict):
        raise TemplateError(f"{where}: phai la dict")
    poses = fragment.get("pose_timeline")
    motions = fragment.get("motion_timeline")
    if not isinstance(poses, list) or len(poses) < 2:
        raise TemplateError(f"{where}: 'pose_timeline' can >= 2 pose")
    if not isinstance(motions, list) or len(motions) < 1:
        raise TemplateError(f"{where}: 'motion_timeline' can >= 1 motion")
    if not isinstance(fragment.get("physics_constraints"), dict):
        raise TemplateError(f"{where}: thieu 'physics_constraints'")
    pose_ids: list[str] = []
    prev_t: float | None = None
    for pose in poses:
        if not isinstance(pose, dict):
            raise TemplateError(f"{where}: pose phai la dict")
        pose_id = pose.get("pose_id")
        if not isinstance(pose_id, str) or not POSE_ID_RE.match(pose_id):
            raise TemplateError(f"{where}: pose_id sai pattern: {pose_id!r}")
        pose_ids.append(pose_id)
        char_id = pose.get("character_id")
        if char_id is not None and (
                not isinstance(char_id, str)
                or not CHARACTER_ID_RE.match(char_id)):
            raise TemplateError(
                f"{where}: character_id sai pattern: {char_id!r}")
        t = pose.get("timestamp_sec")
        if (isinstance(t, bool) or not isinstance(t, (int, float))
                or float(t) < 0):
            raise TemplateError(
                f"{where}: timestamp_sec khong hop le: {t!r}")
        if prev_t is not None and float(t) <= prev_t:
            raise TemplateError(
                f"{where}: timestamp khong don dieu tang: {prev_t} -> {t}")
        prev_t = float(t)
        for contact in pose.get("contacts", []) or []:
            cid = contact.get("contact_id") if isinstance(contact, dict) else None
            if not isinstance(cid, str) or not CONTACT_ID_RE.match(cid):
                raise TemplateError(
                    f"{where}: contact_id sai pattern: {cid!r}")
    pose_id_set = set(pose_ids)
    motion_ids: list[str] = []
    for motion in motions:
        if not isinstance(motion, dict):
            raise TemplateError(f"{where}: motion phai la dict")
        motion_id = motion.get("motion_id")
        if not isinstance(motion_id, str) or not MOTION_ID_RE.match(motion_id):
            raise TemplateError(
                f"{where}: motion_id sai pattern: {motion_id!r}")
        motion_ids.append(motion_id)
        for key in ("start_pose_id", "end_pose_id"):
            ref = motion.get(key)
            if ref not in pose_id_set:
                raise TemplateError(
                    f"{where}: {key} {ref!r} khong ton tai trong pose_timeline")
        start = motion.get("start_time_sec")
        end = motion.get("end_time_sec")
        if (isinstance(start, bool) or isinstance(end, bool)
                or not isinstance(start, (int, float))
                or not isinstance(end, (int, float))
                or float(start) < 0 or float(end) < float(start)):
            raise TemplateError(
                f"{where}: motion {motion_id}: thoi gian khong hop le "
                f"({start!r} -> {end!r})")
    motion_id_set = set(motion_ids)
    for motion in motions:
        for dep in motion.get("depends_on", []) or []:
            if dep not in motion_id_set:
                raise TemplateError(
                    f"{where}: depends_on {dep!r} khong ton tai")
    physics = fragment.get("physics_constraints", {})
    for constraint in physics.get("contact_constraints", []) or []:
        cid = constraint.get("constraint_id") if isinstance(constraint, dict) else None
        if not isinstance(cid, str) or not CONSTRAINT_ID_RE.match(cid):
            raise TemplateError(
                f"{where}: constraint_id sai pattern: {cid!r}")


def render_template(name: str, params: dict,
                    template_dir=None) -> dict:
    """Render template tho thanh fragment (pose/motion/physics/props).

    ``params`` phai cung cap moi placeholder dang ``{{...}}`` trong file
    (gia tri phuc tap nhu list/dict duoc chen dang JSON). Raise
    ``TemplateError`` neu thieu placeholder hoac thua tham so.
    """
    if not isinstance(params, dict):
        raise TemplateError("params phai la dict")
    raw_template = load_template(name, template_dir)
    path = _resolve_template_dir(template_dir) / f"{name}.template.json"
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    placeholders = _placeholders(text)
    extra = set(params) - placeholders
    if extra:
        raise TemplateError(
            f"template {name}: tham so thua: {sorted(extra)}")
    missing = placeholders - set(params)
    if missing:
        raise TemplateError(
            f"template {name}: thieu placeholder: {sorted(missing)}")
    for pname in sorted(placeholders):
        value = params[pname]
        quoted = re.compile(r'"\{\{\s*' + re.escape(pname) + r'\s*\}\}"')
        text = quoted.sub(
            lambda m: json.dumps(value, ensure_ascii=False), text)
        if PLACEHOLDER_RE.search(text) and re.search(
                r"\{\{\s*" + re.escape(pname) + r"\s*\}\}", text):
            if isinstance(value, (dict, list)):
                raise TemplateError(
                    f"template {name}: placeholder {{{{{pname}}}}} nam trong "
                    "chuoi, khong chen duoc gia tri phuc tap")
            text = re.sub(r"\{\{\s*" + re.escape(pname) + r"\s*\}\}",
                          str(value), text)
    leftover = _placeholders(text)
    if leftover:
        raise TemplateError(
            f"template {name}: placeholder chua resolve: {sorted(leftover)}")
    try:
        rendered = json.loads(text)
    except json.JSONDecodeError as exc:
        raise TemplateError(
            f"template {name}: render ra JSON loi: {exc}") from exc
    fragment = rendered.get("fragment")
    if not isinstance(fragment, dict):
        raise TemplateError(f"template {name}: thieu 'fragment'")
    _check_fragment(fragment, where=f"template {name}")
    return fragment


# ------------------------------------------------------- shared builders
def _gravity(lean_deg: float) -> dict:
    return {
        "enabled": True,
        "direction": {"x": 0.0, "y": -1.0, "z": 0.0},
        "magnitude_mps2": 9.81,
        "balance": {"maintain_com_in_support_polygon": True,
                    "max_torso_lean_deg": _r4(lean_deg)},
    }


def _momentum(const: dict) -> dict:
    return {
        "enabled": True,
        "max_linear_accel_mps2": _r4(const["max_linear_accel_mps2"]),
        "max_angular_accel_dps2": _r4(const["max_angular_accel_dps2"]),
        "preserve_velocity_across_phases": True,
        "damping_ratio": _r4(const["damping_ratio"]),
    }


def _secondary_motion() -> list:
    # Copy Shot 01/02.
    return [
        {"element": "clothing", "stiffness": 0.4, "drag": 0.5,
         "follow_through_delay_sec": 0.08},
        {"element": "hair", "stiffness": 0.25, "drag": 0.35,
         "follow_through_delay_sec": 0.1},
    ]


def _static_kinematics(object_id: str, pivot_point: dict) -> dict:
    """Khai joint cho mot prop TINH trong shot: khong xoay, khong dich.

    joint_type "fixed", gioi han [0, 0] — goc prop giu 0 do trong suot
    shot. Prop phai co initial/final_angle_deg = 0 trong metadata
    props thi Rule 3 cua auditor moi kiem duoc (0 warning). Truc Y
    (0, 1, 0) chi la truc quy uoc cho joint co dinh; min/max = 0/0
    khang dinh vat khong quay quanh truc do.

    CANH BAO mass_kg: KHONG co so do khoi luong nao trong repo (ke ca
    prop-bible.md). Gia tri trong ``_STATIC_PROP_MASS_KG`` (ghe 8.0,
    ban 15.0, coc 0.3 kg) va mac dinh 1.0 kg cho vat la deu la GIA
    DINH hop ly de thoa schema (mass_kg > 0), KHONG phai so do — can
    do / cap nhat truoc khi dung cho render chinh thuc.

    Gioi han ngu nghia: joint fixed chi noi vat khong xoay trong shot
    nay; no khong mo hinh quy dao vat sau khi duoc cam (vi du coc sau
    grip): blueprint khong co position timeline cho prop.
    """
    return {
        "object_id": object_id,
        "joint_type": "fixed",
        "axis": {"x": 0.0, "y": 1.0, "z": 0.0},
        "pivot_point": dict(pivot_point),
        "min_limit": 0,
        "max_limit": 0,
        "mass_kg": _STATIC_PROP_MASS_KG.get(
            object_id, _STATIC_PROP_MASS_DEFAULT_KG),
    }


def _make_pose(pose_id: str, character_id: str, timestamp: float,
               root_pos: dict, root_yaw: float, root_vel: dict,
               posture: str, torso_pitch: float, torso_yaw: float,
               head_pitch: float, head_yaw: float,
               weight_left: float, weight_right: float,
               joints: dict, contacts: list, gaze_target: str | None,
               facial: str, summary: str) -> dict:
    body: dict = {
        "posture": posture,
        "torso_orientation": _euler(torso_pitch, torso_yaw, 0),
        "head_orientation": _euler(head_pitch, head_yaw, 0),
        "weight_distribution": {"left_foot": _r4(weight_left),
                                "right_foot": _r4(weight_right)},
    }
    if gaze_target is not None:
        body["gaze_target"] = gaze_target
    if facial:
        body["facial_expression"] = facial
    return {
        "pose_id": pose_id,
        "character_id": character_id,
        "timestamp_sec": _r4(timestamp),
        "representation": "hybrid",
        "coordinate_space": "world",
        "root": {"position": root_pos,
                 "orientation": _euler(0, root_yaw, 0),
                 "velocity": root_vel},
        "body": body,
        "joints": joints,
        "contacts": contacts,
        "semantic_summary": summary,
    }


def _foot_contact(contact_id: str, body_part: str, floor_id: str,
                  foot_pos: dict, active: bool) -> dict:
    return {
        "contact_id": contact_id,
        "body_part": body_part,
        "target_object_id": floor_id,
        "target_surface": "floor_surface",
        "contact_type": "ground_support",
        "contact_point": dict(foot_pos),
        "active": active,
    }


def _foot_joint(foot_pos: dict, planted: bool, yaw_offset: float) -> dict:
    if planted:
        return {"position": dict(foot_pos),
                "rotation": _euler(0, yaw_offset, 0),
                "state": "planted"}
    return {"position": dict(foot_pos),
            "rotation": _euler(-14, 0, 0),
            "state": "lifted"}


# ------------------------------------------------------------ walk_segment
def _compute_walk(params: dict, tag: str, character_id: str,
                  environment_id: str, template: dict) -> dict:
    const = _constants(template)
    if "distance_m" not in params:
        raise TemplateError("walk_segment: thieu 'distance_m' (bat buoc)")
    distance = _require_number(params["distance_m"], "distance_m")
    if distance <= 0:
        raise TemplateError(f"walk_segment: distance_m phai > 0, nhan {distance}")
    start_x = _require_number(params.get("start_x", 0.0), "start_x")
    start_z = _require_number(params.get("start_z", 0.0), "start_z")
    yaw_deg = _require_number(params.get("yaw_deg", 0.0), "yaw_deg")
    target_label = params.get("target_label", "PROP_DOOR_01")
    if not isinstance(target_label, str) or not target_label:
        raise TemplateError(f"walk_segment: target_label khong hop le: {target_label!r}")

    step_dur = float(const["step_duration_sec"])
    step_len_target = float(const["step_length_m"])
    n_steps = max(1, round(distance / step_len_target))
    settle = min(float(const["settle_distance_m"]), 0.2 * distance)
    step_len = (distance - settle) / n_steps
    duration = n_steps * step_dur + float(const["settle_duration_sec"])
    lateral = float(const["foot_lateral_m"])
    lift = float(const["foot_lift_m"])
    direction = _direction_vector(yaw_deg)
    floor_id = f"{environment_id}_FLOOR"
    start = {"x": start_x, "y": 0.0, "z": start_z}

    def root_at(s: float) -> dict:
        return _vec3(start_x + direction["x"] * s, 0.0,
                     start_z + direction["z"] * s)

    poses: list[dict] = []
    # Pose 0..n: cac buoc di (START, MID_STEP..., LAST_STEP); pose n+1: ARRIVED.
    for i in range(n_steps + 2):
        if i <= n_steps:
            s = i * step_len
            t = i * step_dur
            is_last_step = (i == n_steps)
            is_arrived = False
        else:
            s = distance
            t = duration
            is_last_step = False
            is_arrived = True
        root = root_at(s)
        if is_arrived:
            posture = "standing"
            torso_pitch, head_pitch, head_yaw = 0, -4, 5
            vel_z = 0.0
            weight = (0.5, 0.5)
            shoulder_pitch, elbow_pitch = 5, 12
            elbow_state = "relaxed"
            hand_z_off, elbow_z_off = 0.02, 0.02
            facial = "focused_neutral"
            summary = ("Standing square at the target, weight evenly "
                       "distributed; walk settled.")
        else:
            posture = "walking"
            torso_pitch = 4 if is_last_step else 5
            head_pitch = -2 if is_last_step else 0
            head_yaw = 0
            vel_z = 0.65 if is_last_step else (1.1 if i == 0 else 1.05)
            left_planted = (i % 2 == 0)
            weight = (0.85, 0.15) if left_planted else (0.15, 0.85)
            shoulder_pitch = -10 if left_planted else 12
            elbow_pitch = 15 if left_planted else 18
            elbow_state = "flexed"
            hand_z_off = -0.06 if left_planted else 0.07
            elbow_z_off = -0.04 if left_planted else 0.04
            facial = "neutral"
            if i == 0:
                summary = ("Mid-stride walking toward the target; left foot "
                           "planted, right foot swinging forward.")
            elif is_last_step:
                summary = ("Last full step: decelerating toward the target.")
            else:
                summary = ("Steady walking pace toward the target.")
        velocity = _vec3(direction["x"] * vel_z, 0.0,
                         direction["z"] * vel_z)
        shoulder_pos = _point_from_root(root, yaw_deg, 0.21, 1.42, 0.0)
        elbow_pos = _point_from_root(root, yaw_deg, 0.25, 1.12, elbow_z_off)
        hand_pos = _point_from_root(root, yaw_deg, 0.28, 0.88, hand_z_off)
        if is_arrived:
            left_pos = _point_from_root(root, yaw_deg, -lateral, 0.0, 0.0)
            right_pos = _point_from_root(root, yaw_deg, lateral, 0.0, 0.02)
            left_planted = right_planted = True
            left_y, right_y = 0.0, 0.0
        else:
            left_planted = (i % 2 == 0)
            right_planted = not left_planted
            if left_planted:
                left_pos = _point_from_root(root, yaw_deg, -lateral, 0.0, -0.14)
                right_pos = _point_from_root(root, yaw_deg, lateral, lift, 0.14)
            else:
                left_pos = _point_from_root(root, yaw_deg, -lateral, lift, 0.14)
                right_pos = _point_from_root(root, yaw_deg, lateral, 0.0, -0.14)
            left_y = 0.0 if left_planted else lift
            right_y = 0.0 if right_planted else lift
        _ = (left_y, right_y)
        joints = {
            "right_shoulder": {
                "position": shoulder_pos,
                "rotation": _euler(shoulder_pitch, 0, -8),
                "state": "relaxed"},
            "right_elbow": {
                "position": elbow_pos,
                "rotation": _euler(elbow_pitch, 0, 0),
                "state": elbow_state},
            "right_hand": {
                "position": hand_pos,
                "rotation": _euler(0, 0, 0),
                "state": "relaxed"},
            "left_foot": _foot_joint(left_pos, left_planted, -4),
            "right_foot": _foot_joint(right_pos, right_planted, 4),
        }
        contacts = [
            _foot_contact(f"CNT_{tag}_LFOOT_FLOOR", "left_foot", floor_id,
                          left_pos, left_planted),
            _foot_contact(f"CNT_{tag}_RFOOT_FLOOR", "right_foot", floor_id,
                          right_pos, right_planted),
        ]
        if i == 0:
            suffix = "00_START"
        elif is_arrived:
            suffix = f"{n_steps + 1:02d}_ARRIVED"
        elif is_last_step:
            suffix = f"{n_steps:02d}_LAST_STEP"
        else:
            suffix = f"{i:02d}_MID_STEP"
        poses.append(_make_pose(
            f"POSE_{tag}_{suffix}", character_id, t, root, yaw_deg, velocity,
            posture, torso_pitch, 0, head_pitch, head_yaw,
            weight[0], weight[1], joints, contacts, target_label, facial,
            summary))
    start_pose_id = poses[0]["pose_id"]
    last_step_pose_id = poses[n_steps]["pose_id"]
    arrived_pose_id = poses[-1]["pose_id"]
    motion_approach = {
        "motion_id": f"MOT_{tag}_01_WALK_APPROACH",
        "actor_id": character_id,
        "action_name": "walk_approach",
        "action_phase": "approach",
        "sequence_index": 0,
        "start_time_sec": 0.0,
        "end_time_sec": _r4(n_steps * step_dur),
        "start_pose_id": start_pose_id,
        "end_pose_id": last_step_pose_id,
        "movement_direction": {"vector": direction,
                               "semantic": "forward_walk_towards_target"},
        "curve": {"type": "ease_in_out"},
        "speed": {"profile": "bell_curve",
                  "magnitude_mps": _r4(const["cruise_speed_mps"]),
                  "peak_mps": _r4(const["peak_speed_mps"])},
        "depends_on": [],
        "transition_condition": {"type": "pose_reached",
                                 "target_ref": last_step_pose_id},
    }
    motion_recovery = {
        "motion_id": f"MOT_{tag}_02_DECELERATE_STOP",
        "actor_id": character_id,
        "action_name": "walk_approach",
        "action_phase": "recovery",
        "sequence_index": 1,
        "start_time_sec": _r4(n_steps * step_dur),
        "end_time_sec": _r4(duration),
        "start_pose_id": last_step_pose_id,
        "end_pose_id": arrived_pose_id,
        "movement_direction": {"vector": direction,
                               "semantic": "decelerate_final_step_and_stop_before_target"},
        "curve": {"type": "ease_out"},
        "speed": {"profile": "decelerating",
                  "magnitude_mps": _r4(const["recovery_speed_mps"]),
                  "peak_mps": _r4(const["recovery_peak_mps"])},
        "depends_on": [motion_approach["motion_id"]],
        "transition_condition": {"type": "pose_reached",
                                 "target_ref": arrived_pose_id},
    }
    # Contact constraints: mot khoang 0.6s, chan tru luan phien L/R/L...
    contact_constraints: list[dict] = []
    for k in range(n_steps + 1):
        foot = "left_foot" if k % 2 == 0 else "right_foot"
        contact_constraints.append({
            "constraint_id": f"PHY_CNT_{tag}_{'L' if foot == 'left_foot' else 'R'}FOOT_{k:02d}",
            "body_part": foot,
            "target_object_id": floor_id,
            "start_time_sec": _r4(k * step_dur),
            "end_time_sec": _r4((k + 1) * step_dur),
            "lock_type": "no_slip",
            "max_slip_m": 0.01,
        })
    physics: dict = {
        "physics_level": const["physics_level"],
        "gravity": _gravity(float(const["max_torso_lean_deg"])),
        "collisions": {
            "prevent_interpenetration": True,
            "body_self_collision": True,
            "pairs": [{"actor_a": f"{character_id}:torso",
                       "actor_b": target_label,
                       "mode": "block",
                       "min_clearance_m": 0.05}],
        },
        "contact_constraints": contact_constraints,
        "momentum_conservation": _momentum(const),
        "secondary_motion": _secondary_motion(),
    }
    if target_label == "PROP_DOOR_01":
        end_root = root_at(distance)
        pivot_dx, pivot_dz = _rotate_lateral_forward(-0.45, 0.6, yaw_deg)
        physics["object_kinematics"] = [{
            "object_id": "PROP_DOOR_01",
            "joint_type": "revolute",
            "axis": {"x": 0.0, "y": 1.0, "z": 0.0},
            "pivot_point": _vec3(end_root["x"] + pivot_dx, 0.0,
                                 end_root["z"] + pivot_dz),
            "min_limit": 0,
            "max_limit": 105,
            "mass_kg": 22.0,
        }]
        props: list[dict] = [
            {"object_id": "PROP_DOOR_01",
             "initial_state": "closed_latched",
             "final_state": "closed_latched",
             "initial_angle_deg": 0, "final_angle_deg": 0},
            {"object_id": "PROP_DOOR_HANDLE_01",
             "initial_state": "neutral_horizontal",
             "final_state": "neutral_horizontal",
             "initial_angle_deg": 0, "final_angle_deg": 0},
        ]
    else:
        # Vat dich tinh (khong phai cua): khai joint co dinh [0, 0] cho
        # target + goc 0/0 trong props de Rule 3 kiem duoc (0 warning).
        # Pivot = diem dung truoc vat (end root): walk_segment khong
        # nhan position cua target nen khong the lay dung vi tri khao
        # sat cua prop; joint fixed chi khang dinh vat khong xoay
        # trong shot nay (pivot cua joint fixed khong duoc auditor /
        # compiler dung — chi pivot cua PROP_DOOR_01 revolute moi co
        # nghia). Vi tri that cua prop nam o props cua scene (merge
        # o composer), khong phai o day.
        end_root = root_at(distance)
        physics["object_kinematics"] = [
            _static_kinematics(target_label, end_root)]
        props = [{"object_id": target_label,
                  "initial_state": "unchanged",
                  "final_state": "unchanged",
                  "initial_angle_deg": 0, "final_angle_deg": 0}]
    return {"props": props, "pose_timeline": poses,
            "motion_timeline": [motion_approach, motion_recovery],
            "physics_constraints": physics, "duration_sec": _r4(duration)}


# ------------------------------------------------------------ sit_to_stand
def _compute_sit(params: dict, tag: str, character_id: str,
                 environment_id: str, template: dict) -> dict:
    """Dung len tu ghe: 3 phase lean_forward -> lift_off -> stabilize.

    PROVISIONAL - CHUA DO: xem ghi chu o template sit_to_stand.
    Cach chia phase (quy uoc, KHONG phai so do): tong 1.2 s chia deu
    3 phase x 0.4 s; torso chi dung hang so hien co (ngoi 10 do ->
    RISING 18 do -> dung 0 do; pose LIFTING giu 18 do vi than van
    nghieng khi nhac khoi ghe); cao do vai/khuyu/tay cua 2 pose giua
    deu lay dung bo RISING hien co (1.30/1.00/0.80); toc do 0.3/0.5
    m/s tai dung cho ca 3 phase (lean_forward + lift_off dung hang
    weight_transfer, stabilize dung hang preparation). Chan giu
    nguyen, root y luon 0.0. Ghe khai joint co dinh [0, 0] (xem
    ``_static_kinematics``); mass_kg ghe la GIA DINH chua do.

    Anh xa ten phase sang enum cua schema (motion-event.schema.json
    KHONG co lean_forward/lift_off/stabilize; pose.schema.json KHONG
    co posture "rising"): lean_forward -> action_phase
    "weight_transfer", lift_off -> "preparation", stabilize ->
    "recovery"; pose LIFTING dung posture "leaning_forward". Ten
    phase day du van nam trong motion_id (MOT_Sxx_01_LEAN_FORWARD /
    _02_LIFT_OFF / _03_STABILIZE) va semantic. Muon dung ten phase
    goc lam action_phase thi phai mo rong enum cua schema (ngoai
    pham vi buoc nay).
    """
    const = _constants(template)
    if "chair_position" not in params:
        raise TemplateError("sit_to_stand: thieu 'chair_position' (bat buoc)")
    chair_pos = _require_vec3(params["chair_position"], "chair_position")
    chair_id = params.get("chair_id", "PROP_CHAIR_01")
    if not isinstance(chair_id, str) or not chair_id:
        raise TemplateError(f"sit_to_stand: chair_id khong hop le: {chair_id!r}")
    duration = _require_number(
        params.get("duration_sec", float(const["duration_sec"])),
        "duration_sec")
    if duration <= 0:
        raise TemplateError(f"sit_to_stand: duration_sec phai > 0, nhan {duration}")
    stand_z = params.get("stand_target_z")
    if stand_z is None:
        stand_z = chair_pos["z"] + float(const["stand_forward_m"])
    stand_z = _require_number(stand_z, "stand_target_z")
    chair_x, chair_z = chair_pos["x"], chair_pos["z"]
    third = duration / 3.0
    lateral = float(const["foot_lateral_m"])
    floor_id = f"{environment_id}_FLOOR"
    # Chan giu nguyen vi tri trong suot qua trinh (khoi diem chua do).
    left_foot = {"x": _r4(chair_x - lateral), "y": 0.0, "z": _r4(stand_z)}
    right_foot = {"x": _r4(chair_x + lateral), "y": 0.0, "z": _r4(stand_z + 0.02)}
    seg_speed = abs(stand_z - chair_z) / duration if duration else 0.0
    # (root_z, torso_pitch, shoulder_y, elbow_y, hand_y, posture,
    #  weight, root_vel_z, summary)
    # 4 pose / 3 phase: SITTING -> LEANING -> LIFTING -> STANDING.
    # Root dich deu ve truoc (moi phase 1/3 quang duong); 2 pose giua
    # deu nghieng 18 do + dung bo cao do RISING hien co.
    third_z = (stand_z - chair_z) / 3.0
    stages = [
        (chair_z, float(const["sit_torso_pitch_deg"]), 1.15, 0.85, 0.70,
         "sitting", (0.5, 0.5), 0.0,
         "Seated on the chair; torso upright, feet planted, weight shared."),
        (chair_z + third_z, float(const["rise_torso_pitch_deg"]),
         1.30, 1.00, 0.80, "leaning_forward", (0.4, 0.6), seg_speed,
         "Leaning forward: torso pitches ~18 deg to shift weight over feet."),
        (chair_z + 2 * third_z, float(const["rise_torso_pitch_deg"]),
         1.30, 1.00, 0.80, "leaning_forward", (0.4, 0.6), seg_speed,
         "Lifting off: torso still leaned ~18 deg while rising off the chair."),
        (stand_z, 0, 1.42, 1.12, 0.86, "standing", (0.5, 0.5), 0.0,
         "Standing upright in front of the chair; weight evenly distributed."),
    ]
    suffixes = ("00_SITTING", "01_LEANING", "02_LIFTING", "03_STANDING")
    poses: list[dict] = []
    for idx, (root_z, torso_pitch, sh_y, el_y, hand_y, posture, weight,
              vel_z, summary) in enumerate(stages):
        root = {"x": _r4(chair_x), "y": 0.0, "z": _r4(root_z)}
        lean_active = (idx == 0)
        joints = {
            "right_shoulder": {
                "position": {"x": _r4(chair_x + 0.21), "y": _r4(sh_y),
                             "z": _r4(root_z)},
                "rotation": _euler(-5 if idx < 3 else 5, 0, -8),
                "state": "relaxed"},
            "right_elbow": {
                "position": {"x": _r4(chair_x + 0.25), "y": _r4(el_y),
                             "z": _r4(root_z + 0.02)},
                "rotation": _euler(35 if idx < 3 else 12, 0, 0),
                "state": "flexed" if idx < 3 else "relaxed"},
            "right_hand": {
                "position": {"x": _r4(chair_x + 0.28), "y": _r4(hand_y),
                             "z": _r4(root_z - 0.02)},
                "rotation": _euler(0, 0, 0),
                "state": "relaxed"},
            "left_foot": _foot_joint(left_foot, True, -4),
            "right_foot": _foot_joint(right_foot, True, 4),
        }
        contacts = [
            _foot_contact(f"CNT_{tag}_LFOOT_FLOOR", "left_foot", floor_id,
                          left_foot, True),
            _foot_contact(f"CNT_{tag}_RFOOT_FLOOR", "right_foot", floor_id,
                          right_foot, True),
            {"contact_id": f"CNT_{tag}_TORSO_CHAIR",
             "body_part": "torso",
             "target_object_id": chair_id,
             "contact_type": "lean",
             # Diem tiep xuc = vi tri ghe (Rule 1 cua auditor: contact
             # active phai nam trong 0.10 m cua prop position).
             "contact_point": dict(chair_pos),
             "active": lean_active},
        ]
        poses.append(_make_pose(
            f"POSE_{tag}_{suffixes[idx]}", character_id,
            _r4(idx * third) if idx < 3 else duration,
            root, 0, _vec3(0.0, 0.0, vel_z),
            posture, torso_pitch, 0, -2 if idx in (1, 2) else 0, 0,
            weight[0], weight[1], joints, contacts, chair_id,
            "neutral" if idx < 3 else "focused_neutral", summary))
    motion_lean = {
        "motion_id": f"MOT_{tag}_01_LEAN_FORWARD",
        "actor_id": character_id,
        "action_name": "sit_to_stand",
        "action_phase": "weight_transfer",  # phase lean_forward
        "sequence_index": 0,
        "start_time_sec": 0.0,
        "end_time_sec": _r4(third),
        "start_pose_id": poses[0]["pose_id"],
        "end_pose_id": poses[1]["pose_id"],
        "movement_direction": {"vector": {"x": 0.0, "y": 0.0, "z": 1.0},
                               "semantic": "shift_weight_forward_over_feet"},
        "curve": {"type": "ease_in_out"},
        "speed": {"profile": "bell_curve",
                  "magnitude_mps": _r4(const["weight_transfer_speed_mps"]),
                  "peak_mps": _r4(const["weight_transfer_peak_mps"])},
        "depends_on": [],
        "transition_condition": {"type": "pose_reached",
                                 "target_ref": poses[1]["pose_id"]},
    }
    motion_lift = {
        "motion_id": f"MOT_{tag}_02_LIFT_OFF",
        "actor_id": character_id,
        "action_name": "sit_to_stand",
        "action_phase": "preparation",  # phase lift_off
        "sequence_index": 1,
        "start_time_sec": _r4(third),
        "end_time_sec": _r4(2 * third),
        "start_pose_id": poses[1]["pose_id"],
        "end_pose_id": poses[2]["pose_id"],
        "movement_direction": {"vector": {"x": 0.0, "y": 0.0, "z": 1.0},
                               "semantic": "lift_off_chair_and_rise"},
        "curve": {"type": "ease_in_out"},
        "speed": {"profile": "bell_curve",
                  "magnitude_mps": _r4(const["weight_transfer_speed_mps"]),
                  "peak_mps": _r4(const["weight_transfer_peak_mps"])},
        "depends_on": [motion_lean["motion_id"]],
        "transition_condition": {"type": "pose_reached",
                                 "target_ref": poses[2]["pose_id"]},
    }
    motion_stabilize = {
        "motion_id": f"MOT_{tag}_03_STABILIZE",
        "actor_id": character_id,
        "action_name": "sit_to_stand",
        "action_phase": "recovery",  # phase stabilize
        "sequence_index": 2,
        "start_time_sec": _r4(2 * third),
        "end_time_sec": _r4(duration),
        "start_pose_id": poses[2]["pose_id"],
        "end_pose_id": poses[3]["pose_id"],
        "movement_direction": {"vector": {"x": 0.0, "y": 0.0, "z": 1.0},
                               "semantic": "rise_to_standing_and_settle"},
        "curve": {"type": "ease_out"},
        "speed": {"profile": "decelerating",
                  "magnitude_mps": _r4(const["preparation_speed_mps"]),
                  "peak_mps": _r4(const["preparation_peak_mps"])},
        "depends_on": [motion_lift["motion_id"]],
        "transition_condition": {"type": "pose_reached",
                                 "target_ref": poses[3]["pose_id"]},
    }
    physics = {
        "physics_level": const["physics_level"],
        "gravity": _gravity(float(const["max_torso_lean_deg"])),
        "collisions": {
            "prevent_interpenetration": True,
            "body_self_collision": True,
            "pairs": [{"actor_a": f"{character_id}:torso",
                       "actor_b": chair_id,
                       "mode": "block",
                       "min_clearance_m": 0.05}],
        },
        "contact_constraints": [
            {"constraint_id": f"PHY_CNT_{tag}_LFOOT_PLANTED",
             "body_part": "left_foot",
             "target_object_id": floor_id,
             "start_time_sec": 0.0, "end_time_sec": _r4(duration),
             "lock_type": "no_slip", "max_slip_m": 0.01},
            {"constraint_id": f"PHY_CNT_{tag}_RFOOT_PLANTED",
             "body_part": "right_foot",
             "target_object_id": floor_id,
             "start_time_sec": 0.0, "end_time_sec": _r4(duration),
             "lock_type": "no_slip", "max_slip_m": 0.01},
        ],
        "momentum_conservation": _momentum(const),
        "secondary_motion": _secondary_motion(),
    }
    # Ghe tinh trong shot: joint co dinh [0, 0] tai dung chair_position
    # + goc 0/0 trong props de Rule 3 kiem duoc (0 warning).
    physics["object_kinematics"] = [_static_kinematics(chair_id, chair_pos)]
    props = [{"object_id": chair_id,
              "initial_state": "occupied",
              "final_state": "vacant",
              "initial_angle_deg": 0, "final_angle_deg": 0,
              "position": dict(chair_pos)}]
    return {"props": props, "pose_timeline": poses,
            "motion_timeline": [motion_lean, motion_lift, motion_stabilize],
            "physics_constraints": physics, "duration_sec": _r4(duration)}


# ---------------------------------------------------------- reach_and_grasp
def _compute_reach(params: dict, tag: str, character_id: str,
                   environment_id: str, template: dict) -> dict:
    const = _constants(template)
    if "target_object_id" not in params:
        raise TemplateError("reach_and_grasp: thieu 'target_object_id'")
    if "target_position" not in params:
        raise TemplateError("reach_and_grasp: thieu 'target_position'")
    target_id = params["target_object_id"]
    if not isinstance(target_id, str) or not target_id:
        raise TemplateError(
            f"reach_and_grasp: target_object_id khong hop le: {target_id!r}")
    target_pos = _require_vec3(params["target_position"], "target_position")
    state_before = params.get("target_state_before", "neutral")
    state_after = params.get("target_state_after", "grasped")
    hand = params.get("hand", "right_hand")
    if hand != "right_hand":
        raise TemplateError(
            "reach_and_grasp: v1.4.0 chi ho tro tay phai (right_hand); "
            f"tay trai ({hand!r}) chua co du lieu do")
    grip_strength = _require_number(
        params.get("grip_strength", float(const["grip_strength"])),
        "grip_strength")
    if not 0.0 <= grip_strength <= 1.0:
        raise TemplateError(
            f"reach_and_grasp: grip_strength phai trong 0..1, nhan {grip_strength}")
    d1 = _require_number(
        params.get("duration_approach_sec",
                   float(const["duration_approach_sec"])),
        "duration_approach_sec")
    d2 = _require_number(
        params.get("duration_contact_sec",
                   float(const["duration_contact_sec"])),
        "duration_contact_sec")
    d3 = _require_number(
        params.get("duration_grip_sec", float(const["duration_grip_sec"])),
        "duration_grip_sec")
    for name, value in (("duration_approach_sec", d1),
                        ("duration_contact_sec", d2),
                        ("duration_grip_sec", d3)):
        if value <= 0:
            raise TemplateError(
                f"reach_and_grasp: {name} phai > 0, nhan {value}")
    t_approach, t_contact = d1, d1 + d2
    duration = d1 + d2 + d3
    is_handle = (target_id == "PROP_DOOR_HANDLE_01")
    floor_id = f"{environment_id}_FLOOR"
    hand_contact_id = (f"CNT_{tag}_RHAND_HANDLE" if is_handle
                       else f"CNT_{tag}_RHAND_TARGET")
    touch_strength = float(const["touch_grip_strength"])

    # Root dung cach dich 0.56 m ve -Z va lech -0.35 m ve -X (so lieu Shot 02:
    # root (0,0,1.0), tay nam (0.35,1.02,1.56)); yaw=0, mat +Z.
    root0 = {"x": _r4(target_pos["x"] - 0.35), "y": 0.0,
             "z": _r4(target_pos["z"] - 0.56)}
    left_foot = {"x": _r4(root0["x"] - 0.14), "y": 0.0, "z": _r4(root0["z"])}
    right_foot = {"x": _r4(root0["x"] + 0.14), "y": 0.0,
                  "z": _r4(root0["z"] + 0.02)}
    hand_rest = {"x": _r4(root0["x"] + 0.28), "y": 0.86,
                 "z": _r4(root0["z"] + 0.04)}
    hand_approach = {"x": _r4(target_pos["x"] - 0.01),
                     "y": _r4(target_pos["y"]),
                     "z": _r4(target_pos["z"] - 0.08)}

    def foot_contacts() -> list:
        return [
            _foot_contact(f"CNT_{tag}_LFOOT_FLOOR", "left_foot", floor_id,
                          left_foot, True),
            _foot_contact(f"CNT_{tag}_RFOOT_FLOOR", "right_foot", floor_id,
                          right_foot, True),
        ]

    def hand_contact(contact_type: str, strength: float,
                     surface: str) -> dict:
        return {
            "contact_id": hand_contact_id,
            "body_part": "right_hand",
            "target_object_id": target_id,
            "target_surface": surface,
            "contact_type": contact_type,
            "contact_point": dict(target_pos),
            "active": True,
            "grip_strength": _r4(strength),
        }

    # (root_dx, root_dz, root_yaw, torso_pitch, torso_yaw, head_pitch,
    #  head_yaw, shoulder_pitch, shoulder_yaw, shoulder_roll,
    #  shoulder_off, elbow_pitch, elbow_off, hand_rot, hand_state,
    #  shoulder_state, elbow_state, weight, vel, posture, summary)
    # shoulder_off / elbow_off: (lateral, y, forward) tuong doi root.
    stages = [
        (0.0, 0.0, 0, 0, 0, -4, 5,
         5, 0, -8, (0.21, 1.42, 0.0), 12, (0.25, 1.12, 0.02),
         (0, 0, 0), "relaxed", "relaxed", "relaxed",
         (0.5, 0.5), (0.0, 0.0, 0.0), "standing",
         "Standing square in front of the target, right arm at rest."),
        (0.02, 0.04, 4, 6, 8, -6, 8,
         38, 10, -5, (0.20, 1.41, 0.03), 28, (0.28, 1.15, 0.24),
         (-5, 0, -15), "pre_grip", "extended", "flexed",
         (0.45, 0.55), (0.04, 0.0, 0.08), "reaching",
         "Right arm extended forward with open pre-grip hand near target."),
        (0.02, 0.05, 5, 7, 9, -6, 8,
         44, 12, -4, (0.20, 1.41, 0.04), 22, (0.29, 1.14, 0.28),
         (0, 0, -20), "pre_grip", "extended", "flexed",
         (0.42, 0.58), (0.0, 0.0, 0.0), "reaching",
         "Right palm makes initial surface contact with the target."),
        (0.02, 0.05, 5, 7, 9, -6, 8,
         44, 12, -4, (0.20, 1.41, 0.04), 22, (0.29, 1.14, 0.28),
         (0, 0, -22), "closed_grip", "extended", "flexed",
         (0.42, 0.58), (0.0, 0.0, 0.0), "reaching",
         "Fingers firmly wrap around the target, locking grip."),
    ]
    hand_positions = [hand_rest, hand_approach, dict(target_pos),
                      dict(target_pos)]
    timestamps = [0.0, t_approach, t_contact, duration]
    suffixes = ("00_START", "01_APPROACH", "02_CONTACT", "03_GRIP")
    poses: list[dict] = []
    for idx, stage in enumerate(stages):
        (rdx, rdz, root_yaw, torso_pitch, torso_yaw, head_pitch, head_yaw,
         sh_pitch, sh_yaw, sh_roll, sh_off, el_pitch, el_off, hand_rot,
         hand_state, sh_state, el_state, weight, vel,
         posture, summary) = stage
        root = {"x": _r4(root0["x"] + rdx), "y": 0.0,
                "z": _r4(root0["z"] + rdz)}
        joints = {
            "right_shoulder": {
                "position": {"x": _r4(root["x"] + sh_off[0]),
                             "y": _r4(sh_off[1]),
                             "z": _r4(root["z"] + sh_off[2])},
                "rotation": _euler(sh_pitch, sh_yaw, sh_roll),
                "state": sh_state},
            "right_elbow": {
                "position": {"x": _r4(root["x"] + el_off[0]),
                             "y": _r4(el_off[1]),
                             "z": _r4(root["z"] + el_off[2])},
                "rotation": _euler(el_pitch, 0, 0),
                "state": el_state},
            "right_hand": {
                "position": dict(hand_positions[idx]),
                "rotation": _euler(hand_rot[0], hand_rot[1], hand_rot[2]),
                "state": hand_state},
            "left_foot": _foot_joint(left_foot, True, -4),
            "right_foot": _foot_joint(right_foot, True, 4),
        }
        contacts = foot_contacts()
        if idx == 2:
            contacts.append(hand_contact(
                "touch", touch_strength,
                "lever_top_surface" if is_handle else "contact_surface"))
        elif idx == 3:
            contacts.append(hand_contact(
                "grip", grip_strength,
                "lever_cylindrical_grip" if is_handle else "grip_surface"))
        poses.append(_make_pose(
            f"POSE_{tag}_{suffixes[idx]}", character_id, timestamps[idx],
            root, root_yaw, _vec3(vel[0], vel[1], vel[2]),
            posture, torso_pitch, torso_yaw, head_pitch, head_yaw,
            weight[0], weight[1], joints, contacts, target_id,
            "focused_neutral", summary))

    def _unit_vector(frm: dict, to: dict) -> dict:
        dx, dy, dz = (to["x"] - frm["x"], to["y"] - frm["y"],
                      to["z"] - frm["z"])
        mag = math.sqrt(dx * dx + dy * dy + dz * dz)
        if mag == 0:
            return {"x": 0.0, "y": 0.0, "z": 0.0}
        return _vec3(dx / mag, dy / mag, dz / mag)

    motion_approach = {
        "motion_id": f"MOT_{tag}_01_HAND_APPROACH",
        "actor_id": character_id,
        "action_name": "reach_and_grasp",
        "action_phase": "hand_approach",
        "sequence_index": 0,
        "start_time_sec": 0.0,
        "end_time_sec": _r4(t_approach),
        "start_pose_id": poses[0]["pose_id"],
        "end_pose_id": poses[1]["pose_id"],
        "movement_direction": {
            "vector": _unit_vector(hand_rest, hand_approach),
            "semantic": "forward_upward_towards_target"},
        "curve": {"type": "ease_in_out"},
        "speed": {"profile": "bell_curve",
                  "magnitude_mps": _r4(const["hand_approach_speed_mps"]),
                  "peak_mps": _r4(const["hand_approach_peak_mps"])},
        "depends_on": [],
        "transition_condition": {"type": "pose_reached",
                                 "target_ref": poses[1]["pose_id"]},
    }
    motion_contact = {
        "motion_id": f"MOT_{tag}_02_HAND_CONTACT",
        "actor_id": character_id,
        "action_name": "reach_and_grasp",
        "action_phase": "hand_contact",
        "sequence_index": 1,
        "start_time_sec": _r4(t_approach),
        "end_time_sec": _r4(t_contact),
        "start_pose_id": poses[1]["pose_id"],
        "end_pose_id": poses[2]["pose_id"],
        "movement_direction": {
            "vector": _unit_vector(hand_approach, target_pos),
            "semantic": "decelerate_into_target_surface"},
        "curve": {"type": "ease_out"},
        "speed": {"profile": "decelerating",
                  "magnitude_mps": _r4(const["hand_contact_speed_mps"]),
                  "peak_mps": _r4(const["hand_contact_peak_mps"])},
        "depends_on": [motion_approach["motion_id"]],
        "transition_condition": {"type": "contact_established",
                                 "target_ref": hand_contact_id},
    }
    motion_grip = {
        "motion_id": f"MOT_{tag}_03_GRIP",
        "actor_id": character_id,
        "action_name": "reach_and_grasp",
        "action_phase": "grip",
        "sequence_index": 2,
        "start_time_sec": _r4(t_contact),
        "end_time_sec": _r4(duration),
        "start_pose_id": poses[2]["pose_id"],
        "end_pose_id": poses[3]["pose_id"],
        "movement_direction": {"vector": {"x": 0.0, "y": 0.0, "z": 0.0},
                               "semantic": "fingers_close_around_target"},
        "curve": {"type": "ease_in"},
        "speed": {"profile": "hold", "magnitude_mps": 0.0},
        "depends_on": [motion_contact["motion_id"]],
        "transition_condition": {"type": "grip_locked",
                                 "target_ref": hand_contact_id,
                                 "threshold": _r4(grip_strength)},
        # Khong delta_angle_deg: vat chua xoay trong doan nay (xoay tay
        # nam thuoc doan handle_rotation tiep theo).
        "affected_objects": [{"object_id": target_id,
                              "state_before": state_before,
                              "state_after": state_after}],
    }
    pairs: list[dict] = [{
        "actor_a": f"{character_id}:right_hand",
        "actor_b": target_id,
        "mode": "contact_allowed",
        "min_clearance_m": 0.0,
        "friction_coefficient": _r4(const["hand_friction"]),
    }]
    kinematics: list[dict] = []
    props: list[dict] = [{
        "object_id": target_id,
        "initial_state": state_before,
        "final_state": state_after,
        "initial_angle_deg": 0, "final_angle_deg": 0,
        "position": dict(target_pos),
    }]
    if is_handle:
        # Tam giac cua tay nam Shot 02 (doi xung): pivot cua cua =
        # target - (0.80, 0, -0.04); goc cua giu 0 do trong doan nay.
        pivot = {"x": _r4(target_pos["x"] - 0.80), "y": 0.0,
                 "z": _r4(target_pos["z"] + 0.04)}
        props[0]["initial_angle_deg"] = 0
        props[0]["final_angle_deg"] = 0
        props.append({
            "object_id": "PROP_DOOR_01",
            "initial_state": "closed_latched",
            "final_state": "closed_latched",
            "initial_angle_deg": 0, "final_angle_deg": 0,
            "position": dict(pivot),
        })
        pairs.append({"actor_a": f"{character_id}:torso",
                      "actor_b": "PROP_DOOR_01",
                      "mode": "block", "min_clearance_m": 0.05})
        pairs.append({"actor_a": "PROP_DOOR_01",
                      "actor_b": "ENV_DOOR_FRAME_01",
                      "mode": "hinge_constrained",
                      "min_clearance_m": 0.002})
        kinematics = [
            {"object_id": "PROP_DOOR_HANDLE_01",
             "joint_type": "revolute",
             "axis": {"x": 0.0, "y": 0.0, "z": 1.0},
             "pivot_point": dict(target_pos),
             "min_limit": -45, "max_limit": 0, "mass_kg": 0.4,
             "latch_release_angle_deg": -35},
            {"object_id": "PROP_DOOR_01",
             "joint_type": "revolute",
             "axis": {"x": 0.0, "y": 1.0, "z": 0.0},
             "pivot_point": dict(pivot),
             "min_limit": 0, "max_limit": 105, "mass_kg": 22.0},
        ]
    physics: dict = {
        "physics_level": const["physics_level"],
        "gravity": _gravity(float(const["max_torso_lean_deg"])),
        "collisions": {
            "prevent_interpenetration": True,
            "body_self_collision": True,
            "pairs": pairs,
        },
        "contact_constraints": [
            {"constraint_id": f"PHY_CNT_{tag}_RFOOT_PLANTED",
             "body_part": "right_foot",
             "target_object_id": floor_id,
             "start_time_sec": 0.0, "end_time_sec": _r4(duration),
             "lock_type": "no_slip", "max_slip_m": 0.01},
            {"constraint_id": f"PHY_CNT_{tag}_LFOOT_PLANTED",
             "body_part": "left_foot",
             "target_object_id": floor_id,
             "start_time_sec": 0.0, "end_time_sec": _r4(duration),
             "lock_type": "no_slip", "max_slip_m": 0.01},
            {"constraint_id": f"PHY_CNT_{tag}_RHAND_HINGE",
             "body_part": "right_hand",
             "target_object_id": target_id,
             "start_time_sec": _r4(t_contact), "end_time_sec": _r4(duration),
             "lock_type": "hinge_follow",
             "max_slip_m": _r4(const["hand_max_slip_m"])},
            {"constraint_id": f"PHY_CNT_{tag}_RHAND_GRIP",
             "body_part": "right_hand",
             "target_object_id": target_id,
             "start_time_sec": _r4(t_contact), "end_time_sec": _r4(duration),
             "lock_type": "magnetic_grip",
             "max_slip_m": _r4(const["hand_max_slip_m"])},
        ],
        "momentum_conservation": _momentum(const),
        "secondary_motion": _secondary_motion(),
    }
    if not is_handle:
        # Vat dich tinh (khong phai tay nam): khai joint co dinh [0, 0]
        # tai dung target_position + goc 0/0 trong props de Rule 3 kiem
        # duoc (0 warning). Sau grip van giu fixed [0, 0]: blueprint
        # khong co position timeline cho prop va khong co delta_angle_deg
        # cho vat — quy dao tay sau grip KHONG duoc mo hinh o day.
        kinematics = [_static_kinematics(target_id, target_pos)]
    physics["object_kinematics"] = kinematics
    return {"props": props, "pose_timeline": poses,
            "motion_timeline": [motion_approach, motion_contact, motion_grip],
            "physics_constraints": physics, "duration_sec": _r4(duration)}


_COMPUTE = {
    "walk_segment": _compute_walk,
    "sit_to_stand": _compute_sit,
    "reach_and_grasp": _compute_reach,
}


# ------------------------------------------------------------ build wrapper
def build_blueprint(template_name: str, params: dict, shot_id: str,
                    scene_id: str | None = None,
                    duration_sec: float | None = None, fps: int = 24,
                    character_id: str = "CHAR_PROTAGONIST_01",
                    asset_version: str = "v1.0.0",
                    environment_id: str = "ENV_OFFICE_HALLWAY_01",
                    template_dir=None) -> dict:
    """Boc mot template da render thanh blueprint day du (schema 1.1.0).

    Tra dict, khong ghi file. Validation block: pending + 5 rules true +
    human_review_required true (nhu template moi / bootstrap).
    """
    if template_name not in _COMPUTE:
        raise TemplateError(
            f"template khong ho tro build_blueprint: {template_name!r}")
    if not isinstance(params, dict):
        raise TemplateError("params phai la dict")
    extra = set(params) - TEMPLATE_USER_PARAMS[template_name]
    if extra:
        raise TemplateError(
            f"template {template_name}: tham so thua: {sorted(extra)}")
    scene_num, _ = _parse_shot_id(shot_id)
    if scene_id is None:
        scene_id = f"SCENE_{scene_num}"
    elif not isinstance(scene_id, str) or not SCENE_ID_RE.match(scene_id):
        raise TemplateError(f"scene_id sai pattern: {scene_id!r}")
    if fps not in VALID_FPS:
        raise TemplateError(f"fps phai la mot trong {VALID_FPS}, nhan {fps!r}")
    if not isinstance(character_id, str) or not CHARACTER_ID_RE.match(character_id):
        raise TemplateError(f"character_id sai pattern: {character_id!r}")
    if not isinstance(environment_id, str) or not ENVIRONMENT_ID_RE.match(environment_id):
        raise TemplateError(f"environment_id sai pattern: {environment_id!r}")
    if not isinstance(asset_version, str) or not asset_version:
        raise TemplateError("asset_version phai la chuoi khong rong")
    template = load_template(template_name, template_dir)
    tag = _shot_tag(shot_id)
    computed = _COMPUTE[template_name](
        params, tag, character_id, environment_id, template)
    if duration_sec is not None:
        duration_sec = _require_number(duration_sec, "duration_sec")
        if duration_sec <= 0:
            raise TemplateError(
                f"duration_sec phai > 0, nhan {duration_sec}")
        if abs(duration_sec - computed["duration_sec"]) > 1e-9:
            raise TemplateError(
                "duration_sec khong khop thoi gian template tinh duoc "
                f"({computed['duration_sec']}s): nhan {duration_sec}")
    duration = computed["duration_sec"]
    fragment = render_template(
        template_name,
        {"props": computed["props"],
         "pose_timeline": computed["pose_timeline"],
         "motion_timeline": computed["motion_timeline"],
         "physics_constraints": computed["physics_constraints"]},
        template_dir)
    blueprint_id = f"MB_{shot_id}"
    if not BLUEPRINT_ID_RE.match(blueprint_id):
        raise TemplateError(f"blueprint_id sai pattern: {blueprint_id!r}")
    return {
        "schema_version": SCHEMA_VERSION,
        "blueprint_id": blueprint_id,
        "metadata": {
            "shot_id": shot_id,
            "scene_id": scene_id,
            "duration_sec": duration,
            "fps": fps,
            "characters": [{"character_id": character_id,
                            "asset_version": asset_version,
                            "role": "primary"}],
            "environment_id": environment_id,
            "environment_state": {
                "lighting_preset": fragment.get(
                    "lighting_preset", "indoor_neutral_daylight"),
                "time_of_day": fragment.get("time_of_day", "morning"),
                "props": fragment["props"],
            },
            "camera_context": fragment["camera_context"],
            "continuity_type": fragment.get("continuity_type", "continuous"),
        },
        "pose_timeline": fragment["pose_timeline"],
        "motion_timeline": fragment["motion_timeline"],
        "physics_constraints": fragment["physics_constraints"],
        "validation": {
            "static_status": "pending",
            "visual_status": "pending",
            "physical_status": "pending",
            "rules": {
                "require_monotonic_timestamps": True,
                "require_valid_pose_refs": True,
                "require_contact_before_object_motion": True,
                "disallow_unconstrained_penetration": True,
                "require_human_approval_on_critical": True,
            },
            "issues": [],
            "human_review_required": True,
        },
    }


def build_walk_segment(*, shot_id: str, distance_m: float,
                       start_x: float = 0.0, start_z: float = 0.0,
                       yaw_deg: float = 0.0,
                       target_label: str = "PROP_DOOR_01",
                       scene_id: str | None = None,
                       duration_sec: float | None = None, fps: int = 24,
                       character_id: str = "CHAR_PROTAGONIST_01",
                       asset_version: str = "v1.0.0",
                       environment_id: str = "ENV_OFFICE_HALLWAY_01",
                       template_dir=None) -> dict:
    """Blueprint doan di bo (xem ``walk_segment.template.json``)."""
    return build_blueprint(
        "walk_segment",
        {"distance_m": distance_m, "start_x": start_x, "start_z": start_z,
         "yaw_deg": yaw_deg, "target_label": target_label},
        shot_id, scene_id=scene_id, duration_sec=duration_sec, fps=fps,
        character_id=character_id, asset_version=asset_version,
        environment_id=environment_id, template_dir=template_dir)


def build_sit_to_stand(*, shot_id: str, chair_position: dict | None = None,
                       chair_id: str = "PROP_CHAIR_01",
                       stand_target_z: float | None = None,
                       duration_sec: float = 1.2,
                       scene_id: str | None = None,
                       fps: int = 24,
                       character_id: str = "CHAR_PROTAGONIST_01",
                       asset_version: str = "v1.0.0",
                       environment_id: str = "ENV_OFFICE_HALLWAY_01",
                       template_dir=None) -> dict:
    """Blueprint dung len tu ghe.

    PROVISIONAL - CHUA DO: moi hang so ngoi-dung la khoi diem chua do
    (xem ``sit_to_stand.template.json``).
    """
    params: dict = {"chair_id": chair_id, "duration_sec": duration_sec}
    if chair_position is not None:
        params["chair_position"] = chair_position
    if stand_target_z is not None:
        params["stand_target_z"] = stand_target_z
    return build_blueprint(
        "sit_to_stand", params, shot_id, scene_id=scene_id, fps=fps,
        character_id=character_id, asset_version=asset_version,
        environment_id=environment_id, template_dir=template_dir)


def build_reach_and_grasp(*, shot_id: str,
                          target_object_id: str | None = None,
                          target_position: dict | None = None,
                          target_state_before: str = "neutral",
                          target_state_after: str = "grasped",
                          hand: str = "right_hand",
                          duration_approach_sec: float = 0.5,
                          duration_contact_sec: float = 0.2,
                          duration_grip_sec: float = 0.25,
                          grip_strength: float = 0.85,
                          scene_id: str | None = None,
                          fps: int = 24,
                          character_id: str = "CHAR_PROTAGONIST_01",
                          asset_version: str = "v1.0.0",
                          environment_id: str = "ENV_OFFICE_HALLWAY_01",
                          template_dir=None) -> dict:
    """Blueprint voi tay toi va nam lay vat (chi tay phai)."""
    params: dict = {
        "target_state_before": target_state_before,
        "target_state_after": target_state_after,
        "hand": hand,
        "duration_approach_sec": duration_approach_sec,
        "duration_contact_sec": duration_contact_sec,
        "duration_grip_sec": duration_grip_sec,
        "grip_strength": grip_strength,
    }
    if target_object_id is not None:
        params["target_object_id"] = target_object_id
    if target_position is not None:
        params["target_position"] = target_position
    return build_blueprint(
        "reach_and_grasp", params, shot_id, scene_id=scene_id, fps=fps,
        character_id=character_id, asset_version=asset_version,
        environment_id=environment_id, template_dir=template_dir)
