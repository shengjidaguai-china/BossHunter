from pathlib import Path
import tempfile
from unittest import TestCase

from bosshunter.collection_session_store import create_session, get_session, list_sessions
from bosshunter.db import get_db


class SessionChildAggregationTests(TestCase):
    def _session(self, children):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "test.db"
        create_session(path, "s", {}, {})
        conn = get_db(path)
        try:
            for index, (ids, checkpoint, platform) in enumerate(children, 1):
                conn.execute(
                    "INSERT INTO collection_runs(id,status,options_json,session_id,session_round,"
                    "collected_job_ids_json,boss_checkpoint_json,platform_states_json) "
                    "VALUES(?,'completed','{}','s',?,?,?,?)",
                    (f"r{index}", index, ids, checkpoint, platform),
                )
            conn.commit()
        finally:
            conn.close()
        return path

    def test_malformed_child_json_degrades_instead_of_crashing(self):
        deep = "[" * 10000 + "]" * 10000
        path = self._session([
            ("{not json", "{bad", "{bad"),
            ('"abc"', '["cities"]', '["boss"]'),
            ('["a", ["b"], {"x": 1}, 123, true, null, "a", "b"]',
             '{"cities": {"北京": {"new_total": "2"}, "上海": "bad", "广州": {"new_total": 1e999}}}',
             '{"boss": {"seen": "3", "duplicate": true, "filtered": null, "parse_failed": 1e999, "save_failed": -2}}'),
            (deep, deep, deep),
            ('["c"]', '{"cities": {"北京": {"new_total": 1.0}}}',
             '{"boss": {"seen": 2, "duplicate": 1}}'),
        ])

        result = get_session(path, "s")

        self.assertEqual(result["collected_job_ids"], ["a", "b", "c"])
        self.assertEqual(result["city_totals"], {"北京": 3, "广州": 0})
        self.assertEqual(result["counts"], {
            "seen": 5, "duplicate": 1, "filtered": 0, "parse_failed": 0, "save_failed": 0,
        })
        self.assertEqual(len(list_sessions(path)), 1)

    def test_valid_child_aggregation_unchanged(self):
        path = self._session([
            ('["a", "b"]', '{"cities": {"北京": {"new_total": 2}}}',
             '{"boss": {"seen": 3, "duplicate": 1, "filtered": 0, "parse_failed": 0, "save_failed": 0}}'),
            ('["b", "c"]', '{"cities": {"北京": {"new_total": 1}, "上海": {"new_total": 4}}}',
             '{"boss": {"seen": 2, "duplicate": 0, "filtered": 1, "parse_failed": 0, "save_failed": 0}}'),
        ])

        result = get_session(path, "s")

        self.assertEqual(result["collected_job_ids"], ["a", "b", "c"])
        self.assertEqual(result["city_totals"], {"北京": 3, "上海": 4})
        self.assertEqual(result["counts"]["seen"], 5)
        self.assertEqual(result["counts"]["filtered"], 1)
