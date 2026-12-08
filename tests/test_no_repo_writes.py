#!/usr/bin/env python3
"""Guard: running the suite in ``tests/`` must not modify or delete files already in the repo.

The suite runs inside a throwaway copy of the repo, so a failing guard never dirties the real one.
Scope: only the ``tests/`` directory (the one that overwrote pipeline/output/render-report.json).
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKIP_ENV = "AVP_INSIDE_WRITE_GUARD"  # set for the nested run so the guard does not recurse
IGNORED = (".git", ".venv", "__pycache__")


def _snapshot(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file() and not set(p.relative_to(root).parts) & set(IGNORED)
    }


@unittest.skipIf(os.environ.get(SKIP_ENV), "nested run of the write guard")
class TestSuiteDoesNotWriteIntoRepo(unittest.TestCase):
    def test_tests_dir_leaves_existing_files_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "repo"
            shutil.copytree(REPO_ROOT, copy, ignore=shutil.ignore_patterns(*IGNORED))
            before = _snapshot(copy)
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "tests"],
                cwd=copy,
                env={**os.environ, SKIP_ENV: "1"},
                capture_output=True,
                text=True,
                timeout=480,
                check=False,
            )
            # Without this the guard could pass simply because the nested suite never ran.
            self.assertEqual(proc.returncode, 0, msg=proc.stderr[-3000:])
            self.assertRegex(proc.stderr, r"Ran [1-9][0-9]+ tests")
            after = _snapshot(copy)

        changed = sorted(name for name, digest in before.items() if after.get(name) != digest)
        self.assertEqual(changed, [], "tests overwrote or deleted files that already exist in the repo")


if __name__ == "__main__":
    unittest.main()
