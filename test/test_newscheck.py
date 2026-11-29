"""Tests of scripts/newscheck.py with real minisign keys (generated per run)."""

from __future__ import annotations

import importlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from newsrepo import NOW, Layout, n

c = importlib.import_module("newscheck")  # after newsrepo put scripts/ on the path


def gen(folder: Path, name: str) -> Path:
    subprocess.run(
        ["minisign", "-G", "-W", "-f", "-p", str(folder / f"{name}.pub"), "-s", str(folder / f"{name}.key")],
        check=True,
        capture_output=True,
    )
    return folder / f"{name}.key"


class Repo(Layout):
    """The layout with pinned keys k1 and k2."""

    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("minisign"):
            raise unittest.SkipTest("minisign not installed")
        cls.secrets = Path(tempfile.mkdtemp())
        cls.k1 = gen(cls.secrets, "k1")
        cls.k2 = gen(cls.secrets, "k2")
        cls.other = gen(cls.secrets, "other")

    def setUp(self) -> None:
        super().setUp()
        for name in ("k1", "k2"):
            shutil.copy(self.secrets / f"{name}.pub", n.KEYS / f"{name}.pub")

    def sign(
        self,
        seq: int = 1,
        key: Path | None = None,
        comment: str | None = None,
        data: bytes | None = None,
        legacy: bool = False,
    ) -> None:
        n.FEED.write_bytes(data if data is not None else n.build_feed(seq, NOW))
        cmd = ["minisign", "-S", "-s", str(key or self.k1), "-m", str(n.FEED), "-x", str(n.SIGNATURE)]
        cmd += ["-t", comment or f"xomtra-news-v1 seq={seq}"] + (["-l"] if legacy else [])
        subprocess.run(cmd, check=True, capture_output=True)

    def verify(self) -> str:
        keys = c.pinned_keys()
        name, comment = c.verify_signature(n.FEED, n.SIGNATURE, keys)
        doc = c.parse(n.FEED.read_bytes())
        c.check_feed(doc, name, comment, NOW)
        c.compare_with_sources(doc)
        return name

    def refused(self, pattern: str) -> None:
        with self.assertRaisesRegex(n.NewsError, pattern):
            self.verify()


class Signature(Repo):
    def test_valid_file(self) -> None:
        self.sign()
        self.assertEqual(self.verify(), "k1")
        doc = json.loads(n.FEED.read_bytes())
        self.assertEqual(doc["latest"], {"stable": "0.12.0", "beta": "0.13.0-rc.1"})
        self.assertEqual(n.utc(doc["expires"]) - n.utc(doc["issued"]), timedelta(days=14))

    def test_key_not_pinned(self) -> None:
        self.sign(key=self.other)
        self.refused("not pinned")

    def test_changed_byte(self) -> None:
        self.sign()
        n.FEED.write_bytes(n.FEED.read_bytes().replace(b"Update now", b"Update n0w"))
        self.refused("minisign refused")

    def test_changed_trusted_comment(self) -> None:
        self.sign()
        lines = n.SIGNATURE.read_text().split("\n")
        lines[2] = "trusted comment: xomtra-news-v1 seq=2"
        n.SIGNATURE.write_text("\n".join(lines))
        self.refused("minisign refused")

    def test_legacy_format(self) -> None:
        self.sign(legacy=True)
        self.refused("prehashed")

    def test_wrong_domain_comment(self) -> None:
        self.sign(comment="other-channel seq=1")
        self.refused("trusted comment")

    def test_seq_differs_from_comment(self) -> None:
        self.sign(seq=1, comment="xomtra-news-v1 seq=7")
        self.refused("seq differs")

    def test_k1_cannot_revoke(self) -> None:
        self.sign(data=n.build_feed(1, NOW, revoke_k1=True))
        self.refused("only k2 may revoke")

    def test_k2_revokes_k1(self) -> None:
        self.sign(key=self.k2, data=n.build_feed(1, NOW, revoke_k1=True))
        self.assertEqual(self.verify(), "k2")

    def test_no_keys(self) -> None:
        self.sign()
        for p in n.KEYS.iterdir():
            p.unlink()
        self.refused("not pinned")


class Content(Repo):
    def doc(self, **change) -> bytes:
        doc = json.loads(n.build_feed(1, NOW))
        doc.update(change)
        return json.dumps(doc).encode()

    def test_expired(self) -> None:
        self.sign(
            data=self.doc(issued=n.stamp(NOW - timedelta(days=20)), expires=n.stamp(NOW - timedelta(days=6)))
        )
        self.refused("expired")

    def test_lifetime_over_14_days(self) -> None:
        self.sign(data=self.doc(expires=n.stamp(NOW + timedelta(days=15))))
        self.refused("14 days")

    def test_issued_in_future(self) -> None:
        self.sign(data=self.doc(issued=n.stamp(NOW + timedelta(minutes=10))))
        self.refused("future")

    def test_duplicate_keys(self) -> None:
        self.sign(
            data=n.build_feed(1, NOW).replace(
                b'{"type":"xomtra-news"', b'{"type":"xomtra-news","type":"xomtra-news"'
            )
        )
        self.refused("duplicate key")

    def test_nan(self) -> None:
        self.sign(data=n.build_feed(1, NOW).replace(b'"schema":1', b'"schema":NaN'))
        self.refused("constant")

    def test_unknown_field(self) -> None:
        self.sign(data=self.doc(extra=1))
        self.refused("feed fields")

    def test_too_large(self) -> None:
        self.sign(data=b" " * (n.MAX_FEED_BYTES + 1))
        self.refused("limit")

    def test_differs_from_sources(self) -> None:
        self.sign()
        (n.NEWS / "security-0-12-1" / "en.md").write_text(
            (n.NEWS / "security-0-12-1" / "en.md").read_text().replace("Update now", "Update later")
        )
        self.refused("differs from the sources")

    def test_release_added_needs_new_signature(self) -> None:
        self.sign()
        n.RELEASES.write_text("0.11.0\n0.12.0\n0.13.0\n")
        self.refused("latest")


class Preview(unittest.TestCase):
    def test_escapes_everything_but_allowed_links(self) -> None:
        out = c.render_text('<img src=x onerror=alert(1)> https://xomtra.com/a "q" https://evil.example/x')
        self.assertNotIn("<img", out)
        self.assertIn("&lt;img", out)
        self.assertIn('<a href="https://xomtra.com/a" rel="noopener noreferrer nofollow"', out)
        self.assertNotIn('href="https://evil.example', out)

    def test_lookalike_host_is_not_a_link(self) -> None:
        self.assertNotIn("<a", c.render_text("https://xomtra.com.evil.example/"))
        self.assertNotIn("<a", c.render_text("https://github.com/xomtra-evil/x"))


class ClientKeys(unittest.TestCase):
    def test_reads_pinned_keys(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "keys.py"
            p.write_text('X = 1\nPINNED_KEYS: dict[str, str] = {"k1": "RWQabc"}\n')
            self.assertEqual(c.client_keys(p), {"k1": "RWQabc"})
            self.assertEqual(c.client_keys(Path(d) / "missing.py"), {})


class Cli(Repo):
    """news-verify as CI calls it."""

    def run_verify(self, *args: str) -> int:
        from importlib.machinery import SourceFileLoader

        mod = SourceFileLoader("news_verify", str(n.ROOT / "scripts" / "news-verify")).load_module()
        old = sys.argv
        sys.argv = ["news-verify", *args]
        try:
            return mod.main()
        finally:
            sys.argv = old

    def client(self, keys: dict) -> str:
        path = self.root / "keys.py"
        path.write_text(f"PINNED_KEYS: dict[str, str] = {keys!r}\n")
        return str(path)

    def ours(self) -> dict:
        return {k: line for k, (_, line) in c.pinned_keys().items()}

    def test_ok_with_preview(self) -> None:
        self.sign()
        out = self.root / "preview"
        self.assertEqual(self.run_verify("--client-keys", self.client(self.ours()), "--preview", str(out)), 0)
        self.assertIn("Security update 0.12.1", (out / "index.html").read_text())

    def test_client_keys_differ(self) -> None:
        self.sign()
        keys = self.ours()
        keys["k1"] = keys["k2"]
        with self.assertRaisesRegex(n.NewsError, "differ from PINNED_KEYS"):
            self.run_verify("--client-keys", self.client(keys))

    def test_seq_must_grow(self) -> None:
        self.sign(seq=5)
        base = self.root / "base.json"
        base.write_bytes(n.build_feed(5, NOW - timedelta(days=1)))
        with self.assertRaisesRegex(n.NewsError, "must be higher than 5"):
            self.run_verify("--base-feed", str(base))
        base.write_bytes(n.build_feed(4, NOW - timedelta(days=1)))
        self.assertEqual(self.run_verify("--base-feed", str(base)), 0)

    def test_expires_soon(self) -> None:
        self.sign()
        with self.assertRaisesRegex(n.NewsError, "expires at"):
            self.run_verify("--fail-within-days", "15")

    def test_signature_without_feed_is_refused(self) -> None:
        self.sign()
        n.FEED.unlink()
        with self.assertRaisesRegex(n.NewsError, "together"):
            self.run_verify()

    def test_nothing_published(self) -> None:
        self.assertEqual(self.run_verify(), 0)


if __name__ == "__main__":
    unittest.main()
