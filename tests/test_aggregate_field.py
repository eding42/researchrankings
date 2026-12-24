"""Unit tests for --field parameterization in pipeline/aggregate.py and pipeline/split.py."""

import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestAggregateFieldCLI(unittest.TestCase):
    def test_aggregate_scoped_run_rejects_default_output_for_field(self):
        # ECE default output protection
        res_ece = subprocess.run(
            [sys.executable, str(ROOT / "pipeline/aggregate.py"), "--field", "ece", "--venue", "jssc"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(res_ece.returncode, 0)
        self.assertIn("Scoped runs require --out pointing outside site/data", res_ece.stderr)

        # Earth & Space default output protection
        res_earth = subprocess.run(
            [sys.executable, str(ROOT / "pipeline/aggregate.py"), "--field", "earth-space", "--venue", "apj"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(res_earth.returncode, 0)
        self.assertIn("Scoped runs require --out pointing outside site/earth-space/data", res_earth.stderr)

        # Biology default output protection
        res_bio = subprocess.run(
            [sys.executable, str(ROOT / "pipeline/aggregate.py"), "--field", "biology", "--venue", "cell"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(res_bio.returncode, 0)
        self.assertIn("Scoped runs require --out pointing outside data/biosciences_aggregates", res_bio.stderr)


if __name__ == "__main__":
    unittest.main()
