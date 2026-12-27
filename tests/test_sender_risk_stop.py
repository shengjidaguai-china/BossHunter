"""Sender must stop the batch on captcha/rate-limit, not keep opening pages."""

import json
from unittest.mock import patch

from bosshunter.db import get_db, insert_job, update_job_greeting, update_job_status
from bosshunter.executor import sender


def test_job_page_check_detects_captcha_and_rate_limit():
    scripts = []

    def evaluate(_target, script):
        scripts.append(script)
        # Simulate a captcha page: only a script that actually looks for
        # risk markers can report it.
        if "geetest_panel" in script:
            return json.dumps({"success": False, "error": "captcha",
                               "history_detail": "检测到验证码"})
        return json.dumps({"success": True})

    with patch.object(sender, "get_page_targets", return_value=[]), \
            patch.object(sender, "new_tab", return_value="tab-1"), \
            patch.object(sender, "close_tab") as close_tab, \
            patch.object(sender, "evaluate", side_effect=evaluate), \
            patch.object(sender, "_click_chat_button",
                         return_value={"success": False}) as click:
        result, _ = sender._send_greeting_once(
            {"url": "https://www.zhipin.com/job_detail/x.html", "company": "C", "title": "T"},
            "你好", {"browse_before_greet": False},
        )
    assert result["error"] == "captcha"
    assert not result.get("skip_backoff")
    click.assert_not_called()
    close_tab.assert_called()
    joined = "\n".join(scripts)
    assert "操作过于频繁" in joined
    assert "账号存在异常" in joined


def test_batch_stops_on_captcha_without_marking_job_error(tmp_path):
    db_path = tmp_path / "jobs.db"
    db = get_db(db_path)
    for number in range(2):
        job_id = str(number)
        insert_job(db, {"id": job_id, "title": "Test", "company": "Test",
                        "url": "https://www.zhipin.com/test"})
        update_job_status(db, job_id, "ready")
        update_job_greeting(db, job_id, "Test greeting")
    db.close()
    config = {"throttle": {"day_off_probability": 0}, "safety": {"risk_lock_minutes": 10}}
    with patch.object(sender, "_send_greeting_once",
                      return_value=({"success": False, "error": "captcha",
                                     "history_detail": "检测到验证码"}, None)) as outbound:
        assert sender.send_greetings(config, force=True, db_path=db_path) == 0
    assert outbound.call_count == 1
    assert config["_workbench_send_report"]["stop_reason"] == "captcha"
    db = get_db(db_path)
    statuses = [r[0] for r in db.execute("SELECT status FROM jobs ORDER BY id")]
    lock = db.execute("SELECT reason FROM platform_safety_state").fetchall()
    db.close()
    assert statuses == ["ready", "ready"]
    assert [r[0] for r in lock] == ["captcha"]
