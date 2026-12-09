#!/usr/bin/env python3
"""1-click Local Web Studio launcher (stdlib only).

Detects .venv Python, picks a default project/sequence-state file if none is
provided, finds an available port (8080..8099), starts `cli.py studio`, waits
for HTTP 200 readiness, opens the browser, and cleans up on Ctrl+C.
"""
import argparse
import importlib.util
import json
import os
import pathlib
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

DEFAULT_TARGETS = (
    "pipeline/examples/office-day-short.project.json",
    "composer/output/SCENE_002/sequence-state.json",
    "pipeline/output/sequence-state.json",
)
SAMPLE_SCRIPT_PATH = "composer/examples/office-coffee-break.script.json"
SAMPLE_OUTPUT_DIR = "composer/output/SCENE_002"
SAMPLE_STATE_PATH = "composer/output/SCENE_002/sequence-state.json"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
MAX_PORT = 8099
READY_TIMEOUT_SEC = 10.0
POLL_INTERVAL_SEC = 0.15


def find_python(repo_root: pathlib.Path, platform_name: str | None = None) -> pathlib.Path:
    """Return the .venv Python executable if present, else sys.executable with warning."""
    plat = platform_name if platform_name is not None else os.name
    rel = pathlib.Path(".venv/Scripts/python.exe") if plat == "nt" else pathlib.Path(".venv/bin/python")
    venv_python = repo_root / rel
    if venv_python.is_file():
        return venv_python
    print(
        f"WARNING: .venv Python not found at {venv_python}. "
        "Falling back to current Python. Run ./install.sh (Linux/macOS) or install.bat (Windows) to set up .venv.",
        file=sys.stderr,
    )
    return pathlib.Path(sys.executable)


def resolve_target_path(target: str | None, repo_root: pathlib.Path) -> pathlib.Path:
    """Resolve user-provided path or auto-select the highest-priority default file."""
    if target:
        candidate = pathlib.Path(target)
        if candidate.is_file():
            return candidate
        if not candidate.is_absolute():
            repo_candidate = repo_root / candidate
            if repo_candidate.is_file():
                return repo_candidate
        raise FileNotFoundError(f"Input file not found: {target}")

    for rel in DEFAULT_TARGETS:
        candidate = repo_root / rel
        if candidate.is_file():
            return candidate

    checked = ", ".join(DEFAULT_TARGETS)
    raise FileNotFoundError(f"No default studio input found. Checked: {checked}")


def _project_has_composed_scene(project_path: pathlib.Path, repo_root: pathlib.Path) -> bool:
    """Return True if a .project.json references at least one scene with sequence-state.json on disk."""
    try:
        data = json.loads(project_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    scenes = data.get("scenes") if isinstance(data, dict) else None
    if not isinstance(scenes, list):
        return False
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        src = scene.get("source_path")
        if not src:
            continue
        src_path = pathlib.Path(src)
        if not src_path.is_absolute():
            src_path = repo_root / src_path
        state_candidate = src_path if src_path.name == "sequence-state.json" else src_path.parent / "sequence-state.json"
        if state_candidate.is_file():
            return True
    return False


def bootstrap_sample_scene(repo_root: pathlib.Path) -> pathlib.Path:
    """Compose the sample office-coffee-break script into composer/output/SCENE_002."""
    script_path = repo_root / SAMPLE_SCRIPT_PATH
    if not script_path.is_file():
        raise FileNotFoundError(f"Sample script not found: {script_path}")

    composer_file = repo_root / "composer" / "scene_composer.py"
    if not composer_file.is_file():
        raise FileNotFoundError(f"Scene composer not found: {composer_file}")

    out_dir = repo_root / SAMPLE_OUTPUT_DIR
    print(f"Auto-bootstrapping sample scene from {SAMPLE_SCRIPT_PATH} into {SAMPLE_OUTPUT_DIR}...")
    spec = importlib.util.spec_from_file_location("scene_composer_bootstrap", composer_file)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load scene composer module: {composer_file}")
    composer_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(composer_mod)
    composer_mod.compose_scene(script_path, output_dir=out_dir)

    state_path = repo_root / SAMPLE_STATE_PATH
    if not state_path.is_file():
        raise FileNotFoundError(f"Bootstrapped sequence-state.json not found: {state_path}")
    return state_path


def is_port_available(host: str, port: int) -> bool:
    """Return True if (host, port) can be bound for listening."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def find_free_port(host: str, start_port: int = DEFAULT_PORT, max_port: int = MAX_PORT) -> int:
    """Find the first free port in [start_port, max_port]."""
    for port in range(start_port, max_port + 1):
        if is_port_available(host, port):
            return port
    raise RuntimeError(f"No free port available in range {start_port}..{max_port} on {host}")


def wait_for_server(
    host: str,
    port: int,
    proc: subprocess.Popen,
    timeout: float = READY_TIMEOUT_SEC,
) -> bool:
    """Poll /api/state or /api/project until HTTP 200 or timeout/process exit."""
    deadline = time.monotonic() + timeout
    endpoints = (
        f"http://{host}:{port}/api/state",
        f"http://{host}:{port}/api/project",
    )
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        for url in endpoints:
            try:
                with urllib.request.urlopen(url, timeout=1.0) as resp:
                    if getattr(resp, "status", None) == 200:
                        return True
            except (urllib.error.URLError, OSError):
                pass
        time.sleep(POLL_INTERVAL_SEC)
    return False


def terminate_process(proc: subprocess.Popen) -> None:
    """Gracefully terminate child server process, escalating to kill if needed."""
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5.0)


def launch_studio(
    repo_root: pathlib.Path,
    target: str | None = None,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    no_browser: bool = False,
    timeout: float = READY_TIMEOUT_SEC,
) -> int:
    """Launch Web Studio server, wait for readiness, optionally open browser."""
    try:
        target_path = resolve_target_path(target, repo_root)
    except FileNotFoundError as exc:
        if target is None:
            try:
                target_path = bootstrap_sample_scene(repo_root)
            except (FileNotFoundError, RuntimeError, Exception) as boot_exc:
                print(f"ERROR: {boot_exc}", file=sys.stderr)
                return 2
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2

    if (
        target is None
        and target_path.name.endswith(".project.json")
        and not _project_has_composed_scene(target_path, repo_root)
    ):
        try:
            target_path = bootstrap_sample_scene(repo_root)
        except (FileNotFoundError, RuntimeError, Exception) as boot_exc:
            print(f"ERROR: {boot_exc}", file=sys.stderr)
            return 2

    python_exe = find_python(repo_root)
    max_scan = max(port + 19, MAX_PORT)
    try:
        chosen_port = find_free_port(host, start_port=port, max_port=max_scan)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if chosen_port != port:
        print(f"Port {port} is in use; switching to available port {chosen_port}.")

    cli_path = repo_root / "cli.py"
    cmd = [
        str(python_exe),
        str(cli_path),
        "studio",
        str(target_path),
        "--host",
        host,
        "--port",
        str(chosen_port),
    ]
    print(f"Starting Web Studio: {target_path}")
    print(f"Listening on http://{host}:{chosen_port}/")

    proc = subprocess.Popen(cmd, cwd=str(repo_root))
    try:
        if not wait_for_server(host, chosen_port, proc, timeout=timeout):
            print(
                f"ERROR: Studio server did not become ready within {timeout:.0f}s.",
                file=sys.stderr,
            )
            terminate_process(proc)
            return 1

        url = f"http://{host}:{chosen_port}/"
        print(f"Studio ready: {url} (HTTP 200)")
        if not no_browser:
            webbrowser.open(url)

        return proc.wait()
    except KeyboardInterrupt:
        print("\nStopping Web Studio...")
        terminate_process(proc)
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="1-click launcher for AI Video Production Local Web Studio."
    )
    parser.add_argument(
        "target",
        nargs="?",
        default=None,
        help="Optional path to project.json or sequence-state.json",
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Bind host (default: {DEFAULT_HOST})")
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Preferred port (default: {DEFAULT_PORT}, auto-scans if busy)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the web browser automatically",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    return launch_studio(
        repo_root=repo_root,
        target=args.target,
        host=args.host,
        port=args.port,
        no_browser=args.no_browser,
    )


if __name__ == "__main__":
    raise SystemExit(main())
