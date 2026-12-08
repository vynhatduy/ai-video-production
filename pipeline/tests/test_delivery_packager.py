#!/usr/bin/env python3
"""TDD unit tests for pipeline/delivery_packager.py (v4.0.0)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGER_PATH = REPO_ROOT / "pipeline" / "delivery_packager.py"


def _load_packager():
    spec = importlib.util.spec_from_file_location("delivery_packager", PACKAGER_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["delivery_packager"] = mod
    spec.loader.exec_module(mod)
    return mod


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestDeliveryPackager(unittest.TestCase):
    def _create_multi_scene_source(self, root: Path) -> Path:
        src = root / "project_out"
        src.mkdir(parents=True, exist_ok=True)
        (src / "master-film.mp4").write_bytes(b"FAKE_MP4_MASTER_FILM_DATA")
        (src / "master-subtitles.srt").write_text(
            "1\n00:00:00,000 --> 00:00:02,000\nHello world\n",
            encoding="utf-8",
        )
        (src / "project-report.json").write_text(
            json.dumps({"project_id": "PROJ_01", "overall_status": "COMPLETED"}),
            encoding="utf-8",
        )
        nle_dir = src / "nle-export"
        nle_dir.mkdir()
        (nle_dir / "sequence-project.xml").write_text("<xmeml/>", encoding="utf-8")
        social_dir = src / "social"
        social_dir.mkdir()
        (social_dir / "vertical-9x16.mp4").write_bytes(b"FAKE_SOCIAL_MP4")
        return src

    def _create_single_scene_source(self, root: Path) -> Path:
        src = root / "scene_out"
        (src / "video").mkdir(parents=True, exist_ok=True)
        (src / "video" / "final-sequence.mp4").write_bytes(b"FAKE_SINGLE_MP4")
        (src / "sequence-subtitles.srt").write_text(
            "1\n00:00:00,000 --> 00:00:01,500\nSingle scene line\n",
            encoding="utf-8",
        )
        (src / "render-report.json").write_text(
            json.dumps({"sequence_id": "SCENE_001", "overall_status": "PASS"}),
            encoding="utf-8",
        )
        return src

    def test_package_multi_scene_delivery_and_zip(self):
        dp = _load_packager()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src = self._create_multi_scene_source(tmp_path)
            dest = tmp_path / "release_v4"

            manifest = dp.package_delivery(src, dest, create_zip=True)

            self.assertEqual(manifest["schema_version"], "1.0")
            self.assertEqual(manifest["package_type"], "multi_scene_project")
            self.assertEqual(manifest["artifact_count"], 5)
            self.assertGreater(manifest["total_bytes"], 0)
            self.assertTrue((dest / "delivery-manifest.json").is_file())
            self.assertTrue((dest / "SHA256SUMS.txt").is_file())

            # Check standardized layout
            self.assertTrue((dest / "video" / "master-film.mp4").is_file())
            self.assertTrue((dest / "subtitles" / "master-subtitles.srt").is_file())
            self.assertTrue((dest / "reports" / "project-report.json").is_file())
            self.assertTrue((dest / "nle" / "sequence-project.xml").is_file())
            self.assertTrue((dest / "social" / "vertical-9x16.mp4").is_file())

            # Check SHA256SUMS.txt matches actual hashes
            sums_lines = [
                line.strip()
                for line in (dest / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(sums_lines), 5)
            for art in manifest["artifacts"]:
                target = dest / art["path"]
                self.assertEqual(art["sha256"], _sha256(target))
                self.assertEqual(art["size_bytes"], target.stat().st_size)

            # Check zip archive
            zip_path = tmp_path / "release_v4.zip"
            self.assertTrue(zip_path.is_file())
            self.assertEqual(manifest["zip_path"], str(zip_path))
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("release_v4/delivery-manifest.json", names)
                self.assertIn("release_v4/SHA256SUMS.txt", names)
                self.assertIn("release_v4/video/master-film.mp4", names)

    def test_package_single_scene_delivery(self):
        dp = _load_packager()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src = self._create_single_scene_source(tmp_path)
            dest = tmp_path / "single_release"

            manifest = dp.package_delivery(src, dest, create_zip=False)

            self.assertEqual(manifest["package_type"], "single_scene")
            self.assertEqual(manifest["artifact_count"], 3)
            self.assertIsNone(manifest["zip_path"])
            self.assertTrue((dest / "video" / "final-sequence.mp4").is_file())
            self.assertTrue((dest / "subtitles" / "sequence-subtitles.srt").is_file())
            self.assertTrue((dest / "reports" / "render-report.json").is_file())

    def test_verify_delivery_package_pass_and_fail_cases(self):
        dp = _load_packager()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src = self._create_multi_scene_source(tmp_path)
            dest = tmp_path / "pkg"
            dp.package_delivery(src, dest, create_zip=False)

            # 1. Intact -> PASS
            res_ok = dp.verify_delivery_package(dest)
            self.assertEqual(res_ok["status"], "PASS")
            self.assertEqual(res_ok["checked_count"], 5)
            self.assertEqual(res_ok["missing"], [])
            self.assertEqual(res_ok["corrupted"], [])

            # 2. Tamper one file -> FAIL with corrupted
            (dest / "subtitles" / "master-subtitles.srt").write_text("TAMPERED", encoding="utf-8")
            res_corrupt = dp.verify_delivery_package(dest)
            self.assertEqual(res_corrupt["status"], "FAIL")
            self.assertEqual(res_corrupt["corrupted"], ["subtitles/master-subtitles.srt"])
            self.assertEqual(res_corrupt["missing"], [])

            # 3. Delete another file -> FAIL with both missing and corrupted
            (dest / "video" / "master-film.mp4").unlink()
            res_both = dp.verify_delivery_package(dest)
            self.assertEqual(res_both["status"], "FAIL")
            self.assertEqual(res_both["missing"], ["video/master-film.mp4"])
            self.assertEqual(res_both["corrupted"], ["subtitles/master-subtitles.srt"])

    def test_package_missing_source_raises(self):
        dp = _load_packager()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(dp.DeliveryPackageError):
                dp.package_delivery(Path(tmp) / "does_not_exist", Path(tmp) / "out")


class TestCliPackageCommand(unittest.TestCase):
    def test_cli_package_and_verify_pass_and_fail(self):
        import subprocess

        cli_path = REPO_ROOT / "cli.py"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src = tmp_path / "proj_out"
            src.mkdir()
            (src / "master-film.mp4").write_bytes(b"MP4_BYTES")
            (src / "master-subtitles.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
            (src / "project-report.json").write_text(json.dumps({"project_id": "P1"}), encoding="utf-8")
            dest = tmp_path / "pkg_out"

            # 1. cli.py package <src> --dest <dest> --zip
            res_pkg = subprocess.run(
                [sys.executable, str(cli_path), "package", str(src), "--dest", str(dest), "--zip"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_pkg.returncode, 0, res_pkg.stderr)
            self.assertTrue((dest / "delivery-manifest.json").is_file())
            self.assertTrue((tmp_path / "pkg_out.zip").is_file())

            # 2. cli.py package --verify <dest> -> PASS (exit 0)
            res_ver_ok = subprocess.run(
                [sys.executable, str(cli_path), "package", "--verify", str(dest)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_ver_ok.returncode, 0, res_ver_ok.stderr)
            self.assertIn("PASS", res_ver_ok.stdout)

            # 3. Tamper file -> cli.py package --verify <dest> -> FAIL (exit 1)
            (dest / "master-subtitles.srt" if (dest / "master-subtitles.srt").exists() else dest / "subtitles" / "master-subtitles.srt").write_text("HACKED", encoding="utf-8")
            res_ver_fail = subprocess.run(
                [sys.executable, str(cli_path), "package", "--verify", str(dest)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_ver_fail.returncode, 1)
            self.assertIn("FAIL", res_ver_fail.stdout + res_ver_fail.stderr)
            self.assertIn("subtitles/master-subtitles.srt", res_ver_fail.stdout + res_ver_fail.stderr)


if __name__ == "__main__":
    unittest.main()
