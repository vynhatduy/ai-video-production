#!/usr/bin/env python3
"""Scene Composer: ghep nhieu template motion-library thanh mot scene lien tuc.

Doc mot file ``scene-script.json`` (xem ``composer/examples/``) va sinh ra
mot blueprint cho moi shot, roi chay toan bo chuoi qua
``pipeline/orchestrate_sequence.orchestrate`` (validate -> audit ->
handoff -> compile -> manifest). Composer KHONG viet lai logic nao trong
orchestrate: no chi chuan bi blueprint dung lien tuc roi goi orchestrate.

API public:
    compose_scene(script_path, output_dir=None, model="both") -> dict
        Tra manifest giong ``orchestrate()``. ``output_dir`` mac dinh
        ``composer/output``. Raise ``ComposerError`` khi script sai hoac
        khi hai shot khong noi lien tuc duoc; de ``OrchestrationError``
        cua orchestrate truyen thang khi validate/audit/handoff that bai
        (manifest FAIL van duoc ghi ra output_dir).

Cach xu ly pose START cua template so voi handoff (doc code that)
------------------------------------------------------------------
``motion-library/library_loader.py`` sinh pose START TUYET DOI theo
params, khong phai tuong doi theo shot truoc:

- walk_segment: root START = (start_x, 0, start_z), huong yaw_deg;
  cac pose sau di doc (sin yaw, 0, cos yaw). Khop tay/chan duoc tinh
  tu root qua ``_point_from_root`` (xoay theo yaw).
- sit_to_stand: root START = (chair_x, 0, chair_z), yaw cung 0;
  chan giu nguyen, torso nghi 18 do khi RISING (PROVISIONAL).
- reach_and_grasp: root START = target - (0.35, 0, 0.56) (hang so
  ``root_to_target_offset`` trong template), yaw cung 0; tay nghi
  (root + 0.28, 0.86, root + 0.04).

Vi the pose START template LUON lech handoff start pose o khop/tu the
(vi du: cuoi sit_to_stand dang dung thang, tay nghi; con START cua walk
la giua-buoc-di, tay danh, van toc 1.1 m/s). Chi suy params khong du.
Composer lam 3 lop, theo thu tu nay:

1. SUY PARAMS TU HANDOFF truoc khi goi ``build_blueprint`` (de root
   START template trung root handoff ngay tu dau):
   - walk: start_x/start_z = root handoff; yaw_deg = yaw handoff.
     Neu script co dien start_* cho shot N+1 thi composer GHI DE
     bang handoff (khong bao loi), vi start_* thuoc ve trang thai
     noi tiep, khong phai y dinh tac gia.
   - reach: target_position la vat CO DINH trong world nen lay tu
     script, khong suy tu handoff. Root START duoc loader tinh tu
     target; script phai tu xep hinh hoc sao cho walk ket thuc dung
     tai root do (vi du mau: cup z=3.2 -> root z=2.64).
   - sit: chair_position la vat CO DINH, lay tu script; khong suy.
2. DICH CHUYEN DELTA (chi sai so du): neu root START template van
   lech root handoff mot doan nho (<= 0.05 m ngang, <= 5 do yaw -
   dung nguong ``HANDOFF_POSITION_TOLERANCE_M`` cua auditor), dich
   chuyen CUNG (rigid transform: xoay quanh root START template theo
   dyaw roi tinh tien ve root handoff) toan bo pose (root, joints,
   contact_point), props position, kinematics pivot va vector huong
   cua motion. Nhu vay pose 1..n khong nhay coc so voi pose 0, va
   contact tay-vat van khop vi prop dich cung pose. Lech LON HON
   nguong thi RAISE ``ComposerError`` (hinh hoc script sai: sua
   quang duong walk / vi tri ghe / vi tri coc) thay vi am tham doi
   vat co dinh trong world. Rieng sit_to_stand khong duoc dich:
   ghe co dinh, root START phai trung ghe; lech la loi script.
3. GHI DE POSE[0] bang handoff start pose (lay qua skeleton cua
   ``bootstrap_next_blueprint``), dong thoi sua moi motion nao
   tro toi pose_id cu cua pose[0] sang pose_id moi (can cho
   sit_to_stand: pose START template la ``POSE_Sxx_00_SITTING``
   trong khi handoff dat ``POSE_Sxx_00_START``). Sau buoc nay
   ``verify_handoff`` strict (full-dict equality) phai dung.

``bootstrap_next_blueprint`` mac dinh YEU (luon M3, collisions.pairs
[], contact_constraints [], camera static, end pose placeholder =
start pose) nen composer CHI lay tu skeleton ``pose_timeline[0]``
(start pose) va ``source_handoff_id``; toan bo pose/motion/physics/
camera lay tu blueprint template (da ghi de), khong bao gio de
blueprint mat rang buoc va cham hay contact constraint.

Props: props cap scene la trang thai ban dau cua world. Shot 1 nhan
props scene (template thang neu trung object). Shot N+1 nhan props
tu handoff (final -> initial): prop nao template da co thi giu
final_state/position cua template, chi sua initial_state/goc theo
handoff; prop nao template khong co thi mang sang nguyen dang
bootstrap (final_state = initial_state). Vi tri prop mau thuan
(lech > 0.05 m, tuc vuot sai so dich chuyen) thi raise.

Camera: template -> scene camera -> shot camera (ghi de tung lop);
continuity_type lay tu script cho moi shot.
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import math
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = REPO / "composer" / "output"

LOADER_PATH = REPO / "motion-library" / "library_loader.py"
TRANSFORMER_PATH = REPO / "continuity-engine" / "handoff_transformer.py"
ORCHESTRATOR_PATH = REPO / "pipeline" / "orchestrate_sequence.py"

__all__ = ["ComposerError", "compose_scene"]

SHOT_ID_RE = re.compile(r"^SCENE_(\d{3})_SHOT_(\d{3})$")
SCENE_ID_RE = re.compile(r"^SCENE_[0-9]{3}$")
CHARACTER_ID_RE = re.compile(r"^CHAR_[A-Z0-9_]+$")
ENVIRONMENT_ID_RE = re.compile(r"^ENV_[A-Z0-9_]+$")
VALID_FPS = (24, 25, 30, 60)
VALID_CONTINUITY_TYPES = ("continuous", "matching", "time_jump",
                          "location_change")
VALID_MODELS = ("kling", "wan", "both")
CAMERA_KEYS = ("shot_size", "angle", "movement", "lens_mm")
CAMERA_ENUMS = {
    "shot_size": ("extreme_close_up", "close_up", "medium_close_up",
                  "medium_shot", "medium_wide", "wide_shot"),
    "angle": ("eye_level", "low_angle", "high_angle", "over_shoulder"),
    "movement": ("static", "pan", "tilt", "dolly_in", "dolly_out",
                 "tracking"),
}
VALID_TRANSITION_TYPES = ("cut", "cross_dissolve", "fade_black")
B_ROLL_ELIGIBLE_TEMPLATES = ("reach_and_grasp",)
B_ROLL_CAMERA = {
    "shot_size": "extreme_close_up",
    "angle": "eye_level",
    "movement": "static",
    "lens_mm": 85,
}

# Nguong dich chuyen delta: dung HANDOFF_POSITION_TOLERANCE_M (0.05 m)
# cua physics auditor; yaw tuong duong (~0.05 m o tay voi 0.56 m).
MAX_DELTA_M = 0.05
MAX_DELTA_YAW_DEG = 5.0
_EPS = 1e-9


class ComposerError(ValueError):
    """Script sai hoac hai shot khong noi lien tuc duoc."""


_MODULES: dict[str, object] = {}


def _load_module(name: str, path: Path):
    if name in _MODULES:
        return _MODULES[name]
    if not path.is_file():
        raise ComposerError(f"khong tim thay module: {path}")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _MODULES[name] = module
    return module


def _modules():
    return {
        "loader": _load_module("composer_library_loader", LOADER_PATH),
        "transformer": _load_module("composer_handoff_transformer",
                                    TRANSFORMER_PATH),
        "orchestrator": _load_module("composer_orchestrate_sequence",
                                     ORCHESTRATOR_PATH),
    }


# ---------------------------------------------------------------- helpers
def _r4(value: float) -> float:
    return round(float(value), 4)


def _norm_yaw_deg(yaw: float) -> float:
    """Chuan hoa goc ve [-180, 180)."""
    return (float(yaw) + 180.0) % 360.0 - 180.0


def _require_number(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ComposerError(f"{name}: can so, nhan {value!r}")
    return float(value)


def _require_vec3(value, name: str) -> dict:
    if (not isinstance(value, dict)
            or not all(k in value for k in ("x", "y", "z"))):
        raise ComposerError(
            f"{name}: can dict {{x, y, z}}, nhan {value!r}")
    return {"x": _require_number(value["x"], f"{name}.x"),
            "y": _require_number(value["y"], f"{name}.y"),
            "z": _require_number(value["z"], f"{name}.z")}


def _dist3(a: dict, b: dict) -> float:
    return math.sqrt(sum((float(a[k]) - float(b[k])) ** 2
                         for k in ("x", "y", "z")))


def _validate_camera_partial(camera, where: str) -> None:
    if not isinstance(camera, dict):
        raise ComposerError(f"{where}: camera phai la dict, nhan {camera!r}")
    for key in camera:
        if key not in CAMERA_KEYS:
            raise ComposerError(f"{where}: camera co key la: {key!r}")
    for key, allowed in CAMERA_ENUMS.items():
        if key in camera and camera[key] not in allowed:
            raise ComposerError(
                f"{where}: camera.{key}={camera[key]!r} khong hop le "
                f"(cho phep: {list(allowed)})")
    if "lens_mm" in camera:
        lens = _require_number(camera["lens_mm"], f"{where}: lens_mm")
        if lens <= 0:
            raise ComposerError(f"{where}: lens_mm phai > 0, nhan {lens}")


def _resolve_camera(template_camera, scene_camera, shot_camera) -> dict:
    """Template -> scene camera -> shot camera (ghi de tung lop)."""
    merged = dict(template_camera or {})
    for camera in (scene_camera, shot_camera):
        if camera:
            merged.update(camera)
    for key in ("shot_size", "angle", "movement"):
        if key not in merged:
            raise ComposerError(
                f"camera thieu {key!r} (template + scene + shot)")
    _validate_camera_partial(merged, "camera")
    return merged


# ---------------------------------------------------------- script check
def _validate_script(script: dict, loader) -> dict:
    if not isinstance(script, dict):
        raise ComposerError("script phai la JSON object")
    for field in ("script_version", "scene_id", "scene_name",
                  "environment_id", "fps", "character_id",
                  "asset_version", "continuity_type", "shots"):
        if field not in script:
            raise ComposerError(f"script thieu field bat buoc: {field!r}")
    if script["script_version"] != "1.0":
        raise ComposerError(
            "script_version khong ho tro: "
            f"{script['script_version']!r} (chi ho tro '1.0')")
    scene_id = script["scene_id"]
    if not isinstance(scene_id, str) or not SCENE_ID_RE.match(scene_id):
        raise ComposerError(
            f"scene_id {scene_id!r} khong khop SCENE_<nnn>")
    if not isinstance(script["scene_name"], str) or not script["scene_name"]:
        raise ComposerError("scene_name phai la chuoi khong rong")
    env_id = script["environment_id"]
    if not isinstance(env_id, str) or not ENVIRONMENT_ID_RE.match(env_id):
        raise ComposerError(
            f"environment_id {env_id!r} khong khop ENV_<...>")
    if script["fps"] not in VALID_FPS:
        raise ComposerError(
            f"fps phai la mot trong {VALID_FPS}, nhan {script['fps']!r}")
    char_id = script["character_id"]
    if not isinstance(char_id, str) or not CHARACTER_ID_RE.match(char_id):
        raise ComposerError(
            f"character_id {char_id!r} khong khop CHAR_<...>")
    if (not isinstance(script["asset_version"], str)
            or not script["asset_version"]):
        raise ComposerError("asset_version phai la chuoi khong rong")
    if script["continuity_type"] not in VALID_CONTINUITY_TYPES:
        raise ComposerError(
            f"continuity_type {script['continuity_type']!r} khong hop le "
            f"(cho phep: {list(VALID_CONTINUITY_TYPES)})")
    if "camera" in script and script["camera"] is not None:
        _validate_camera_partial(script["camera"], "camera cap scene")
    if "auto_b_roll" in script and not isinstance(script["auto_b_roll"], bool):
        raise ComposerError("auto_b_roll cap scene phai la boolean")
    scene_props = script.get("props") or []
    if not isinstance(scene_props, list):
        raise ComposerError("props cap scene phai la list")
    seen_props: set[str] = set()
    for prop in scene_props:
        if not isinstance(prop, dict):
            raise ComposerError(f"prop cap scene phai la dict: {prop!r}")
        oid = prop.get("object_id")
        if not isinstance(oid, str) or not oid:
            raise ComposerError(f"prop thieu object_id hop le: {prop!r}")
        if oid in seen_props:
            raise ComposerError(
                f"prop {oid!r} lap lai o props cap scene")
        seen_props.add(oid)
        if (not isinstance(prop.get("initial_state"), str)
                or not prop["initial_state"]):
            raise ComposerError(
                f"prop {oid!r} thieu initial_state hop le")
        if "position" in prop:
            _require_vec3(prop["position"], f"props.{oid}.position")
    props_by_id = {p["object_id"]: p for p in scene_props}
    shots = script["shots"]
    if not isinstance(shots, list) or not shots:
        raise ComposerError("shots phai la list khong rong")
    available = set(loader.list_templates())
    prev_num: int | None = None
    seen_shots: set[str] = set()
    for shot in shots:
        if not isinstance(shot, dict):
            raise ComposerError(f"shot phai la dict: {shot!r}")
        for field in ("shot_id", "template", "params"):
            if field not in shot:
                raise ComposerError(
                    f"shot thieu field bat buoc: {field!r} (shot: {shot!r})")
        shot_id = shot["shot_id"]
        match = SHOT_ID_RE.match(shot_id) if isinstance(shot_id, str) else None
        if not match:
            raise ComposerError(
                f"shot_id {shot_id!r} khong khop SCENE_<nnn>_SHOT_<nnn>")
        if f"SCENE_{match.group(1)}" != scene_id:
            raise ComposerError(
                f"shot_id {shot_id!r} khong thuoc scene {scene_id}")
        if shot_id in seen_shots:
            raise ComposerError(f"shot_id lap lai: {shot_id!r}")
        seen_shots.add(shot_id)
        num = int(match.group(2))
        if prev_num is not None and num <= prev_num:
            raise ComposerError(
                "shot_id phai tang dan theo thu tu trong script: "
                f"{shot_id!r} dung sau SHOT_{prev_num:03d}")
        prev_num = num
        if "auto_b_roll" in shot and not isinstance(shot["auto_b_roll"], bool):
            raise ComposerError(f"{shot_id}: auto_b_roll phai la boolean")
        if "transition" in shot and shot["transition"] is not None:
            tr = shot["transition"]
            if not isinstance(tr, dict):
                raise ComposerError(f"{shot_id}: transition phai la dict")
            tr_type = tr.get("type", "cut")
            if tr_type not in VALID_TRANSITION_TYPES:
                raise ComposerError(
                    f"{shot_id}: transition.type={tr_type!r} khong hop le "
                    f"(cho phep: {list(VALID_TRANSITION_TYPES)})")
            if "duration_sec" in tr:
                dur = _require_number(tr["duration_sec"], f"{shot_id}: transition.duration_sec")
                if dur < 0:
                    raise ComposerError(f"{shot_id}: transition.duration_sec phai >= 0")
        template = shot["template"]
        if template not in available:
            raise ComposerError(
                f"{shot_id}: template khong ton tai: {template!r} "
                f"(co san: {sorted(available)})")
        if template not in loader.TEMPLATE_USER_PARAMS:
            raise ComposerError(
                f"{shot_id}: template {template!r} khong build duoc "
                "thanh blueprint")
        params = shot["params"]
        if not isinstance(params, dict):
            raise ComposerError(f"{shot_id}: params phai la dict")
        allowed_params = loader.TEMPLATE_USER_PARAMS[template]
        extra = set(params) - allowed_params
        if extra:
            raise ComposerError(
                f"{shot_id}: params thua cho template {template}: "
                f"{sorted(extra)}")
        raw = loader.load_template(template)
        for pname, spec in (raw.get("parameters") or {}).items():
            if isinstance(spec, dict) and spec.get("required") \
                    and pname not in params:
                raise ComposerError(
                    f"{shot_id}: thieu param bat buoc {pname!r} "
                    f"cho template {template}")
        if "camera" in shot and shot["camera"] is not None:
            _validate_camera_partial(shot["camera"],
                                     f"camera cua {shot_id}")
        # Vat co dinh trong world: vi tri o params phai khop scene props.
        if template == "sit_to_stand":
            chair_id = params.get("chair_id", "PROP_CHAIR_01")
            scene_prop = props_by_id.get(chair_id)
            if (scene_prop is not None and "position" in scene_prop
                    and "chair_position" in params):
                if _dist3(scene_prop["position"],
                           params["chair_position"]) > 1e-4:
                    raise ComposerError(
                        f"{shot_id}: chair_position {params['chair_position']!r} "
                        f"mau thuan vi tri ghe o scene props "
                        f"{scene_prop['position']!r}")
        if template == "reach_and_grasp":
            target_id = params.get("target_object_id")
            scene_prop = props_by_id.get(target_id) if target_id else None
            if (scene_prop is not None and "position" in scene_prop
                    and "target_position" in params):
                if _dist3(scene_prop["position"],
                           params["target_position"]) > 1e-4:
                    raise ComposerError(
                        f"{shot_id}: target_position "
                        f"{params['target_position']!r} mau thuan vi tri "
                        f"{target_id} o scene props "
                        f"{scene_prop['position']!r}")
    return script


# ------------------------------------------------- params tu handoff
def _derive_params(template: str, params: dict, handoff: dict,
                   loader) -> tuple[dict, bool]:
    """Suy params start tu handoff. Tra (params, allow_shift).

    walk: start_x/start_z/yaw lay tu root handoff (ghi de script).
    sit: khong suy (ghe co dinh); chi kiem tra root handoff dang o ghe.
    reach: target co dinh lay tu script; chi kiem tra yaw (root loader
    tinh tu target, lech root xu ly o buoc delta-shift).
    """
    params = dict(params)
    root = handoff["start_pose"]["root"]
    pos = root["position"]
    yaw = float(root["orientation"]["yaw"])
    if template == "walk_segment":
        params["start_x"] = pos["x"]
        params["start_z"] = pos["z"]
        params["yaw_deg"] = yaw
        return params, True
    if template == "turn_and_look":
        params["start_x"] = pos["x"]
        params["start_z"] = pos["z"]
        params["start_yaw_deg"] = yaw
        return params, True
    if template == "dialogue_exchange":
        params["start_x"] = pos["x"]
        params["start_z"] = pos["z"]
        params["yaw_deg"] = yaw
        return params, True
    if template == "sit_to_stand":
        chair = params["chair_position"]
        if (abs(float(pos["x"]) - float(chair["x"])) > MAX_DELTA_M
                or abs(float(pos["z"]) - float(chair["z"])) > MAX_DELTA_M):
            raise ComposerError(
                "sit_to_stand: root handoff "
                f"({pos['x']}, {pos['z']}) khong o ghe "
                f"({chair['x']}, {chair['z']}): nhan vat chua toi ghe, "
                "khong the bat dau ngoi-dung o day")
        if abs(_norm_yaw_deg(yaw)) > MAX_DELTA_YAW_DEG:
            raise ComposerError(
                "sit_to_stand: loader cung yaw=0, khong the hien duoc "
                f"yaw handoff {yaw} do")
        return params, False
    if template == "reach_and_grasp":
        if abs(_norm_yaw_deg(yaw)) > MAX_DELTA_YAW_DEG:
            raise ComposerError(
                "reach_and_grasp: loader cung yaw=0 o pose START, "
                f"khong the hien duoc yaw handoff {yaw} do")
        return params, True
    return params, True


# ------------------------------------------------------- delta-shift
def _rotate_xz(x: float, z: float, phi_deg: float) -> tuple[float, float]:
    """Xoay vector (x, z) quanh +Y mot goc phi (cung chieu auditor)."""
    phi = math.radians(float(phi_deg))
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    return (x * cos_p + z * sin_p, -x * sin_p + z * cos_p)


def _shift_point(point: dict, origin: dict, target: dict,
                 dyaw: float, dy: float) -> dict:
    rx, rz = _rotate_xz(float(point["x"]) - float(origin["x"]),
                        float(point["z"]) - float(origin["z"]), dyaw)
    return {"x": _r4(float(target["x"]) + rx),
            "y": _r4(float(point["y"]) + dy),
            "z": _r4(float(target["z"]) + rz)}


def _apply_delta_shift(blueprint: dict, handoff_start_pose: dict,
                       allow_shift: bool) -> float:
    """Dich template blueprint ve root handoff (sai so du moi dich).

    Tra do dich ngang (m). Khong dich khi delta ~ 0. Raise khi vuot
    nguong hoac khi template khong cho phep dich (sit_to_stand).
    """
    poses = blueprint["pose_timeline"]
    tpl_start = min(poses, key=lambda p: p["timestamp_sec"])
    tpl_pos = tpl_start["root"]["position"]
    tpl_yaw = float(tpl_start["root"]["orientation"]["yaw"])
    hf_pos = handoff_start_pose["root"]["position"]
    hf_yaw = float(handoff_start_pose["root"]["orientation"]["yaw"])
    dx = float(hf_pos["x"]) - float(tpl_pos["x"])
    dy = float(hf_pos["y"]) - float(tpl_pos["y"])
    dz = float(hf_pos["z"]) - float(tpl_pos["z"])
    dyaw = _norm_yaw_deg(hf_yaw - tpl_yaw)
    delta_m = math.sqrt(dx * dx + dz * dz)
    if max(abs(dx), abs(dy), abs(dz)) <= _EPS and abs(dyaw) <= _EPS:
        return 0.0
    if not allow_shift:
        raise ComposerError(
            "pose START template lech handoff start pose "
            f"(dx={dx:.4f}, dz={dz:.4f}, dyaw={dyaw:.2f} do) nhung "
            "template nay co vat co dinh nen khong duoc dich chuyen: "
            "sua hinh hoc script (vi tri ghe / quang duong shot truoc)")
    if delta_m > MAX_DELTA_M or abs(dyaw) > MAX_DELTA_YAW_DEG:
        raise ComposerError(
            "pose START template lech handoff start pose qua lon "
            f"(dx={dx:.4f} m, dz={dz:.4f} m, dyaw={dyaw:.2f} do; "
            f"nguong {MAX_DELTA_M} m / {MAX_DELTA_YAW_DEG} do): "
            "hinh hoc script khong lien tuc - sua quang duong walk / "
            "vi tri ghe / vi tri vat dich thay vi dich blueprint")
    origin = {"x": float(tpl_pos["x"]), "z": float(tpl_pos["z"])}
    target = {"x": float(hf_pos["x"]), "z": float(hf_pos["z"])}
    for pose in poses:
        root = pose["root"]
        root["position"] = _shift_point(root["position"], origin, target,
                                         dyaw, dy)
        root["orientation"]["yaw"] = _r4(
            float(root["orientation"]["yaw"]) + dyaw)
        body = pose.get("body") or {}
        for key in ("torso_orientation", "head_orientation"):
            orient = body.get(key)
            if isinstance(orient, dict) and "yaw" in orient:
                orient["yaw"] = _r4(float(orient["yaw"]) + dyaw)
        for joint in (pose.get("joints") or {}).values():
            if isinstance(joint, dict) and "position" in joint:
                joint["position"] = _shift_point(
                    joint["position"], origin, target, dyaw, dy)
        for contact in pose.get("contacts") or []:
            if isinstance(contact, dict) and "contact_point" in contact:
                contact["contact_point"] = _shift_point(
                    contact["contact_point"], origin, target, dyaw, dy)
    for prop in blueprint["metadata"]["environment_state"].get("props", []):
        if "position" in prop:
            prop["position"] = _shift_point(prop["position"], origin,
                                             target, dyaw, dy)
    for entry in (blueprint.get("physics_constraints", {})
                  .get("object_kinematics") or []):
        if "pivot_point" in entry:
            entry["pivot_point"] = _shift_point(
                entry["pivot_point"], origin, target, dyaw, dy)
    for motion in blueprint.get("motion_timeline") or []:
        direction = motion.get("movement_direction") or {}
        vector = direction.get("vector")
        if isinstance(vector, dict):
            vx, vz = _rotate_xz(float(vector.get("x", 0.0)),
                                 float(vector.get("z", 0.0)), dyaw)
            vector["x"] = _r4(vx)
            vector["z"] = _r4(vz)
    return _r4(delta_m)


# ---------------------------------------------------------- props merge
def _merge_props(template_props: list, source_props: list,
                 source_name: str) -> list:
    """Gop props nguon (scene / handoff) vao props template.

    Prop trung: giu final_state/position cua template, chi sua
    initial_state (+goc) theo nguon. Vi tri template sau delta-shift
    duoc phep lech nguon toi da MAX_DELTA_M; hon thi raise.
    Prop chi co o nguon: mang sang dang bootstrap
    (final_state = initial_state).
    """
    result = copy.deepcopy(template_props)
    by_id = {p["object_id"]: p for p in result}
    for src in source_props:
        oid = src["object_id"]
        if oid in by_id:
            entry = by_id[oid]
            entry["initial_state"] = src["initial_state"]
            if "initial_angle_deg" in src:
                entry["initial_angle_deg"] = src["initial_angle_deg"]
                if "final_angle_deg" not in entry:
                    entry["final_angle_deg"] = src["initial_angle_deg"]
            if "position" in entry and "position" in src:
                if _dist3(entry["position"], src["position"]) > MAX_DELTA_M:
                    raise ComposerError(
                        f"prop {oid!r}: vi tri template "
                        f"{entry['position']!r} mau thuan {source_name} "
                        f"{src['position']!r}")
            elif "position" not in entry and "position" in src:
                entry["position"] = copy.deepcopy(src["position"])
        else:
            new_prop = {"object_id": oid,
                        "initial_state": src["initial_state"],
                        "final_state": src["initial_state"]}
            if "initial_angle_deg" in src:
                new_prop["initial_angle_deg"] = src["initial_angle_deg"]
                new_prop["final_angle_deg"] = src["initial_angle_deg"]
            if "position" in src:
                new_prop["position"] = copy.deepcopy(src["position"])
            result.append(new_prop)
            by_id[oid] = new_prop
    return result


# ------------------------------------------------------- handoff start
def _apply_handoff_start(blueprint: dict, start_pose: dict) -> None:
    """Ghi de pose t=0 bang handoff start pose; sua motion tro toi no."""
    poses = blueprint["pose_timeline"]
    idx = min(range(len(poses)), key=lambda i: poses[i]["timestamp_sec"])
    old_id = poses[idx]["pose_id"]
    new_id = start_pose["pose_id"]
    poses[idx] = copy.deepcopy(start_pose)
    if old_id == new_id:
        return
    for motion in blueprint.get("motion_timeline") or []:
        if motion.get("start_pose_id") == old_id:
            motion["start_pose_id"] = new_id
        if motion.get("end_pose_id") == old_id:
            motion["end_pose_id"] = new_id
        condition = motion.get("transition_condition") or {}
        if condition.get("target_ref") == old_id:
            condition["target_ref"] = new_id


def _start_pose(blueprint: dict) -> dict:
    return min(blueprint["pose_timeline"],
               key=lambda p: p["timestamp_sec"])


def _build_b_roll_blueprint(master_bp: dict, shot_num: int, scene_id: str,
                            used_ids: set[str]) -> dict:
    """Clone master blueprint for parallel Macro Close-up B-Roll (V2)."""
    broll_bp = copy.deepcopy(master_bp)
    candidate_num = 900 + (shot_num % 100)
    broll_shot_id = f"{scene_id}_SHOT_{candidate_num:03d}"
    while broll_shot_id in used_ids:
        candidate_num = (candidate_num + 1) % 1000
        broll_shot_id = f"{scene_id}_SHOT_{candidate_num:03d}"
    used_ids.add(broll_shot_id)
    broll_bp["metadata"]["shot_id"] = broll_shot_id
    broll_bp["metadata"]["camera_context"] = dict(B_ROLL_CAMERA)
    return broll_bp


# ---------------------------------------------------------- compose
def compose_scene(script_path, output_dir=None, model: str = "both",
                  theme: str | dict | None = None) -> dict:
    """Compose mot scene-script thanh manifest (xem module docstring)."""
    script_path = Path(script_path)
    try:
        with open(script_path, "r", encoding="utf-8") as fh:
            script = json.load(fh)
    except OSError as exc:
        raise ComposerError(
            f"khong doc duoc script {script_path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ComposerError(
            f"script {script_path}: JSON loi: {exc}") from exc
    if model not in VALID_MODELS:
        raise ComposerError(
            f"model phai la mot trong {VALID_MODELS}, nhan {model!r}")
    effective_theme = theme if theme is not None else script.get("theme")
    if effective_theme is not None:
        pm = _load_module("composer_pack_manager",
                          REPO / "prompt-library" / "pack_manager.py")
        try:
            pack = (pm.load_pack(effective_theme)
                    if isinstance(effective_theme, str)
                    else pm.validate_pack(effective_theme))
        except (FileNotFoundError, ValueError) as exc:
            raise ComposerError(f"theme khong hop le: {exc}") from exc
        script = pm.apply_pack_to_script(script, pack)
    modules = _modules()
    loader = modules["loader"]
    transformer = modules["transformer"]
    orchestrator = modules["orchestrator"]
    script = _validate_script(script, loader)
    out_dir = (Path(output_dir) if output_dir is not None
               else DEFAULT_OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    scene_id = script["scene_id"]
    fps = script["fps"]
    character_id = script["character_id"]
    asset_version = script["asset_version"]
    environment_id = script["environment_id"]
    continuity = script["continuity_type"]
    scene_camera = script.get("camera")
    scene_props = script.get("props") or []
    scene_auto_b_roll = bool(script.get("auto_b_roll", False))
    color_grade = script.get("color_grade") or (script.get("prompt_pack") or {}).get("color_grade")
    shot_transitions: dict[str, dict] = {}
    blueprint_paths: list[Path] = []
    b_roll_specs: list[dict] = []
    used_shot_ids = {s["shot_id"] for s in script["shots"]}
    handoff = None
    shots = script["shots"]
    for idx, shot in enumerate(shots):
        shot_id = shot["shot_id"]
        if "auto_b_roll" in shot and not isinstance(shot["auto_b_roll"], bool):
            raise ComposerError(f"{shot_id}: auto_b_roll phai la boolean")
        if "transition" in shot and shot["transition"] is not None:
            tr = shot["transition"]
            if not isinstance(tr, dict):
                raise ComposerError(f"{shot_id}: transition phai la dict")
            tr_type = tr.get("type", "cut")
            if tr_type not in VALID_TRANSITION_TYPES:
                raise ComposerError(
                    f"{shot_id}: transition.type={tr_type!r} khong hop le "
                    f"(cho phep: {list(VALID_TRANSITION_TYPES)})")
            if "duration_sec" in tr:
                dur = _require_number(tr["duration_sec"], f"{shot_id}: transition.duration_sec")
                if dur < 0:
                    raise ComposerError(f"{shot_id}: transition.duration_sec phai >= 0")
        template = shot["template"]
        params = dict(shot.get("params") or {})
        if handoff is not None:
            params, allow_shift = _derive_params(template, params,
                                                 handoff, loader)
        else:
            allow_shift = False
        try:
            blueprint = loader.build_blueprint(
                template, params, shot_id, scene_id=scene_id, fps=fps,
                character_id=character_id, asset_version=asset_version,
                environment_id=environment_id)
        except loader.TemplateError as exc:
            raise ComposerError(f"{shot_id} ({template}): {exc}") from exc
        blueprint["metadata"]["camera_context"] = _resolve_camera(
            blueprint["metadata"].get("camera_context"),
            scene_camera, shot.get("camera"))
        blueprint["metadata"]["continuity_type"] = continuity
        if handoff is not None:
            # Skeleton bootstrap: chi lay start pose + source_handoff_id.
            # Duration lay tu blueprint template (khong doan truoc).
            duration = float(blueprint["metadata"]["duration_sec"])
            skeleton = transformer.bootstrap_next_blueprint(
                handoff, duration, fps)
            start_pose = skeleton["pose_timeline"][0]
            _apply_delta_shift(blueprint, start_pose, allow_shift)
            _apply_handoff_start(blueprint, start_pose)
            blueprint["metadata"]["environment_state"]["props"] = \
                _merge_props(
                    blueprint["metadata"]["environment_state"]["props"],
                    handoff["environment_state_start"]["props"],
                    f"handoff {handoff['handoff_id']}")
            blueprint["metadata"]["source_handoff_id"] = handoff["handoff_id"]
            if not orchestrator.verify_handoff(handoff, blueprint):
                differing = sorted(
                    k for k in (set(handoff["start_pose"])
                                | set(_start_pose(blueprint)))
                    if handoff["start_pose"].get(k)
                    != _start_pose(blueprint).get(k))
                raise ComposerError(
                    f"{shot_id}: start pose khong khop handoff "
                    f"{handoff['handoff_id']} (strict_match=false; "
                    f"lech field: {differing})")
        else:
            blueprint["metadata"]["environment_state"]["props"] = \
                _merge_props(
                    blueprint["metadata"]["environment_state"]["props"],
                    scene_props, "scene props")
        shot_num = int(SHOT_ID_RE.match(shot_id).group(2))
        blueprint_path = (out_dir
                          / f"shot-{shot_num:03d}-{template}.blueprint.json")
        with open(blueprint_path, "w", encoding="utf-8") as fh:
            json.dump(blueprint, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        blueprint_paths.append(blueprint_path)
        if shot.get("transition"):
            tr = shot["transition"]
            shot_transitions[shot_id] = {
                "type": tr.get("type", "cut"),
                "duration_sec": float(tr.get("duration_sec", 0.0)),
            }
        shot_b_roll = shot.get("auto_b_roll")
        enable_b_roll = (scene_auto_b_roll if shot_b_roll is None
                         else bool(shot_b_roll))
        if enable_b_roll and template in B_ROLL_ELIGIBLE_TEMPLATES:
            broll_bp = _build_b_roll_blueprint(
                blueprint, shot_num, scene_id, used_shot_ids)
            broll_path = (
                out_dir / f"shot-{shot_num:03d}-{template}-broll.blueprint.json"
            )
            with open(broll_path, "w", encoding="utf-8") as fh:
                json.dump(broll_bp, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            b_roll_specs.append({
                "master_shot_id": shot_id,
                "blueprint_path": broll_path,
            })
        if idx + 1 < len(shots):
            next_shot_id = shots[idx + 1]["shot_id"]
            try:
                handoff = transformer.extract_and_handoff(
                    blueprint, next_shot_id, continuity_type=continuity,
                    gap_sec=0.0)
            except transformer.HandoffError as exc:
                raise ComposerError(
                    f"handoff {shot_id} -> {next_shot_id}: {exc}") from exc
    return orchestrator.orchestrate(blueprint_paths, model, out_dir,
                                  theme=effective_theme,
                                  b_roll_specs=b_roll_specs or None,
                                  color_grade=color_grade,
                                  shot_transitions=shot_transitions or None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compose mot scene-script thanh blueprint chain "
                    "va manifest (qua orchestrate_sequence).")
    parser.add_argument("script", help="duong dan scene-script.json")
    parser.add_argument("--output-dir", default=None,
                        help="thu muc ghi blueprint/manifest "
                             "(mac dinh: composer/output)")
    parser.add_argument("--model", default="both",
                        choices=list(VALID_MODELS))
    args = parser.parse_args(argv)
    try:
        manifest = compose_scene(args.script, args.output_dir, args.model)
    except (ComposerError, ValueError) as exc:
        print(f"compose_scene FAILED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({
        "overall_status": manifest["overall_status"],
        "sequence_id": manifest.get("sequence_id"),
        "shot_count": manifest["shot_count"],
        "total_duration_sec": manifest["total_duration_sec"],
        "total_frames": manifest["total_frames"],
    }, indent=2))
    return 0 if manifest["overall_status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
