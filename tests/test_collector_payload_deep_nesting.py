from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from bosshunter.collection.base import CollectorHooks
from bosshunter.collection.models import PlatformCollectionRequest
from bosshunter.collection.platforms import job51, zhilian
from bosshunter.collection.platforms.zhilian import ZhilianBrowser, ZhilianCollector

DEEP = "[" * 10000 + "]" * 10000


class CollectorPayloadDeepNestingTests(TestCase):
    def test_payload_helpers_degrade_deep_nesting(self):
        self.assertEqual(job51._payload(DEEP), {})
        self.assertEqual(zhilian._payload(DEEP), {})
        self.assertEqual(ZhilianCollector._parse_payload(DEEP), {})
        self.assertEqual(job51._payload('{"ok": true}'), {"ok": True})
        self.assertEqual(zhilian._payload('{"ok": true}'), {"ok": True})

    def test_analyze_api_response_degrades_deep_nesting(self):
        for module in (job51, zhilian):
            with self.subTest(module=module.__name__):
                result = module._analyze_api_response(200, "application/json", DEEP)
                self.assertFalse(result["ok"])
                self.assertEqual(result["signal"], "parse_error")

    def test_city_snapshots_degrade_deep_nesting(self):
        snapshot_path = Mock()
        snapshot_path.read_text.return_value = DEEP
        with patch.object(job51, "CITY_SNAPSHOT_PATH", snapshot_path):
            snapshot = job51.load_51job_city_snapshot()
        self.assertEqual(
            [item["name"] for item in snapshot["cities"]],
            ["北京", "上海"],
        )
        with patch.object(zhilian, "CITY_SNAPSHOT_PATH", snapshot_path):
            snapshot = zhilian.load_zhilian_city_snapshot()
        self.assertEqual(snapshot["cities"], [])

    def test_zhilian_list_deep_nesting_is_selector_changed(self):
        browser = ZhilianBrowser(
            new_tab=lambda *_args, **_kwargs: "tab-1",
            close_tab=lambda _target: True,
            evaluate=lambda _target, script: (
                DEEP if "expectedCity" in script else '{"ok": true, "value": "AI"}'
            ),
            scroll=lambda *_args, **_kwargs: True,
            wait_for_load=lambda *_args, **_kwargs: True,
        )
        hooks = CollectorHooks(
            stop_event=Event(),
            on_list_candidate=lambda candidate: True,
            on_candidate=lambda candidate: True,
            on_parse_failed=lambda reason: None,
            on_event=lambda **_kwargs: None,
        )
        with (
            patch(
                "bosshunter.collection.platforms.zhilian.SendWindowChecker.is_active",
                return_value=True,
            ),
            patch(
                "bosshunter.collection.platforms.zhilian.should_take_day_off",
                return_value=False,
            ),
        ):
            result = ZhilianCollector(browser=browser).collect(
                PlatformCollectionRequest(
                    "zhilian", ["AI"], ["北京"], {"北京": "530"}, max_pages=1
                ),
                hooks,
            )
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.reason_code, "selector_changed")
