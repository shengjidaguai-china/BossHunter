from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from bosshunter.collection.orchestrator import normalize_collection_options
from bosshunter.collection.session import CollectionSession
from bosshunter.collection_session_store import create_session


class VirtualTime:
    def __init__(self):
        self.start = datetime(2026, 10, 26, 12, tzinfo=timezone.utc)
        self.elapsed = 0.0

    def clock(self):
        return self.elapsed

    def now(self):
        return self.start + timedelta(seconds=self.elapsed)

    def sleep(self, seconds):
        self.elapsed += seconds * 60


class SessionKeywordStartTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "jobs.db"
        self.time = VirtualTime()
        self.calls = []
        self.city_results = {}
        # Isolate the browser lock from other processes running the suite.
        patcher = patch("bosshunter.browser.ownership.get_runtime_url", return_value=str(Path(self.tmp.name) / "runtime"))
        patcher.start()
        self.addCleanup(patcher.stop)
        raw = {"platform_order": ["boss"], "auto_score": False,
               "platforms": {"boss": {"keywords": ["A", "B", "C"], "cities": ["北京", "上海"], "max_pages": 2}},
               "continuous_collection": {"enabled": True,
                                         "end_at": (self.time.now() + timedelta(minutes=10)).isoformat()}}
        self.options = normalize_collection_options({}, raw)

    def runner_factory(self, config, *, db_path, task_id, run_id):
        fixture = self

        class Runner:
            def run(self, options):
                # Mirror the real orchestrator, which strictly validates cursors.
                normalized = normalize_collection_options({}, options)
                fixture.calls.append(normalized["platforms"]["boss"]["keyword_start"])
                boss = {"status": "completed_with_shortage", "reason_code": "search_exhausted",
                        "city_results": fixture.city_results}
                return {"platforms": {"boss": boss}, "collected_job_ids": []}

        return Runner()

    def resume(self, keyword_start_marker):
        state = {"owner": "dead", "status": "running", "phase": "collecting",
                 "deadline_at": self.options["continuous_collection"]["end_at"],
                 "round": 0, "zero_rounds": 0, "technical_retries": 0, "rate_limit_retries": 0}
        if keyword_start_marker is not ...:
            state["keyword_start"] = keyword_start_marker
        create_session(self.path, "resume", self.options, state)
        session = CollectionSession({}, db_path=self.path, session_id="resume", clock=self.time.clock,
                                    now=self.time.now, sleep=self.time.sleep, runner_factory=self.runner_factory)
        return session.run()

    def test_malformed_entries_dropped_numeric_forms_kept(self):
        result = self.resume({"北京": "1", "上海": 2.0, "广州": True, "深圳": -1, "成都": 99,
                              "杭州": None, "南京": {"x": 1}, "武汉": [1], "": 1})
        self.assertEqual(self.calls[0], {"北京": 1, "上海": 2})
        self.assertEqual(result["state"]["keyword_start"], {"北京": 1, "上海": 2})

    def test_overall_non_mapping_and_missing_cursor_restart_clean(self):
        for marker in ("1", [1], None, ...):
            with self.subTest(marker=marker):
                self.calls = []
                self.time = VirtualTime()
                self.path = Path(self.tmp.name) / f"jobs-{len(str(marker))}-{type(marker).__name__}.db"
                result = self.resume(marker)
                self.assertEqual(self.calls[0], {})
                self.assertEqual(result["state"]["keyword_start"], {})

    def test_valid_cursor_preserved(self):
        result = self.resume({"北京": 2, "上海": 0})
        self.assertEqual(self.calls[0], {"北京": 2, "上海": 0})
        self.assertEqual(result["state"]["keyword_start"], {"北京": 2, "上海": 0})

    def test_malformed_next_keyword_index_not_written_back(self):
        self.city_results = {"北京": {"next_keyword_index": "bad"}, "上海": {"next_keyword_index": 2},
                             "广州": {"next_keyword_index": 99}, "深圳": "not-a-dict"}
        result = self.resume({})
        self.assertEqual(result["state"]["keyword_start"], {"上海": 2})
