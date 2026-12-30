"""Test the default Chrome path without connecting to a real recruitment account."""

import json
import shutil
import subprocess
from threading import Event
from unittest.mock import patch

import pytest
import test_web_api_routes as web_routes

from bosshunter.ai.prefilter import quick_score
from bosshunter.ai.scorer import _build_scoring_prompt
from bosshunter.collection.base import CollectorHooks
from bosshunter.collection.models import PlatformCollectionRequest
from bosshunter.collection.orchestrator import CollectionOrchestrator
from bosshunter.collection.platforms.shixiseng_browser import (
    READ_DETAIL,
    READ_RESULTS,
    READ_SESSION,
    BrowserShixisengCollector,
    build_candidate,
    job_url,
    next_results_page,
    search_url,
)
from bosshunter.db import get_active_platform_safety_lock, get_db, insert_job, shixiseng_detail_updates
from bosshunter.platform_safety import PlatformSafetyStop
from bosshunter.web import server
from bosshunter.web.preflight import check_browser_connection

BASE = "https://www.shixiseng.com"
SEARCH = BASE + "/interns?keyword=python"
JOB = BASE + "/intern/inn_sample"


class InstantEvent(Event):
    def wait(self, timeout=None):
        return self.is_set()


class FixtureRuntime:
    def __init__(self, risk=""):
        self.risk = risk
        self.created = 0
        self.opened = []
        self.closed = []

    def get_page_targets(self):
        return [{"id": "search", "url": SEARCH}]

    def new_tab(self, url):
        assert url == "about:blank"
        self.created += 1
        return "results" if self.created == 1 else "detail"

    def navigate(self, tab, url):
        assert tab == ("results" if "/interns?" in url else "detail")
        self.opened.append(url)
        return True

    def close_tab(self, tab):
        self.closed.append(tab)

    def wait_for_load(self, tab, timeout):
        return True

    def evaluate(self, tab, script, timeout):
        if script == READ_SESSION:
            assert tab == "search"
            return {"loggedIn": True}
        if script == READ_RESULTS:
            return {"url": SEARCH, "jobs": [JOB], "next": ""}
        assert tab == "detail" and script == READ_DETAIL
        if self.risk:
            return {"risk": self.risk}
        return {
            "url": JOB,
            "title": "Python 开发实习生",
            "company": "示例公司",
            "jd": "编写数据工具",
            "facts": "150-220/天 上海 本科 4 天／周 实习3个月",
        }


def test_browser_collection_checks_city_keyword_and_terms(tmp_path):
    db = get_db(tmp_path / "jobs.db")
    emitted = []
    hooks = CollectorHooks(
        InstantEvent(),
        lambda c: True,
        lambda c: not emitted.append(c),
        print,
        lambda **_: None,
        last_save_receipt=lambda: {"inserted": bool(emitted)},
    )
    runtime = FixtureRuntime()
    request = PlatformCollectionRequest("shixiseng", ["python"], ["上海"], {})
    with db:
        result = BrowserShixisengCollector({}, db, runtime=runtime).collect(request, hooks)
    assert result.status == "completed"
    [row] = emitted
    assert (row.salary, row.city, row.education) == ("150-220/天", "上海", "本科")
    assert "实习安排：4 天／周，实习3个月" in row.jd
    assert runtime.opened == [search_url("上海", "python"), JOB] and runtime.closed == ["results", "detail"]
    db.close()


def test_readable_pages_are_collected_when_the_load_event_is_delayed(tmp_path):
    class DelayedLoad(FixtureRuntime):
        def wait_for_load(self, tab, timeout):
            return False

    db = get_db(tmp_path / "jobs.db")
    emitted = []
    hooks = CollectorHooks(InstantEvent(), lambda _: True, lambda job: not emitted.append(job), print,
                           lambda **_: None, last_save_receipt=lambda: {"inserted": True})
    runtime = DelayedLoad()
    try:
        result = BrowserShixisengCollector({}, db, runtime=runtime).collect(
            PlatformCollectionRequest("shixiseng", ["Python"], ["上海"], {}), hooks,
        )
        assert result.status == "completed"
        assert [job.source_job_id for job in emitted] == ["inn_sample"]
        assert runtime.closed == ["results", "detail"]
    finally:
        db.close()


@pytest.mark.parametrize(("address", "cities", "facts", "expected_city"), [
    ("上海市浦东新区张江路", ["上海"], "", "上海"),
    ("上海浦东新区张江路", ["上海"], "", "上海"),
    ("北京市海淀区中关村大街1号", ["上海"], "180/天 上海", None),
    ("北京海淀区中关村大街1号", ["上海"], "", None),
    ("北京/海淀区", ["上海"], "", None),
    ("北京市海淀区中关村大街1号", ["全国"], "", "北京"),
    ("北京市海淀区省级研究中心", ["上海"], "", None),
    ("广东省深圳市南山区科技路", ["深圳"], "", "深圳"),
    ("吉林省/长春市/朝阳区", ["吉林"], "", None),
    ("吉林省吉林市昌邑区", ["吉林"], "", "吉林"),
    ("吉林/长春市", ["吉林"], "", "吉林"),
    ("吉林省", ["吉林"], "", ""),
    ("中关村大街1号", ["上海"], "", ""),
    ("北京银行大厦", ["上海"], "", ""),
])
def test_detail_city_filter_recognizes_continuous_addresses(address, cities, facts, expected_city):
    candidate = build_candidate({"url": JOB, "address": address, "facts": facts}, cities, "Python")
    if expected_city is None:
        assert candidate is None
    else:
        assert candidate.city == expected_city


def _read_visible_detail(visible_text, *, posting_header=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = f"""
const location = new URL({json.dumps(JOB)});
const header = {json.dumps(posting_header)};
const document = {{title: 'Python 实习生实习招聘-示例公司-实习僧', readyState: 'complete',
    body: {{innerText: {json.dumps(visible_text)}}}, querySelectorAll: () => [],
    querySelector: selector => selector === '.intern-detail-page .job-header' && header ? {{innerText: header}} : null}};
console.log(JSON.stringify({READ_DETAIL}));
"""
    result = subprocess.run([node, "-e", script], check=True, capture_output=True, text=True, timeout=5)
    return json.loads(result.stdout)


@pytest.mark.parametrize("education_line", ["本科", "学历要求：本科"])
def test_detail_script_preserves_a_standalone_education_line_for_the_candidate(education_line):
    visible_text = (
        f"Python 实习生\n150/天\n{education_line}\n4 天／周\n实习3个月\n职位描述：\n"
        "编写数据工具\n工作地点：\n上海市浦东新区张江路\n公司简介\n示例公司"
    )
    candidate = build_candidate(_read_visible_detail(visible_text), ["上海"], "Python")
    assert (candidate.city, candidate.salary, candidate.education) == ("上海", "150/天", "本科")
    assert "编写数据工具" in candidate.jd


@pytest.mark.parametrize(("header", "address", "expected_city"), [
    ("150/天\n上海", "工作地点：北京市海淀区中关村大街1号", None),
    ("150/天\n北京", "工作地点：\n中关村大街1号", None),
    ("上海市", "工作地点：\n张江路", "上海"),
    ("150/天", "工作地点：\n张江路", ""),
])
def test_detail_script_filters_inline_addresses_and_standalone_cities(header, address, expected_city):
    # The site navigation city is separate from the job's own header.
    rendered = f"上海\n150/天\n{header}\n职位描述：\n编写数据工具\n{address}\n公司简介\n示例公司"
    job = build_candidate(_read_visible_detail(rendered, posting_header=header), ["上海"], "Python")
    if expected_city is None:
        assert job is None
    else:
        assert job.city == expected_city
        assert job.salary == "150/天"


@pytest.mark.parametrize("trailing_section", ["", "\n公司简介\n示例公司", "\n工作地点：上海市浦东新区张江路"])
def test_detail_script_retains_description_without_independent_end_markers(trailing_section):
    rendered = f"150/天\n职位描述：编写数据工具\n维护接口{trailing_section}"
    job = build_candidate(_read_visible_detail(rendered), ["全国"], "Python")
    assert job.jd == "编写数据工具\n维护接口"


@pytest.mark.parametrize("repeated", ["职位描述：", "工作地点：北京市海淀区", "工作地点：[上海/北京]", "投递要求：\n熟悉 SQL", "公司简介：\n行业领先"])
def test_section_labels_repeated_in_the_description_do_not_truncate_it(repeated):
    rendered = (
        f"150/天\n上海\n职位描述：\n{repeated}\n编写数据工具\n投递要求：\n本科\n"
        "工作地点：\n上海市浦东新区张江路\n公司简介\n示例公司\n职位百科"
    )
    job = build_candidate(_read_visible_detail(rendered, posting_header="150/天\n上海"), ["上海"], "Python")
    assert job.jd == f"{repeated}\n编写数据工具"
    assert (job.city, job.company) == ("上海", "示例公司")


@pytest.mark.parametrize(("salary", "days", "months"), [
    ("150－220元/天", "3-5天/周", "实习3-6个月"),
    ("25—35元／小时", "3～5天／周", "实习3至6个月"),
    ("150/天", "5天/周", "实习6个月"),
])
def test_detail_script_preserves_numeric_ranges(salary, days, months):
    rendered = f"{salary}\n{days}\n{months}\n职位描述：\n编写数据工具\n工作地点：\n上海市浦东新区张江路"
    job = build_candidate(_read_visible_detail(rendered), ["上海"], "Python")
    assert job.salary == salary
    assert job.jd == f"实习安排：{days}，{months}\n编写数据工具"


def test_workbench_outcome_matches_the_saved_browser_jobs(tmp_path):
    config = {"_workbench_stop_event": InstantEvent(), "profile": {"allow_internship": True}}
    options = {
        "platform_order": ["shixiseng"],
        "platforms": {"shixiseng": {"cities": ["上海"], "keywords": ["Python"], "max_pages": 1}},
    }
    db_path = tmp_path / "jobs.db"

    def make_collector(config, conn):
        return BrowserShixisengCollector(config, conn, runtime=FixtureRuntime())

    def run():
        with patch("bosshunter.collection.orchestrator.BrowserShixisengCollector", side_effect=make_collector):
            return CollectionOrchestrator(config, db_path=db_path).run(options)

    first = run()
    assert first["status"] == "completed"
    assert first["collected_job_ids"] == ["shixiseng:inn_sample"]
    second = run()
    assert second["status"] == "completed_with_shortage"
    assert second["collected_job_ids"] == []


def test_recollection_fills_old_list_record_without_creating_a_duplicate(tmp_path):
    config = {"_workbench_stop_event": InstantEvent(), "profile": {"allow_internship": True}}
    options = {
        "platform_order": ["shixiseng"],
        "platforms": {"shixiseng": {"cities": ["上海"], "keywords": ["Python"], "max_pages": 1}},
    }
    db_path = tmp_path / "jobs.db"
    db = get_db(db_path)
    old_job = build_candidate({"url": JOB}, ["上海"], "Python", fallback_title="列表职位").as_job_record()
    insert_job(db, old_job)
    with db:
        db.execute("UPDATE jobs SET status='sent', score=85, salary='180/天' WHERE id=?", (old_job["id"],))

    def make_collector(config, conn):
        return BrowserShixisengCollector(config, conn, runtime=FixtureRuntime())

    def run():
        with patch("bosshunter.collection.orchestrator.BrowserShixisengCollector", side_effect=make_collector):
            return CollectionOrchestrator(config, db_path=db_path).run(options)

    try:
        result = run()
        assert result["status"] == "completed" and result["collected_job_ids"] == []
        assert result["platforms"]["shixiseng"]["duplicate"] == 0
        assert "补齐 1 条已有岗位" in result["platforms"]["shixiseng"]["message"]
        [row] = db.execute("SELECT * FROM jobs").fetchall()
        assert (row["title"], row["salary"], row["status"], row["score"]) == ("列表职位", "180/天", "sent", 85)
        assert (row["company"], row["city"], row["education"]) == ("示例公司", "上海", "本科")
        assert "编写数据工具" in row["jd"]
        retry = run()
        assert retry["platforms"]["shixiseng"]["duplicate"] == 1
        with db:
            db.execute("UPDATE jobs SET city='', deleted_at=CURRENT_TIMESTAMP WHERE id=?", (old_job["id"],))
        recycled = run()
        assert recycled["platforms"]["shixiseng"]["duplicate"] == 1
        [row] = db.execute("SELECT city, deleted_at FROM jobs").fetchall()
        assert row["city"] == "" and row["deleted_at"] is not None
    finally:
        db.close()


@pytest.mark.parametrize("changed_meanwhile", [False, True])
def test_recollection_queries_details_once_and_never_overwrites_a_newer_value(tmp_path, changed_meanwhile):
    db_path = tmp_path / "jobs.db"
    db = get_db(db_path)
    old_job = build_candidate({"url": JOB}, ["上海"], "Python", fallback_title="列表职位").as_job_record()
    insert_job(db, old_job)
    lookups = []

    def lookup(conn, job):
        found = shixiseng_detail_updates(conn, job)
        lookups.append(job["source_job_id"])
        if changed_meanwhile:
            with db:
                db.execute("UPDATE jobs SET city='杭州' WHERE id=?", (old_job["id"],))
        return found

    config = {"_workbench_stop_event": InstantEvent(), "profile": {"allow_internship": True}}
    options = {
        "platform_order": ["shixiseng"],
        "platforms": {"shixiseng": {"cities": ["上海"], "keywords": ["Python"], "max_pages": 1}},
    }
    try:
        with patch(
            "bosshunter.collection.orchestrator.BrowserShixisengCollector",
            side_effect=lambda config, conn: BrowserShixisengCollector(config, conn, runtime=FixtureRuntime()),
        ), patch("bosshunter.collection.orchestrator.shixiseng_detail_updates", side_effect=lookup), patch(
            "bosshunter.db.shixiseng_detail_updates", side_effect=lookup,
        ):
            result = CollectionOrchestrator(config, db_path=db_path).run(options)
        assert lookups == ["inn_sample"]
        [row] = db.execute("SELECT city, company FROM jobs").fetchall()
        expected = ("杭州", "公司未知") if changed_meanwhile else ("上海", "示例公司")
        assert tuple(row) == expected
        assert result["platforms"]["shixiseng"]["duplicate"] == int(changed_meanwhile)
    finally:
        db.close()


@pytest.mark.parametrize(("failure", "reason"), [
    ("blocked", "restricted_page"),
    ("login_required", "login_required"),
    ("loading", "selector_changed"),
    ("wrong_job", "selector_changed"),
    ("quota", "daily_detail_limit"),
])
def test_detail_failure_retains_safe_list_cards_and_stops_navigation(tmp_path, failure, reason):
    second_job = BASE + "/intern/inn_second"
    existing_job = BASE + "/intern/inn_existing"
    tracked_job = JOB + "?ref=list"
    wrong_origin = "https://www.shixiseng.com.example.org/intern/inn_wrong"
    non_card_link = BASE + "/intern/inn_noncard"

    class DetailFailure(FixtureRuntime):
        def wait_for_load(self, tab, timeout):
            return failure != "loading" or tab != "detail"

        def evaluate(self, tab, script, timeout):
            if script == READ_RESULTS:
                return {
                    "url": SEARCH, "jobs": [tracked_job, JOB, second_job, wrong_origin, non_card_link, existing_job],
                    "titles": {tracked_job: "列表职位一", JOB: "重复标题", second_job: "列表职位二",
                               wrong_origin: "外站职位", existing_job: "列表里的已有职位"},
                    "next": SEARCH + "&page=2",
                }
            if script == READ_DETAIL and failure == "wrong_job":
                return {"url": second_job, "title": "其他详情", "jd": "不能归到列表职位一"}
            return super().evaluate(tab, script, timeout)

    runtime = DetailFailure(risk=failure)
    db_path = tmp_path / "jobs.db"
    with get_db(db_path) as db:
        insert_job(db, build_candidate({"url": existing_job, "title": "已有职位", "jd": "已有详情"},
                                       ["上海"], "Python").as_job_record())
    db.close()

    def make_collector(config, conn):
        collector = BrowserShixisengCollector(config, conn, runtime=runtime)
        if failure == "quota":
            reserve = collector.guard.reserve

            def reserve_search_only(action, *, daily_limit):
                if action == "detail":
                    raise PlatformSafetyStop("daily_detail_limit")
                reserve(action, daily_limit=daily_limit)

            collector.guard.reserve = reserve_search_only
        return collector

    options = {
        "platform_order": ["shixiseng"],
        "platforms": {"shixiseng": {"cities": ["上海"], "keywords": ["Python"], "max_pages": 2}},
    }
    config = {"_workbench_stop_event": InstantEvent(), "profile": {"allow_internship": True}}
    with patch("bosshunter.collection.orchestrator.BrowserShixisengCollector", side_effect=make_collector):
        result = CollectionOrchestrator(config, db_path=db_path).run(options)

    assert result["status"] == "completed_with_errors"
    assert result["collected_job_ids"] == ["shixiseng:inn_sample", "shixiseng:inn_second"]
    platform = result["platforms"]["shixiseng"]
    assert platform["reason_code"] == reason
    assert "已保留 2 条列表岗位" in platform["message"]
    assert runtime.opened == [search_url("上海", "Python")] + ([JOB] if failure != "quota" else [])
    assert runtime.closed == ["results"] + (["detail"] if failure != "quota" else [])
    db = get_db(db_path)
    try:
        rows = {row["id"]: row for row in db.execute("SELECT * FROM jobs")}
        assert len(rows) == 3 and rows["shixiseng:inn_existing"]["jd"] == "已有详情"
        for job_id, title, url in [("inn_sample", "列表职位一", JOB), ("inn_second", "列表职位二", second_job)]:
            row = rows["shixiseng:" + job_id]
            assert (row["title"], row["url"], row["company"]) == (title, url, "公司未知")
            assert (row["jd"], row["salary"], row["city"]) == ("", "", "")
        assert bool(get_active_platform_safety_lock(db)) == (failure == "blocked")
    finally:
        db.close()


@pytest.mark.parametrize("dialog", ['[role="dialog"]', ".login-dialog"])
@pytest.mark.parametrize("script", [READ_DETAIL, READ_RESULTS, READ_SESSION], ids=["detail", "results", "session"])
def test_visible_access_dialog_after_long_body_stops_all_page_types(script, dialog):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    setup = f"""
const location = new URL({json.dumps(JOB)});
const getComputedStyle = el => ({{visibility: 'visible', opacity: el.opacity}});
const popup = {{opacity: '1', innerText: '访问过于频繁', getClientRects: () => [1]}};
const document = {{
    title: '实习僧', readyState: 'complete', body: {{innerText: '岗位'.repeat(350) + popup.innerText}},
    querySelectorAll: selector => selector.includes({json.dumps(dialog)}) ? [popup] : [],
    querySelector: () => null,
}};
const read = () => {script};
"""
    trial = setup + """
const blocked = read();
popup.innerText = '登录 / 注册';
const expired = read();
popup.opacity = '0';
const hidden = read();
document.body.innerText = '首页\\n登录／注册\\n职位描述：\\n编写数据工具';
console.log(JSON.stringify([blocked.risk, expired.risk, hidden.risk, read().risk]));
"""
    result = subprocess.run([node, "-e", trial], capture_output=True, text=True, check=True, timeout=5)
    blocked, expired, hidden, header = json.loads(result.stdout)
    assert (blocked, expired, header) == ("blocked", "login_required", "login_required")
    assert hidden not in {"blocked", "login_required"}


@pytest.mark.parametrize("description", ["负责登录/注册模块开发", "维护滑块验证与安全验证服务"])
@pytest.mark.parametrize("heading", ["职位描述：\n", "职位描述\n", "职位描述："])
def test_job_description_wording_is_not_mistaken_for_an_access_restriction(heading, description):
    raw = _read_visible_detail(f"首页\n张同学\n150/天\n{heading}{description}\n工作地点：\n上海市浦东新区张江路")
    assert "risk" not in raw
    assert raw["jd"] == description


def test_session_blocks_a_visible_challenge_but_ignores_the_transparent_preload():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    setup = """
const location = {protocol: 'https:', host: 'www.shixiseng.com', pathname: '/'};
const getComputedStyle = el => ({visibility: 'visible', opacity: el.opacity});
const element = (opacity, parentElement = null) => ({opacity, parentElement, getClientRects: () => [1]});
const container = element('0');
const frame = element('1', container);
const document = {
    title: '实习僧', readyState: 'complete', body: {innerText: ''},
    querySelectorAll: selector => selector.includes('captcha') ? [container, frame] :
        selector.includes('.logined') ? [element('1')] : [],
};
"""
    script = setup + f"""
const readSession = () => {READ_SESSION};
const preloaded = readSession();
container.opacity = '1';
const visible = readSession();
console.log(JSON.stringify([preloaded, visible]));
"""
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True, timeout=5)
    assert json.loads(result.stdout) == [{"loggedIn": True}, {"risk": "blocked"}]


def test_links_must_remain_on_site_and_in_the_same_search():
    assert job_url(JOB + "?ref=1") == ("inn_sample", JOB)
    assert not job_url("https://www.shixiseng.com.example.org/intern/inn_sample")
    assert not job_url(BASE.replace("https://", "https://other@") + "/intern/inn_sample")
    assert next_results_page(SEARCH, SEARCH + "&page=2") == SEARCH + "&page=2"
    assert not next_results_page(SEARCH, SEARCH.replace("python", "java") + "&page=2")
    assert not next_results_page(SEARCH, SEARCH + "&page=2&keyword=other")


def test_browser_preflight_uses_existing_shixiseng_tab():
    diagnostics = {"runtime": True, "chrome": True, "targets": FixtureRuntime().get_page_targets()}
    with patch("bosshunter.web.preflight.run_browser_diagnostics", return_value=diagnostics):
        checks = check_browser_connection({}, {"platform_order": ["shixiseng"]})
    assert any(row["id"] == "shixiseng_tab" and row["status"] == "pass" for row in checks)


def test_detail_with_missing_fields_keeps_exact_platform_identity(tmp_path):
    class MissingDetail(FixtureRuntime):
        def evaluate(self, tab, script, timeout):
            if script == READ_RESULTS:
                return {"url": SEARCH, "jobs": [JOB], "titles": {JOB: "结果卡标题"}}
            if script == READ_DETAIL:
                return {"url": JOB}
            return super().evaluate(tab, script, timeout)

    db = get_db(tmp_path / "jobs.db")
    rows = []
    hooks = CollectorHooks(InstantEvent(), lambda _: True, lambda job: not rows.append(job), print,
                           lambda **_: None, last_save_receipt=lambda: {"inserted": True})
    try:
        result = BrowserShixisengCollector({}, db, runtime=MissingDetail()).collect(
            PlatformCollectionRequest("shixiseng", ["Python"], ["上海"], {}), hooks,
        )
        assert result.status == "completed"
        [job] = rows
        assert (job.url, job.storage_id, job.title, job.company) == (JOB, "shixiseng:inn_sample", "结果卡标题", "公司未知")
        assert (job.jd, job.salary, job.city) == ("", "", "")
    finally:
        db.close()


@pytest.mark.parametrize("salary", ["200 元/天", "900元／周", "30元/小时"])
def test_preserved_nonmonthly_units_skip_the_monthly_threshold_in_scoring(salary):
    candidate = build_candidate({"url": JOB, "title": "Python 实习", "company": "示例公司", "facts": salary}, ["全国"], "Python")
    job = candidate.as_job_record()
    config = {"profile": {"allow_internship": True, "salary_min": 15, "filter_unparsed_salary": True}}
    assert job["salary"] == salary
    assert quick_score(job, config)[0] == 100
    assert "岗位使用非月薪单位" in _build_scoring_prompt(job, "合成简历", config)
    assert quick_score(job, {"profile": {"allow_internship": False}})[0] == 0


def test_workbench_search_and_manual_sent_reuse_the_existing_routes(tmp_path):
    old_base = server.BASE_DIR
    server.set_base_dir(tmp_path)
    job = build_candidate({"url": JOB, "title": "Python 实习", "company": "示例公司", "facts": "200 元/天"},
                          ["全国"], "Python").as_job_record()
    db = get_db(server.DATA_DIR / "bosshunter.db")
    try:
        insert_job(db, job)
        insert_job(db, web_routes._job("boss-sample"))
    finally:
        db.close()

    client = web_routes.WebApiRouteTests()
    try:
        status, _, response = client._request("/api/jobs/search?source_platform=shixiseng")
        assert status.startswith("200")
        [row] = json.loads(response)["items"]
        assert (row["id"], row["url"], row["salary"]) == (job["id"], JOB, "200 元/天")
        payload = {"job_ids": [job["id"]]}
        assert client._request("/api/jobs/manual-sent", "POST", payload)[0].startswith("400")
        status, _, response = client._request("/api/jobs/manual-sent", "POST", {**payload, "confirmed": True})
        assert status.startswith("200") and json.loads(response)["affected_count"] == 1
    finally:
        server.set_base_dir(old_base)
