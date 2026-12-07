#!/usr/bin/env python3
"""Unit test cho scripts/setup_env.py — v1.7.0.

Quy uoc repo: unittest thuan, nap module bang importlib theo duong dan file
(vi thu muc co gach ngang khong import dang package).
Chay: .venv/bin/python -m unittest discover -s scripts/tests -t scripts/tests

TDD: test viet truoc, chay DO (ModuleNotFoundError: scripts/setup_env.py
chua ton tai), roi moi implement cho XANH.
"""
import importlib.util
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parents[2]
SETUP_ENV = REPO / "scripts" / "setup_env.py"


def load_setup_env():
    spec = importlib.util.spec_from_file_location(
        "setup_env_under_test", SETUP_ENV)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeCompleted:
    """Gia lap subprocess.CompletedProcess (chi can returncode/stdout)."""

    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class FakeRunner:
    """Fake run_cmd: tra ket qua theo (tuple cmd) -> FakeCompleted.

    Ghi lai moi lenh da goi de assert. Neu lenh khong co trong bang,
    tra ve returncode=1 (lenh khong ton tai).
    """

    def __init__(self, table=None):
        self.table = table or {}
        self.calls = []

    def __call__(self, cmd, **kwargs):
        key = tuple(cmd)
        self.calls.append(key)
        return self.table.get(key, FakeCompleted(returncode=1, stdout="",
                                                 stderr="not found"))


class HardwareProbeTest(unittest.TestCase):
    def test_nvidia_smi_present_detects_gpu_and_cuda_version(self):
        se = load_setup_env()
        runner = FakeRunner({
            ("nvidia-smi",): FakeCompleted(0, "NVIDIA-SMI 535.104.05\n"
                                          "Driver Version: 535.104.05   "
                                          "CUDA Version: 12.2\n"),
        })
        hw = se.detect_hardware(run_cmd=runner)
        self.assertEqual(hw["kind"], "nvidia")
        self.assertEqual(hw["cuda_version"], "12.2")

    def test_nvidia_smi_missing_falls_back_to_rocm(self):
        se = load_setup_env()
        runner = FakeRunner({
            ("rocm-smi", "--showdriverversion"): FakeCompleted(
                0, "Driver version: 6.1.0\n"),
        })
        hw = se.detect_hardware(run_cmd=runner)
        self.assertEqual(hw["kind"], "amd")

    def test_no_gpu_on_darwin_arm64_detects_mps(self):
        se = load_setup_env()
        runner = FakeRunner()
        hw = se.detect_hardware(run_cmd=runner,
                                system="Darwin", machine="arm64")
        self.assertEqual(hw["kind"], "mps")

    def test_no_gpu_on_linux_x86_64_falls_back_to_cpu(self):
        se = load_setup_env()
        runner = FakeRunner()
        hw = se.detect_hardware(run_cmd=runner,
                                system="Linux", machine="x86_64")
        self.assertEqual(hw["kind"], "cpu")

    def test_nvidia_smi_failing_falls_through_to_cpu(self):
        se = load_setup_env()
        runner = FakeRunner({
            ("nvidia-smi",): FakeCompleted(1, "", "error"),
        })
        hw = se.detect_hardware(run_cmd=runner,
                                system="Linux", machine="x86_64")
        self.assertEqual(hw["kind"], "cpu")


class ToolProbeTest(unittest.TestCase):
    def test_probe_existing_tool_returns_version(self):
        se = load_setup_env()
        runner = FakeRunner({
            ("python3", "--version"): FakeCompleted(0, "Python 3.12.3\n"),
        })
        tool = se.probe_tool("python3", ["--version"], run_cmd=runner)
        self.assertTrue(tool["available"])
        self.assertEqual(tool["version"], "Python 3.12.3")

    def test_probe_missing_tool_returns_not_available(self):
        se = load_setup_env()
        runner = FakeRunner()
        tool = se.probe_tool("ffmpeg", ["-version"], run_cmd=runner)
        self.assertFalse(tool["available"])
        self.assertIsNone(tool["version"])

    def test_real_runner_missing_binary_returns_rc1_not_raise(self):
        # Hoi quy: nvidia-smi khong ton tai tren may khong co GPU —
        # _run that phai tra rc=1 chu khong nem FileNotFoundError.
        se = load_setup_env()
        result = se._run(["definitely-not-a-real-binary-xyz"])
        self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()


def make_input(answers, prompts=None):
    """Tao input_fn tra ve lan luot cac cau tra loi, ghi lai prompt."""
    it = iter(answers)

    def _input(prompt=""):
        if prompts is not None:
            prompts.append(prompt)
        return next(it)

    return _input


class PackageScanTest(unittest.TestCase):
    PIP_LIST = ("python3", "-m", "pip", "list", "--format=json")
    TORCH_CUDA = ("python3", "-c",
                  "import torch; print(torch.version.cuda)")

    def test_installed_package_reports_version(self):
        se = load_setup_env()
        runner = FakeRunner({
            self.PIP_LIST: FakeCompleted(0, json.dumps([
                {"name": "jsonschema", "version": "4.26.0"},
                {"name": "Pillow", "version": "13.0.0"},
            ])),
        })
        pkgs = {p["name"]: p for p in
                se.scan_packages("python3", "cpu", run_cmd=runner)}
        self.assertEqual(pkgs["jsonschema"]["status"], "installed")
        self.assertEqual(pkgs["jsonschema"]["version"], "4.26.0")
        self.assertEqual(pkgs["Pillow"]["status"], "installed")
        self.assertEqual(pkgs["numpy"]["status"], "missing")

    def test_torch_cpu_variant_on_gpu_machine_is_wrong_variant(self):
        se = load_setup_env()
        runner = FakeRunner({
            self.PIP_LIST: FakeCompleted(0, json.dumps([
                {"name": "torch", "version": "2.5.1"},
            ])),
            self.TORCH_CUDA: FakeCompleted(0, "None\n"),
        })
        pkgs = {p["name"]: p for p in
                se.scan_packages("python3", "nvidia", run_cmd=runner)}
        self.assertEqual(pkgs["torch"]["status"], "wrong_variant")

    def test_torch_gpu_variant_on_gpu_machine_is_installed(self):
        se = load_setup_env()
        runner = FakeRunner({
            self.PIP_LIST: FakeCompleted(0, json.dumps([
                {"name": "torch", "version": "2.5.1"},
            ])),
            self.TORCH_CUDA: FakeCompleted(0, "12.1\n"),
        })
        pkgs = {p["name"]: p for p in
                se.scan_packages("python3", "nvidia", run_cmd=runner)}
        self.assertEqual(pkgs["torch"]["status"], "installed")


class ProfileTest(unittest.TestCase):
    def test_gpu_hardware_selects_cu121_index(self):
        se = load_setup_env()
        profile = se.select_profile({"kind": "nvidia", "cuda_version": "12.2"})
        self.assertEqual(profile["variant"], "gpu")
        self.assertEqual(profile["torch_index_url"],
                         "https://download.pytorch.org/whl/cu121")
        torch_pkg = [p for p in profile["packages"]
                     if p["name"] == "torch"][0]
        self.assertEqual(torch_pkg["variant"], "gpu")

    def test_cpu_hardware_selects_cpu_index(self):
        se = load_setup_env()
        profile = se.select_profile({"kind": "cpu", "cuda_version": None})
        self.assertEqual(profile["variant"], "cpu")
        self.assertEqual(profile["torch_index_url"],
                         "https://download.pytorch.org/whl/cpu")

    def test_force_cpu_overrides_gpu(self):
        se = load_setup_env()
        profile = se.select_profile({"kind": "nvidia",
                                     "cuda_version": "12.2"},
                                    force="cpu")
        self.assertEqual(profile["variant"], "cpu")

    def test_force_gpu_overrides_cpu(self):
        se = load_setup_env()
        profile = se.select_profile({"kind": "cpu", "cuda_version": None},
                                    force="gpu")
        self.assertEqual(profile["variant"], "gpu")
        self.assertIn("cu121", profile["torch_index_url"])


class InstallTest(unittest.TestCase):
    def test_install_asks_per_package_and_records_manifest(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            manifest = pathlib.Path(tmp) / ".install-manifest.json"
            runner = FakeRunner()
            prompts = []
            input_fn = make_input(["y", "n"], prompts)
            plan = [
                {"name": "jsonschema", "spec": "jsonschema>=4.20",
                 "variant": "any", "status": "missing"},
                {"name": "Pillow", "spec": "Pillow>=10.0",
                 "variant": "any", "status": "missing"},
            ]
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                se.install_packages(plan, "python3", manifest,
                                    input_fn=input_fn, run_cmd=runner)
            # Moi goi hoi rieng 1 lan
            self.assertEqual(len(prompts), 2)
            self.assertIn("jsonschema", prompts[0])
            self.assertIn("Pillow", prompts[1])
            # Chi goi y duoc cai; goi khong phai torch in nguon PyPI
            self.assertIn("PyPI", buf.getvalue())
            self.assertNotIn("whl/", buf.getvalue())
            self.assertIn(("python3", "-m", "pip", "install",
                           "jsonschema>=4.20"), runner.calls)
            self.assertNotIn(("python3", "-m", "pip", "install",
                              "Pillow>=10.0"), runner.calls)
            # Manifest ghi ca 2 trang thai
            data = json.loads(manifest.read_text())
            by_name = {p["name"]: p for p in data["packages"]}
            self.assertEqual(by_name["jsonschema"]["status"], "installed")
            self.assertEqual(by_name["Pillow"]["status"], "skipped")

    def test_install_torch_gpu_uses_cu121_index(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            manifest = pathlib.Path(tmp) / ".install-manifest.json"
            runner = FakeRunner()
            plan = [{"name": "torch", "spec": "torch",
                     "variant": "gpu", "status": "missing"}]
            se.install_packages(
                plan, "python3", manifest,
                input_fn=make_input(["y"]),
                run_cmd=runner,
                torch_index_url="https://download.pytorch.org/whl/cu121")
            self.assertIn(
                ("python3", "-m", "pip", "install", "torch",
                 "--index-url", "https://download.pytorch.org/whl/cu121"),
                runner.calls)

    def test_already_installed_package_recorded_without_prompt(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            manifest = pathlib.Path(tmp) / ".install-manifest.json"
            runner = FakeRunner()
            prompts = []
            plan = [{"name": "jsonschema", "spec": "jsonschema>=4.20",
                     "variant": "any", "status": "installed",
                     "version": "4.26.0"}]
            se.install_packages(plan, "python3", manifest,
                                input_fn=make_input([], prompts),
                                run_cmd=runner)
            self.assertEqual(prompts, [])
            self.assertEqual(runner.calls, [])
            data = json.loads(manifest.read_text())
            self.assertEqual(data["packages"][0]["status"], "pre_existing")
            self.assertEqual(data["packages"][0]["version"], "4.26.0")

    def test_ensure_venv_prompts_before_creating(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            runner = FakeRunner()
            prompts = []
            venv_python = se.ensure_venv(
                root, "python3",
                input_fn=make_input(["y"], prompts), run_cmd=runner)
            self.assertEqual(len(prompts), 1)
            self.assertIn(".venv", prompts[0])
            self.assertIn(("python3", "-m", "venv", str(root / ".venv")),
                          runner.calls)
            self.assertEqual(venv_python, str(root / ".venv" / "bin"
                                             / "python"))

    def test_ensure_venv_declined_keeps_system_python(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            runner = FakeRunner()
            venv_python = se.ensure_venv(
                root, "python3",
                input_fn=make_input(["n"]), run_cmd=runner)
            self.assertEqual(runner.calls, [])
            self.assertEqual(venv_python, "python3")


class ScanTest(unittest.TestCase):
    def test_scan_returns_all_sections(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            runner = FakeRunner({
                ("nvidia-smi",): FakeCompleted(1, "", "no gpu"),
                ("python3", "--version"): FakeCompleted(
                    0, "Python 3.12.3\n"),
                ("pip", "--version"): FakeCompleted(
                    0, "pip 24.0\n"),
                ("git", "--version"): FakeCompleted(
                    0, "git version 2.43.0\n"),
                ("ffmpeg", "-version"): FakeCompleted(1, "", ""),
                ("ffprobe", "-version"): FakeCompleted(1, "", ""),
                ("python3", "-m", "pip", "list", "--format=json"):
                    FakeCompleted(0, "[]"),
            })
            report = se.scan(root, run_cmd=runner)
            self.assertEqual(report["hardware"]["kind"], "cpu")
            self.assertTrue(report["tools"]["python3"]["available"])
            self.assertFalse(report["tools"]["ffmpeg"]["available"])
            self.assertEqual(report["packages"][0]["name"], "jsonschema")
            self.assertFalse(report["local"]["venv_exists"])
            self.assertFalse(report["local"]["manifest_exists"])

    def test_main_always_scans_first(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            runner = FakeRunner()
            buf = io.StringIO()
            code = se.main(["--scan"], project_root=root, run_cmd=runner,
                           input_fn=make_input([]), out=buf)
            self.assertEqual(code, 0)
            self.assertIn("SCAN", buf.getvalue())


class UninstallTest(unittest.TestCase):
    def _make_manifest(self, root):
        (root / ".venv").mkdir()
        (root / ".venv" / "marker.txt").write_text("venv")
        manifest = {
            "created_by_script": True,
            "venv_created_by_script": True,
            "packages": [
                {"name": "jsonschema", "status": "installed"},
                {"name": "Pillow", "status": "installed"},
                {"name": "numpy", "status": "skipped"},
            ],
        }
        (root / ".install-manifest.json").write_text(
            json.dumps(manifest))
        return root / ".install-manifest.json"

    def test_uninstall_confirmed_removes_all(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self._make_manifest(root)
            runner = FakeRunner()
            buf = io.StringIO()
            code = se.main(["--uninstall"], project_root=root,
                           run_cmd=runner, input_fn=make_input(["y"]),
                           out=buf)
            self.assertEqual(code, 0)
            self.assertIn(("python3", "-m", "pip", "uninstall", "-y",
                           "jsonschema"), runner.calls)
            self.assertIn(("python3", "-m", "pip", "uninstall", "-y",
                           "Pillow"), runner.calls)
            self.assertNotIn(("python3", "-m", "pip", "uninstall", "-y",
                              "numpy"), runner.calls)
            self.assertFalse((root / ".venv").exists())
            self.assertFalse((root / ".install-manifest.json").exists())
            # Quet lai sau khi go: output co SCAN
            self.assertIn("SCAN", buf.getvalue())

    def test_uninstall_declined_removes_nothing(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self._make_manifest(root)
            runner = FakeRunner()
            code = se.main(["--uninstall"], project_root=root,
                           run_cmd=runner, input_fn=make_input(["n"]),
                           out=io.StringIO())
            self.assertEqual(code, 0)
            # Chi co cac lenh quet (scan) tu main(), khong co lenh go nao
            self.assertFalse([c for c in runner.calls
                              if "uninstall" in c])
            self.assertTrue((root / ".venv").exists())
            self.assertTrue((root / ".install-manifest.json").exists())

    def test_uninstall_without_manifest_returns_error(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            code = se.main(["--uninstall"], project_root=root,
                           run_cmd=FakeRunner(),
                           input_fn=make_input([]), out=io.StringIO())
            self.assertNotEqual(code, 0)

    def test_main_unknown_mode_returns_usage_error(self):
        se = load_setup_env()
        code = se.main(["--bogus"], project_root=pathlib.Path("."),
                       run_cmd=FakeRunner(), input_fn=make_input([]),
                       out=io.StringIO())
        self.assertEqual(code, 2)


class OsDetectionTest(unittest.TestCase):
    UBUNTU_OS_RELEASE = (
        'NAME="Ubuntu"\nVERSION="22.04.4 LTS (Jammy Jellyfish)"\n'
        'ID=ubuntu\nID_LIKE=debian\nVERSION_ID="22.04"\n'
    )

    def test_linux_ubuntu_parses_distro_and_version(self):
        se = load_setup_env()
        info = se.detect_os(system="Linux", machine="x86_64",
                            os_release_text=self.UBUNTU_OS_RELEASE)
        self.assertEqual(info["os"], "linux")
        self.assertEqual(info["distro"], "Ubuntu")
        self.assertEqual(info["distro_id"], "ubuntu")
        self.assertEqual(info["distro_version"], "22.04")
        self.assertIn("Ubuntu 22.04", info["display"])
        self.assertIn("x86_64", info["display"])

    def test_linux_without_os_release_has_no_distro(self):
        se = load_setup_env()
        info = se.detect_os(system="Linux", machine="x86_64",
                            os_release_path="/khong-ton-tai/os-release")
        self.assertEqual(info["os"], "linux")
        self.assertIsNone(info["distro"])
        self.assertEqual(info["display"], "Linux (x86_64)")

    def test_macos_detection(self):
        se = load_setup_env()
        info = se.detect_os(system="Darwin", machine="arm64")
        self.assertEqual(info["os"], "macos")
        self.assertIn("macOS", info["display"])
        self.assertIn("arm64", info["display"])

    def test_windows_detection(self):
        se = load_setup_env()
        info = se.detect_os(system="Windows", machine="AMD64")
        self.assertEqual(info["os"], "windows")
        self.assertIn("Windows", info["display"])

    def test_unknown_system_reported_as_unknown(self):
        se = load_setup_env()
        info = se.detect_os(system="FreeBSD", machine="x86_64")
        self.assertEqual(info["os"], "unknown")
        self.assertIn("FreeBSD", info["display"])


class VenvPathTest(unittest.TestCase):
    def test_linux_venv_python_is_bin_python(self):
        se = load_setup_env()
        info = se.detect_os(system="Linux", machine="x86_64",
                            os_release_text="")
        path = se.venv_python_path(pathlib.Path("/proj"), info)
        self.assertEqual(path.parts[-3:], (".venv", "bin", "python"))

    def test_macos_venv_python_is_bin_python(self):
        se = load_setup_env()
        info = se.detect_os(system="Darwin", machine="arm64")
        path = se.venv_python_path(pathlib.Path("/proj"), info)
        self.assertEqual(path.parts[-3:], (".venv", "bin", "python"))

    def test_windows_venv_python_is_scripts_exe(self):
        se = load_setup_env()
        info = se.detect_os(system="Windows", machine="AMD64")
        path = se.venv_python_path(pathlib.Path("/proj"), info)
        self.assertEqual(path.parts[-3:],
                         (".venv", "Scripts", "python.exe"))


class FfmpegHintTest(unittest.TestCase):
    def test_ubuntu_hint_is_apt(self):
        se = load_setup_env()
        info = se.detect_os(system="Linux", machine="x86_64",
                            os_release_text='ID=ubuntu\n')
        self.assertIn("apt install ffmpeg", se.ffmpeg_install_hint(info))

    def test_fedora_hint_is_dnf(self):
        se = load_setup_env()
        info = se.detect_os(system="Linux", machine="x86_64",
                            os_release_text='ID=fedora\n')
        self.assertIn("dnf install ffmpeg", se.ffmpeg_install_hint(info))

    def test_macos_hint_is_brew(self):
        se = load_setup_env()
        info = se.detect_os(system="Darwin", machine="arm64")
        self.assertIn("brew install ffmpeg", se.ffmpeg_install_hint(info))

    def test_windows_hint_is_winget(self):
        se = load_setup_env()
        info = se.detect_os(system="Windows", machine="AMD64")
        self.assertIn("winget install ffmpeg",
                      se.ffmpeg_install_hint(info))


class OsProfileTest(unittest.TestCase):
    def test_macos_forces_cpu_even_with_force_gpu(self):
        se = load_setup_env()
        info = se.detect_os(system="Darwin", machine="arm64")
        profile = se.select_profile(
            {"kind": "nvidia", "cuda_version": "12.2"},
            force="gpu", os_info=info)
        self.assertEqual(profile["variant"], "cpu")
        self.assertEqual(profile["torch_index_url"],
                         "https://download.pytorch.org/whl/cpu")
        self.assertNotIn("cu121", profile["torch_index_url"])
        self.assertIn("CUDA", profile.get("note") or "")

    def test_macos_mps_hardware_selects_cpu(self):
        se = load_setup_env()
        info = se.detect_os(system="Darwin", machine="arm64")
        profile = se.select_profile({"kind": "mps", "cuda_version": None},
                                    os_info=info)
        self.assertEqual(profile["variant"], "cpu")
        self.assertNotIn("cu121", profile["torch_index_url"])

    def test_linux_gpu_keeps_cu121(self):
        se = load_setup_env()
        info = se.detect_os(system="Linux", machine="x86_64",
                            os_release_text="")
        profile = se.select_profile(
            {"kind": "nvidia", "cuda_version": "12.2"}, os_info=info)
        self.assertEqual(profile["variant"], "gpu")
        self.assertIn("cu121", profile["torch_index_url"])

    def test_windows_gpu_keeps_cu121(self):
        se = load_setup_env()
        info = se.detect_os(system="Windows", machine="AMD64")
        profile = se.select_profile(
            {"kind": "nvidia", "cuda_version": "12.2"}, os_info=info)
        self.assertEqual(profile["variant"], "gpu")
        self.assertIn("cu121", profile["torch_index_url"])

    def test_macos_hardware_skips_gpu_probes(self):
        se = load_setup_env()
        runner = FakeRunner()
        hw = se.detect_hardware(run_cmd=runner,
                                system="Darwin", machine="arm64")
        self.assertEqual(hw["kind"], "mps")
        self.assertEqual(runner.calls, [])


class OsScanTest(unittest.TestCase):
    def test_scan_report_includes_os_and_ffmpeg_hint(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            info = se.detect_os(
                system="Linux", machine="x86_64",
                os_release_text='NAME="Ubuntu"\nID=ubuntu\n'
                                'VERSION_ID="22.04"\n')
            runner = FakeRunner({
                ("nvidia-smi",): FakeCompleted(1, "", "no gpu"),
                ("python3", "--version"): FakeCompleted(
                    0, "Python 3.12.3\n"),
                ("pip", "--version"): FakeCompleted(0, "pip 24.0\n"),
                ("git", "--version"): FakeCompleted(
                    0, "git version 2.43.0\n"),
                ("ffmpeg", "-version"): FakeCompleted(1, "", ""),
                ("ffprobe", "-version"): FakeCompleted(1, "", ""),
                ("python3", "-m", "pip", "list", "--format=json"):
                    FakeCompleted(0, "[]"),
            })
            buf = io.StringIO()
            report = se.scan(root, run_cmd=runner, out=buf, os_info=info)
            self.assertEqual(report["os"]["os"], "linux")
            self.assertEqual(report["os"]["distro"], "Ubuntu")
            self.assertIn("He dieu hanh: Linux (Ubuntu 22.04, x86_64)",
                          buf.getvalue())
            self.assertIn("apt install ffmpeg", buf.getvalue())

    def test_main_os_flag_overrides_detection(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            buf = io.StringIO()
            code = se.main(["--scan", "--os", "windows"],
                           project_root=root, run_cmd=FakeRunner(),
                           input_fn=make_input([]), out=buf)
            self.assertEqual(code, 0)
            self.assertIn("He dieu hanh: Windows", buf.getvalue())

    def test_main_os_flag_invalid_returns_usage_error(self):
        se = load_setup_env()
        code = se.main(["--scan", "--os", "plan9"],
                       project_root=pathlib.Path("."),
                       run_cmd=FakeRunner(), input_fn=make_input([]),
                       out=io.StringIO())
        self.assertEqual(code, 2)

    def test_install_manifest_records_os(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            manifest = pathlib.Path(tmp) / ".install-manifest.json"
            info = se.detect_os(system="Windows", machine="AMD64")
            plan = [{"name": "jsonschema", "spec": "jsonschema>=4.20",
                     "variant": "any", "status": "missing"}]
            se.install_packages(plan, "python3", manifest,
                                input_fn=make_input(["n"]),
                                run_cmd=FakeRunner(), os_info=info)
            data = json.loads(manifest.read_text())
            self.assertEqual(data["os"], "windows")

    def test_ensure_env_example_creates_only_if_missing(self):
        se = load_setup_env()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            buf = io.StringIO()
            created = se.ensure_env_example(root, out=buf)
            self.assertTrue(created)
            env_ex = root / ".env.example"
            self.assertTrue(env_ex.is_file())
            text = env_ex.read_text(encoding="utf-8")
            self.assertIn("LLM_API_KEY=", text)
            self.assertIn("LLM_BASE_URL=", text)
            self.assertIn("COMFYUI_URL=", text)
            self.assertIn("KLING_API_KEY=", text)
            self.assertIn("WAN_API_KEY=", text)

            # Should not overwrite existing .env.example
            env_ex.write_text("CUSTOM=1\n", encoding="utf-8")
            created2 = se.ensure_env_example(root, out=buf)
            self.assertFalse(created2)
            self.assertEqual(env_ex.read_text(encoding="utf-8"), "CUSTOM=1\n")

