#!/usr/bin/env python3
"""Unit tests for scripts/launch_studio.py and 1-click studio wrappers.

Follows repo convention: stdlib unittest + importlib loading by file path.
Run: .venv/bin/python -m unittest discover -s scripts/tests -t scripts/tests
"""
import importlib.util
import io
import os
import pathlib
import socket
import subprocess
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]
LAUNCH_STUDIO = REPO / "scripts" / "launch_studio.py"
START_SH = REPO / "start-studio.sh"
START_BAT = REPO / "start-studio.bat"


def load_launch_studio():
    if not LAUNCH_STUDIO.is_file():
        raise ModuleNotFoundError(f"Missing module: {LAUNCH_STUDIO}")
    spec = importlib.util.spec_from_file_location("launch_studio_under_test", LAUNCH_STUDIO)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestLaunchStudioVenvDetection(unittest.TestCase):
    def test_detects_posix_venv_python(self):
        mod = load_launch_studio()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            py = root / ".venv" / "bin" / "python"
            py.parent.mkdir(parents=True)
            py.write_text("#!/bin/sh\n", encoding="utf-8")

            buf = io.StringIO()
            with mock.patch("sys.stderr", buf):
                found = mod.find_python(root, platform_name="posix")
            self.assertEqual(found, py)
            self.assertEqual(buf.getvalue(), "")

    def test_detects_windows_venv_python(self):
        mod = load_launch_studio()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            py = root / ".venv" / "Scripts" / "python.exe"
            py.parent.mkdir(parents=True)
            py.write_text("", encoding="utf-8")

            buf = io.StringIO()
            with mock.patch("sys.stderr", buf):
                found = mod.find_python(root, platform_name="nt")
            self.assertEqual(found, py)
            self.assertEqual(buf.getvalue(), "")

    def test_fallback_to_sys_executable_with_warning(self):
        mod = load_launch_studio()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            buf = io.StringIO()
            with mock.patch("sys.stderr", buf):
                found = mod.find_python(root, platform_name="posix")
            self.assertEqual(found, pathlib.Path(os.sys.executable))
            warn = buf.getvalue()
            self.assertIn("install.sh", warn)
            self.assertIn("install.bat", warn)


class TestLaunchStudioTargetResolution(unittest.TestCase):
    def _create_file(self, path: pathlib.Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")

    def test_default_priority_order(self):
        mod = load_launch_studio()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            p3 = root / "pipeline/output/sequence-state.json"
            p2 = root / "composer/output/SCENE_002/sequence-state.json"
            p1 = root / "pipeline/examples/office-day-short.project.json"

            # Only 3rd exists
            self._create_file(p3)
            self.assertEqual(mod.resolve_target_path(None, root), p3)

            # 2nd beats 3rd
            self._create_file(p2)
            self.assertEqual(mod.resolve_target_path(None, root), p2)

            # 1st beats 2nd and 3rd
            self._create_file(p1)
            self.assertEqual(mod.resolve_target_path(None, root), p1)

    def test_missing_all_defaults_raises(self):
        mod = load_launch_studio()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            with self.assertRaises(FileNotFoundError):
                mod.resolve_target_path(None, root)

    def test_explicit_path_used_and_missing_raises(self):
        mod = load_launch_studio()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            custom = root / "custom.project.json"
            self._create_file(custom)
            self.assertEqual(mod.resolve_target_path(str(custom), root), custom)

            missing = root / "does-not-exist.json"
            with self.assertRaises(FileNotFoundError):
                mod.resolve_target_path(str(missing), root)


class TestLaunchStudioAutoPort(unittest.TestCase):
    def test_skips_occupied_port_to_next_free_port(self):
        mod = load_launch_studio()
        # Bind a socket on 127.0.0.1 at an ephemeral port or 8080 if free
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            try:
                sock.bind(("127.0.0.1", 8080))
                start_port = 8080
            except OSError:
                sock.bind(("127.0.0.1", 0))
                start_port = sock.getsockname()[1]
            sock.listen(1)

            chosen = mod.find_free_port("127.0.0.1", start_port=start_port, max_port=start_port + 19)
            self.assertGreater(chosen, start_port)
            self.assertLessEqual(chosen, start_port + 19)
        finally:
            sock.close()


class TestLaunchStudioRunAndBrowser(unittest.TestCase):
    def test_opens_browser_by_default_when_server_ready(self):
        mod = load_launch_studio()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            target = root / "pipeline/examples/office-day-short.project.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("{}", encoding="utf-8")

            fake_proc = mock.MagicMock()
            fake_proc.poll.return_value = None
            fake_proc.wait.side_effect = [KeyboardInterrupt(), 0]

            with mock.patch.object(mod, "find_free_port", return_value=8085), \
                 mock.patch("subprocess.Popen", return_value=fake_proc) as popen_mock, \
                 mock.patch("urllib.request.urlopen", return_value=FakeResponse(200)) as url_mock, \
                 mock.patch("webbrowser.open") as wb_mock:
                rc = mod.launch_studio(
                    repo_root=root,
                    target=str(target),
                    host="127.0.0.1",
                    port=8080,
                    no_browser=False,
                )

            self.assertEqual(rc, 0)
            popen_mock.assert_called_once()
            cmd = popen_mock.call_args[0][0]
            self.assertIn("studio", cmd)
            self.assertIn("8085", cmd)
            url_mock.assert_called()
            wb_mock.assert_called_once_with("http://127.0.0.1:8085/")
            fake_proc.terminate.assert_called_once()

    def test_no_browser_flag_skips_webbrowser_open(self):
        mod = load_launch_studio()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            target = root / "my.project.json"
            target.write_text("{}", encoding="utf-8")

            fake_proc = mock.MagicMock()
            fake_proc.poll.return_value = None
            fake_proc.wait.return_value = 0

            with mock.patch.object(mod, "find_free_port", return_value=8080), \
                 mock.patch("subprocess.Popen", return_value=fake_proc), \
                 mock.patch("urllib.request.urlopen", return_value=FakeResponse(200)), \
                 mock.patch("webbrowser.open") as wb_mock:
                rc = mod.launch_studio(
                    repo_root=root,
                    target=str(target),
                    host="127.0.0.1",
                    port=8080,
                    no_browser=True,
                )

            self.assertEqual(rc, 0)
            wb_mock.assert_not_called()


class TestLaunchStudioAutoBootstrap(unittest.TestCase):
    def _stage_composer_and_script(self, root: pathlib.Path, calls: list):
        script = root / "composer" / "examples" / "office-coffee-break.script.json"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("{}", encoding="utf-8")

        composer = root / "composer" / "scene_composer.py"
        composer.parent.mkdir(parents=True, exist_ok=True)
        composer.write_text(
            "def compose_scene(script_path, output_dir=None, **kwargs):\n"
            "    import pathlib\n"
            "    out = pathlib.Path(output_dir)\n"
            "    out.mkdir(parents=True, exist_ok=True)\n"
            "    (out / 'sequence-state.json').write_text('{\"bootstrapped\": true}', encoding='utf-8')\n"
            "    return {}\n",
            encoding="utf-8",
        )

    def test_auto_bootstraps_when_no_default_targets_exist(self):
        mod = load_launch_studio()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self._stage_composer_and_script(root, [])

            fake_proc = mock.MagicMock()
            fake_proc.poll.return_value = None
            fake_proc.wait.return_value = 0

            stdout_buf = io.StringIO()
            with (
                mock.patch.object(mod, "find_free_port", return_value=8080),
                mock.patch("subprocess.Popen", return_value=fake_proc) as popen_mock,
                mock.patch("urllib.request.urlopen", return_value=FakeResponse(200)),
                mock.patch("sys.stdout", stdout_buf),
            ):
                rc = mod.launch_studio(
                    repo_root=root,
                    target=None,
                    host="127.0.0.1",
                    port=8080,
                    no_browser=True,
                )

            self.assertEqual(rc, 0)
            expected_state = root / "composer" / "output" / "SCENE_002" / "sequence-state.json"
            self.assertTrue(expected_state.is_file())
            cmd = popen_mock.call_args[0][0]
            self.assertIn(str(expected_state), cmd)
            self.assertIn("Auto-bootstrapping", stdout_buf.getvalue())

    def test_auto_bootstraps_when_project_has_no_composed_scene_state(self):
        mod = load_launch_studio()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self._stage_composer_and_script(root, [])
            proj = root / "pipeline" / "examples" / "office-day-short.project.json"
            proj.parent.mkdir(parents=True, exist_ok=True)
            proj.write_text(
                '{"scenes": [{"scene_id": "SCENE_002", "source_path": "composer/output/SCENE_002/sequence-manifest.json"}]}',
                encoding="utf-8",
            )

            fake_proc = mock.MagicMock()
            fake_proc.poll.return_value = None
            fake_proc.wait.return_value = 0

            stdout_buf = io.StringIO()
            with (
                mock.patch.object(mod, "find_free_port", return_value=8080),
                mock.patch("subprocess.Popen", return_value=fake_proc) as popen_mock,
                mock.patch("urllib.request.urlopen", return_value=FakeResponse(200)),
                mock.patch("sys.stdout", stdout_buf),
            ):
                rc = mod.launch_studio(
                    repo_root=root,
                    target=None,
                    host="127.0.0.1",
                    port=8080,
                    no_browser=True,
                )

            self.assertEqual(rc, 0)
            expected_state = root / "composer" / "output" / "SCENE_002" / "sequence-state.json"
            self.assertTrue(expected_state.is_file())
            cmd = popen_mock.call_args[0][0]
            self.assertIn(str(expected_state), cmd)
            self.assertIn("Auto-bootstrapping", stdout_buf.getvalue())


class TestWrapperScripts(unittest.TestCase):
    def test_start_studio_sh_exists_executable_and_valid_syntax(self):
        self.assertTrue(START_SH.is_file(), f"Missing {START_SH}")
        self.assertTrue(os.access(START_SH, os.X_OK), f"{START_SH} must be executable")
        res = subprocess.run(["sh", "-n", str(START_SH)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        content = START_SH.read_text(encoding="utf-8")
        self.assertIn("scripts/launch_studio.py", content)
        self.assertIn(".venv/bin/python", content)

    def test_start_studio_bat_exists_and_valid_structure(self):
        self.assertTrue(START_BAT.is_file(), f"Missing {START_BAT}")
        content = START_BAT.read_text(encoding="utf-8")
        self.assertIn("%~dp0", content)
        self.assertIn("scripts\\launch_studio.py", content)
        self.assertIn(".venv\\Scripts\\python.exe", content)
        self.assertIn("pause", content.lower())


if __name__ == "__main__":
    unittest.main()
