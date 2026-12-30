from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from bosshunter.collection.orchestrator import normalize_collection_options
from bosshunter.collection.session import CollectionSession
from bosshunter.collection_session_store import create_session, get_session, list_sessions
from bosshunter.db import get_db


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


class SessionOptionsSanitizeTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "jobs.db"
        self.time = VirtualTime()
        self.calls = []
        # Isolate the browser lock from parallel test processes.
        patcher = patch(
            "bosshunter.browser.ownership.get_runtime_url",
            return_value=str(Path(self.tmp.name) / "runtime"),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def valid_options(self):
        return normalize_collection_options({}, {
            "platform_order": ["boss"], "auto_score": False,
            "platforms": {"boss": {"keywords": ["A"], "cities": ["北京"], "max_pages": 2}},
            "continuous_collection": {
                "enabled": True,
                "end_at": (self.time.now() + timedelta(minutes=10)).isoformat(),
            },
        })

    def state(self, options):
        return {
            "owner": "dead", "status": "running", "phase": "waiting_user",
            "deadline_at": options["continuous_collection"]["end_at"],
            "round": 0, "zero_rounds": 0, "technical_retries": 0,
            "rate_limit_retries": 0, "keyword_start": {}, "continue_version": 0,
        }

    def runner(self, config, *, db_path, task_id, run_id):
        fixture = self

        class Runner:
            def run(self, options):
                fixture.calls.append(options)
                return {"platforms": {}, "collected_job_ids": []}

        return Runner()

    def session(self, session_id):
        return CollectionSession(
            {}, db_path=self.path, session_id=session_id, clock=self.time.clock,
            now=self.time.now, sleep=self.time.sleep, runner_factory=self.runner,
        )

    def set_raw_options(self, session_id, raw):
        with closing(get_db(self.path)) as conn:
            conn.execute(
                "UPDATE collection_sessions SET options_json = ? WHERE id = ?",
                (raw, session_id),
            )
            conn.commit()

    def test_malformed_options_json_degrades_for_readers(self):
        options = self.valid_options()
        create_session(self.path, "bad-json", options, self.state(options))
        create_session(self.path, "list-options", options, self.state(options))
        create_session(self.path, "deep", options, self.state(options))
        create_session(self.path, "bad-continuous", options, self.state(options))
        self.set_raw_options("bad-json", "{not json")
        self.set_raw_options("list-options", json.dumps(["boss"]))
        self.set_raw_options("deep", "[" * 5000 + "]" * 5000)
        bad = deepcopy(options)
        bad["continuous_collection"] = "enabled"
        self.set_raw_options("bad-continuous", json.dumps(bad))

        self.assertEqual(get_session(self.path, "bad-json")["options"], {})
        self.assertEqual(get_session(self.path, "list-options")["options"], {})
        self.assertEqual(get_session(self.path, "deep")["options"], {})
        self.assertEqual(
            get_session(self.path, "bad-continuous")["options"]["continuous_collection"], {}
        )
        # One malformed row must not crash the whole list / startup recovery.
        self.assertEqual(len(list_sessions(self.path, active_only=True)), 4)

    def test_resume_with_invalid_options_fails_cleanly_without_collecting(self):
        base = self.valid_options()

        def mutated(mutator):
            options = deepcopy(base)
            mutator(options)
            return options

        variants = {
            "missing-continuous": mutated(lambda o: o.pop("continuous_collection")),
            "enabled-string": mutated(
                lambda o: o["continuous_collection"].update(enabled="false")
            ),
            "rest-string": mutated(
                lambda o: o["continuous_collection"].update(round_rest_minutes="15")
            ),
            "rest-negative": mutated(
                lambda o: o["continuous_collection"].update(round_rest_minutes=-5)
            ),
            "missing-boss": mutated(lambda o: o.update(platforms={})),
            "keyword-non-scalar": mutated(
                lambda o: o["platforms"]["boss"].update(keywords=[{"text": "A"}])
            ),
            "auto-score-string": mutated(lambda o: o.update(auto_score="false")),
            "wrong-platform": mutated(lambda o: o.update(platform_order=["zhilian"])),
        }
        for name, options in variants.items():
            with self.subTest(name=name):
                create_session(self.path, name, options, self.state(base))
                result = self.session(name).run()
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result["state"]["phase"], "finished")
                self.assertEqual(result["state"]["reason_code"], "invalid_session_options")
                # Not a zombie: a later restart sees a finished session.
                with self.assertRaises(ValueError):
                    self.session(name).run()
        self.assertEqual(self.calls, [])

    def test_resume_with_malformed_options_json_fails_cleanly(self):
        base = self.valid_options()
        for name, raw in (("raw-bad", "{not json"), ("raw-list", '["boss"]')):
            with self.subTest(name=name):
                create_session(self.path, name, base, self.state(base))
                self.set_raw_options(name, raw)
                result = self.session(name).run()
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result["state"]["reason_code"], "invalid_session_options")
        self.assertEqual(self.calls, [])

    def test_resume_with_valid_options_is_unchanged(self):
        options = self.valid_options()
        create_session(self.path, "valid", options, self.state(options))
        result = self.session("valid").run()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["state"]["reason_code"], "session_deadline")
        self.assertEqual(self.calls, [])
