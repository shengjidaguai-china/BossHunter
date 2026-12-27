import pytest

from bosshunter.db import get_db, insert_job, job_identity_exists


def _job(job_id, **extra):
    return {"id": job_id, "title": "Engineer", "company": "Example", **extra}


def test_insert_strips_identity_so_padded_duplicate_is_ignored(tmp_path):
    db = get_db(tmp_path / "identity.db")
    try:
        assert insert_job(
            db,
            _job("a1", source_platform="zhilian", source_job_id="job-1"),
        )
        assert job_identity_exists(db, "zhilian", " job-1 ")
        # Same platform job with padded identity values must hit the
        # (source_platform, source_job_id) unique index, not add a row.
        assert not insert_job(
            db,
            _job("a2", source_platform=" zhilian ", source_job_id=" job-1 "),
        )
        rows = db.execute(
            "SELECT id, source_platform, source_job_id FROM jobs"
        ).fetchall()
    finally:
        db.close()

    assert [(row["id"], row["source_platform"], row["source_job_id"]) for row in rows] == [
        ("a1", "zhilian", "job-1")
    ]


def test_insert_blank_source_job_id_is_stored_as_null(tmp_path):
    db = get_db(tmp_path / "blank-source.db")
    try:
        assert insert_job(db, _job("a1", source_platform="  ", source_job_id="   "))
        row = db.execute(
            "SELECT source_platform, source_job_id FROM jobs WHERE id = 'a1'"
        ).fetchone()
    finally:
        db.close()

    assert (row["source_platform"], row["source_job_id"]) == ("boss", None)


def test_insert_rejects_blank_job_id(tmp_path):
    db = get_db(tmp_path / "blank-id.db")
    try:
        with pytest.raises(ValueError):
            insert_job(db, _job("   "))
        with pytest.raises(ValueError):
            insert_job(db, _job(""))
        count = db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    finally:
        db.close()

    assert count == 0
