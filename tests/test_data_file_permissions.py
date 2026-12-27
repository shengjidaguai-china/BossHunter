import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bosshunter.db import get_db
from bosshunter.portable_launcher import _spawn_workbench


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@unittest.skipIf(os.name == "nt", "POSIX permission bits only")
class DataFilePermissionTests(unittest.TestCase):
    def test_default_data_dir_and_db_are_owner_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "data" / "bosshunter.db"
            db = get_db(db_path)
            try:
                db.execute("CREATE TABLE IF NOT EXISTS probe (x TEXT)")
                db.commit()
                self.assertEqual(_mode(db_path.parent), 0o700)
                self.assertEqual(_mode(db_path), 0o600)
                for suffix in ("-wal", "-shm"):
                    sidecar = Path(f"{db_path}{suffix}")
                    if sidecar.exists():
                        self.assertEqual(_mode(sidecar), 0o600, suffix)
            finally:
                db.close()

    def test_existing_loose_permissions_are_tightened_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "data" / "bosshunter.db"
            db_path.parent.mkdir(parents=True)
            db_path.touch()
            os.chmod(db_path.parent, 0o755)
            os.chmod(db_path, 0o644)
            db = get_db(db_path)
            db.close()
            self.assertEqual(_mode(db_path.parent), 0o700)
            self.assertEqual(_mode(db_path), 0o600)

    def test_user_chosen_external_db_path_is_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "elsewhere" / "custom.db"
            db_path.parent.mkdir(parents=True)
            os.chmod(db_path.parent, 0o755)
            db = get_db(db_path)
            try:
                os.chmod(db_path, 0o644)
            finally:
                db.close()
            db = get_db(db_path)
            db.close()
            self.assertEqual(_mode(db_path.parent), 0o755)
            self.assertEqual(_mode(db_path), 0o644)

    def test_default_workbench_log_is_owner_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            dist_root = Path(tmp)
            log_path = dist_root / "workbench.log"
            log_path.write_text("old\n", encoding="utf-8")
            os.chmod(log_path, 0o644)
            with patch("bosshunter.portable_launcher.subprocess.Popen") as popen:
                _spawn_workbench(dist_root, Path(sys.executable), 8686, log_path)
            self.assertTrue(popen.called)
            self.assertEqual(_mode(log_path), 0o600)

    def test_user_chosen_log_path_is_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            dist_root = Path(tmp) / "dist"
            dist_root.mkdir()
            log_path = Path(tmp) / "elsewhere" / "my.log"
            log_path.parent.mkdir()
            log_path.write_text("old\n", encoding="utf-8")
            os.chmod(log_path, 0o644)
            with patch("bosshunter.portable_launcher.subprocess.Popen"):
                _spawn_workbench(dist_root, Path(sys.executable), 8686, log_path)
            self.assertEqual(_mode(log_path), 0o644)


if __name__ == "__main__":
    unittest.main()
