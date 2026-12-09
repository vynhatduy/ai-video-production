#!/usr/bin/env python3
"""2D-to-3D Asset Reconstruction & GLB Generator (v4.8.0).

Supports:
- ``local_relief``: Built-in offline RGBA-to-watertight-GLB relief mesh using Pillow + stdlib.
- ``comfyui_3d``: Local ComfyUI Image-to-3D workflow (LoadImage -> TripoSR/Hunyuan3D -> SaveGLB).
- ``cloud_tripo``: Tripo3D REST API v2.
- ``cloud_meshy``: Meshy REST API v1.
"""
from __future__ import annotations

import base64
import importlib.util
import io
import json
import math
import os
import struct
import time
from pathlib import Path
from typing import Any

import requests
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
VALID_3D_PROVIDERS = ("local_relief", "comfyui_3d", "cloud_tripo", "cloud_meshy")


class Missing3DProviderKeyError(ValueError):
    """Raised when a cloud 3D provider is selected without its API key."""


class MeshGenerationError(RuntimeError):
    """Raised when 3D mesh generation fails."""


def _load_config_manager():
    cfg_path = REPO_ROOT / "studio" / "config_manager.py"
    spec = importlib.util.spec_from_file_location("studio_config_manager", cfg_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pad4(data: bytes, pad_byte: bytes = b"\x00") -> bytes:
    rem = len(data) % 4
    if rem == 0:
        return data
    return data + pad_byte * (4 - rem)


def _normalize_vec3(x: float, y: float, z: float) -> tuple[float, float, float]:
    length = math.sqrt(x * x + y * y + z * z)
    if length < 1e-12:
        return (0.0, 0.0, 1.0)
    return (x / length, y / length, z / length)


def build_glb_from_2d_image(
    image_path: str | Path,
    output_glb_path: str | Path,
    depth_scale: float = 0.18,
    thickness: float = 0.08,
    grid_size: int = 48,
) -> dict[str, Any]:
    """Build a watertight glTF 2.0 binary (.glb) relief mesh from an RGBA 2D image."""
    src_path = Path(image_path)
    if not src_path.is_file():
        raise FileNotFoundError(f"Khong tim thay anh dau vao: {src_path}")

    grid_n = max(8, min(192, int(grid_size)))
    d_scale = max(0.0, min(1.0, float(depth_scale)))
    thick = max(0.005, min(1.0, float(thickness)))

    with Image.open(src_path) as im:
        rgba = im.convert("RGBA")
        w, h = rgba.size
        pixels = rgba.load()

        # Encode texture PNG (cap at 1024px to keep GLB compact)
        tex_img = rgba
        if max(w, h) > 1024:
            tex_img = rgba.copy()
            tex_img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        png_buf = io.BytesIO()
        tex_img.save(png_buf, format="PNG", optimize=True)
        png_bytes = png_buf.getvalue()

    # Determine active cells where subject alpha > 32
    active = [[False] * grid_n for _ in range(grid_n)]
    any_active = False
    for gy in range(grid_n):
        v_c = (gy + 0.5) / grid_n
        py = min(h - 1, max(0, int(v_c * (h - 1))))
        for gx in range(grid_n):
            u_c = (gx + 0.5) / grid_n
            px = min(w - 1, max(0, int(u_c * (w - 1))))
            if pixels[px, py][3] > 32:
                active[gy][gx] = True
                any_active = True

    if not any_active:
        raise ValueError("Anh dau vao trong suot hoan toan (khong co chu the alpha > 32)")

    max_dim = float(max(w, h, 1))
    aspect_x = w / max_dim
    aspect_y = h / max_dim

    # Allocate front/back vertices for corners of active cells
    front_idx: dict[tuple[int, int], int] = {}
    back_idx: dict[tuple[int, int], int] = {}
    positions: list[tuple[float, float, float]] = []
    uvs: list[tuple[float, float]] = []

    def _get_corner_pair(ix: int, iy: int) -> tuple[int, int]:
        key = (ix, iy)
        if key in front_idx:
            return front_idx[key], back_idx[key]
        u = ix / grid_n
        v = iy / grid_n
        px = min(w - 1, max(0, int(round(u * (w - 1)))))
        py = min(h - 1, max(0, int(round(v * (h - 1)))))
        r, g, b, _a = pixels[px, py]
        lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
        x = (u - 0.5) * aspect_x
        y = (0.5 - v) * aspect_y
        z_half = (thick * 0.5) + (lum * d_scale)

        fi = len(positions)
        positions.append((x, y, z_half))
        uvs.append((u, v))
        bi = len(positions)
        positions.append((x, y, -z_half))
        uvs.append((u, v))
        front_idx[key] = fi
        back_idx[key] = bi
        return fi, bi

    indices: list[tuple[int, int, int]] = []
    for gy in range(grid_n):
        for gx in range(grid_n):
            if not active[gy][gx]:
                continue
            f00, b00 = _get_corner_pair(gx, gy)
            f10, b10 = _get_corner_pair(gx + 1, gy)
            f11, b11 = _get_corner_pair(gx + 1, gy + 1)
            f01, b01 = _get_corner_pair(gx, gy + 1)

            # Front face (+Z, CCW)
            indices.append((f00, f01, f11))
            indices.append((f00, f11, f10))
            # Back face (-Z, CCW)
            indices.append((b00, b11, b01))
            indices.append((b00, b10, b11))

            # Watertight side rim on boundary edges
            if gy == 0 or not active[gy - 1][gx]:
                indices.append((f00, f10, b10))
                indices.append((f00, b10, b00))
            if gy == grid_n - 1 or not active[gy + 1][gx]:
                indices.append((f11, f01, b01))
                indices.append((f11, b01, b11))
            if gx == 0 or not active[gy][gx - 1]:
                indices.append((f01, f00, b00))
                indices.append((f01, b00, b01))
            if gx == grid_n - 1 or not active[gy][gx + 1]:
                indices.append((f10, f11, b11))
                indices.append((f10, b11, b10))

    # Accumulate smooth vertex normals
    v_count = len(positions)
    nx_acc = [0.0] * v_count
    ny_acc = [0.0] * v_count
    nz_acc = [0.0] * v_count
    for i0, i1, i2 in indices:
        p0 = positions[i0]
        p1 = positions[i1]
        p2 = positions[i2]
        ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        fnx = uy * vz - uz * vy
        fny = uz * vx - ux * vz
        fnz = ux * vy - uy * vx
        for idx in (i0, i1, i2):
            nx_acc[idx] += fnx
            ny_acc[idx] += fny
            nz_acc[idx] += fnz

    normals = [_normalize_vec3(nx_acc[i], ny_acc[i], nz_acc[i]) for i in range(v_count)]

    # Compute POSITION min/max
    xs = [p[0] for p in positions]
    ys = [p[1] for p in positions]
    zs = [p[2] for p in positions]
    pos_min = [min(xs), min(ys), min(zs)]
    pos_max = [max(xs), max(ys), max(zs)]

    # Pack binary buffers (each padded to 4 bytes)
    pos_bytes = b"".join(struct.pack("<fff", *p) for p in positions)
    norm_bytes = b"".join(struct.pack("<fff", *n) for n in normals)
    uv_bytes = b"".join(struct.pack("<ff", *uv) for uv in uvs)
    idx_bytes = b"".join(struct.pack("<III", *tri) for tri in indices)

    pos_off = 0
    norm_off = pos_off + len(pos_bytes)
    uv_off = norm_off + len(norm_bytes)
    idx_off = uv_off + len(uv_bytes)
    img_off = idx_off + len(idx_bytes)

    bin_chunk = _pad4(pos_bytes + norm_bytes + uv_bytes + idx_bytes + png_bytes, b"\x00")

    out_path = Path(output_glb_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    gltf_doc = {
        "asset": {
            "version": "2.0",
            "generator": "ai-video-production-mesh-generator/4.8.0",
        },
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": out_path.stem}],
        "meshes": [
            {
                "name": out_path.stem,
                "primitives": [
                    {
                        "attributes": {
                            "POSITION": 0,
                            "NORMAL": 1,
                            "TEXCOORD_0": 2,
                        },
                        "indices": 3,
                        "material": 0,
                        "mode": 4,
                    }
                ],
            }
        ],
        "materials": [
            {
                "name": f"{out_path.stem}_mat",
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 0},
                    "metallicFactor": 0.05,
                    "roughnessFactor": 0.78,
                },
                "doubleSided": False,
            }
        ],
        "textures": [{"sampler": 0, "source": 0}],
        "samplers": [
            {
                "magFilter": 9729,
                "minFilter": 9987,
                "wrapS": 33071,
                "wrapT": 33071,
            }
        ],
        "images": [
            {
                "bufferView": 4,
                "mimeType": "image/png",
            }
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": v_count,
                "type": "VEC3",
                "min": pos_min,
                "max": pos_max,
            },
            {
                "bufferView": 1,
                "componentType": 5126,
                "count": v_count,
                "type": "VEC3",
            },
            {
                "bufferView": 2,
                "componentType": 5126,
                "count": v_count,
                "type": "VEC2",
            },
            {
                "bufferView": 3,
                "componentType": 5125,
                "count": len(indices) * 3,
                "type": "SCALAR",
            },
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": pos_off, "byteLength": len(pos_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": norm_off, "byteLength": len(norm_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": uv_off, "byteLength": len(uv_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": idx_off, "byteLength": len(idx_bytes), "target": 34963},
            {"buffer": 0, "byteOffset": img_off, "byteLength": len(png_bytes)},
        ],
        "buffers": [{"byteLength": len(bin_chunk)}],
    }

    json_chunk = _pad4(json.dumps(gltf_doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), b" ")
    total_length = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)

    with open(out_path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, total_length))
        fh.write(struct.pack("<II", len(json_chunk), 0x4E4F534A))  # JSON
        fh.write(json_chunk)
        fh.write(struct.pack("<II", len(bin_chunk), 0x004E4942))  # BIN\0
        fh.write(bin_chunk)

    return {
        "glb_path": str(out_path),
        "vertex_count": v_count,
        "triangle_count": len(indices),
        "provider": "local_relief",
        "file_size_bytes": out_path.stat().st_size,
    }


def _count_glb_stats(glb_path: Path) -> tuple[int, int]:
    """Read vertex and triangle counts from a GLB JSON chunk if available."""
    try:
        raw = glb_path.read_bytes()
        if len(raw) < 20 or raw[:4] != b"glTF":
            return 0, 0
        json_len, json_type = struct.unpack_from("<II", raw, 12)
        if json_type != 0x4E4F534A:
            return 0, 0
        gltf = json.loads(raw[20:20 + json_len].decode("utf-8").rstrip(" \x00"))
        accessors = gltf.get("accessors") or []
        meshes = gltf.get("meshes") or []
        if not meshes:
            return 0, 0
        prim = (meshes[0].get("primitives") or [{}])[0]
        pos_idx = (prim.get("attributes") or {}).get("POSITION")
        idx_acc = prim.get("indices")
        v_cnt = int(accessors[pos_idx]["count"]) if pos_idx is not None and pos_idx < len(accessors) else 0
        t_cnt = int(accessors[idx_acc]["count"]) // 3 if idx_acc is not None and idx_acc < len(accessors) else 0
        return v_cnt, t_cnt
    except Exception:
        return 0, 0


def _generate_via_tripo(
    src_path: Path,
    out_path: Path,
    api_key: str,
    timeout_s: float = 180.0,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {api_key}"}
    with open(src_path, "rb") as fh:
        up_resp = requests.post(
            "https://api.tripo3d.ai/v2/openapi/upload",
            headers=headers,
            files={"file": (src_path.name, fh, "image/png")},
            timeout=60,
        )
    if not up_resp.ok:
        raise MeshGenerationError(f"Tripo3D upload failed ({up_resp.status_code}): {up_resp.text[:300]}")
    up_data = up_resp.json().get("data") or {}
    image_token = up_data.get("image_token")
    if not image_token:
        raise MeshGenerationError("Tripo3D upload khong tra ve image_token")

    task_resp = requests.post(
        "https://api.tripo3d.ai/v2/openapi/task",
        headers={**headers, "Content-Type": "application/json"},
        json={
            "type": "image_to_model",
            "file": {"type": src_path.suffix.lstrip(".") or "png", "file_token": image_token},
        },
        timeout=30,
    )
    if not task_resp.ok:
        raise MeshGenerationError(f"Tripo3D task failed ({task_resp.status_code}): {task_resp.text[:300]}")
    task_id = (task_resp.json().get("data") or {}).get("task_id")
    if not task_id:
        raise MeshGenerationError("Tripo3D khong tra ve task_id")

    deadline = time.monotonic() + timeout_s
    model_url = ""
    while time.monotonic() < deadline:
        poll = requests.get(
            f"https://api.tripo3d.ai/v2/openapi/task/{task_id}",
            headers=headers,
            timeout=30,
        )
        if not poll.ok:
            raise MeshGenerationError(f"Tripo3D poll error ({poll.status_code})")
        data = poll.json().get("data") or {}
        status = str(data.get("status") or "").lower()
        if status == "success":
            output = data.get("output") or {}
            model_url = output.get("model") or output.get("pbr_model") or ""
            break
        if status in ("failed", "cancelled", "unknown"):
            raise MeshGenerationError(f"Tripo3D task {task_id} ket thuc voi trang thai: {status}")
        time.sleep(2.0)

    if not model_url:
        raise MeshGenerationError(f"Tripo3D task {task_id} timeout hoac khong co model URL")

    dl = requests.get(model_url, timeout=120)
    if not dl.ok:
        raise MeshGenerationError(f"Khong tai duoc GLB tu Tripo3D ({dl.status_code})")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(dl.content)
    v_cnt, t_cnt = _count_glb_stats(out_path)
    return {
        "glb_path": str(out_path),
        "vertex_count": v_cnt,
        "triangle_count": t_cnt,
        "provider": "cloud_tripo",
        "file_size_bytes": out_path.stat().st_size,
    }


def _generate_via_meshy(
    src_path: Path,
    out_path: Path,
    api_key: str,
    timeout_s: float = 180.0,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    b64 = base64.b64encode(src_path.read_bytes()).decode("ascii")
    create_resp = requests.post(
        "https://api.meshy.ai/openapi/v1/image-to-3d",
        headers=headers,
        json={"image_url": f"data:image/png;base64,{b64}", "enable_pbr": True},
        timeout=60,
    )
    if not create_resp.ok:
        raise MeshGenerationError(f"Meshy task failed ({create_resp.status_code}): {create_resp.text[:300]}")
    task_id = create_resp.json().get("result")
    if not task_id:
        raise MeshGenerationError("Meshy khong tra ve task_id")

    deadline = time.monotonic() + timeout_s
    glb_url = ""
    while time.monotonic() < deadline:
        poll = requests.get(
            f"https://api.meshy.ai/openapi/v1/image-to-3d/{task_id}",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30,
        )
        if not poll.ok:
            raise MeshGenerationError(f"Meshy poll error ({poll.status_code})")
        data = poll.json()
        status = str(data.get("status") or "").upper()
        if status == "SUCCEEDED":
            glb_url = (data.get("model_urls") or {}).get("glb") or ""
            break
        if status in ("FAILED", "EXPIRED", "CANCELED"):
            raise MeshGenerationError(f"Meshy task {task_id} that bai: {status}")
        time.sleep(2.5)

    if not glb_url:
        raise MeshGenerationError(f"Meshy task {task_id} timeout hoac khong co GLB URL")

    dl = requests.get(glb_url, timeout=120)
    if not dl.ok:
        raise MeshGenerationError(f"Khong tai duoc GLB tu Meshy ({dl.status_code})")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(dl.content)
    v_cnt, t_cnt = _count_glb_stats(out_path)
    return {
        "glb_path": str(out_path),
        "vertex_count": v_cnt,
        "triangle_count": t_cnt,
        "provider": "cloud_meshy",
        "file_size_bytes": out_path.stat().st_size,
    }


def _generate_via_comfyui(
    src_path: Path,
    out_path: Path,
    comfyui_url: str,
    timeout_s: float = 180.0,
) -> dict[str, Any]:
    base = comfyui_url.rstrip("/")
    with open(src_path, "rb") as fh:
        up = requests.post(
            f"{base}/upload/image",
            files={"image": (src_path.name, fh, "image/png")},
            data={"overwrite": "true"},
            timeout=30,
        )
    if not up.ok:
        raise MeshGenerationError(f"ComfyUI upload image failed ({up.status_code}): {up.text[:200]}")
    uploaded_name = up.json().get("name") or src_path.name

    workflow = {
        "1": {
            "class_type": "LoadImage",
            "inputs": {"image": uploaded_name},
        },
        "2": {
            "class_type": "TripoSR",
            "inputs": {"image": ["1", 0]},
        },
        "3": {
            "class_type": "SaveGLB",
            "inputs": {"mesh": ["2", 0], "filename_prefix": out_path.stem},
        },
    }
    q_resp = requests.post(f"{base}/prompt", json={"prompt": workflow}, timeout=30)
    if not q_resp.ok:
        raise MeshGenerationError(f"ComfyUI queue 3D workflow failed ({q_resp.status_code}): {q_resp.text[:200]}")
    prompt_id = q_resp.json().get("prompt_id")
    if not prompt_id:
        raise MeshGenerationError("ComfyUI khong tra ve prompt_id")

    deadline = time.monotonic() + timeout_s
    glb_info: dict[str, str] | None = None
    while time.monotonic() < deadline:
        hist = requests.get(f"{base}/history/{prompt_id}", timeout=15)
        if hist.ok:
            payload = hist.json().get(prompt_id) or {}
            outputs = payload.get("outputs") or {}
            for node_out in outputs.values():
                for key in ("3d", "meshes", "glb", "files"):
                    items = node_out.get(key) or []
                    if items and isinstance(items[0], dict) and items[0].get("filename"):
                        glb_info = items[0]
                        break
                if glb_info:
                    break
            if glb_info:
                break
        time.sleep(1.5)

    if not glb_info:
        raise MeshGenerationError(f"ComfyUI 3D workflow {prompt_id} timeout hoac khong co file .glb")

    dl = requests.get(
        f"{base}/view",
        params={
            "filename": glb_info["filename"],
            "subfolder": glb_info.get("subfolder", ""),
            "type": glb_info.get("type", "output"),
        },
        timeout=60,
    )
    if not dl.ok:
        raise MeshGenerationError(f"Khong tai duoc GLB tu ComfyUI ({dl.status_code})")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(dl.content)
    v_cnt, t_cnt = _count_glb_stats(out_path)
    return {
        "glb_path": str(out_path),
        "vertex_count": v_cnt,
        "triangle_count": t_cnt,
        "provider": "comfyui_3d",
        "file_size_bytes": out_path.stat().st_size,
    }


def generate_3d_from_image(
    image_path: str | Path,
    output_glb_path: str | Path,
    provider: str = "local_relief",
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dispatch 2D-to-3D reconstruction to the selected provider."""
    opts = dict(options or {})
    prov = (provider or "local_relief").strip()
    if prov not in VALID_3D_PROVIDERS:
        raise ValueError(f"Provider 3D khong hop le: {prov!r}. Hop le: {VALID_3D_PROVIDERS}")

    src_path = Path(image_path)
    out_path = Path(output_glb_path)

    if prov == "local_relief":
        return build_glb_from_2d_image(
            src_path,
            out_path,
            depth_scale=float(opts.get("depth_scale", 0.18)),
            thickness=float(opts.get("thickness", 0.08)),
            grid_size=int(opts.get("grid_size", 48)),
        )

    cm = _load_config_manager()
    dotenv_path = opts.get("dotenv_path")
    dotenv = cm.parse_dotenv(Path(dotenv_path)) if dotenv_path is not None else cm.parse_dotenv()

    if prov == "cloud_tripo":
        api_key = cm.resolve_api_key("TRIPO_API_KEY", ("TRIPO_API_KEY",), dotenv=dotenv)
        if not api_key:
            raise Missing3DProviderKeyError(
                "Thieu TRIPO_API_KEY. Hay cau hinh TRIPO_API_KEY trong ⚙️ Cau hinh hoac chon Local Relief 3D."
            )
        return _generate_via_tripo(src_path, out_path, api_key)

    if prov == "cloud_meshy":
        api_key = cm.resolve_api_key("MESHY_API_KEY", ("MESHY_API_KEY",), dotenv=dotenv)
        if not api_key:
            raise Missing3DProviderKeyError(
                "Thieu MESHY_API_KEY. Hay cau hinh MESHY_API_KEY trong ⚙️ Cau hinh hoac chon Local Relief 3D."
            )
        return _generate_via_meshy(src_path, out_path, api_key)

    # comfyui_3d
    comfy_url = (
        str(opts.get("comfyui_url") or "").strip()
        or os.environ.get("COMFYUI_URL", "").strip()
        or str(dotenv.get("COMFYUI_URL", "")).strip()
        or "http://127.0.0.1:8188"
    )
    return _generate_via_comfyui(src_path, out_path, comfy_url)
