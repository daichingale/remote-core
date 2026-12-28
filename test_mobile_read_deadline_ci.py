"""Run the deterministic mobile browser reconnect regression from unittest."""

import os
from pathlib import Path
import shutil
import subprocess
import unittest


class MobileReadDeadlineCI(unittest.TestCase):
    def test_stalled_reads_and_revocation(self):
        node = shutil.which("node")
        if node is None:
            if os.environ.get("GITHUB_ACTIONS", "").lower() == "true":
                self.fail("Node.js is required for the mobile browser regression in CI")
            self.skipTest("Node.js is unavailable; run this regression with Node.js installed")

        root = Path(__file__).resolve().parent
        test = root / "tests" / "mobile_read_timeout.test.cjs"
        source = root / "mobile_view.py"
        result = subprocess.run(
            [node, str(test), str(source)],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
