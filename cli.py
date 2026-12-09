#!/usr/bin/env python3
"""Unified CLI: cloud pipeline (validate/audit/handoff/compile/sequence/render)
+ local FFmpeg (preview/approve/render-ffmpeg).

    python3 cli.py validate <blueprint.json>... [--schema-dir DIR]
    python3 cli.py audit <blueprint.json>... [--next <blueprint.json>] [--json]
    python3 cli.py handoff <blueprint.json> --target-id SCENE_001_SHOT_002 -o out.json
    python3 cli.py compile <blueprint.json> [--model kling|wan|both] [--output-dir DIR]
    python3 cli.py sequence <blueprint.json>... [--models kling wan] [--output-dir DIR]
    python3 cli.py render <sequence-manifest.json> [--model kling|wan] [--dry-run|--live]
    python3 cli.py preview <sequence-manifest.json> -o pipeline/output/sequence-preview.html
    python3 cli.py approve <sequence-manifest.json>
    python3 cli.py render-ffmpeg <sequence-manifest.json> --output-dir pipeline/output/video \\
        [--script-only] [--bo-qua-duyet]
    python3 cli.py compose <scene-script.json> [--models kling wan]
        [--output-dir composer/output/<scene_id>]
    python3 cli.py export-comfyui <sequence-manifest.json>
        [--output-dir <thu muc manifest>/comfyui-bundle]
        [--overwrite] [--profile <profile.json>]
    python3 cli.py run <scene-script.json>
        [--output-dir composer/output/<scene_id>] [--profile <profile.json>]

Preview-Before-Render: ``render-ffmpeg`` only runs when ``preview-approved.json``
(created by ``approve`` after the user looked at the HTML) matches the sha256 of
the CURRENT manifest.

Exit codes: 0 ok; 1 business error (schema-invalid blueprint, audit with
errors, sequence FAIL, render cloud request missing / report FAIL, compose
geometry / handoff / orchestration FAIL, export-comfyui exporter FAIL);
2 usage / missing file / broken JSON / wrong model / missing flag /
compose script error (missing field, bad shot_id, unknown template) /
export-comfyui chua co exporter / profile khong ton tai, sai schema; 3 render-ffmpeg not approved; 4
render-ffmpeg render error. ``run`` chay compose -> preview HTML ->
export-comfyui trong mot lenh (khong goi ComfyUI API, khong render-ffmpeg);
exit code theo buoc loi dau tien.
Modules are loaded by file path (hyphenated directories are not importable).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent


def _load(name: str, rel: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _shot_tag(shot_id: str, order: int) -> str:
    """Short tag for file names, e.g. '001' for SCENE_001_SHOT_001.

    Same rule as ``pipeline/orchestrate_sequence._shot_tag``: trailing
    number of the shot_id, zero-padded to 3; falls back to the
    1-based shot order when the shot_id has no numeric tail.
    """
    parts = str(shot_id).split("_")
    if parts and parts[-1].isdigit():
        return parts[-1].zfill(3)
    return f"{order + 1:03d}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="Unified CLI: cloud pipeline (validate/audit/handoff/compile/"
                    "sequence/render) + local FFmpeg (preview/approve/render-ffmpeg)"
                    " + Scene Composer (compose) + ComfyUI export "
                    "(export-comfyui) + one-shot run (run)")
    sub = parser.add_subparsers(dest="command")

    v = sub.add_parser("validate", help="kiem tra blueprint theo JSON Schema v1.1")
    v.add_argument("blueprints", nargs="+", help="blueprint JSON file(s)")
    v.add_argument("--schema-dir", default=None,
                   help="schema directory (default: motion-blueprint/schemas)")

    a = sub.add_parser("audit", help="kiem tra vat ly blueprint / handoff giua 2 shot")
    a.add_argument("blueprints", nargs="+", help="blueprint JSON file(s)")
    a.add_argument("--next", default=None,
                   help="blueprint shot ke tiep: audit transition thay vi tung shot")
    a.add_argument("--json", action="store_true",
                   help="chi in JSON ket qua (khong dung voi --next)")

    h = sub.add_parser("handoff", help="trich end state shot N thanh start state shot N+1")
    h.add_argument("blueprint", help="source shot blueprint JSON")
    h.add_argument("--target-id", dest="target_id", default=None,
                   help="shot_id dich (vi du SCENE_001_SHOT_002)")
    h.add_argument("--next-shot-id", dest="target_id", default=None,
                   help="alias cua --target-id (ten flag cua handoff_transformer.main)")
    h.add_argument("-o", "--output", required=True, help="handoff JSON output path")
    h.add_argument("--continuity-type", default="continuous",
                   choices=["continuous", "location_change", "matching", "time_jump"])
    h.add_argument("--gap-sec", type=float, default=0.0)
    h.add_argument("--bootstrap", default=None,
                   help="cung ghi bootstrap blueprint skeleton vao duong dan nay")
    h.add_argument("--duration", type=float, default=2.0,
                   help="bootstrap target duration in seconds")
    h.add_argument("--fps", type=int, default=24, help="bootstrap fps (24/25/30/60)")

    c = sub.add_parser("compile", help="bien blueprint thanh render payload + model request(s)")
    c.add_argument("blueprint", help="input *.blueprint.json")
    c.add_argument("--model", choices=["kling", "wan", "both"], default="both")
    c.add_argument("--output-dir", default=None, help="mac dinh: thu muc hien tai")
    c.add_argument("--theme", default=None, help="ap dung theme prompt pack (prompt-library)")

    s = sub.add_parser("sequence", help="chay chuoi shot: validate + audit + handoff + compile + manifest")
    s.add_argument("blueprints", nargs="+", help="blueprint files in shot order")
    s.add_argument("--models", nargs="+", choices=["kling", "wan"],
                   default=["kling", "wan"])
    s.add_argument("--output-dir", default=None, help="mac dinh: pipeline/output")
    s.add_argument("--manifest-name", default="sequence-manifest.json")

    r = sub.add_parser("render", help="chay manifest tren model cloud (dry-run mac dinh)")
    r.add_argument("manifest", help="input sequence-manifest.json")
    r.add_argument("--model", default=None,
                   help="target model: kling or wan (mac dinh: model don cua manifest)")
    r.add_argument("--dry-run", action="store_true", help="validate + simulate only (default)")
    r.add_argument("--live", action="store_true",
                   help="submit for real; requires *_API_KEY and *_API_BASE_URL")
    r.add_argument("--output", default=None,
                   help="output render-report.json (default: render-report.json next to manifest)")
    r.add_argument("--seconds-per-frame", type=float, default=None)
    r.add_argument("--timeout", type=float, default=60.0,
                   help="HTTP timeout in seconds for live mode (chi dung khi --live)")
    r.add_argument("--max-budget-usd", type=float, default=None,
                   help="tran ngan sach toi da (USD) cho cloud render")
    r.add_argument("--resume", action="store_true",
                   help="tiep tuc tu render-checkpoint.json, bo qua shot da hoan tat")
    r.add_argument("--clear-checkpoint", action="store_true",
                   help="xoa render-checkpoint.json truoc khi render")
    r.add_argument("--fallback-engine", default="none",
                   choices=["cloud_openai", "cloud_kling", "cloud_wan", "none"],
                   help="engine du phong cho tung shot khi engine chinh loi/QA FAIL (mac dinh: none)")

    p = sub.add_parser("preview", help="sinh sequence-preview.html tu sequence-manifest.json")
    p.add_argument("manifest")
    p.add_argument("-o", "--output", default=None, help="mac dinh: <thu muc manifest>/sequence-preview.html")
    ap = sub.add_parser("approve", help="ghi preview-approved.json (sha256 cua manifest) sau khi xem HTML")
    ap.add_argument("manifest")
    rf = sub.add_parser("render-ffmpeg", help="render cuc bo bang FFmpeg (can duyet truoc)")
    rf.add_argument("manifest")
    rf.add_argument("--output-dir", default=None, help="mac dinh: <thu muc manifest>/video")
    rf.add_argument("--script-only", action="store_true", help="chi xuat frame + script, khong chay ffmpeg")
    rf.add_argument("--bo-qua-duyet", action="store_true", help="bo qua chot duyet (in canh bao)")
    rf.add_argument("--frames-dir", default=None, help="thu muc frame that (<dir>/shot-001/frame_0000.png...); mac dinh: ve frame animatic")
    rf.add_argument("--hud-overlay", choices=["none", "static", "dynamic"], default="none", help="HUD: none (mac dinh), static (drawtext) hoac dynamic (Pillow composite)")
    rf.add_argument("--audio-manifest", default=None, help="duong dan audio-manifest.json (mac dinh: tu tim ben canh manifest)")
    rf.add_argument("--lip-sync", action="store_true", help="tu dong dong bo khau hinh cho cac shot co TTS qua SyncLabsClient")

    co = sub.add_parser("compose", help="ghep scene-script thanh blueprint chain + manifest (qua Scene Composer)")
    co.add_argument("script", help="scene-script JSON (composer/examples/*.script.json)")
    co.add_argument("--output-dir", default=None, help="mac dinh: composer/output/<scene_id>")
    co.add_argument("--models", nargs="+", choices=["kling", "wan"],
                    default=["kling", "wan"],
                    help="mac dinh: ca hai model (both)")
    co.add_argument("--theme", default=None, help="ap dung theme prompt pack (prompt-library)")

    ec = sub.add_parser("export-comfyui", help="xuat ComfyUI bundle tu sequence-manifest.json")
    ec.add_argument("manifest", help="input sequence-manifest.json")
    ec.add_argument("--output-dir", default=None,
                    help="mac dinh: <thu muc manifest>/comfyui-bundle")
    ec.add_argument("--overwrite", action="store_true",
                    help="ghi de bundle da ton tai (mac dinh: bao loi neu thu muc dich khong rong)")
    ec.add_argument("--profile", default=None,
                    help="duong dan file .comfyui-profile.json (mac dinh: gia tri Phase 3)")
    ec.add_argument("--asset-registry",
                    default=str(REPO / "generation-adapter" / "examples" / "asset_registry.json"),
                    help="duong dan file asset_registry.json de inject LoRA (mac dinh: generation-adapter/examples/asset_registry.json)")
    ec.add_argument("--sequence-state", default=None,
                    help="duong dan file sequence-state.json (mac dinh: tu dong tim canh manifest)")

    rn = sub.add_parser("run", help="mot lenh: compose -> preview HTML -> export-comfyui (khong goi ComfyUI API, khong render-ffmpeg)")
    rn.add_argument("script", help="scene-script JSON (composer/examples/*.script.json)")
    rn.add_argument("--output-dir", default=None, help="mac dinh: composer/output/<scene_id>")
    rn.add_argument("--profile", default=None,
                    help="duong dan file .comfyui-profile.json cho buoc export-comfyui (mac dinh: gia tri Phase 3)")
    rn.add_argument("--asset-registry",
                    default=str(REPO / "generation-adapter" / "examples" / "asset_registry.json"),
                    help="duong dan file asset_registry.json de inject LoRA (mac dinh: generation-adapter/examples/asset_registry.json)")
    rn.add_argument("--theme", default=None, help="ap dung theme prompt pack (prompt-library)")
    rn.add_argument("--lip-sync", action="store_true", help="tu dong dong bo khau hinh cho cac shot co TTS qua SyncLabsClient")
    rn.add_argument("--max-budget-usd", type=float, default=None,
                    help="tran ngan sach toi da (USD) cho cloud render")
    rn.add_argument("--resume", action="store_true",
                    help="tiep tuc tu render-checkpoint.json, bo qua shot da hoan tat")
    rn.add_argument("--clear-checkpoint", action="store_true",
                    help="xoa render-checkpoint.json truoc khi chay")
    rn.add_argument("--fallback-engine", default="none",
                    choices=["cloud_openai", "cloud_kling", "cloud_wan", "none"],
                    help="engine du phong cho tung shot khi engine chinh loi/QA FAIL (mac dinh: none)")

    pp = sub.add_parser("prompt-pack", help="quan ly va khoi tao theme prompt packs (prompt-library)")
    pp_sub = pp.add_subparsers(dest="prompt_pack_command")
    pp_sub.add_parser("list", help="liet ke cac theme prompt pack")
    pp_show = pp_sub.add_parser("show", help="xem chi tiet mot theme prompt pack")
    pp_show.add_argument("theme", help="ten theme hoac pack_id")
    pp_init = pp_sub.add_parser("init-script", help="khoi tao nhanh scene-script.json theo theme")
    pp_init.add_argument("theme", help="ten theme hoac pack_id")
    pp_init.add_argument("-o", "--output", required=True, help="duong dan file *.script.json dau ra")

    pt = sub.add_parser("patch", help="ap dung patch co cau truc vao sequence-state.json qua Safety Loop")
    pt.add_argument("state", help="input sequence-state.json")
    pt.add_argument("--ops", required=True, help="file JSON chua danh sach patch operations")
    pt.add_argument("--strict", action="store_true", help="tu dong rollback neu gap loi vat ly")

    au = sub.add_parser("audio", help="sinh file am thanh cuc bo (.wav) va audio-manifest.json tu sequence-state.json")
    au.add_argument("state", help="input sequence-state.json")
    au.add_argument("--output-dir", default=None, help="mac dinh: thu muc chua sequence-state.json")

    gn = sub.add_parser("generate", help="bien dich prompt ngon ngu tu nhien thanh scene-script.json (va tuy chon --auto-run)")
    gn.add_argument("prompt", help="prompt ngon ngu tu nhien mo ta chuoi hanh dong va phong cach")
    gn.add_argument("--output-dir", default=None, help="mac dinh: composer/output/<scene_id>")
    gn.add_argument("--scene-id", default="SCENE_050", help="scene_id dich (mac dinh: SCENE_050)")
    gn.add_argument("--auto-run", action="store_true", help="tu dong chay compose -> audio -> preview -> comfyui export -> ffmpeg mux")
    gn.add_argument("--no-llm", action="store_true", help="tat LLM parser, ep dung rule-based (offline/CI)")

    st = sub.add_parser("studio", help="khoi dong Local Web Studio tuong tac (single-scene hoac multi-scene project)")
    st.add_argument("state", help="input sequence-state.json hoac project.json")
    st.add_argument("--port", type=int, default=8080, help="cong HTTP server (mac dinh: 8080)")
    st.add_argument("--host", default="127.0.0.1", help="dia chi bind (mac dinh: 127.0.0.1)")

    en = sub.add_parser("export-nle", help="xuat Final Cut Pro 7 XML (sequence-project.xml) tu sequence-state.json")
    en.add_argument("state", help="input sequence-state.json")
    en.add_argument("--output-dir", "-o", default=None, help="thu muc output (mac dinh: <thu muc state>/nle-export)")
    en.add_argument("--video-dir", default=None, help="thu muc chua clip .mp4 tung shot (tuy chon)")

    es = sub.add_parser("export-srt", help="xuat phu de SubRip (.srt) tu sequence-state.json")
    es.add_argument("state", help="input sequence-state.json")
    es.add_argument("--output-dir", "-o", default=None, help="thu muc output (mac dinh: thu muc chua state)")

    soc = sub.add_parser("export-social", help="xuat video doc 9:16 (Pan & Scan + phu de TikTok + audio/BGM)")
    soc.add_argument("state", help="input sequence-state.json")
    soc.add_argument("--format", dest="aspect_format", default="9:16",
                     choices=["9:16", "1:1", "4:5"],
                     help="ti le khung hinh (mac dinh: 9:16)")
    soc.add_argument("--output-dir", "-o", default=None,
                     help="thu muc output (mac dinh: <thu muc state>/social)")
    soc.add_argument("--script-only", action="store_true",
                     help="chi xuat frame + script, khong chay ffmpeg")
    soc.add_argument("--bo-qua-duyet", action="store_true",
                     help="bo qua kiem tra duyet preview")
    soc.add_argument("--lip-sync", action="store_true",
                     help="tu dong dong bo khau hinh cho cac shot co TTS qua SyncLabsClient")

    est = sub.add_parser("estimate", help="uoc tinh chi phi & thoi gian render truoc khi chay Cloud API")
    est.add_argument("target", help="duong dan sequence-state.json hoac sequence-manifest.json")
    est.add_argument("--engine", default="kling",
                     choices=["kling", "wan", "openai_sora", "cloud_openai", "cloud_kling", "cloud_wan"],
                     help="cloud engine (mac dinh: kling)")
    est.add_argument("--lip-sync", action="store_true", help="tinh them chi phi lip-sync")
    est.add_argument("--bgm", action="store_true", help="tinh them chi phi nhac nen BGM")
    est.add_argument("--no-vision-qa", action="store_true", help="tat Vision QA auto-retry")
    est.add_argument("--max-retries", type=int, default=2, help="so lan retry toi da moi shot (mac dinh: 2)")
    est.add_argument("--json", action="store_true", dest="as_json", help="xuat ket qua dang JSON")

    proj = sub.add_parser("project", help="dieu phoi du an nhieu canh (multi-scene) & ghep master film/SRT")
    proj.add_argument("project", help="duong dan file project.json")
    proj.add_argument("--output-dir", required=True, help="thu muc xuat ket qua du an")
    proj.add_argument("--engine", default="dry_run", choices=["dry_run", "cloud_openai", "cloud_kling", "cloud_wan"],
                      help="render engine (mac dinh: dry_run)")
    proj.add_argument("--fallback-engine", default="none", choices=["none", "cloud_openai", "cloud_kling", "cloud_wan"],
                      help="engine du phong khi engine chinh loi hoac fail Vision QA (mac dinh: none)")
    proj.add_argument("--max-budget-usd", type=float, default=None,
                      help="tran ngan sach dung chung cho toan du an (USD)")
    proj.add_argument("--resume", action="store_true",
                      help="tiep tuc tu project-checkpoint.json, bo qua cac canh da COMPLETED")

    pkg = sub.add_parser("package", help="dong goi ban ban giao kem SHA-256 manifest va kiem dinh toan ven")
    pkg.add_argument("source", nargs="?", default=None, help="thu muc output nguon (Multi-Scene Project hoac Single Scene)")
    pkg.add_argument("--dest", default=None, help="thu muc dich chua goi ban giao")
    pkg.add_argument("--zip", action="store_true", help="dong goi them file <dest>.zip")
    pkg.add_argument("--verify", default=None, help="kiem dinh goi ban giao da dong goi theo delivery-manifest.json")
    pkg.add_argument("--json", action="store_true", dest="as_json", help="xuat ket qua dang JSON")
    return parser


_SCENE_ID_RE = re.compile(r"^SCENE_\d{3}$")

# ComposerError gom ca loi script (usage, exit 2) lan loi nghiep vu
# (exit 1). Phan biet bang noi dung thong bao (xem _validate_script
# trong composer/scene_composer.py); mac dinh la loi nghiep vu.
# Ngoai le: "khong khop handoff" (strict_match=false) la loi nghiep vu
# (exit 1), phai kiem tra TRUOC marker chung "khong khop".
_COMPOSE_USAGE_MARKERS = (
    "khong doc duoc script", "JSON loi", "script phai la JSON object",
    "thieu field bat buoc", "khong ho tro", "khong khop",
    "phai la chuoi khong rong", "fps phai la", "khong hop le",
    "camera co key la", "camera thieu", "lens_mm phai",
    "props cap scene phai la", "prop thieu",
    "prop cap scene phai la dict", "shots phai la list",
    "shot phai la dict", "khong thuoc scene", "shot_id lap lai",
    "phai tang dan", "template khong ton tai", "khong build duoc",
    "params phai la dict", "params thua", "thieu param bat buoc",
    "o scene props", "model phai la", "theme khong hop le",
)


def _default_compose_output_dir(script_data: dict) -> Path:
    """Output mac dinh: composer/output/<scene_id> (khong de scene khac)."""
    return REPO / "composer" / "output" / str(script_data["scene_id"])


def _compose_error_code(exc: Exception) -> int:
    """ComposerError -> 2 neu la loi script (usage), 1 neu nghiep vu."""
    msg = str(exc)
    if "khong khop handoff" in msg:
        return 1
    if any(marker in msg for marker in _COMPOSE_USAGE_MARKERS):
        return 2
    return 1


def _default_export_output_dir(manifest_path) -> Path:
    """Output mac dinh cua export-comfyui: <thu muc manifest>/comfyui-bundle.

    Cung ten voi mac dinh cua comfyui_exporter.main.
    """
    return Path(manifest_path).parent / "comfyui-bundle"


def _default_run_output_dir(script_data: dict) -> Path:
    """Output mac dinh cua run: giong compose (composer/output/<scene_id>)."""
    return _default_compose_output_dir(script_data)


def _resolve_cli_profile(profile_arg):
    """Validate --profile truoc khi export.

    Tra (profile_da_validate | None, loi | None): None -> (None, None)
    (khong --profile: exporter dung gia tri mac dinh Phase 3); file
    khong ton tai (FileNotFoundError) / sai schema, JSON hong
    (ValueError) -> (None, thong bao) de caller in ERROR va tra exit 2,
    khong traceback. Profile hop le tra ve dict da validate (exporter
    nhan ca dict lan duong dan) de chac chan bundle dung dung profile
    vua kiem tra.
    """
    if profile_arg is None:
        return None, None
    try:
        prof_mod = _load("comfyui_profile",
                         "generation-adapter/comfyui_profile.py")
    except (OSError, ImportError, AttributeError) as exc:
        return None, f"chua co comfyui_profile: {exc}"
    try:
        return prof_mod.load_profile(profile_arg), None
    except FileNotFoundError as exc:
        return None, str(exc)
    except ValueError as exc:
        return None, f"profile khong hop le: {exc}"


def _export_comfyui(manifest: Path, out_dir: Path,
                    overwrite: bool = False,
                    profile=None,
                    asset_registry=None,
                    sequence_state=None) -> tuple[int, dict | None]:
    """Goi comfyui_exporter.export_comfyui_bundle (nap theo duong dan
    file, giong _load).

    Tra (exit_code, summary): 0 ok; 1 loi nghiep vu tu exporter
    (ValueError, vi du manifest/link khong hop le); 2 chua co exporter /
    exporter thieu ham / thieu file / JSON hong / thu muc dich da ton tai
    ma khong --overwrite / profile khong ton tai, sai schema. Profile
    (None | duong dan) duoc validate truoc roi truyen xuong exporter
    dang dict da validate; None thi exporter dung mac dinh Phase 3.
    """
    resolved_profile, profile_err = _resolve_cli_profile(profile)
    if profile_err is not None:
        print(f"ERROR: {profile_err}", file=sys.stderr)
        return 2, None
    try:
        exp = _load("comfyui_exporter",
                    "generation-adapter/drivers/comfyui_exporter.py")
    except (OSError, ImportError, AttributeError) as exc:
        print(f"ERROR: chua co comfyui_exporter: {exc}", file=sys.stderr)
        return 2, None
    export_fn = getattr(exp, "export_comfyui_bundle", None)
    if not callable(export_fn):
        print("ERROR: comfyui_exporter thieu ham export_comfyui_bundle",
              file=sys.stderr)
        return 2, None
    try:
        summary = export_fn(manifest, out_dir, overwrite=overwrite,
                            profile=resolved_profile,
                            asset_registry=asset_registry,
                            sequence_state=sequence_state)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2, None
    except ValueError as exc:
        print(f"EXPORT-COMFYUI: FAIL -- {exc}", file=sys.stderr)
        return 1, None
    except Exception as exc:
        print(f"EXPORT-COMFYUI: FAIL -- {exc}", file=sys.stderr)
        return 1, None
    return 0, summary if isinstance(summary, dict) else {}


def _print_export_ok(out_dir: Path, summary: dict | None) -> None:
    summary = summary or {}
    shots = summary.get("shots") or []
    print(f"EXPORT-COMFYUI: OK -- bundle -> {out_dir}")
    print(f"  sequence: {summary.get('sequence_id')}, "
          f"shot: {len(shots)}, "
          f"tong frame: {summary.get('total_frames')}, "
          f"resolution: {summary.get('resolution')}")
    for shot in shots:
        print(f"  - {shot.get('shot_id')}: {shot.get('frame_count')} frame, "
              f"{shot.get('workflow')}")
    for warning in summary.get("warnings") or []:
        print(f"Luu y: {warning}", file=sys.stderr)


def _execute_run_pipeline(src: Path, out_dir: Path, profile=None, theme=None,
                          asset_registry=None, lip_sync: bool = False) -> int:
    """Shared compose -> audio -> preview -> export-comfyui pipeline."""
    comp = _load("scene_composer", "composer/scene_composer.py")
    resolved_profile, profile_err = _resolve_cli_profile(profile)
    if profile_err is not None:
        print(f"ERROR: {profile_err}", file=sys.stderr)
        return 2
    try:
        manifest = comp.compose_scene(src, out_dir, "both", theme=theme)
    except comp.ComposerError as exc:
        code = _compose_error_code(exc)
        print(f"COMPOSE: FAIL -- {exc}", file=sys.stderr)
        return code
    except Exception as exc:
        print(f"COMPOSE: FAIL -- {exc}", file=sys.stderr)
        return 1
    if manifest["overall_status"] != "PASS":
        print(f"COMPOSE: FAIL -- overall_status="
              f"{manifest['overall_status']}", file=sys.stderr)
        return 1
    print(f"COMPOSE: PASS -- {manifest['shot_count']} shots, "
          f"{manifest['total_frames']} frames, "
          f"{manifest['total_duration_sec']}s -> {out_dir}")
    state_path = out_dir / "sequence-state.json"
    if state_path.is_file():
        ae = _load("audio_engine", "pipeline/audio_engine.py")
        try:
            au_manifest = ae.synthesize_sequence_audio(state_path, out_dir)
            print(f"AUDIO: PASS -- {au_manifest['cue_count']} cues, "
                  f"{au_manifest['total_duration_sec']}s -> {au_manifest['master_wav_path']}")
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            print(f"ERROR: khong sinh duoc audio: {exc}", file=sys.stderr)
            return 1
        try:
            srt_mod = _load("srt_generator", "pipeline/srt_generator.py")
            srt_res = srt_mod.generate_srt(state_path, out_dir)
            if srt_res["cue_count"] > 0:
                print(f"SUBTITLES: PASS -- {srt_res['cue_count']} cue(s) -> {srt_res['srt_path']}")
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            print(f"CANH BAO: khong sinh duoc phu de SRT: {exc}", file=sys.stderr)
    manifest_path = out_dir / "sequence-manifest.json"
    html_path = out_dir / "sequence-preview.html"
    gen = _load("html_preview_generator",
                "generation-adapter/html_preview_generator.py")
    try:
        gen.write_preview(manifest_path, html_path,
                          manifest_display=str(manifest_path))
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR: khong tao duoc preview: {exc}", file=sys.stderr)
        return 1
    print(f"PREVIEW: {html_path}")
    print("Mo file HTML bang trinh duyet de duyet chuoi shot.")
    if lip_sync:
        rend = _load("ffmpeg_local_renderer", "pipeline/ffmpeg_local_renderer.py")
        am_path = out_dir / "audio-manifest.json"
        try:
            rep = rend.render(
                manifest_path,
                out_dir / "video",
                skip_approval=True,
                audio_manifest=am_path if am_path.is_file() else None,
                lip_sync=True,
            )
            synced = (rep.get("lip_sync") or {}).get("synced_shots") or []
            print(f"LIP-SYNC: OK -- synced {len(synced)} shot(s) -> {out_dir / 'video'}")
        except Exception as exc:
            print(f"LIP-SYNC: FAIL -- {exc}", file=sys.stderr)
            return 1
    bundle_dir = out_dir / "comfyui-bundle"
    code, summary = _export_comfyui(manifest_path, bundle_dir,
                                    overwrite=True,
                                    profile=resolved_profile,
                                    asset_registry=asset_registry,
                                    sequence_state=state_path if state_path.is_file() else None)
    if code != 0:
        return code
    _print_export_ok(bundle_dir, summary)
    if state_path.is_file():
        try:
            nle = _load("nle_exporter", "pipeline/nle_exporter.py")
            nle_out = out_dir / "nle-export"
            nle_res = nle.export_nle_xml(state_path, nle_out)
            print(f"EXPORT-NLE: OK -- {nle_res['video_clips']} video, "
                  f"{nle_res['audio_clips']} audio -> {nle_res['xml_path']}")
        except Exception as exc:  # noqa: BLE001 -- non-fatal in run
            print(f"CANH BAO: khong xuat duoc NLE XML: {exc}", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None, runner=None, which=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_usage(sys.stderr)
        return 2

    if args.command == "validate":
        mod = _load("validate_blueprint", "motion-blueprint/validation/validate_blueprint.py")
        argv2 = [*args.blueprints]
        if args.schema_dir:
            argv2 += ["--schema-dir", args.schema_dir]
        return mod.main(argv2)

    if args.command == "audit":
        mod = _load("physics_auditor", "motion-blueprint/validation/physics_auditor.py")
        if args.next is None:
            argv2 = [*args.blueprints]
            if args.json:
                argv2.append("--json")
            return mod.main(argv2)
        if len(args.blueprints) != 1:
            parser.error("audit --next chi nhan dung 1 blueprint nguon")
        try:
            with open(args.blueprints[0], "r", encoding="utf-8") as fh:
                src = json.load(fh)
            with open(args.next, "r", encoding="utf-8") as fh:
                tgt = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        try:
            res = mod.audit_transition(src, tgt)
        except (ValueError, KeyError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        try:
            mod._print_human(res)
        except KeyError:
            # _print_human chi biet dict shot / sequence (can khoa
            # "shot_id"); dict transition khong co khoa do, nen in theo
            # dung dinh dang HANDOFF cua nhanh sequence trong _print_human.
            status = "PASS" if res["passed"] else "FAIL"
            print(f"HANDOFF {res['source_shot_id']} -> {res['target_shot_id']}: {status} "
                  f"({res['errors']} errors, {res['warnings']} warnings; "
                  f"delta_v={res['delta_v_mps']} m/s, "
                  f"position_delta={res['position_delta_m']} m)")
            for v in res["violations"]:
                print(f"  {v['severity'].upper()} [{v['rule']}] {v['message']}")
        return 0 if res["passed"] else 1

    if args.command == "handoff":
        mod = _load("handoff_transformer", "continuity-engine/handoff_transformer.py")
        if args.target_id is None:
            parser.error("--target-id is required (alias: --next-shot-id)")
        try:
            blueprint = mod.load_json(args.blueprint)
            handoff = mod.extract_and_handoff(
                blueprint, args.target_id, args.continuity_type, args.gap_sec
            )
            mod.save_json(handoff, args.output)
            print(f"Wrote handoff: {args.output} ({handoff['handoff_id']})")
            if args.bootstrap:
                skeleton = mod.bootstrap_next_blueprint(
                    handoff, args.duration, args.fps
                )
                mod.save_json(skeleton, args.bootstrap)
                print(f"Wrote bootstrap blueprint: {args.bootstrap}")
        except (mod.HandoffError, OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        return 0

    if args.command == "compile":
        comp = _load("blueprint_compiler", "generation-adapter/blueprint_compiler.py")
        drv = _load("video_model_driver", "generation-adapter/drivers/video_model_driver.py")
        src = Path(args.blueprint)
        if not src.is_file():
            print(f"ERROR: blueprint not found: {src}", file=sys.stderr)
            return 2
        try:
            with open(src, "r", encoding="utf-8") as fh:
                blueprint = json.load(fh)
            shot_id = blueprint["metadata"]["shot_id"]
        except (OSError, json.JSONDecodeError, KeyError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        out_dir = Path(args.output_dir) if args.output_dir else Path.cwd()
        tag = _shot_tag(shot_id, 0)
        payload_path = out_dir / f"shot-{tag}.render-payload.json"
        try:
            comp.compile_blueprint_file(src, payload_path, theme=args.theme)
        except (ValueError, OSError, json.JSONDecodeError, KeyError, RuntimeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        models = ["kling", "wan"] if args.model == "both" else [args.model]
        for model in models:
            code = drv.main([str(payload_path), f"--{model}",
                             str(out_dir / f"shot-{tag}.{model}-request.json")])
            if code != 0:
                return code
        return 0

    if args.command == "sequence":
        orch = _load("orchestrate_sequence", "pipeline/orchestrate_sequence.py")
        paths = [Path(p) for p in args.blueprints]
        for p in paths:
            if not p.is_file():
                print(f"ERROR: blueprint not found: {p}", file=sys.stderr)
                return 2
        model = "both" if set(args.models) == {"kling", "wan"} else args.models[0]
        try:
            manifest = orch.orchestrate(paths, model=model, output_dir=args.output_dir,
                                        manifest_name=args.manifest_name)
        except orch.OrchestrationError as exc:
            print(f"SEQUENCE: FAIL -- {exc}", file=sys.stderr)
            return 1
        print(f"SEQUENCE: PASS -- {manifest['shot_count']} shots, "
              f"{manifest['total_frames']} frames")
        return 0

    if args.command == "compose":
        comp = _load("scene_composer", "composer/scene_composer.py")
        src = Path(args.script)
        if not src.is_file():
            print(f"ERROR: script not found: {src}", file=sys.stderr)
            return 2
        try:
            with open(src, "r", encoding="utf-8") as fh:
                script_data = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        scene_id = (script_data.get("scene_id")
                    if isinstance(script_data, dict) else None)
        if not isinstance(scene_id, str) or not _SCENE_ID_RE.match(scene_id):
            print(f"ERROR: scene_id khong hop le (can SCENE_<nnn>): "
                  f"{scene_id!r}", file=sys.stderr)
            return 2
        out_dir = (Path(args.output_dir) if args.output_dir
                   else _default_compose_output_dir(script_data))
        model = ("both" if set(args.models) == {"kling", "wan"}
                 else args.models[0])
        try:
            manifest = comp.compose_scene(src, out_dir, model, theme=args.theme)
        except comp.ComposerError as exc:
            code = _compose_error_code(exc)
            print(f"COMPOSE: FAIL -- {exc}", file=sys.stderr)
            return code
        except Exception as exc:
            # OrchestrationError (validate/audit/handoff FAIL, manifest
            # van duoc ghi) + loi khac tu compose: deu la loi nghiep vu.
            print(f"COMPOSE: FAIL -- {exc}", file=sys.stderr)
            return 1
        print(f"COMPOSE: PASS -- {manifest["shot_count"]} shots, "
              f"{manifest["total_frames"]} frames, "
              f"{manifest["total_duration_sec"]}s -> {out_dir}")
        return 0 if manifest["overall_status"] == "PASS" else 1

    if args.command == "export-comfyui":
        manifest = Path(args.manifest)
        if not manifest.is_file():
            print(f"ERROR: manifest not found: {manifest}", file=sys.stderr)
            return 2
        try:
            with open(manifest, "r", encoding="utf-8") as fh:
                json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        out_dir = (Path(args.output_dir) if args.output_dir
                   else _default_export_output_dir(manifest))
        code, summary = _export_comfyui(manifest, out_dir,
                                        overwrite=args.overwrite,
                                        profile=args.profile,
                                        asset_registry=args.asset_registry,
                                        sequence_state=args.sequence_state)
        if code != 0:
            return code
        _print_export_ok(out_dir, summary)
        return 0

    if args.command == "run":
        src = Path(args.script)
        if not src.is_file():
            print(f"ERROR: script not found: {src}", file=sys.stderr)
            return 2
        try:
            with open(src, "r", encoding="utf-8") as fh:
                script_data = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        scene_id = (script_data.get("scene_id")
                    if isinstance(script_data, dict) else None)
        if not isinstance(scene_id, str) or not _SCENE_ID_RE.match(scene_id):
            print(f"ERROR: scene_id khong hop le (can SCENE_<nnn>): "
                  f"{scene_id!r}", file=sys.stderr)
            return 2
        out_dir = (Path(args.output_dir) if args.output_dir
                   else _default_run_output_dir(script_data))
        if args.clear_checkpoint:
            cp_mod = _load("render_checkpoint", "pipeline/render_checkpoint.py")
            for cp_dir in (out_dir, out_dir / "video"):
                cp_mod.CheckpointManager(cp_dir / cp_mod.DEFAULT_CHECKPOINT_NAME).clear()
        code = _execute_run_pipeline(src, out_dir, profile=args.profile,
                                     theme=args.theme,
                                     asset_registry=args.asset_registry,
                                     lip_sync=args.lip_sync)
        if code != 0:
            return code
        manifest_path = out_dir / "sequence-manifest.json"
        bundle_dir = out_dir / "comfyui-bundle"
        print("Buoc tiep theo (chua chay): mo ComfyUI, import bundle trong "
              f"{bundle_dir} roi chay workflow tung shot; hoac render cuc bo "
              f"bang 'python3 cli.py render-ffmpeg {manifest_path} "
              "--bo-qua-duyet'.")
        return 0

    if args.command == "generate":
        if not _SCENE_ID_RE.match(args.scene_id):
            print(f"ERROR: scene_id khong hop le (can SCENE_<nnn>): {args.scene_id!r}", file=sys.stderr)
            return 2
        sg = _load("script_generator", "prompt-library/script_generator.py")
        out_dir = (Path(args.output_dir) if args.output_dir
                   else REPO / "composer" / "output" / args.scene_id)
        script_path = out_dir / "scene-script.json"
        try:
            script = sg.generate_script_from_prompt(
                args.prompt, script_path, scene_id=args.scene_id,
                use_llm=not getattr(args, "no_llm", False),
            )
        except (ValueError, FileNotFoundError, OSError) as exc:
            print(f"GENERATE: ERROR -- {exc}", file=sys.stderr)
            return 2
        print(
            f"GENERATE: PASS -- theme={script['theme']}, mode={script.get('parser_mode', 'rule_based')}, "
            f"{len(script['shots'])} shots -> {script_path}"
        )
        if not args.auto_run:
            return 0
        code = _execute_run_pipeline(script_path, out_dir)
        if code != 0:
            return code
        rend = _load("ffmpeg_local_renderer", "pipeline/ffmpeg_local_renderer.py")
        manifest_path = out_dir / "sequence-manifest.json"
        video_dir = out_dir / "video"
        try:
            report = rend.render(
                manifest_path, video_dir,
                script_only=False, skip_approval=True,
                runner=runner or subprocess.run,
                which=which or shutil.which,
            )
        except rend.RenderError as exc:
            print(f"MUX: FAIL -- {exc}", file=sys.stderr)
            return 4
        print(f"MUX: PASS -- {report['message']}")
        return 0

    if args.command == "prompt-pack":
        pm = _load("pack_manager", "prompt-library/pack_manager.py")
        subcmd = getattr(args, "prompt_pack_command", None)
        if subcmd is None:
            parser.error("prompt-pack requires a subcommand: list | show | init-script")
        if subcmd == "list":
            packs = pm.list_packs()
            for p in packs:
                s = p["recommended_sampler"]
                cl = p["camera_and_lighting"]
                print(
                    f"{p['theme']} ({p['pack_id']}): {p['display_name']} — "
                    f"{cl['lens']}, {cl['aperture']} | "
                    f"sampler: steps={s['steps']}, cfg={s['cfg']}, "
                    f"denoise={s['denoise']}, cn={s['controlnet_strength']}"
                )
                print(f"  {p['description']}")
            return 0
        if subcmd == "show":
            try:
                pack = pm.load_pack(args.theme)
            except (FileNotFoundError, ValueError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 2
            print(json.dumps(pack, indent=2, ensure_ascii=False))
            return 0
        if subcmd == "init-script":
            try:
                script = pm.generate_starter_script(args.theme, output_path=args.output)
            except (FileNotFoundError, ValueError, OSError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 2
            print(f"Wrote starter script ({script['theme']} / {script['scene_id']}): {args.output}")
            return 0

    if args.command == "export-nle":
        state_path = Path(args.state)
        if not state_path.is_file():
            print(f"ERROR: state not found: {state_path}", file=sys.stderr)
            return 2
        out_dir = (
            Path(args.output_dir)
            if args.output_dir
            else state_path.parent / "nle-export"
        )
        nle = _load("nle_exporter", "pipeline/nle_exporter.py")
        try:
            res = nle.export_nle_xml(
                state_path, out_dir, video_dir=args.video_dir
            )
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        print(
            f"EXPORT-NLE: OK -- {res['video_clips']} video, "
            f"{res['audio_clips']} audio -> {res['xml_path']}"
        )
        return 0

    if args.command == "export-srt":
        state_path = Path(args.state)
        if not state_path.is_file():
            print(f"ERROR: state not found: {state_path}", file=sys.stderr)
            return 2
        out_dir = Path(args.output_dir) if args.output_dir else state_path.parent
        srt_mod = _load("srt_generator", "pipeline/srt_generator.py")
        try:
            res = srt_mod.generate_srt(state_path, out_dir)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        print(f"EXPORT-SRT: OK -- {res['cue_count']} cue(s) -> {res['srt_path']}")
        return 0

    if args.command == "export-social":
        state_path = Path(args.state)
        if not state_path.is_file():
            print(f"ERROR: state not found: {state_path}", file=sys.stderr)
            return 2
        out_dir = Path(args.output_dir) if args.output_dir else state_path.parent / "social"
        se = _load("social_exporter", "pipeline/social_exporter.py")
        try:
            rep = se.export_social_video(
                state_path,
                out_dir,
                target_aspect=args.aspect_format,
                script_only=args.script_only,
                skip_approval=args.bo_qua_duyet,
                lip_sync=args.lip_sync,
            )
        except (FileNotFoundError, ValueError, KeyError, json.JSONDecodeError) as exc:
            print(f"EXPORT-SOCIAL: ERROR -- {exc}", file=sys.stderr)
            return 2
        except Exception as exc:
            print(f"EXPORT-SOCIAL: FAIL -- {exc}", file=sys.stderr)
            return 1
        print(
            f"EXPORT-SOCIAL: OK -- format={rep['format']} "
            f"crop={rep['crop_resolution'][0]}x{rep['crop_resolution'][1]} "
            f"-> {out_dir}"
        )
        return 0

    if args.command == "patch":
        sm = _load("state_manager", "pipeline/state_manager.py")
        pe = _load("patch_engine", "pipeline/patch_engine.py")
        gen = _load("html_preview_generator", "generation-adapter/html_preview_generator.py")
        state_path = Path(args.state)
        ops_path = Path(args.ops)
        if not state_path.is_file():
            print(f"ERROR: state not found: {state_path}", file=sys.stderr)
            return 2
        if not ops_path.is_file():
            print(f"ERROR: ops file not found: {ops_path}", file=sys.stderr)
            return 2
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            raw_ops = json.loads(ops_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        ops = raw_ops["ops"] if isinstance(raw_ops, dict) and "ops" in raw_ops else raw_ops
        if not isinstance(ops, list):
            print("ERROR: ops JSON must be a list or {\"ops\": [...]}", file=sys.stderr)
            return 2
        try:
            new_state, report = pe.apply_patches_with_safety_loop(
                state, ops, strict=args.strict
            )
        except (pe.PatchError, ValueError) as exc:
            print(f"PATCH: ERROR -- {exc}", file=sys.stderr)
            return 2
        if report["rolled_back"]:
            print(
                f"PATCH: ROLLED BACK (--strict) -- {report['audit_errors']} physics error(s); "
                f"state_hash={report['state_hash']}",
                file=sys.stderr,
            )
            return 1
        out_dir = state_path.parent
        sm.sync_state_to_disk(new_state, out_dir)
        manifest_path = out_dir / "sequence-manifest.json"
        html_path = out_dir / "sequence-preview.html"
        if manifest_path.is_file():
            gen.write_preview(manifest_path, html_path, manifest_display=str(manifest_path))
        print(
            f"PATCH: PASS -- {report['ops_applied']} op(s), "
            f"total_frames={new_state['total_frames']}, "
            f"total_duration_sec={new_state['total_duration_sec']}s, "
            f"audit={report['audit_status']} ({report['audit_errors']} errors, {report['audit_warnings']} warnings)"
        )
        print(f"  synced_handoffs: {report['synced_handoffs']}")
        print(f"  synced_audio_cues: {report['synced_audio_cues']}")
        print(f"  state_hash: {report['state_hash']}")
        if html_path.is_file():
            print(f"  preview: {html_path}")
        return 0

    if args.command == "audio":
        ae = _load("audio_engine", "pipeline/audio_engine.py")
        state_path = Path(args.state)
        if not state_path.is_file():
            print(f"ERROR: state not found: {state_path}", file=sys.stderr)
            return 2
        out_dir = Path(args.output_dir) if args.output_dir else state_path.parent
        try:
            manifest = ae.synthesize_sequence_audio(state_path, out_dir)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            print(f"AUDIO: FAIL -- {exc}", file=sys.stderr)
            return 1
        print(
            f"AUDIO: PASS -- {manifest['cue_count']} cues, "
            f"duration={manifest['total_duration_sec']}s -> {manifest['master_wav_path']}"
        )
        return 0

    if args.command == "studio":
        srv = _load("studio_server", "studio/server.py")
        state_path = Path(args.state)
        if not state_path.is_file():
            print(f"ERROR: state not found: {state_path}", file=sys.stderr)
            return 2
        return srv.serve_studio(state_path, host=args.host, port=args.port)

    if args.command == "estimate":
        ce = _load("cost_estimator", "pipeline/cost_estimator.py")
        target_path = Path(args.target)
        if not target_path.is_file():
            print(f"ERROR: file not found: {target_path}", file=sys.stderr)
            return 2
        res = ce.estimate_sequence_cost(
            target_path,
            engine=args.engine,
            enable_vision_qa=not args.no_vision_qa,
            enable_lipsync=args.lip_sync,
            enable_bgm=args.bgm,
            max_retries=args.max_retries,
        )
        if args.as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            bd = res["breakdown"]
            print(f"=== Cost Estimate ({res['engine'].upper()}) ===")
            print(f"Shots: {res['shot_count']} | Duration: {res['total_video_sec']}s | ETA: ~{res['estimated_eta_sec']}s")
            print(
                f"Breakdown: video=${bd['video_usd']:.4f}, "
                f"vision_qa=${bd['vision_qa_usd']:.4f}, "
                f"audio=${bd['audio_usd']:.4f}, "
                f"lipsync=${bd['lipsync_usd']:.4f}"
            )
            print(f"Estimated Total: ${res['estimated_min_usd']:.2f} – ${res['estimated_max_usd']:.2f}")
            if res["missing_api_keys"]:
                print(f"Missing API Keys: {', '.join(res['missing_api_keys'])}")
            else:
                print("Missing API Keys: (none)")
        return 0

    if args.command == "project":
        po = _load("project_orchestrator", "pipeline/project_orchestrator.py")
        proj_path = Path(args.project)
        if not proj_path.is_file():
            print(f"ERROR: project manifest not found: {proj_path}", file=sys.stderr)
            return 2
        fb_engine = None if args.fallback_engine == "none" else args.fallback_engine
        try:
            report = po.run_project(
                proj_path,
                output_dir=Path(args.output_dir),
                engine=args.engine,
                fallback_engine=fb_engine,
                max_budget_usd=args.max_budget_usd,
                resume=args.resume,
                dry_run=(args.engine == "dry_run"),
            )
        except po.ProjectOrchestrationError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        out_root = Path(args.output_dir)
        print(f"=== Project: {report['project_name']} ({report['project_id']}) ===")
        print(f"Status: {report['overall_status']} | Scenes: {report['completed_scenes']}/{report['total_scenes']} | Duration: {report['total_duration_sec']}s")
        for s in report["scenes"]:
            resumed_tag = " [RESUMED]" if s.get("resumed_from_checkpoint") else ""
            print(f"  - {s['scene_id']} (order {s['order']}): {s['status']} | {s['duration_sec']}s | ${s['spent_usd']:.4f}{resumed_tag}")
        if report["project_budget_usd"] is not None:
            print(f"Budget: ${report['total_spent_usd']:.4f} / ${report['project_budget_usd']:.4f} (remaining: ${report['remaining_budget_usd']:.4f})")
        else:
            print(f"Spent: ${report['total_spent_usd']:.4f}")
        print(f"Report: {out_root / 'project-report.json'}")
        if report.get("master_srt_path"):
            print(f"Master SRT: {report['master_srt_path']}")
        if report.get("master_video_path"):
            print(f"Master Video: {report['master_video_path']}")
        return 0 if report["overall_status"] == "COMPLETED" else 1

    if args.command == "package":
        dp = _load("delivery_packager", "pipeline/delivery_packager.py")
        if args.verify:
            pkg_dir = Path(args.verify)
            if not pkg_dir.is_dir():
                print(f"ERROR: package directory not found: {pkg_dir}", file=sys.stderr)
                return 2
            try:
                res = dp.verify_delivery_package(pkg_dir)
            except dp.DeliveryPackageError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 2
            if args.as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(f"VERIFY: {res['status']} ({res['checked_count']} artifacts checked)")
                if res["missing"]:
                    print(f"  missing: {', '.join(res['missing'])}")
                if res["corrupted"]:
                    print(f"  corrupted: {', '.join(res['corrupted'])}")
            return 0 if res["status"] == "PASS" else 1

        if not args.source:
            parser.error("package requires <source-dir> or --verify <package-dir>")
        src_dir = Path(args.source)
        if not src_dir.is_dir():
            print(f"ERROR: source directory not found: {src_dir}", file=sys.stderr)
            return 2
        dest_dir = Path(args.dest) if args.dest else src_dir.resolve().parent / f"{src_dir.name}-delivery"
        try:
            manifest = dp.package_delivery(src_dir, dest_dir, create_zip=args.zip)
        except dp.DeliveryPackageError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(manifest, indent=2, ensure_ascii=False))
        else:
            print(f"PACKAGE: OK ({manifest['package_type']})")
            print(f"  artifacts: {manifest['artifact_count']} | total_bytes: {manifest['total_bytes']}")
            print(f"  manifest: {Path(manifest['dest_dir']) / 'delivery-manifest.json'}")
            if manifest.get("zip_path"):
                print(f"  zip: {manifest['zip_path']}")
        return 0

    if args.command == "render":
        ex = _load("render_executor", "pipeline/render_executor.py")
        manifest = Path(args.manifest)
        if not manifest.is_file():
            print(f"ERROR: manifest not found: {manifest}", file=sys.stderr)
            return 2
        if args.dry_run and args.live:
            parser.error("--dry-run and --live are mutually exclusive")
        model = args.model
        if model is None:
            try:
                with open(manifest, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                single = data.get("model")
                model = single if single in ("kling", "wan") else None
            except (OSError, json.JSONDecodeError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 2
        if model not in ("kling", "wan"):
            parser.error("--model must be 'kling' or 'wan' "
                         "(or the manifest must carry a single model)")
        out = Path(args.output) if args.output else manifest.parent / "render-report.json"
        if args.clear_checkpoint:
            cp_mod = _load("render_checkpoint", "pipeline/render_checkpoint.py")
            for cp_dir in {out.parent, manifest.parent / "video"}:
                cp_mod.CheckpointManager(cp_dir / cp_mod.DEFAULT_CHECKPOINT_NAME).clear()
        try:
            fb_engine = None if args.fallback_engine == "none" else args.fallback_engine
            report = ex.execute(manifest, model,
                                mode="live" if args.live else "dry-run",
                                output_path=out,
                                seconds_per_frame=args.seconds_per_frame,
                                max_budget_usd=args.max_budget_usd,
                                resume=args.resume,
                                fallback_engine=fb_engine)
        except ex.ConfigurationError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        except ex.RenderError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        for shot in report["shots"]:
            print(shot["shot_id"])
        mode = "live" if args.live else "dry-run"
        print(f"Render report ({mode}, model={model}): {out}")
        print(f"  overall_status: {report['overall_status']}")
        return 0 if report["overall_status"] == "PASS" else 1

    # Local FFmpeg: preview / approve / render-ffmpeg (giu nguyen hanh vi).
    manifest = Path(args.manifest)
    if not manifest.is_file():
        print(f"Khong tim thay manifest: {manifest}", file=sys.stderr)
        return 2

    if args.command == "preview":
        gen = _load("html_preview_generator", "generation-adapter/html_preview_generator.py")
        out = Path(args.output) if args.output else manifest.parent / "sequence-preview.html"
        gen.write_preview(manifest, out, manifest_display=args.manifest)
        print(f"Da ghi {out}")
        print("Mo file HTML bang trinh duyet, kiem tra toan bo chuoi shot, roi chay:")
        print(f"  python3 cli.py approve {args.manifest}")
        return 0

    rend = _load("ffmpeg_local_renderer", "pipeline/ffmpeg_local_renderer.py")
    if args.command == "approve":
        path = rend.approve(manifest)
        print(f"Da duyet: {path} (sha256 manifest hien tai). Manifest doi thi phai duyet lai.")
        return 0

    if args.frames_dir and not Path(args.frames_dir).is_dir():
        print(f"--frames-dir khong ton tai hoac khong phai thu muc: {args.frames_dir}", file=sys.stderr)
        return 2
    out_dir = Path(args.output_dir) if args.output_dir else manifest.parent / "video"
    try:
        report = rend.render(manifest, out_dir, script_only=args.script_only, skip_approval=args.bo_qua_duyet,
                             runner=runner or subprocess.run, which=which or shutil.which,
                             frames_dir=args.frames_dir, hud_overlay=args.hud_overlay,
                             audio_manifest=args.audio_manifest, lip_sync=args.lip_sync)
    except rend.ApprovalError as exc:
        print(str(exc), file=sys.stderr)
        return 3
    except rend.RenderError as exc:
        print(f"Loi render: {exc}", file=sys.stderr)
        return 4
    print(report["message"])
    print(f"Script: {report['script']}")
    for w in report["warnings"]:
        print(f"Luu y: {w}", file=sys.stderr)
    if report["status"] == "rendered":
        print(f"Ghep: {report['concat']['mode']}" + ("".join(f"\n  - {r}" for r in report["concat"]["reasons"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
