import unittest
from unittest.mock import patch

import httpx

from bosshunter.browser.client import RuntimeClient


def _response(status_code=200, json_body=None, content=None):
    if content is not None:
        return httpx.Response(status_code, content=content)
    return httpx.Response(status_code, json=json_body)


class BrowserClientResponseOkTests(unittest.TestCase):
    def test_close_tab_success_false_in_200_body_is_failure(self):
        # Target.closeTarget reports a missing target as HTTP 200
        # {"success": false}; the tab is still open, so this is not success.
        with patch(
            "bosshunter.browser.client.httpx.get",
            return_value=_response(json_body={"success": False}),
        ):
            self.assertFalse(RuntimeClient({}).close_tab("target-1"))

    def test_navigate_error_text_in_200_body_is_failure(self):
        # Page.navigate reports load failures via errorText in a 200 body.
        with patch(
            "bosshunter.browser.client.httpx.get",
            return_value=_response(
                json_body={"frameId": "F1", "errorText": "net::ERR_NAME_NOT_RESOLVED"}
            ),
        ):
            self.assertFalse(
                RuntimeClient({}).navigate("target-1", "https://example.invalid")
            )

    def test_click_exception_details_in_200_body_is_failure(self):
        # A throwing selector evaluation comes back as 200 with
        # exceptionDetails and no click performed.
        with patch(
            "bosshunter.browser.client.httpx.post",
            return_value=_response(
                json_body={
                    "result": {"type": "object", "subtype": "error"},
                    "exceptionDetails": {"text": "Uncaught SyntaxError"},
                }
            ),
        ):
            self.assertFalse(RuntimeClient({}).click("target-1", ">>>"))

    def test_error_field_in_200_body_is_failure(self):
        with patch(
            "bosshunter.browser.client.httpx.post",
            return_value=_response(json_body={"error": "Element not found: #x"}),
        ):
            self.assertFalse(RuntimeClient({}).click("target-1", "#x"))

    def test_set_files_success_false_in_200_body_is_failure(self):
        with patch(
            "bosshunter.browser.client.httpx.post",
            return_value=_response(json_body={"success": False}),
        ):
            self.assertFalse(
                RuntimeClient({}).set_files("target-1", "input", ["/tmp/a.pdf"])
            )

    def test_legitimate_200_bodies_still_succeed(self):
        client = RuntimeClient({})
        get_cases = [
            (lambda: client.close_tab("t"), {"success": True}),
            (lambda: client.navigate("t", "https://example.com"), {"frameId": "F1"}),
            (lambda: client.back("t"), {"ok": True}),
            (lambda: client.scroll("t", direction="bottom"), {"value": "scrolled"}),
            (lambda: client.screenshot("t", "/tmp/x.png"), {"saved": "/tmp/x.png"}),
            (lambda: client.print_pdf("t", "/tmp/x.pdf"), {"saved": "/tmp/x.pdf"}),
        ]
        for call, body in get_cases:
            with patch(
                "bosshunter.browser.client.httpx.get",
                return_value=_response(json_body=body),
            ):
                self.assertTrue(call(), body)

        post_cases = [
            (lambda: client.click("t", "#x"), {"clicked": True, "tag": "BUTTON"}),
            (lambda: client.type_text("t", "hi"), {"typed": True, "length": 2}),
            (lambda: client.press_key("t", "Enter"), {"pressed": True, "key": "Enter"}),
            (
                lambda: client.set_files("t", "input", ["/tmp/a.pdf"]),
                {"success": True, "files": 1},
            ),
        ]
        for call, body in post_cases:
            with patch(
                "bosshunter.browser.client.httpx.post",
                return_value=_response(json_body=body),
            ):
                self.assertTrue(call(), body)

    def test_empty_and_non_json_200_bodies_still_succeed(self):
        client = RuntimeClient({})
        for content in (b"", b"ok"):
            with patch(
                "bosshunter.browser.client.httpx.get",
                return_value=_response(content=content),
            ):
                self.assertTrue(client.close_tab("target-1"))

    def test_non_200_is_failure_even_with_success_body(self):
        with patch(
            "bosshunter.browser.client.httpx.get",
            return_value=_response(status_code=500, json_body={"success": True}),
        ):
            self.assertFalse(RuntimeClient({}).close_tab("target-1"))


if __name__ == "__main__":
    unittest.main()
