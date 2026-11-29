"""news-verify against the file on the base branch: no removal, revocation kept."""

from __future__ import annotations

import unittest
from datetime import timedelta

from newsrepo import NOW, n
import test_newscheck as t  # module import: its tests are not collected twice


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


if __name__ == "__main__":
    unittest.main()
