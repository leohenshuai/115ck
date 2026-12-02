"""Offline scanner regressions using generated, deliberately synthetic credentials only.

Run: python3 -m unittest discover -s tests -p 'test_secret_scan.py'
No credential value (including fixture values) is included in assertion output.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCANNER = Path(__file__).resolve().parents[1] / "tools" / "check_secrets.py"


class SecretScanTests(unittest.TestCase):
    def scan(self, text, suffix=".py"):
        with tempfile.TemporaryDirectory() as root:
            Path(root, "fixture" + suffix).write_text(text, encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(SCANNER), root], capture_output=True,
                text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                timeout=10,
            )

    def test_assignment_json_and_python_dict(self):
        value = "0123456789abcdef" * 2  # Generated fixture, not a real key.
        cases = [
            ("assignment", 'tmdb_token = "{v}"', ".py"),
            ("single-quoted assignment", "TMDB_API_KEY = '{v}'", ".py"),
            ("JSON", '{{"tmdb_token":"{v}"}}', ".json"),
            ("JSON spacing", '{{ "tmdb_api_key" : "{v}" }}', ".json"),
            ("Python dict", "config = {{'tmdb_token': '{v}'}}", ".py"),
            ("generic API key", '{{"api-key": "{v}"}}', ".json"),
            ("uppercase hex", '{{"API_KEY": "{v}"}}', ".json"),
        ]
        for label, template, suffix in cases:
            with self.subTest(form=label):
                fixture = value.upper() if label == "uppercase hex" else value
                result = self.scan(template.format(v=fixture), suffix)
                self.assertTrue(result.returncode == 1, "synthetic credential was not blocked")
                self.assertTrue("fixture" + suffix + ":1:" in result.stdout,
                                "diagnostic missing location")
                self.assertTrue(fixture not in result.stdout + result.stderr,
                                "scanner disclosed fixture value")

    def test_placeholders_and_unrelated_fields_are_clean(self):
        value = "0123456789abcdef" * 2
        cases = [
            'tmdb_token = "placeholder"',
            '{"tmdb_token": ""}',
            'tmdb_token = "' + "0" * 31 + '"',
            'tmdb_token = "' + "0" * 33 + '"',
            'tmdb_token = "' + "g" * 32 + '"',
            '{"checksum": "' + value + '"}',
            'not_tmdb_token = "' + value + '"',
            'tmdb_token_backup = "' + value + '"',
            'SPT_... AT_...',
        ]
        for index, text in enumerate(cases):
            with self.subTest(case=index):
                result = self.scan(text)
                self.assertTrue(result.returncode == 0, "non-credential fixture was blocked")

    def test_wxpusher_patterns_remain_blocked_without_disclosure(self):
        for label, prefix in (("SPT", "SPT_"), ("AppToken", "AT_")):
            with self.subTest(kind=label):
                value = prefix + "syntheticfixture0" * 2
                result = self.scan('value = "' + value + '"')
                self.assertTrue(result.returncode == 1, "WxPusher fixture was not blocked")
                self.assertTrue(value not in result.stdout + result.stderr,
                                "scanner disclosed fixture value")


if __name__ == "__main__":
    unittest.main()
