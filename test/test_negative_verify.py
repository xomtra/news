"""Negative tests of news-verify (ADR 075 §3, §4, §14), written from the ADR by a
different session than the author of the code (ADR 104).

Each test tries to get a file past CI that a client must refuse: a foreign key, an
unsigned or forged file, a lower seq, keys/ that differ from the client's PINNED_KEYS.

`expectedFailure` marks a known finding: the test fails today on purpose, and an
unexpected success fails the run, so the marker goes in the same PR as the fix.
"""

from __future__ import annotations

import base64
import html
import importlib
import json
import re
import shutil
import sys
import tempfile
import unittest
from datetime import timedelta
from importlib.machinery import SourceFileLoader
from pathlib import Path

from newsrepo import NOW, n

base = importlib.import_module("test_newscheck")
c = importlib.import_module("newscheck")


class Negative(base.Repo):
    """Real minisign keys k1, k2 (pinned) and `other` (not pinned)."""

    def run_verify(self, *args: str) -> int:
        mod = SourceFileLoader("news_verify_neg", str(n.ROOT / "scripts" / "news-verify")).load_module()
        old = sys.argv
        sys.argv = ["news-verify", *args]
        try:
            return mod.main()
        finally:
            sys.argv = old

    def client(self, keys: dict | None = None, text: str | None = None) -> str:
        path = self.root / "client-keys.py"
        if text is None:
            keys = self.ours() if keys is None else keys
            text = f"PINNED_KEYS: dict[str, str] = {keys!r}\n"
        path.write_text(text)
        return str(path)

    def ours(self) -> dict:
        return {k: line for k, (_, line) in c.pinned_keys().items()}

    def feed(self, **change) -> bytes:
        doc = json.loads(n.build_feed(change.pop("seq", 1), NOW))
        doc.update(change)
        return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"

    def sig_lines(self) -> list[str]:
        return n.SIGNATURE.read_text().split("\n")

    def write_sig_lines(self, lines: list[str]) -> None:
        n.SIGNATURE.write_text("\n".join(lines))

    def refused_cli(self, *args: str) -> None:
        """Any exception or a non-zero exit is a refusal; returning 0 is not."""
        try:
            code = self.run_verify(*args)
        except Exception:  # noqa: BLE001 - fail closed is what is tested
            return
        self.assertNotEqual(code, 0, "news-verify accepted it")


class ForeignKey(Negative):
    def test_foreign_key_with_the_key_id_of_k1(self) -> None:
        """An attacker copies k1's key id into a signature made with their own key."""
        self.sign(key=self.other)
        lines = self.sig_lines()
        raw = bytearray(base64.b64decode(lines[1]))
        k1_id = c.pinned_keys()["k1"][0]
        raw[2:10] = k1_id
        lines[1] = base64.b64encode(bytes(raw)).decode()
        self.write_sig_lines(lines)
        self.refused("minisign refused")

    def test_foreign_key_put_into_keys(self) -> None:
        """A PR swaps keys/k1.pub for the attacker's key and signs with it."""
        real = self.client()
        shutil.copy(self.secrets / "other.pub", n.KEYS / "k1.pub")
        self.sign(key=self.other)
        self.verify()  # inside the repo alone it looks fine ...
        with self.assertRaisesRegex(n.NewsError, "differ from PINNED_KEYS"):
            self.run_verify("--client-keys", real)  # ... the client's keys stop it

    def test_foreign_key_added_as_k2(self) -> None:
        real = self.client()
        shutil.copy(self.secrets / "other.pub", n.KEYS / "k2.pub")
        self.sign(key=self.k1)
        with self.assertRaisesRegex(n.NewsError, "differ from PINNED_KEYS"):
            self.run_verify("--client-keys", real)

    def test_key_file_with_extra_lines_or_wrong_algorithm(self) -> None:
        text = (n.KEYS / "k1.pub").read_text()
        for bad in [text + "extra\n", "untrusted comment: x\n" + base64.b64encode(b"Xx" + bytes(40)).decode() + "\n"]:
            (n.KEYS / "k1.pub").write_text(bad)
            with self.assertRaises(n.NewsError):
                c.pinned_keys()


class Unsigned(Negative):
    def test_feed_without_signature(self) -> None:
        n.FEED.write_bytes(n.build_feed(1, NOW))
        with self.assertRaisesRegex(n.NewsError, "together"):
            self.run_verify()

    def test_empty_truncated_or_padded_signature(self) -> None:
        self.sign()
        good = self.sig_lines()
        for lines in [
            [""],
            good[:2],
            good[:3],
            good + ["extra line"],
            [good[0], good[1][:-4], good[2], good[3]],
        ]:
            self.write_sig_lines(lines)
            self.refused_cli()

    def test_crlf_signature(self) -> None:
        self.sign()
        n.SIGNATURE.write_bytes(n.SIGNATURE.read_bytes().replace(b"\n", b"\r\n"))
        self.refused_cli()

    def test_non_ascii_signature_fails_closed(self) -> None:
        self.sign()
        n.SIGNATURE.write_bytes(n.SIGNATURE.read_bytes() + chr(0xE9).encode())
        self.refused_cli()

    def test_valid_signature_of_another_file(self) -> None:
        self.sign(seq=1)
        sig = n.SIGNATURE.read_bytes()
        self.sign(seq=2)
        n.SIGNATURE.write_bytes(sig)  # seq 1's signature next to seq 2's file
        self.refused("minisign refused|seq differs")

    def test_signature_moved_between_trusted_comments(self) -> None:
        """Global signature: the trusted comment of another valid signature cannot be grafted."""
        self.sign(seq=1)
        one = self.sig_lines()
        self.sign(seq=2)
        two = self.sig_lines()
        self.write_sig_lines([two[0], two[1], one[2], two[3]])
        self.refused("minisign refused")

    def test_bytes_appended_after_the_signed_json(self) -> None:
        self.sign()
        n.FEED.write_bytes(n.FEED.read_bytes() + b"{}")
        self.refused("minisign refused")


class Forged(Negative):
    """Validly signed by k1, but a client must still refuse the content."""

    def test_trusted_comment_variants(self) -> None:
        for comment in [
            "xomtra-news-v1 seq=01",
            "xomtra-news-v1 seq=0",
            "xomtra-news-v1 seq=1x",
            "xomtra-news-v1  seq=1",
            "xomtra-news-v1\tseq=1",
            "xomtra-news-v2 seq=1",
            "XOMTRA-NEWS-V1 seq=1",
            " xomtra-news-v1 seq=1",
            "prefix xomtra-news-v1 seq=1",
        ]:
            self.sign(seq=1, comment=comment)
            with self.subTest(comment=comment):
                self.refused("trusted comment|seq differs")

    def test_seq_and_schema_types(self) -> None:
        for change, pattern in [
            ({"seq": True}, "seq differs"),
            ({"schema": True}, "schema 1"),
            ({"schema": 2}, "schema 1"),
            ({"type": "xomtra-other"}, "type must be"),
            ({"seq": 1.0}, "seq differs"),
        ]:
            self.sign(seq=1, data=self.feed(**change))
            with self.subTest(change=change):
                self.refused(pattern)

    def test_json_tricks(self) -> None:
        good = n.build_feed(1, NOW)
        nested_dup = good.replace(b'"severity":', b'"severity":"info","severity":', 1)
        self.assertNotEqual(nested_dup, good)
        for data, pattern in [
            (b"\xef\xbb\xbf" + good, "strict UTF-8 JSON"),
            (good.rstrip(b"\n") + b"[]", "strict UTF-8 JSON"),
            (good.replace(b'"schema":1', b'"schema":-Infinity'), "constant"),
            (nested_dup, "duplicate key"),
            (b"\xff" + good, "strict UTF-8 JSON"),
            (b"[]", "not a JSON object"),
        ]:
            self.sign(seq=1, data=data)
            with self.subTest(data=data[:40]):
                self.refused(pattern)

    def test_revocation_rules(self) -> None:
        for revoked in (["k2"], ["k1", "k2"], "k1", ["k1", "k1"], []):
            self.sign(key=self.k2, data=self.feed(revoked_keys=revoked))
            with self.subTest(revoked=revoked):
                if revoked == []:
                    self.verify()  # empty list revokes nothing
                else:
                    self.refused("only k2 may revoke")

    def test_content_not_from_the_sources(self) -> None:
        doc = json.loads(n.build_feed(1, NOW))
        doc["items"][0]["body_md"]["en"] = "<img src=x onerror=alert(1)>"
        self.sign(seq=1, data=json.dumps(doc).encode())
        self.refused("differs from the sources")

    def test_lifetime_edges(self) -> None:
        for change in [
            {"issued": n.stamp(NOW + timedelta(minutes=6))},
            {"expires": n.stamp(NOW - timedelta(seconds=1))},
            {"expires": n.stamp(NOW + timedelta(days=14, seconds=1))},
            {"expires": n.stamp(NOW + timedelta(days=1)).replace("Z", "+00:00")},
        ]:
            self.sign(seq=1, data=self.feed(**change))
            with self.subTest(change=change):
                with self.assertRaises(n.NewsError):
                    self.verify()


class SeqGrowth(Negative):
    def base_file(self, data: bytes) -> str:
        path = self.root / "base-feed.json"
        path.write_bytes(data)
        return str(path)

    def test_lower_or_equal_seq_refused(self) -> None:
        for base_seq in (5, 6, 1000):
            self.sign(seq=5)
            with self.subTest(base_seq=base_seq):
                with self.assertRaisesRegex(n.NewsError, "must be higher"):
                    self.run_verify("--base-feed", self.base_file(n.build_feed(base_seq, NOW - timedelta(days=1))))

    def test_lower_seq_with_the_other_key_refused(self) -> None:
        """Switching to k2 does not reset seq in CI (stricter than the client, per key)."""
        self.sign(seq=3, key=self.k2)
        with self.assertRaisesRegex(n.NewsError, "must be higher"):
            self.run_verify("--base-feed", self.base_file(n.build_feed(9, NOW - timedelta(days=1))))

    def test_unreadable_base_refused(self) -> None:
        self.sign(seq=5)
        for data in (b"garbage", b'{"seq":"4"}', b"[]"):
            with self.subTest(data=data):
                self.refused_cli("--base-feed", self.base_file(data))

    def test_removing_the_signed_file_is_refused(self) -> None:
        """A PR that deletes feed.json and its signature must not pass: the next deployment
        would serve 503, a freeze through CI (ADR 075 T3). Fixed in #5 (review)."""
        base_feed = self.base_file(n.build_feed(5, NOW - timedelta(days=1)))
        self.refused_cli("--base-feed", base_feed)

    def test_k1_after_revocation_on_base_is_refused(self) -> None:
        """The base file (signed by k2) revokes k1, the PR signs again with k1 and a higher
        seq. Clients store the revocation for good and refuse it (§3), so CI must too.
        Fixed in #5 (review)."""
        self.sign(seq=2, key=self.k2, data=self.feed(seq=2, revoked_keys=["k1"]))
        base_feed = self.base_file(n.FEED.read_bytes())
        self.sign(seq=3, key=self.k1)
        self.refused_cli("--base-feed", base_feed)


class ClientKeys(Negative):
    def test_client_has_fewer_more_or_other_keys(self) -> None:
        self.sign()
        ours = self.ours()
        for keys in (
            {"k1": ours["k1"]},
            {**ours, "k3": ours["k1"]},
            {"k1": ours["k2"], "k2": ours["k1"]},
            {"k1": ours["k1"] + " ", "k2": ours["k2"]},
            {},
        ):
            with self.subTest(keys=list(keys)):
                with self.assertRaisesRegex(n.NewsError, "differ from PINNED_KEYS"):
                    self.run_verify("--client-keys", self.client(keys))

    def test_missing_client_file_fails_closed(self) -> None:
        self.sign()
        with self.assertRaisesRegex(n.NewsError, "differ from PINNED_KEYS"):
            self.run_verify("--client-keys", str(self.root / "not-there.py"))

    def test_client_file_without_a_literal_dict_fails_closed(self) -> None:
        self.sign()
        for text in (
            "PINNED_KEYS = dict(k1='x')\n",
            "PINNED_KEYS = load()\n",
            "PINNED_KEYS = ['k1']\n",
            "OTHER = {}\n",
            "PINNED_KEYS = {\n",
        ):
            with self.subTest(text=text):
                self.refused_cli("--client-keys", self.client(text=text))

    def test_keys_removed_from_the_repo_with_a_signed_file(self) -> None:
        self.sign()
        for p in n.KEYS.iterdir():
            p.unlink()
        self.refused_cli("--client-keys", self.client({}))


class Preview(Negative):
    def test_dot_segments_do_not_leave_the_allowlist(self) -> None:
        """A browser resolves https://github.com/xomtra/../evil/repo to github.com/evil/repo,
        so dot segments, also percent-encoded, are not links. Fixed in #4 (review)."""
        for url in (
            "https://github.com/xomtra/../evil/repo",
            "https://github.com/xomtra/./../evil",
            "https://github.com/xomtra/%2e%2e/evil",
            "https://github.com/xomtra/%2E%2E/evil",
            "https://github.com/xomtra/.%2e/evil",
            "https://xomtra.com/a/../../x",
        ):
            with self.subTest(url=url):
                self.assertIsNone(n.ALLOWED_LINK.fullmatch(url))
                self.assertNotIn("<a ", c.render_text(f"see {url} now"))
        self.assertTrue(n.ALLOWED_LINK.fullmatch("https://github.com/xomtra/xomtra/releases"))

    def test_lookalike_links_stay_text(self) -> None:
        for url in (
            "https://xomtra.com.evil.example/x",
            "https://xomtra.com@evil.example/",
            "https://github.com/xomtra-evil/x",
            "https://evil.example/?u=https://xomtra.com",
            "http://xomtra.com/",
            "javascript:alert(1)//https://xomtra.com",
        ):
            with self.subTest(url=url):
                out = c.render_text(f"see {url} now")
                for href in re.findall(r'href="([^"]*)"', out):
                    self.assertTrue(n.ALLOWED_LINK.fullmatch(html.unescape(href)), href)
                    self.assertNotIn("evil", href)

    def test_preview_escapes_quotes_in_allowed_links(self) -> None:
        out = c.render_text('https://xomtra.com/"onmouseover="alert(1)')
        self.assertNotIn('"onmouseover', out)


if __name__ == "__main__":
    unittest.main()
