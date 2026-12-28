"""The version and licence are written in several places; they must agree."""
import pathlib
import re
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class MetadataTest(unittest.TestCase):
    def test_version_and_licence_agree(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
        citation = (ROOT / "CITATION.cff").read_text()
        self.assertIn(f"version: {project['version']}\n", citation)
        self.assertIn(f"license: {project['license']}\n", citation)
        self.assertIn(f'licenses="{project["license"]}"', (ROOT / "Dockerfile").read_text())
        licence = (ROOT / "LICENSE").read_text()
        self.assertTrue(re.search(r"Apache License\s+Version 2\.0", licence))


if __name__ == "__main__":
    unittest.main()
