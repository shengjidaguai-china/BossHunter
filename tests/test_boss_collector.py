import json
import tempfile
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from unittest import TestCase
from unittest.mock import MagicMock
from unittest.mock import patch

from bosshunter.collection.base import CollectorHooks
from bosshunter.collection.models import JobCandidate, PlatformCollectionRequest
from bosshunter.collection.orchestrator import CollectionOrchestrator
from bosshunter.collection.registry import CollectorRegistry
from bosshunter.collection.platforms.boss import (
    JS_DETECT_COLLECTION_RISK,
    JS_EXTRACT_DETAIL,
    JS_EXTRACT_LIST,
    JS_SEARCH_READY,
    JS_VERIFY_SEARCH_PAGE,
    SEARCH_URL,
    BossBrowser,
    BossCollector,
    build_boss_filter_query,
    generate_boss_job_id,
    normalize_boss_search_filters,
)
from bosshunter.db import get_db, get_collected_combos, get_page_progress, mark_combo_collected, upsert_page_progress
from bosshunter.collection_run_store import (
    boss_combo_key, get_collection_run, mark_orphaned_collection_runs_stopped,
)


class BossCollectorUnitTests(TestCase):
    def test_generate_boss_job_id_from_detail_url(self):
        url = "https://www.zhipin.com/job_detail/abc123.html"
        self.assertEqual(generate_boss_job_id(url), "abc123")

    def test_generate_boss_job_id_fallback_to_hash(self):
        url = "https://example.com/some/path"
        job_id = generate_boss_job_id(url)
        self.assertEqual(len(job_id), 16)

    def test_resolve_city_code_from_request(self):
        request = PlatformCollectionRequest(
            "boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1,
        )
        self.assertEqual(BossCollector.resolve_city_code("北京", request), "101010100")

    def test_resolve_city_code_ignores_malformed_custom_code(self):
        for bad in ("101010100&page=99", "10101010O", "abc&sortType=2", "123"):
            with self.subTest(bad=bad):
                request = PlatformCollectionRequest(
                    "boss", ["AI"], ["北京"], {"北京": bad}, max_pages=1,
                )
                self.assertEqual(BossCollector.resolve_city_code("北京", request), "101010100")
        unknown = PlatformCollectionRequest(
            "boss", ["AI"], ["未知地区"], {"未知地区": "abc&sortType=2"}, max_pages=1,
        )
        self.assertIsNone(BossCollector.resolve_city_code("未知地区", unknown))

    def test_resolve_city_code_missing_returns_none(self):
        request = PlatformCollectionRequest(
            "boss", ["AI"], ["未知城市"], {}, max_pages=1,
        )
        self.assertIsNone(BossCollector.resolve_city_code("未知城市", request))

    def test_search_url_format(self):
        self.assertIn("zhipin.com/web/geek/jobs?", SEARCH_URL)
        self.assertIn("{keyword}", SEARCH_URL)
        self.assertIn("{city_code}", SEARCH_URL)

    def test_boss_filters_are_encoded_from_known_options(self):
        query = parse_qs(build_boss_filter_query({
            "job_type": ["全职"],
            "experience": ["应届生", "1-3年"],
            "degree": ["本科"],
            "scale": ["100-499人"],
            "salary": ["10-20K"],
            "industry": ["100001", "100002"],
        }))

        self.assertEqual(query["jobType"], ["1901"])
        self.assertEqual(query["experience"], ["102,104"])
        self.assertEqual(query["degree"], ["203"])
        self.assertEqual(query["scale"], ["303"])
        self.assertEqual(query["salary"], ["405"])
        self.assertEqual(query["industry"], ["100001,100002"])

    def test_job_types_use_boss_search_codes(self):
        for label, code in (("全职", "1901"), ("兼职", "1903"), ("实习", "1902")):
            with self.subTest(label=label):
                query = parse_qs(build_boss_filter_query({"job_type": [label]}))
                self.assertEqual(query, {"jobType": [code]})

    def test_boss_filters_reject_unknown_labels_and_query_injection(self):
        normalized = normalize_boss_search_filters({
            "experience": ["1-3年", "任意经验"],
            "industry": ["100001&sortType=2", "200002"],
            "unexpected": ["value"],
        })

        self.assertEqual(normalized, {
            "experience": ["1-3年"],
            "industry": ["200002"],
        })
        self.assertNotIn("sortType", build_boss_filter_query(normalized))

    def test_list_script_targets_job_card_wrap(self):
        self.assertIn(".job-card-wrap", JS_EXTRACT_LIST)
        self.assertIn(".job-name", JS_EXTRACT_LIST)
        self.assertIn(".job-salary", JS_EXTRACT_LIST)

    def test_detail_script_targets_jd(self):
        self.assertIn(".job-sec-text", JS_EXTRACT_DETAIL)
        self.assertIn(".info-primary", JS_EXTRACT_DETAIL)

    def test_risk_detection_covers_captcha_and_block(self):
        self.assertIn("captcha", JS_DETECT_COLLECTION_RISK)
        self.assertIn("blocked", JS_DETECT_COLLECTION_RISK)
        self.assertIn("rate_limit", JS_DETECT_COLLECTION_RISK)
        self.assertIn("login_required", JS_DETECT_COLLECTION_RISK)


class BossCollectorCollectionTests(TestCase):
    def _make_browser(self, list_jobs=None, detail=None, risk=None):
        if list_jobs is None:
            list_jobs = []
        if detail is None:
            detail = {}
        risk_raw = json.dumps({"risk": risk}) if risk else json.dumps({"risk": None})

        def evaluate(_target, script):
            if script == JS_DETECT_COLLECTION_RISK:
                return risk_raw
            if script == JS_EXTRACT_LIST:
                return json.dumps(list_jobs)
            if script == JS_SEARCH_READY:
                return True
            if script == JS_EXTRACT_DETAIL:
                return json.dumps(detail)
            if script == JS_VERIFY_SEARCH_PAGE:
                return json.dumps({"ready": True, "reason": "structure_present"})
            return "{}"

        return BossBrowser(
            new_tab=lambda url, **_kw: "tab-1",
            close_tab=lambda _t: True,
            evaluate=evaluate,
            navigate=lambda _t, _u: True,
            scroll=lambda *_a, **_kw: True,
            wait_for_load=lambda *_a, **_kw: True,
        )

    def _make_hooks(self):
        collected = []
        return CollectorHooks(
            stop_event=None,
            on_list_candidate=lambda _c: True,
            on_candidate=lambda c: collected.append(c) or True,
            on_parse_failed=lambda _r: None,
            on_event=lambda **_kw: None,
        ), collected

    def _make_throttle(self):
        throttle = MagicMock()
        throttle.wait.return_value = False
        return throttle

    def test_no_valid_city_returns_shortage(self):
        browser = self._make_browser()
        hooks, _ = self._make_hooks()
        result = BossCollector(
            browser=browser,
            throttle_factory=lambda **_kw: self._make_throttle(),
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["未知城市"], {}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.status, "completed_with_shortage")
        self.assertEqual(result.reason_code, "no_valid_city")

    def test_captcha_risk_stops_collection(self):
        browser = self._make_browser(risk="captcha")
        hooks, _ = self._make_hooks()
        result = BossCollector(
            browser=browser,
            throttle_factory=lambda **_kw: self._make_throttle(),
            randint=lambda _a, _b: 5,
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.reason_code, "captcha")

    def test_blocked_risk_stops_collection(self):
        browser = self._make_browser(risk="blocked")
        hooks, _ = self._make_hooks()
        result = BossCollector(
            browser=browser,
            throttle_factory=lambda **_kw: self._make_throttle(),
            randint=lambda _a, _b: 5,
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.reason_code, "blocked")

    def test_rate_limit_risk_stops_collection(self):
        browser = self._make_browser(risk="rate_limit")
        hooks, _ = self._make_hooks()
        result = BossCollector(
            browser=browser,
            throttle_factory=lambda **_kw: self._make_throttle(),
            randint=lambda _a, _b: 7,
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.reason_code, "rate_limit")

    def test_empty_list_reports_no_jobs_instead_of_success(self):
        browser = self._make_browser(list_jobs=[])
        hooks, _ = self._make_hooks()
        result = BossCollector(
            browser=browser,
            throttle_factory=lambda **_kw: self._make_throttle(),
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.status, "completed_with_shortage")
        self.assertEqual(result.reason_code, "no_jobs_for_search")
        self.assertNotIn("已采集完毕", result.message)

    def test_confirmed_empty_keyword_continues_searching_the_same_city(self):
        browser = self._make_browser(
            list_jobs=[{"title": "算法工程师", "url": "/job_detail/match.html"}],
            detail={"title": "算法工程师", "company": "测试公司", "jd": "负责开发"},
        )
        original_evaluate = browser.evaluate
        url = ""
        searches = []

        def navigate(_target, next_url):
            nonlocal url
            url = next_url.replace("/web/geek/job?", "/web/geek/jobs?")
            if "/web/geek/jobs?" in url:
                searches.append(parse_qs(urlparse(url).query)["query"][0])
            return True

        def evaluate(target, script):
            if searches == ["empty search"]:
                if script == JS_EXTRACT_LIST:
                    return "[]"
                if script == JS_VERIFY_SEARCH_PAGE:
                    return {"ready": True, "reason": "confirmed_empty_search", "url": url}
            return original_evaluate(target, script)

        browser.new_tab = lambda first_url, **_kw: navigate("tab-1", first_url) and "tab-1"
        browser.navigate = navigate
        browser.evaluate = evaluate
        checkpoint = MagicMock()
        hooks, collected = self._make_hooks()
        hooks.on_page_complete = checkpoint
        result = BossCollector(
            browser=browser, sleep=lambda _: None,
            throttle_factory=lambda **_: self._make_throttle(),
        ).collect(
            PlatformCollectionRequest("boss", ["empty search", "算法"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )

        self.assertEqual(result.status, "completed", result.message)
        self.assertEqual(searches, ["empty search", "算法"])
        self.assertEqual([job.source_job_id for job in collected], ["match"])
        self.assertEqual([call.args for call in checkpoint.call_args_list], [("北京", "empty search", 1), ("北京", "算法", 1)])

    def test_empty_marker_for_different_search_does_not_complete_keyword(self):
        browser = self._make_browser()
        original_evaluate = browser.evaluate
        browser.evaluate = lambda target, script: (
            {"ready": True, "reason": "confirmed_empty_search",
             "url": SEARCH_URL.format(keyword="other", city_code="101010100")}
            if script == JS_VERIFY_SEARCH_PAGE else original_evaluate(target, script)
        )
        hooks, _ = self._make_hooks()
        hooks.on_page_complete = MagicMock()
        result = BossCollector(browser=browser, sleep=lambda _: None).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.reason_code, "list_load_unconfirmed")
        hooks.on_page_complete.assert_not_called()

    def test_cdp_empty_shell_page_reports_distinct_reason(self):
        risk_raw = json.dumps({"risk": None})
        def evaluate(_target, script):
            if script == JS_DETECT_COLLECTION_RISK:
                return risk_raw
            if script == JS_EXTRACT_LIST:
                return json.dumps([])
            if script == JS_VERIFY_SEARCH_PAGE:
                return json.dumps({"ready": False, "reason": "generic_shell_title"})
            return "{}"
        browser = BossBrowser(
            new_tab=lambda url, **_kw: "tab-1",
            close_tab=lambda _t: True,
            evaluate=evaluate,
            navigate=lambda _t, _u: True,
            scroll=lambda *_a, **_kw: True,
            wait_for_load=lambda *_a, **_kw: True,
        )
        hooks, _ = self._make_hooks()
        result = BossCollector(
            browser=browser,
            throttle_factory=lambda **_kw: self._make_throttle(),
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.status, "completed_with_shortage")
        self.assertEqual(result.reason_code, "cdp_empty_shell")
        self.assertIn("CDP", result.message)

    def test_collection_extracts_candidates(self):
        list_jobs = [
            {
                "title": "AI 工程师",
                "salary": "25-40K",
                "company": "示例科技",
                "experience": "3-5年",
                "education": "本科",
                "url": "/job_detail/abc123.html",
            },
        ]
        detail = {
            "title": "AI 工程师",
            "salary": "25-40K",
            "company": "示例科技",
            "experience": "3-5年",
            "education": "本科",
            "jd": "负责 AI 平台开发与维护。",
            "recruitment_type": "experienced",
            "hr_name": "HR",
            "hr_title": "招聘经理",
        }
        browser = self._make_browser(list_jobs=list_jobs, detail=detail)
        hooks, collected = self._make_hooks()
        result = BossCollector(
            browser=browser,
            throttle_factory=lambda **_kw: self._make_throttle(),
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.reason_code, "search_exhausted")
        self.assertEqual(len(collected), 1)
        self.assertEqual(collected[0].title, "AI 工程师")
        self.assertEqual(collected[0].company, "示例科技")
        self.assertIn("AI 平台开发", collected[0].jd)
        self.assertEqual(collected[0].source_job_id, "abc123")

    def test_callback_stop_ends_collection(self):
        list_jobs = [
            {
                "title": "AI 工程师",
                "salary": "25-40K",
                "company": "示例科技",
                "url": "/job_detail/abc123.html",
            },
        ]
        detail = {
            "title": "AI 工程师",
            "company": "示例科技",
            "jd": "负责 AI 开发。",
        }
        browser = self._make_browser(list_jobs=list_jobs, detail=detail)
        collected = []
        hooks = CollectorHooks(
            stop_event=None,
            on_list_candidate=lambda _c: True,
            on_candidate=lambda c: collected.append(c) or False,
            on_parse_failed=lambda _r: None,
            on_event=lambda **_kw: None,
        )
        result = BossCollector(
            browser=browser,
            throttle_factory=lambda **_kw: self._make_throttle(),
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.reason_code, "callback_stopped")
        self.assertEqual(len(collected), 1)

    def test_list_candidate_extraction(self):
        raw = {
            "title": "Python 开发",
            "salary": "20-30K",
            "company": "测试公司",
            "experience": "1-3年",
            "education": "本科",
            "url": "/job_detail/xyz789.html",
        }
        candidate = BossCollector._list_candidate(raw, "北京", "101010100", "Python")
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.platform, "boss")
        self.assertEqual(candidate.title, "Python 开发")
        self.assertEqual(candidate.company, "测试公司")
        self.assertEqual(candidate.source_job_id, "xyz789")
        self.assertEqual(candidate.city, "北京")

    def test_list_candidate_rejects_missing_url(self):
        raw = {"title": "Python 开发", "company": "测试公司"}
        candidate = BossCollector._list_candidate(raw, "北京", "101010100", "Python")
        self.assertIsNone(candidate)

    def test_list_candidate_normalizes_absolute_url(self):
        # getAttribute('href') returns the literal attribute; if the site
        # switches to absolute hrefs the detail URL must not become
        # https://www.zhipin.comhttps://www.zhipin.com/job_detail/...
        for url in (
            "https://www.zhipin.com/job_detail/xyz789.html?lid=abc",
            "//www.zhipin.com/job_detail/xyz789.html?lid=abc",
        ):
            candidate = BossCollector._list_candidate(
                {"title": "Python 开发", "url": url}, "北京", "101010100", "Python")
            self.assertIsNotNone(candidate)
            self.assertEqual(candidate.url, "/job_detail/xyz789.html?lid=abc")
            self.assertEqual(candidate.source_job_id, "xyz789")

    def test_list_candidate_rejects_foreign_or_non_job_url(self):
        for url in (
            "https://evil.example/job_detail/xyz789.html",
            "https://www.zhipin.com@evil.example/job_detail/xyz789.html",
            "javascript:alert(1)",
            "/web/geek/jobs?query=Python",
            "https://www.zhipin.com/web/geek/jobs",
        ):
            candidate = BossCollector._list_candidate(
                {"title": "Python 开发", "url": url}, "北京", "101010100", "Python")
            self.assertIsNone(candidate, url)

    def test_merge_detail_combines_fields(self):
        base = JobCandidate(
            platform="boss",
            source_job_id="abc123",
            title="AI 工程师",
            company="示例科技",
            url="/job_detail/abc123.html",
            source_keyword="AI",
        )
        detail = {
            "title": "AI 资深工程师",
            "salary": "30-50K",
            "company": "示例科技集团",
            "jd": "负责 AI 架构设计。",
            "hr_name": "张经理",
            "hr_title": "HRD",
            "recruitment_type": "experienced",
        }
        merged = BossCollector._merge_detail(base, detail, "https://www.zhipin.com/job_detail/abc123.html")
        self.assertEqual(merged.title, "AI 资深工程师")
        self.assertEqual(merged.salary, "30-50K")
        self.assertIn("AI 架构", merged.jd)
        self.assertEqual(merged.hr_name, "张经理")
        self.assertEqual(merged.url, "https://www.zhipin.com/job_detail/abc123.html")

    def test_merge_detail_falls_back_to_candidate(self):
        base = JobCandidate(
            platform="boss",
            source_job_id="abc123",
            title="AI 工程师",
            company="示例科技",
            url="/job_detail/abc123.html",
            source_keyword="AI",
        )
        detail = {"jd": "负责开发。"}
        merged = BossCollector._merge_detail(base, detail, "https://www.zhipin.com/job_detail/abc123.html")
        self.assertEqual(merged.title, "AI 工程师")
        self.assertEqual(merged.company, "示例科技")


class BossFreshSearchTests(TestCase):
    """Each run refreshes search results, regardless of old checkpoints."""

    def test_power_loss_resumes_original_run_and_replays_only_unfinished_page(self):
        class PowerLoss(BaseException):
            pass

        searches = []
        current = {}
        crash = True
        page_jobs = {("AI", 1): ["a"], ("AI", 2): ["b"],
                     ("产品", 1): ["c", "d"], ("产品", 2): ["e"]}

        def navigate(_target, url):
            current["url"] = url
            if "/web/geek/jobs?" in url:
                query = parse_qs(urlparse(url).query)
                current["search"] = (query["query"][0], int(query.get("page", [1])[0]))
                searches.append(current["search"])
            return True

        def evaluate(_target, script):
            if script == JS_DETECT_COLLECTION_RISK:
                return '{"risk": null}'
            if script == JS_EXTRACT_LIST:
                return json.dumps([{**self._job(), "url": f"/job_detail/{job}.html"}
                                   for job in page_jobs[current["search"]]])
            if script == JS_EXTRACT_DETAIL:
                if crash and current["url"].endswith("/d.html"):
                    raise PowerLoss()
                return json.dumps({"title": "AI 工程师", "company": "测试公司", "jd": "负责开发"})
            return "{}"

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.db"
            def registry():
                browser = self._make_browser()
                browser.navigate = navigate
                browser.new_tab = lambda url, **_: navigate("tab", url) and "tab"
                browser.evaluate = evaluate
                return CollectorRegistry({"boss": lambda: BossCollector(
                    browser=browser, sleep=lambda _: None,
                    throttle_factory=lambda **_: self._make_throttle(),
                )})
            options = {"platform_order": ["boss"], "auto_score": False, "platforms": {"boss": {
                "keywords": ["AI", "产品"], "cities": ["北京"], "max_pages": 2, "sort": "newest",
            }}}
            with self.assertRaises(PowerLoss):
                CollectionOrchestrator({}, db_path=db_path, registry=registry(), run_id="interrupted").run(options)
            interrupted = get_collection_run(db_path, "interrupted")
            self.assertEqual(interrupted["boss_checkpoint"]["pages"], {boss_combo_key("北京", "AI"): 2})
            self.assertEqual(interrupted["collected_job_ids"], ["a", "b", "c"])
            self.assertFalse(interrupted["can_resume"])  # Still running until restart reconciliation.
            self.assertEqual(mark_orphaned_collection_runs_stopped(db_path), 1)
            self.assertTrue(get_collection_run(db_path, "interrupted")["can_resume"])

            crash = False
            searches.clear()
            # Neither a changed default nor edited request can replace the original search.
            resumed = CollectionOrchestrator(
                {"search": {"keywords": ["changed"], "cities": ["上海"]}},
                db_path=db_path, registry=registry(), task_id="new-worker",
            ).run({"resume_run_id": "interrupted", "platforms": {"boss": {"keywords": ["ignored"]}}})
            self.assertEqual(searches, [("产品", 1), ("产品", 2)])
            self.assertEqual(resumed["run_id"], "interrupted")
            self.assertEqual(resumed["collected_job_ids"], ["a", "b", "c", "d", "e"])
            saved = get_collection_run(db_path, "interrupted")
            self.assertEqual(saved["task_id"], "new-worker")
            self.assertFalse(saved["can_resume"])
            self.assertEqual(saved["options"]["platforms"]["boss"]["keywords"], ["AI", "产品"])
            with self.assertRaises(ValueError):
                CollectionOrchestrator({}, db_path=db_path, registry=registry()).run({"resume_run_id": "interrupted"})

            # A new task ignores even this freshly completed run's checkpoints.
            searches.clear()
            page_jobs[("AI", 1)].append("latest")
            fresh = CollectionOrchestrator({}, db_path=db_path, registry=registry()).run(options)
            self.assertEqual(searches, list(page_jobs))
            self.assertEqual(fresh["collected_job_ids"], ["latest"])
            conn = get_db(db_path)
            self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0], 6)
            conn.close()

    def test_failed_save_or_failed_page_never_advances_past_the_gap(self):
        for failure in ("save", "page"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                db_path = Path(tmp) / "jobs.db"
                browser = self._make_browser(list_jobs=[self._job()])
                current_page = {"value": 1}
                def remember_page(url):
                    if "/web/geek/jobs?" in url:
                        current_page["value"] = int(parse_qs(urlparse(url).query).get("page", [1])[0])
                original_evaluate = browser.evaluate
                browser.evaluate = lambda target, script: (
                    json.dumps([{**self._job(), "url": f"/job_detail/page{current_page['value']}.html"}])
                    if script == JS_EXTRACT_LIST else original_evaluate(target, script)
                )
                browser.navigate = lambda target, url: remember_page(url) or True
                if failure == "page":
                    opens = iter([None, "tab"])
                    browser.new_tab = lambda url, **_: remember_page(url) or next(opens)
                registry = CollectorRegistry({"boss": lambda: BossCollector(
                    browser=browser, sleep=lambda _: None,
                    throttle_factory=lambda **_: self._make_throttle(),
                )})
                options = {"platform_order": ["boss"], "platforms": {"boss": {
                    "keywords": ["AI"], "cities": ["北京"], "max_pages": 2,
                }}}
                if failure == "save":
                    from bosshunter.collection.orchestrator import insert_job_if_new
                    attempts = []
                    def save_after_failure(*args):
                        attempts.append(True)
                        if len(attempts) == 1:
                            raise RuntimeError("disk full")
                        return insert_job_if_new(*args)
                    with patch("bosshunter.collection.orchestrator.insert_job_if_new",
                               side_effect=save_after_failure):
                        result = CollectionOrchestrator({}, db_path=db_path, registry=registry).run(options)
                else:
                    result = CollectionOrchestrator({}, db_path=db_path, registry=registry).run(options)
                run = get_collection_run(db_path, result["run_id"])
                self.assertEqual(run["boss_checkpoint"]["pages"], {})
                self.assertTrue(run["can_resume"])
                # Once the failure is fixed, the same task can advance checkpoints again.
                browser.new_tab = lambda url, **_: remember_page(url) or "tab"
                resumed = CollectionOrchestrator({}, db_path=db_path, registry=registry).run({"resume_run_id": result["run_id"]})
                self.assertFalse(get_collection_run(db_path, resumed["run_id"])["can_resume"])

    def test_repeated_runs_find_new_jobs_despite_old_word_and_page_checkpoints(self):
        jobs = [self._job()]
        browser = self._make_browser(list_jobs=jobs)
        browser.new_tab = MagicMock(wraps=browser.new_tab)
        browser.navigate = MagicMock(wraps=browser.navigate)
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.db"
            conn = get_db(db_path)
            self.addCleanup(conn.close)
            # Both completed words and page checkpoints beyond max_pages used to skip searches.
            mark_combo_collected(conn, "boss", "北京", "AI")
            upsert_page_progress(conn, "boss", "北京", "AI", 5)
            upsert_page_progress(conn, "boss", "北京", "产品", 5)
            registry = CollectorRegistry({"boss": lambda: BossCollector(
                browser=browser, safety_conn=conn, sleep=lambda _: None,
                throttle_factory=lambda **_: self._make_throttle(),
                config={"platforms": {"boss": {"search": {"resume_ttl_hours": 720}}}},
            )})
            options = {"platform_order": ["boss"], "auto_score": False, "platforms": {"boss": {
                "keywords": ["AI", "产品"], "cities": ["北京"], "max_pages": 1, "sort": "default",
            }}}
            first = CollectionOrchestrator({}, db_path=db_path, registry=registry).run(options)
            jobs.append({**self._job(), "url": "/job_detail/new002.html"})
            second = CollectionOrchestrator({}, db_path=db_path, registry=registry).run(options)
            self.assertEqual(first["collected_job_ids"], ["test001"])
            self.assertEqual(second["collected_job_ids"], ["new002"])
            self.assertEqual(second["platforms"]["boss"]["seen"], 4)
            self.assertEqual(second["platforms"]["boss"]["duplicate"], 3)
            self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0], 2)
            urls = [call.args[0] for call in browser.new_tab.call_args_list]
            urls += [call.args[1] for call in browser.navigate.call_args_list if "/web/geek/jobs?" in call.args[1]]
            searches = [parse_qs(urlparse(url).query) for url in urls]
            for keyword in ("AI", "产品"):
                for page in ("1",):
                    self.assertEqual(sum(
                        query["query"] == [keyword] and query.get("page", ["1"]) == [page]
                        for query in searches
                    ), 2)
            details = [call for call in browser.navigate.call_args_list if "/job_detail/" in call.args[1]]
            self.assertEqual(len(details), 2)  # Known IDs never open a detail page again.
            conn.close()

    def test_empty_or_failed_search_is_not_checkpointed(self):
        for raw in ("[]", None, "not-json", '[{"title": "missing URL"}]'):
            with self.subTest(raw=raw), tempfile.TemporaryDirectory() as tmp, closing(get_db(Path(tmp) / "jobs.db")) as conn:
                browser = self._make_browser()
                original_evaluate = browser.evaluate
                browser.evaluate = lambda target, script: (
                    raw if script == JS_EXTRACT_LIST else original_evaluate(target, script)
                )
                hooks, collected = self._make_hooks()
                result = BossCollector(
                    browser=browser, safety_conn=conn, sleep=lambda _: None,
                    throttle_factory=lambda **_: self._make_throttle(),
                ).collect(
                    PlatformCollectionRequest("boss", ["AI"], ["北京"], {}, max_pages=1), hooks,
                )
                self.assertEqual(result.status, "failed" if raw == "[]" else "completed_with_shortage")
                if raw == "[]":
                    self.assertEqual(result.reason_code, "list_load_unconfirmed")
                self.assertEqual(collected, [])
                self.assertEqual(get_collected_combos(conn, "boss"), set())
                self.assertEqual(get_page_progress(conn, "boss", "北京", "AI"), 0)
                conn.close()

    def test_later_success_does_not_checkpoint_over_failed_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = get_db(Path(tmp) / "jobs.db")
            self.addCleanup(conn.close)
            browser = self._make_browser(list_jobs=[self._job()])
            browser.new_tab = MagicMock(side_effect=[None, "tab-1"])
            hooks, collected = self._make_hooks()
            result = BossCollector(
                browser=browser, safety_conn=conn, sleep=lambda _: None,
                throttle_factory=lambda **_: self._make_throttle(),
            ).collect(
                PlatformCollectionRequest("boss", ["AI"], ["北京"], {}, max_pages=2), hooks,
            )
            self.assertEqual(len(collected), 1)
            self.assertEqual(result.reason_code, "incomplete_search")
            self.assertEqual(get_collected_combos(conn, "boss"), set())
            self.assertEqual(get_page_progress(conn, "boss", "北京", "AI"), 0)
            conn.close()

    def _make_browser(self, list_jobs=None, detail=None, risk=None):
        if list_jobs is None:
            list_jobs = []
        if detail is None:
            detail = {"title": "AI 工程师", "company": "测试公司", "jd": "负责开发"}
        risk_raw = json.dumps({"risk": risk}) if risk else json.dumps({"risk": None})

        def evaluate(_target, script):
            if script == JS_DETECT_COLLECTION_RISK:
                return risk_raw
            if script == JS_EXTRACT_LIST:
                return json.dumps(list_jobs)
            if script == JS_EXTRACT_DETAIL:
                return json.dumps(detail)
            if script == JS_VERIFY_SEARCH_PAGE:
                return json.dumps({"ready": True, "reason": "structure_present"})
            return "{}"

        return BossBrowser(
            new_tab=lambda url, **_kw: "tab-1",
            close_tab=lambda _t: True,
            evaluate=evaluate,
            navigate=lambda _t, _u: True,
            scroll=lambda *_a, **_kw: True,
            wait_for_load=lambda *_a, **_kw: True,
        )

    def _make_hooks(self):
        collected = []
        return CollectorHooks(
            stop_event=None,
            on_list_candidate=lambda _c: True,
            on_candidate=lambda c: collected.append(c) or True,
            on_parse_failed=lambda _r: None,
            on_event=lambda **_kw: None,
        ), collected

    def _make_throttle(self):
        throttle = MagicMock()
        throttle.wait.return_value = False
        return throttle

    def _job(self):
        return {
            "title": "AI 工程师",
            "salary": "20-30K",
            "company": "测试公司",
            "experience": "3-5年",
            "education": "本科",
            "url": "/job_detail/test001.html",
        }



class BossEdgeCaseTests(TestCase):
    """boss.py 边界与异常路径。"""

    def test_normalize_filters_non_dict_returns_empty(self):
        from bosshunter.collection.platforms.boss import normalize_boss_search_filters
        self.assertEqual(normalize_boss_search_filters(None), {})
        self.assertEqual(normalize_boss_search_filters("not a dict"), {})
        self.assertEqual(normalize_boss_search_filters([1, 2]), {})

    def test_wait_or_stop_with_stop_event_set(self):
        from threading import Event
        from bosshunter.collection.platforms.boss import _wait_or_stop
        stop = Event()
        stop.set()
        self.assertTrue(_wait_or_stop(stop, 10))

    def test_wait_or_stop_sleeps_without_event(self):
        from bosshunter.collection.platforms.boss import _wait_or_stop
        slept = []
        result = _wait_or_stop(None, 0.5, sleep=slept.append)
        self.assertFalse(result)
        self.assertEqual(slept, [0.5])

    def test_wait_or_stop_clamps_negative_seconds(self):
        from bosshunter.collection.platforms.boss import _wait_or_stop
        slept = []
        result = _wait_or_stop(None, -0.5, sleep=slept.append)
        self.assertFalse(result)
        self.assertEqual(slept, [0.0])

    def test_positive_int_invalid_returns_default(self):
        from bosshunter.collection.platforms.boss import _positive_int
        self.assertEqual(_positive_int("abc", 60), 60)
        self.assertEqual(_positive_int(None, 150), 150)
        self.assertEqual(_positive_int(0, 60), 1)
        self.assertEqual(_positive_int(-5, 60), 1)
        self.assertEqual(_positive_int(10, 60), 10)
        # YAML .inf/.nan are legal float literals in hand-edited config.
        self.assertEqual(_positive_int(float("inf"), 60), 60)
        self.assertEqual(_positive_int(float("-inf"), 60), 60)
        self.assertEqual(_positive_int(float("nan"), 60), 60)

    def test_bounded_float_invalid_returns_default(self):
        from bosshunter.collection.platforms.boss import _bounded_float
        self.assertEqual(_bounded_float("abc", 1.5, 1.0, 5.0), 1.5)
        self.assertEqual(_bounded_float(None, 1.5, 1.0, 5.0), 1.5)
        self.assertEqual(_bounded_float(0.5, 1.5, 1.0, 5.0), 1.0)
        self.assertEqual(_bounded_float(10.0, 1.5, 1.0, 5.0), 5.0)
        self.assertEqual(_bounded_float(2.0, 1.5, 1.0, 5.0), 2.0)
        # NaN must fall back to the default, not slip through min/max and
        # silently disable the collection delay multiplier.
        self.assertEqual(_bounded_float(float("nan"), 1.5, 1.0, 5.0), 1.5)
        self.assertEqual(_bounded_float(float("inf"), 1.5, 1.0, 5.0), 5.0)
        self.assertEqual(_bounded_float(float("-inf"), 1.5, 1.0, 5.0), 1.0)

    def test_list_candidate_non_dict_returns_none(self):
        self.assertIsNone(BossCollector._list_candidate("not dict", "北京", "101010100", "AI"))
        self.assertIsNone(BossCollector._list_candidate(None, "北京", "101010100", "AI"))

    def _make_failing_browser(self):
        return BossBrowser(
            new_tab=lambda url, **_kw: None,
            close_tab=lambda _t: True,
            evaluate=lambda _t, _s: "{}",
            navigate=lambda _t, _u: False,
            scroll=lambda *_a, **_kw: True,
            wait_for_load=lambda *_a, **_kw: True,
        )

    def test_consecutive_new_tab_failures_stop_collection(self):
        hooks = CollectorHooks(
            stop_event=None,
            on_list_candidate=lambda _c: True,
            on_candidate=lambda _c: True,
            on_parse_failed=lambda _r: None,
            on_event=lambda **_kw: None,
        )
        result = BossCollector(
            browser=self._make_failing_browser(),
            throttle_factory=lambda **_kw: MagicMock(),
            randint=lambda _a, _b: 5,
            config={"collection": {"max_consecutive_page_failures": 1}},
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.status, "completed_with_shortage")
        self.assertEqual(result.reason_code, "consecutive_page_failures")

    def test_invalid_list_json_counts_as_page_failure(self):
        calls = {"n": 0}

        def evaluate(_target, script):
            if script == JS_DETECT_COLLECTION_RISK:
                return json.dumps({"risk": None})
            if script == JS_EXTRACT_LIST:
                calls["n"] += 1
                return "not-json{{{"
            return "{}"

        browser = BossBrowser(
            new_tab=lambda url, **_kw: "tab-1",
            close_tab=lambda _t: True,
            evaluate=evaluate,
            navigate=lambda _t, _u: True,
            scroll=lambda *_a, **_kw: True,
            wait_for_load=lambda *_a, **_kw: True,
        )
        parse_failures = []
        hooks = CollectorHooks(
            stop_event=None,
            on_list_candidate=lambda _c: True,
            on_candidate=lambda _c: True,
            on_parse_failed=parse_failures.append,
            on_event=lambda **_kw: None,
        )
        result = BossCollector(
            browser=browser,
            throttle_factory=lambda **_kw: MagicMock(),
            randint=lambda _a, _b: 5,
            config={"collection": {"max_consecutive_page_failures": 2}},
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=2),
            hooks,
        )
        self.assertEqual(result.status, "completed_with_shortage")
        self.assertEqual(result.reason_code, "consecutive_page_failures")
        self.assertTrue(parse_failures)

    def test_stop_event_stops_collection(self):
        from threading import Event
        stop = Event()
        stop.set()
        browser = BossBrowser(
            new_tab=lambda url, **_kw: "tab-1",
            close_tab=lambda _t: True,
            evaluate=lambda _t, _s: json.dumps({"risk": None}),
            navigate=lambda _t, _u: True,
            scroll=lambda *_a, **_kw: True,
            wait_for_load=lambda *_a, **_kw: True,
        )
        hooks = CollectorHooks(
            stop_event=stop,
            on_list_candidate=lambda _c: True,
            on_candidate=lambda _c: True,
            on_parse_failed=lambda _r: None,
            on_event=lambda **_kw: None,
        )
        result = BossCollector(
            browser=browser,
            throttle_factory=lambda **_kw: MagicMock(),
            randint=lambda _a, _b: 5,
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.reason_code, "user_stopped")

    def test_close_tab_failure_still_recycles_both_tabs_and_keeps_result(self):
        # Scroll-list mode owns two tabs (search + detail). Closing is
        # best-effort cleanup: if closing the detail tab raises (e.g. the
        # browser runtime died mid-run), the search tab must still be
        # recycled and the finished collection result must not be replaced
        # by the cleanup error.
        from bosshunter.collection.platforms.boss import JS_IS_SCROLL_LIST

        job = {
            "title": "AI 工程师", "salary": "20-30K", "company": "测试公司",
            "experience": "3-5年", "education": "本科",
            "url": "/job_detail/test001.html",
        }
        detail = {"title": "AI 工程师", "company": "测试公司", "jd": "负责开发"}

        def evaluate(_target, script):
            if script == JS_DETECT_COLLECTION_RISK:
                return json.dumps({"risk": None})
            if script == JS_EXTRACT_LIST:
                return json.dumps([job])
            if script == JS_EXTRACT_DETAIL:
                return json.dumps(detail)
            if script == JS_IS_SCROLL_LIST:
                return True
            return "{}"

        opened = iter(["search-tab", "detail-tab"])
        closed = []

        def close_tab(target):
            closed.append(target)
            raise RuntimeError("browser runtime gone")

        browser = BossBrowser(
            new_tab=lambda url, **_kw: next(opened),
            close_tab=close_tab,
            evaluate=evaluate,
            navigate=lambda _t, _u: True,
            scroll=lambda *_a, **_kw: True,
            wait_for_load=lambda *_a, **_kw: True,
        )
        collected = []
        hooks = CollectorHooks(
            stop_event=None,
            on_list_candidate=lambda _c: True,
            on_candidate=lambda c: collected.append(c) or True,
            on_parse_failed=lambda _r: None,
            on_event=lambda **_kw: None,
        )
        throttle = MagicMock()
        throttle.wait.return_value = False
        result = BossCollector(
            browser=browser,
            sleep=lambda _: None,
            throttle_factory=lambda **_kw: throttle,
        ).collect(
            PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
            hooks,
        )
        self.assertEqual(closed, ["detail-tab", "search-tab"])
        self.assertEqual(len(collected), 1)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.reason_code, "search_exhausted")


class BossDetailScriptTests(TestCase):
    def test_detail_script_reads_hr_card_before_company_attr(self):
        """HR name and status live in .job-boss-info; .boss-info-attr only has company and title."""
        from bosshunter.collection.platforms.boss import JS_EXTRACT_DETAIL

        self.assertIn(".job-boss-info", JS_EXTRACT_DETAIL)
        self.assertIn(".boss-online-tag", JS_EXTRACT_DETAIL)
        self.assertIn("boss-active-time", JS_EXTRACT_DETAIL)
        self.assertLess(JS_EXTRACT_DETAIL.index("const bossCard"), JS_EXTRACT_DETAIL.index("const bossAttr"))

    def test_activity_pattern_is_shared_by_extraction_and_name_cleanup(self):
        from bosshunter.collection.platforms.boss import HR_ACTIVE_PATTERN, JS_EXTRACT_DETAIL

        self.assertNotIn("__HR_ACTIVE_PATTERN__", JS_EXTRACT_DETAIL)
        self.assertEqual(JS_EXTRACT_DETAIL.count(HR_ACTIVE_PATTERN), 2)

    def test_activity_pattern_covers_every_card_label(self):
        import re

        from bosshunter.collection.platforms.boss import HR_ACTIVE_PATTERN

        labels = [
            "在线", "刚刚活跃", "今日活跃", "本周活跃", "本月活跃", "半年前活跃",
            "3日内活跃", "3天内活跃", "两天内活跃", "2周内活跃", "二周内活跃", "2月内活跃", "3个月内活跃", "十天内活跃",
        ]
        for label in labels:
            with self.subTest(label=label):
                self.assertIsNotNone(re.fullmatch(HR_ACTIVE_PATTERN, label))

    def _run_detail_script(self, *, name_text, name_children="", card_text, active_node="", online_tag=""):
        """Run JS_EXTRACT_DETAIL in node against a hand-built BOSS HR card (same node shape as the page)."""
        import json
        import shutil
        import subprocess

        from bosshunter.collection.platforms.boss import JS_EXTRACT_DETAIL

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        harness = """
const [script, cfg] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const textNode = (t) => ({nodeType: 3, textContent: t});
const nameNode = {firstChild: textNode(cfg.nameText), textContent: cfg.nameText + cfg.nameChildren};
const bossCard = {innerText: cfg.cardText, querySelector: (s) => (s === '.name' ? nameNode : null)};
const bossAttr = {innerText: '某公司 · 招聘者', querySelector: () => null};
const nodes = {
  '.job-boss-info': bossCard,
  '.boss-info-attr': bossAttr,
  '.boss-active-time': cfg.activeNode ? {textContent: cfg.activeNode} : null,
  '.boss-online-tag': cfg.onlineTag ? {textContent: cfg.onlineTag} : null,
};
const document = {
  title: 'x_某公司招聘',
  querySelector: (s) => nodes[s] || null,
  querySelectorAll: () => [],
};
const window = {location: {pathname: '/job_detail/x.html'}};
console.log(eval(script));
"""
        payload = json.dumps([JS_EXTRACT_DETAIL, {
            "nameText": name_text, "nameChildren": name_children, "cardText": card_text,
            "activeNode": active_node, "onlineTag": online_tag,
        }])
        proc = subprocess.run([node, "-e", harness], input=payload, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_multi_day_activity_labels_reach_hr_active(self):
        for label in ["3日内活跃", "3天内活跃", "两天内活跃", "2周内活跃", "2月内活跃", "3个月内活跃", "半年前活跃"]:
            with self.subTest(label=label):
                info = self._run_detail_script(
                    name_text="张经理", name_children=label, card_text=f"张经理{label}\n招聘者",
                )
                self.assertEqual(info["hr_active"], label)
                self.assertEqual(info["hr_name"], "张经理")
                self.assertEqual(info["hr_title"], "招聘者")

    def test_online_tag_and_active_time_node_are_preferred(self):
        info = self._run_detail_script(
            name_text="陈雪莉", name_children="在线", card_text="陈雪莉在线\nhrbp", online_tag="在线",
        )
        self.assertEqual(info["hr_active"], "在线")
        info = self._run_detail_script(
            name_text="李女士", card_text="李女士\nHR", active_node="本周活跃",
        )
        self.assertEqual(info["hr_active"], "本周活跃")

    def test_card_without_status_leaves_hr_active_empty(self):
        info = self._run_detail_script(name_text="冯先生", card_text="冯先生\nHR")
        self.assertEqual(info["hr_active"], "")
        self.assertEqual(info["hr_name"], "冯先生")
