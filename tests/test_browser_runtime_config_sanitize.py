import unittest
from unittest.mock import patch

from bosshunter.browser.runtime import (
    _runtime_env,
    ensure_runtime,
    get_browser_config,
    get_runtime_url,
    runtime_health,
)


class BrowserRuntimeConfigSanitizeTests(unittest.TestCase):
    def test_malformed_proxy_port_and_host_fall_back_to_defaults(self):
        for port in ("abc", None, {"p": 1}, [3456], True, float("inf"), float("nan"), 0, -1, 99999):
            with self.subTest(port=port):
                cfg = get_browser_config({"browser": {"proxy_port": port}})
                self.assertEqual(cfg["proxy_port"], 3456)
                self.assertEqual(get_runtime_url({"browser": {"proxy_port": port}}), "http://127.0.0.1:3456")
        for host in ({"h": 1}, ["localhost"], None, "", "a b", "host/path", "[/]"):
            with self.subTest(host=host):
                cfg = get_browser_config({"browser": {"proxy_host": host}})
                self.assertEqual(cfg["proxy_host"], "127.0.0.1")

    def test_valid_values_are_preserved(self):
        cfg = get_browser_config(
            {"browser": {"proxy_host": " localhost ", "proxy_port": "4567", "chrome_ports": ["9222", 9333]}}
        )
        self.assertEqual(cfg["proxy_host"], "localhost")
        self.assertEqual(cfg["proxy_port"], 4567)
        self.assertEqual(cfg["chrome_ports"], [9222, 9333])
        self.assertEqual(get_runtime_url({"browser": {"proxy_host": "localhost", "proxy_port": 4567}}), "http://localhost:4567")

    def test_chrome_ports_sanitized_for_env(self):
        env = _runtime_env({"browser": {"chrome_ports": [{"p": 1}, "abc", True, 9222, "9333", 99999]}})
        self.assertEqual(env["BOSSHUNTER_CHROME_PORTS"], "9222,9333")
        env = _runtime_env({"browser": {"chrome_ports": 9222}})
        self.assertEqual(env["BOSSHUNTER_CHROME_PORTS"], "9222")
        env = _runtime_env({"browser": {"chrome_ports": "abc"}})
        self.assertEqual(env["BOSSHUNTER_CHROME_PORTS"], "9222,9229,9333")

    def test_malformed_config_does_not_crash_health_or_ensure(self):
        # Previously httpx raised InvalidURL (not an HTTPError) for a
        # non-numeric port, crashing ensure_runtime instead of degrading.
        with patch("bosshunter.browser.runtime.httpx.get", side_effect=__import__("httpx").ConnectError("down")):
            self.assertIsNone(runtime_health({"browser": {"proxy_port": "abc"}}))
        with patch("bosshunter.browser.runtime.runtime_targets", return_value=None), patch(
            "bosshunter.browser.runtime.check_node_available", return_value={"available": False}
        ):
            self.assertFalse(ensure_runtime({"browser": {"proxy_port": "abc", "proxy_host": {"h": 1}}}))


if __name__ == "__main__":
    unittest.main()
