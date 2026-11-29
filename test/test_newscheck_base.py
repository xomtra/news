"""news-verify against the file on the base branch: no removal, revocation kept."""

from __future__ import annotations

import unittest
from datetime import timedelta

from newsrepo import NOW, n
import test_newscheck as t  # module import: its tests are not collected twice

c = t.c


class BaseFile(t.Repo):
    run_verify = t.Cli.run_verify

    def base(self, **kwargs) -> str:
        path = self.root / "base.json"
        path.write_bytes(n.build_feed(5, NOW - timedelta(days=1), **kwargs))
        return str(path)

    def test_published_file_cannot_be_removed(self) -> None:
        base = self.base()
        with self.assertRaisesRegex(n.NewsError, "cannot be removed"):
            self.run_verify("--base-feed", base)
        self.sign(seq=6)
        n.FEED.unlink()  # the signature alone is no better
        with self.assertRaisesRegex(n.NewsError, "cannot be removed"):
            self.run_verify("--base-feed", base)

    def test_revocation_is_kept(self) -> None:
        base = self.base(revoke_k1=True)
        self.sign(seq=6)  # k1, without revoked_keys
        with self.assertRaisesRegex(n.NewsError, "k1 is revoked"):
            self.run_verify("--base-feed", base)
        self.sign(seq=6, key=self.k2)  # k2, but the revocation dropped
        with self.assertRaisesRegex(n.NewsError, "k1 is revoked"):
            self.run_verify("--base-feed", base)
        self.sign(seq=6, key=self.k2, data=n.build_feed(6, NOW, revoke_k1=True))
        self.assertEqual(self.run_verify("--base-feed", base), 0)


class EmptyKeys(t.Repo):
    run_verify = t.Cli.run_verify

    def test_no_keys_yet_skips_the_client_comparison(self) -> None:
        for p in n.KEYS.iterdir():
            p.unlink()
        client = self.root / "keys.py"
        client.write_text('PINNED_KEYS = MappingProxyType({"k1": "RWQa", "k2": "RWQb"})\n')
        self.assertEqual(self.run_verify("--client-keys", str(client)), 0)

    def test_no_keys_but_a_signed_file_is_refused(self) -> None:
        self.sign()
        for p in n.KEYS.iterdir():
            p.unlink()
        client = self.root / "keys.py"
        client.write_text('PINNED_KEYS = MappingProxyType({"k1": "RWQa", "k2": "RWQb"})\n')
        with self.assertRaisesRegex(n.NewsError, "no k1.pub or k2.pub"):
            self.run_verify("--client-keys", str(client))


class MalformedSignature(unittest.TestCase):
    def test_not_ascii_or_not_base64_is_a_clear_error(self) -> None:
        for bad in (b"untrusted comment: x\n\xff\xfe\ntrusted comment: y\nz\n", b"a\n!!!\nc\nd\n"):
            with self.assertRaisesRegex(n.NewsError, "not a minisign signature"):
                c.signature_info(bad)


class ClientKeysForm(unittest.TestCase):
    """keys.py in xomtra wraps the literal read-only; only that one wrapper is accepted."""

    def read(self, text: str) -> dict:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "keys.py"
            path.write_text(text)
            return c.client_keys(path)

    def test_mapping_proxy_of_a_literal(self) -> None:
        text = 'PINNED_KEYS: Mapping[str, str] = MappingProxyType(\n    {"k1": "RWQa", "k2": "RWQb"}\n)\n'
        self.assertEqual(self.read(text), {"k1": "RWQa", "k2": "RWQb"})

    def test_other_wrappers_fail_closed(self) -> None:
        for text in (
            "PINNED_KEYS = MappingProxyType(dict(k1='x'))\n",
            "PINNED_KEYS = MappingProxyType({'k1': 'x'}, extra)\n",
            "PINNED_KEYS = Other({'k1': 'x'})\n",
            "PINNED_KEYS = MappingProxyType({'k1': load()})\n",
            "PINNED_KEYS = {'k1': 1}\n",
        ):
            with self.subTest(text=text):
                with self.assertRaises(n.NewsError):
                    self.read(text)


if __name__ == "__main__":
    unittest.main()
