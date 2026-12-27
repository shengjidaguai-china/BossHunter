from unittest.mock import patch

from bosshunter.db import get_db, insert_job
from bosshunter.executor import sender

OVERLONG = "您好，" + "我做过相关后端项目并负责接口开发。" * 25
EXACT_LIMIT = "您" * 300


def _insert_ready_job(db, job_id, greeting, score):
    insert_job(db, {
        "id": job_id,
        "title": "后端工程师",
        "company": "测试公司",
        "salary": "10-20K",
        "city": "成都",
        "experience": "1-3年",
        "jd": "负责后端开发",
        "hr_name": "HR",
        "hr_title": "招聘",
        "hr_active": "",
        "company_size": "",
        "company_industry": "",
        "url": "https://example.com/job",
    })
    db.execute(
        "UPDATE jobs SET status='ready', greeting=?, greeting_selection='generated', score=? WHERE id=?",
        (greeting, score, job_id),
    )
    db.commit()


def test_overlong_greeting_is_not_sent_and_draft_is_kept_for_editing(tmp_path):
    assert len(OVERLONG) > 300
    db_path = tmp_path / "jobs.db"
    db = get_db(db_path)
    _insert_ready_job(db, "overlong", OVERLONG, 90)
    db.close()

    config = {"throttle": {"daily_limit": 10}}
    with patch.object(sender, "_send_greeting_once") as send_once:
        sent = sender.send_greetings(config, force=True, db_path=db_path)

    assert sent == 0
    send_once.assert_not_called()
    assert config["_workbench_send_report"]["overlong_greeting_ids"] == ["overlong"]
    db = get_db(db_path)
    try:
        row = db.execute(
            "SELECT status, greeting FROM jobs WHERE id='overlong'"
        ).fetchone()
        assert row["status"] == "ready"
        assert row["greeting"] == OVERLONG
    finally:
        db.close()


def test_overlong_greeting_does_not_consume_daily_quota(tmp_path):
    db_path = tmp_path / "jobs.db"
    db = get_db(db_path)
    _insert_ready_job(db, "overlong", OVERLONG, 99)
    _insert_ready_job(db, "exact-limit", EXACT_LIMIT, 80)
    db.close()

    config = {"throttle": {"daily_limit": 1}}
    with patch.object(
        sender, "_send_greeting_once", return_value=({"success": True}, None)
    ) as send_once:
        sent = sender.send_greetings(config, force=True, db_path=db_path)

    assert sent == 1
    send_once.assert_called_once()
    assert send_once.call_args.args[0]["id"] == "exact-limit"
    assert send_once.call_args.args[1] == EXACT_LIMIT
