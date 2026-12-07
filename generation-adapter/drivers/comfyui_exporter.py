#!/usr/bin/env python3
"""ComfyUI Workflow Exporter: sequence-manifest -> ComfyUI bundle.

Reads ``sequence-manifest.json`` plus the render-payload and Wan
request files it links, and exports a self-contained bundle that a
local ComfyUI install can run:

- ``workflows/<shot_id>.comfyui.json`` -- one ComfyUI API-format
  workflow per shot (node dict, string keys).
- ``conditioning/<shot_id>_pose_sequence.json`` -- the Wan request
  ``frames[]`` verbatim (root / prop_angles_deg / contacts), one
  entry per frame, for ControlNet conditioning.
- ``conditioning/<shot_id>/`` -- reference image
  (``<shot_id>_reference.png``) + per-frame cond images
  (``cond_%04d.png``) rendered by conditioning_renderer.py (Phase 4).
- ``frames/<shot_id>/`` -- empty SaveImage target dirs.
- ``run_comfyui_batch.py`` -- submits each workflow to ComfyUI,
  waits for the frames, then calls ``cli.py render-ffmpeg``.
- ``README.md`` / ``manifest.json`` -- bundle docs and summary.

Verified inputs (read from the real files, nothing invented):

- Render payloads have exactly 4 top keys; ``global_scene_lock``
  carries shot/scene/character/environment, props, camera_context,
  duration_sec, fps. ``physics_negative_constraints`` are verbatim
  ban sentences (``{constraint, reason, source}``).
- Wan requests (``format_wan_controlnet_request``) carry
  ``prompt`` (scene-lock sentence + phase prompts),
  ``negative_prompt`` (constraints joined verbatim), and ``frames[]``
  with ``frame_index`` / ``timestamp_sec = i / fps`` /
  ``root{position, orientation}`` / ``prop_angles_deg`` /
  ``contacts`` (hold-last-keyframe). ``frame_count =
  round(duration_sec * fps)`` (Shot 01/02/03 = 43/58/48).
  There is NO ``"controlnet"`` key in the request.
- Width/height exist NOWHERE in blueprint / payload / request /
  manifest. The only source is
  ``pipeline/sequence_timeline.py``: ``DEFAULT_RESOLUTION =
  (1280, 720)`` and ``read_resolution(manifest, shot, payload)``
  (shot -> manifest -> payload.global_scene_lock, accepting
  ``"1280x720"`` / ``{width, height}`` / ``[w, h]``, else the
  default). This exporter reuses that function via importlib when
  possible and falls back to a copied implementation (same logic,
  source noted) otherwise.

ASSUMPTIONS -- ComfyUI was NEVER verified against a real install
(grep over the whole repo returns 0 hits for ComfyUI /
WanImageToVideo / KSampler / CLIPTextEncode / SaveImage). The
following are assumptions from the common ComfyUI/Wan setup, and
are repeated in the bundle README and the export summary:

- Node types, field names and wiring (UNETLoader / CLIPLoader /
  VAELoader / LoadImage / CLIPTextEncode / EmptyLatentImage /
  WanImageToVideo / KSampler / VAEDecode / SaveImage).
- Model filenames (wan2.1_i2v_720p_14B_fp8_e4m3fn.safetensors,
  umt5_xxl_fp8_e4m3fn_scaled.safetensors, wan_2.1_vae.safetensors)
  are placeholders; the user must match their installed files.
- KSampler defaults: steps=20, cfg=5.0, sampler euler,
  scheduler simple, denoise=1.0, seed=0.
- WanImageToVideo needs a start image; the exporter renders a REAL
  reference image with conditioning_renderer.render_conditioning
  into ``conditioning/<shot_id>/<shot_id>_reference.png`` and node 4
  (LoadImage) points at that file -- how the reference image is
  rendered from pose frames belongs to the renderer and is UNVERIFIED
  on a real ComfyUI install.
- frames[] -> ControlNet conditioning: the pose_sequence.json is
  kept verbatim so it can be rendered into per-frame control
  images and wired through ControlNetLoader /
  ControlNetApplyAdvanced (node 13) + LoadImage (node 14, image
  "cond_0000.png" -- first cond frame only; the full cond_%04d.png
  sequence is in the bundle but no core ComfyUI node loads a PNG
  pattern, so it is NOT wired). That mapping is UNVERIFIED on a
  real ComfyUI install; ControlNet nodes are added ONLY when
  enable_controlnet=true (see build_workflow). Wan I2V +
  ControlNetApplyAdvanced itself is also unverified -- native Wan
  uses Fun Control / VACE instead.
- KSampler.latent_image comes from EmptyLatentImage
  (batch_size=frame_count); WanImageToVideo only conditions the
  prompts with the reference image + VAE.
- SaveImage filename_prefix ``frames/<shot_id>/frame_`` is relative
  to ComfyUI's own output dir; run_comfyui_batch.py creates
  ``shot-001`` / ... symlinks so ``cli.py render-ffmpeg
  --frames-dir`` sees the layout it expects
  (``<frames-dir>/shot-001/frame_0000.png``).

This module only writes files. It never calls ComfyUI (only the
generated run_comfyui_batch.py does, via urllib.request).
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_SEED = 0
DEFAULT_STEPS = 20
DEFAULT_CFG = 5.0
DEFAULT_SAMPLER = "euler"
DEFAULT_SCHEDULER = "simple"
DEFAULT_DENOISE = 1.0
DEFAULT_COMFYUI_URL = "http://127.0.0.1:8188"
DEFAULT_RESOLUTION = (1280, 720)

# Placeholder model filenames (ASSUMPTION -- see module docstring).
UNET_NAME = "wan2.1_i2v_720p_14B_fp8_e4m3fn.safetensors"
CLIP_NAME = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
VAE_NAME = "wan_2.1_vae.safetensors"

ASSUMPTIONS = [
    "Node ComfyUI (UNETLoader/CLIPLoader/VAELoader/LoadImage/"
    "CLIPTextEncode/EmptyLatentImage/WanImageToVideo/KSampler/"
    "VAEDecode/SaveImage), ten field (unet_name/clip_name/vae_name/"
    "width/height/length/batch_size/steps/cfg/seed/sampler_name/"
    "scheduler/denoise/filename_prefix) va cach noi node la GIA DINH "
    "theo chuan ComfyUI/Wan pho bien -- CHUA KIEM CHUNG tren ComfyUI "
    "that (grep toan repo = 0 ket qua cho ComfyUI/WanImageToVideo/"
    "KSampler/CLIPTextEncode/SaveImage).",
    "Ten file model (wan2.1_i2v_720p_14B_fp8_e4m3fn.safetensors, "
    "umt5_xxl_fp8_e4m3fn_scaled.safetensors, wan_2.1_vae.safetensors) "
    "la ten giu cho -- nguoi dung phai sua theo file model da cai "
    "trong ComfyUI.",
    "KSampler mac dinh steps=20, cfg=5.0, sampler euler, scheduler "
    "simple, denoise=1.0, seed=0 la GIA DINH, chua do tren ComfyUI that.",
    "WanImageToVideo can anh bat dau (start_image); exporter sinh anh "
    "tham chieu THAT bang conditioning_renderer.render_conditioning "
    "vao conditioning/<shot_id>/<shot_id>_reference.png va node "
    "LoadImage (id 4) tro toi file do -- cach render anh tham chieu "
    "tu pose frames la cua renderer, CHUA KIEM CHUNG tren ComfyUI that.",
    "Map frames[] thanh conditioning ControlNet: pose_sequence.json "
    "giu nguyen tung frame (root/prop_angles_deg/contacts) de render "
    "thanh anh control roi noi qua ControlNetLoader (12) / "
    "ControlNetApplyAdvanced (13) + LoadImage (14) khi "
    "enable_controlnet=true -- cach map va cach noi nay CHUA KIEM "
    "CHUNG tren ComfyUI that; khi enable_controlnet=false workflow "
    "KHONG co node ControlNet.",
    "Latent vao KSampler lay tu EmptyLatentImage "
    "(batch_size=frame_count); WanImageToVideo chi dieu kien hoa "
    "prompt bang anh tham chieu + VAE -- cach noi nay la GIA DINH.",
    "SaveImage filename_prefix 'frames/<shot_id>/frame_' la tuong doi "
    "so voi thu muc output cua ComfyUI; run_comfyui_batch.py tu tao "
    "symlink shot-001/... de cli.py render-ffmpeg --frames-dir nhan "
    "dung layout (<frames-dir>/shot-001/frame_0000.png).",
    "ControlNetApplyAdvanced (id 13) nhan image la LINK [\"14\", 0] tu "
    "node LoadImage (id 14, image = \"cond_0000.png\" -- ten file trong "
    "ComfyUI/input/, chi frame cond dau tien) -- DA KIEM CHUNG dinh "
    "nghia node tu docs chinh thuc ComfyUI (ControlNetApplyAdvanced; "
    "ControlNetApply cu da deprecated tu v0.2.3) va source nodes.py. "
    "Ca chuoi cond_%04d.png duoc sinh ra trong bundle de noi tay / "
    "preflight nhung KHONG duoc noi vao workflow (khong co core node "
    "nao nap pattern PNG). Gan ControlNetApplyAdvanced vao Wan I2V "
    "co chay dung tren ComfyUI that hay khong VAN CHUA KIEM CHUNG "
    "(Wan chuan dung Fun Control / VACE) -- bat buoc verify tren "
    "ComfyUI that sau khi merge.",
    "seed_mode 'fixed' dung cung seed_base cho moi shot (moi shot cung "
    "1 character_id nen 'fixed theo character_id' la cung hanh vi); "
    "'incremental' dung seed_base + index 0-based theo thu tu shot "
    "trong manifest.",
]

REQUIRED_WAN_KEYS = (
    "model", "shot_id", "duration_sec", "fps", "frame_count",
    "prompt", "negative_prompt", "global_scene_lock", "frames",
)
REQUIRED_FRAME_KEYS = (
    "frame_index", "timestamp_sec", "root",
    "prop_angles_deg", "contacts",
)

_TIMELINE_MODULE = "unloaded"
_PROFILE_MODULE = "unloaded"
_CONDITIONING_MODULE = "unloaded"

# Duong dan file conditioning renderer (worker song song viet).
# Test patch bien nay sang stub; export that bai neu file chua co.
CONDITIONING_RENDERER_PATH = (
    REPO_ROOT / "generation-adapter" / "conditioning_renderer.py"
)
ASSET_REGISTRY_MODULE_PATH = (
    REPO_ROOT / "generation-adapter" / "asset_registry.py"
)

# Sentinel: phan biet kwarg duoc truyen tuong minh voi mac dinh.
_UNSET = object()


# --------------------------------------------------------------- helpers
def _fail(message: str) -> None:
    raise ValueError(message)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _load_json_file(path: Path, what: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        _fail(f"{what}: JSON loi: {exc}")
    except OSError as exc:
        _fail(f"{what}: khong doc duoc file {path}: {exc}")
    if not isinstance(data, dict):
        _fail(f"{what}: phai la JSON object, got {type(data).__name__}")
    return data


def _resolve_linked_path(raw: str, base_dir: Path, kind: str,
                         shot_id: str) -> Path:
    """Resolve a manifest-linked path (same fallbacks as timeline)."""
    candidate = Path(raw)
    tried = [
        candidate,
        Path(base_dir) / raw,
        Path(base_dir) / candidate.name,
        REPO_ROOT / raw,
    ]
    for path in tried:
        if path.is_file():
            return path
    _fail(
        f"{shot_id}: khong tim thay file lien ket {kind} {raw!r}; "
        f"da thu: {[str(p) for p in tried]}"
    )


# --------------------------------------------------------------- resolution
def _load_timeline_module():
    """Import pipeline/sequence_timeline.py by file path (or None)."""
    global _TIMELINE_MODULE
    if _TIMELINE_MODULE != "unloaded":
        return _TIMELINE_MODULE
    timeline_path = REPO_ROOT / "pipeline" / "sequence_timeline.py"
    try:
        spec = importlib.util.spec_from_file_location(
            "ai_video_sequence_timeline", timeline_path
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _TIMELINE_MODULE = mod
    except Exception:
        _TIMELINE_MODULE = None
    return _TIMELINE_MODULE


def _load_profile_module():
    """Import generation-adapter/comfyui_profile.py by file path (or None)."""
    global _PROFILE_MODULE
    if _PROFILE_MODULE != "unloaded":
        return _PROFILE_MODULE
    profile_path = REPO_ROOT / "generation-adapter" / "comfyui_profile.py"
    try:
        spec = importlib.util.spec_from_file_location(
            "ai_video_comfyui_profile", profile_path
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PROFILE_MODULE = mod
    except Exception:
        _PROFILE_MODULE = None
    return _PROFILE_MODULE


def _resolve_profile(profile):
    """Resolve profile (None | dict | str/Path) -> validated dict | None.

    None -> None (exporter dung gia tri mac dinh Phase 3).
    Dict -> validate_profile; str/Path -> load_profile (file khong ton
    tai -> FileNotFoundError, JSON loi / sai schema -> ValueError).
    """
    if profile is None:
        return None
    mod = _load_profile_module()
    if mod is None:
        raise RuntimeError(
            "khong load duoc generation-adapter/comfyui_profile.py"
        )
    if isinstance(profile, dict):
        return mod.validate_profile(profile)
    return mod.load_profile(profile)


def _resolve_value(explicit, profile_value, default):
    """Thu tu uu tien: explicit kwarg > profile > default."""
    if explicit is not _UNSET and explicit is not None:
        return explicit
    if profile_value is not None:
        return profile_value
    return default


def _seed_for_order(profile: dict, order: int) -> int:
    """Seed cua shot thu `order` (0-based) theo seed_mode cua profile."""
    mod = _load_profile_module()
    if mod is not None and hasattr(mod, "seed_for_order"):
        return mod.seed_for_order(profile, order)
    sampler = profile.get("sampler", {}) if isinstance(profile, dict) else {}
    base = sampler.get("seed_base", DEFAULT_SEED)
    if sampler.get("seed_mode") == "incremental":
        return base + order
    return base


def _load_conditioning_renderer():
    """Import generation-adapter/conditioning_renderer.py by file path.

    Raise FileNotFoundError ro rang neu file chua co (worker song song
    dang viet) -- KHONG lang le bo qua viec sinh anh conditioning.
    """
    global _CONDITIONING_MODULE
    if _CONDITIONING_MODULE != "unloaded":
        return _CONDITIONING_MODULE
    renderer_path = Path(CONDITIONING_RENDERER_PATH)
    if not renderer_path.is_file():
        raise FileNotFoundError(
            "khong tim thay conditioning renderer: "
            f"{renderer_path} -- file generation-adapter/"
            "conditioning_renderer.py chua co (worker song song dang "
            "viet); khong the sinh reference image / cond frames"
        )
    try:
        spec = importlib.util.spec_from_file_location(
            "ai_video_conditioning_renderer", renderer_path
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as exc:
        raise RuntimeError(
            f"khong load duoc conditioning renderer {renderer_path}: {exc}"
        ) from exc
    if not hasattr(mod, "render_conditioning"):
        raise RuntimeError(
            f"conditioning renderer {renderer_path} thieu ham "
            "render_conditioning(payload_path, wan_path, output_dir, "
            "resolution)"
        )
    _CONDITIONING_MODULE = mod
    return mod


def _bundle_rel_path(abs_path, out_dir: Path, fallback: str) -> str:
    """Duong dan tuong doi (posix) cua file trong bundle, neu duoc."""
    try:
        return (
            Path(abs_path).resolve()
            .relative_to(Path(out_dir).resolve())
            .as_posix()
        )
    except (ValueError, OSError):
        return fallback


def _run_conditioning_renderer(renderer, payload_path, wan_path,
                               cond_dir, resolution, shot_id,
                               frame_count):
    """Goi render_conditioning + kiem tra ket qua theo hop dong API.

    Hop dong: render_conditioning(payload_path, wan_path, output_dir,
    resolution=(1280, 720)) -> dict{shot_id, reference_png (tuyet doi),
    cond_frames (list tuyet doi, du frame_count), frame_count,
    resolution}. Sai hop dong -> ValueError ro rang.
    """
    result = renderer.render_conditioning(
        str(payload_path), str(wan_path), str(cond_dir),
        resolution=tuple(resolution),
    )
    if not isinstance(result, dict):
        _fail(f"{shot_id}: render_conditioning phai tra dict")
    problems = []
    if result.get("shot_id") != shot_id:
        problems.append(
            f"shot_id={result.get('shot_id')!r} khac {shot_id!r}"
        )
    ref = result.get("reference_png")
    if (
        not isinstance(ref, str)
        or not Path(ref).is_file()
        or Path(ref).stat().st_size == 0
    ):
        problems.append(f"reference_png thieu hoac rong: {ref!r}")
    conds = result.get("cond_frames")
    if not isinstance(conds, list) or len(conds) != frame_count:
        got = len(conds) if isinstance(conds, list) else "?"
        problems.append(f"cond_frames co {got} file, can {frame_count}")
    else:
        for path in conds:
            if not Path(path).is_file() or Path(path).stat().st_size == 0:
                problems.append(f"cond frame thieu hoac rong: {path!r}")
    if "resolution" in result:
        try:
            got_res = tuple(int(v) for v in result["resolution"])
        except (TypeError, ValueError):
            got_res = None
        if got_res != tuple(resolution):
            problems.append(
                f"resolution={result.get('resolution')!r} "
                f"khac {list(resolution)!r}"
            )
    if problems:
        _fail(
            f"{shot_id}: conditioning renderer tra ket qua loi: "
            + "; ".join(problems)
        )
    return result


def _read_resolution_fallback(manifest: dict, shot: dict,
                              payload: dict) -> tuple[int, int]:
    """Copy of pipeline/sequence_timeline.read_resolution.

    Source: pipeline/sequence_timeline.py -- shot -> manifest ->
    payload.global_scene_lock; accepts "WxH" / {width, height} /
    [w, h]; else DEFAULT_RESOLUTION (1280, 720). Used only when the
    timeline module cannot be imported.
    """
    for source in (shot, manifest, payload.get("global_scene_lock", {})):
        value = source.get("resolution") if isinstance(source, dict) else None
        if isinstance(value, str) and "x" in value.lower():
            w, _, h = value.lower().partition("x")
            return int(w), int(h)
        if isinstance(value, dict) and "width" in value and "height" in value:
            return int(value["width"]), int(value["height"])
        if isinstance(value, (list, tuple)) and len(value) == 2:
            return int(value[0]), int(value[1])
    return DEFAULT_RESOLUTION


def _read_resolution(manifest: dict, shot: dict,
                     payload: dict) -> tuple[int, int]:
    mod = _load_timeline_module()
    if mod is not None and hasattr(mod, "read_resolution"):
        return tuple(mod.read_resolution(manifest, shot, payload))
    return _read_resolution_fallback(manifest, shot, payload)


def _resolution_source(manifest: dict, shot: dict,
                       payload: dict) -> str:
    """Where the resolution came from (for the summary)."""
    if isinstance(shot, dict) and "resolution" in shot:
        return f"shot:{shot.get('shot_id', '?')}"
    if isinstance(manifest, dict) and "resolution" in manifest:
        return "manifest"
    lock = payload.get("global_scene_lock", {}) if isinstance(payload, dict) else {}
    if isinstance(lock, dict) and "resolution" in lock:
        return f"payload:{shot.get('shot_id', '?')}"
    return "default:1280x720"


# --------------------------------------------------------------- validation
def _validate_manifest(manifest: dict) -> list[dict]:
    if not isinstance(manifest, dict):
        _fail("manifest phai la JSON object")
    shots = manifest.get("shots")
    if not isinstance(shots, list) or not shots:
        _fail("manifest: 'shots' phai la danh sach khong rong")
    for index, shot in enumerate(shots):
        where = f"manifest.shots[{index}]"
        if not isinstance(shot, dict):
            _fail(f"{where} phai la object")
        shot_id = shot.get("shot_id")
        if not isinstance(shot_id, str) or not shot_id:
            _fail(f"{where} thieu 'shot_id'")
        if not isinstance(shot.get("render_payload_path"), str):
            _fail(f"{shot_id}: thieu 'render_payload_path'")
        wan_raw = None
        request_paths = shot.get("request_paths")
        if isinstance(request_paths, dict):
            wan_raw = request_paths.get("wan")
        if wan_raw is None:
            wan_raw = shot.get("wan_request_path")
        if not isinstance(wan_raw, str) or not wan_raw:
            _fail(f"{shot_id}: thieu 'request_paths.wan'")
    return shots


def _validate_wan_request(wan: dict, shot_id: str) -> dict:
    if not isinstance(wan, dict):
        _fail(f"{shot_id}: wan-request phai la JSON object")
    for key in REQUIRED_WAN_KEYS:
        if key not in wan:
            _fail(f"{shot_id}: wan-request thieu key '{key}'")
    if wan["shot_id"] != shot_id:
        _fail(
            f"{shot_id}: wan-request shot_id={wan['shot_id']!r} "
            f"khong khop manifest"
        )
    duration = wan["duration_sec"]
    fps = wan["fps"]
    count = wan["frame_count"]
    if not _is_number(duration) or duration <= 0:
        _fail(f"{shot_id}: wan-request duration_sec phai > 0")
    if not _is_number(fps) or fps <= 0:
        _fail(f"{shot_id}: wan-request fps phai > 0")
    if not isinstance(count, int) or count <= 0:
        _fail(f"{shot_id}: wan-request frame_count phai la so nguyen > 0")
    if not isinstance(wan["prompt"], str) or not wan["prompt"].strip():
        _fail(f"{shot_id}: wan-request prompt phai la chuoi khong rong")
    if not isinstance(wan["negative_prompt"], str):
        _fail(f"{shot_id}: wan-request negative_prompt phai la chuoi")
    frames = wan["frames"]
    if not isinstance(frames, list):
        _fail(f"{shot_id}: wan-request frames phai la danh sach")
    if len(frames) != count:
        _fail(
            f"{shot_id}: wan-request frames co {len(frames)} frame, "
            f"khac frame_count={count}"
        )
    for index, frame in enumerate(frames):
        where = f"{shot_id}: wan-request frames[{index}]"
        if not isinstance(frame, dict):
            _fail(f"{where} phai la object")
        for key in REQUIRED_FRAME_KEYS:
            if key not in frame:
                _fail(f"{where} thieu key '{key}'")
    return wan


# --------------------------------------------------------------- workflow
def build_workflow(wan: dict, resolution: tuple[int, int], *,
                   seed=_UNSET,
                   steps=_UNSET,
                   cfg=_UNSET,
                   sampler_name=_UNSET,
                   scheduler=_UNSET,
                   denoise=_UNSET,
                   profile=None,
                   unet_name: str | None = None,
                   clip_name: str | None = None,
                   vae_name: str | None = None,
                   controlnet_name: str | None = None,
                   enable_controlnet: bool | None = None,
                   controlnet_batch_mode: str | None = None,
                   conditioning_dir: str | None = None,
                   reference_image: str | None = None,
                   loras: list[dict] | None = None,
                   post_processing: dict | None = None) -> dict:
    """Build one ComfyUI API-format workflow for a shot.

    Node graph (ASSUMPTION -- see module docstring; node ids are
    strings, links are [node_id, output_index]):

        1 UNETLoader -> 9 KSampler.model
        2 CLIPLoader -> 5/6 CLIPTextEncode.clip
        3 VAELoader  -> 8 WanImageToVideo.vae, 10 VAEDecode.vae
        4 LoadImage  -> 8 WanImageToVideo.start_image
          (image = reference_image neu truyen, mac dinh
          ``<shot_id>_reference.png`` placeholder Phase 3; export
          truyen duong dan that ``conditioning/<shot_id>/...``)
        5 CLIPTextEncode (positive = wan prompt)
        6 CLIPTextEncode (negative = wan negative_prompt)
        7 EmptyLatentImage (width/height/batch_size=frame_count)
        8 WanImageToVideo (positive/negative conditioned)
        9 KSampler (positive/negative from 8, latent from 7)
        10 VAEDecode (samples from 9)
        11 SaveImage (filename_prefix frames/<shot_id>/frame_)
        12 ControlNetLoader (chi khi enable_controlnet=true)
        13 ControlNetApplyAdvanced (chi khi enable_controlnet=true;
          positive=["8", 0], negative=["8", 1], control_net=["12", 0],
          image=["14", 0]; KSampler.positive chuyen sang ["13", 0],
          negative sang ["13", 1])
        14 LoadImage (chi khi enable_controlnet=true;
          image="cond_0000.png" -- ten file trong ComfyUI/input/,
          chi frame cond dau tien)

    Model / sampler / resolution lay tu explicit kwarg > profile >
    default (xem _resolve_value). Rieng seed: ham nay KHONG ap dung
    seed_mode (khong biet thu tu shot); export_comfyui_bundle ap
    dung seed_mode roi truyen seed tuong minh vao day.
    """
    shot_id = wan["shot_id"]
    frame_count = wan["frame_count"]
    width, height = resolution
    resolved_profile = _resolve_profile(profile) if profile is not None else None
    sampler = resolved_profile["sampler"] if resolved_profile else {}
    models = resolved_profile["models"] if resolved_profile else {}
    # Thu tu uu tien: explicit kwarg > profile > default. Rieng seed:
    # build_workflow khong biet thu tu shot nen KHONG ap dung seed_mode;
    # export_comfyui_bundle ap dung seed_mode roi truyen seed tuong minh.
    # O day seed mac dinh la seed_base cua profile (hanh vi "fixed").
    seed = _resolve_value(seed, sampler.get("seed_base"), DEFAULT_SEED)
    steps = _resolve_value(steps, sampler.get("steps"), DEFAULT_STEPS)
    cfg = _resolve_value(cfg, sampler.get("cfg"), DEFAULT_CFG)
    sampler_name = _resolve_value(
        sampler_name, sampler.get("sampler_name"), DEFAULT_SAMPLER
    )
    scheduler = _resolve_value(
        scheduler, sampler.get("scheduler"), DEFAULT_SCHEDULER
    )
    denoise = _resolve_value(denoise, sampler.get("denoise"), DEFAULT_DENOISE)
    unet_name = (
        unet_name if unet_name is not None
        else models.get("unet_name", UNET_NAME)
    )
    clip_name = (
        clip_name if clip_name is not None
        else models.get("clip_name", CLIP_NAME)
    )
    vae_name = (
        vae_name if vae_name is not None
        else models.get("vae_name", VAE_NAME)
    )
    controlnet_name = (
        controlnet_name if controlnet_name is not None
        else models.get("controlnet_name")
    )
    if enable_controlnet is None:
        enable_controlnet = (
            resolved_profile["enable_controlnet"] if resolved_profile else False
        )
    if enable_controlnet and not controlnet_name:
        _fail(
            "enable_controlnet=true nhung thieu controlnet_name "
            "(profile.models.controlnet_name)"
        )
    if controlnet_batch_mode is None:
        controlnet_batch_mode = (
            resolved_profile.get("controlnet_batch_mode", "directory")
            if resolved_profile
            else "directory"
        )
    if controlnet_batch_mode not in ("directory", "single"):
        _fail(
            f"controlnet_batch_mode phai la 'directory' hoac 'single', "
            f"got {controlnet_batch_mode!r}"
        )
    reference_image = reference_image or f"{shot_id}_reference.png"
    workflow = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": unet_name, "weight_dtype": "default"},
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": clip_name, "type": "wan",
                       "device": "default"},
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": vae_name},
        },
        "4": {
            "class_type": "LoadImage",
            "inputs": {"image": reference_image},
        },
        "5": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": wan["prompt"], "clip": ["2", 0]},
        },
        "6": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": wan["negative_prompt"], "clip": ["2", 0]},
        },
        "7": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": width, "height": height,
                       "batch_size": frame_count},
        },
        "8": {
            "class_type": "WanImageToVideo",
            "inputs": {
                "positive": ["5", 0],
                "negative": ["6", 0],
                "vae": ["3", 0],
                "width": width,
                "height": height,
                "length": frame_count,
                "batch_size": frame_count,
                "start_image": ["4", 0],
            },
        },
        "9": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": cfg,
                "sampler_name": sampler_name,
                "scheduler": scheduler,
                "denoise": denoise,
                "model": ["1", 0],
                "positive": ["8", 0],
                "negative": ["8", 1],
                "latent_image": ["7", 0],
            },
        },
        "10": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["9", 0], "vae": ["3", 0]},
        },
        "11": {
            "class_type": "SaveImage",
            "inputs": {
                "filename_prefix": f"frames/{shot_id}/frame_",
                "images": ["10", 0],
            },
        },
    }
    if enable_controlnet:
        # DA KIEM CHUNG dinh nghia node tu docs chinh thuc ComfyUI
        # (ControlNetApplyAdvanced; ControlNetApply cu da deprecated
        # tu v0.2.3, chi nhan 1 conditioning, khong co start/end
        # percent): node 13 nhan ca positive ["8", 0] va negative
        # ["8", 1], control_net ["12", 0], image la LINK ["14", 0]
        # tu node LoadImage moi (id 14) tro toi cond_0000.png (chi
        # frame cond dau tien; ca chuoi cond_%04d.png da co trong
        # bundle nhung khong co core node nao nap pattern PNG nen
        # khong noi vao workflow). Input vae cua Advanced la optional
        # (chi can cho latent-space ControlNet) nen khong dua vao.
        # KSampler.positive/negative chuyen tu WanImageToVideo (8)
        # sang ControlNetApplyAdvanced (13).
        workflow["12"] = {
            "class_type": "ControlNetLoader",
            "inputs": {"controlnet_name": controlnet_name},
        }
        workflow["13"] = {
            "class_type": "ControlNetApplyAdvanced",
            "inputs": {
                "positive": ["8", 0],
                "negative": ["8", 1],
                "control_net": ["12", 0],
                "image": ["14", 0],
                "strength": 1.0,
                "start_percent": 0.0,
                "end_percent": 1.0,
            },
        }
        if controlnet_batch_mode == "directory":
            cond_dir_str = conditioning_dir or f"conditioning/{shot_id}"
            workflow["14"] = {
                "class_type": "VHS_LoadImages",
                "inputs": {
                    "directory": cond_dir_str,
                    "frame_load_cap": frame_count,
                    "skip_first_images": 0,
                    "select_every_nth": 1,
                },
            }
        else:
            workflow["14"] = {
                "class_type": "LoadImage",
                "inputs": {"image": "cond_0000.png"},
            }
        workflow["9"]["inputs"]["positive"] = ["13", 0]
        workflow["9"]["inputs"]["negative"] = ["13", 1]
    if loras:
        cur_model = workflow["9"]["inputs"]["model"]
        cur_clip = workflow["5"]["inputs"]["clip"]
        next_id = 20
        triggers: list[str] = []
        base_prompt = workflow["5"]["inputs"]["text"]
        for lora in loras:
            node_id = str(next_id)
            next_id += 1
            workflow[node_id] = {
                "class_type": "LoraLoader",
                "inputs": {
                    "lora_name": lora["filename"],
                    "strength_model": float(lora.get("strength_model", 1.0)),
                    "strength_clip": float(lora.get("strength_clip", 1.0)),
                    "model": cur_model,
                    "clip": cur_clip,
                },
            }
            cur_model = [node_id, 0]
            cur_clip = [node_id, 1]
            tw = (lora.get("trigger_word") or "").strip()
            if tw and tw not in triggers and tw not in base_prompt:
                triggers.append(tw)
        workflow["9"]["inputs"]["model"] = cur_model
        workflow["5"]["inputs"]["clip"] = cur_clip
        workflow["6"]["inputs"]["clip"] = cur_clip
        if triggers:
            prefix = ", ".join(triggers)
            workflow["5"]["inputs"]["text"] = (
                f"{prefix}, {base_prompt}" if base_prompt else prefix
            )
    pp = (
        post_processing
        if post_processing is not None
        else (resolved_profile.get("post_processing") if resolved_profile else None)
    )
    if pp:
        cur_image = ["10", 0]
        next_pp_id = 30
        if pp.get("enable_upscale", False):
            upscale_model = pp.get("upscale_model", "RealESRGAN_x4plus.pth")
            loader_id = str(next_pp_id)
            upscale_id = str(next_pp_id + 1)
            next_pp_id += 2
            workflow[loader_id] = {
                "class_type": "UpscaleModelLoader",
                "inputs": {
                    "model_name": upscale_model,
                },
            }
            workflow[upscale_id] = {
                "class_type": "ImageUpscaleWithModel",
                "inputs": {
                    "upscale_model": [loader_id, 0],
                    "image": cur_image,
                },
            }
            cur_image = [upscale_id, 0]
        if pp.get("enable_interpolation", False):
            multiplier = int(pp.get("interpolation_multiplier", 2))
            rife_id = str(next_pp_id)
            next_pp_id += 1
            workflow[rife_id] = {
                "class_type": "RIFE VFI",
                "inputs": {
                    "ckpt_name": "rife47.pth",
                    "clear_cache_after_n_frames": 10,
                    "multiplier": multiplier,
                    "fast_mode": True,
                    "ensemble": True,
                    "scale_factor": 1.0,
                    "frames": cur_image,
                },
            }
            cur_image = [rife_id, 0]
        workflow["11"]["inputs"]["images"] = cur_image
        for node in workflow.values():
            if isinstance(node, dict) and node.get("class_type") == "VHS_VideoCombine":
                node.setdefault("inputs", {})["images"] = cur_image
    return workflow


def build_pose_sequence(wan: dict,
                        resolution: tuple[int, int]) -> dict:
    """Per-frame conditioning sidecar: wan-request frames[] verbatim."""
    width, height = resolution
    return {
        "shot_id": wan["shot_id"],
        "frame_count": wan["frame_count"],
        "fps": wan["fps"],
        "duration_sec": wan["duration_sec"],
        "width": width,
        "height": height,
        "source_model": wan.get("model", "wan-controlnet"),
        "source": "wan-request frames[] verbatim (root / "
                  "prop_angles_deg / contacts, 1 entry / frame)",
        "controlnet_mapping_assumption": (
            "Cach map frames[] thanh conditioning ControlNet (render "
            "moi frame thanh anh control roi noi qua ControlNetLoader / "
            "ControlNetApplyAdvanced + LoadImage) CHUA KIEM CHUNG tren "
            "ComfyUI that; workflow chi them node ControlNet khi "
            "enable_controlnet=true (xem build_workflow)."
        ),
        "frames": copy.deepcopy(wan["frames"]),
    }


# --------------------------------------------------------------- bundle texts
def _bundle_readme(sequence_id: str, shots: list[dict],
                   resolution: list[int], warnings: list[str],
                   enable_controlnet: bool = False) -> str:
    lines = [
        "# ComfyUI bundle",
        "",
        f"Sequence: `{sequence_id}` -- xuat tu sequence-manifest.json "
        "bang generation-adapter/drivers/comfyui_exporter.py.",
        "",
        "## Chay nhu the nao",
        "",
        "1. Cai ComfyUI (ban ho tro Wan 2.1 image-to-video) va chay "
        f"o {DEFAULT_COMFYUI_URL} (mac dinh).",
        "2. Anh tham chieu moi shot DA DUOC SINH san (xem bang duoi "
        "day): file `conditioning/<shot_id>/<shot_id>_reference.png` "
        "trong bundle -- copy vao thu muc anh dau vao cua ComfyUI, "
        "hoac sua node LoadImage (id 4) trong workflow.",
        "3. Sua ten file model trong node 1/2/3 theo file da cai "
        "(UNETLoader / CLIPLoader / VAELoader).",
        "4. Chay batch (tu thu muc repo):",
        "",
        "```bash",
        "python3 run_comfyui_batch.py",
        "```",
        "",
        "Script se POST tung workflow toi ComfyUI, cho du frame, tao "
        "symlink `shot-001`/... roi goi `cli.py render-ffmpeg "
        "--frames-dir <bundle>/frames`. Render chi chay khi preview "
        "da duoc duyet (`preview-approved.json`); neu chua duyet thi "
        "render-ffmpeg tra exit 3 -- chay `python3 cli.py approve "
        "<manifest>` sau khi xem HTML preview.",
        "",
        "## Shot",
        "",
        "| shot_id | frame_count | resolution | reference image |",
        "|---|---|---|---|",
    ]
    for shot in shots:
        lines.append(
            f"| {shot['shot_id']} | {shot['frame_count']} | "
            f"{shot['resolution'][0]}x{shot['resolution'][1]} | "
            f"{shot['reference_image']} "
            f"({shot['reference_image_status']}) |"
        )
    if enable_controlnet:
        lines += [
            "",
            "## ControlNet",
            "",
            "Profile bat ControlNet: moi workflow them ControlNetLoader "
            "(id 12) + ControlNetApplyAdvanced (id 13) + VHS_LoadImages "
            "(id 14, mac dinh `controlnet_batch_mode: 'directory'` nap toan "
            "bo chuoi `cond_%04d.png` theo `frame_load_cap = frame_count`; "
            "hoac `LoadImage` voi `cond_0000.png` khi `controlnet_batch_mode: "
            "'single'`). Can cai `ComfyUI-VideoHelperSuite` cho node "
            "`VHS_LoadImages`.",
        ]
    if (isinstance(resolution, list) and len(resolution) == 2
            and all(isinstance(v, int) for v in resolution)):
        res_text = f"{resolution[0]}x{resolution[1]}"
    else:
        res_text = "; ".join(
            f"{s['shot_id']}: {s['resolution'][0]}x{s['resolution'][1]}"
            for s in shots
        )
    lines += [
        "",
        "## Ghi chu ve resolution",
        "",
        f"- Resolution dung: {res_text}. ",
        "- Width/height KHONG CO o dau trong blueprint / payload / "
        "request / manifest. Nguon duy nhat: "
        "`pipeline/sequence_timeline.py` "
        f"(`DEFAULT_RESOLUTION = {DEFAULT_RESOLUTION}`, ham "
        "`read_resolution` theo thu tu shot -> manifest -> "
        "payload.global_scene_lock; khong co thi mac dinh 1280x720).",
        "",
        "## Gia dinh CHUA KIEM CHUNG (ComfyUI that)",
        "",
        "Grep toan repo = 0 ket qua cho ComfyUI / WanImageToVideo / "
        "KSampler / CLIPTextEncode / SaveImage. Cac muc duoi day la "
        "gia dinh theo chuan ComfyUI/Wan pho bien, phai kiem tra tren "
        "ComfyUI that truoc khi dung cho san luong that:",
        "",
    ]
    for item in ASSUMPTIONS:
        lines.append(f"- {item}")
    if warnings:
        lines += ["", "## Canh bao luc xuat", ""]
        for warning in warnings:
            lines.append(f"- {warning}")
    lines.append("")
    return "\n".join(lines)


_BATCH_SCRIPT_TEMPLATE = '''#!/usr/bin/env python3
"""Chay ComfyUI batch cho bundle nay, roi render bang FFmpeg.

DUOC SINH TU DONG boi generation-adapter/drivers/comfyui_exporter.py
-- sua tay neu can (duong dan/mac dinh nam o phan hang ben duoi).

Luong chay (tuan tu theo tung shot):
  0. Preflight: kiem tra reference image / cond frames / ComfyUI
     server; loi thi dung truoc khi POST (xem preflight_check).
     Chay rieng: python3 run_comfyui_batch.py --check
  1. POST workflow (ComfyUI API format) toi {url}/prompt
     (mac dinh http://127.0.0.1:8188/prompt) bang urllib.request;
     nhan prompt_id.
  2. Poll GET {url}/history/<prompt_id> toi khi co outputs.
  3. Cho du frame trong <comfyui-output-dir>/frames/<shot_id>/
     (mac dinh: <bundle>/frames/<shot_id>/, tuc la gia dinh output
     cua ComfyUI tro ve bundle) -- SaveImage ghi
     frames/<shot_id>/frame_*.png, can dung frame_count file.
  4. Tao symlink <bundle>/frames/shot-001 -> .../frames/<shot_id>
     (layout ma cli.py render-ffmpeg --frames-dir yeu cau:
     <frames-dir>/shot-001/frame_0000.png).
  5. Go `python3 cli.py render-ffmpeg <manifest> --frames-dir
     <bundle>/frames --output-dir <bundle>/video`. Render can
     preview da duyet; neu chua duyet, render-ffmpeg tra exit 3
     (xem README cua bundle).

Chi dung stdlib (urllib.request / subprocess). Khong goi ComfyUI
that trong test -- test mock urllib.request.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BUNDLE_DIR = Path("@@BUNDLE_DIR@@")
MANIFEST_PATH = "@@MANIFEST_PATH@@"
CLI_PATH = "@@CLI_PATH@@"
DEFAULT_COMFYUI_URL = "@@COMFYUI_URL@@"
SHOTS = json.loads("""@@SHOTS_JSON@@""")
ENABLE_CONTROLNET = @@ENABLE_CONTROLNET@@
CONTROLNET_BATCH_MODE = "@@CONTROLNET_BATCH_MODE@@"


def _post_json(url: str, payload: dict, timeout: float = 60.0) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"khong goi duoc ComfyUI {url}: {exc}") from exc


def _get_json(url: str, timeout: float = 60.0) -> dict:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"khong goi duoc ComfyUI {url}: {exc}") from exc


def preflight_check(bundle_dir, manifest_path, *, comfyui_url,
                    require_controlnet=False,
                    controlnet_batch_mode=CONTROLNET_BATCH_MODE) -> dict:
    """Kiem tra bundle truoc khi submit prompt nao.

    (a) moi shot co <shot_id>_reference.png ton tai va size > 0;
    (b) khi require_controlnet: chuoi cond_%04d.png du frame_count
    (thieu thi liet ke toi da 10 file);
    (c) GET {comfyui_url}/system_stats (timeout 5s) -- server chua bat
    thi error ro rang. Tra {"ok", "errors", "warnings"}.
    """
    bundle_dir = Path(bundle_dir)
    errors: list[str] = []
    warnings: list[str] = []
    if not Path(manifest_path).is_file():
        errors.append(f"khong tim thay manifest: {manifest_path}")
    for shot in SHOTS:
        shot_id = shot["shot_id"]
        cond_dir = bundle_dir / "conditioning" / shot_id
        ref = cond_dir / f"{shot_id}_reference.png"
        if not ref.is_file() or ref.stat().st_size == 0:
            errors.append(
                f"{shot_id}: thieu reference image {ref} "
                "(khong ton tai hoac rong)"
            )
        if require_controlnet:
            missing = []
            for i in range(shot["frame_count"]):
                path = cond_dir / f"cond_{i:04d}.png"
                if not path.is_file() or path.stat().st_size == 0:
                    missing.append(path.name)
            if missing:
                shown = ", ".join(missing[:10])
                extra = (
                    f" (+{len(missing) - 10} file nua)"
                    if len(missing) > 10
                    else ""
                )
                errors.append(
                    f"{shot_id}: thieu {len(missing)} cond frame "
                    f"({shown}){extra}"
                )
    url = f"{comfyui_url.rstrip('/')}/system_stats"
    server_ok = False
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            status = getattr(resp, "status", 200)
            resp.read()
            if status != 200:
                errors.append(f"ComfyUI {url} tra HTTP {status}")
            else:
                server_ok = True
    except urllib.error.URLError as exc:
        errors.append(
            f"ComfyUI server chưa bật tại {comfyui_url} ({exc})"
        )
    except Exception as exc:  # noqa: BLE001 -- preflight: bao loi ro
        errors.append(f"khong kiem tra duoc ComfyUI {url}: {exc}")
    lora_names: list[str] = []
    upscale_models: list[str] = []
    need_upscale = False
    need_rife = False
    workflows_dir = bundle_dir / "workflows"
    if workflows_dir.is_dir():
        for wf_path in sorted(workflows_dir.glob("*.comfyui.json")):
            try:
                wf_data = json.loads(wf_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if isinstance(wf_data, dict):
                for node in wf_data.values():
                    if not isinstance(node, dict):
                        continue
                    ctype = node.get("class_type")
                    inputs = node.get("inputs") or {}
                    if ctype == "LoraLoader":
                        lname = inputs.get("lora_name")
                        if isinstance(lname, str) and lname and lname not in lora_names:
                            lora_names.append(lname)
                    elif ctype == "UpscaleModelLoader":
                        need_upscale = True
                        mname = inputs.get("model_name")
                        if isinstance(mname, str) and mname and mname not in upscale_models:
                            upscale_models.append(mname)
                    elif ctype == "ImageUpscaleWithModel":
                        need_upscale = True
                    elif ctype == "RIFE VFI":
                        need_rife = True
    need_vhs = server_ok and require_controlnet and controlnet_batch_mode == "directory"
    if server_ok and (need_vhs or lora_names or need_upscale or upscale_models or need_rife):
        obj_url = f"{comfyui_url.rstrip('/')}/object_info"
        obj_info = None
        try:
            with urllib.request.urlopen(obj_url, timeout=5) as resp:
                status = getattr(resp, "status", 200)
                body = resp.read().decode("utf-8")
                if status != 200:
                    if need_vhs:
                        warnings.append(
                            f"Khong kiem tra duoc custom node 'VHS_LoadImages' qua "
                            f"{obj_url} (HTTP {status}). Hay cai dat "
                            "'ComfyUI-VideoHelperSuite' qua ComfyUI Manager."
                        )
                    if lora_names:
                        warnings.append(
                            f"Khong kiem tra duoc LoRA tren ComfyUI qua {obj_url} (HTTP {status})."
                        )
                    if need_upscale or upscale_models:
                        warnings.append(
                            f"Khong kiem tra duoc Upscale node/model tren ComfyUI qua {obj_url} (HTTP {status})."
                        )
                    if need_rife:
                        warnings.append(
                            f"Khong kiem tra duoc custom node 'RIFE VFI' qua {obj_url} (HTTP {status}). "
                            "Hay cai dat 'ComfyUI-Frame-Interpolation' qua ComfyUI Manager."
                        )
                else:
                    obj_info = json.loads(body)
        except Exception as exc:  # noqa: BLE001 -- non-blocking warning
            if need_vhs:
                warnings.append(
                    f"Khong kiem tra duoc custom node 'VHS_LoadImages' qua {obj_url} "
                    f"({exc}). Hay dam bao da cai 'ComfyUI-VideoHelperSuite' qua ComfyUI Manager."
                )
            if lora_names:
                warnings.append(
                    f"Khong kiem tra duoc LoRA tren ComfyUI qua {obj_url} ({exc})."
                )
            if need_upscale or upscale_models:
                warnings.append(
                    f"Khong kiem tra duoc Upscale node/model tren ComfyUI qua {obj_url} ({exc})."
                )
            if need_rife:
                warnings.append(
                    f"Khong kiem tra duoc custom node 'RIFE VFI' qua {obj_url} ({exc}). "
                    "Hay dam bao da cai 'ComfyUI-Frame-Interpolation' qua ComfyUI Manager."
                )
        if isinstance(obj_info, dict):
            if need_vhs and "VHS_LoadImages" not in obj_info:
                warnings.append(
                    "Thieu custom node 'VHS_LoadImages' tren ComfyUI server. "
                    "Hay cai dat 'ComfyUI-VideoHelperSuite' qua ComfyUI Manager "
                    "de chay ControlNet batch."
                )
            if lora_names:
                lora_node_info = obj_info.get("LoraLoader")
                available_loras: list[str] = []
                if isinstance(lora_node_info, dict):
                    req = (lora_node_info.get("input") or {}).get("required") or {}
                    raw_spec = req.get("lora_name")
                    if isinstance(raw_spec, list) and raw_spec and isinstance(raw_spec[0], list):
                        available_loras = [str(x) for x in raw_spec[0]]
                for lname in lora_names:
                    if available_loras and lname not in available_loras:
                        warnings.append(
                            f"Thieu file LoRA '{lname}' trong models/loras/ cua ComfyUI server."
                        )
                    elif not available_loras:
                        warnings.append(
                            f"Khong xac minh duoc LoRA '{lname}' trong LoraLoader /object_info."
                        )
            if need_upscale and "ImageUpscaleWithModel" not in obj_info:
                warnings.append(
                    "Thieu custom node 'ImageUpscaleWithModel' tren ComfyUI server."
                )
            if upscale_models:
                up_node_info = obj_info.get("UpscaleModelLoader")
                available_up_models: list[str] = []
                if isinstance(up_node_info, dict):
                    req = (up_node_info.get("input") or {}).get("required") or {}
                    raw_spec = req.get("model_name")
                    if isinstance(raw_spec, list) and raw_spec and isinstance(raw_spec[0], list):
                        available_up_models = [str(x) for x in raw_spec[0]]
                for mname in upscale_models:
                    if available_up_models and mname not in available_up_models:
                        warnings.append(
                            f"Thieu file upscale model '{mname}' trong models/upscale_models/ cua ComfyUI server."
                        )
                    elif not available_up_models:
                        warnings.append(
                            f"Khong xac minh duoc upscale model '{mname}' trong UpscaleModelLoader /object_info."
                        )
            if need_rife and "RIFE VFI" not in obj_info:
                warnings.append(
                    "Thieu custom node 'RIFE VFI' tren ComfyUI server. "
                    "Hay cai dat 'ComfyUI-Frame-Interpolation' qua ComfyUI Manager."
                )
    return {"ok": not errors, "errors": errors, "warnings": warnings}


def submit_prompt(comfyui_url: str, workflow: dict) -> str:
    """POST workflow toi /prompt; tra prompt_id."""
    data = _post_json(
        f"{comfyui_url.rstrip('/')}/prompt",
        {"prompt": workflow, "client_id": "comfyui-exporter"},
    )
    prompt_id = data.get("prompt_id")
    if not prompt_id:
        raise RuntimeError(f"ComfyUI /prompt khong tra prompt_id: {data}")
    return prompt_id


def wait_prompt(comfyui_url: str, prompt_id: str,
                timeout_sec: float = 1800.0,
                poll_sec: float = 5.0) -> dict:
    """Poll /history/<prompt_id> toi khi co outputs (hoac loi/timeout)."""
    base = comfyui_url.rstrip("/")
    deadline = time.monotonic() + timeout_sec
    while True:
        history = _get_json(f"{base}/history/{prompt_id}")
        entry = history.get(prompt_id) if isinstance(history, dict) else None
        if entry:
            outputs = entry.get("outputs")
            if outputs:
                return outputs
            status = entry.get("status", {})
            if isinstance(status, dict) and status.get("status_str") == "error":
                raise RuntimeError(
                    f"ComfyUI bao loi cho prompt {prompt_id}: {status}"
                )
        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"cho ComfyUI prompt {prompt_id} qua {timeout_sec}s"
            )
        time.sleep(poll_sec)


def count_frames(directory: Path) -> int:
    """So file frame_*.png co kich thuoc > 0 trong thu muc."""
    directory = Path(directory)
    if not directory.is_dir():
        return 0
    return sum(
        1 for path in directory.glob("frame_*.png")
        if path.is_file() and path.stat().st_size > 0
    )


def wait_for_frames(directory: Path, expected: int,
                    timeout_sec: float = 1800.0,
                    poll_sec: float = 5.0) -> int:
    """Cho toi khi thu muc co du `expected` frame (hoac timeout)."""
    deadline = time.monotonic() + timeout_sec
    while True:
        found = count_frames(directory)
        if found >= expected:
            return found
        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"thieu frame trong {directory}: co {found}, "
                f"can {expected} sau {timeout_sec}s"
            )
        time.sleep(poll_sec)


def link_shot_dir(bundle_frames_dir: Path, shot_id: str, order: int,
                  source_dir: Path) -> Path:
    """Tao symlink <bundle>/frames/shot-XXX -> <source>/frames/<shot_id>.

    render-ffmpeg --frames-dir yeu cau layout shot-001/frame_0000.png,
    trong khi SaveImage ghi theo shot_id. Symlink noi hai layout.
    Neu khong tao duoc symlink thi copy (kem canh bao).
    """
    link = Path(bundle_frames_dir) / f"shot-{int(order):03d}"
    source = Path(source_dir)
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        raise RuntimeError(
            f"{link} da ton tai va khong phai symlink -- doi ten hoac "
            "xoa thu muc nay truoc khi chay batch"
        )
    try:
        os.symlink(source, link, target_is_directory=True)
    except OSError:
        print(f"Canh bao: khong symlink duoc {link}, se copy frame.",
              file=sys.stderr)
        shutil.copytree(source, link)
    return link


def run_render_ffmpeg(cli: str, manifest: str, frames_dir: Path,
                      output_dir: Path) -> int:
    cmd = [
        sys.executable, cli, "render-ffmpeg", manifest,
        "--frames-dir", str(frames_dir),
        "--output-dir", str(output_dir),
    ]
    print("Chay: " + " ".join(cmd))
    return subprocess.run(cmd).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Chay ComfyUI batch cho bundle roi render-ffmpeg.")
    parser.add_argument("--bundle-dir", default=str(BUNDLE_DIR),
                        help="thu muc bundle (mac dinh: thu muc script)")
    parser.add_argument("--manifest", default=MANIFEST_PATH,
                        help="sequence-manifest.json goc")
    parser.add_argument("--cli", default=CLI_PATH,
                        help="duong dan cli.py cua repo")
    parser.add_argument("--comfyui-url", default=DEFAULT_COMFYUI_URL,
                        help="URL ComfyUI (mac dinh "
                             "http://127.0.0.1:8188)")
    parser.add_argument("--comfyui-output-dir", default=None,
                        help="thu muc output cua ComfyUI (mac dinh: "
                             "dung <bundle>/frames/<shot_id>/)")
    parser.add_argument("--output-dir", default=None,
                        help="thu muc video dau ra (mac dinh: "
                             "<bundle>/video)")
    parser.add_argument("--check", action="store_true",
                        help="chi chay preflight roi thoat (0 ok / 1 loi)")
    parser.add_argument("--timeout", type=float, default=1800.0,
                        help="timeout moi shot (giay)")
    parser.add_argument("--poll", type=float, default=5.0,
                        help="khoang poll ComfyUI (giay)")
    args = parser.parse_args(argv)
    bundle = Path(args.bundle_dir)
    preflight = preflight_check(
        bundle, args.manifest,
        comfyui_url=args.comfyui_url,
        require_controlnet=ENABLE_CONTROLNET,
    )
    for warning in preflight.get("warnings", []):
        print(f"Preflight canh bao: {warning}", file=sys.stderr)
    if not preflight["ok"]:
        for error in preflight["errors"]:
            print(f"Preflight loi: {error}", file=sys.stderr)
        return 1
    if args.check:
        print("Preflight OK: du reference image / cond frames, "
              "ComfyUI server phan hoi.")
        return 0
    frames_dir = bundle / "frames"
    output_dir = (
        Path(args.output_dir) if args.output_dir else bundle / "video"
    )
    try:
        for shot in SHOTS:
            shot_id = shot["shot_id"]
            workflow_path = bundle / "workflows" / f"{shot_id}.comfyui.json"
            with open(workflow_path, "r", encoding="utf-8") as fh:
                workflow = json.load(fh)
            print(f"[{shot_id}] POST {args.comfyui_url}/prompt ...")
            prompt_id = submit_prompt(args.comfyui_url, workflow)
            print(f"[{shot_id}] prompt_id={prompt_id}, cho hoan thanh ...")
            wait_prompt(args.comfyui_url, prompt_id,
                        timeout_sec=args.timeout, poll_sec=args.poll)
            if args.comfyui_output_dir:
                source_dir = (
                    Path(args.comfyui_output_dir) / "frames" / shot_id
                )
            else:
                source_dir = frames_dir / shot_id
            found = wait_for_frames(
                source_dir, shot["frame_count"],
                timeout_sec=args.timeout, poll_sec=args.poll,
            )
            print(f"[{shot_id}] du {found} frame trong {source_dir}")
            link_shot_dir(frames_dir, shot_id, shot["order"], source_dir)
        rc = run_render_ffmpeg(
            args.cli, args.manifest, frames_dir, output_dir
        )
        if rc == 3:
            print(
                "render-ffmpeg exit 3: preview chua duyet -- chay "
                f"python3 cli.py approve {args.manifest} sau khi xem HTML.",
                file=sys.stderr,
            )
        return rc
    except Exception as exc:  # noqa: BLE001 -- CLI: bao loi ro roi exit 1
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _batch_script_text(bundle_dir: Path, manifest_path: Path,
                       shots_table: list[dict],
                       comfyui_url: str,
                       enable_controlnet: bool = False,
                       controlnet_batch_mode: str = "directory") -> str:
    text = _BATCH_SCRIPT_TEMPLATE
    text = text.replace("@@BUNDLE_DIR@@", str(bundle_dir))
    text = text.replace("@@MANIFEST_PATH@@", str(manifest_path))
    text = text.replace("@@CLI_PATH@@", str(REPO_ROOT / "cli.py"))
    text = text.replace("@@COMFYUI_URL@@", comfyui_url)
    text = text.replace("@@SHOTS_JSON@@", json.dumps(shots_table))
    text = text.replace(
        "@@ENABLE_CONTROLNET@@",
        "True" if enable_controlnet else "False",
    )
    text = text.replace("@@CONTROLNET_BATCH_MODE@@", controlnet_batch_mode)
    return text


# --------------------------------------------------------------- export
def _load_asset_registry_module():
    if not ASSET_REGISTRY_MODULE_PATH.is_file():
        raise FileNotFoundError(
            f"khong tim thay asset_registry: {ASSET_REGISTRY_MODULE_PATH}"
        )
    spec = importlib.util.spec_from_file_location(
        "asset_registry", ASSET_REGISTRY_MODULE_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _resolve_asset_registry(asset_registry):
    if asset_registry is None:
        return None
    mod = _load_asset_registry_module()
    if isinstance(asset_registry, dict):
        return mod.AssetRegistry(asset_registry)
    return mod.AssetRegistry.from_file(asset_registry)


def _resolve_state_characters(sequence_state, manifest_dir: Path) -> list | None:
    if sequence_state is not None:
        if isinstance(sequence_state, dict):
            locks = sequence_state.get("global_locks") or {}
            return locks.get("characters") or []
        mod = _load_asset_registry_module()
        return mod.load_characters_from_state(sequence_state)
    auto_state = manifest_dir / "sequence-state.json"
    if auto_state.is_file():
        mod = _load_asset_registry_module()
        return mod.load_characters_from_state(auto_state)
    return None


def export_comfyui_bundle(manifest_path, output_dir, *,
                          seed=_UNSET,
                          steps=_UNSET,
                          cfg=_UNSET,
                          sampler_name=_UNSET,
                          scheduler=_UNSET,
                          denoise=_UNSET,
                          profile=None,
                          asset_registry=None,
                          sequence_state=None,
                          comfyui_url: str = DEFAULT_COMFYUI_URL,
                          overwrite: bool = False) -> dict:
    """Export a ComfyUI bundle from a sequence manifest.

    Phase 1 loads + validates EVERYTHING (manifest, render payloads,
    Wan requests) before writing anything, so a bad link/key fails
    fast with a clear ValueError and leaves no partial bundle.
    Phase 2 writes the bundle files, including the reference image
    and per-frame cond images rendered by conditioning_renderer.py
    (render_conditioning) -- see _run_conditioning_renderer. If the
    renderer file is missing, phase 2 fails fast with a clear
    FileNotFoundError before writing anything.

    Profile (``profile``: None | dict | str/Path): model / sampler /
    resolution mac dinh lay tu profile thay vi hard-code. Thu tu uu
    tien: explicit kwarg > profile > default. Resolution: shot >
    manifest > payload > profile > 1280x720. Seed: explicit seed thang
    moi shot; neu khong thi seed_mode cua profile -- "fixed":
    seed_base cho moi shot; "incremental": seed_base + index 0-based
    theo thu tu shot trong manifest.

    Returns the summary dict (also written to ``manifest.json``):
    sequence_id, manifest_path, output_dir, resolution [w, h],
    profile (effective, da validate), controlnet_enabled,
    shots[], total_frames, files[] (relative file paths),
    warnings[], assumptions[].
    """
    manifest_file = Path(manifest_path)
    if not manifest_file.is_file():
        raise FileNotFoundError(f"khong tim thay manifest: {manifest_file}")
    out_dir = Path(output_dir)
    if out_dir.exists() and any(out_dir.iterdir()) and not overwrite:
        raise FileExistsError(
            f"thu muc dich da ton tai va khong rong: {out_dir} "
            "(dung overwrite=True de ghi de)"
        )

    manifest = _load_json_file(manifest_file, "manifest")
    shots = _validate_manifest(manifest)

    # Profile: explicit kwarg > profile > default (xem _resolve_value).
    resolved_profile = _resolve_profile(profile)
    sampler = resolved_profile["sampler"] if resolved_profile else {}
    models = resolved_profile["models"] if resolved_profile else {}
    enable_controlnet = (
        resolved_profile["enable_controlnet"] if resolved_profile else False
    )
    controlnet_batch_mode = (
        resolved_profile.get("controlnet_batch_mode", "directory")
        if resolved_profile
        else "directory"
    )
    controlnet_name = models.get("controlnet_name")
    if enable_controlnet and not controlnet_name:
        _fail(
            "profile bat enable_controlnet nhung thieu "
            "models.controlnet_name"
        )
    resolved_seed = seed if seed is not _UNSET and seed is not None else None
    resolved_steps = _resolve_value(steps, sampler.get("steps"), DEFAULT_STEPS)
    resolved_cfg = _resolve_value(cfg, sampler.get("cfg"), DEFAULT_CFG)
    resolved_sampler = _resolve_value(
        sampler_name, sampler.get("sampler_name"), DEFAULT_SAMPLER
    )
    resolved_scheduler = _resolve_value(
        scheduler, sampler.get("scheduler"), DEFAULT_SCHEDULER
    )
    resolved_denoise = _resolve_value(
        denoise, sampler.get("denoise"), DEFAULT_DENOISE
    )
    resolved_unet = models.get("unet_name", UNET_NAME)
    resolved_clip = models.get("clip_name", CLIP_NAME)
    resolved_vae = models.get("vae_name", VAE_NAME)
    post_processing = (
        resolved_profile.get("post_processing") if resolved_profile else None
    )
    profile_resolution = None
    if resolved_profile is not None:
        res = resolved_profile["resolution"]
        profile_resolution = (res["width"], res["height"])
    base_dir = manifest_file.parent
    ordered = sorted(shots, key=lambda s: s.get("order", 0))

    # ---- phase 1: load + validate everything
    warnings: list[str] = []
    overall = manifest.get("overall_status")
    if overall is not None and overall != "PASS":
        warnings.append(
            f"manifest overall_status={overall!r} (khong phai PASS)"
        )
    resolved_registry = _resolve_asset_registry(asset_registry)
    state_characters = (
        _resolve_state_characters(sequence_state, manifest_file.parent)
        if resolved_registry is not None
        else None
    )
    sequence_loras = (
        resolved_registry.resolve_characters(state_characters)
        if resolved_registry is not None and state_characters is not None
        else None
    )
    prepared = []
    for shot in ordered:
        shot_id = shot["shot_id"]
        payload_path = _resolve_linked_path(
            shot["render_payload_path"], base_dir, "render-payload", shot_id
        )
        request_paths = shot.get("request_paths") or {}
        wan_raw = request_paths.get("wan") or shot.get("wan_request_path")
        wan_path = _resolve_linked_path(
            wan_raw, base_dir, "wan-request", shot_id
        )
        payload = _load_json_file(payload_path, f"{shot_id} render-payload")
        lock = payload.get("global_scene_lock", {})
        if not isinstance(lock, dict):
            _fail(
                f"{shot_id}: render-payload global_scene_lock phai la object"
            )
        wan = _load_json_file(wan_path, f"{shot_id} wan-request")
        _validate_wan_request(wan, shot_id)
        resolution = _read_resolution(manifest, shot, payload)
        source = _resolution_source(manifest, shot, payload)
        if source == "default:1280x720" and profile_resolution is not None:
            resolution = profile_resolution
            source = "profile"
        if source == "default:1280x720":
            warnings.append(
                f"{shot_id}: khong co resolution trong shot/manifest/"
                "payload/profile -- dung mac dinh 1280x720 (xem "
                "pipeline/sequence_timeline.py DEFAULT_RESOLUTION)"
            )
        computed = round(wan["duration_sec"] * wan["fps"])
        if computed != wan["frame_count"]:
            warnings.append(
                f"{shot_id}: frame_count={wan['frame_count']} != "
                f"round(duration*fps)={computed}"
            )
        # Anh tham chieu that duoc sinh o phase 2 bang conditioning
        # renderer (xem _run_conditioning_renderer); khong con warning
        # "khong co reference image" nhu Phase 3.
        reference_image = f"{shot_id}_reference.png"
        prepared.append({
            "shot": shot,
            "shot_id": shot_id,
            "order": shot.get("order", len(prepared) + 1),
            "wan": wan,
            "lock": lock,
            "payload_path": payload_path,
            "wan_path": wan_path,
            "resolution": resolution,
            "resolution_source": source,
            "reference_image": reference_image,
        })

    # ---- phase 2: write the bundle (sau khi validate xong).
    # Load renderer TRUOC khi ghi file nao: neu file chua co thi loi
    # ro rang ngay, khong de lai bundle do.
    renderer = _load_conditioning_renderer()
    if overwrite and out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "workflows").mkdir(parents=True, exist_ok=True)
    (out_dir / "conditioning").mkdir(parents=True, exist_ok=True)
    (out_dir / "frames").mkdir(parents=True, exist_ok=True)

    shots_summary = []
    files: list[str] = []
    total_frames = 0
    injected_loras_by_id: dict[str, dict] = {}
    for index, item in enumerate(prepared):
        shot_id = item["shot_id"]
        wan = item["wan"]
        resolution = item["resolution"]
        cond_dir = out_dir / "conditioning" / shot_id
        cond_dir.mkdir(parents=True, exist_ok=True)
        cond_result = _run_conditioning_renderer(
            renderer, item["payload_path"], item["wan_path"],
            cond_dir, resolution, shot_id, wan["frame_count"],
        )
        reference_rel = _bundle_rel_path(
            cond_result["reference_png"], out_dir,
            f"conditioning/{shot_id}/{shot_id}_reference.png",
        )
        cond_rel = [
            _bundle_rel_path(
                path, out_dir,
                f"conditioning/{shot_id}/{Path(path).name}",
            )
            for path in cond_result["cond_frames"]
        ]
        files.append(reference_rel)
        files.extend(cond_rel)
        if resolved_seed is not None:
            shot_seed = resolved_seed
        elif resolved_profile is not None:
            shot_seed = _seed_for_order(resolved_profile, index)
        else:
            shot_seed = DEFAULT_SEED
        shot_loras = None
        if resolved_registry is not None:
            if sequence_loras is not None:
                shot_loras = sequence_loras
            else:
                shot_loras = resolved_registry.resolve_characters(
                    item["lock"].get("characters", [])
                )
            for lspec in shot_loras:
                injected_loras_by_id.setdefault(lspec["character_id"], lspec)
        workflow = build_workflow(
            wan, resolution, seed=shot_seed, steps=resolved_steps,
            cfg=resolved_cfg, sampler_name=resolved_sampler,
            scheduler=resolved_scheduler, denoise=resolved_denoise,
            unet_name=resolved_unet, clip_name=resolved_clip,
            vae_name=resolved_vae, controlnet_name=controlnet_name,
            enable_controlnet=enable_controlnet,
            controlnet_batch_mode=controlnet_batch_mode,
            conditioning_dir=f"conditioning/{shot_id}",
            reference_image=reference_rel,
            loras=shot_loras,
            post_processing=post_processing,
        )
        workflow_rel = f"workflows/{shot_id}.comfyui.json"
        with open(out_dir / workflow_rel, "w", encoding="utf-8") as fh:
            json.dump(workflow, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        files.append(workflow_rel)
        pose = build_pose_sequence(wan, resolution)
        pose_rel = f"conditioning/{shot_id}_pose_sequence.json"
        with open(out_dir / pose_rel, "w", encoding="utf-8") as fh:
            json.dump(pose, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        files.append(pose_rel)
        (out_dir / "frames" / shot_id).mkdir(parents=True, exist_ok=True)
        total_frames += wan["frame_count"]
        shots_summary.append({
            "shot_id": shot_id,
            "order": item["order"],
            "frame_count": wan["frame_count"],
            "fps": wan["fps"],
            "duration_sec": wan["duration_sec"],
            "resolution": list(resolution),
            "resolution_source": item["resolution_source"],
            "workflow": workflow_rel,
            "conditioning": pose_rel,
            "frames_dir": f"frames/{shot_id}",
            "reference_image": reference_rel,
            "reference_image_status": "ready",
            "conditioning_frames": cond_rel,
            "controlnet": enable_controlnet,
            "seed": shot_seed,
        })

    resolutions = {tuple(s["resolution"]) for s in shots_summary}
    summary_resolution = (
        list(shots_summary[0]["resolution"]) if len(resolutions) == 1
        else [s["resolution"] for s in shots_summary]
    )
    shots_table = [
        {
            "shot_id": s["shot_id"],
            "order": s["order"],
            "frame_count": s["frame_count"],
        }
        for s in shots_summary
    ]
    script_rel = "run_comfyui_batch.py"
    with open(out_dir / script_rel, "w", encoding="utf-8") as fh:
        fh.write(_batch_script_text(
            out_dir.resolve(), manifest_file.resolve(),
            shots_table, comfyui_url,
            enable_controlnet=enable_controlnet,
            controlnet_batch_mode=controlnet_batch_mode,
        ))
    files.append(script_rel)
    readme_rel = "README.md"
    with open(out_dir / readme_rel, "w", encoding="utf-8") as fh:
        fh.write(_bundle_readme(
            manifest.get("sequence_id", ""),
            shots_summary, summary_resolution, warnings,
            enable_controlnet,
        ))
    files.append(readme_rel)

    effective_profile = resolved_profile
    if effective_profile is None:
        profile_mod = _load_profile_module()
        effective_profile = (
            copy.deepcopy(profile_mod.DEFAULT_PROFILE)
            if profile_mod is not None
            else None
        )
    summary = {
        "sequence_id": manifest.get("sequence_id", ""),
        "manifest_path": str(manifest_file.resolve()),
        "output_dir": str(out_dir.resolve()),
        "resolution": summary_resolution,
        "profile": effective_profile,
        "controlnet_enabled": enable_controlnet,
        "shots": shots_summary,
        "total_frames": total_frames,
        "files": sorted(files + ["manifest.json"]),
        "warnings": warnings,
        "assumptions": list(ASSUMPTIONS),
    }
    if resolved_registry is not None:
        summary["loras_injected"] = list(injected_loras_by_id.values())
    with open(out_dir / "manifest.json", "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return summary


def main(argv: list[str] | None = None) -> int:
    """CLI: 0 ok / 1 loi nghiep vu / 2 usage-hoac-thieu file manifest."""
    parser = argparse.ArgumentParser(
        description="Xuat ComfyUI bundle tu sequence-manifest.json.")
    parser.add_argument("manifest", help="sequence-manifest.json")
    parser.add_argument("-o", "--output-dir", default=None,
                        help="thu muc bundle (mac dinh: "
                             "<thu muc manifest>/comfyui-bundle)")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--steps", type=int, default=None)
    parser.add_argument("--cfg", type=float, default=None)
    parser.add_argument("--sampler", default=None)
    parser.add_argument("--scheduler", default=None)
    parser.add_argument("--denoise", type=float, default=None)
    parser.add_argument("--profile", default=None,
                        help="duong dan file .comfyui-profile.json "
                             "(mac dinh: gia tri Phase 3)")
    parser.add_argument("--asset-registry", default=None,
                        help="duong dan file asset_registry.json de inject LoRA")
    parser.add_argument("--sequence-state", default=None,
                        help="duong dan file sequence-state.json (global_locks.characters)")
    parser.add_argument("--comfyui-url", default=DEFAULT_COMFYUI_URL)
    parser.add_argument("--overwrite", action="store_true",
                        help="ghi de bundle da ton tai")
    args = parser.parse_args(argv)
    manifest_file = Path(args.manifest)
    if not manifest_file.is_file():
        print(f"Khong tim thay manifest: {manifest_file}", file=sys.stderr)
        return 2
    out_dir = (
        Path(args.output_dir) if args.output_dir
        else manifest_file.parent / "comfyui-bundle"
    )
    try:
        summary = export_comfyui_bundle(
            manifest_file, out_dir,
            seed=args.seed, steps=args.steps, cfg=args.cfg,
            sampler_name=args.sampler, scheduler=args.scheduler,
            denoise=args.denoise, profile=args.profile,
            asset_registry=args.asset_registry,
            sequence_state=args.sequence_state,
            comfyui_url=args.comfyui_url, overwrite=args.overwrite,
        )
    except (ValueError, FileNotFoundError, OSError,
            json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Da xuat ComfyUI bundle: {summary['output_dir']}")
    print(f"  sequence: {summary['sequence_id']}, "
          f"shot: {len(summary['shots'])}, "
          f"tong frame: {summary['total_frames']}, "
          f"resolution: {summary['resolution']}")
    for shot in summary["shots"]:
        print(f"  - {shot['shot_id']}: {shot['frame_count']} frame, "
              f"{shot['workflow']}")
    for warning in summary["warnings"]:
        print(f"Luu y: {warning}", file=sys.stderr)
    print("Gia dinh ComfyUI CHUA KIEM CHUNG -- xem README.md cua bundle.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
