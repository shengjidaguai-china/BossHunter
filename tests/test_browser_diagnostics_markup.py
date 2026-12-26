import io
import unittest
from unittest.mock import patch

from rich.console import Console

from bosshunter.browser.diagnostics import print_browser_diagnostics


def _result(**overrides):
    result = {
        "node": {"available": True, "version": "v22.0.0"},
        "runtime": True,
        "chrome": True,
        "targets": [],
        "boss_tab": None,
        "errors": [],
        "runtime_url": "http://127.0.0.1:3456",
        "health": {},
    }
    result.update(overrides)
    return result


class BrowserDiagnosticsMarkupTests(unittest.TestCase):
    def _print(self, result):
        buffer = io.StringIO()
        console = Console(file=buffer, force_terminal=False, color_system=None, width=120)
        with patch(
            "bosshunter.browser.diagnostics.run_browser_diagnostics",
            return_value=result,
        ):
            ok = print_browser_diagnostics({}, console)
        return ok, buffer.getvalue()

    def test_node_version_markup_is_escaped(self):
        ok, output = self._print(
            _result(node={"available": True, "version": "v22.0.0 [/]"})
        )
        self.assertTrue(ok)
        self.assertIn("v22.0.0 [/]", output)

    def test_runtime_url_markup_is_escaped(self):
        for runtime in (True, False):
            with self.subTest(runtime=runtime):
                ok, output = self._print(
                    _result(runtime=runtime, runtime_url="http://[/]:3456")
                )
                self.assertEqual(ok, runtime)
                self.assertIn("http://[/]:3456", output)


if __name__ == "__main__":
    unittest.main()
