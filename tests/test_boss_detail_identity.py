import json
from unittest import TestCase
from unittest.mock import MagicMock

from bosshunter.collection.base import CollectorHooks
from bosshunter.collection.models import PlatformCollectionRequest
from bosshunter.collection.platforms.boss import (
    JS_DETECT_COLLECTION_RISK, JS_EXTRACT_DETAIL, JS_EXTRACT_LIST,
    JS_SEARCH_READY, JS_VERIFY_SEARCH_PAGE, BossBrowser, BossCollector,
)


def _collect(detail):
    def evaluate(_t, script):
        if script == JS_DETECT_COLLECTION_RISK:
            return json.dumps({"risk": None})
        if script == JS_EXTRACT_LIST:
            return json.dumps([{"title": "Job A", "company": "Company A",
                                "url": "/job_detail/AAA111.html"}])
        if script == JS_SEARCH_READY:
            return True
        if script == JS_EXTRACT_DETAIL:
            return json.dumps(detail)
        if script == JS_VERIFY_SEARCH_PAGE:
            return json.dumps({"ready": True, "reason": "structure_present"})
        return "{}"

    browser = BossBrowser(
        new_tab=lambda url, **_kw: "tab-1", close_tab=lambda _t: True,
        evaluate=evaluate, navigate=lambda _t, _u: True,
        scroll=lambda *_a, **_kw: True, wait_for_load=lambda *_a, **_kw: True,
    )
    collected, failures = [], []
    hooks = CollectorHooks(
        stop_event=None, on_list_candidate=lambda _c: True,
        on_candidate=lambda c: collected.append(c) or True,
        on_parse_failed=lambda r: failures.append(r),
        on_event=lambda **_kw: None,
    )
    throttle = MagicMock()
    throttle.wait.return_value = False
    result = BossCollector(
        browser=browser, sleep=lambda _: None,
        throttle_factory=lambda **_kw: throttle,
    ).collect(
        PlatformCollectionRequest("boss", ["AI"], ["北京"], {"北京": "101010100"}, max_pages=1),
        hooks,
    )
    return result, collected, failures


class BossDetailIdentityTests(TestCase):
    def test_detail_redirected_to_other_job_is_not_saved_under_list_id(self):
        _result, collected, failures = _collect({
            "title": "Job B", "company": "Company B", "jd": "JD of B",
            "url": "/job_detail/BBB222.html",
        })
        self.assertEqual(collected, [])
        self.assertTrue(any("不一致" in f or "其他岗位" in f for f in failures), failures)

    def test_matching_detail_url_is_saved(self):
        _result, collected, _failures = _collect({
            "title": "Job A", "company": "Company A", "jd": "JD of A",
            "url": "/job_detail/AAA111.html",
        })
        self.assertEqual([c.source_job_id for c in collected], ["AAA111"])
        self.assertEqual(collected[0].jd, "JD of A")

    def test_detail_without_url_keeps_legacy_behaviour(self):
        _result, collected, _failures = _collect({
            "title": "Job A", "company": "Company A", "jd": "JD of A",
        })
        self.assertEqual([c.source_job_id for c in collected], ["AAA111"])
