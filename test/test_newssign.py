"""news-sign end to end, in a throwaway copy of the repository with throwaway keys."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EN = """title: Hello
severity: info
editions: addon
versions: >=0.1.0
published: 2026-11-01T00:00:00Z
expires: 2099-01-01T00:00:00Z
---
Hello.
"""


@unittest.skipUnless(shutil.which("minisign"), "minisign not installed")
class Sign(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(tempfile.mkdtemp())
        self.secrets = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "scripts", self.repo / "scripts")
        shutil.copy(ROOT / "releases.txt", self.repo / "releases.txt")
        (self.repo / "keys").mkdir()
        (self.repo / "news" / "hello").mkdir(parents=True)
        (self.repo / "news" / "hello" / "en.md").write_text(EN)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        for key, value in (("user.name", "xomtra"), ("user.email", "support@xomtra.com")):
            subprocess.run(["git", "-C", str(self.repo), "config", key, value], check=True)
        for name in ("k1", "k2"):
            subprocess.run(
                [
                    "minisign",
                    "-G",
                    "-W",
                    "-p",
                    str(self.repo / "keys" / f"{name}.pub"),
                    "-s",
                    str(self.secrets / f"{name}.key"),
                ],
                check=True,
                capture_output=True,
            )

    def sign(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        clean = {k: v for k, v in os.environ.items() if k not in ("CI", "GITHUB_ACTIONS")}
        return subprocess.run(
            [sys.executable, str(self.repo / "scripts" / "news-sign"), *args],
            capture_output=True,
            text=True,
            env={**clean, **(env or {})},
        )

    def feed(self) -> dict:
        return json.loads((self.repo / "public/v1/feed.json").read_bytes())

    def test_signs_and_increments_seq(self) -> None:
        r = self.sign("--seckey", str(self.secrets / "k1.key"))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(self.feed()["seq"], 1)
        sig = (self.repo / "public/v1/feed.json.minisig").read_text()
        self.assertIn("trusted comment: xomtra-news-v1 seq=1\n", sig)
        r = self.sign("--seckey", str(self.secrets / "k1.key"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.feed()["seq"], 2)

    def test_k2_revokes_k1(self) -> None:
        self.assertEqual(self.sign("--seckey", str(self.secrets / "k1.key")).returncode, 0)
        r = self.sign("--key", "k2", "--revoke-k1", "--seckey", str(self.secrets / "k2.key"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.feed()["revoked_keys"], ["k1"])
        self.assertEqual(self.feed()["seq"], 2)

    def test_revocation_is_kept(self) -> None:
        k2 = ("--key", "k2", "--seckey", str(self.secrets / "k2.key"))
        self.assertEqual(self.sign(*k2, "--revoke-k1").returncode, 0)
        r = self.sign("--seckey", str(self.secrets / "k1.key"))
        self.assertIn("k1 is revoked", r.stderr)
        self.assertEqual(self.feed()["seq"], 1)
        self.assertEqual(self.sign(*k2).returncode, 0)  # without --revoke-k1
        self.assertEqual(self.feed()["revoked_keys"], ["k1"])
        self.assertEqual(self.feed()["seq"], 2)

    def test_k1_cannot_revoke(self) -> None:
        r = self.sign("--revoke-k1", "--seckey", str(self.secrets / "k1.key"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("only k2", r.stderr)

    def test_refused_in_ci(self) -> None:
        r = self.sign("--seckey", str(self.secrets / "k1.key"), env={"CI": "true"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("never runs in CI", r.stderr)
        self.assertFalse((self.repo / "public/v1/feed.json").exists())

    def test_key_inside_repository_refused(self) -> None:
        inside = self.repo / "k1.key"
        shutil.copy(self.secrets / "k1.key", inside)
        r = self.sign("--seckey", str(inside))
        self.assertIn("inside the repository", r.stderr)

    def test_unpinned_key_restores_previous_files(self) -> None:
        self.assertEqual(self.sign("--seckey", str(self.secrets / "k1.key")).returncode, 0)
        before = (self.repo / "public/v1/feed.json").read_bytes()
        subprocess.run(
            ["minisign", "-G", "-W", "-p", str(self.secrets / "x.pub"), "-s", str(self.secrets / "x.key")],
            check=True,
            capture_output=True,
        )
        r = self.sign("--seckey", str(self.secrets / "x.key"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("restored", r.stderr)
        self.assertEqual((self.repo / "public/v1/feed.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
