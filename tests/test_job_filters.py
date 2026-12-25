import sqlite3
import unittest

from bosshunter.ai.prefilter import quick_score
from bosshunter.job_filters import (
    city_match_clause,
    matching_blocked_company,
    matching_deal_breaker,
    parse_hr_active_days,
    parse_monthly_salary_k,
)


class JobFilterTests(unittest.TestCase):
    def test_parse_common_monthly_salary_formats(self):
        self.assertEqual(parse_monthly_salary_k("10-15K"), (10.0, 15.0))
        self.assertEqual(parse_monthly_salary_k("8-13K·13薪"), (8.0, 13.0))
        self.assertEqual(parse_monthly_salary_k("12K"), (12.0, 12.0))

    def test_unconvertible_salary_formats_are_not_parsed(self):
        self.assertIsNone(parse_monthly_salary_k("150-200元/天"))
        self.assertIsNone(parse_monthly_salary_k("薪资面议"))

    def test_blocked_company_matches_case_insensitive_substring(self):
        matched = matching_blocked_company("某公司科技有限公司", ["某公司"])

        self.assertEqual(matched, "某公司")

    def test_blocked_company_ignores_empty_rules(self):
        matched = matching_blocked_company("某公司科技有限公司", ["", "  "])

        self.assertIsNone(matched)

    def test_quick_score_filters_existing_job_by_company(self):
        score, reason = quick_score(
            {"title": "产品经理", "company": "某公司科技有限公司", "salary": "20-30K"},
            {"profile": {"blocked_companies": ["某公司"]}},
        )

        self.assertEqual(score, 0)
        self.assertIn("某公司", reason)

    def test_parse_hr_active_days(self):
        cases = {
            "刚刚活跃": 0,
            "今日活跃": 0,
            "3日内活跃": 3,
            "本周活跃": 7,
            "2周内活跃": 14,
            "本月活跃": 30,
            "2月内活跃": 60,
            "在线": 0,
            "当前在线": 0,
            "不在线": None,
            "未在线": None,
            "离线": None,
            "HR不在线": None,
            "当前未在线": None,
            "3天内活跃": 3,
            "两天内活跃": 2,
            "十天内活跃": 10,
            "十五天内活跃": 15,
            "二十天内活跃": 20,
            "3个月内活跃": 90,
            "三个月内活跃": 90,
            "两周内活跃": 14,
            "近半年活跃": 180,
            "半年前活跃": 181,
            "刚刚kanzhun活跃": 0,
            "2直聘月内活跃": 60,
            "半年前kanzhun活跃": 181,
            "": None,
            "未知": None,
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(parse_hr_active_days(value), expected)

    def test_quick_score_filters_stale_hr_activity(self):
        score, reason = quick_score(
            {"title": "Java 开发", "company": "某科技", "salary": "15-25K", "hr_active": "半年前活跃"},
            {"profile": {"hr_active_max_days": 30}},
        )

        self.assertEqual(score, 0)
        self.assertIn("HR 活跃度过旧", reason)

    def test_quick_score_filters_stale_collector_format_hr_activity(self):
        score, reason = quick_score(
            {"title": "Java 开发", "company": "某科技", "salary": "15-25K", "hr_active": "3个月内活跃"},
            {"profile": {"hr_active_max_days": 30}},
        )
        self.assertEqual(score, 0)
        self.assertIn("HR 活跃度过旧", reason)

    def test_quick_score_keeps_recent_or_unknown_hr_activity(self):
        config = {"profile": {"hr_active_max_days": 30}}
        recent = quick_score(
            {"title": "Java 开发", "company": "某科技", "salary": "15-25K", "hr_active": "本周活跃"},
            config,
        )
        unknown = quick_score(
            {"title": "Java 开发", "company": "某科技", "salary": "15-25K", "hr_active": ""},
            config,
        )
        unlimited = quick_score(
            {"title": "Java 开发", "company": "某科技", "salary": "15-25K", "hr_active": "半年前活跃"},
            {"profile": {"hr_active_max_days": 0}},
        )

        self.assertEqual(recent[0], 100)
        self.assertEqual(unknown[0], 100)
        self.assertEqual(unlimited[0], 100)


class DealBreakerTests(unittest.TestCase):
    def test_returns_first_matching_keyword(self):
        result = matching_deal_breaker("需要996加班", ["外包", "996", "大小周"])

        self.assertEqual(result, "996")

    def test_matching_is_case_insensitive(self):
        result = matching_deal_breaker("需要OUTSOURCING", ["外包", "outsourcing"])

        self.assertEqual(result, "outsourcing")

    def test_no_match_returns_none(self):
        result = matching_deal_breaker("正常工作制", ["外包", "996"])

        self.assertIsNone(result)

    def test_empty_or_whitespace_keywords_are_skipped(self):
        result = matching_deal_breaker("996", ["", "  ", "996"])

        self.assertEqual(result, "996")

    def test_empty_keyword_list_returns_none(self):
        result = matching_deal_breaker("任意文本", [])

        self.assertIsNone(result)


class BlockedCompanyEdgeCaseTests(unittest.TestCase):
    def test_none_company_returns_none(self):
        result = matching_blocked_company(None, ["某公司"])

        self.assertIsNone(result)

    def test_empty_company_returns_none(self):
        result = matching_blocked_company("", ["某公司"])

        self.assertIsNone(result)

    def test_none_rules_returns_none(self):
        result = matching_blocked_company("某公司", None)

        self.assertIsNone(result)

    def test_no_match_returns_none(self):
        result = matching_blocked_company("正常公司", ["某公司"])

        self.assertIsNone(result)

    def test_matches_first_rule(self):
        result = matching_blocked_company("ABC科技", ["abc", "科技"])

        self.assertEqual(result, "abc")


class SalaryParseEdgeCaseTests(unittest.TestCase):
    def test_none_returns_none(self):
        self.assertIsNone(parse_monthly_salary_k(None))

    def test_empty_string_returns_none(self):
        self.assertIsNone(parse_monthly_salary_k(""))

    def test_decimal_k_range(self):
        self.assertEqual(parse_monthly_salary_k("10.5-15.5K"), (10.5, 15.5))

    def test_single_decimal_k(self):
        self.assertEqual(parse_monthly_salary_k("12.5K"), (12.5, 12.5))

    def test_reversed_range_is_normalized(self):
        self.assertEqual(parse_monthly_salary_k("15-10K"), (10.0, 15.0))

    def test_lowercase_k(self):
        self.assertEqual(parse_monthly_salary_k("10-15k"), (10.0, 15.0))

    def test_multi_platform_chinese_and_yearly_salary_formats(self):
        self.assertEqual(parse_monthly_salary_k("8000-15000元"), (8.0, 15.0))
        self.assertEqual(parse_monthly_salary_k("8000元-15000元/月"), (8.0, 15.0))
        self.assertEqual(parse_monthly_salary_k("8000元-1.2万"), (8.0, 12.0))
        self.assertEqual(parse_monthly_salary_k("1万-15000元"), (10.0, 15.0))
        self.assertEqual(parse_monthly_salary_k("1.5-2万/月"), (15.0, 20.0))
        self.assertEqual(parse_monthly_salary_k("1.5万至2万/月"), (15.0, 20.0))
        self.assertEqual(parse_monthly_salary_k("8千-1.2万"), (8.0, 12.0))
        self.assertEqual(parse_monthly_salary_k("5-8千元"), (5.0, 8.0))
        self.assertEqual(parse_monthly_salary_k("1.5w-2.5w"), (15.0, 25.0))
        self.assertEqual(parse_monthly_salary_k("15000元"), (15.0, 15.0))
        self.assertEqual(parse_monthly_salary_k("1.5万/月"), (15.0, 15.0))
        self.assertEqual(parse_monthly_salary_k("8千/月"), (8.0, 8.0))
        self.assertEqual(parse_monthly_salary_k("12K以上"), (12.0, 12.0))
        self.assertEqual(parse_monthly_salary_k("24-30万/年"), (20.0, 25.0))
        self.assertEqual(parse_monthly_salary_k("24-30万／年"), (20.0, 25.0))
        self.assertEqual(parse_monthly_salary_k("24万/年"), (20.0, 20.0))
        self.assertEqual(parse_monthly_salary_k("年薪30万"), (25.0, 25.0))
        self.assertEqual(parse_monthly_salary_k("240-360K/年"), (20.0, 30.0))

    def test_non_monthly_and_ambiguous_salary_formats_return_none(self):
        for value in (
            "1.5k/天",
            "1-2K/天",
            "150-200元/天",
            "200-300元／天",
            "50-80元/小时",
            "30元每小时",
            "时薪30元",
            "1000-1500元/周",
            "日结200元",
            "15-25",
            "12KB",
            "5-10word",
            "0-0K",
            "0元",
        ):
            with self.subTest(salary=value):
                self.assertIsNone(parse_monthly_salary_k(value))


class CityMatchClauseTests(unittest.TestCase):
    def _query_cities(self, stored_cities: list[str], filter_cities: list[str]) -> list[str]:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, city TEXT)")
            conn.executemany("INSERT INTO jobs (city) VALUES (?)", [(city,) for city in stored_cities])
            clause, params = city_match_clause(filter_cities)
            rows = conn.execute(f"SELECT city FROM jobs WHERE {clause} ORDER BY id", params).fetchall()
            return [row[0] for row in rows]
        finally:
            conn.close()

    def test_matches_exact_city_and_district_labels(self):
        stored = ["北京", "北京·朝阳区", "上海·浦东新区", "南京"]
        self.assertEqual(self._query_cities(stored, ["北京", "上海·徐汇区"]), ["北京", "北京·朝阳区", "上海·浦东新区"])

    def test_empty_or_separator_only_city_filters_produce_valid_sql_matching_nothing(self):
        stored = ["北京", "上海·浦东新区", ""]
        for invalid in ([], [""], ["   "], ["·"], ["·浦东新区"]):
            with self.subTest(filter_cities=invalid):
                self.assertEqual(self._query_cities(stored, invalid), [])

    def test_mixed_empty_and_valid_city_keeps_valid_matches(self):
        stored = ["北京", "北京·朝阳区", "上海"]
        self.assertEqual(self._query_cities(stored, ["·", "北京"]), ["北京", "北京·朝阳区"])

    def test_like_wildcards_in_city_filter_are_matched_literally(self):
        stored = ["北京·朝阳区", "上海·浦东新区", "%·测试区", "上_·测试区", "a\\b·测试区", "aXb·测试区"]
        self.assertEqual(self._query_cities(stored, ["%"]), ["%·测试区"])
        self.assertEqual(self._query_cities(stored, ["上_"]), ["上_·测试区"])
        self.assertEqual(self._query_cities(stored, ["a\\b"]), ["a\\b·测试区"])


if __name__ == "__main__":
    unittest.main()
