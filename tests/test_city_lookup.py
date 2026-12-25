import json
import unittest
from unittest.mock import patch

import httpx

from bosshunter.web.city_lookup import CityLookupError, lookup_city


class _FakeStreamResponse:
    def __init__(self, payload=None, *, status_code=200, chunks=None):
        self.status_code = status_code
        if chunks is not None:
            self._chunks = chunks
        else:
            self._chunks = [json.dumps(payload, ensure_ascii=False).encode("utf-8")]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_bytes(self):
        yield from self._chunks


class CityLookupTests(unittest.TestCase):
    @patch("bosshunter.web.city_lookup.httpx.stream")
    def test_lookup_returns_platform_city_code(self, http_stream):
        http_stream.return_value = _FakeStreamResponse(
            {"code": 0, "zpData": {"hotCityList": [{"name": "杭州", "code": 101210100}]}}
        )

        self.assertEqual(lookup_city(" 杭州 "), {"name": "杭州", "code": "101210100"})
        kwargs = http_stream.call_args.kwargs
        self.assertFalse(kwargs["follow_redirects"])
        self.assertFalse(kwargs["trust_env"])

    @patch("bosshunter.web.city_lookup.httpx.stream")
    def test_unknown_city_is_rejected(self, http_stream):
        http_stream.return_value = _FakeStreamResponse({"code": 0, "zpData": {"hotCityList": []}})

        with self.assertRaisesRegex(CityLookupError, "未找到"):
            lookup_city("不存在的城市")

    @patch("bosshunter.web.city_lookup.httpx.stream", side_effect=httpx.ReadTimeout("timed out"))
    def test_lookup_timeout_is_actionable(self, _http_stream):
        with self.assertRaisesRegex(CityLookupError, "超时"):
            lookup_city("杭州")

    @patch("bosshunter.web.city_lookup.httpx.stream")
    def test_malformed_catalog_is_rejected(self, http_stream):
        http_stream.return_value = _FakeStreamResponse([])

        with self.assertRaises(CityLookupError):
            lookup_city("杭州")

    @patch("bosshunter.web.city_lookup.httpx.stream")
    def test_redirect_is_not_followed(self, http_stream):
        http_stream.return_value = _FakeStreamResponse(status_code=302, chunks=[b""])

        with self.assertRaisesRegex(CityLookupError, "HTTP 302"):
            lookup_city("杭州")

    @patch("bosshunter.web.city_lookup.httpx.stream")
    def test_oversized_catalog_is_rejected_while_streaming(self, http_stream):
        chunk = b"x" * (1024 * 1024)
        http_stream.return_value = _FakeStreamResponse(chunks=[chunk] * 6)

        with self.assertRaisesRegex(CityLookupError, "过大"):
            lookup_city("杭州")


if __name__ == "__main__":
    unittest.main()
