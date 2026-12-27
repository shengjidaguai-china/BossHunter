"""Recruiter-company cleanup must not eat trailing separators on other lines.

The dangling-separator strip ran on every line, so a portfolio URL ending in
"/" lost its slash and a skill list ending in "、" was shortened; the altered
URL then failed the fact-integrity check against the source resume.
"""

from bosshunter.ai import resume

JOB = {"company": "某科技公司", "title": "猎头顾问", "jd": "受客户委托代招"}


def test_untouched_lines_keep_trailing_separators():
    markdown = (
        "# 张三\n"
        "GitHub：https://github.com/foo/\n"
        "技能：Python、Go、\n"
        "## 工作经历\n"
        "- 维护 https://example.com/a/ 的发布流程。\n"
    )
    cleaned = resume._remove_recruiter_company_references(markdown, JOB)
    assert "https://github.com/foo/" in cleaned
    assert "技能：Python、Go、" in cleaned
    assert "https://example.com/a/" in cleaned


def test_company_removal_still_cleans_dangling_separator():
    markdown = "# 张三｜某科技公司\n## 工作经历\n- 目标公司：某科技公司\n- 内容策划。\n"
    cleaned = resume._remove_recruiter_company_references(markdown, JOB)
    assert "某科技公司" not in cleaned
    assert "# 张三\n" in cleaned
    assert "目标公司" not in cleaned
    assert "- 内容策划。" in cleaned


def test_non_recruiter_job_is_unchanged():
    markdown = "# 张三\nGitHub：https://github.com/foo/\n"
    job = {"company": "示例科技有限公司", "title": "运营", "jd": "内容运营"}
    assert resume._remove_recruiter_company_references(markdown, job) == markdown
