"""Negative tests of signing and deployment (ADR 075 §4, §14 point 3), written from the
ADR by a different session than the author of the code (ADR 104).

What must hold: CI never signs and never holds a private key; the deployment runs only
from main, only through the environment `production`, and only after the signed file
has been verified again; news-sign refuses to run in CI and refuses key files in the
repository or in synced folders.

The workflow checks read the YAML as text on purpose: no PyYAML on the runner, and a
reviewer can see exactly which line a rule looks at.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
# Built from two parts so that this file itself does not contain the mark it looks for.
SECRET_KEY_MARK = "minisign encrypted " + "secret key"


def workflow(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def code_lines(text: str) -> list[str]:
    """Lines without YAML comments (a comment may explain a rule without breaking it)."""
    return [re.sub(r"(^|\s)#.*$", "", line) for line in text.splitlines()]


def steps(text: str) -> list[str]:
    """The raw text of each step of the only job, in order."""
    body = text.split("    steps:\n", 1)[1]
    return ["      - " + s for s in re.split(r"^      - ", body, flags=re.MULTILINE)[1:]]


class AllWorkflows(unittest.TestCase):
    def test_no_workflow_signs_or_touches_a_private_key(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            text = "\n".join(code_lines(path.read_text()))
            with self.subTest(workflow=path.name):
                self.assertNotRegex(text, r"news-sign")
                self.assertNotRegex(text, r"minisign\s+(-\w+\s+)*-S\b")
                self.assertNotRegex(text, r"minisign\s+(-\w+\s+)*-G\b")
                self.assertNotRegex(text, r"(?i)secrets\.[A-Z0-9_]*(MINISIGN|SIGN|SECKEY|PRIVATE|NEWS_KEY|K1|K2|PASSWORD)")
                self.assertNotIn(SECRET_KEY_MARK, text)

    def test_no_privileged_triggers(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            text = "\n".join(code_lines(path.read_text()))
            with self.subTest(workflow=path.name):
                for trigger in ("pull_request_target", "workflow_run", "issue_comment", "repository_dispatch"):
                    self.assertNotIn(trigger, text)

    def test_read_only_token_and_no_persisted_credentials(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            text = path.read_text()
            with self.subTest(workflow=path.name):
                self.assertRegex(text, r"(?m)^permissions: \{\}$")
                grants = re.findall(r"(?m)^\s+([a-z-]+): (write|read)$", text)
                self.assertTrue(all(g == ("contents", "read") for g in grants), grants)
                self.assertNotIn("write-all", text)
                checkouts = text.count("uses: actions/checkout@")
                self.assertEqual(text.count("persist-credentials: false"), checkouts)

    def test_only_deploy_sees_secrets(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            used = set(re.findall(r"secrets\.([A-Za-z0-9_]+)", "\n".join(code_lines(path.read_text()))))
            with self.subTest(workflow=path.name):
                if path.name == "deploy.yml":
                    self.assertEqual(used, {"CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"})
                else:
                    self.assertEqual(used, set())
                    self.assertNotIn("environment:", path.read_text())

    def test_actions_are_pinned_by_sha(self) -> None:
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            for ref in re.findall(r"uses: (\S+)", path.read_text()):
                with self.subTest(workflow=path.name, ref=ref):
                    self.assertRegex(ref, r"@[0-9a-f]{40}$")


class Deploy(unittest.TestCase):
    text = workflow("deploy.yml")

    def test_runs_only_from_main(self) -> None:
        on = self.text.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
        triggers = re.findall(r"(?m)^  ([a-z_]+):", on)
        self.assertEqual(sorted(triggers), ["push", "workflow_dispatch"])
        self.assertRegex(on, r"(?m)^    branches: \[main\]$")
        for bad in ("tags:", "branches-ignore:", "pull_request"):
            self.assertNotIn(bad, on)
        # workflow_dispatch can name any branch: the job must check the ref itself
        self.assertIn("if: github.ref == 'refs/heads/main'", self.text)

    def test_runs_only_through_the_environment_production(self) -> None:
        self.assertEqual(re.findall(r"(?m)^    environment: (\S+)$", self.text), ["production"])
        jobs = re.findall(r"(?m)^  ([a-z][a-z0-9_-]*):$", self.text.split("\njobs:\n", 1)[1])
        self.assertEqual(jobs, ["deploy"])  # no second job that could deploy without it

    def test_secrets_only_on_the_cloudflare_steps(self) -> None:
        all_steps = steps(self.text)
        with_secrets = [s for s in all_steps if "secrets." in s]
        self.assertTrue(with_secrets)
        for s in with_secrets:
            self.assertRegex(s, r"run: npx wrangler (d1 migrations apply xomtra-news --remote|deploy)\n")
        # never at job or workflow level, where npm ci and the tests would see them
        head = self.text.split("    steps:\n", 1)[0]
        self.assertNotIn("secrets.", head)

    def test_verifies_before_anything_with_secrets(self) -> None:
        all_steps = steps(self.text)
        verify = next(i for i, s in enumerate(all_steps) if "scripts/news-verify" in s)
        first_secret = next(i for i, s in enumerate(all_steps) if "secrets." in s)
        self.assertLess(verify, first_secret)
        self.assertIn("--client-keys client/packages/hacore/src/hacore/news/keys.py", all_steps[verify])
        for name in ("npm test", "npm run check"):
            idx = next(i for i, s in enumerate(all_steps) if f"run: {name}" in s)
            self.assertLess(idx, first_secret, name)

    def test_client_keys_come_from_xomtra_default_branch(self) -> None:
        block = self.text.split("repository: xomtra/xomtra", 1)[1].split("      - ", 1)[0]
        self.assertNotIn("ref:", block)  # not a branch the PR could choose

    def test_does_not_turn_logs_on_or_tail(self) -> None:
        text = "\n".join(code_lines(self.text))
        for bad in ("wrangler tail", "--logpush", "observability", "--var", "secret put", "--env "):
            self.assertNotIn(bad, text)


class NoPrivateKeyInTheRepo(unittest.TestCase):
    def test_no_tracked_file_is_a_minisign_secret_key(self) -> None:
        files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True)
        names = [n for n in files.stdout.decode().split("\0") if n]
        if not names:
            self.skipTest("not a git checkout")
        for name in names:
            path = ROOT / name
            with self.subTest(file=name):
                self.assertFalse(name.endswith((".key", ".sec", ".seckey")))
                if name.startswith("keys/"):
                    self.assertRegex(name, r"^keys/(k1\.pub|k2\.pub|README\.md)$")
                if path.is_file() and path.stat().st_size < 1_000_000:
                    self.assertNotIn(SECRET_KEY_MARK, path.read_text(errors="replace"))

    def test_gitignore_keeps_key_files_out(self) -> None:
        ignored = subprocess.run(
            ["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", "xomtra-news-k1.key"], capture_output=True
        )
        self.assertEqual(ignored.returncode, 0, ".gitignore should list *.key")


@unittest.skipUnless(shutil.which("minisign"), "minisign not installed")
class SignRefusals(unittest.TestCase):
    """news-sign in a throwaway copy of the repository with throwaway keys."""

    def setUp(self) -> None:
        self.repo = Path(tempfile.mkdtemp())
        self.home = Path(tempfile.mkdtemp())
        self.secrets = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "scripts", self.repo / "scripts")
        shutil.copy(ROOT / "releases.txt", self.repo / "releases.txt")
        (self.repo / "keys").mkdir()
        (self.repo / "news" / "hello").mkdir(parents=True)
        (self.repo / "news" / "hello" / "en.md").write_text(
            "title: Hello\nseverity: info\neditions: addon\nversions: >=0.1.0\n"
            "published: 2026-11-01T00:00:00Z\nexpires: 2099-01-01T00:00:00Z\n---\nHello.\n"
        )
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        for key, value in (("user.name", "xomtra"), ("user.email", "support@xomtra.com")):
            subprocess.run(["git", "-C", str(self.repo), "config", key, value], check=True)
        for name in ("k1", "k2"):
            subprocess.run(
                ["minisign", "-G", "-W", "-p", str(self.repo / "keys" / f"{name}.pub"), "-s", str(self.secrets / f"{name}.key")],
                check=True,
                capture_output=True,
            )

    def sign(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        clean = {k: v for k, v in os.environ.items() if k not in ("CI", "GITHUB_ACTIONS")}
        return subprocess.run(
            [sys.executable, str(self.repo / "scripts" / "news-sign"), *args],
            capture_output=True,
            text=True,
            env={**clean, "HOME": str(self.home), **(env or {})},
        )

    def assert_nothing_signed(self, r: subprocess.CompletedProcess) -> None:
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertFalse((self.repo / "public/v1/feed.json.minisig").exists())

    def test_refused_under_any_ci_variable(self) -> None:
        for env in ({"GITHUB_ACTIONS": "true"}, {"CI": "1"}, {"CI": "false"}):
            with self.subTest(env=env):
                self.assert_nothing_signed(self.sign("--seckey", str(self.secrets / "k1.key"), env=env))

    def test_key_reached_through_a_symlink_into_the_repo(self) -> None:
        inside = self.repo / "scripts" / "k1.key"
        shutil.copy(self.secrets / "k1.key", inside)
        link = self.secrets / "link.key"
        link.symlink_to(inside)
        r = self.sign("--seckey", str(link))
        self.assert_nothing_signed(r)
        self.assertIn("inside the repository", r.stderr)

    def test_key_in_synced_folders(self) -> None:
        for folder in ("Library/Mobile Documents/com~apple~CloudDocs", "Library/CloudStorage/OneDrive", "Dropbox", "Google Drive"):
            target = self.home / folder / "k1.key"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.secrets / "k1.key", target)
            with self.subTest(folder=folder):
                r = self.sign("--seckey", str(target))
                self.assert_nothing_signed(r)
                self.assertIn("synced folder", r.stderr)

    def test_missing_key_and_wrong_revocation(self) -> None:
        self.assert_nothing_signed(self.sign("--seckey", str(self.secrets / "none.key")))
        self.assert_nothing_signed(self.sign("--key", "k1", "--revoke-k1", "--seckey", str(self.secrets / "k1.key")))
        self.assert_nothing_signed(self.sign("--key", "k3", "--seckey", str(self.secrets / "k1.key")))

    def test_signing_leaves_no_secret_in_the_repository(self) -> None:
        r = self.sign("--seckey", str(self.secrets / "k1.key"))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        secret_line = (self.secrets / "k1.key").read_text().splitlines()[1]
        for path in self.repo.rglob("*"):
            if path.is_file() and ".git" not in path.parts:
                with self.subTest(file=str(path.relative_to(self.repo))):
                    text = path.read_text(errors="replace")
                    self.assertNotIn(secret_line, text)
                    self.assertNotIn(SECRET_KEY_MARK, text)
        self.assertNotIn(secret_line, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
