import unittest
from unittest.mock import Mock, patch

import httpx

from bosshunter.web.city_lookup import CityLookupError, lookup_city


class CityLookupTests(unittest.TestCase):
    @patch("bosshunter.web.city_lookup.httpx.get")
    def test_lookup_returns_platform_city_code(self, http_get):
        response = Mock()
        response.json.return_value = {
            "code": 0,
            "zpData": {"hotCityList": [{"name": "杭州", "code": 101210100}]},
        }
        http_get.return_value = response

        self.assertEqual(lookup_city(" 杭州 "), {"name": "杭州", "code": "101210100"})

    @patch("bosshunter.web.city_lookup.httpx.get")
    def test_malformed_catalog_code_is_not_returned(self, http_get):
        response = Mock()
        response.json.return_value = {
            "code": 0,
            "zpData": {"hotCityList": [{"name": "杭州", "code": "101210100&page=99"}]},
        }
        http_get.return_value = response

        with self.assertRaisesRegex(CityLookupError, "未找到"):
            lookup_city("杭州")

    @patch("bosshunter.web.city_lookup.httpx.get")
    def test_unknown_city_is_rejected(self, http_get):
        response = Mock()
        response.json.return_value = {"code": 0, "zpData": {"hotCityList": []}}
        http_get.return_value = response

        with self.assertRaisesRegex(CityLookupError, "未找到"):
            lookup_city("不存在的城市")

    @patch("bosshunter.web.city_lookup.httpx.get", side_effect=httpx.ReadTimeout("timed out"))
    def test_lookup_timeout_is_actionable(self, _http_get):
        with self.assertRaisesRegex(CityLookupError, "超时"):
            lookup_city("杭州")

    @patch("bosshunter.web.city_lookup.httpx.get")
    def test_deeply_nested_catalog_does_not_overflow_stack(self, http_get):
        node = {"name": "杭州", "code": 101210100}
        for _ in range(5000):
            node = {"children": [node]}
        response = Mock()
        response.json.return_value = {"code": 0, "zpData": node}
        http_get.return_value = response

        self.assertEqual(lookup_city("杭州"), {"name": "杭州", "code": "101210100"})

    @patch("bosshunter.web.city_lookup.httpx.get")
    def test_unparseably_nested_json_is_rejected(self, http_get):
        response = Mock()
        response.json.side_effect = RecursionError("maximum recursion depth exceeded")
        http_get.return_value = response

        with self.assertRaises(CityLookupError):
            lookup_city("杭州")

    @patch("bosshunter.web.city_lookup.httpx.get")
    def test_error_code_catalog_is_not_trusted(self, http_get):
        # A non-zero code means the platform rejected the request (e.g. risk
        # control); entries in such a payload must not be resolved as a city.
        response = Mock()
        response.json.return_value = {
            "code": 37,
            "message": "访问行为异常",
            "zpData": {"hotCityList": [{"name": "杭州", "code": 101210100}]},
        }
        http_get.return_value = response

        with self.assertRaisesRegex(CityLookupError, "查询失败"):
            lookup_city("杭州")

    @patch("bosshunter.web.city_lookup.httpx.get")
    def test_error_code_without_data_is_not_unknown_city(self, http_get):
        response = Mock()
        response.json.return_value = {"code": 37, "message": "访问行为异常", "zpData": {}}
        http_get.return_value = response

        with self.assertRaisesRegex(CityLookupError, "查询失败"):
            lookup_city("杭州")

    @patch("bosshunter.web.city_lookup.httpx.get")
    def test_malformed_zp_data_is_query_failure_not_unknown_city(self, http_get):
        for zp_data in (None, "杭州", 101210100):
            with self.subTest(zp_data=zp_data):
                response = Mock()
                response.json.return_value = {"code": 0, "zpData": zp_data}
                http_get.return_value = response

                with self.assertRaisesRegex(CityLookupError, "查询失败"):
                    lookup_city("杭州")

    @patch("bosshunter.web.city_lookup.httpx.get")
    def test_missing_zp_data_is_query_failure(self, http_get):
        response = Mock()
        response.json.return_value = {"code": 0, "message": "Success"}
        http_get.return_value = response

        with self.assertRaisesRegex(CityLookupError, "查询失败"):
            lookup_city("杭州")

    @patch("bosshunter.web.city_lookup.httpx.get")
    def test_malformed_catalog_is_rejected(self, http_get):
        response = Mock()
        response.json.return_value = []
        http_get.return_value = response

        with self.assertRaises(CityLookupError):
            lookup_city("杭州")


if __name__ == "__main__":
    unittest.main()
