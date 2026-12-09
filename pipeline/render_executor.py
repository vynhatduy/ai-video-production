#!/usr/bin/env python3
"""Render Executor: run a sequenced shot chain against a video model.

Takes the ``sequence-manifest.json`` written by
``pipeline/orchestrate_sequence.py`` and a target model (kling or
wan) and executes the render, shot by shot, in manifest order.

Two modes:

- ``--dry-run`` (the default, and the automatic mode when no API
  key is configured): validate every request file, total the frames,
  total the trajectory payload bytes, estimate processing time, and
  simulate the sequential submission of each shot. No network call
  is ever made in dry-run mode.
- ``--live``: submit each shot's request to the model vendor through
  a :class:`BaseVideoModelClient` implementation, then poll the job
  once. Requires an API key (see below).

Live Client Interface
---------------------
:class:`BaseVideoModelClient` is the interface; :class:`KlingAPIClient`
and :class:`WanAPIClient` are thin implementations that POST the
driver request JSON (as produced by
``generation-adapter/drivers/video_model_driver.py``) to a vendor
endpoint. Configuration comes ONLY from the environment -- no API
key and no vendor host is hard-coded anywhere in this module::

    KLING_API_KEY, KLING_API_BASE_URL, KLING_API_ENDPOINT_PATH
    WAN_API_KEY,   WAN_API_BASE_URL,   WAN_API_ENDPOINT_PATH

The endpoint path defaults to ``/v1/videos/generations``. That
default is a PLACEHOLDER -- it has NOT been verified against the
Kling or Wan API documentation; set ``*_API_ENDPOINT_PATH`` (and
``*_API_BASE_URL``) from the vendor docs before any live run. The
wire shape is likewise a placeholder: the whole driver request is
sent as the ``request`` field of the POST body, plus a
``continuity_reference`` metadata block (never an image). Only
``urllib.request`` from the standard library is used; there are no
new dependencies.

Continuity / reference image -- what is verified and what is not
------------------------------------------------------------------
The last frame of shot N is the continuity reference for shot N+1
(frame ``frame_count - 1`` at ``t = (frame_count - 1) / fps``).
Because this executor runs BEFORE any shot is rendered, no rendered
frame file exists yet, so ``reference_available`` is always False in
the report and nothing can be attached at this stage.

More importantly: NO ``reference_image`` / image-to-video field
exists anywhere in this repo's request formats. The Kling request
emitted by ``format_kling_request`` carries only model / shot_id /
duration / fps / frame_count / scene_prompt / camera_control /
segments / negative_prompt / global_scene_lock. The Wan request
emitted by ``format_wan_controlnet_request`` carries a per-frame
``frames`` conditioning array -- root trajectory, prop angles,
contacts -- which is trajectory data, not an image input. A
repo-wide search for ``reference_image`` / ``image_to_video`` /
``first_frame`` finds no model-API image field. Both models
therefore report ``reference_image_supported == "unverified"``
with ``reference_image_field == None`` in the report, and the
fallback is prompt/trajectory continuity only: the next shot's
phase-1 prompt already carries ``initial_state_cue`` (the previous
shot's end-state summary, inherited via handoff) under the same
``global_scene_lock`` (Kling), and the Wan request's ``frames[0]``
already encodes the handoff start pose. No vendor image
conditioning capability is claimed here.

Processing-time estimates
-------------------------
No vendor timing data exists in this repo, so every estimate is a
labelled placeholder (``estimate.confidence == "low"``): by default
1.5 s/frame for Kling and 2.0 s/frame for Wan. Override the factor
with ``--seconds-per-frame`` (or the ``seconds_per_frame`` argument
to :func:`execute`) once real timings are measured.

Failure behaviour: a shot whose payload or request fails validation
(or whose live submission fails) is recorded as failed and the run
continues with the next shot; the report's ``overall_status`` is
FAIL. A manifest whose own ``overall_status`` is not PASS, an
unknown model, or a model the manifest was not built for raises
:class:`RenderError` before any shot runs. Missing live credentials
raise :class:`ConfigurationError` (CLI exits 2).

Usage:
    python3 pipeline/render_executor.py
        pipeline/output/sequence-manifest.json
        --model kling --dry-run
        [--output pipeline/output/render-report.json]
    python3 pipeline/render_executor.py
        pipeline/output/sequence-manifest.json
        --model wan --live
Exit code: 0 PASS, 1 render/validation failure, 2 usage error
(missing credentials, unknown model, bad flags).
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_NAME = "render-report.json"
DRIVER_PATH = REPO / "generation-adapter/drivers/video_model_driver.py"
CLOUD_CLIENTS_PATH = REPO / "generation-adapter/drivers/cloud_clients.py"
LIPSYNC_CLIENTS_PATH = REPO / "generation-adapter/drivers/lipsync_clients.py"
VISION_QA_PATH = REPO / "pipeline/vision_qa_evaluator.py"
VISUAL_BRIDGE_PATH = REPO / "pipeline/visual_bridge.py"
COST_ESTIMATOR_PATH = REPO / "pipeline/cost_estimator.py"
RENDER_CHECKPOINT_PATH = REPO / "pipeline/render_checkpoint.py"
ASSET_REGISTRY_PATH = REPO / "generation-adapter/asset_registry.py"
FRAME_COMPOSITOR_PATH = REPO / "generation-adapter/frame_compositor.py"
DEFAULT_ASSET_REGISTRY_FILE = REPO / "generation-adapter/examples/asset_registry.json"

EXECUTOR_VERSION = "1.1.0"
SUPPORTED_MODELS = ("kling", "wan")
SUPPORTED_ENGINES = ("local_comfyui", "cloud_openai", "cloud_kling", "cloud_wan")
CLOUD_ENGINE_CONFIG = {
    "cloud_openai": {
        "model": "openai_sora",
        "env_key": "OPENAI_API_KEY",
        "client_cls": "OpenAISoraClient",
        "label": "OpenAI Sora (Cloud)",
    },
    "cloud_kling": {
        "model": "kling",
        "env_key": "KLING_API_KEY",
        "client_cls": "KlingAPIClient",
        "label": "Cloud Kling",
    },
    "cloud_wan": {
        "model": "wan",
        "env_key": "WAN_API_KEY",
        "client_cls": "WanAPIClient",
        "label": "Cloud Wan",
    },
}

# Placeholder processing-time factors (seconds per frame). NOT
# measured vendor data -- see the module docstring. Override once
# real timings exist.
DEFAULT_SECONDS_PER_FRAME = {"kling": 1.5, "wan": 2.0}
ESTIMATE_BASIS = (
    "placeholder: no vendor timing data exists in this repo; "
    "seconds-per-frame is a planning placeholder "
    "(kling 1.5 s/frame, wan 2.0 s/frame by default), not a "
    "measured value. Override with --seconds-per-frame once real "
    "timings are known."
)

# What this repo can actually verify about image conditioning.
# Both entries are "unverified" on purpose: the request formats in
# video_model_driver.py contain no image field at all (see the
# module docstring). Do NOT flip these to "supported" without a
# vendor-doc citation and a test pinning the exact field name.
_REFERENCE_SUPPORT = {
    "kling": {
        "reference_image_supported": "unverified",
        "reference_image_field": None,
        "evidence": (
            "No image/reference field exists in the repo's Kling "
            "request format: format_kling_request emits only "
            "model/shot_id/duration_sec/fps/frame_count/"
            "scene_prompt/camera_control/segments/negative_prompt/"
            "global_scene_lock; a repo-wide search for "
            "reference_image/image_to_video/first_frame finds no "
            "model-API image field."
        ),
        "fallback": (
            "Prompt-only continuity: the next shot's phase-1 prompt "
            "already carries initial_state_cue (the previous shot's "
            "end-state summary, inherited via handoff) under the "
            "same global_scene_lock; do not invent an image field."
        ),
    },
    "wan": {
        "reference_image_supported": "unverified",
        "reference_image_field": None,
        "evidence": (
            "No image/reference field exists in the repo's Wan "
            "request format: format_wan_controlnet_request emits a "
            "per-frame 'frames' conditioning array (root trajectory, "
            "prop angles, contacts) -- trajectory data, not an image "
            "input; a repo-wide search for reference_image/"
            "image_to_video/first_frame finds no model-API image "
            "field."
        ),
        "fallback": (
            "Trajectory continuity only: the next shot's Wan request "
            "frames[0] already encodes the handoff start pose (root "
            "position/orientation, prop angles, contacts); no image "
            "field is sent."
        ),
    },
}


class RenderError(ValueError):
    """Raised for manifest / request / execution failures."""


class ConfigurationError(ValueError):
    """Raised when live credentials or endpoint config is missing."""


class VideoModelAPIError(ValueError):
    """Raised when a vendor HTTP call fails."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status

# ---------------------------------------------------------------------------
# Manifest + request validation
# ---------------------------------------------------------------------------

_DRIVER_MODULE = None


def _load_driver():
    """Load video_model_driver.py by file path (no package import)."""
    global _DRIVER_MODULE
    if _DRIVER_MODULE is not None:
        return _DRIVER_MODULE
    if not DRIVER_PATH.is_file():
        raise RenderError(f"model driver not found: {DRIVER_PATH}")
    spec = importlib.util.spec_from_file_location(
        "video_model_driver", DRIVER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _DRIVER_MODULE = module
    return module


_LIPSYNC_CLIENTS_MODULE = None


def _load_lipsync_clients():
    global _LIPSYNC_CLIENTS_MODULE
    if _LIPSYNC_CLIENTS_MODULE is not None:
        return _LIPSYNC_CLIENTS_MODULE
    spec = importlib.util.spec_from_file_location(
        "lipsync_clients", LIPSYNC_CLIENTS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _LIPSYNC_CLIENTS_MODULE = module
    return module


def _find_shot_tts_audio(manifest_dir: Path, shot_id: str) -> Path | None:
    cues: list[dict] = []
    am_path = manifest_dir / "audio-manifest.json"
    if am_path.is_file():
        try:
            cues.extend(json.loads(am_path.read_text(encoding="utf-8")).get("cues") or [])
        except (OSError, json.JSONDecodeError):
            pass
    state_path = manifest_dir / "sequence-state.json"
    if not cues and state_path.is_file():
        try:
            cues.extend(json.loads(state_path.read_text(encoding="utf-8")).get("tracks", {}).get("audio_timeline") or [])
        except (OSError, json.JSONDecodeError):
            pass
    for cue in cues:
        if cue.get("track_type") != "tts" or cue.get("shot_id") != shot_id:
            continue
        for key in ("wav_path", "asset_path"):
            raw = cue.get(key)
            if not raw:
                continue
            p = Path(raw)
            for cand in ([p] if p.is_absolute() else [manifest_dir / p, REPO / p]):
                if cand.is_file():
                    return cand
        audio_id = cue.get("audio_id")
        if audio_id:
            fb = manifest_dir / "audio" / f"{audio_id}.wav"
            if fb.is_file():
                return fb
    return None


def load_manifest(path: str | Path) -> dict:
    """Read and structurally validate a sequence manifest."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError as exc:
        raise RenderError(f"cannot read manifest {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RenderError(
            f"manifest {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise RenderError("manifest must be a JSON object")
    if "overall_status" not in data:
        raise RenderError("manifest missing required key: overall_status")
    shots = data.get("shots")
    if not isinstance(shots, list) or not shots:
        raise RenderError("manifest has no shots")
    return data


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_kling_request(request: dict) -> list:
    """Structural checks for a Kling request; [] means valid."""
    errors = []
    if not isinstance(request, dict):
        return ["kling request must be a JSON object"]
    if request.get("model") != "kling":
        errors.append(
            "kling request: 'model' must be 'kling', got "
            f"{request.get('model')!r}")
    duration = request.get("duration_sec")
    fps = request.get("fps")
    frame_count = request.get("frame_count")
    if not _is_number(duration) or duration <= 0:
        errors.append("kling request: 'duration_sec' must be a "
                      f"number > 0, got {duration!r}")
    if not _is_number(fps) or fps <= 0:
        errors.append(f"kling request: 'fps' must be a number > 0, "
                      f"got {fps!r}")
    if (not isinstance(frame_count, int)
            or isinstance(frame_count, bool) or frame_count <= 0):
        errors.append("kling request: 'frame_count' must be a "
                      f"positive integer, got {frame_count!r}")
    if (not errors and isinstance(frame_count, int)
            and frame_count != round(duration * fps)):
        errors.append(
            "kling request: 'frame_count' "
            f"{frame_count} != round(duration_sec * fps) "
            f"{round(duration * fps)}")
    segments = request.get("segments")
    if not isinstance(segments, list) or not segments:
        errors.append("kling request missing required key: segments "
                      "(must be a non-empty list)")
    elif isinstance(frame_count, int):
        for index, segment in enumerate(segments):
            where = f"kling request segments[{index}]"
            if not isinstance(segment, dict):
                errors.append(f"{where} must be an object")
                continue
            for key in ("start_frame", "end_frame"):
                value = segment.get(key)
                if (not isinstance(value, int)
                        or isinstance(value, bool)):
                    errors.append(f"{where}.{key} must be an integer, "
                                  f"got {value!r}")
                elif not 0 <= value <= frame_count - 1:
                    errors.append(
                        f"{where}.{key} {value} is outside the valid "
                        f"frame range [0, {frame_count - 1}]")
            start = segment.get("start_frame")
            end = segment.get("end_frame")
            if (isinstance(start, int) and isinstance(end, int)
                    and start > end):
                errors.append(
                    f"{where}: start_frame {start} > end_frame {end}")
    if not isinstance(request.get("camera_control"), dict):
        errors.append("kling request missing required key: "
                      "camera_control")
    if (not isinstance(request.get("negative_prompt"), str)
            or not request.get("negative_prompt", "").strip()):
        errors.append("kling request: 'negative_prompt' must be a "
                      "non-empty string")
    return errors


def validate_wan_request(request: dict) -> list:
    """Structural checks for a Wan / ControlNet request; [] valid."""
    errors = []
    if not isinstance(request, dict):
        return ["wan request must be a JSON object"]
    if request.get("model") != "wan-controlnet":
        errors.append(
            "wan request: 'model' must be 'wan-controlnet', got "
            f"{request.get('model')!r}")
    duration = request.get("duration_sec")
    fps = request.get("fps")
    frame_count = request.get("frame_count")
    if not _is_number(duration) or duration <= 0:
        errors.append("wan request: 'duration_sec' must be a number "
                      f"> 0, got {duration!r}")
    if not _is_number(fps) or fps <= 0:
        errors.append(f"wan request: 'fps' must be a number > 0, "
                      f"got {fps!r}")
    if (not isinstance(frame_count, int)
            or isinstance(frame_count, bool) or frame_count <= 0):
        errors.append("wan request: 'frame_count' must be a positive "
                      f"integer, got {frame_count!r}")
    if (not errors and isinstance(frame_count, int)
            and frame_count != round(duration * fps)):
        errors.append(
            "wan request: 'frame_count' "
            f"{frame_count} != round(duration_sec * fps) "
            f"{round(duration * fps)}")
    frames = request.get("frames")
    if not isinstance(frames, list):
        errors.append("wan request missing required key: frames "
                      "(must be a list)")
    elif isinstance(frame_count, int):
        if len(frames) != frame_count:
            errors.append(
                "wan request: len(frames) "
                f"{len(frames)} != frame_count {frame_count}")
        for index, frame in enumerate(frames):
            where = f"wan request frames[{index}]"
            if not isinstance(frame, dict):
                errors.append(f"{where} must be an object")
                continue
            if frame.get("frame_index") != index:
                errors.append(
                    f"{where}.frame_index must be {index}, got "
                    f"{frame.get('frame_index')!r}")
            timestamp = frame.get("timestamp_sec")
            if not _is_number(timestamp) or abs(
                    timestamp - index / fps) > 1e-4:
                errors.append(
                    f"{where}.timestamp_sec must be {index / fps}, "
                    f"got {timestamp!r}")
            for key in ("root", "prop_angles_deg", "contacts"):
                if key not in frame:
                    errors.append(f"{where} missing required key: "
                                  f"{key}")
    if (not isinstance(request.get("negative_prompt"), str)
            or not request.get("negative_prompt", "").strip()):
        errors.append("wan request: 'negative_prompt' must be a "
                      "non-empty string")
    return errors


VALIDATORS = {
    "kling": validate_kling_request,
    "wan": validate_wan_request,
}


def estimate_processing_sec(frame_count: int, model: str,
                            seconds_per_frame: float | None = None
                            ) -> float:
    """Placeholder processing-time estimate for one shot.

    ``frame_count * seconds_per_frame``; the factor defaults to
    :data:`DEFAULT_SECONDS_PER_FRAME` and is NOT measured vendor
    data -- see the module docstring.
    """
    if model not in SUPPORTED_MODELS:
        raise RenderError(
            f"model must be one of {SUPPORTED_MODELS}, got {model!r}")
    factor = (seconds_per_frame
              if seconds_per_frame is not None
              else DEFAULT_SECONDS_PER_FRAME[model])
    if not _is_number(factor) or factor < 0:
        raise RenderError(
            f"seconds_per_frame must be a number >= 0, got "
            f"{factor!r}")
    return round(frame_count * factor, 3)

def build_continuity_reference(previous_shot: dict, next_shot: dict,
                               model: str) -> dict:
    """Describe the continuity reference into the next shot.

    The reference is the previous shot's LAST frame (index
    ``frame_count - 1``, at ``t = (frame_count - 1) / fps``). It is
    NOT available yet: this executor runs before any shot is
    rendered, so no rendered frame file exists to attach. The
    per-model support block states honestly that image conditioning
    is unverified for both models (see the module docstring) and
    names the prompt/trajectory fallback instead.
    """
    frame_count = int(previous_shot["frame_count"])
    fps = float(previous_shot["fps"])
    return {
        "from_shot_id": previous_shot["shot_id"],
        "to_shot_id": next_shot["shot_id"],
        "source_frame_index": frame_count - 1,
        "source_timestamp_sec": round((frame_count - 1) / fps, 6),
        "reference_available": False,
        "reason": (
            "no rendered frame file exists yet: the executor runs "
            "before any shot is rendered, so the previous shot's "
            "last frame can only be attached after that shot has "
            "rendered."
        ),
        "model_support": copy.deepcopy(_REFERENCE_SUPPORT[model]),
    }


# ---------------------------------------------------------------------------
# Live Client Interface
# ---------------------------------------------------------------------------

class BaseVideoModelClient:
    """Interface for submitting a shot request to a video model.

    Subclasses implement :meth:`submit` and :meth:`poll_status`
    against a real vendor endpoint. The base class only knows how to
    build the (placeholder) submit payload and how to demand
    credentials -- it never touches the network.
    """

    def __init__(self, api_key: str | None = None,
                 base_url: str | None = None,
                 endpoint_path: str | None = None,
                 timeout_sec: float = 60.0):
        self.api_key = api_key
        self.base_url = base_url
        self.endpoint_path = endpoint_path
        self.timeout_sec = timeout_sec

    def build_submit_payload(self, request: dict,
                             continuity_reference: dict | None = None
                             ) -> dict:
        """Assemble the POST body (placeholder wire shape).

        The driver request goes verbatim under ``request``; the
        continuity reference goes under ``continuity_reference`` as
        metadata only. The API key is NEVER included in the payload.
        The exact vendor wire shape is unverified -- see the module
        docstring -- so this stays a plain, inspectable dict.
        """
        return {
            "request": copy.deepcopy(request),
            "continuity_reference": copy.deepcopy(continuity_reference)
            if continuity_reference is not None else None,
        }

    def _require_credentials(self) -> None:
        if not self.api_key:
            raise ConfigurationError(
                "no API key configured for this client; set the "
                "model's *_API_KEY environment variable")
        if not self.base_url:
            raise ConfigurationError(
                "no API base URL configured for this client; set the "
                "model's *_API_BASE_URL environment variable -- no "
                "default vendor host is hard-coded")

    def submit(self, request: dict,
               continuity_reference: dict | None = None) -> dict:
        """Submit one shot request; return ``{job_id, status,
        response}``. Base implementation: not implemented."""
        raise NotImplementedError(
            "BaseVideoModelClient.submit is not implemented; use a "
            "concrete client (KlingAPIClient / WanAPIClient)")

    def poll_status(self, job_id: str) -> dict:
        """Poll one job; return ``{job_id, status, response}``."""
        raise NotImplementedError(
            "BaseVideoModelClient.poll_status is not implemented; use "
            "a concrete client (KlingAPIClient / WanAPIClient)")


class _HTTPVideoModelClient(BaseVideoModelClient):
    """Shared urllib implementation for the concrete clients."""

    ENV_API_KEY = ""
    ENV_BASE_URL = ""
    ENV_ENDPOINT_PATH = ""
    # PLACEHOLDER -- not verified against vendor API docs. Override
    # via the *_API_ENDPOINT_PATH environment variable.
    DEFAULT_ENDPOINT_PATH = "/v1/videos/generations"

    def __init__(self, api_key=None, base_url=None,
                 endpoint_path=None, timeout_sec=60.0):
        super().__init__(
            api_key=api_key, base_url=base_url,
            endpoint_path=(endpoint_path
                            or self.DEFAULT_ENDPOINT_PATH),
            timeout_sec=timeout_sec)

    @classmethod
    def from_env(cls, api_key: str | None = None,
                 base_url: str | None = None,
                 endpoint_path: str | None = None,
                 timeout_sec: float = 60.0):
        """Build a client from explicit args or the environment."""
        key = api_key or os.environ.get(cls.ENV_API_KEY)
        host = base_url or os.environ.get(cls.ENV_BASE_URL)
        path = (endpoint_path
                or os.environ.get(cls.ENV_ENDPOINT_PATH)
                or cls.DEFAULT_ENDPOINT_PATH)
        if not key:
            raise ConfigurationError(
                f"{cls.ENV_API_KEY} is not set (and no api_key was "
                f"passed); live submission is unavailable")
        if not host:
            raise ConfigurationError(
                f"{cls.ENV_BASE_URL} is not set (and no base_url was "
                f"passed); no default vendor host is hard-coded, so "
                f"the endpoint host must come from the environment")
        return cls(api_key=key, base_url=host, endpoint_path=path,
                   timeout_sec=timeout_sec)

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _post_json(self, url: str, payload: dict) -> dict:
        data = json.dumps(payload).encode("utf-8")
        http_request = urllib.request.Request(
            url, data=data, headers=self._headers(), method="POST")
        try:
            with urllib.request.urlopen(
                    http_request, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise VideoModelAPIError(
                f"vendor request failed with HTTP {exc.code} "
                f"for {url}", status=exc.code) from exc
        except urllib.error.URLError as exc:
            raise VideoModelAPIError(
                f"vendor request failed for {url}: {exc.reason}"
            ) from exc

    def _get_json(self, url: str) -> dict:
        http_request = urllib.request.Request(
            url, headers=self._headers(), method="GET")
        try:
            with urllib.request.urlopen(
                    http_request, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise VideoModelAPIError(
                f"vendor poll failed with HTTP {exc.code} "
                f"for {url}", status=exc.code) from exc
        except urllib.error.URLError as exc:
            raise VideoModelAPIError(
                f"vendor poll failed for {url}: {exc.reason}"
            ) from exc

    def submit(self, request: dict,
               continuity_reference: dict | None = None) -> dict:
        self._require_credentials()
        url = self.base_url.rstrip("/") + self.endpoint_path
        response = self._post_json(
            url, self.build_submit_payload(request,
                                           continuity_reference))
        job_id = (response.get("job_id") or response.get("task_id")
                  or response.get("id"))
        return {
            "job_id": job_id,
            "status": response.get("status", "submitted"),
            "response": response,
        }

    def poll_status(self, job_id: str) -> dict:
        self._require_credentials()
        url = (self.base_url.rstrip("/")
               + self.endpoint_path.rstrip("/") + "/" + str(job_id))
        response = self._get_json(url)
        return {
            "job_id": job_id,
            "status": response.get("status", "unknown"),
            "response": response,
        }


class KlingAPIClient(_HTTPVideoModelClient):
    """Live client for Kling (env: KLING_API_*)."""

    ENV_API_KEY = "KLING_API_KEY"
    ENV_BASE_URL = "KLING_API_BASE_URL"
    ENV_ENDPOINT_PATH = "KLING_API_ENDPOINT_PATH"


class WanAPIClient(_HTTPVideoModelClient):
    """Live client for Wan (env: WAN_API_*)."""

    ENV_API_KEY = "WAN_API_KEY"
    ENV_BASE_URL = "WAN_API_BASE_URL"
    ENV_ENDPOINT_PATH = "WAN_API_ENDPOINT_PATH"


_CLIENTS = {"kling": KlingAPIClient, "wan": WanAPIClient}


def make_client(model: str, api_key: str | None = None,
                base_url: str | None = None,
                endpoint_path: str | None = None,
                timeout_sec: float = 60.0) -> BaseVideoModelClient:
    """Build the live client for ``model`` from env / args."""
    if model not in _CLIENTS:
        raise RenderError(
            f"model must be one of {SUPPORTED_MODELS}, got {model!r}")
    return _CLIENTS[model].from_env(
        api_key=api_key, base_url=base_url, endpoint_path=endpoint_path,
        timeout_sec=timeout_sec)

# ---------------------------------------------------------------------------
# Execution + report
# ---------------------------------------------------------------------------

def _write_json(path: str | Path, data: dict) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return path


def _fail_report(manifest_path, model, mode, error,
                 sequence_id=None) -> dict:
    return {
        "executor_version": EXECUTOR_VERSION,
        "mode": mode,
        "model": model,
        "manifest_path": str(manifest_path),
        "sequence_id": sequence_id,
        "overall_status": "FAIL",
        "total_duration_sec": 0.0,
        "total_frames": 0,
        "total_request_bytes": 0,
        "estimated_total_processing_sec": 0.0,
        "estimate": {
            "seconds_per_frame": None,
            "basis": ESTIMATE_BASIS,
            "confidence": "low",
        },
        "shots": [],
        "continuity": [],
        "capability_notes": copy.deepcopy(_REFERENCE_SUPPORT),
        "errors": [str(error)],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _read_json_file(path: str):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _process_shot(shot: dict, model: str, mode: str,
                  continuity_reference: dict | None,
                  client: BaseVideoModelClient | None,
                  seconds_per_frame: float | None,
                  manifest_dir: Path | None = None) -> dict:
    """Validate (dry-run) or submit (live) one shot.

    Validation failures are recorded on the entry, never raised, so
    the run continues with the next shot.
    """
    shot_id = shot.get("shot_id", "?")
    order = shot.get("order")
    frame_count = shot.get("frame_count")
    entry = {
        "shot_id": shot_id,
        "order": order,
        "status": "dry_run_ok" if mode == "dry-run" else "submitted",
        "request_path": None,
        "request_bytes": 0,
        "payload_path": shot.get("render_payload_path"),
        "duration_sec": shot.get("duration_sec"),
        "fps": shot.get("fps"),
        "frame_count": frame_count,
        "estimated_processing_sec": None,
        "validation_errors": [],
        "job_id": None,
        "api_status": None,
        "poll_error": None,
    }
    try:
        if not isinstance(frame_count, int) or frame_count <= 0:
            raise RenderError(
                f"{shot_id}: manifest frame_count must be a positive "
                f"integer, got {frame_count!r}")
        entry["estimated_processing_sec"] = estimate_processing_sec(
            frame_count, model, seconds_per_frame)
        def _resolve_mpath(raw: str | None) -> Path | None:
            if not raw:
                return None
            p = Path(raw)
            if p.is_file():
                return p
            candidates = [REPO / raw]
            if manifest_dir is not None:
                candidates.insert(0, manifest_dir / p.name)
                candidates.insert(0, manifest_dir / raw)
            for cand in candidates:
                if cand.is_file():
                    return cand
            return p

        # 1. The render payload must still validate (reuse driver).
        payload_path_raw = shot.get("render_payload_path")
        payload_path = _resolve_mpath(payload_path_raw)
        if not payload_path or not payload_path.is_file():
            raise RenderError(
                f"{shot_id}: render payload not found: {payload_path_raw}")
        try:
            payload = _read_json_file(str(payload_path))
        except (OSError, json.JSONDecodeError) as exc:
            raise RenderError(
                f"{shot_id}: cannot read render payload "
                f"{payload_path_raw}: {exc}") from exc
        try:
            _load_driver()._validate_payload(payload)
        except ValueError as exc:
            raise RenderError(
                f"{shot_id}: render payload invalid: {exc}") from exc
        # 2. The model request for this model must exist + validate.
        request_paths = shot.get("request_paths") or {}
        request_path_raw = request_paths.get(model)
        if not request_path_raw:
            raise RenderError(
                f"{shot_id}: manifest has no {model} request path")
        entry["request_path"] = str(request_path_raw)
        request_path = _resolve_mpath(request_path_raw)
        if not request_path or not request_path.is_file():
            raise RenderError(
                f"{shot_id}: {model} request not found: {request_path_raw}")
        entry["request_bytes"] = request_path.stat().st_size
        try:
            request = _read_json_file(str(request_path))
        except (OSError, json.JSONDecodeError) as exc:
            raise RenderError(
                f"{shot_id}: cannot read {model} request "
                f"{request_path_raw}: {exc}") from exc
        errors = VALIDATORS[model](request)
        if errors:
            raise RenderError(
                f"{shot_id}: {model} request invalid: "
                + "; ".join(errors))
        # 3. Live mode: submit, then poll once (best effort).
        if mode == "live":
            result = client.submit(request, continuity_reference)
            entry["job_id"] = result.get("job_id")
            entry["api_status"] = result.get("status")
            if entry["job_id"] is not None:
                try:
                    polled = client.poll_status(entry["job_id"])
                    entry["api_status"] = polled.get("status")
                except VideoModelAPIError as exc:
                    entry["poll_error"] = str(exc)
    except (RenderError, VideoModelAPIError, OSError) as exc:
        entry["validation_errors"] = [str(exc)]
        entry["status"] = ("dry_run_failed" if mode == "dry-run"
                           else "submit_failed")
    return entry


_CLOUD_CLIENTS_MODULE = None
_VISION_QA_MODULE = None


_VISION_QA_MODULE = None
_COST_ESTIMATOR_MODULE = None
_RENDER_CHECKPOINT_MODULE = None


def _load_render_checkpoint():
    """Load render_checkpoint.py by file path (no package import)."""
    global _RENDER_CHECKPOINT_MODULE
    if _RENDER_CHECKPOINT_MODULE is not None:
        return _RENDER_CHECKPOINT_MODULE
    if not RENDER_CHECKPOINT_PATH.is_file():
        raise RenderError(f"render checkpoint not found: {RENDER_CHECKPOINT_PATH}")
    spec = importlib.util.spec_from_file_location(
        "render_checkpoint", RENDER_CHECKPOINT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _RENDER_CHECKPOINT_MODULE = module
    return module


def _load_cost_estimator():
    """Load cost_estimator.py by file path (no package import)."""
    global _COST_ESTIMATOR_MODULE
    if _COST_ESTIMATOR_MODULE is not None:
        return _COST_ESTIMATOR_MODULE
    if not COST_ESTIMATOR_PATH.is_file():
        raise RenderError(f"cost estimator not found: {COST_ESTIMATOR_PATH}")
    spec = importlib.util.spec_from_file_location(
        "cost_estimator", COST_ESTIMATOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _COST_ESTIMATOR_MODULE = module
    return module


def _load_vision_qa():
    """Load vision_qa_evaluator.py by file path (no package import)."""
    global _VISION_QA_MODULE
    if _VISION_QA_MODULE is not None:
        return _VISION_QA_MODULE
    if not VISION_QA_PATH.is_file():
        raise RenderError(f"vision qa evaluator not found: {VISION_QA_PATH}")
    spec = importlib.util.spec_from_file_location(
        "vision_qa_evaluator", VISION_QA_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _VISION_QA_MODULE = module
    return module


_LIPSYNC_CLIENTS_MODULE = None


def _load_lipsync_clients():
    global _LIPSYNC_CLIENTS_MODULE
    if _LIPSYNC_CLIENTS_MODULE is not None:
        return _LIPSYNC_CLIENTS_MODULE
    spec = importlib.util.spec_from_file_location(
        "lipsync_clients", LIPSYNC_CLIENTS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _LIPSYNC_CLIENTS_MODULE = module
    return module


def _find_shot_tts_audio(manifest_dir: Path, shot_id: str) -> Path | None:
    cues: list[dict] = []
    am_path = manifest_dir / "audio-manifest.json"
    if am_path.is_file():
        try:
            cues.extend(json.loads(am_path.read_text(encoding="utf-8")).get("cues") or [])
        except (OSError, json.JSONDecodeError):
            pass
    state_path = manifest_dir / "sequence-state.json"
    if not cues and state_path.is_file():
        try:
            cues.extend(json.loads(state_path.read_text(encoding="utf-8")).get("tracks", {}).get("audio_timeline") or [])
        except (OSError, json.JSONDecodeError):
            pass
    for cue in cues:
        if cue.get("track_type") != "tts" or cue.get("shot_id") != shot_id:
            continue
        for key in ("wav_path", "asset_path"):
            raw = cue.get(key)
            if not raw:
                continue
            p = Path(raw)
            for cand in ([p] if p.is_absolute() else [manifest_dir / p, REPO / p]):
                if cand.is_file():
                    return cand
        audio_id = cue.get("audio_id")
        if audio_id:
            fb = manifest_dir / "audio" / f"{audio_id}.wav"
            if fb.is_file():
                return fb
    return None


def _extract_qa_context(shot: dict, request_payload: dict, manifest_dir: Path | None):
    """Extract (physics_negative_constraints, visual_prompt, render_payload_path) for a shot."""
    rp_raw = shot.get("render_payload_path")
    rp_path = _resolve_manifest_path(rp_raw, manifest_dir)
    constraints: list = []
    prompts: list[str] = []
    if rp_path and rp_path.is_file():
        try:
            rp_data = _read_json_file(str(rp_path))
            constraints = rp_data.get("physics_negative_constraints") or []
            for seg in rp_data.get("temporal_phase_prompts") or []:
                if isinstance(seg, dict) and seg.get("prompt"):
                    prompts.append(str(seg["prompt"]).strip())
        except (RenderError, OSError):
            pass
    else:
        rp_path = None
    if not constraints and request_payload.get("negative_prompt"):
        constraints = [str(request_payload["negative_prompt"])]
    if not prompts:
        if request_payload.get("prompt"):
            prompts.append(str(request_payload["prompt"]))
        elif request_payload.get("scene_prompt"):
            prompts.append(str(request_payload["scene_prompt"]))
    return constraints, "\n".join(prompts), rp_path


def _load_cloud_clients():
    """Load cloud_clients.py by file path (no package import)."""
    global _CLOUD_CLIENTS_MODULE
    if _CLOUD_CLIENTS_MODULE is not None:
        return _CLOUD_CLIENTS_MODULE
    if not CLOUD_CLIENTS_PATH.is_file():
        raise RenderError(f"cloud clients not found: {CLOUD_CLIENTS_PATH}")
    spec = importlib.util.spec_from_file_location(
        "cloud_clients", CLOUD_CLIENTS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _CLOUD_CLIENTS_MODULE = module
    return module


_LIPSYNC_CLIENTS_MODULE = None
_VISUAL_BRIDGE_MODULE = None


def _load_visual_bridge():
    """Load visual_bridge.py by file path (no package import)."""
    global _VISUAL_BRIDGE_MODULE
    if _VISUAL_BRIDGE_MODULE is not None:
        return _VISUAL_BRIDGE_MODULE
    if not VISUAL_BRIDGE_PATH.is_file():
        raise RenderError(f"visual bridge not found: {VISUAL_BRIDGE_PATH}")
    spec = importlib.util.spec_from_file_location(
        "visual_bridge", VISUAL_BRIDGE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _VISUAL_BRIDGE_MODULE = module
    return module


def _load_continuous_edges(manifest: dict, manifest_dir: Path) -> dict[str, str]:
    """Return {target_shot_id: source_shot_id} for handoffs with continuity_type == 'continuous'."""
    prev_by_target: dict[str, str] = {}
    state_path = manifest_dir / "sequence-state.json"
    handoffs: list[dict] = []
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            handoffs = list((state.get("tracks") or {}).get("handoffs") or [])
        except (OSError, json.JSONDecodeError):
            handoffs = []

    if handoffs:
        for item in handoffs:
            src = item.get("source_shot_id")
            tgt = item.get("target_shot_id")
            ctype = item.get("continuity_type")
            if not ctype and isinstance(item.get("handoff_data"), dict):
                ctype = item["handoff_data"].get("continuity_type")
            if not ctype and item.get("handoff_path"):
                hp = _resolve_manifest_path(item["handoff_path"], manifest_dir)
                if hp and hp.is_file():
                    try:
                        ctype = json.loads(hp.read_text(encoding="utf-8")).get("continuity_type")
                    except (OSError, json.JSONDecodeError):
                        ctype = None
            if ctype == "continuous" and src and tgt:
                prev_by_target[tgt] = src
        return prev_by_target

    for tr in manifest.get("transitions") or []:
        src = tr.get("source_shot_id")
        tgt = tr.get("target_shot_id")
        ctype = tr.get("continuity_type")
        if not ctype and tr.get("handoff_path"):
            hp = _resolve_manifest_path(tr["handoff_path"], manifest_dir)
            if hp and hp.is_file():
                try:
                    ctype = json.loads(hp.read_text(encoding="utf-8")).get("continuity_type")
                except (OSError, json.JSONDecodeError):
                    ctype = None
        if ctype == "continuous" and src and tgt:
            prev_by_target[tgt] = src
    return prev_by_target


def _group_shots_into_chains(
    shots: list[dict],
    prev_by_target: dict[str, str],
) -> list[list[tuple[int, dict]]]:
    """Group shots into sequential continuous chains; independent/jump_cut shots form 1-shot chains."""
    chains: list[list[tuple[int, dict]]] = []
    tail_to_chain: dict[str, list[tuple[int, dict]]] = {}
    for idx, shot in enumerate(shots):
        shot_id = shot.get("shot_id", f"shot-{idx + 1:03d}")
        prev_id = prev_by_target.get(shot_id)
        if prev_id and prev_id in tail_to_chain:
            chain = tail_to_chain.pop(prev_id)
            chain.append((idx, shot))
            tail_to_chain[shot_id] = chain
        else:
            chain = [(idx, shot)]
            chains.append(chain)
            tail_to_chain[shot_id] = chain
    return chains


def _load_lipsync_clients():
    global _LIPSYNC_CLIENTS_MODULE
    if _LIPSYNC_CLIENTS_MODULE is not None:
        return _LIPSYNC_CLIENTS_MODULE
    spec = importlib.util.spec_from_file_location(
        "lipsync_clients", LIPSYNC_CLIENTS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _LIPSYNC_CLIENTS_MODULE = module
    return module


def _find_shot_tts_audio(manifest_dir: Path, shot_id: str) -> Path | None:
    cues: list[dict] = []
    am_path = manifest_dir / "audio-manifest.json"
    if am_path.is_file():
        try:
            cues.extend(json.loads(am_path.read_text(encoding="utf-8")).get("cues") or [])
        except (OSError, json.JSONDecodeError):
            pass
    state_path = manifest_dir / "sequence-state.json"
    if not cues and state_path.is_file():
        try:
            cues.extend(json.loads(state_path.read_text(encoding="utf-8")).get("tracks", {}).get("audio_timeline") or [])
        except (OSError, json.JSONDecodeError):
            pass
    for cue in cues:
        if cue.get("track_type") != "tts" or cue.get("shot_id") != shot_id:
            continue
        for key in ("wav_path", "asset_path"):
            raw = cue.get(key)
            if not raw:
                continue
            p = Path(raw)
            for cand in ([p] if p.is_absolute() else [manifest_dir / p, REPO / p]):
                if cand.is_file():
                    return cand
        audio_id = cue.get("audio_id")
        if audio_id:
            fb = manifest_dir / "audio" / f"{audio_id}.wav"
            if fb.is_file():
                return fb
    return None


def _resolve_manifest_path(raw: str | None, manifest_dir: Path | None) -> Path | None:
    if not raw:
        return None
    p = Path(raw)
    if p.is_file():
        return p
    candidates = [REPO / raw]
    if manifest_dir is not None:
        candidates.insert(0, manifest_dir / p.name)
        candidates.insert(0, manifest_dir / raw)
    for cand in candidates:
        if cand.is_file():
            return cand
    return p


def _format_shots_summary(shots_state: list[dict]) -> str:
    parts = []
    for idx, st in enumerate(shots_state, start=1):
        status = st.get("status", "queued")
        pct = int(st.get("progress", 0))
        if status == "downloading":
            parts.append(f"Shot {idx}: đang tải...")
        elif status == "qa_checking":
            parts.append(f"Shot {idx}: Vision QA...")
        elif status == "qa_retrying":
            retries = st.get("qa_retries", 0)
            m_ret = st.get("max_retries", 2)
            parts.append(f"Shot {idx}: Vision FAIL (Auto-retrying {retries}/{m_ret}...)")
        elif status == "lipsyncing":
            parts.append(f"Shot {idx}: Lip-Sync...")
        elif status == "failed":
            parts.append(f"Shot {idx}: lỗi")
        else:
            parts.append(f"Shot {idx}: {pct}%")
    return " - ".join(parts)


def _load_asset_registry_module():
    if "asset_registry" in sys.modules:
        return sys.modules["asset_registry"]
    spec = importlib.util.spec_from_file_location("asset_registry", ASSET_REGISTRY_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["asset_registry"] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_frame_compositor_module():
    if "frame_compositor" in sys.modules:
        return sys.modules["frame_compositor"]
    spec = importlib.util.spec_from_file_location("frame_compositor", FRAME_COMPOSITOR_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["frame_compositor"] = mod
    spec.loader.exec_module(mod)
    return mod


def _resolve_existing_ref_path(raw_path: str | None, manifest_dir: Path) -> str | None:
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    p = Path(raw_path.strip())
    candidates = [p] if p.is_absolute() else [REPO / p, manifest_dir / p, p]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def _resolve_scene_asset_locks(
    manifest_dir: Path,
    state_path: str | Path | None = None,
    asset_registry_path: str | Path | None = None,
) -> dict:
    """Resolve primary reference image (character > prop), trigger words, and shot frame_casting."""
    resolved_state = Path(state_path) if state_path is not None else (manifest_dir / "sequence-state.json")
    locks: dict = {}
    state_shots: list = []
    if resolved_state.is_file():
        try:
            st = _read_json_file(str(resolved_state))
            if isinstance(st, dict):
                if isinstance(st.get("global_locks"), dict):
                    locks = st["global_locks"]
                tracks = st.get("tracks")
                if isinstance(tracks, dict) and isinstance(tracks.get("shots"), list):
                    state_shots = tracks["shots"]
        except (OSError, json.JSONDecodeError, RenderError):
            locks = {}
            state_shots = []

    registry = None
    reg_file = Path(asset_registry_path) if asset_registry_path is not None else DEFAULT_ASSET_REGISTRY_FILE
    if reg_file.is_file():
        try:
            ar_mod = _load_asset_registry_module()
            registry = ar_mod.AssetRegistry.from_file(reg_file)
        except Exception:  # noqa: BLE001
            registry = None

    primary_ref_image: str | None = None
    trigger_words: list[str] = []

    def _collect(items: list | None, id_key: str) -> None:
        nonlocal primary_ref_image
        if not isinstance(items, list):
            return
        for item in items:
            aid = None
            inline_ref = None
            inline_tw = None
            if isinstance(item, str) and item.strip():
                aid = item.strip()
            elif isinstance(item, dict):
                raw_id = item.get(id_key) or item.get("asset_id")
                if isinstance(raw_id, str) and raw_id.strip():
                    aid = raw_id.strip()
                inline_ref = item.get("reference_image_path")
                inline_tw = item.get("trigger_word")

            reg_entry = registry.get_asset(aid) if (registry is not None and aid) else None
            ref_candidate = _resolve_existing_ref_path(inline_ref, manifest_dir)
            if not ref_candidate and registry is not None and aid:
                ref_candidate = registry.get_reference_image(aid)
            if not primary_ref_image and ref_candidate:
                primary_ref_image = ref_candidate

            tw = inline_tw if isinstance(inline_tw, str) and inline_tw.strip() else (
                reg_entry.get("trigger_word") if isinstance(reg_entry, dict) else ""
            )
            if isinstance(tw, str) and tw.strip() and tw.strip() not in trigger_words:
                trigger_words.append(tw.strip())

    # Priority: characters first, then props
    _collect(locks.get("characters"), "character_id")
    _collect(locks.get("props"), "prop_id")

    shot_castings: dict[str, dict] = {}
    fc_mod = None
    for s_entry in state_shots:
        if not isinstance(s_entry, dict):
            continue
        sid = str(s_entry.get("shot_id") or "").strip()
        fc = s_entry.get("frame_casting")
        if not sid or not isinstance(fc, dict):
            continue
        staged_ref = _resolve_existing_ref_path(fc.get("staged_reference_path"), manifest_dir)
        spatial_desc = ""
        try:
            if fc_mod is None:
                fc_mod = _load_frame_compositor_module()
            spatial_desc = fc_mod.describe_spatial_layout(fc, registry)
        except Exception:  # noqa: BLE001
            spatial_desc = ""
        shot_castings[sid] = {
            "staged_reference_path": staged_ref,
            "spatial_description": spatial_desc,
        }

    return {
        "primary_ref_image": primary_ref_image,
        "trigger_words": trigger_words,
        "shot_castings": shot_castings,
    }


def _apply_asset_reference_to_payload(
    request_payload: dict,
    asset_locks: dict,
    shot_state: dict,
    shot_id: str | None = None,
) -> None:
    """Inject staged/asset reference image (unless visual_handoff already exists), trigger words & spatial layout."""
    shot_casting = (asset_locks.get("shot_castings") or {}).get(shot_id) if shot_id else None
    has_handoff = bool(
        (request_payload.get("visual_handoff") or {}).get("init_image_path")
        or request_payload.get("init_image_path")
        or request_payload.get("init_image")
        or shot_state.get("visual_handoff_applied")
        or shot_state.get("init_image_path")
    )
    if has_handoff:
        handoff_img = (
            (request_payload.get("visual_handoff") or {}).get("init_image_path")
            or request_payload.get("init_image_path")
            or request_payload.get("init_image")
            or shot_state.get("init_image_path")
        )
        if handoff_img:
            request_payload.setdefault("visual_handoff", {"init_image_path": str(handoff_img)})
            request_payload.setdefault("init_image_path", str(handoff_img))
    else:
        staged_ref = shot_casting.get("staged_reference_path") if isinstance(shot_casting, dict) else None
        primary_ref = staged_ref or asset_locks.get("primary_ref_image")
        if primary_ref:
            request_payload["init_image_path"] = primary_ref
            shot_state["init_image_path"] = primary_ref
            shot_state["asset_reference_applied"] = True
            shot_state["asset_reference_image"] = primary_ref
            if staged_ref:
                shot_state["staged_reference_applied"] = True

    spatial_desc = shot_casting.get("spatial_description") if isinstance(shot_casting, dict) else ""
    if isinstance(spatial_desc, str) and spatial_desc.strip():
        for key in ("prompt", "scene_prompt", "visual_prompt"):
            val = request_payload.get(key)
            if isinstance(val, str) and spatial_desc.strip().lower() not in val.lower():
                request_payload[key] = f"{val} {spatial_desc.strip()}".strip() if val.strip() else spatial_desc.strip()

    for tw in reversed(asset_locks.get("trigger_words") or []):
        for key in ("prompt", "scene_prompt", "visual_prompt"):
            val = request_payload.get(key)
            if isinstance(val, str) and tw.lower() not in val.lower():
                request_payload[key] = f"{tw}, {val}" if val.strip() else tw


def execute_cloud_render(
    manifest_path: str | Path,
    engine: str,
    output_dir: str | Path,
    api_key: str | None = None,
    client=None,
    progress_cb=None,
    poll_interval: float = 1.0,
    max_poll_attempts: int = 120,
    max_workers: int = 4,
    max_retries: int = 2,
    vision_evaluator=None,
    lip_sync: bool = False,
    lipsync_client=None,
    lipsync_api_key: str | None = None,
    max_budget_usd: float | None = None,
    resume: bool = False,
    fallback_engine: str | None = None,
    fallback_client=None,
    fallback_api_key: str | None = None,
    state_path: str | Path | None = None,
    asset_registry_path: str | Path | None = None,
) -> dict:
    """Execute parallel cloud video rendering (submit, poll, download, Vision QA) for all shots."""
    if engine not in CLOUD_ENGINE_CONFIG:
        raise RenderError(
            f"engine must be one of {tuple(CLOUD_ENGINE_CONFIG)}, got {engine!r}"
        )
    norm_fallback = (
        None
        if fallback_engine is None or str(fallback_engine).strip().lower() in ("", "none")
        else str(fallback_engine).strip()
    )
    if norm_fallback is not None and norm_fallback not in CLOUD_ENGINE_CONFIG:
        raise RenderError(
            f"fallback_engine must be one of {tuple(CLOUD_ENGINE_CONFIG)} or 'none', got {fallback_engine!r}"
        )
    if norm_fallback == engine:
        norm_fallback = None
    cfg = CLOUD_ENGINE_CONFIG[engine]
    model = cfg["model"]
    env_key = cfg["env_key"]
    resolved_key = (api_key if api_key is not None else os.environ.get(env_key, "")).strip()
    if not resolved_key:
        raise ConfigurationError(f"Thiếu {env_key} trong file .env")

    manifest = load_manifest(manifest_path)
    if manifest.get("overall_status") != "PASS":
        raise RenderError(
            f"manifest overall_status is {manifest.get('overall_status')!r}, not 'PASS'"
        )
    if model != "openai_sora" and model not in manifest.get("models", []):
        raise RenderError(
            f"manifest was not built for model {model!r} (models: {manifest.get('models')})"
        )

    if client is None:
        cc_mod = _load_cloud_clients()
        client = getattr(cc_mod, cfg["client_cls"])()

    evaluator = vision_evaluator
    if evaluator is None:
        qa_mod = _load_vision_qa()
        if qa_mod.load_llm_config().get("api_key"):
            evaluator = qa_mod.VisionQAEvaluator()

    ls_client = lipsync_client
    if lip_sync and ls_client is None:
        ls_mod = _load_lipsync_clients()
        ls_client = ls_mod.SyncLabsClient()

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir = Path(manifest_path).resolve().parent
    asset_locks = _resolve_scene_asset_locks(
        manifest_dir,
        state_path=state_path,
        asset_registry_path=asset_registry_path,
    )
    shots = manifest["shots"]
    allowed_retries = max(0, int(max_retries))

    state_lock = threading.Lock()
    cp_mod = _load_render_checkpoint()
    cp_mgr = cp_mod.CheckpointManager(out_dir / cp_mod.DEFAULT_CHECKPOINT_NAME)
    shot_payload_hashes: dict[int, str] = {}
    pricing = _load_cost_estimator().load_pricing()
    budget_limit = float(max_budget_usd) if max_budget_usd is not None else None
    budget_state = {
        "max_budget_usd": budget_limit,
        "spent_usd": 0.0,
        "halted": False,
    }

    def _try_reserve_budget(next_cost: float) -> bool:
        with state_lock:
            if budget_state["halted"]:
                return False
            if budget_limit is not None and (
                budget_state["spent_usd"] + next_cost > budget_limit + 1e-9
            ):
                budget_state["halted"] = True
                return False
            budget_state["spent_usd"] = round(budget_state["spent_usd"] + next_cost, 6)
            return True

    def _halt_shot_for_budget(idx: int, next_cost: float, shot_spent_usd: float = 0.0) -> dict:
        with state_lock:
            shots_state[idx]["status"] = "BUDGET_EXCEEDED"
            shots_state[idx]["error"] = (
                f"BUDGET_EXCEEDED: spent ${budget_state['spent_usd']:.4f} "
                f"+ next ${next_cost:.4f} > max ${budget_limit:.4f}"
                if budget_limit is not None
                else "BUDGET_EXCEEDED"
            )
            sid = shots_state[idx]["shot_id"]
            ph = shot_payload_hashes.get(idx, "")
        cp_mgr.record_shot(
            shot_id=sid,
            status="BUDGET_EXCEEDED",
            payload_hash=ph,
            spent_usd=shot_spent_usd,
        )
        _emit("budget_exceeded")
        return shots_state[idx]

    shots_state = [
        {
            "shot_id": s.get("shot_id", f"shot-{i + 1:03d}"),
            "order": s.get("order", i + 1),
            "status": "queued",
            "progress": 0,
            "task_id": None,
            "video_url": None,
            "local_video_path": None,
            "qa_status": None,
            "qa_reason": None,
            "qa_confidence": None,
            "qa_retries": 0,
            "max_retries": allowed_retries,
            "seed": None,
            "lip_sync_applied": False,
            "lip_sync_audio_path": None,
            "visual_handoff_applied": False,
            "init_image_path": None,
            "asset_reference_applied": False,
            "asset_reference_image": None,
            "resumed_from_checkpoint": False,
            "engine_used": engine,
            "fallback_triggered": False,
            "fallback_reason": None,
            "error": None,
        }
        for i, s in enumerate(shots)
    ]

    def _emit(stage: str = "cloud_render") -> None:
        if progress_cb is None:
            return
        with state_lock:
            snapshot = [dict(x) for x in shots_state]
        avg_pct = sum(int(x.get("progress", 0)) for x in snapshot) // max(1, len(snapshot))
        overall_pct = 15 + int(0.70 * avg_pct)
        summary = _format_shots_summary(snapshot)
        progress_cb(
            stage=stage,
            progress=overall_pct,
            shots_progress=snapshot,
            message=summary,
        )

    def _run_one_shot(idx: int, shot: dict) -> dict:
        shot_id = shot.get("shot_id", f"shot-{idx + 1:03d}")
        req_paths = shot.get("request_paths") or {}
        req_raw = req_paths.get(model)
        req_path = _resolve_manifest_path(req_raw, manifest_dir)
        if model == "openai_sora" and (not req_path or not req_path.is_file()):
            fallback_src_raw = (
                req_paths.get("kling")
                or req_paths.get("wan")
                or shot.get("render_payload_path")
            )
            fallback_src_path = _resolve_manifest_path(fallback_src_raw, manifest_dir)
            if not fallback_src_path or not fallback_src_path.is_file():
                raise RenderError(f"{shot_id}: no source request found for openai_sora")
            src_payload = _read_json_file(str(fallback_src_path))
            sora_model = os.environ.get("OPENAI_VIDEO_MODEL", "").strip() or "sora-2"
            dur = shot.get("duration_sec") or src_payload.get("duration_sec") or 4
            request_payload = {
                "model": sora_model,
                "prompt": str(src_payload.get("prompt") or src_payload.get("visual_prompt") or ""),
                "seconds": str(max(1, int(round(float(dur))))),
                "size": str(src_payload.get("size") or "1280x720"),
            }
            if isinstance(src_payload.get("visual_handoff"), dict):
                request_payload["visual_handoff"] = dict(src_payload["visual_handoff"])
            for k in ("init_image_path", "init_image", "image", "reference_image", "seed"):
                if src_payload.get(k) is not None:
                    request_payload[k] = src_payload[k]
        else:
            if not req_path or not req_path.is_file():
                raise RenderError(f"{shot_id}: {model} request not found: {req_raw}")
            request_payload = _read_json_file(str(req_path))
            val_errors = VALIDATORS[model](request_payload)
            if val_errors:
                raise RenderError(f"{shot_id}: {model} request invalid: {'; '.join(val_errors)}")

        with state_lock:
            _apply_asset_reference_to_payload(request_payload, asset_locks, shots_state[idx], shot_id=shot_id)

        payload_hash = cp_mgr.compute_payload_hash(request_payload)
        with state_lock:
            shot_payload_hashes[idx] = payload_hash

        if resume and cp_mgr.can_reuse_shot(shot_id, payload_hash):
            cp_entry = cp_mgr.get_shot(shot_id)
            with state_lock:
                shots_state[idx]["status"] = "completed"
                shots_state[idx]["progress"] = 100
                shots_state[idx]["local_video_path"] = cp_entry["video_path"]
                shots_state[idx]["qa_status"] = cp_entry.get("qa_status")
                shots_state[idx]["resumed_from_checkpoint"] = True
                shots_state[idx]["engine_used"] = cp_entry.get("engine_used") or engine
                shots_state[idx]["fallback_triggered"] = bool(cp_entry.get("fallback_triggered", False))
            _emit("checkpoint_resumed")
            return shots_state[idx]

        constraints, visual_prompt, rp_path = _extract_qa_context(
            shot, request_payload, manifest_dir
        )
        local_file = out_dir / f"{shot_id}.mp4"
        shot_duration = float(shot.get("duration_sec") or 0.0)
        qa_cost = round(pricing["vision_qa_per_shot"], 6)
        lipsync_cost = round(shot_duration * pricing["lipsync_per_sec"], 6)
        shot_spent_usd = 0.0

        def _build_fallback_payload(fb_model: str) -> dict:
            fb_raw = req_paths.get(fb_model)
            fb_path = _resolve_manifest_path(fb_raw, manifest_dir)
            if fb_path and fb_path.is_file():
                fb_payload = _read_json_file(str(fb_path))
                if fb_model in VALIDATORS:
                    val_errs = VALIDATORS[fb_model](fb_payload)
                    if val_errs:
                        raise RenderError(f"{shot_id}: {fb_model} fallback request invalid: {'; '.join(val_errs)}")
            elif fb_model == "openai_sora":
                sora_model = os.environ.get("OPENAI_VIDEO_MODEL", "").strip() or "sora-2"
                fb_payload = {
                    "model": sora_model,
                    "prompt": str(request_payload.get("prompt") or visual_prompt or ""),
                    "seconds": str(max(1, int(round(shot_duration or 4)))),
                    "size": str(request_payload.get("size") or "1280x720"),
                }
            else:
                fb_payload = dict(request_payload)
                fb_payload["model"] = fb_model
            with state_lock:
                tracked_init = shots_state[idx].get("init_image_path")
            preserved_init = (
                tracked_init
                or request_payload.get("init_image")
                or request_payload.get("image")
                or request_payload.get("reference_image")
                or (request_payload.get("visual_handoff") or {}).get("init_image_path")
            )
            if preserved_init:
                fb_payload["image"] = str(preserved_init)
                fb_payload["init_image"] = str(preserved_init)
                fb_payload["reference_image"] = str(preserved_init)
            if isinstance(request_payload.get("visual_handoff"), dict):
                fb_payload["visual_handoff"] = dict(request_payload["visual_handoff"])
            elif preserved_init and "visual_handoff" not in fb_payload:
                fb_payload["visual_handoff"] = {"init_image_path": str(preserved_init)}
            return fb_payload

        def _run_engine_attempts(
            active_model: str,
            active_client,
            active_key: str,
            active_payload: dict,
        ) -> str:
            nonlocal shot_spent_usd
            active_video_cost = round(shot_duration * pricing[f"{active_model}_per_sec"], 6)

            for attempt in range(allowed_retries + 1):
                if not _try_reserve_budget(active_video_cost):
                    _halt_shot_for_budget(idx, active_video_cost, shot_spent_usd=shot_spent_usd)
                    return "BUDGET_EXCEEDED"
                shot_spent_usd = round(shot_spent_usd + active_video_cost, 6)

                task_id = active_client.submit_task(active_payload, active_key)
                with state_lock:
                    shots_state[idx]["task_id"] = task_id
                    shots_state[idx]["status"] = "queued"
                    if "seed" in active_payload:
                        shots_state[idx]["seed"] = active_payload["seed"]
                _emit("cloud_submit")

                video_url = None
                for _ in range(max_poll_attempts):
                    poll_res = active_client.poll_task_status(task_id, active_key)
                    status = poll_res.get("status", "running")
                    pct = int(poll_res.get("progress", 0))
                    with state_lock:
                        shots_state[idx]["status"] = status
                        shots_state[idx]["progress"] = pct
                        if poll_res.get("video_url"):
                            shots_state[idx]["video_url"] = poll_res["video_url"]
                        if poll_res.get("error"):
                            shots_state[idx]["error"] = poll_res["error"]
                    _emit("cloud_poll")
                    if status == "completed":
                        video_url = poll_res.get("video_url")
                        break
                    if status == "failed":
                        raise RenderError(
                            f"{shot_id}: cloud render failed: {poll_res.get('error') or 'unknown error'}"
                        )
                    if poll_interval > 0:
                        time.sleep(poll_interval)
                else:
                    raise RenderError(f"{shot_id}: cloud render timed out after {max_poll_attempts} polls")

                if not video_url:
                    raise RenderError(f"{shot_id}: completed without video_url")

                with state_lock:
                    shots_state[idx]["status"] = "downloading"
                _emit("cloud_download")

                active_client.download_video(video_url, local_file)

                if evaluator is None:
                    with state_lock:
                        shots_state[idx]["status"] = "completed"
                        shots_state[idx]["progress"] = 100
                        shots_state[idx]["local_video_path"] = str(local_file)
                        shots_state[idx]["qa_status"] = "SKIPPED"
                        shots_state[idx]["qa_reason"] = "LLM_API_KEY not configured"
                    _emit("cloud_download")
                    return "COMPLETED"

                with state_lock:
                    shots_state[idx]["status"] = "qa_checking"
                    shots_state[idx]["local_video_path"] = str(local_file)
                _emit("qa_checking")

                if not _try_reserve_budget(qa_cost):
                    _halt_shot_for_budget(idx, qa_cost, shot_spent_usd=shot_spent_usd)
                    return "BUDGET_EXCEEDED"
                shot_spent_usd = round(shot_spent_usd + qa_cost, 6)

                qa_res = evaluator.evaluate(
                    local_file,
                    physics_negative_constraints=constraints,
                    visual_prompt=visual_prompt,
                    shot_id=shot_id,
                )
                qa_status = str(qa_res.get("status", "FAIL")).upper()
                qa_reason = str(qa_res.get("reason") or "")
                qa_conf = qa_res.get("confidence")

                if qa_status == "PASS":
                    with state_lock:
                        shots_state[idx]["status"] = "completed"
                        shots_state[idx]["progress"] = 100
                        shots_state[idx]["local_video_path"] = str(local_file)
                        shots_state[idx]["qa_status"] = "PASS"
                        shots_state[idx]["qa_reason"] = qa_reason
                        shots_state[idx]["qa_confidence"] = qa_conf
                    _emit("qa_pass")
                    return "COMPLETED"

                if attempt < allowed_retries:
                    if local_file.is_file():
                        local_file.unlink()
                    new_seed = random.randint(1, 2_147_483_647)
                    active_payload["seed"] = new_seed
                    if rp_path is not None and rp_path.is_file():
                        rp_data = _read_json_file(str(rp_path))
                        rp_data["seed"] = new_seed
                        _write_json(rp_path, rp_data)
                    with state_lock:
                        shots_state[idx]["status"] = "qa_retrying"
                        shots_state[idx]["progress"] = 0
                        shots_state[idx]["local_video_path"] = None
                        shots_state[idx]["qa_status"] = "FAIL"
                        shots_state[idx]["qa_reason"] = qa_reason
                        shots_state[idx]["qa_confidence"] = qa_conf
                        shots_state[idx]["qa_retries"] = attempt + 1
                        shots_state[idx]["seed"] = new_seed
                    _emit("qa_retry")
                else:
                    with state_lock:
                        shots_state[idx]["status"] = "completed"
                        shots_state[idx]["progress"] = 100
                        shots_state[idx]["local_video_path"] = str(local_file)
                        shots_state[idx]["qa_status"] = "FAIL"
                        shots_state[idx]["qa_reason"] = qa_reason
                        shots_state[idx]["qa_confidence"] = qa_conf
                        shots_state[idx]["qa_retries"] = allowed_retries
                    _emit("qa_fail")
                    return "QA_FAIL"
            return "COMPLETED"

        fallback_reason: str | None = None
        primary_outcome = "COMPLETED"
        try:
            primary_outcome = _run_engine_attempts(model, client, resolved_key, request_payload)
        except Exception as primary_exc:  # noqa: BLE001
            if norm_fallback is None:
                raise
            fallback_reason = str(primary_exc)
        else:
            if primary_outcome == "BUDGET_EXCEEDED":
                return shots_state[idx]
            if primary_outcome == "QA_FAIL" and norm_fallback is not None:
                with state_lock:
                    qa_r = shots_state[idx].get("qa_reason") or "unknown"
                fallback_reason = f"Vision QA FAIL after {allowed_retries} retries: {qa_r}"

        if fallback_reason is not None and norm_fallback is not None:
            fb_cfg = CLOUD_ENGINE_CONFIG[norm_fallback]
            fb_model = fb_cfg["model"]
            fb_key = (
                fallback_api_key
                if fallback_api_key is not None
                else os.environ.get(fb_cfg["env_key"], "")
            ).strip()
            fb_client = fallback_client
            if fb_client is None:
                if not fb_key:
                    raise ConfigurationError(
                        f"Thiếu {fb_cfg['env_key']} trong file .env cho fallback engine {norm_fallback}"
                    )
                cc_mod = _load_cloud_clients()
                fb_client = getattr(cc_mod, fb_cfg["client_cls"])()

            fb_payload = _build_fallback_payload(fb_model)
            if local_file.is_file():
                local_file.unlink()
            with state_lock:
                shots_state[idx]["engine_used"] = norm_fallback
                shots_state[idx]["fallback_triggered"] = True
                shots_state[idx]["fallback_reason"] = fallback_reason
                shots_state[idx]["status"] = "fallback_retrying"
                shots_state[idx]["progress"] = 0
                shots_state[idx]["qa_retries"] = 0
                shots_state[idx]["local_video_path"] = None
            _emit("cloud_fallback")

            fb_outcome = _run_engine_attempts(fb_model, fb_client, fb_key, fb_payload)
            if fb_outcome == "BUDGET_EXCEEDED":
                return shots_state[idx]

        if lip_sync and ls_client is not None:
            tts_audio = _find_shot_tts_audio(manifest_dir, shot_id)
            if tts_audio is not None:
                if not _try_reserve_budget(lipsync_cost):
                    return _halt_shot_for_budget(idx, lipsync_cost, shot_spent_usd=shot_spent_usd)
                shot_spent_usd = round(shot_spent_usd + lipsync_cost, 6)
                with state_lock:
                    shots_state[idx]["status"] = "lipsyncing"
                _emit("lipsyncing")
                synced_out = out_dir / "raw" / f"{shot_id}_lipsync.mp4"
                synced_path = ls_client.sync(
                    local_file,
                    tts_audio,
                    output_path=synced_out,
                    api_key=lipsync_api_key,
                )
                with state_lock:
                    shots_state[idx]["status"] = "completed"
                    shots_state[idx]["local_video_path"] = str(synced_path)
                    shots_state[idx]["lip_sync_applied"] = True
                    shots_state[idx]["lip_sync_audio_path"] = str(tts_audio)
                _emit("lipsync_done")

        with state_lock:
            final_vid = shots_state[idx]["local_video_path"]
            final_qa = shots_state[idx]["qa_status"]
            final_engine = shots_state[idx]["engine_used"]
            final_fb = shots_state[idx]["fallback_triggered"]
        cp_mgr.record_shot(
            shot_id=shot_id,
            status="COMPLETED",
            payload_hash=payload_hash,
            video_path=final_vid,
            qa_status=final_qa,
            spent_usd=shot_spent_usd,
            engine_used=final_engine,
            fallback_triggered=final_fb,
        )
        return shots_state[idx]

    continuous_edges = _load_continuous_edges(manifest, manifest_dir)
    chains = _group_shots_into_chains(shots, continuous_edges)
    vb_mod = _load_visual_bridge() if continuous_edges else None

    def _run_chain(chain: list[tuple[int, dict]]) -> None:
        pending_handoff: dict | None = None
        for pos, (idx, shot) in enumerate(chain):
            shot_id = shot.get("shot_id", f"shot-{idx + 1:03d}")
            if pending_handoff is not None and vb_mod is not None:
                payload_dir = manifest_dir
                rp_raw = shot.get("render_payload_path")
                rp_resolved = _resolve_manifest_path(rp_raw, manifest_dir)
                if rp_resolved and rp_resolved.is_file():
                    payload_dir = rp_resolved.parent
                vb_mod.inject_visual_handoff(
                    payload_dir,
                    pending_handoff,
                    target_shot_id=shot_id,
                    source_shot_id=pending_handoff.get("source_shot_id"),
                )
                with state_lock:
                    shots_state[idx]["visual_handoff_applied"] = True
                    shots_state[idx]["init_image_path"] = pending_handoff["image_path"]
                pending_handoff = None

            with state_lock:
                halted = budget_state["halted"]
            if halted:
                _halt_shot_for_budget(idx, 0.0)
                break

            shot_result = _run_one_shot(idx, shot)
            if shot_result.get("status") == "BUDGET_EXCEEDED":
                break

            has_next = pos + 1 < len(chain)
            if has_next and vb_mod is not None:
                qa_st = shot_result.get("qa_status")
                local_vid = shot_result.get("local_video_path")
                if local_vid and qa_st in ("PASS", "SKIPPED", None):
                    frame_out = out_dir / "bridge" / f"{shot_id}_last_frame.png"
                    cp_entry = cp_mgr.get_shot(shot_id)
                    restored_lf = None
                    if shot_result.get("resumed_from_checkpoint") and cp_entry:
                        lf = cp_entry.get("last_frame_info")
                        if isinstance(lf, dict) and lf.get("image_path") and Path(lf["image_path"]).is_file():
                            restored_lf = dict(lf)
                            restored_lf["source_shot_id"] = shot_id
                    if restored_lf is not None:
                        pending_handoff = restored_lf
                    else:
                        try:
                            frame_info = vb_mod.extract_last_frame(local_vid, frame_out)
                            frame_info["source_shot_id"] = shot_id
                            pending_handoff = frame_info
                            if cp_entry:
                                cp_mgr.record_shot(
                                    shot_id=shot_id,
                                    status=cp_entry.get("status", "COMPLETED"),
                                    payload_hash=cp_entry.get("payload_hash", ""),
                                    video_path=cp_entry.get("video_path"),
                                    video_sha256=cp_entry.get("video_sha256"),
                                    qa_status=cp_entry.get("qa_status"),
                                    last_frame_info=frame_info,
                                    spent_usd=cp_entry.get("spent_usd", 0.0),
                                    engine_used=cp_entry.get("engine_used"),
                                    fallback_triggered=bool(cp_entry.get("fallback_triggered", False)),
                                )
                        except (RuntimeError, OSError):
                            pending_handoff = None

    with ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(chains)))) as pool:
        future_map = {
            pool.submit(_run_chain, chain): chain for chain in chains
        }
        errors: list[str] = []
        for fut in as_completed(future_map):
            chain = future_map[fut]
            try:
                fut.result()
            except Exception as exc:  # noqa: BLE001
                for idx, _ in chain:
                    with state_lock:
                        if shots_state[idx]["status"] != "completed":
                            shots_state[idx]["status"] = "failed"
                            if not shots_state[idx]["error"]:
                                shots_state[idx]["error"] = str(exc)
                            failed_sid = shots_state[idx]["shot_id"]
                            failed_ph = shot_payload_hashes.get(idx, "")
                        else:
                            failed_sid = None
                            failed_ph = ""
                    if failed_sid is not None and cp_mgr.get_shot(failed_sid) is None:
                        cp_mgr.record_shot(
                            shot_id=failed_sid,
                            status="FAILED",
                            payload_hash=failed_ph,
                            spent_usd=0.0,
                        )
                errors.append(str(exc))
                _emit("cloud_error")

    overall_ok = all(s["status"] == "completed" for s in shots_state)
    synced_shots = [s["shot_id"] for s in shots_state if s.get("lip_sync_applied")]
    if budget_state["halted"]:
        overall_status = "BUDGET_EXCEEDED"
        errors.append(
            f"BUDGET_EXCEEDED: spent ${round(budget_state['spent_usd'], 4):.4f} "
            f"exceeded/reached max_budget_usd ${budget_limit:.4f}"
        )
    else:
        overall_status = "PASS" if overall_ok else "FAIL"
    report = {
        "executor_version": EXECUTOR_VERSION,
        "mode": "cloud",
        "engine": engine,
        "fallback_engine": norm_fallback,
        "model": model,
        "manifest_path": str(manifest_path),
        "sequence_id": manifest.get("sequence_id"),
        "overall_status": overall_status,
        "total_duration_sec": manifest.get("total_duration_sec"),
        "total_frames": sum(s["frame_count"] for s in shots),
        "shots": shots_state,
        "lip_sync": {
            "enabled": bool(lip_sync),
            "synced_shots": synced_shots,
        },
        "budget_guard": {
            "max_budget_usd": budget_state["max_budget_usd"],
            "spent_usd": round(budget_state["spent_usd"], 4),
            "halted": budget_state["halted"],
        },
        "errors": errors,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    _write_json(out_dir / DEFAULT_OUTPUT_NAME, report)
    return report


def execute(manifest_path: str | Path, model: str | None = None,
            mode: str = "dry-run",
            output_path: str | Path | None = None,
            client: BaseVideoModelClient | None = None,
            seconds_per_frame: float | None = None,
            engine: str | None = None,
            output_dir: str | Path | None = None,
            progress_cb=None,
            poll_interval: float = 1.0,
            max_poll_attempts: int = 120,
            max_workers: int = 4,
            lip_sync: bool = False,
            lipsync_client=None,
            lipsync_api_key: str | None = None,
            max_budget_usd: float | None = None,
            resume: bool = False,
            fallback_engine: str | None = None) -> dict:
    """Execute the manifest's shots for ``model``; return the report.

    In dry-run mode no client is needed and no network call is made.
    In live mode a client is required (built from the environment
    when ``client`` is None). When ``engine`` is ``cloud_kling`` or
    ``cloud_wan``, executes parallel cloud submit/poll/download.
    When ``output_path`` is given the report is written there as JSON.
    """
    if engine in CLOUD_ENGINE_CONFIG:
        target_dir = output_dir or (Path(manifest_path).resolve().parent / "video")
        report = execute_cloud_render(
            manifest_path=manifest_path,
            engine=engine,
            output_dir=target_dir,
            client=client,
            progress_cb=progress_cb,
            poll_interval=poll_interval,
            max_poll_attempts=max_poll_attempts,
            max_workers=max_workers,
            lip_sync=lip_sync,
            lipsync_client=lipsync_client,
            lipsync_api_key=lipsync_api_key,
            max_budget_usd=max_budget_usd,
            resume=resume,
            fallback_engine=fallback_engine,
        )
        if output_path is not None:
            _write_json(output_path, report)
        return report
    if model not in SUPPORTED_MODELS:
        raise RenderError(
            f"model must be one of {SUPPORTED_MODELS}, got {model!r}")
    if mode not in ("dry-run", "live"):
        raise RenderError(
            f"mode must be 'dry-run' or 'live', got {mode!r}")
    manifest = load_manifest(manifest_path)
    if manifest.get("overall_status") != "PASS":
        raise RenderError(
            "manifest overall_status is "
            f"{manifest.get('overall_status')!r}, not 'PASS' "
            f"({manifest.get('error', 'no detail')}); refusing to "
            f"render")
    if model not in manifest.get("models", []):
        raise RenderError(
            f"manifest was not built for model {model!r} "
            f"(models: {manifest.get('models')})")
    if mode == "live" and client is None:
        client = make_client(model)
    shots = manifest["shots"]
    continuity = [build_continuity_reference(shots[i], shots[i + 1],
                                             model)
                  for i in range(len(shots) - 1)]
    factor = (seconds_per_frame
              if seconds_per_frame is not None
              else DEFAULT_SECONDS_PER_FRAME[model])
    manifest_dir = Path(manifest_path).resolve().parent
    entries = []
    for index, shot in enumerate(shots):
        reference = continuity[index - 1] if index > 0 else None
        entries.append(_process_shot(
            shot, model, mode, reference, client, seconds_per_frame,
            manifest_dir=manifest_dir))
    total_frames = sum(s["frame_count"] for s in shots)
    report = {
        "executor_version": EXECUTOR_VERSION,
        "mode": mode,
        "model": model,
        "manifest_path": str(manifest_path),
        "sequence_id": manifest.get("sequence_id"),
        "overall_status": (
            "PASS" if all(
                e["status"] in ("dry_run_ok", "submitted")
                for e in entries) else "FAIL"),
        "total_duration_sec": manifest.get("total_duration_sec"),
        "total_frames": total_frames,
        "total_request_bytes": sum(
            e["request_bytes"] for e in entries),
        "estimated_total_processing_sec": round(
            sum(e["estimated_processing_sec"] or 0 for e in entries),
            3),
        "estimate": {
            "seconds_per_frame": factor,
            "basis": ESTIMATE_BASIS,
            "confidence": "low",
        },
        "shots": entries,
        "continuity": continuity,
        "capability_notes": copy.deepcopy(_REFERENCE_SUPPORT),
        "errors": [e for entry in entries
                   for e in entry["validation_errors"]],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    if output_path is not None:
        _write_json(output_path, report)
    return report

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render Executor: execute a sequence manifest "
                    "against a video model (dry-run by default).")
    parser.add_argument("manifest",
                        help="input sequence-manifest.json")
    parser.add_argument("--model", default=None,
                        help="target model: kling or wan (default: "
                             "the manifest's model when it is a "
                             "single model)")
    parser.add_argument("--dry-run", action="store_true",
                        help="validate + simulate only (default)")
    parser.add_argument("--live", action="store_true",
                        help="submit for real; requires the model's "
                             "*_API_KEY and *_API_BASE_URL in the "
                             "environment")
    parser.add_argument("--output", default=None,
                        help="output render-report.json (default: "
                             "render-report.json next to the manifest)")
    parser.add_argument("--seconds-per-frame", type=float, default=None,
                        help="override the placeholder processing-"
                             "time factor (seconds per frame)")
    parser.add_argument("--timeout", type=float, default=60.0,
                        help="HTTP timeout in seconds for live mode")
    args = parser.parse_args(argv)
    if args.dry_run and args.live:
        parser.error("--dry-run and --live are mutually exclusive")
    mode = "live" if args.live else "dry-run"
    manifest_path = Path(args.manifest)
    output_path = (args.output or str(
        manifest_path.parent / DEFAULT_OUTPUT_NAME))
    try:
        manifest = load_manifest(manifest_path)
    except RenderError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        _write_json(output_path, _fail_report(
            manifest_path, args.model or "unknown", mode, exc))
        return 1
    model = args.model
    if model is None:
        single = manifest.get("model")
        model = single if single in SUPPORTED_MODELS else None
    if model not in SUPPORTED_MODELS:
        parser.error(
            "--model must be 'kling' or 'wan' (or the manifest must "
            "carry a single model)")
    try:
        client = None
        if mode == "live":
            client = make_client(model, timeout_sec=args.timeout)
        report = execute(
            manifest_path, model, mode=mode, output_path=output_path,
            client=client, seconds_per_frame=args.seconds_per_frame)
    except ConfigurationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        _write_json(output_path, _fail_report(
            manifest_path, model, mode, exc,
            sequence_id=manifest.get("sequence_id")))
        return 2
    except RenderError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        _write_json(output_path, _fail_report(
            manifest_path, model, mode, exc,
            sequence_id=manifest.get("sequence_id")))
        return 1
    print(f"Render report ({mode}, model={model}): {output_path}")
    print(f"  overall_status: {report['overall_status']}")
    print(f"  shots: {len(report['shots'])}  "
          f"total_frames: {report['total_frames']}  "
          f"total_duration_sec: {report['total_duration_sec']}")
    print(f"  total_request_bytes: {report['total_request_bytes']}  "
          f"estimated_total_processing_sec: "
          f"{report['estimated_total_processing_sec']} "
          f"(placeholder, low confidence)")
    if report["overall_status"] != "PASS":
        for error in report["errors"]:
            print(f"  ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
