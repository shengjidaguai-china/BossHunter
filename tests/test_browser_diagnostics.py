import io
import unittest
from unittest.mock import Mock, patch

from rich.console import Console


class BrowserDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        health = patch("bosshunter.browser.diagnostics.runtime_health", return_value={"runtime": "bosshunter"})
        self.health = health.start()
        self.addCleanup(health.stop)

    def test_zhilian_page_script_recognizes_current_login_wall_markers(self):
        from bosshunter.browser.diagnostics import ZHILIAN_PAGE_STATE_SCRIPT

        self.assertIn("登录查看更多", ZHILIAN_PAGE_STATE_SCRIPT)
        self.assertIn("立即登录", ZHILIAN_PAGE_STATE_SCRIPT)

    @patch("bosshunter.browser.diagnostics.httpx.get")
    def test_browser_identity_detects_edge_from_older_runtime_health(self, http_get):
        from bosshunter.browser.diagnostics import _browser_identity

        response = Mock()
        response.json.return_value = {"Browser": "Edg/138.0"}
        http_get.return_value = response

        product, name = _browser_identity({"chromePort": 9222})

        self.assertEqual(product, "Edg/138.0")
        self.assertEqual(name, "Microsoft Edge")

    @patch("bosshunter.browser.diagnostics.runtime_targets")
    @patch("bosshunter.browser.diagnostics.ensure_runtime")
    @patch("bosshunter.browser.diagnostics.check_node_available")
    def test_run_browser_diagnostics_reports_ready_runtime(self, check_node, ensure_runtime, runtime_targets):
        from bosshunter.browser.diagnostics import run_browser_diagnostics

        check_node.return_value = {"available": True, "version": "v22.1.0"}
        ensure_runtime.return_value = True
        runtime_targets.return_value = [{"targetId": "1", "url": "https://www.zhipin.com", "title": "BOSS直聘"}]

        result = run_browser_diagnostics({"browser": {"proxy_port": 3456}})

        self.assertTrue(result["node"]["available"])
        self.assertTrue(result["runtime"])
        self.assertTrue(result["chrome"])
        self.assertEqual(result["boss_tab"]["title"], "BOSS直聘")
        self.assertEqual(result["runtime_url"], "http://127.0.0.1:3456")

    @patch("bosshunter.browser.diagnostics.runtime_targets")
    @patch("bosshunter.browser.diagnostics.runtime_health")
    @patch("bosshunter.browser.diagnostics.ensure_runtime")
    @patch("bosshunter.browser.diagnostics.check_node_available")
    def test_run_browser_diagnostics_reports_updated_url_after_runtime_port_fallback(
        self,
        check_node,
        ensure_runtime,
        runtime_health,
        runtime_targets,
    ):
        from bosshunter.browser.diagnostics import run_browser_diagnostics

        config = {"browser": {"proxy_port": 3456}}
        check_node.return_value = {"available": True, "version": "v22.1.0"}
        ensure_runtime.side_effect = lambda cfg: cfg["browser"].update({"proxy_port": 3457}) or True
        runtime_health.return_value = {"status": "ok", "runtime": "bosshunter"}
        runtime_targets.return_value = [{"targetId": "1", "url": "https://www.zhipin.com", "title": "BOSS直聘"}]

        result = run_browser_diagnostics(config)

        self.assertTrue(result["runtime"])
        self.assertEqual(result["runtime_url"], "http://127.0.0.1:3457")
        self.assertFalse(any("Runtime port is occupied" in error for error in result["errors"]))

    @patch("bosshunter.browser.diagnostics.RuntimeClient")
    @patch("bosshunter.browser.diagnostics.runtime_targets")
    @patch("bosshunter.browser.diagnostics.ensure_runtime")
    @patch("bosshunter.browser.diagnostics.check_node_available")
    def test_run_browser_diagnostics_reuses_passed_config_without_restarting_runtime(
        self,
        check_node,
        ensure_runtime,
        runtime_targets,
        runtime_client_cls,
    ):
        from bosshunter.browser.diagnostics import run_browser_diagnostics

        custom_config = {"browser": {"proxy_port": 4567, "auto_start_proxy": False}}
        check_node.return_value = {"available": True, "version": "v22.1.0"}
        ensure_runtime.return_value = False
        runtime_targets.return_value = [
            {"targetId": "b1", "url": "https://www.zhipin.com/web/geek/job", "title": "BOSS"},
            {"targetId": "z1", "url": "https://sou.zhaopin.com/?jl=530", "title": "智联"},
        ]
        runtime_client_cls.return_value.evaluate.return_value = '{"status": "ready", "message": "ok"}'

        result = run_browser_diagnostics(custom_config)

        ensure_runtime.assert_called_once_with(custom_config)
        runtime_client_cls.assert_called_once_with(custom_config)
        self.assertEqual(result["boss_tab"]["targetId"], "b1")
        self.assertEqual(result["zhilian_tab"]["targetId"], "z1")
        self.assertEqual(result["zhilian_page"]["status"], "ready")

    @patch("bosshunter.browser.diagnostics.ensure_runtime")
    @patch("bosshunter.browser.diagnostics.check_node_available")
    def test_run_browser_diagnostics_reports_missing_node(self, check_node, ensure_runtime):
        from bosshunter.browser.diagnostics import run_browser_diagnostics

        check_node.return_value = {"available": False, "version": None, "error": "node missing"}
        ensure_runtime.return_value = False
        self.health.return_value = None

        result = run_browser_diagnostics({})

        self.assertFalse(result["node"]["available"])
        self.assertFalse(result["runtime"])
        self.assertIn("Node.js", result["errors"][0])

    @patch("bosshunter.browser.diagnostics.runtime_targets")
    @patch("bosshunter.browser.diagnostics.ensure_runtime")
    @patch("bosshunter.browser.diagnostics.check_node_available")
    def test_running_runtime_does_not_require_node_on_path(
        self,
        check_node,
        ensure_runtime,
        runtime_targets,
    ):
        from bosshunter.browser.diagnostics import run_browser_diagnostics

        check_node.return_value = {"available": False, "version": None, "error": "node missing"}
        ensure_runtime.return_value = True
        runtime_targets.return_value = [{"targetId": "1", "url": "https://www.zhipin.com", "title": "BOSS直聘"}]

        result = run_browser_diagnostics({})

        self.assertTrue(result["runtime"])
        self.assertFalse(any("Node.js" in error for error in result["errors"]))

    @patch("bosshunter.browser.diagnostics.runtime_health")
    @patch("bosshunter.browser.diagnostics.ensure_runtime")
    @patch("bosshunter.browser.diagnostics.check_node_available")
    def test_run_browser_diagnostics_reports_non_bosshunter_service_on_runtime_port(self, check_node, ensure_runtime, runtime_health):
        from bosshunter.browser.diagnostics import run_browser_diagnostics

        check_node.return_value = {"available": True, "version": "v22.1.0"}
        ensure_runtime.return_value = False
        runtime_health.return_value = {"status": "ok", "connected": True}

        result = run_browser_diagnostics({})

        self.assertFalse(result["runtime"])
        self.assertTrue(any("non-BossHunter" in error for error in result["errors"]))

    @patch("bosshunter.browser.diagnostics.run_browser_diagnostics")
    def test_print_browser_diagnostics_shows_non_bosshunter_service_message(self, run_browser_diagnostics):
        from bosshunter.browser.diagnostics import print_browser_diagnostics

        run_browser_diagnostics.return_value = {
            "node": {"available": True, "version": "v22.1.0"},
            "runtime": False,
            "chrome": False,
            "targets": [],
            "boss_tab": None,
            "errors": ["Runtime port is occupied by a non-BossHunter service."],
            "runtime_url": "http://127.0.0.1:3456",
            "health": {"status": "ok", "connected": True},
        }
        buffer = io.StringIO()
        console = Console(file=buffer, force_terminal=False, color_system=None, width=120)

        result = print_browser_diagnostics({}, console)

        self.assertFalse(result)
        self.assertIn("端口已被非 BossHunter 服务占用", buffer.getvalue())

    @patch("bosshunter.browser.diagnostics.run_browser_diagnostics")
    def test_print_browser_diagnostics_escapes_boss_tab_title_markup(self, run_browser_diagnostics):
        from bosshunter.browser.diagnostics import print_browser_diagnostics

        run_browser_diagnostics.return_value = {
            "node": {"available": True, "version": "v22.1.0"},
            "runtime": True,
            "chrome": True,
            "targets": [],
            "boss_tab": {"title": "BOSS直聘 [测试][/]"},
            "errors": [],
            "runtime_url": "http://127.0.0.1:3456",
            "health": {"status": "ok", "connected": True},
        }
        buffer = io.StringIO()
        console = Console(file=buffer, force_terminal=False, color_system=None, width=120)

        result = print_browser_diagnostics({}, console)

        self.assertTrue(result)
        self.assertIn("BOSS直聘 [测试][/]", buffer.getvalue())


    @patch("bosshunter.browser.diagnostics.RuntimeClient")
    @patch("bosshunter.browser.diagnostics.runtime_targets")
    @patch("bosshunter.browser.diagnostics.ensure_runtime")
    def test_ensure_platform_tab_reopens_closed_boss_and_skips_when_logged_in(
        self, ensure_runtime, runtime_targets, runtime_client_cls
    ):
        from bosshunter.browser.diagnostics import ensure_platform_tab

        ensure_runtime.return_value = True
        client = runtime_client_cls.return_value

        # Case 1: BOSS tab was closed -> opens new tab and navigates to login if unlogged
        runtime_targets.return_value = [{"targetId": "wb1", "url": "http://127.0.0.1:8686/"}]
        client.new_tab.return_value = "boss-new"
        client.info.return_value = {"ready": "complete"}
        client.evaluate.return_value = '{"status": "login_required", "message": "BOSS 直聘尚未登录"}'
        res = ensure_platform_tab("boss", {}, only_if_unlogged=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["action"], "opened_login")
        client.new_tab.assert_called_once_with("https://www.zhipin.com", background=False)
        client.navigate.assert_called_once_with("boss-new", "https://www.zhipin.com/web/user/?ka=header-login")
        client.activate_tab.assert_called_once_with("boss-new")

        # Case 2: BOSS tab is open and logged in -> only_if_unlogged does not open/switch tabs
        client.reset_mock()
        runtime_targets.return_value = [{"targetId": "boss-1", "url": "https://www.zhipin.com/web/geek/jobs"}]
        client.evaluate.return_value = '{"status": "logged_in", "message": "BOSS 直聘已登录"}'
        res2 = ensure_platform_tab("boss", {}, only_if_unlogged=True)
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["action"], "already_logged_in")
        client.new_tab.assert_not_called()
        client.activate_tab.assert_not_called()

    @patch("bosshunter.browser.diagnostics.RuntimeClient")
    @patch("bosshunter.browser.diagnostics.runtime_targets")
    @patch("bosshunter.browser.diagnostics.ensure_runtime")
    def test_ensure_platform_tab_workbench_respects_custom_port(
        self, ensure_runtime, runtime_targets, runtime_client_cls
    ):
        from bosshunter.browser.diagnostics import ensure_platform_tab

        ensure_runtime.return_value = True
        client = runtime_client_cls.return_value
        runtime_targets.return_value = [{"targetId": "wb-8787", "url": "http://127.0.0.1:8787/"}]

        res = ensure_platform_tab("workbench", {}, workbench_url="http://127.0.0.1:8787/")
        self.assertTrue(res["ok"])
        self.assertEqual(res["action"], "activated")
        client.activate_tab.assert_called_once_with("wb-8787")

        client.reset_mock()
        runtime_targets.return_value = []
        client.new_tab.return_value = "wb-new"
        res_new = ensure_platform_tab("workbench", {}, workbench_url="http://127.0.0.1:8787/")
        self.assertTrue(res_new["ok"])
        client.new_tab.assert_called_once_with("http://127.0.0.1:8787/", background=False)


if __name__ == "__main__":
    unittest.main()
