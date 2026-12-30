"""Regression tests for shared internship/trainee title matching across platforms."""

import json
from threading import Event
from unittest.mock import MagicMock, patch

import pytest

from bosshunter.ai.prefilter import _contains_internship_signal, is_internship_title, quick_score
from bosshunter.collection.base import CollectorHooks
from bosshunter.collection.models import PlatformCollectionRequest
from bosshunter.collection.platforms.job51 import _is_internship as job51_is_internship
from bosshunter.collection.platforms.liepin import _is_internship as liepin_is_internship
from bosshunter.collection.platforms.yupao import YupaoCollector, job_id
from bosshunter.collection.platforms.zhilian import _is_internship as zhilian_is_internship
from bosshunter.employment import classify_employment, internship_rejection

FULL_TIME_CONFIG = {
    "profile": {
        "allow_internship": False,
        "filter_unparsed_salary": False,
    }
}

ALLOW_INTERNSHIP_CONFIG = {
    "profile": {
        "allow_internship": True,
        "filter_unparsed_salary": False,
    }
}

BOSS_INTERNSHIP_ONLY_CONFIG = {
    "profile": {
        "allow_internship": True,
        "filter_unparsed_salary": False,
    },
    "platforms": {
        "boss": {
            "search": {
                "filters": {"job_type": ["实习"]},
            }
        }
    },
}


@pytest.mark.parametrize(
    "title",
    [
        "International Business Manager",
        "INTERNATIONAL SALES",
        "国际/International运营经理",
        "Internal Tools Engineer",
        "AIInternalTools",
        "Internal Audit Specialist",
        "InternAL Tools",
        "Internet Product Manager",
        "InternET Engineer",
        "MobileInternet Architect",
        "BackendINTERNAL",
        "MobileINTERNET",
        "Ｉｎｔｅｒｎａｔｉｏｎａｌ Sales",
        "实习生勿投",
        "Python工程师（不招实习生）",
        "实习生导师",
    ],
)
def test_english_words_containing_intern_are_not_falsely_blocked(title):
    assert is_internship_title(title) is False
    assert _contains_internship_signal({"title": title}) is False
    assert zhilian_is_internship(title) is False
    assert job51_is_internship(title, "") is False
    assert liepin_is_internship(title) is False

    score, reason = quick_score(
        {"title": title, "company": "正常科技", "salary": "15-25K", "jd": "负责核心业务开发"},
        FULL_TIME_CONFIG,
    )
    assert score == 100, f"{title} should not be rejected: {reason}"


@pytest.mark.parametrize(
    "title",
    [
        "AI 实习生",
        "Go实习工程师",
        "Backend Intern",
        "Software Engineering Internship",
        "AI Interns",
        "Summer Internships",
        "前端Intern",
        "Intern-算法工程师",
        "AI_Intern_2027",
        "AIIntern",
        "AllIntern",
        "DataIntern",
        "SummerInternship",
        "InternEngineer",
        "internEngineer",
        "internshipDeveloper",
        "BackendINTERN",
        "SummerINTERNSHIP",
        "ＩＮＴＥＲＮ",
        "管培生",
        "2027届市场管培",
        "AI 实习生（不接受短期实习）",
        "暑期实习生（不招日常实习）",
        "不招全职只招实习生",
        "不接受非实习生",
    ],
)
def test_internship_and_trainee_titles_remain_blocked_when_disabled(title):
    assert is_internship_title(title) is True
    assert _contains_internship_signal({"title": title}) is True
    assert zhilian_is_internship(title) is True
    assert job51_is_internship(title, "") is True
    assert liepin_is_internship(title) is True

    score, reason = quick_score(
        {"title": title, "company": "正常科技", "salary": "15-25K", "jd": "负责项目开发"},
        FULL_TIME_CONFIG,
    )
    assert score == 0
    assert reason == "实习/管培岗位"


@pytest.mark.parametrize("title", ["AI 实习生", "Backend Intern", "AIIntern", "管培生", "International Business"])
def test_quick_score_allows_titles_when_internship_enabled(title):
    score, reason = quick_score(
        {"title": title, "company": "正常科技", "salary": "15-25K", "jd": "负责项目开发"},
        ALLOW_INTERNSHIP_CONFIG,
    )
    assert score == 100, f"{title} should pass when allow_internship=True: {reason}"


@pytest.mark.parametrize("title", [None, "", "   "])
def test_empty_or_none_titles_return_false(title):
    assert is_internship_title(title) is False
    assert _contains_internship_signal({"title": title}) is False
    assert zhilian_is_internship(title) is False
    assert job51_is_internship(title, "") is False
    assert liepin_is_internship(title) is False


@pytest.mark.parametrize(
    "title,expected_saved",
    [
        ("International Sales Manager", True),
        ("Internal Tools Engineer", True),
        ("Summer Intern", False),
        ("AIIntern", False),
        ("ＩＮＴＥＲＮ", False),
        ("AI 实习生（不接受短期实习）", False),
    ],
)
def test_yupao_collector_reuses_shared_internship_title_matching(title, expected_saved):
    link = "https://www.yupao.com/zhaogong/123/abcdef.html?recallAddressId=8"

    class OfflinePages:
        def __init__(self):
            self.opened = []
            self.detail = {
                "title": f"{title}招聘",
                "heading": title,
                "company": "",
                "body": (
                    f"登录丨注册\n{title}\n1.5-2万/月\n职位详情\n举报\n负责核心业务\n职位总结\n"
                    "工商信息\n公司名称：\n示例科技\n法定代表人：\n某某\n工作地址\n上海市浦东新区\n搜索\n"
                ),
            }
            self.listing = {"body": "登录/注册\n搜索职位", "links": [link]}

        def new_tab(self, url, background):
            return "tab-1"

        def navigate(self, tab, url):
            self.opened.append(url)
            return True

        def wait_for_load(self, tab, timeout):
            return True

        def evaluate(self, tab, script):
            url = self.opened[-1]
            page = self.detail if job_id(url) else self.listing
            return json.dumps({"url": url, **page})

        def close_tab(self, tab):
            return True

    saved, events = [], []
    config = {
        "profile": {"allow_internship": False, "filter_unparsed_salary": False},
        "throttle": {"day_off_probability": 0, "send_windows": ["00:00-23:59"]},
    }
    callbacks = CollectorHooks(
        Event(),
        lambda _: True,
        lambda job: saved.append(job) is None,
        lambda message: None,
        lambda **kwargs: events.append(kwargs),
    )
    request = PlatformCollectionRequest("yupao", ["测试"], ["上海"], {"上海": "25"}, max_pages=1)
    with patch("bosshunter.collection.platforms.yupao.SendWindowChecker.is_active", return_value=True):
        result = YupaoCollector(config, session=OfflinePages(), delay=0).collect(request, callbacks)
    assert result.status == "completed"
    assert (len(saved) == 1) is expected_saved
    if not expected_saved:
        assert any(
            event.get("increment_filtered") and event.get("message") == "当前设置不接受实习/管培岗位"
            for event in events
        )


@pytest.mark.parametrize("title", ["后端开发（不招Intern）", "有Intern经验优先", "No Interns", "非Intern"])
def test_boss_internship_only_classification_and_sending_guard_unchanged(title):
    """Prefilter title cleanup must not broaden BOSS internship-only send eligibility."""
    from bosshunter.executor.sender import send_greetings

    job = {
        "id": "guard-1",
        "title": title,
        "company": "正常科技",
        "salary": "15-25K",
        "jd": "",
        "greeting": "你好，我对这个岗位很感兴趣",
        "source_platform": "boss",
    }
    assert classify_employment(job) == "unknown"
    assert internship_rejection(job, BOSS_INTERNSHIP_ONLY_CONFIG) == "仅实习：职位类型待核实，禁止自动投递"

    config = {
        **BOSS_INTERNSHIP_ONLY_CONFIG,
        "platforms": {"boss": {"search": {"filters": {"job_type": ["实习"]}}}},
    }
    with patch("bosshunter.executor.sender.get_db", return_value=MagicMock()), \
         patch("bosshunter.executor.sender.PlatformAccessGuard"), \
         patch("bosshunter.executor.sender.get_jobs_ready_to_send", return_value=[job]), \
         patch("bosshunter.executor.sender._send_greeting_once") as send:
        assert send_greetings(config, force=True) == 0
        assert config["_workbench_send_report"]["employment_blocked_ids"] == ["guard-1"]
        send.assert_not_called()


def test_boss_internship_only_sending_guard_still_allows_positive_control():
    """Positive control confirming the mocked send path reaches _send_greeting_once."""
    from bosshunter.executor.sender import send_greetings

    job = {
        "id": "guard-ok",
        "title": "Backend Intern",
        "company": "正常科技",
        "salary": "15-25K",
        "jd": "",
        "greeting": "你好，我对这个实习岗位很感兴趣",
        "source_platform": "boss",
    }
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = {"cnt": 0}
    config = {
        **BOSS_INTERNSHIP_ONLY_CONFIG,
        "platforms": {"boss": {"search": {"filters": {"job_type": ["实习"]}}}},
    }
    with patch("bosshunter.executor.sender.get_db", return_value=db), \
         patch("bosshunter.executor.sender.PlatformAccessGuard"), \
         patch("bosshunter.executor.sender.get_jobs_ready_to_send", return_value=[job]), \
         patch("bosshunter.executor.sender._send_greeting_once", return_value=({"success": True}, None)) as send:
        assert send_greetings(config, force=True) == 1
    assert config["_workbench_send_report"]["employment_blocked_ids"] == []
    send.assert_called_once()
