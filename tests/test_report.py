import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class CommittedDocsTest(unittest.TestCase):
    def test_tables_match_committed_results(self):
        done = subprocess.run([sys.executable, "experiments/report.py", "--check"], cwd=ROOT,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
