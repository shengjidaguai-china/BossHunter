"""insert_job_if_new must not crash or store reprs on non-scalar fields."""

from bosshunter.db import get_db, insert_job_if_new


def _row(conn, job_id):
    return dict(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())


def test_non_scalar_fields_degrade_to_empty_instead_of_crashing(tmp_path):
    conn = get_db(tmp_path / "t.db")
    inserted = insert_job_if_new(conn, {
        "id": "a1",
        "title": "工程师",
        "company": "某公司",
        "salary": {"min": 10, "max": 20},
        "city": ["成都"],
        "jd": ["职位描述"],
        "url": {"href": "https://example.com"},
        "recruitment_type": {"type": "campus"},
        "source_job_id": {"id": 123},
    })
    assert inserted is True
    row = _row(conn, "a1")
    assert row["salary"] == ""
    assert row["city"] == ""
    assert row["jd"] == ""
    assert row["url"] == ""
    assert row["recruitment_type"] == "unknown"
    assert row["source_job_id"] is None


def test_non_scalar_id_title_company_not_stored_as_repr(tmp_path):
    conn = get_db(tmp_path / "t.db")
    assert insert_job_if_new(conn, {
        "id": {"id": 123}, "title": ["工程师"], "company": {"name": "某公司"},
    }) is False
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0

    assert insert_job_if_new(conn, {
        "id": "a2", "title": ["工程师"], "company": {"name": "某公司"},
    }) is True
    row = _row(conn, "a2")
    assert row["title"] == ""
    assert row["company"] == ""


def test_scalar_values_preserved(tmp_path):
    conn = get_db(tmp_path / "t.db")
    assert insert_job_if_new(conn, {
        "id": 12345,
        "title": "工程师",
        "company": "某公司",
        "salary": 15000,
        "city": None,
        "recruitment_type": "campus",
        "source_platform": "zhilian",
        "source_job_id": 678,
    }) is True
    row = _row(conn, "12345")
    assert row["salary"] == "15000"
    assert row["city"] == ""
    assert row["recruitment_type"] == "campus"
    assert row["source_platform"] == "zhilian"
    assert row["source_job_id"] == "678"
