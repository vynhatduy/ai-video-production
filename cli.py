#!/usr/bin/env python3
"""Local video pipeline CLI: preview -> approve -> render (FFmpeg, no cloud).

    python3 cli.py preview <sequence-manifest.json> -o pipeline/output/sequence-preview.html
    python3 cli.py approve <sequence-manifest.json>
    python3 cli.py render-ffmpeg <sequence-manifest.json> --output-dir pipeline/output/video \\
        [--script-only] [--bo-qua-duyet]

Preview-Before-Render: ``render-ffmpeg`` only runs when ``preview-approved.json``
(created by ``approve`` after the user looked at the HTML) matches the sha256 of
the CURRENT manifest. Cloud adapters (Wan/Kling...) stay in the repo but are not
called here.

Exit codes: 0 ok, 2 usage / missing file, 3 not approved, 4 render error.
Modules are loaded by file path (hyphenated directories are not importable).
"""

from __future__ import annotations

import argparse
import importlib.util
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cli.py", description="Preview / approve / render sequence (FFmpeg local)")
    sub = parser.add_subparsers(dest="command")
    p = sub.add_parser("preview", help="sinh sequence-preview.html tu sequence-manifest.json")
    p.add_argument("manifest")
    p.add_argument("-o", "--output", default=None, help="mac dinh: <thu muc manifest>/sequence-preview.html")
    a = sub.add_parser("approve", help="ghi preview-approved.json (sha256 cua manifest) sau khi xem HTML")
    a.add_argument("manifest")
    r = sub.add_parser("render-ffmpeg", help="render cuc bo bang FFmpeg (can duyet truoc)")
    r.add_argument("manifest")
    r.add_argument("--output-dir", default=None, help="mac dinh: <thu muc manifest>/video")
    r.add_argument("--script-only", action="store_true", help="chi xuat frame + script, khong chay ffmpeg")
    r.add_argument("--bo-qua-duyet", action="store_true", help="bo qua chot duyet (in canh bao)")
    return parser


def main(argv: list[str] | None = None, runner=None, which=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_usage(sys.stderr)
        return 2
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

    out_dir = Path(args.output_dir) if args.output_dir else manifest.parent / "video"
    try:
        report = rend.render(manifest, out_dir, script_only=args.script_only, skip_approval=args.bo_qua_duyet,
                             runner=runner or subprocess.run, which=which or shutil.which)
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
