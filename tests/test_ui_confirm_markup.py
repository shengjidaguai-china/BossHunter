"""Confirmation UI must render platform/AI text literally, not as markup.

Job fields (company, title, salary, score reason, greeting) come from
platform pages and model output. Bracket sequences such as "[/]" used to be
parsed as Rich markup, raising MarkupError and killing the whole
confirmation flow before the user could approve anything.
"""

import io
from unittest.mock import patch

import pytest
from rich.console import Console

from bosshunter import db as job_db
from bosshunter.ui.confirm import show_confirmation


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "jobs.db"
    conn = job_db.get_db(path)
    conn.close()
    return path


def add_ready_job(conn, job_id, **fields):
    row = {
        "title": "测试岗位",
        "company": "示例公司",
        "salary": "20K",
        "score": 85,
        "score_reason": "匹配",
        "greeting": "您好",
    }
    row.update(fields)
    conn.execute(
        "INSERT INTO jobs (id, title, company, salary, score, score_reason,"
        " greeting, status) VALUES (?, ?, ?, ?, ?, ?, ?, 'ready')",
        (job_id, row["title"], row["company"], row["salary"], row["score"],
         row["score_reason"], row["greeting"]),
    )
    # Pending-confirmation query only lists ready jobs with an empty
    # greeting or an agent evaluation awaiting approval.
    conn.execute(
        "INSERT INTO history (job_id, action, detail)"
        " VALUES (?, 'agent_evaluated', '')",
        (job_id,),
    )
    conn.commit()


def run_confirm(db_path, answers):
    prompts = iter(answers)
    buffer = io.StringIO()
    with patch("bosshunter.ui.confirm.get_db",
               side_effect=lambda: job_db.get_db(db_path)), \
            patch("bosshunter.ui.confirm.console",
                  Console(file=buffer, width=120)), \
            patch("bosshunter.ui.confirm.Prompt.ask",
                  side_effect=lambda *a, **k: next(prompts)):
        result = show_confirmation({})
    return result, buffer.getvalue()


def test_markup_in_job_fields_does_not_crash_confirmation(db_path):
    conn = job_db.get_db(db_path)
    add_ready_job(
        conn, "job-1",
        company="[/]科技",
        title="[/bold]工程师",
        salary="[/]20K",
        score_reason="理由[/]文本",
        greeting="您好[/]，想了解一下",
    )
    conn.close()

    # "s" = individual selection, then "y" approves the job. Both the
    # summary table and the per-job detail lines render the fields.
    result, output = run_confirm(db_path, ["s", "y"])

    assert result is True
    # Bracket text is shown literally instead of being eaten as markup.
    assert "[/]科技" in output
    assert "[/bold]工程师" in output
    assert "您好[/]" in output

    conn = job_db.get_db(db_path)
    status = conn.execute(
        "SELECT status FROM jobs WHERE id = 'job-1'").fetchone()[0]
    conn.close()
    assert status == "approved"


def test_style_like_company_name_renders_literally(db_path):
    conn = job_db.get_db(db_path)
    add_ready_job(conn, "job-2", company="[red]示例[/red]司")
    conn.close()

    result, output = run_confirm(db_path, ["a"])

    assert result is True
    assert "[red]示例[/red]司" in output
