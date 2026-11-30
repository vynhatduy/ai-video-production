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
- WanImageToVideo needs a start image, but the repo has NO
  reference image (reference_image_supported: "unverified"), so the
  workflow uses the placeholder ``<shot_id>_reference.png``.
- frames[] -> ControlNet conditioning: the pose_sequence.json is
  kept verbatim so it can be rendered into per-frame control
  images and wired through ControlNetLoader /
  ControlNetApplyAdvanced. That mapping is UNVERIFIED and NO
  ControlNet node is included in the exported workflow.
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
    "WanImageToVideo can anh bat dau (start_image); repo KHONG co "
    "reference image (reference_image_supported: unverified) nen "
    "workflow dung ten giu cho <shot_id>_reference.png -- nguoi dung "
    "phai cung cap anh truoc khi chay.",
    "Map frames[] thanh conditioning ControlNet: pose_sequence.json "
    "giu nguyen tung frame (root/prop_angles_deg/contacts) de render "
    "thanh anh control roi noi qua ControlNetLoader/"
    "ControlNetApplyAdvanced -- cach map nay CHUA KIEM CHUNG va KHONG "
    "co node ControlNet trong workflow xuat ra.",
    "Latent vao KSampler lay tu EmptyLatentImage "
    "(batch_size=frame_count); WanImageToVideo chi dieu kien hoa "
    "prompt bang anh tham chieu + VAE -- cach noi nay la GIA DINH.",
    "SaveImage filename_prefix 'frames/<shot_id>/frame_' la tuong doi "
    "so voi thu muc output cua ComfyUI; run_comfyui_batch.py tu tao "
    "symlink shot-001/... de cli.py render-ffmpeg --frames-dir nhan "
    "dung layout (<frames-dir>/shot-001/frame_0000.png).",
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
                   seed: int = DEFAULT_SEED,
                   steps: int = DEFAULT_STEPS,
                   cfg: float = DEFAULT_CFG,
                   sampler_name: str = DEFAULT_SAMPLER,
                   scheduler: str = DEFAULT_SCHEDULER) -> dict:
    """Build one ComfyUI API-format workflow for a shot.

    Node graph (ASSUMPTION -- see module docstring; node ids are
    strings, links are [node_id, output_index]):

        1 UNETLoader -> 9 KSampler.model
        2 CLIPLoader -> 5/6 CLIPTextEncode.clip
        3 VAELoader  -> 8 WanImageToVideo.vae, 10 VAEDecode.vae
        4 LoadImage  -> 8 WanImageToVideo.start_image (placeholder)
        5 CLIPTextEncode (positive = wan prompt)
        6 CLIPTextEncode (negative = wan negative_prompt)
        7 EmptyLatentImage (width/height/batch_size=frame_count)
        8 WanImageToVideo (positive/negative conditioned)
        9 KSampler (positive/negative from 8, latent from 7)
        10 VAEDecode (samples from 9)
        11 SaveImage (filename_prefix frames/<shot_id>/frame_)
    """
    shot_id = wan["shot_id"]
    frame_count = wan["frame_count"]
    width, height = resolution
    return {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": UNET_NAME, "weight_dtype": "default"},
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": CLIP_NAME, "type": "wan",
                       "device": "default"},
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": VAE_NAME},
        },
        "4": {
            "class_type": "LoadImage",
            "inputs": {"image": f"{shot_id}_reference.png"},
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
                "denoise": DEFAULT_DENOISE,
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
            "ControlNetApplyAdvanced) CHUA KIEM CHUNG tren ComfyUI that; "
            "workflow xuat ra KHONG co node ControlNet."
        ),
        "frames": copy.deepcopy(wan["frames"]),
    }


# --------------------------------------------------------------- bundle texts
def _bundle_readme(sequence_id: str, shots: list[dict],
                   resolution: list[int], warnings: list[str]) -> str:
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
        "2. Cung cap anh tham chieu cho moi shot (xem bang duoi day): "
        "dat file `<shot_id>_reference.png` vao thu muc anh dau vao "
        "cua ComfyUI, hoac sua node LoadImage (id 4) trong workflow.",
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
    parser.add_argument("--timeout", type=float, default=1800.0,
                        help="timeout moi shot (giay)")
    parser.add_argument("--poll", type=float, default=5.0,
                        help="khoang poll ComfyUI (giay)")
    args = parser.parse_args(argv)
    bundle = Path(args.bundle_dir)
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
                       comfyui_url: str) -> str:
    text = _BATCH_SCRIPT_TEMPLATE
    text = text.replace("@@BUNDLE_DIR@@", str(bundle_dir))
    text = text.replace("@@MANIFEST_PATH@@", str(manifest_path))
    text = text.replace("@@CLI_PATH@@", str(REPO_ROOT / "cli.py"))
    text = text.replace("@@COMFYUI_URL@@", comfyui_url)
    text = text.replace("@@SHOTS_JSON@@", json.dumps(shots_table))
    return text


# --------------------------------------------------------------- export
def export_comfyui_bundle(manifest_path, output_dir, *,
                          seed: int = DEFAULT_SEED,
                          steps: int = DEFAULT_STEPS,
                          cfg: float = DEFAULT_CFG,
                          sampler_name: str = DEFAULT_SAMPLER,
                          scheduler: str = DEFAULT_SCHEDULER,
                          comfyui_url: str = DEFAULT_COMFYUI_URL,
                          overwrite: bool = False) -> dict:
    """Export a ComfyUI bundle from a sequence manifest.

    Phase 1 loads + validates EVERYTHING (manifest, render payloads,
    Wan requests) before writing anything, so a bad link/key fails
    fast with a clear ValueError and leaves no partial bundle.
    Phase 2 writes the bundle files.

    Returns the summary dict (also written to ``manifest.json``):
    sequence_id, manifest_path, output_dir, resolution [w, h],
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
    base_dir = manifest_file.parent
    ordered = sorted(shots, key=lambda s: s.get("order", 0))

    # ---- phase 1: load + validate everything
    warnings: list[str] = []
    overall = manifest.get("overall_status")
    if overall is not None and overall != "PASS":
        warnings.append(
            f"manifest overall_status={overall!r} (khong phai PASS)"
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
        if source == "default:1280x720":
            warnings.append(
                f"{shot_id}: khong co resolution trong shot/manifest/"
                "payload -- dung mac dinh 1280x720 (xem "
                "pipeline/sequence_timeline.py DEFAULT_RESOLUTION)"
            )
        computed = round(wan["duration_sec"] * wan["fps"])
        if computed != wan["frame_count"]:
            warnings.append(
                f"{shot_id}: frame_count={wan['frame_count']} != "
                f"round(duration*fps)={computed}"
            )
        reference_image = f"{shot_id}_reference.png"
        warnings.append(
            f"{shot_id}: khong co reference image trong repo -- workflow "
            f"dung ten giu cho {reference_image}; can cung cap anh truoc "
            "khi chay ComfyUI"
        )
        prepared.append({
            "shot": shot,
            "shot_id": shot_id,
            "order": shot.get("order", len(prepared) + 1),
            "wan": wan,
            "resolution": resolution,
            "resolution_source": source,
            "reference_image": reference_image,
        })

    # ---- phase 2: write the bundle
    if overwrite and out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "workflows").mkdir(parents=True, exist_ok=True)
    (out_dir / "conditioning").mkdir(parents=True, exist_ok=True)
    (out_dir / "frames").mkdir(parents=True, exist_ok=True)

    shots_summary = []
    files: list[str] = []
    total_frames = 0
    for item in prepared:
        shot_id = item["shot_id"]
        wan = item["wan"]
        resolution = item["resolution"]
        workflow = build_workflow(
            wan, resolution, seed=seed, steps=steps, cfg=cfg,
            sampler_name=sampler_name, scheduler=scheduler,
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
            "reference_image": item["reference_image"],
            "reference_image_status": "missing",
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
        ))
    files.append(script_rel)
    readme_rel = "README.md"
    with open(out_dir / readme_rel, "w", encoding="utf-8") as fh:
        fh.write(_bundle_readme(
            manifest.get("sequence_id", ""),
            shots_summary, summary_resolution, warnings,
        ))
    files.append(readme_rel)

    summary = {
        "sequence_id": manifest.get("sequence_id", ""),
        "manifest_path": str(manifest_file.resolve()),
        "output_dir": str(out_dir.resolve()),
        "resolution": summary_resolution,
        "shots": shots_summary,
        "total_frames": total_frames,
        "files": sorted(files + ["manifest.json"]),
        "warnings": warnings,
        "assumptions": list(ASSUMPTIONS),
    }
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
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--steps", type=int, default=DEFAULT_STEPS)
    parser.add_argument("--cfg", type=float, default=DEFAULT_CFG)
    parser.add_argument("--sampler", default=DEFAULT_SAMPLER)
    parser.add_argument("--scheduler", default=DEFAULT_SCHEDULER)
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
