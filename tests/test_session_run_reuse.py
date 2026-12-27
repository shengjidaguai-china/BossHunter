"""Session must not replay a finished run's non-round wait reason forever."""

import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from bosshunter.collection.orchestrator import normalize_collection_options
from bosshunter.collection.session import CollectionSession
from bosshunter.collection_run_store import create_collection_run, get_collection_run, update_collection_run
from bosshunter.collection_session_store import create_session
from bosshunter.db import get_db


class VirtualTime:
    def __init__(self, start=None):
        self.start = start or datetime(2026, 10, 26, 12, tzinfo=timezone.utc)
        self.elapsed = 0.0

    def clock(self):
        return self.elapsed

    def now(self):
        return self.start + timedelta(seconds=self.elapsed)

    def sleep(self, seconds):
        self.elapsed += seconds * 60


class SessionRunReuseTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "jobs.db"
        self.time = VirtualTime()
        self.calls = []
        self.sequence = []
        self.config = {}

    def options(self, minutes=20, auto_score=False):
        return {"platform_order": ["boss"], "auto_score": auto_score, "platforms": {"boss": {
            "keywords": ["A"], "cities": ["北京"], "max_pages": 1}},
            "continuous_collection": {"enabled": True, "end_at": (self.time.now() + timedelta(minutes=minutes)).isoformat()}}

    def runner(self, config, *, db_path, task_id, run_id):
        fixture = self

        class Runner:
            def run(self, options):
                prior = get_collection_run(db_path, run_id)
                actual_options = prior["options"] if prior else options
                fixture.calls.append({"run_id": run_id, "options": actual_options})
                reason, new_ids = fixture.sequence.pop(0) if fixture.sequence else ("search_page_not_advanced", [])
                status = "blocked" if reason in {"captcha", "login_required", "blocked", "rate_limit", "persistent_risk_lock"} else "completed_with_shortage"
                if prior is None:
                    create_collection_run(db_path, run_id=run_id, options=actual_options, platform_states={},
                                          enable_boss_resume=True,
                                          session_id=config.get("_collection_session_id"),
                                          session_round=config.get("_collection_session_round"))
                boss = {"status": status, "reason_code": reason, "new": len(new_ids), "city_results": {}}
                update_collection_run(db_path, run_id, status=status, platform_states={"boss": boss},
                                      collected_job_ids=list(new_ids))
                return {"platforms": {"boss": boss}, "collected_job_ids": list(new_ids)}

        return Runner()

    def _seed_finished_non_round_run(self, run_id: str, reason: str, boss_status: str = "blocked",
                                     run_status: str | None = None) -> None:
        """A finished, non-resumable run whose boss layer ended on a wait reason."""
        options = normalize_collection_options(self.config, self.options())
        create_collection_run(self.path, run_id=run_id, options=options, platform_states={},
                              enable_boss_resume=True)
        conn = get_db(self.path)
        try:
            # Checkpoint fully consumed: the city combo is finished, so
            # can_resume_boss_run() returns False (the reuse precondition).
            checkpoint = {"version": 2, "pages": {}, "cities": {"北京": {"status": "completed_scope"}}}
            conn.execute(
                "UPDATE collection_runs SET boss_checkpoint_json = ? WHERE id = ?",
                (json.dumps(checkpoint, ensure_ascii=False), run_id),
            )
            conn.commit()
        finally:
            conn.close()
        run_status = run_status or ("completed_with_errors" if boss_status == "blocked" else boss_status)
        update_collection_run(self.path, run_id, status=run_status,
                              platform_states={"boss": {"status": boss_status, "reason_code": reason}},
                              collected_job_ids=[])

    def _resuming_session(self, run_id: str):
        options = normalize_collection_options(self.config, self.options())
        state = {"owner": "seed", "status": "running", "phase": "collecting",
                 "deadline_at": (self.time.now() + timedelta(minutes=20)).isoformat(),
                 "started_at": self.time.now().isoformat(), "round": 1, "zero_rounds": 0,
                 "technical_retries": 0, "rate_limit_retries": 0, "keyword_start": {},
                 "continue_version": 0, "run_id": run_id}
        session_id = "seeded-session"
        create_session(self.path, session_id, options, state)
        return CollectionSession(self.config, db_path=self.path, session_id=session_id,
                                clock=self.time.clock, now=self.time.now, sleep=self.time.sleep,
                                runner_factory=self.runner)

    def test_finished_quota_run_is_dropped_instead_of_replayed_until_deadline(self):
        self._seed_finished_non_round_run("R1", "daily_search_page_limit")
        self.sequence = [("search_exhausted", [])]
        result = self._resuming_session("R1").run()
        # Old behavior: R1 was reused every loop, quota wake reset to the next
        # midnight, and the runner was never called again (0 calls) while the
        # session slept until its deadline. The fix drops R1 and runs fresh.
        self.assertGreaterEqual(len(self.calls), 1)
        phases = {item["phase"] for item in result["state"]["history"]}
        self.assertNotIn("waiting_quota", phases)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["state"]["reason_code"], "session_deadline")

    def test_finished_captcha_run_does_not_restart_the_same_waiting_user_loop(self):
        self._seed_finished_non_round_run("R2", "captcha")
        self.sequence = [("search_exhausted", [])]
        result = self._resuming_session("R2").run()
        # Old behavior: continue restarted the same reuse → waiting_user loop
        # forever; the runner never ran again.
        self.assertGreaterEqual(len(self.calls), 1)
        phases = {item["phase"] for item in result["state"]["history"]}
        self.assertNotIn("waiting_user", phases)
        self.assertEqual(result["state"]["reason_code"], "session_deadline")

    def test_round_reason_finished_run_still_replays_without_runner_call(self):
        # The reuse path stays intact for genuine round outcomes: a finished,
        # non-resumable run ending on a ROUND reason is replayed, not re-run.
        self._seed_finished_non_round_run("R3", "search_exhausted", boss_status="completed_with_shortage")
        self.sequence = []
        result = self._resuming_session("R3").run()
        # Reuse short-circuits the runner for the first cycle; the round path
        # then clears run_id and a fresh round runs before the deadline.
        phases = {item["phase"] for item in result["state"]["history"]}
        self.assertIn("waiting_round", phases)
        self.assertEqual(result["state"]["reason_code"], "session_deadline")

    def _assert_nonresumable_stopped_or_failed_child_starts_fresh(self, run_status):
        # Restart path: an interrupted child is orphan-marked "stopped" (or
        # recorded "failed") while its checkpoint is already fully consumed,
        # so can_resume_boss_run() is False. The real orchestrator raises
        # ValueError for a resume_run_id it cannot resume; the session must
        # drop the dead child and start a fresh round instead of dying with
        # session_error.
        self._seed_finished_non_round_run("R-dead", "", boss_status="running", run_status=run_status)
        self.sequence = [("search_exhausted", [])]
        original_runner = self.runner

        def strict_runner(config, *, db_path, task_id, run_id):
            inner = original_runner(config, db_path=db_path, task_id=task_id, run_id=run_id)

            class Strict:
                def run(self, options):
                    if isinstance(options, dict) and options.get("resume_run_id"):
                        raise ValueError("该任务没有可恢复的 BOSS 采集进度，请重新采集")
                    return inner.run(options)

            return Strict()

        self.runner = strict_runner
        result = self._resuming_session("R-dead").run()
        self.assertGreaterEqual(len(self.calls), 1)
        self.assertNotEqual(self.calls[0]["run_id"], "R-dead")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["state"]["reason_code"], "session_deadline")

    def test_nonresumable_stopped_child_is_dropped_instead_of_failing_session(self):
        self._assert_nonresumable_stopped_or_failed_child_starts_fresh("stopped")

    def test_nonresumable_failed_child_is_dropped_instead_of_failing_session(self):
        self._assert_nonresumable_stopped_or_failed_child_starts_fresh("failed")

    def test_auto_score_failure_does_not_report_finished_session_as_failed(self):
        self.sequence = [("search_page_not_advanced", ["one"])]
        session = CollectionSession(self.config, db_path=self.path, clock=self.time.clock,
                                   now=self.time.now, sleep=self.time.sleep, runner_factory=self.runner)
        with patch("bosshunter.ai.scorer.score_jobs", side_effect=RuntimeError("boom")):
            result = session.run(self.options(auto_score=True))
        # The session finished and persisted before scoring; the failure must
        # stay inside the session record instead of bubbling up as a failure.
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["state"]["reason_code"], "session_deadline")
        self.assertIn("boom", result["state"]["auto_score_error"])
        self.assertEqual(result["collected_job_ids"], ["one"])
