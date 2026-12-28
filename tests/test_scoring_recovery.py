from threading import Event
from unittest.mock import patch

import pytest

from bosshunter.ai.scorer import ScoreOutcome, score_jobs
from bosshunter.db import (
	JobDeletionConflictError,
	get_db,
	insert_job,
	permanent_delete_jobs,
	soft_delete_jobs,
	update_job_score,
	update_job_status,
)
from bosshunter.scoring_run_store import (
	create_scoring_run,
	get_scoring_run,
	mark_orphaned_scoring_runs_paused,
	update_scoring_run,
)
from bosshunter.scoring_selection import preview_scoring, select_scoring_jobs, validate_options


def _job(job_id: str) -> dict:
	return {
		"id": job_id,
		"title": f"AI Product Manager {job_id}",
		"company": "Example",
		"salary": "20-30K",
		"city": "Shanghai",
		"experience": "1-3 years",
		"jd": "Build AI product features",
		"hr_name": "HR",
		"hr_title": "Recruiter",
		"hr_active": "active",
		"company_size": "100-499",
		"company_industry": "Software",
		"url": f"https://example.com/jobs/{job_id}",
	}


def test_default_selection_scores_all_unscored_pending_but_never_historical_or_deleted(tmp_path):
	db = get_db(tmp_path / "selection.db")
	try:
		for job_id in ("old-pending", "new-pending", "already-scored", "deleted-pending"):
			insert_job(db, _job(job_id))
		update_job_score(db, "already-scored", 82, "already evaluated")
		update_job_status(db, "already-scored", "ready")
		soft_delete_jobs(db, ["deleted-pending"], confirmed=True)

		selected = select_scoring_jobs(db)
		preview = preview_scoring(db)
	finally:
		db.close()

	assert {job["id"] for job in selected} == {"old-pending", "new-pending"}
	assert preview["eligible_jobs"] == 2
	assert preview["job_ids"] and len(preview["job_ids"]) == 2


def test_selected_jobs_do_not_rescore_existing_results_without_explicit_force(tmp_path):
	db = get_db(tmp_path / "force.db")
	try:
		for job_id in ("pending", "scored"):
			insert_job(db, _job(job_id))
		update_job_score(db, "scored", 75, "evaluated")
		update_job_status(db, "scored", "scored")

		normal = select_scoring_jobs(db, scope="selected", job_ids=["pending", "scored"])
		forced = select_scoring_jobs(
			db,
			scope="selected",
			job_ids=["pending", "scored"],
			force_rescore=True,
		)
	finally:
		db.close()

	assert [job["id"] for job in normal] == ["pending"]
	assert {job["id"] for job in forced} == {"pending", "scored"}


def test_scoring_selection_rejects_job_ids_outside_selected_scope(tmp_path):
	for scope in ("pending", "failed", "all_scored"):
		with pytest.raises(ValueError, match="scope=selected"):
			validate_options(scope=scope, job_ids=["job-one"], force_rescore=True)
	# Empty/absent ids stay valid for every scope, and selected keeps working.
	assert validate_options(scope="pending", job_ids=[])["job_ids"] == []
	assert validate_options(scope="selected", job_ids=["job-one"])["job_ids"] == ["job-one"]
	db = get_db(tmp_path / "scope.db")
	try:
		insert_job(db, _job("only"))
		with pytest.raises(ValueError, match="scope=selected"):
			select_scoring_jobs(db, scope="pending", job_ids=["only"])
		with pytest.raises(ValueError, match="scope=selected"):
			preview_scoring(db, scope="pending", job_ids=["only"])
	finally:
		db.close()


def test_scoring_selection_rejects_non_array_job_ids():
	with pytest.raises(ValueError, match="岗位 ID 必须是数组"):
		validate_options(scope="selected", job_ids="job-one")


def test_scoring_selection_rejects_malformed_force_rescore_and_limit():
	import math

	# bool("false") is True, so a string must not confirm a full rescore.
	for value in ("false", "0", 1, [0], None):
		with pytest.raises(ValueError, match="force_rescore 必须是布尔值"):
			validate_options(scope="all_scored", force_rescore=value)
	for value in (math.inf, -math.inf, math.nan, 1.9):
		with pytest.raises(ValueError, match="评分数量必须是正整数或全部"):
			validate_options(limit=value)
	assert validate_options(limit=10.0)["limit"] == 10
	assert validate_options(scope="all_scored", force_rescore=True)["force_rescore"] is True


def test_scoring_preview_tolerates_nonfinite_max_attempts(tmp_path):
	import math

	db = get_db(tmp_path / "preview.db")
	try:
		preview = preview_scoring(db, max_attempts_per_job=math.inf)
	finally:
		db.close()
	assert preview["max_attempts_per_job"] == 2


def test_pause_checkpoint_keeps_current_and_unstarted_jobs_for_recovery(tmp_path):
	db_path = tmp_path / "checkpoint.db"
	db = get_db(db_path)
	try:
		for job_id in ("one", "two", "three"):
			insert_job(db, _job(job_id))
	finally:
		db.close()

	checkpoints: list[dict] = []
	outcomes = [
		ScoreOutcome(failure_detail="temporary invalid response"),
		ScoreOutcome(pause_reason="AI quota exhausted"),
	]
	with (
		patch("bosshunter.ai.scorer.get_db", side_effect=lambda: get_db(db_path)),
		patch("bosshunter.ai.scorer._load_resume", return_value="real resume"),
		patch("bosshunter.ai.scorer.quick_score", return_value=(80, "pass")),
		patch("bosshunter.ai.scorer._score_job_with_ai", side_effect=outcomes),
	):
		score_jobs(
			{
				"ai": {"scoring_concurrency": 1},
				"scoring": {"threshold": 60},
				"_workbench_score_checkpoint": checkpoints.append,
			}
		)

	assert checkpoints[-1]["status"] == "paused"
	assert checkpoints[-1]["pause_reason"] == "AI quota exhausted"
	assert checkpoints[-1]["error"] == "AI quota exhausted"
	assert len(checkpoints[-1]["remaining_job_ids"]) == 2
	assert set(checkpoints[-1]["remaining_job_ids"]).issubset({"one", "two", "three"})


def test_user_stop_pause_keeps_error_empty_for_clean_record(tmp_path):
	db_path = tmp_path / "userstop.db"
	db = get_db(db_path)
	try:
		for job_id in ("one", "two"):
			insert_job(db, _job(job_id))
	finally:
		db.close()

	checkpoints: list[dict] = []
	stop_event = Event()
	stop_event.set()
	with (
		patch("bosshunter.ai.scorer.get_db", side_effect=lambda: get_db(db_path)),
		patch("bosshunter.ai.scorer._load_resume", return_value="real resume"),
		patch("bosshunter.ai.scorer.quick_score", return_value=(80, "pass")),
	):
		score_jobs(
			{
				"ai": {"scoring_concurrency": 1},
				"scoring": {"threshold": 60},
				"_workbench_stop_event": stop_event,
				"_workbench_score_checkpoint": checkpoints.append,
			}
		)

	assert checkpoints[-1]["status"] == "paused"
	assert checkpoints[-1]["pause_reason"] == "用户暂停或任务中断"
	assert checkpoints[-1]["error"] == ""


def test_restart_preserves_remaining_jobs_and_marks_run_recoverable(tmp_path):
	db_path = tmp_path / "restart.db"
	get_db(db_path).close()
	create_scoring_run(
		db_path,
		run_id="run-restart",
		options={"scope": "pending", "limit": None, "force_rescore": False},
		job_ids=["one", "two"],
	)
	update_scoring_run(
		db_path,
		"run-restart",
		status="running",
		remaining_job_ids=["two"],
	)

	assert mark_orphaned_scoring_runs_paused(db_path) == 1
	run = get_scoring_run(db_path, "run-restart")

	assert run is not None
	assert run["status"] == "paused"
	assert run["remaining_job_ids"] == ["two"]
	assert run["recoverable"] is True


def test_paused_checkpoint_allows_recycle_bin_and_recovery_skips_deleted_jobs(tmp_path):
	db_path = tmp_path / "conflict.db"
	db = get_db(db_path)
	try:
		insert_job(db, _job("in-flight"))
	finally:
		db.close()
	create_scoring_run(
		db_path,
		run_id="run-conflict",
		options={"scope": "pending", "limit": None, "force_rescore": False},
		job_ids=["in-flight"],
	)
	update_scoring_run(db_path, "run-conflict", status="paused")

	db = get_db(db_path)
	try:
		result = soft_delete_jobs(db, ["in-flight"], confirmed=True)
		assert result["affected_count"] == 1
		assert select_scoring_jobs(db, scope="selected", job_ids=["in-flight"]) == []
		assert get_scoring_run(db_path, "run-conflict")["remaining_job_ids"] == ["in-flight"]
	finally:
		db.close()

	update_scoring_run(db_path, "run-conflict", status="stopped", remaining_job_ids=[])
	db = get_db(db_path)
	try:
		result = soft_delete_jobs(db, ["in-flight"], confirmed=True)
	finally:
		db.close()
	assert result["affected_count"] == 0


@pytest.mark.parametrize("status", ["pending", "running", "stopping"])
def test_live_scoring_states_keep_jobs_protected(tmp_path, status):
    path = tmp_path / "live.db"
    db = get_db(path)
    insert_job(db, _job("protected"))
    create_scoring_run(path, run_id="live", options={}, job_ids=["protected"])
    update_scoring_run(path, "live", status=status)
    try:
        with pytest.raises(JobDeletionConflictError):
            soft_delete_jobs(db, ["protected"], confirmed=True)
        assert db.execute("SELECT deleted_at FROM jobs WHERE id='protected'").fetchone()[0] is None
    finally:
        db.close()


def test_stopped_run_rejects_late_checkpoint_and_retains_audit(tmp_path):
    path = tmp_path / "late.db"
    get_db(path).close()
    create_scoring_run(path, run_id="late", options={}, job_ids=["one"])
    update_scoring_run(path, "late", status="stopping")
    update_scoring_run(path, "late", status="paused", remaining_job_ids=["one"])
    assert get_scoring_run(path, "late")["status"] == "stopping"
    update_scoring_run(path, "late", status="stopped")
    update_scoring_run(path, "late", status="completed", remaining_job_ids=[])
    run = get_scoring_run(path, "late")
    assert run["status"] == "stopped"
    assert run["remaining_job_ids"] == ["one"]
    assert run["finished_at"]


def test_restart_recovers_interrupted_end(tmp_path):
    path = tmp_path / "end-restart.db"
    get_db(path).close()
    create_scoring_run(path, run_id="interrupted", options={}, job_ids=["one"])
    update_scoring_run(path, "interrupted", status="stopping")
    assert mark_orphaned_scoring_runs_paused(path) == 1
    assert get_scoring_run(path, "interrupted")["recoverable"] is True


def test_paused_run_still_protects_permanent_deletion(tmp_path):
    path = tmp_path / "permanent.db"
    db = get_db(path)
    try:
        insert_job(db, _job("keep"))
        create_scoring_run(path, run_id="paused", options={}, job_ids=["keep"])
        update_scoring_run(path, "paused", status="paused")
        soft_delete_jobs(db, ["keep"], confirmed=True)
        with pytest.raises(JobDeletionConflictError):
            permanent_delete_jobs(db, ["keep"], confirmed=True, confirmation="PERMANENT_DELETE")
        assert db.execute("SELECT COUNT(*) FROM jobs WHERE id='keep'").fetchone()[0] == 1
    finally:
        db.close()


def test_stopping_run_protects_finished_at_and_diagnostics_from_late_updates(tmp_path):
    path = tmp_path / "stopping-protect.db"
    get_db(path).close()
    create_scoring_run(path, run_id="sp", options={}, job_ids=["one"])
    update_scoring_run(path, "sp", status="running")
    update_scoring_run(path, "sp", status="stopping", pause_reason="用户结束", error="keep-me")

    update_scoring_run(path, "sp", status="completed", remaining_job_ids=[])
    after_completed = get_scoring_run(path, "sp")
    assert after_completed["status"] == "stopping"
    assert after_completed["finished_at"] is None

    update_scoring_run(path, "sp", status="paused", pause_reason="late failure", error="overwrite")
    after_paused = get_scoring_run(path, "sp")
    assert after_paused["status"] == "stopping"
    assert after_paused["pause_reason"] == "用户结束"
    assert after_paused["error"] == "keep-me"

    update_scoring_run(path, "sp", status="running")
    after_running = get_scoring_run(path, "sp")
    assert after_running["status"] == "stopping"
    assert after_running["pause_reason"] == "用户结束"
    assert after_running["error"] == "keep-me"


def test_terminal_scoring_run_rejects_partial_update_without_status(tmp_path):
    path = tmp_path / "immutable-terminal.db"
    get_db(path).close()
    create_scoring_run(path, run_id="done", options={}, job_ids=["one"])
    update_scoring_run(path, "done", status="stopped", progress={"scored": 0}, error="orig")

    update_scoring_run(path, "done", error="late overwrite", progress={"corrupted": True})
    run = get_scoring_run(path, "done")
    assert run["status"] == "stopped"
    assert run["error"] == "orig"
    assert run["progress"] == {"scored": 0}
