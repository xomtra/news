"""news-sign refuses a secret key in a synced folder, whatever the letter case."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

import test_newssign as t  # module import: its tests are not collected twice


@unittest.skipUnless(shutil.which("minisign"), "minisign not installed")
class SyncedFolder(unittest.TestCase):
    setUp = t.Sign.setUp
    sign = t.Sign.sign

    def test_synced_folder_in_any_case_refused(self) -> None:
        home = Path(tempfile.mkdtemp())
        for folder in ("Dropbox", "dropbox", "library/mobile documents/x"):
            target = home / folder
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.secrets / "k1.key", target / "k1.key")
            r = self.sign("--seckey", str(target / "k1.key"), env={"HOME": str(home)})
            self.assertIn("synced folder", r.stderr, folder)
            self.assertFalse((self.repo / "public/v1/feed.json").exists())


if __name__ == "__main__":
    unittest.main()
