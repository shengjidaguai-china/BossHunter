"""Malformed stored state_json must degrade instead of crashing sessions."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bosshunter.collection_session_store import (
    claim_session,
    create_session,
    get_session,
    list_sessions,
    request_session_action,
    save_session,
)
from bosshunter.db import get_db

MALFORMED = ["{not json", '["running"]', '"running"', "123", "null", "[" * 10000 + "]" * 10000]


class SessionStateDecodeTests(unittest.TestCase):
    def _path_with_state(self, raw: str) -> tuple[tempfile.TemporaryDirectory, Path]:
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name) / "test.db"
        create_session(path, "s", {}, {"owner": "o", "phase": "collecting"})
        conn = get_db(path)
        try:
            conn.execute("UPDATE collection_sessions SET state_json = ? WHERE id = 's'", (raw,))
            conn.commit()
        finally:
            conn.close()
        return tmp, path

    def test_get_and_list_degrade_to_empty_state(self) -> None:
        for raw in MALFORMED:
            with self.subTest(raw=raw[:20]):
                tmp, path = self._path_with_state(raw)
                with tmp:
                    self.assertEqual(get_session(path, "s")["state"], {})
                    self.assertEqual(list_sessions(path)[0]["state"], {})

    def test_claim_and_stop_work_on_malformed_state(self) -> None:
        for raw in MALFORMED:
            with self.subTest(raw=raw[:20]):
                tmp, path = self._path_with_state(raw)
                with tmp:
                    self.assertEqual(claim_session(path, "s", "o2"), {"owner": "o2"})
                    request_session_action(path, "s", "stop")
                    self.assertTrue(get_session(path, "s")["state"]["stop_requested"])
                    with self.assertRaisesRegex(ValueError, "不在等待人工处理"):
                        request_session_action(path, "s", "continue")

    def test_save_raises_ownership_error_not_crash(self) -> None:
        for raw in MALFORMED:
            with self.subTest(raw=raw[:20]):
                tmp, path = self._path_with_state(raw)
                with tmp:
                    with self.assertRaisesRegex(RuntimeError, "所有权已变化"):
                        save_session(path, "s", {"status": "running"}, owner="o")

    def test_valid_state_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            state = {"owner": "o", "phase": "waiting_user", "continue_version": 2}
            create_session(path, "s", {}, dict(state))
            self.assertEqual(get_session(path, "s")["state"], state)
            request_session_action(path, "s", "continue")
            self.assertEqual(get_session(path, "s")["state"]["continue_version"], 3)
            self.assertEqual(claim_session(path, "s", "o2")["phase"], "waiting_user")


if __name__ == "__main__":
    unittest.main()
