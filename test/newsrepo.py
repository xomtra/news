"""Shared test layout: a throwaway repository that newslib's paths point into."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import newslib as n  # noqa: E402

NOW = datetime.now(timezone.utc).replace(microsecond=0)
EN = """title: Security update 0.12.1
severity: security
editions: addon, compose
versions: >=0.10.0,<0.12.1
published: {published}
expires: {expires}
---
Update now. Details: https://github.com/xomtra/xomtra/security/advisories
"""


class Layout(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        for attr, rel in [("NEWS", "news"), ("KEYS", "keys")]:
            (self.root / rel).mkdir()
            setattr(n, attr, self.root / rel)
        (self.root / "public/v1").mkdir(parents=True)
        n.FEED = self.root / "public/v1/feed.json"
        n.SIGNATURE = self.root / "public/v1/feed.json.minisig"
        n.RELEASES = self.root / "releases.txt"
        n.RELEASES.write_text("0.11.0\n0.12.0\n0.13.0-rc.1\n")
        self.item("security-0-12-1")

    def item(self, ident: str, en: str | None = None, **langs: str) -> None:
        folder = n.NEWS / ident
        folder.mkdir()
        body = en or EN.format(
            published=n.stamp(NOW - timedelta(days=1)), expires=n.stamp(NOW + timedelta(days=30))
        )
        (folder / "en.md").write_text(body)
        for lang, text in langs.items():
            (folder / f"{lang}.md").write_text(text)
