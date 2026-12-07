#!/usr/bin/env python3
"""ComfyUI Profile: gia tri mac dinh / sampler / model cho exporter.

Profile la mot JSON object (xem
``generation-adapter/examples/default.comfyui-profile.json``):

    {
      "resolution": {"width": 1280, "height": 720},
      "models": {
        "unet_name": "...safetensors",
        "clip_name": "...safetensors",
        "vae_name": "...safetensors",
        "controlnet_name": null            // tuy chon, null = khong dung
      },
      "sampler": {
        "steps": 20, "cfg": 5.0,
        "sampler_name": "euler", "scheduler": "simple",
        "denoise": 1.0,
        "seed_mode": "fixed",              // "fixed" | "incremental"
        "seed_base": 0
      },
      "enable_controlnet": false
    }

Quy tac:

- ``validate_profile`` chuan hoa + dien default; sai schema thi raise
  ValueError ro rang. Kiem tra bang stdlib thu cong (khong can
  jsonschema) de module chay duoc o bat ky dau.
- Resolution width/height phai la so nguyen duong CHAN (yuv420p) --
  le thi ValueError.
- ``enable_controlnet=true`` doi ``models.controlnet_name`` khac rong,
  neu khong ValueError.
- Thu tu uu tien khi export (xem comfyui_exporter):
  explicit kwarg > profile > default.
- Dinh nghia ``seed_mode`` (khoa trong test):
  - "fixed": seed = seed_base cho MOI shot. "Fixed theo character_id"
    la cung hanh vi nay: moi shot trong sequence deu cung 1
    character_id nen cung seed; neu muon seed khac nhau theo shot thi
    dung "incremental" (khong co ham hash character_id nao o day --
    khong bia them).
  - "incremental": seed = seed_base + index, index 0-based theo thu
    tu shot trong manifest (KHONG phai truong "order" 1-based).

Gia tri mac dinh (DEFAULT_PROFILE) KHOP DUNG gia tri Phase 3 dang
dung, de output mac dinh khong doi.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

DEFAULT_PROFILE = {
    "resolution": {"width": 1280, "height": 720},
    "models": {
        "unet_name": "wan2.1_i2v_720p_14B_fp8_e4m3fn.safetensors",
        "clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        "vae_name": "wan_2.1_vae.safetensors",
        "controlnet_name": None,
    },
    "sampler": {
        "steps": 20,
        "cfg": 5.0,
        "sampler_name": "euler",
        "scheduler": "simple",
        "denoise": 1.0,
        "seed_mode": "fixed",
        "seed_base": 0,
    },
    "enable_controlnet": False,
    "controlnet_batch_mode": "directory",
    "post_processing": {
        "enable_upscale": False,
        "upscale_model": "RealESRGAN_x4plus.pth",
        "upscale_factor": 2.0,
        "enable_interpolation": False,
        "interpolation_multiplier": 2,
    },
}

_TOP_KEYS = {
    "resolution", "models", "sampler",
    "enable_controlnet", "controlnet_batch_mode", "post_processing",
}
_CONTROLNET_BATCH_MODES = ("directory", "single")
_RESOLUTION_KEYS = {"width", "height"}
_MODEL_KEYS = {"unet_name", "clip_name", "vae_name", "controlnet_name"}
_SAMPLER_KEYS = {
    "steps", "cfg", "sampler_name", "scheduler",
    "denoise", "seed_mode", "seed_base",
}
_POST_PROCESSING_KEYS = {
    "enable_upscale",
    "upscale_model",
    "upscale_factor",
    "enable_interpolation",
    "interpolation_multiplier",
}
_SEED_MODES = ("fixed", "incremental")


def _fail(message: str) -> None:
    raise ValueError(message)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_keys(section: str, data: dict, allowed: set) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        _fail(f"profile.{section}: key khong biet: {unknown}")


def _non_empty_str(section: str, field: str, value) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(f"profile.{section}.{field} phai la chuoi khong rong")
    return value


def validate_profile(profile) -> dict:
    """Chuan hoa profile: dien default, raise ValueError khi sai schema."""
    if not isinstance(profile, dict):
        _fail(f"profile phai la JSON object, got {type(profile).__name__}")
    _check_keys("", profile, _TOP_KEYS)
    result = copy.deepcopy(DEFAULT_PROFILE)

    resolution = profile.get("resolution", {})
    if not isinstance(resolution, dict):
        _fail("profile.resolution phai la object {width, height}")
    _check_keys("resolution", resolution, _RESOLUTION_KEYS)
    for field in ("width", "height"):
        value = resolution.get(field, result["resolution"][field])
        if not _is_int(value):
            _fail(f"profile.resolution.{field} phai la so nguyen, got {value!r}")
        if value <= 0:
            _fail(f"profile.resolution.{field} phai > 0, got {value}")
        if value % 2 != 0:
            _fail(
                f"profile.resolution.{field} phai chan (yuv420p), "
                f"got {value}"
            )
        result["resolution"][field] = value

    models = profile.get("models", None)
    if models is None:
        pass  # khong co section models -> giu default Phase 3
    else:
        if not isinstance(models, dict):
            _fail("profile.models phai la object")
        _check_keys("models", models, _MODEL_KEYS)
        for field in ("unet_name", "clip_name", "vae_name"):
            if field not in models:
                _fail(f"profile.models thieu key bat buoc '{field}'")
            result["models"][field] = _non_empty_str(
                "models", field, models[field]
            )
        controlnet = models.get("controlnet_name", None)
        if controlnet is not None:
            result["models"]["controlnet_name"] = _non_empty_str(
                "models", "controlnet_name", controlnet
            )

    sampler = profile.get("sampler", {})
    if not isinstance(sampler, dict):
        _fail("profile.sampler phai la object")
    _check_keys("sampler", sampler, _SAMPLER_KEYS)
    steps = sampler.get("steps", result["sampler"]["steps"])
    if not _is_int(steps) or steps <= 0:
        _fail(f"profile.sampler.steps phai la so nguyen > 0, got {steps!r}")
    result["sampler"]["steps"] = steps
    cfg = sampler.get("cfg", result["sampler"]["cfg"])
    if not _is_number(cfg) or cfg <= 0:
        _fail(f"profile.sampler.cfg phai la so > 0, got {cfg!r}")
    result["sampler"]["cfg"] = cfg
    for field in ("sampler_name", "scheduler"):
        result["sampler"][field] = _non_empty_str(
            "sampler", field,
            sampler.get(field, result["sampler"][field]),
        )
    denoise = sampler.get("denoise", result["sampler"]["denoise"])
    if not _is_number(denoise) or denoise <= 0 or denoise > 1:
        _fail(
            f"profile.sampler.denoise phai trong (0, 1], got {denoise!r}"
        )
    result["sampler"]["denoise"] = denoise
    seed_mode = sampler.get("seed_mode", result["sampler"]["seed_mode"])
    if seed_mode not in _SEED_MODES:
        _fail(
            f"profile.sampler.seed_mode phai la mot trong "
            f"{list(_SEED_MODES)}, got {seed_mode!r}"
        )
    result["sampler"]["seed_mode"] = seed_mode
    seed_base = sampler.get("seed_base", result["sampler"]["seed_base"])
    if not _is_int(seed_base) or seed_base < 0:
        _fail(
            f"profile.sampler.seed_base phai la so nguyen >= 0, "
            f"got {seed_base!r}"
        )
    result["sampler"]["seed_base"] = seed_base

    enable = profile.get(
        "enable_controlnet", result["enable_controlnet"]
    )
    if not isinstance(enable, bool):
        _fail(
            f"profile.enable_controlnet phai la true/false, got {enable!r}"
        )
    result["enable_controlnet"] = enable
    if enable and not result["models"]["controlnet_name"]:
        _fail(
            "profile bat enable_controlnet=true nhung thieu "
            "models.controlnet_name"
        )
    batch_mode = profile.get(
        "controlnet_batch_mode", result["controlnet_batch_mode"]
    )
    if batch_mode not in _CONTROLNET_BATCH_MODES:
        _fail(
            f"profile.controlnet_batch_mode phai la mot trong "
            f"{list(_CONTROLNET_BATCH_MODES)}, got {batch_mode!r}"
        )
    result["controlnet_batch_mode"] = batch_mode

    pp = profile.get("post_processing", {})
    if not isinstance(pp, dict):
        _fail("profile.post_processing phai la object")
    _check_keys("post_processing", pp, _POST_PROCESSING_KEYS)
    enable_upscale = pp.get(
        "enable_upscale", result["post_processing"]["enable_upscale"]
    )
    if not isinstance(enable_upscale, bool):
        _fail(
            f"profile.post_processing.enable_upscale phai la true/false, "
            f"got {enable_upscale!r}"
        )
    result["post_processing"]["enable_upscale"] = enable_upscale
    result["post_processing"]["upscale_model"] = _non_empty_str(
        "post_processing",
        "upscale_model",
        pp.get("upscale_model", result["post_processing"]["upscale_model"]),
    )
    upscale_factor = pp.get(
        "upscale_factor", result["post_processing"]["upscale_factor"]
    )
    if not _is_number(upscale_factor) or upscale_factor <= 0:
        _fail(
            f"profile.post_processing.upscale_factor phai la so > 0, "
            f"got {upscale_factor!r}"
        )
    result["post_processing"]["upscale_factor"] = float(upscale_factor)
    enable_interp = pp.get(
        "enable_interpolation",
        result["post_processing"]["enable_interpolation"],
    )
    if not isinstance(enable_interp, bool):
        _fail(
            f"profile.post_processing.enable_interpolation phai la "
            f"true/false, got {enable_interp!r}"
        )
    result["post_processing"]["enable_interpolation"] = enable_interp
    interp_mult = pp.get(
        "interpolation_multiplier",
        result["post_processing"]["interpolation_multiplier"],
    )
    if not _is_int(interp_mult) or interp_mult < 1:
        _fail(
            f"profile.post_processing.interpolation_multiplier phai la so "
            f"nguyen >= 1, got {interp_mult!r}"
        )
    result["post_processing"]["interpolation_multiplier"] = interp_mult
    return result


def load_profile(path=None) -> dict:
    """Load profile: None -> default; dict -> validate; str/Path -> file.

    File khong ton tai -> FileNotFoundError; JSON loi / sai schema ->
    ValueError ro rang.
    """
    if path is None:
        return copy.deepcopy(DEFAULT_PROFILE)
    if isinstance(path, dict):
        return validate_profile(path)
    if isinstance(path, (str, Path)):
        file_path = Path(path)
        if not file_path.is_file():
            raise FileNotFoundError(f"khong tim thay profile: {file_path}")
        try:
            with open(file_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"profile {file_path}: JSON loi: {exc}"
            ) from exc
        except OSError as exc:
            raise ValueError(
                f"profile {file_path}: khong doc duoc file: {exc}"
            ) from exc
        return validate_profile(data)
    raise ValueError(
        f"profile phai la None, dict hoac duong dan, got {type(path).__name__}"
    )


def seed_for_order(profile: dict, order: int) -> int:
    """Seed cua shot thu `order` (0-based theo thu tu trong manifest).

    "fixed" -> seed_base cho moi shot; "incremental" ->
    seed_base + order.
    """
    sampler = profile.get("sampler", {}) if isinstance(profile, dict) else {}
    base = sampler.get("seed_base", 0)
    if not _is_int(order) or order < 0:
        _fail(f"seed order phai la so nguyen >= 0, got {order!r}")
    if sampler.get("seed_mode", "fixed") == "incremental":
        return base + order
    return base
