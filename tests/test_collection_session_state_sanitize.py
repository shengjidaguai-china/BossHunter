from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from unittest import TestCase

from bosshunter.collection.orchestrator import normalize_collection_options
from bosshunter.collection.session import CollectionSession, _clean_resumed_state
from bosshunter.collection_session_store import create_session

NOW = datetime(2026, 10, 26, 12, tzinfo=timezone.utc)


class VirtualTime:
    def __init__(self):
        self.start = NOW
        self.elapsed = 0.0

    def clock(self):
        return self.elapsed

    def now(self):
        return self.start + timedelta(seconds=self.elapsed)

    def sleep(self, seconds):
        self.elapsed += seconds * 60


class CleanResumedStateTests(TestCase):
    def test_malformed_fields_cleaned(self):
        state = {
            "round": "2", "zero_rounds": {}, "technical_retries": 1.0,
            "rate_limit_retries": -1, "continue_version": True,
            "phase": "bogus", "retry_kind": "weird", "status": None,
            "reason_code": 42, "run_id": 123, "stop_requested": "false",
            "deadline_at": "9999-01-01T00:00:00+00:00",
            "last_seen_at": "not-a-time", "next_wake_at": "2026-10-26T13:00:00",
            "history": "bad", "phase_seconds": {"collecting": "bad", 1: 5, "waiting_round": 12.5},
            "keyword_start": {"北京": 1},
        }
        cleaned = _clean_resumed_state(state, NOW)
        self.assertEqual(cleaned["round"], 2)
        self.assertEqual(cleaned["zero_rounds"], 0)
        self.assertEqual(cleaned["technical_retries"], 1)
        self.assertEqual(cleaned["rate_limit_retries"], 0)
        self.assertEqual(cleaned["continue_version"], 0)
        self.assertEqual(cleaned["phase"], "collecting")
        self.assertEqual(cleaned["retry_kind"], "")
        self.assertEqual(cleaned["status"], "running")
        self.assertEqual(cleaned["reason_code"], "")
        self.assertIsNone(cleaned["run_id"])
        self.assertIs(cleaned["stop_requested"], False)
        # Far-future deadline clamped to the 24h bound used at creation.
        self.assertEqual(datetime.fromisoformat(cleaned["deadline_at"]), NOW + timedelta(hours=24))
        self.assertIsNone(cleaned["last_seen_at"])
        self.assertIsNone(cleaned["next_wake_at"])
        self.assertEqual(cleaned["history"], [])
        self.assertEqual(cleaned["phase_seconds"], {"waiting_round": 12.5})
        # keyword_start is left to its own cleaning.
        self.assertEqual(cleaned["keyword_start"], {"北京": 1})

    def test_invalid_deadline_expires_immediately(self):
        for value in (None, 123, "junk", "2026-10-26T13:00:00"):
            with self.subTest(value=value):
                cleaned = _clean_resumed_state({"deadline_at": value}, NOW)
                self.assertEqual(datetime.fromisoformat(cleaned["deadline_at"]), NOW)

    def test_valid_state_unchanged(self):
        deadline = NOW + timedelta(hours=2)
        state = {"round": 3, "zero_rounds": 1, "technical_retries": 0, "rate_limit_retries": 0,
                 "continue_version": 2, "phase": "waiting_round", "retry_kind": "",
                 "status": "running", "reason_code": "low_yield", "run_id": "abc",
                 "stop_requested": False, "deadline_at": deadline.isoformat(),
                 "last_seen_at": NOW.isoformat(), "next_wake_at": (NOW + timedelta(minutes=5)).isoformat(),
                 "history": [{"at": NOW.isoformat(), "phase": "waiting_round", "reason_code": "low_yield"}],
                 "phase_seconds": {"collecting": 30}}
        cleaned = _clean_resumed_state(dict(state), NOW)
        for key, value in state.items():
            self.assertEqual(cleaned[key], value, key)


class ResumeMalformedStateTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "jobs.db"
        self.time = VirtualTime()
        self.calls = []

    def options(self, minutes=10):
        raw = {"platform_order": ["boss"], "auto_score": False, "platforms": {"boss": {
            "keywords": ["A"], "cities": ["北京"], "max_pages": 1}},
            "continuous_collection": {"enabled": True,
                                     "end_at": (self.time.now() + timedelta(minutes=minutes)).isoformat()}}
        return normalize_collection_options({}, raw)

    def runner(self, config, *, db_path, task_id, run_id):
        fixture = self

        class Runner:
            def run(self, options):
                fixture.calls.append(run_id)
                boss = {"status": "completed_with_shortage", "reason_code": "search_exhausted",
                        "new": 0, "city_results": {}}
                return {"platforms": {"boss": boss}, "collected_job_ids": []}

        return Runner()

    def resume(self, state):
        options = self.options()
        base = {"owner": "dead", "status": "running", "phase": "collecting",
                "deadline_at": options["continuous_collection"]["end_at"],
                "round": 0, "zero_rounds": 0, "technical_retries": 0,
                "rate_limit_retries": 0, "keyword_start": {}}
        base.update(state)
        create_session(self.path, "resume", options, base)
        session = CollectionSession({}, db_path=self.path, session_id="resume",
                                    clock=self.time.clock, now=self.time.now,
                                    sleep=self.time.sleep, runner_factory=self.runner)
        return session.run()

    def test_malformed_counts_phase_and_history_resume(self):
        result = self.resume({"round": "2", "zero_rounds": {}, "technical_retries": "0",
                              "phase": "bogus", "history": "bad",
                              "phase_seconds": {"collecting": "bad"}})
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result["state"]["round"], 3)
        self.assertEqual(result["state"]["technical_retries"], 1)
        self.assertIsInstance(result["state"]["history"], list)

    def test_missing_or_naive_deadline_finishes_without_collecting(self):
        for value in (None, "2026-10-26T13:00:00"):
            with self.subTest(value=value):
                self.setUp()
                result = self.resume({"deadline_at": value})
                self.assertEqual(self.calls, [])
                self.assertEqual(result["state"]["reason_code"], "session_deadline")

    def test_stop_requested_string_does_not_stop(self):
        result = self.resume({"stop_requested": "false"})
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result["state"]["reason_code"], "session_deadline")

    def test_malformed_continue_version_while_waiting_user(self):
        result = self.resume({"phase": "waiting_user", "continue_version": "bad"})
        self.assertEqual(self.calls, [])
        self.assertEqual(result["state"]["reason_code"], "session_deadline")
