"""news-sign refuses to sign when the commit would carry a personal git identity."""

from __future__ import annotations

import shutil
import subprocess
import unittest

import test_newssign as t  # module import: its tests are not collected twice


@unittest.skipUnless(shutil.which("minisign"), "minisign not installed")
class Identity(unittest.TestCase):
    setUp = t.Sign.setUp
    sign = t.Sign.sign

    def git_config(self, key: str, value: str) -> None:
        subprocess.run(["git", "-C", str(self.repo), "config", key, value], check=True)

    def refused(self) -> None:
        r = self.sign("--seckey", str(self.secrets / "k1.key"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("git identity", r.stderr)
        self.assertFalse((self.repo / "public/v1/feed.json").exists())
        self.assertFalse((self.repo / "public/v1/feed.json.minisig").exists())

    def test_personal_name_refused(self) -> None:
        self.git_config("user.name", "Jane Doe")
        self.refused()

    def test_host_email_refused(self) -> None:
        self.git_config("user.email", "jane@laptop.example.ts.net")
        self.refused()

    def test_xomtra_identity_signs(self) -> None:
        r = self.sign("--seckey", str(self.secrets / "k1.key"))
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
