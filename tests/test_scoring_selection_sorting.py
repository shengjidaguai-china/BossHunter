"""Malformed stored scores must not outrank legitimate scores in selection.

SQLite sorts by storage class first (NULL < numbers < TEXT < BLOB), so a
corrupted/imported ``score`` stored as TEXT/BLOB -- or a non-finite REAL --
used to sort ahead of every real 0-100 score under ``ORDER BY score DESC``
and steal the limited scoring slots.
"""

from bosshunter.db import get_db, insert_job
from bosshunter.scoring_selection import select_scoring_jobs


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


def _seed(db, job_id: str, score, created_at: str = "2026-01-01 00:00:00") -> None:
	insert_job(db, _job(job_id))
	db.execute(
		"UPDATE jobs SET status = 'scored', score = ?, score_reason = 'evaluated',"
		" created_at = ? WHERE id = ?",
		(score, created_at, job_id),
	)
	db.commit()


def test_malformed_stored_scores_do_not_steal_limited_slots(tmp_path):
	db = get_db(tmp_path / "sorting.db")
	try:
		_seed(db, "legit-90", 90)
		_seed(db, "legit-0", 0)
		_seed(db, "text-score", "abc")
		_seed(db, "blob-score", b"\xff")
		_seed(db, "inf-score", float("inf"))
		_seed(db, "huge-score", 99999)
		_seed(db, "null-score", None)

		limited = select_scoring_jobs(db, scope="all_scored", force_rescore=True, limit=2)
		full = select_scoring_jobs(db, scope="all_scored", force_rescore=True)
	finally:
		db.close()

	assert [job["id"] for job in limited] == ["legit-90", "legit-0"]
	# Legitimate scores first (descending); every malformed value ranks below
	# a real 0, ordered deterministically among themselves.
	assert [job["id"] for job in full[:2]] == ["legit-90", "legit-0"]
	assert {job["id"] for job in full[2:]} == {
		"text-score",
		"blob-score",
		"inf-score",
		"huge-score",
		"null-score",
	}


def test_equal_score_and_created_at_ties_break_deterministically_by_id(tmp_path):
	db = get_db(tmp_path / "ties.db")
	try:
		# Bulk-collected jobs share score 0 and the same created_at second;
		# insertion order must not decide who fits under the limit.
		for job_id in ("job-c", "job-a", "job-b"):
			_seed(db, job_id, 0)
		_seed(db, "newer", 0, created_at="2026-01-02 00:00:00")

		selected = select_scoring_jobs(db, scope="all_scored", force_rescore=True)
	finally:
		db.close()

	assert [job["id"] for job in selected] == ["newer", "job-a", "job-b", "job-c"]
