#!/usr/bin/env python3
"""Trinh quan ly moi truong & cai dat — v1.7.1.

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
  --os <linux|macos|windows> gia lap OS khac (mac dinh tu phat hien)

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
ENV_EXAMPLE_NAME = ".env.example"
ENV_EXAMPLE_TEMPLATE = (
    "# AI Video Production — Environment Variables\n"
    "# Copy this file to .env and fill in your credentials.\n\n"
    "# OpenAI-compatible LLM API for Web Studio AI Chat Agent\n"
    "LLM_API_KEY=\n"
    "LLM_BASE_URL=https://api.openai.com/v1\n"
    "LLM_MODEL=gpt-4o-mini\n\n"
    "# Local or remote ComfyUI server URL for Live Render Bridge\n"
    "COMFYUI_URL=http://127.0.0.1:8188\n\n"
    "# Cloud AI Video Engine API Keys (Kling & Wan)\n"
    "KLING_API_KEY=\n"
    "KLING_API_BASE_URL=https://api.klingai.com\n"
    "WAN_API_KEY=\n"
    "WAN_API_BASE_URL=https://dashscope.aliyuncs.com/api/v1\n\n"
    "# Cloud Audio Engine API Keys (OpenAI TTS & ElevenLabs SFX)\n"
    "OPENAI_API_KEY=\n"
    "OPENAI_API_BASE_URL=https://api.openai.com/v1\n"
    "ELEVENLABS_API_KEY=\n"
    "ELEVENLABS_API_BASE_URL=https://api.elevenlabs.io/v1\n"
    "MUSIC_API_KEY=\n"
    "MUSIC_API_BASE_URL=https://api.suno.ai/v1\n\n"
    "# Audio-Driven Lip-Sync API Keys (SyncLabs)\n"
    "LIPSYNC_API_KEY=\n"
    "LIPSYNC_API_BASE_URL=https://api.synclabs.so/v2\n"
)


def ensure_env_example(project_root, out=None):
    """Tao file .env.example mau o thu muc goc neu chua co. Tra True neu tao moi."""
    out = out if out is not None else sys.stdout
    target = Path(project_root) / ENV_EXAMPLE_NAME
    if target.is_file():
        return False
    target.write_text(ENV_EXAMPLE_TEMPLATE, encoding="utf-8")
    print(f"Da tao {ENV_EXAMPLE_NAME} mau tai {target}", file=out)
    return True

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

_OS_SYSTEM_MAP = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}
_OS_DISPLAY = {"linux": "Linux", "macos": "macOS", "windows": "Windows"}
_OS_OVERRIDE = {"linux": "Linux", "macos": "Darwin", "windows": "Windows"}
_FFMPEG_BY_DISTRO_ID = {
    "ubuntu": "sudo apt install ffmpeg",
    "debian": "sudo apt install ffmpeg",
    "linuxmint": "sudo apt install ffmpeg",
    "pop": "sudo apt install ffmpeg",
    "fedora": "sudo dnf install ffmpeg",
    "rhel": "sudo dnf install ffmpeg",
    "centos": "sudo dnf install ffmpeg",
    "rocky": "sudo dnf install ffmpeg",
    "almalinux": "sudo dnf install ffmpeg",
    "arch": "sudo pacman -S ffmpeg",
    "manjaro": "sudo pacman -S ffmpeg",
    "opensuse-leap": "sudo zypper install ffmpeg",
    "opensuse-tumbleweed": "sudo zypper install ffmpeg",
    "sles": "sudo zypper install ffmpeg",
}


def _parse_os_release(text):
    """Parse /etc/os-release thanh dict (bo dau nhay)."""
    fields = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        fields[key.strip()] = value.strip().strip('"').strip("'")
    return fields


def detect_os(system=None, machine=None,
              os_release_path="/etc/os-release", os_release_text=None):
    """Phat hien he dieu hanh + distro (Linux) + kien truc.

    Tra dict {"system", "os": "linux"|"macos"|"windows"|"unknown",
              "distro", "distro_id", "distro_version", "machine",
              "display"}. Tham so system/machine/os_release_text de
    test/gia lap; mac dinh doc tu may that.
    """
    system = system if system is not None else platform.system()
    machine = machine if machine is not None else platform.machine()
    os_key = _OS_SYSTEM_MAP.get(system, "unknown")
    distro = distro_id = distro_version = None
    if os_key == "linux":
        text = os_release_text
        if text is None:
            try:
                text = Path(os_release_path).read_text()
            except OSError:
                text = ""
        fields = _parse_os_release(text)
        distro = fields.get("NAME") or None
        distro_id = (fields.get("ID") or "").lower() or None
        distro_version = fields.get("VERSION_ID") or None
    display_name = _OS_DISPLAY.get(os_key, system)
    detail = f"{distro} {distro_version}".strip() if distro else ""
    if detail:
        display = f"{display_name} ({detail}, {machine})"
    else:
        display = f"{display_name} ({machine})"
    return {"system": system, "os": os_key, "distro": distro,
            "distro_id": distro_id, "distro_version": distro_version,
            "machine": machine, "display": display}


def ffmpeg_install_hint(os_info):
    """Goi y lenh cai ffmpeg theo OS/distro."""
    os_info = os_info or detect_os()
    key = os_info.get("os")
    if key == "windows":
        return "winget install ffmpeg"
    if key == "macos":
        return "brew install ffmpeg"
    if key == "linux":
        hint = _FFMPEG_BY_DISTRO_ID.get(os_info.get("distro_id") or "")
        if hint:
            return hint
    return ("cai ffmpeg bang trinh quan ly goi cua he dieu hanh "
            "(apt / dnf / pacman / brew / winget)")


def venv_python_path(project_root, os_info=None):
    """Duong dan python cua .venv theo OS.

    Linux/macOS: .venv/bin/python; Windows: .venv/Scripts/python.exe.
    """
    os_info = os_info or detect_os()
    root = Path(project_root)
    if os_info.get("os") == "windows":
        return root / VENV_DIR / "Scripts" / "python.exe"
    return root / VENV_DIR / "bin" / "python"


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


def _venv_python(project_root, os_info=None):
    """Tra duong dan python cua .venv neu ton tai that, nguoc lai None."""
    candidate = venv_python_path(project_root, os_info)
    return str(candidate) if candidate.is_file() else None


def detect_hardware(run_cmd=_run, system=None, machine=None, os_info=None):
    """Phat hien phan cung: nvidia > amd > mps > cpu.

    Tra dict {"kind": "nvidia"|"amd"|"mps"|"cpu",
              "cuda_version": str|None, "detail": str}.
    Chi probe nvidia-smi/rocm-smi tren Linux/Windows; macOS dung MPS.
    """
    if os_info is not None:
        system = os_info.get("system", system)
        machine = os_info.get("machine", machine)
    system = system if system is not None else platform.system()
    machine = machine if machine is not None else platform.machine()

    if system != "Darwin":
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


def select_profile(hardware, force=None, os_info=None):
    """Chon profile cai dat theo phan cung + OS (force ghi de).

    macOS khong co wheel CUDA nen luon ep ban CPU (ke ca khi
    --force-gpu), ghi ro ly do trong "note".

    Tra {"variant": "gpu"|"cpu", "torch_index_url": str,
         "packages": [{"name","spec","variant"}], "note": str|None}.
    """
    os_info = os_info or detect_os()
    kind = hardware.get("kind", "cpu")
    note = None
    if os_info.get("os") == "macos":
        variant = "cpu"
        note = ("macOS khong co wheel CUDA — dung ban CPU "
                "(MPS neu co, khong dung cu121)")
    else:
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
            "packages": packages, "note": note}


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


def ensure_venv(project_root, python_exe, input_fn=input, run_cmd=_run,
                os_info=None):
    """Dam bao co .venv; hoi xac nhan truoc khi tao moi.

    Tra duong dan python se dung de cai goi.
    """
    root = Path(project_root)
    existing = _venv_python(root, os_info)
    if existing:
        return existing
    venv_path = root / VENV_DIR
    answer = input_fn(
        f"Tao moi truong ao .venv tai {venv_path}? [y/N]: ")
    if str(answer).strip().lower() == "y":
        run_cmd([python_exe, "-m", "venv", str(venv_path)])
        return str(venv_python_path(root, os_info))
    return python_exe


def _pip_install_cmd(python_exe, pkg, torch_index_url=None):
    cmd = [python_exe, "-m", "pip", "install", pkg["spec"]]
    if pkg["name"] in TORCH_FAMILY and torch_index_url:
        cmd += ["--index-url", torch_index_url]
    return cmd


def install_packages(plan, python_exe, manifest_path,
                     input_fn=input, run_cmd=_run,
                     torch_index_url=None, venv_created_by_script=False,
                     os_info=None):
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
    manifest["os"] = (os_info or detect_os())["os"]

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


def scan(project_root, run_cmd=_run, out=None, os_info=None):
    """Quet toan bo trang thai, in bao cao, tra report dict."""
    out = out if out is not None else sys.stdout
    root = Path(project_root)
    os_info = os_info or detect_os()
    hardware = detect_hardware(run_cmd=run_cmd, os_info=os_info)
    tools = {}
    for name, args in SYSTEM_TOOLS:
        tools[name] = probe_tool(name, args, run_cmd=run_cmd)
    python_exe = _venv_python(root, os_info) or "python3"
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
              "python_exe": python_exe, "os": os_info}

    print("=== SCAN ===", file=out)
    print(f"He dieu hanh: {os_info['display']}", file=out)
    print(f"Phan cung: {hardware['kind']}"
          + (f" (CUDA {hardware['cuda_version']})"
             if hardware.get("cuda_version") else "")
          + f" — {hardware['detail']}", file=out)
    print(f"Python dung de quet goi: {python_exe}", file=out)
    for name, tool in tools.items():
        state = f"[OK - {tool['version']}]" if tool["available"] \
            else "[MISSING]"
        print(f"  {name}: {state}", file=out)
    if not tools["ffmpeg"]["available"]:
        print(f"  Goi y cai ffmpeg: {ffmpeg_install_hint(os_info)}",
              file=out)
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


def do_uninstall(project_root, input_fn=input, run_cmd=_run, out=None,
                 os_info=None):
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
    scan(root, run_cmd=run_cmd, out=out, os_info=os_info)
    return 0


def _usage(out):
    print("Dung: python3 scripts/setup_env.py "
          "[--scan|--install|--uninstall] "
          "[--force-cpu|--force-gpu] "
          "[--os <linux|macos|windows>]", file=out)


def main(argv=None, project_root=None, run_cmd=_run,
         input_fn=input, out=None):
    """Entry point. Tra exit code (0 ok, 1 loi, 2 sai cach dung)."""
    out = out if out is not None else sys.stdout
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(project_root) if project_root is not None \
        else Path(__file__).resolve().parents[1]

    mode = "scan"
    force = None
    os_override = None
    i = 0
    while i < len(argv):
        arg = argv[i]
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
        elif arg == "--os":
            if i + 1 >= len(argv):
                print("Thieu gia tri cho --os (linux|macos|windows)",
                      file=out)
                _usage(out)
                return 2
            i += 1
            os_override = argv[i]
        elif arg.startswith("--os="):
            os_override = arg[len("--os="):]
        else:
            print(f"Tham so khong ro: {arg}", file=out)
            _usage(out)
            return 2
        i += 1

    os_info = None
    if os_override is not None:
        if os_override not in _OS_OVERRIDE:
            print(f"He dieu hanh khong ro: {os_override} "
                  "(linux|macos|windows)", file=out)
            _usage(out)
            return 2
        os_info = detect_os(system=_OS_OVERRIDE[os_override])

    # Moi lan chay deu quet lai toan bo tu dau.
    report = scan(root, run_cmd=run_cmd, out=out, os_info=os_info)
    if mode == "scan":
        return 0

    if mode == "install":
        profile = select_profile(report["hardware"], force=force,
                                 os_info=report["os"])
        print(f"Profile cai dat: {profile['variant']} "
              f"(torch index: {profile['torch_index_url']})", file=out)
        if profile.get("note"):
            print(f"Luu y: {profile['note']}", file=out)
        venv_existed_before = (root / VENV_DIR).exists()
        python_exe = ensure_venv(root, report["python_exe"],
                                 input_fn=input_fn, run_cmd=run_cmd,
                                 os_info=report["os"])
        venv_created = (not venv_existed_before
                        and (root / VENV_DIR).exists())
        scanned = scan_packages(python_exe,
                                report["hardware"]["kind"],
                                run_cmd=run_cmd)
        plan = build_install_plan(profile, scanned)
        install_packages(plan, python_exe, root / MANIFEST_NAME,
                         input_fn=input_fn, run_cmd=run_cmd,
                         torch_index_url=profile["torch_index_url"],
                         venv_created_by_script=venv_created,
                         os_info=report["os"])
        ensure_env_example(root, out=out)
        print("Hoan tat cai dat. Xem chi tiet trong "
              f"{MANIFEST_NAME}.", file=out)
        return 0

    return do_uninstall(root, input_fn=input_fn, run_cmd=run_cmd,
                        out=out, os_info=report["os"])


if __name__ == "__main__":
    sys.exit(main())

