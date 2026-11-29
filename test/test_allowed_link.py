"""The link allowlist (ADR 075 §5): only these hosts and paths become <a>."""

from __future__ import annotations

import unittest

from newsrepo import n


class AllowedLink(unittest.TestCase):
    def test_allowlist(self) -> None:
        for url in (
            "https://xomtra.com",
            "https://xomtra.com/docs/setup.html#news",
            "https://github.com/xomtra/news/releases/v1.0.0",
            "https://www.home-assistant.io/integrations/",
        ):
            self.assertTrue(n.ALLOWED_LINK.fullmatch(url), url)

    def test_no_way_out_of_the_allowed_path(self) -> None:
        for url in (
            "https://github.com/xomtra/../evil",
            "https://github.com/xomtra/./../evil",
            "https://github.com/xomtra/%2e%2e/evil",
            "https://github.com/xomtra/%2E./evil",
            "https://github.com/xomtra-evil/x",
            "https://xomtra.com.evil.example/",
            "https://xomtra.com@evil.example/",
            "http://xomtra.com/",
        ):
            self.assertFalse(n.ALLOWED_LINK.fullmatch(url), url)


if __name__ == "__main__":
    unittest.main()
