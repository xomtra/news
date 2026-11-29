"""Tests of scripts/newslib.py: sources and build (ADR 075 §2, §5)."""

from __future__ import annotations

import json
import shutil
import unittest
from datetime import timedelta

from newsrepo import NOW, Layout, n


class Build(Layout):
    def test_feed(self) -> None:
        doc = json.loads(n.build_feed(3, NOW))
        self.assertEqual(doc["seq"], 3)
        self.assertEqual(doc["latest"], {"stable": "0.12.0", "beta": "0.13.0-rc.1"})
        self.assertEqual(n.utc(doc["expires"]) - n.utc(doc["issued"]), timedelta(days=14))
        self.assertEqual(doc["items"][0]["editions"], ["addon", "compose"])
        self.assertNotIn("revoked_keys", doc)
        self.assertEqual(json.loads(n.build_feed(4, NOW, revoke_k1=True))["revoked_keys"], ["k1"])

    def test_latest(self) -> None:
        self.assertEqual(
            n.latest(["0.9.0", "0.10.0", "0.10.1-rc.2", "0.10.1-rc.10"]),
            {"stable": "0.10.0", "beta": "0.10.1-rc.10"},
        )
        self.assertEqual(n.latest(["0.12.0-rc.1", "0.12.0"]), {"stable": "0.12.0"})

    def test_bad_release(self) -> None:
        n.RELEASES.write_text("0.12\n")
        with self.assertRaisesRegex(n.NewsError, "SemVer"):
            n.build_content()

    def test_too_many_items(self) -> None:
        for i in range(n.MAX_ITEMS):
            self.item(f"n{i}")
        with self.assertRaisesRegex(n.NewsError, "more than 30"):
            n.build_content()


class Sources(Layout):
    def bad(self, en: str, pattern: str, **langs: str) -> None:
        shutil.rmtree(n.NEWS / "security-0-12-1")
        self.item("x", en, **langs)
        with self.assertRaisesRegex(n.NewsError, pattern):
            n.build_content()

    def en(self, body: str = "Text", **meta: str) -> str:
        fields = {
            "title": "T",
            "severity": "info",
            "editions": "addon",
            "versions": ">=0.1.0",
            "published": "2026-11-01T00:00:00Z",
            "expires": "2027-01-01T00:00:00Z",
            **meta,
        }
        return "".join(f"{k}: {v}\n" for k, v in fields.items()) + "---\n" + body + "\n"

    def test_html(self) -> None:
        self.bad(self.en("Hi <script>alert(1)</script>"), "raw HTML")

    def test_autolink(self) -> None:
        self.bad(self.en("<https://evil.example>"), "raw HTML")

    def test_image(self) -> None:
        self.bad(self.en("![x](https://xomtra.com/p.png)"), "images")

    def test_table(self) -> None:
        self.bad(self.en("| a | b |\n|---|---|"), "tables")

    def test_bidi_control(self) -> None:
        self.bad(self.en("abc‮def"), "invisible")

    def test_title_too_long(self) -> None:
        self.bad(self.en(title="x" * 121), "longer than 120")

    def test_body_too_long(self) -> None:
        self.bad(self.en("x" * 4001), "longer than 4000")

    def test_unknown_severity(self) -> None:
        self.bad(self.en(severity="urgent"), "severity")

    def test_bad_versions(self) -> None:
        self.bad(self.en(versions="latest"), "SemVer")

    def test_unknown_header(self) -> None:
        self.bad(self.en().replace("title:", "prompt: x\ntitle:"), "header line")

    def test_translation_with_metadata(self) -> None:
        self.bad(self.en(), "only title", cs="title: T\nseverity: info\n---\nText\n")

    def test_unknown_language(self) -> None:
        self.bad(self.en(), "en required", sk="title: T\n---\nText\n")

    def test_bad_id(self) -> None:
        shutil.rmtree(n.NEWS / "security-0-12-1")
        (n.NEWS / "Bad_ID").mkdir()
        (n.NEWS / "Bad_ID" / "en.md").write_text(self.en())
        with self.assertRaisesRegex(n.NewsError, "id must match"):
            n.build_content()

    def test_link_not_on_allowlist_is_a_warning(self) -> None:
        shutil.rmtree(n.NEWS / "security-0-12-1")
        self.item("x", self.en("[click](http://xomtra.com.evil.example/) and https://github.com/xomtra/news"))
        _, warnings = n.build_content()
        self.assertEqual(len(warnings), 1)
        self.assertIn("xomtra.com.evil.example", warnings[0])


if __name__ == "__main__":
    unittest.main()
