import json
from threading import Event
from urllib.parse import parse_qs, urlsplit
from unittest.mock import call, patch

import pytest

from bosshunter.collection.base import CollectionError, CollectorHooks
from bosshunter.collection.models import PlatformCollectionRequest
from bosshunter.collection.orchestrator import CollectionOrchestrator, normalize_collection_options
from bosshunter.collection.platforms.yupao import YupaoCollector, job_id, matches_search, parse_detail, search_url
from bosshunter.db import get_db, mark_external_jobs_sent


LINK = "https://www.yupao.com/zhaogong/123/abcdef.html?recallAddressId=8"
KEYWORD = "量化 C++ & Python"
CONFIG = {
    "profile": {"allow_internship": True, "filter_unparsed_salary": False},
    "throttle": {"day_off_probability": 0, "send_windows": ["00:00-23:59"]},
}


class Pages:
    def __init__(self):
        self.closed = []
        self.opened = []
        self.detail = {
            "title": "量化研究员招聘", "heading": "量化研究员", "company": "",
            "body": (
                "登录丨注册\n量化研究员\n1.5-2万/月\n职位详情\n举报\n维护因子模型\n职位总结\n工商信息\n"
                "公司名称：\n示例资管\n法定代表人：\n某某\n工作地址\n上海市浦东新区\n搜索\n"
            ),
        }
        self.listing = {"body": "登录/注册\n搜索职位", "links": [LINK, LINK]}

    def new_tab(self, url, background):
        assert url == "about:blank" and background
        return "our-tab"

    def navigate(self, tab, url):
        assert tab == "our-tab"
        self.opened.append(url)
        return True

    def wait_for_load(self, tab, timeout):
        return True

    def evaluate(self, tab, script):
        url = self.opened[-1]
        if job_id(url):
            page = self.detail
        else:
            page = self.listing
        return json.dumps({"url": url, **page})

    def close_tab(self, tab):
        self.closed.append(tab)


def hooks(saved):
    return CollectorHooks(Event(), lambda _: True, lambda job: saved.append(job) is None,
                          lambda message: None, lambda **kwargs: None)


def run(pages, callbacks, city="上海"):
    request = PlatformCollectionRequest("yupao", [KEYWORD], [city], {city: "25"}, max_pages=1)
    collector = YupaoCollector(CONFIG, session=pages, delay=0)
    with patch("bosshunter.collection.platforms.yupao.SendWindowChecker.is_active", return_value=True):
        return collector.collect(request, callbacks)


def test_each_navigation_waits_even_after_an_empty_search():
    pages, callbacks = Pages(), hooks([])
    request = PlatformCollectionRequest("yupao", ["空缺", KEYWORD], ["上海"], {"上海": "25"}, max_pages=1)
    waits = []

    def record_wait(seconds):
        waits.append((len(pages.opened), seconds))
        return False

    with (
        patch("bosshunter.collection.platforms.yupao.SendWindowChecker.is_active", return_value=True),
        patch("bosshunter.collection.platforms.yupao.random.uniform", side_effect=[11, 15, 13]) as sample,
        patch.object(callbacks.stop_event, "wait", side_effect=record_wait),
        patch.object(pages, "evaluate", side_effect=[
            {"url": search_url("25", "空缺"), "body": "暂无职位", "links": []},
            {"url": search_url("25", KEYWORD), **pages.listing},
            {"url": LINK, **pages.detail},
        ]),
    ):
        assert YupaoCollector(CONFIG, session=pages).collect(request, callbacks).status == "completed"

    assert sample.call_args_list == [call(10, 18)] * 3
    assert waits == [(0, 11), (1, 15), (2, 13)]
    assert pages.opened == [search_url("25", "空缺"), search_url("25", KEYWORD), LINK]


def test_stop_during_fixed_wait_closes_tab_without_navigation():
    pages, callbacks = Pages(), hooks([])
    request = PlatformCollectionRequest("yupao", [KEYWORD], ["上海"], {"上海": "25"}, max_pages=1)
    collector = YupaoCollector(CONFIG, session=pages, delay=(3, 3))
    with (
        patch("bosshunter.collection.platforms.yupao.SendWindowChecker.is_active", return_value=True),
        patch.object(callbacks.stop_event, "wait", return_value=True) as wait,
    ):
        assert collector.collect(request, callbacks).reason_code == "user_stopped"
    wait.assert_called_once_with(3)
    assert pages.opened == [] and pages.closed == ["our-tab"]


@pytest.mark.parametrize("delay", [-1, (3, 1), (0, float("inf"))])
def test_invalid_wait_range(delay):
    with pytest.raises(ValueError, match="等待区间"):
        YupaoCollector(CONFIG, delay=delay)


def test_public_search_and_manual_delivery(tmp_path):
    pages = Pages()
    options = normalize_collection_options(CONFIG, {
        "platform_order": ["yupao"],
        "platforms": {"yupao": {"keywords": [KEYWORD], "cities": ["上海"], "city_codes": {"上海": "wrong"},
                                "max_pages": 1}},
    })
    assert options["platforms"]["yupao"]["city_codes"] == {"上海": "25"}
    path = tmp_path / "jobs.db"
    runner = CollectionOrchestrator(CONFIG, db_path=path)
    assert runner.registry.get("yupao").platform == "yupao"
    runner.registry.register("yupao", lambda: YupaoCollector(CONFIG, session=pages, delay=0))
    with patch("bosshunter.collection.platforms.yupao.SendWindowChecker.is_active", return_value=True):
        runner.run(options)
        CollectionOrchestrator(CONFIG, db_path=path, registry=runner.registry).run(options)
    assert pages.closed == ["our-tab", "our-tab"]
    params = parse_qs(urlsplit(pages.opened[0]).query)
    assert params["keywords"] == [KEYWORD]
    conn = get_db(path)
    try:
        rows = conn.execute("SELECT * FROM jobs").fetchall()
        assert len(rows) == 1
        row = dict(rows[0])
        assert row["id"] == "yupao:" + job_id(LINK)
        assert row["url"] == LINK and row["source_keyword"] == KEYWORD
        assert (row["title"], row["company"], row["salary"], row["city"]) == ("量化研究员", "示例资管", "1.5-2万/月", "上海")
        assert "因子" in row["jd"] and "投递要求" not in row["jd"]
        assert mark_external_jobs_sent(conn, [row["id"]], confirmed=True)["affected_count"] == 1
    finally:
        conn.close()


@pytest.mark.parametrize("page,reason", [
    ({"body": "安全验证", "links": []}, "rate_limit"),
    ({"body": "请先登录", "links": []}, "login_required"),
    ({"body": "其他页面", "links": ["https://www.yupao.com.evil.example/zhaogong/1.html"]}, "selector_changed"),
])
def test_blocked_pages_never_persist_or_navigate_further(page, reason):
    pages, saved = Pages(), []
    pages.listing = page
    with pytest.raises(CollectionError) as error:
        run(pages, hooks(saved))
    assert error.value.code == reason
    assert not saved and len(pages.opened) == 1 and pages.closed == ["our-tab"]


def test_filled_banner_skips_only_the_closed_job():
    pages, saved, skipped = Pages(), [], []
    first = dict(pages.detail)
    first["body"] = "已招满\n" + first["body"]
    second = dict(pages.detail)
    second["body"] = second["body"].replace("维护因子模型", "其他团队已招满，本岗位仍在招聘")
    second_link = LINK.replace("/123/", "/456/")
    pages.listing["links"] = [LINK, second_link]
    callbacks = hooks(saved)
    callbacks.on_parse_failed = skipped.append

    with patch.object(pages, "evaluate", side_effect=[
        {"url": search_url("25", KEYWORD), **pages.listing},
        {"url": LINK, **first},
        {"url": second_link, **second},
    ]):
        assert run(pages, callbacks).status == "completed"

    assert skipped == ["职位已下线"]
    assert [job.source_job_id for job in saved] == ["456"]


def test_detail_stop_and_city_mismatch():
    pages, saved = Pages(), []
    pages.detail["body"] = pages.detail["body"].replace("上海", "杭州")
    assert run(pages, hooks(saved)).status == "completed"
    assert saved == []
    pages.detail["body"] = "访问过于频繁"
    with pytest.raises(CollectionError, match="验证或限制访问"):
        run(pages, hooks(saved))
    assert saved == []


def test_invalid_city_untrusted_url_and_search_depth():
    with pytest.raises(ValueError, match="未收录城市"):
        normalize_collection_options({}, {"platform_order": ["yupao"],
            "platforms": {"yupao": {"keywords": ["销售"], "cities": ["未知城市"]}}})
    with pytest.raises(ValueError, match="公开首屏"):
        normalize_collection_options({}, {"platform_order": ["yupao"],
            "platforms": {"yupao": {"keywords": ["销售"], "cities": ["上海"], "max_pages": 2}}})
    for url in ("http://www.yupao.com/zhaogong/1.html", "https://www.yupao.com@other.example/zhaogong/1.html",
                "https://www.yupao.com/qiye/123.html"):
        assert not job_id(url)


def test_canonical_search_preserves_area_keyword_and_page():
    expected = search_url("25", "Java开发")
    pretty = "https://www.yupao.com/topic/a25-example/"
    assert matches_search(expected, pretty, "「上海java开发招聘信息」上海java开发哪里找工作")
    assert not matches_search(expected, pretty, "「上海销售招聘信息」")
    assert not matches_search(expected, pretty.replace("a25-", "a2-"), "「上海java开发招聘信息」")


@pytest.mark.parametrize("title", ["AI 实习生", "Summer Intern", "Backend Internship", "管培生"])
def test_internship_filter_matches_all_shared_terms(title):
    pages, saved, events = Pages(), [], []
    pages.detail["heading"] = title
    pages.detail["body"] = pages.detail["body"].replace("量化研究员", title)
    config = {
        "profile": {"allow_internship": False, "filter_unparsed_salary": False},
        "throttle": {"day_off_probability": 0, "send_windows": ["00:00-23:59"]},
    }
    callbacks = CollectorHooks(
        Event(), lambda _: True, lambda job: saved.append(job) is None,
        lambda message: None, lambda **kwargs: events.append(kwargs),
    )
    request = PlatformCollectionRequest("yupao", [KEYWORD], ["上海"], {"上海": "25"}, max_pages=1)
    with patch("bosshunter.collection.platforms.yupao.SendWindowChecker.is_active", return_value=True):
        result = YupaoCollector(config, session=pages, delay=0).collect(request, callbacks)
    assert result.status == "completed"
    assert saved == []
    assert any(event.get("increment_filtered") for event in events)


def test_internship_filter_allows_terms_when_enabled():
    pages, saved = Pages(), []
    pages.detail["heading"] = "Summer Intern"
    pages.detail["body"] = pages.detail["body"].replace("量化研究员", "Summer Intern")
    assert run(pages, hooks(saved)).status == "completed"
    assert [job.title for job in saved] == ["Summer Intern"]


def test_parse_detail_keeps_thousands_separator_salary():
    pages = Pages()
    pages.detail["body"] = pages.detail["body"].replace("1.5-2万/月", "8,000-15,000元/月")
    candidate = parse_detail(pages.detail, "上海", KEYWORD, LINK)
    assert candidate.salary == "8,000-15,000元/月"


@pytest.mark.parametrize("raw", [
    "not-json{",
    {"url": 123, "title": "搜索", "body": "暂无职位", "links": []},
    {"url": None, "title": "搜索", "body": "暂无职位", "links": []},
])
def test_malformed_page_payload_degrades_to_selector_changed(raw):
    pages, saved = Pages(), []
    with patch.object(pages, "evaluate", return_value=raw):
        with pytest.raises(CollectionError) as error:
            run(pages, hooks(saved))
    assert error.value.code == "selector_changed"
    assert not saved and pages.closed == ["our-tab"]


@pytest.mark.parametrize("listing", [
    {"title": 123, "body": "暂无职位", "links": []},
    {"title": "搜索", "body": 123, "links": []},
    {"title": "搜索", "body": "搜索职位", "links": [123]},
    {"title": "搜索", "body": "搜索职位", "links": LINK},
])
def test_malformed_listing_fields_degrade_to_selector_changed(listing):
    pages, saved = Pages(), []
    pages.listing = listing
    with pytest.raises(CollectionError) as error:
        run(pages, hooks(saved))
    assert error.value.code == "selector_changed"
    assert not saved and pages.closed == ["our-tab"]


def test_malformed_detail_heading_degrades_to_selector_changed():
    pages, saved = Pages(), []
    pages.detail["heading"] = 123
    with pytest.raises(CollectionError) as error:
        run(pages, hooks(saved))
    assert error.value.code == "selector_changed"
    assert not saved


def test_malformed_payload_recovers_on_retry():
    pages, saved = Pages(), []
    with patch.object(pages, "evaluate", side_effect=[
        "not-json{",
        {"url": search_url("25", KEYWORD), **pages.listing},
        {"url": LINK, **pages.detail},
    ]):
        assert run(pages, hooks(saved)).status == "completed"
    assert [job.source_job_id for job in saved] == ["123"]


@pytest.mark.parametrize("jd,expected", [
    ("大专及以下勿投，需本科及以上学历，3年经验。负责后端开发。", "本科"),
    ("谢绝博士后，本科学历即可。负责数据标注。", "本科"),
    ("不招大专，硕士优先。负责算法工作。", "硕士"),
    ("不要求硕士，本科即可。负责运营。", "本科"),
    ("本科以下学历不予考虑，硕士优先。负责研究。", "硕士"),
    ("学历不限，经验优先。负责销售。", "学历不限"),
    ("本科及以上学历。负责开发。", "本科"),
    ("非本科勿投。负责开发。", "本科"),
])
def test_detail_education_ignores_negated_degrees(jd, expected):
    page = {
        "heading": "工程师", "company": "示例公司",
        "body": f"职位详情\n{jd}\n工作地址\n成都市\n公司名称\n示例公司\n",
    }
    candidate = parse_detail(page, "成都", "工程师", LINK)
    assert candidate.education == expected


@pytest.mark.parametrize("city,address,expected", [
    ("深圳", "广东省深圳市南山区科技园", "深圳"),
    ("成都", "四川省成都市武侯区", "成都"),
    ("全国", "广东省深圳市南山区", "深圳"),
    ("全国", "上海市南京西路", "上海"),
    ("上海", "上海市浦东新区", "上海"),
    # A different province-prefixed city stays unreported so the
    # city-mismatch filter still drops it.
    ("上海", "广东省深圳市南山区", "广东省深圳市南山区"),
    # A city name inside a street/building name is not the job's city.
    ("深圳", "广州市深圳大厦", "广州市深圳大厦"),
])
def test_parse_detail_province_prefixed_address_city(city, address, expected):
    page = {
        "heading": "量化研究员", "company": "",
        "body": (
            "量化研究员\n1.5-2万/月\n职位详情\n维护因子模型\n职位总结\n"
            f"公司名称：\n示例资管\n法定代表人：\n某某\n工作地址\n{address}\n搜索\n"
        ),
    }
    candidate = parse_detail(page, city, KEYWORD, LINK)
    assert candidate.city == expected


def test_redirected_detail_skips_only_that_job():
    pages, saved, skipped = Pages(), [], []
    second_link = LINK.replace("/123/", "/456/")
    pages.listing["links"] = [LINK, second_link]
    callbacks = hooks(saved)
    callbacks.on_parse_failed = skipped.append
    redirected = {"url": "https://www.yupao.com/zhaogong/999/other.html", **pages.detail}

    with patch.object(pages, "evaluate", side_effect=[
        {"url": search_url("25", KEYWORD), **pages.listing},
        redirected,
        {"url": second_link, **pages.detail},
    ]):
        assert run(pages, callbacks).status == "completed"

    assert skipped == ["职位详情跳转到了其他岗位"]
    assert [job.source_job_id for job in saved] == ["456"]


def test_unreadable_detail_structure_skips_only_that_job():
    pages, saved, skipped = Pages(), [], []
    second_link = LINK.replace("/123/", "/456/")
    pages.listing["links"] = [LINK, second_link]
    callbacks = hooks(saved)
    callbacks.on_parse_failed = skipped.append
    broken = {**pages.detail, "heading": ""}

    with patch.object(pages, "evaluate", side_effect=[
        {"url": search_url("25", KEYWORD), **pages.listing},
        {"url": LINK, **broken},
        {"url": second_link, **pages.detail},
    ]):
        assert run(pages, callbacks).status == "completed"

    assert len(skipped) == 1
    assert [job.source_job_id for job in saved] == ["456"]


def test_all_details_redirecting_still_surfaces_failure():
    pages, saved = Pages(), []
    redirected = {"url": "https://www.yupao.com/zhaogong/999/other.html", **pages.detail}

    with patch.object(pages, "evaluate", side_effect=[
        {"url": search_url("25", KEYWORD), **pages.listing},
        redirected,
    ]):
        with pytest.raises(CollectionError) as error:
            run(pages, hooks(saved))

    assert error.value.code == "detail_redirected"
    assert not saved
