"""BOSS detail-title fallback must not overwrite the clean list title.

When the detail h1 selectors miss, JS_EXTRACT_DETAIL falls back to
``document.title.split('-')[0]``, which is the whole
``<岗位>招聘_<公司>招聘`` page-title string (the company extractor in the
same script relies on that ``_<company>招聘`` shape). Merging that verbatim
replaces the list card's clean title with a polluted one carrying the
company name (and any 实习/外包/校招 words inside it) into deal-breaker,
internship and recruitment-type checks, storage and AI prompts.
"""

from bosshunter.collection.models import JobCandidate
from bosshunter.collection.platforms.boss import JS_EXTRACT_DETAIL, BossCollector

DETAIL_URL = "https://www.zhipin.com/job_detail/abc123.html"


def _candidate(title):
    return JobCandidate(
        platform="boss",
        source_job_id="abc123",
        title=title,
        company="示例科技",
        url="/job_detail/abc123.html",
        source_keyword="Java",
    )


def test_document_title_fallback_does_not_override_list_title():
    merged = BossCollector._merge_detail(
        _candidate("Java开发工程师"),
        {"title": "Java开发工程师招聘_上海示例科技有限公司招聘", "jd": "负责开发。"},
        DETAIL_URL,
    )
    assert merged.title == "Java开发工程师"


def test_document_title_fallback_parsed_when_list_title_missing():
    merged = BossCollector._merge_detail(
        _candidate(""),
        {"title": "Java开发工程师招聘_上海示例科技有限公司招聘", "jd": "负责开发。"},
        DETAIL_URL,
    )
    assert merged.title == "Java开发工程师"


def test_generic_shell_title_does_not_override_list_title():
    merged = BossCollector._merge_detail(
        _candidate("AI工程师"),
        {"title": "BOSS直聘", "jd": "负责开发。"},
        DETAIL_URL,
    )
    assert merged.title == "AI工程师"


def test_legit_detail_title_still_wins():
    merged = BossCollector._merge_detail(
        _candidate("AI工程师"),
        {"title": "AI资深工程师（大模型方向）", "jd": "负责开发。"},
        DETAIL_URL,
    )
    assert merged.title == "AI资深工程师（大模型方向）"


def test_underscore_title_not_ending_in_zhaopin_is_kept():
    merged = BossCollector._merge_detail(
        _candidate("Java工程师"),
        {"title": "Java工程师_上海", "jd": "负责开发。"},
        DETAIL_URL,
    )
    assert merged.title == "Java工程师_上海"


def test_detail_title_whitespace_is_collapsed():
    merged = BossCollector._merge_detail(
        _candidate("Java开发工程师"),
        {"title": "Java开发工程师\n  15-25K", "jd": "负责开发。"},
        DETAIL_URL,
    )
    assert merged.title == "Java开发工程师 15-25K"


def test_non_string_detail_title_does_not_become_repr():
    for bad in ({"t": 1}, ["Java"], 123, True):
        merged = BossCollector._merge_detail(
            _candidate("Java工程师"),
            {"title": bad, "jd": "负责开发。"},
            DETAIL_URL,
        )
        assert merged.title == "Java工程师", bad


def test_js_fallback_parses_first_document_title_segment():
    # The JS fallback itself must not emit the whole page-title string.
    assert "split('_')[0]" in JS_EXTRACT_DETAIL
