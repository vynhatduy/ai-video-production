#!/usr/bin/env python3
"""Trinh quan ly moi truong & cai dat — v1.7.0.

Chi dung thu vien chuan Python (sys, os, shutil, subprocess, json,
pathlib, platform, re, datetime) de chay duoc ngay tren may moi
chua cai goi ngoai.

Che do:
  --scan      quet toan bo trang thai (mac dinh; chay lai moi lan
              script chay, du o che do nao)
  --install   chon profile GPU/CPU, hoi y/n tung goi roi moi cai,
              ghi .install-manifest.json
  --uninstall doc manifest + quet thuc te, hoi xac nhan, go sach
              roi quet lai
  --force-cpu / --force-gpu  ghi de profile phan cung

Exit code: 0 ok, 1 loi nghiep vu, 2 sai cach dung / thieu file.
"""
import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

MANIFEST_NAME = ".install-manifest.json"
VENV_DIR = ".venv"

CORE_PACKAGES = [
    "jsonschema",
    "Pillow",
    "numpy",
    "requests",
    "torch",
    "torchvision",
    "torchaudio",
]

TORCH_FAMILY = ("torch", "torchvision", "torchaudio")

GPU_INDEX_URL = "https://download.pytorch.org/whl/cu121"
CPU_INDEX_URL = "https://download.pytorch.org/whl/cpu"

PACKAGE_SPECS = {
    "jsonschema": "jsonschema>=4.20",
    "Pillow": "Pillow>=10.0",
    "numpy": "numpy",
    "requests": "requests",
    "torch": "torch",
    "torchvision": "torchvision",
    "torchaudio": "torchaudio",
}

SYSTEM_TOOLS = [
    ("python3", ["--version"]),
    ("pip", ["--version"]),
    ("git", ["--version"]),
    ("ffmpeg", ["-version"]),
    ("ffprobe", ["-version"]),
]


def _run(cmd, **kwargs):
    """Runner mac dinh: subprocess.run, tra CompletedProcess.

    Lennh khong ton tai (vd nvidia-smi tren may khong co GPU) se
    tra returncode=1 thay vi nem FileNotFoundError.
    """
    try:
        return subprocess.run(cmd, capture_output=True, text=True,
                              **kwargs)
    except FileNotFoundError as exc:
        return subprocess.CompletedProcess(cmd, 1, "", str(exc))


def _venv_python(project_root):
    """Tra duong dan python cua .venv neu ton tai that, nguoc lai None."""
    candidate = Path(project_root) / VENV_DIR / "bin" / "python"
    return str(candidate) if candidate.is_file() else None


def detect_hardware(run_cmd=_run, system=None, machine=None):
    """Phat hien phan cung: nvidia > amd > mps > cpu.

    Tra dict {"kind": "nvidia"|"amd"|"mps"|"cpu",
              "cuda_version": str|None, "detail": str}.
    """
    system = system if system is not None else platform.system()
    machine = machine if machine is not None else platform.machine()

    result = run_cmd(["nvidia-smi"])
    if result.returncode == 0 and "NVIDIA-SMI" in (result.stdout or ""):
        match = re.search(r"CUDA Version:\s*([0-9.]+)", result.stdout)
        return {
            "kind": "nvidia",
            "cuda_version": match.group(1) if match else None,
            "detail": (result.stdout or "").strip().splitlines()[0]
            if result.stdout else "nvidia-smi",
        }

    result = run_cmd(["rocm-smi", "--showdriverversion"])
    if result.returncode == 0:
        return {
            "kind": "amd",
            "cuda_version": None,
            "detail": (result.stdout or "").strip().splitlines()[0]
            if result.stdout else "rocm-smi",
        }

    if system == "Darwin" and machine == "arm64":
        return {"kind": "mps", "cuda_version": None,
                "detail": "Apple Silicon (MPS)"}

    return {"kind": "cpu", "cuda_version": None,
            "detail": "Khong phat hien GPU, dung CPU"}


def probe_tool(name, version_args, run_cmd=_run):
    """Kiem tra 1 cong cu he thong, tra {"name","available","version"}."""
    result = run_cmd([name] + list(version_args))
    if result.returncode == 0:
        first = (result.stdout or "").strip().splitlines()
        return {"name": name, "available": True,
                "version": first[0] if first else ""}
    return {"name": name, "available": False, "version": None}


def scan_packages(python_exe, hardware_kind="cpu", run_cmd=_run):
    """Quet cac goi Python trong moi truong dich.

    Trang thai moi goi: "installed" | "missing" | "wrong_variant"
    (torch ban CPU tren may co GPU NVIDIA).
    """
    result = run_cmd([python_exe, "-m", "pip", "list", "--format=json"])
    installed = {}
    if result.returncode == 0:
        try:
            for item in json.loads(result.stdout or "[]"):
                installed[item["name"].lower()] = item["version"]
        except (ValueError, KeyError, TypeError):
            installed = {}

    torch_cuda = None
    if "torch" in installed and hardware_kind == "nvidia":
        probe = run_cmd([python_exe, "-c",
                         "import torch; print(torch.version.cuda)"])
        if probe.returncode == 0:
            torch_cuda = (probe.stdout or "").strip()

    packages = []
    for name in CORE_PACKAGES:
        version = installed.get(name.lower())
        if version is None:
            status = "missing"
        elif (name == "torch" and hardware_kind == "nvidia"
                and torch_cuda in (None, "None", "")):
            status = "wrong_variant"
        else:
            status = "installed"
        packages.append({"name": name, "status": status,
                         "version": version})
    return packages


def select_profile(hardware, force=None):
    """Chon profile cai dat theo phan cung (force ghi de).

    Tra {"variant": "gpu"|"cpu", "torch_index_url": str,
         "packages": [{"name","spec","variant"}]}.
    """
    kind = hardware.get("kind", "cpu")
    variant = force or ("gpu" if kind == "nvidia" else "cpu")
    torch_index_url = GPU_INDEX_URL if variant == "gpu" else CPU_INDEX_URL
    packages = []
    for name in CORE_PACKAGES:
        packages.append({
            "name": name,
            "spec": PACKAGE_SPECS[name],
            "variant": variant if name in TORCH_FAMILY else "any",
        })
    return {"variant": variant, "torch_index_url": torch_index_url,
            "packages": packages}


def build_install_plan(profile, scanned):
    """Gop profile voi ket qua quet -> ke hoach cai dat."""
    scanned_by_name = {p["name"]: p for p in scanned}
    plan = []
    for pkg in profile["packages"]:
        found = scanned_by_name.get(pkg["name"], {})
        plan.append({
            "name": pkg["name"],
            "spec": pkg["spec"],
            "variant": pkg["variant"],
            "status": found.get("status", "missing"),
            "version": found.get("version"),
        })
    return plan


def ensure_venv(project_root, python_exe, input_fn=input, run_cmd=_run):
    """Dam bao co .venv; hoi xac nhan truoc khi tao moi.

    Tra duong dan python se dung de cai goi.
    """
    root = Path(project_root)
    existing = _venv_python(root)
    if existing:
        return existing
    venv_path = root / VENV_DIR
    answer = input_fn(
        f"Tao moi truong ao .venv tai {venv_path}? [y/N]: ")
    if str(answer).strip().lower() == "y":
        run_cmd([python_exe, "-m", "venv", str(venv_path)])
        return str(venv_path / "bin" / "python")
    return python_exe


def _pip_install_cmd(python_exe, pkg, torch_index_url=None):
    cmd = [python_exe, "-m", "pip", "install", pkg["spec"]]
    if pkg["name"] in TORCH_FAMILY and torch_index_url:
        cmd += ["--index-url", torch_index_url]
    return cmd


def install_packages(plan, python_exe, manifest_path,
                     input_fn=input, run_cmd=_run,
                     torch_index_url=None, venv_created_by_script=False):
    """Cai tung goi trong plan, hoi y/n rieng tung goi.

    Goí da cai san: ghi "pre_existing", khong hoi, khong cai lai.
    Goí thieu/sai variant: hoi "Cai dat goi <ten> (<variant>)? [y/N]: ".
    Ghi manifest sau khi xong (gop voi manifest cu neu co).
    Tra danh sach entries da ghi.
    """
    manifest_path = Path(manifest_path)
    manifest = {"created_by_script": True,
                "venv_created_by_script": venv_created_by_script,
                "packages": []}
    if manifest_path.is_file():
        try:
            old = json.loads(manifest_path.read_text())
            if isinstance(old, dict):
                manifest.update(old)
                manifest["packages"] = old.get("packages", [])
        except (ValueError, OSError):
            pass
    manifest["venv_created_by_script"] = bool(
        manifest.get("venv_created_by_script", False)
        or venv_created_by_script)
    manifest["installed_at"] = datetime.datetime.now().isoformat()

    entries = []
    for pkg in plan:
        name = pkg["name"]
        if pkg.get("status") == "installed":
            entries.append({"name": name, "spec": pkg["spec"],
                            "variant": pkg.get("variant", "any"),
                            "status": "pre_existing",
                            "version": pkg.get("version")})
            continue
        source = "PyPI mac dinh"
        if pkg["name"] in TORCH_FAMILY and torch_index_url:
            source = torch_index_url
        print(f"Goi: {name} ({pkg.get('variant', 'any')}) "
              f"— spec: {pkg['spec']} — nguon: {source} "
              f"— trang thai hien tai: {pkg.get('status', 'missing')}")
        answer = input_fn(
            f"Cai dat goi {name} ({pkg.get('variant', 'any')})? [y/N]: ")
        if str(answer).strip().lower() == "y":
            run_cmd(_pip_install_cmd(python_exe, pkg, torch_index_url))
            entries.append({"name": name, "spec": pkg["spec"],
                            "variant": pkg.get("variant", "any"),
                            "status": "installed",
                            "version": pkg.get("version")})
        else:
            entries.append({"name": name, "spec": pkg["spec"],
                            "variant": pkg.get("variant", "any"),
                            "status": "skipped",
                            "version": None})

    manifest["packages"] = entries
    manifest_path.write_text(json.dumps(manifest, indent=2,
                                        ensure_ascii=False))
    return entries


def scan(project_root, run_cmd=_run, out=None):
    """Quet toan bo trang thai, in bao cao, tra report dict."""
    out = out if out is not None else sys.stdout
    root = Path(project_root)
    hardware = detect_hardware(run_cmd=run_cmd)
    tools = {}
    for name, args in SYSTEM_TOOLS:
        tools[name] = probe_tool(name, args, run_cmd=run_cmd)
    python_exe = _venv_python(root) or "python3"
    packages = scan_packages(python_exe, hardware["kind"],
                             run_cmd=run_cmd)
    local = {
        "venv_exists": (root / VENV_DIR).exists(),
        "manifest_exists": (root / MANIFEST_NAME).exists(),
        "venv_path": str(root / VENV_DIR),
        "manifest_path": str(root / MANIFEST_NAME),
    }
    report = {"hardware": hardware, "tools": tools,
              "packages": packages, "local": local,
              "python_exe": python_exe}

    print("=== SCAN ===", file=out)
    print(f"Phan cung: {hardware['kind']}"
          + (f" (CUDA {hardware['cuda_version']})"
             if hardware.get("cuda_version") else "")
          + f" — {hardware['detail']}", file=out)
    print(f"Python dung de quet goi: {python_exe}", file=out)
    for name, tool in tools.items():
        state = f"[OK - {tool['version']}]" if tool["available"] \
            else "[MISSING]"
        print(f"  {name}: {state}", file=out)
    for pkg in packages:
        if pkg["status"] == "installed":
            state = f"[INSTALLED - {pkg['version']}]"
        elif pkg["status"] == "wrong_variant":
            state = ("[WRONG_VARIANT - dang cai ban CPU "
                     "tren may co GPU]")
        else:
            state = "[MISSING]"
        print(f"  {pkg['name']}: {state}", file=out)
    print(f"  .venv: {'co' if local['venv_exists'] else 'khong co'} "
          f"({local['venv_path']})", file=out)
    print(f"  {MANIFEST_NAME}: "
          f"{'co' if local['manifest_exists'] else 'khong co'}",
          file=out)
    return report


def do_uninstall(project_root, input_fn=input, run_cmd=_run, out=None):
    """Go cai dat theo manifest. Tra exit code."""
    out = out if out is not None else sys.stdout
    root = Path(project_root)
    manifest_path = root / MANIFEST_NAME
    if not manifest_path.is_file():
        print(f"Khong tim thay {MANIFEST_NAME} — "
              "khong co gi de go.", file=out)
        return 1
    try:
        manifest = json.loads(manifest_path.read_text())
    except (ValueError, OSError) as exc:
        print(f"Khong doc duoc {MANIFEST_NAME}: {exc}", file=out)
        return 1

    installed = [p for p in manifest.get("packages", [])
                 if p.get("status") == "installed"]
    venv_created = bool(manifest.get("venv_created_by_script", False))
    venv_path = root / VENV_DIR

    print("Se go cac muc sau:", file=out)
    for pkg in installed:
        print(f"  - goi Python: {pkg['name']}", file=out)
    if venv_created and venv_path.exists():
        print(f"  - moi truong ao: {venv_path}", file=out)
    print(f"  - manifest: {manifest_path}", file=out)
    if not installed and not (venv_created and venv_path.exists()):
        print("  (khong co goi nao do script cai)", file=out)

    answer = input_fn("Xoa tat ca cac muc tren? [y/N]: ")
    if str(answer).strip().lower() != "y":
        print("Da huy go cai dat.", file=out)
        return 0

    python_exe = _venv_python(root) or "python3"
    for pkg in installed:
        run_cmd([python_exe, "-m", "pip", "uninstall", "-y",
                 pkg["name"]])
        print(f"Da go goi {pkg['name']}.", file=out)
    if venv_created and venv_path.exists():
        shutil.rmtree(venv_path)
        print(f"Da xoa {venv_path}.", file=out)
    manifest_path.unlink()
    print(f"Da xoa {manifest_path}.", file=out)

    print("Quet lai sau khi go:", file=out)
    scan(root, run_cmd=run_cmd, out=out)
    return 0


def _usage(out):
    print("Dung: python3 scripts/setup_env.py "
          "[--scan|--install|--uninstall] "
          "[--force-cpu|--force-gpu]", file=out)


def main(argv=None, project_root=None, run_cmd=_run,
         input_fn=input, out=None):
    """Entry point. Tra exit code (0 ok, 1 loi, 2 sai cach dung)."""
    out = out if out is not None else sys.stdout
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(project_root) if project_root is not None \
        else Path(__file__).resolve().parents[1]

    mode = "scan"
    force = None
    for arg in argv:
        if arg == "--scan":
            mode = "scan"
        elif arg == "--install":
            mode = "install"
        elif arg == "--uninstall":
            mode = "uninstall"
        elif arg == "--force-cpu":
            force = "cpu"
        elif arg == "--force-gpu":
            force = "gpu"
        else:
            print(f"Tham so khong ro: {arg}", file=out)
            _usage(out)
            return 2

    # Moi lan chay deu quet lai toan bo tu dau.
    report = scan(root, run_cmd=run_cmd, out=out)
    if mode == "scan":
        return 0

    if mode == "install":
        profile = select_profile(report["hardware"], force=force)
        print(f"Profile cai dat: {profile['variant']} "
              f"(torch index: {profile['torch_index_url']})", file=out)
        venv_existed_before = (root / VENV_DIR).exists()
        python_exe = ensure_venv(root, report["python_exe"],
                                 input_fn=input_fn, run_cmd=run_cmd)
        venv_created = (not venv_existed_before
                        and (root / VENV_DIR).exists())
        scanned = scan_packages(python_exe,
                                report["hardware"]["kind"],
                                run_cmd=run_cmd)
        plan = build_install_plan(profile, scanned)
        install_packages(plan, python_exe, root / MANIFEST_NAME,
                         input_fn=input_fn, run_cmd=run_cmd,
                         torch_index_url=profile["torch_index_url"],
                         venv_created_by_script=venv_created)
        print("Hoan tat cai dat. Xem chi tiet trong "
              f"{MANIFEST_NAME}.", file=out)
        return 0

    return do_uninstall(root, input_fn=input_fn, run_cmd=run_cmd,
                        out=out)


if __name__ == "__main__":
    sys.exit(main())

