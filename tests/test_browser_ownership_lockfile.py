import hashlib
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bosshunter.browser.ownership import BrowserBusyError, _lock_path, _open_lock_file, browser_execution


@unittest.skipIf(os.name == "nt", "POSIX shared-tempdir hardening; Windows keeps the legacy path")
class BrowserLockFileHardeningTests(unittest.TestCase):
    def _key(self, seed: str) -> str:
        return hashlib.sha256(seed.encode()).hexdigest()[:20]

    def test_lock_path_includes_uid_and_file_is_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            seed = f"lockfile-test-{tmp}"
            with patch("bosshunter.browser.ownership.tempfile.gettempdir", return_value=tmp):
                path = _lock_path(self._key(seed))
                self.assertIn(f"-{os.getuid()}-", path.name)
                with patch("bosshunter.browser.ownership.get_runtime_url", return_value=seed):
                    with browser_execution():
                        pass
            self.assertTrue(path.is_file())
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_precreated_symlink_is_rejected_and_target_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "victim.txt"
            target.write_text("keep", encoding="utf-8")
            link = Path(tmp) / "bosshunter-browser-0-deadbeef.lock"
            link.symlink_to(target)
            with self.assertRaises(BrowserBusyError):
                _open_lock_file(link)
            self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_precreated_hardlink_is_rejected_and_target_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "victim.txt"
            target.write_text("keep", encoding="utf-8")
            os.chmod(target, 0o644)
            link = Path(tmp) / "bosshunter-browser-0-deadbeef.lock"
            os.link(target, link)
            # A hard link bypasses both the symlink and owner checks (the
            # inode is the victim's own), so without an nlink check the
            # fchmod below would silently tighten the target's permissions
            # and the flock would be taken on the target inode.
            with self.assertRaises(BrowserBusyError):
                _open_lock_file(link)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
            self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_foreign_owned_precreated_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bosshunter-browser-0-deadbeef.lock"
            path.write_bytes(b"0")
            os.chmod(path, 0o666)
            # Simulate another local user having pre-created the file.
            with patch("os.getuid", return_value=os.getuid() + 99999):
                with self.assertRaises(BrowserBusyError):
                    _open_lock_file(path)

    def test_precreated_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bosshunter-browser-0-deadbeef.lock"
            path.mkdir()
            with self.assertRaises(BrowserBusyError):
                _open_lock_file(path)

    def test_runtime_log_open_is_hardened(self):
        script = (
            Path(__file__).parents[1]
            / "src" / "bosshunter" / "browser" / "runtime" / "check-runtime.mjs"
        )
        source = script.read_text(encoding="utf-8")
        self.assertIn("O_NOFOLLOW", source)
        self.assertIn("process.getuid()", source)
        self.assertNotIn("openSync(logFile, 'a')\n  const child", source)


if __name__ == "__main__":
    unittest.main()
