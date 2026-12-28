"""Confirmation UI must degrade gracefully on EOF / Ctrl+C instead of crashing."""

from unittest.mock import Mock, patch

import pytest

from bosshunter.ui import confirm
from bosshunter.ui.confirm import show_confirmation


def _job(job_id):
    return {
        "id": job_id,
        "company": "Example",
        "title": "Engineer",
        "salary": "10-20K",
        "score": 88,
        "score_reason": "good match",
        "greeting": "",
    }


def _run(jobs, answers):
    db = Mock()
    with (
        patch.object(confirm, "get_db", return_value=db),
        patch.object(confirm, "get_jobs_pending_confirmation", return_value=jobs),
        patch.object(confirm, "recompute_outsourcing"),
        patch.object(confirm, "update_job_status") as update_status,
        patch.object(confirm, "add_history"),
        patch.object(confirm.Prompt, "ask", side_effect=answers),
    ):
        result = show_confirmation({})
    return result, db, update_status


@pytest.mark.parametrize("exc", [EOFError, KeyboardInterrupt])
def test_eof_or_ctrl_c_at_main_choice_cancels_cleanly(exc):
    result, db, update_status = _run([_job("job-1")], [exc])

    assert result is False
    update_status.assert_not_called()
    db.close.assert_called_once()


def test_ctrl_c_during_individual_selection_keeps_prior_approvals():
    result, db, update_status = _run(
        [_job("job-1"), _job("job-2")],
        ["s", "y", KeyboardInterrupt],
    )

    assert result is True
    update_status.assert_called_once_with(db, "job-1", "approved")
    db.close.assert_called_once()


def test_eof_during_greeting_edit_does_not_approve_job():
    result, db, update_status = _run([_job("job-1")], ["s", "e", EOFError])

    assert result is False
    update_status.assert_not_called()
    db.close.assert_called_once()
