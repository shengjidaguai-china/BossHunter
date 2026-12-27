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


class HrActivityTests(unittest.TestCase):
    def test_activity_labels_and_unknowns(self):
        from bosshunter.job_filters import parse_hr_active_days
        cases = {
            None: None, "": None, "活跃度未知": None, "近期活跃": None,
            "not active": None, "非今日活跃": None, "30天未活跃": None,
            "两天内活跃": 2, "三天内活跃": 3, "十天内活跃": 10, "一周内活跃": 7,
            "两个月内活跃": 60, "3个月内活跃": 90, "二十一日内活跃": 21,
            "三直聘天内活跃": 3, "今日不活跃": None, "十十天内活跃": None,
            "在线": 0, "刚刚活跃": 0, "今日活跃": 0, "昨天活跃": 2,
            "3天内活跃": 3, "近7天活跃": 7, " 近 7 天 活跃 ": 7,
            "30天内活跃": 30, "本周活跃": 7, "本月活跃": 30,
            "近一个月活跃": 30, "2小时前活跃": 2 / 24, "30分钟前活跃": 30 / 1440,
        }
        for label, expected in cases.items():
            with self.subTest(label=label):
                self.assertEqual(parse_hr_active_days(label), expected)

    def test_opt_in_boundaries_and_unknown_policy(self):
        from bosshunter.job_filters import hr_activity_filter_reason, matches_hr_activity
        self.assertIsNone(hr_activity_filter_reason("30天内活跃", {}))
        self.assertIsNone(hr_activity_filter_reason("", {"hr_active_keep_unknown": False}))
        self.assertIsNone(hr_activity_filter_reason("两天内活跃", {
            "hr_active_max_days": 7, "hr_active_keep_unknown": False,
        }))
        self.assertFalse(matches_hr_activity("3个月内活跃", "unknown"))
        profile = {"hr_active_max_days": 3}
        self.assertIsNone(hr_activity_filter_reason("3天内活跃", profile))
        self.assertIsNotNone(hr_activity_filter_reason("近7天活跃", profile))
        self.assertIsNone(hr_activity_filter_reason("", profile))
        self.assertIsNotNone(hr_activity_filter_reason("", {**profile, "hr_active_keep_unknown": False}))
        self.assertTrue(matches_hr_activity("今日活跃", "1d"))
        self.assertFalse(matches_hr_activity("昨天活跃", "1d"))
        self.assertFalse(matches_hr_activity("近7天活跃", "3d"))
        self.assertFalse(matches_hr_activity("", "7d"))
        self.assertTrue(matches_hr_activity("近期活跃", "unknown"))

    def test_config_validation_and_legacy_defaults(self):
        import tempfile
        from pathlib import Path
        from bosshunter.config import load_config
        from bosshunter.job_filters import validate_hr_activity_config
        for invalid in [-1, 366, True, 3.5, "7", None, float("nan")]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_hr_activity_config({"hr_active_max_days": invalid})
        for invalid in ["false", 0, None]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_hr_activity_config({"hr_active_keep_unknown": invalid})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            profile = load_config(path)["profile"]
            self.assertEqual(profile["hr_active_max_days"], 0)
            self.assertTrue(profile["hr_active_keep_unknown"])
            for raw, expected in [("-7", 0), ("7.0", 7), ("null", 0), ("true", 0), ("3.5", 0), ("400", 400)]:
                with self.subTest(raw=raw):
                    path.write_text(f"profile:\n  hr_active_max_days: {raw}\n")
                    self.assertEqual(load_config(path)["profile"]["hr_active_max_days"], expected)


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

    def test_negated_occurrences_do_not_match(self):
        # JD 明确否定排除词时不应硬过滤：非外包/无驻场/不要求硕士/
        # 无需经验年限/不在某城市，都是用户想要的岗位而非雷区。
        self.assertIsNone(matching_deal_breaker("非外包Java开发工程师", ["外包"]))
        jd = "本岗位非外包，无驻场要求，不要求硕士学历，无需3年经验，工作地成都，不在上海办公"
        self.assertIsNone(
            matching_deal_breaker(jd, ["外包", "驻场", "硕士", "3年经验", "上海"])
        )
        self.assertIsNone(matching_deal_breaker("无996，无大小周", ["996", "大小周"]))
        self.assertIsNone(
            matching_deal_breaker("no outsourcing, non-996 schedule", ["outsourcing", "996"])
        )
        self.assertIsNone(matching_deal_breaker("是否外包：否，驻场：无", ["外包", "驻场"]))

    def test_real_occurrence_beside_negated_one_still_matches(self):
        self.assertEqual(
            matching_deal_breaker("宣传非外包，实际为外包驻场岗位", ["外包"]), "外包"
        )
        self.assertEqual(matching_deal_breaker("外包岗位，无996", ["外包", "996"]), "外包")

    def test_negated_requirement_phrasing_still_matches(self):
        # 「非硕士勿投」「无外包经验勿投」是硬性要求，不是岗位属性的否定。
        self.assertEqual(matching_deal_breaker("非硕士勿投", ["硕士"]), "硕士")
        self.assertEqual(matching_deal_breaker("无外包经验勿投", ["外包"]), "外包")
        self.assertEqual(matching_deal_breaker("非上海户籍勿投", ["上海"]), "上海")

    def test_double_negation_still_matches(self):
        # 无非 = 只不过；并非无 = 其实有。两者都不是对排除词的否定。
        self.assertEqual(matching_deal_breaker("无非外包岗位", ["外包"]), "外包")
        self.assertEqual(matching_deal_breaker("并非无996", ["996"]), "996")

    def test_quick_score_passes_negated_deal_breakers(self):
        score, reason = quick_score(
            {
                "title": "非外包Java开发",
                "company": "某科技",
                "salary": "15-25K",
                "jd": "无驻场要求，不要求硕士学历",
            },
            {"profile": {"deal_breakers": ["外包"], "jd_deal_breakers": ["驻场", "硕士"]}},
        )
        self.assertEqual(score, 100, reason)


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

    def test_en_dash_and_minus_sign_range_separators(self):
        # 排版/复制文本常用 en dash（–）或减号（−）作区间分隔，不能误解析为单值。
        self.assertEqual(parse_monthly_salary_k("15–25K"), (15.0, 25.0))
        self.assertEqual(parse_monthly_salary_k("15−25K"), (15.0, 25.0))
        self.assertEqual(parse_monthly_salary_k("1.5–2.5万"), (15.0, 25.0))
        self.assertEqual(parse_monthly_salary_k("8000–15000元"), (8.0, 15.0))

    def test_thousands_separator_salary_formats(self):
        self.assertEqual(parse_monthly_salary_k("8,000-15,000元/月"), (8.0, 15.0))
        self.assertEqual(parse_monthly_salary_k("8，000-15，000元"), (8.0, 15.0))
        self.assertEqual(parse_monthly_salary_k("15,000元/月"), (15.0, 15.0))
        self.assertEqual(parse_monthly_salary_k("120,000-180,000元/年"), (10.0, 15.0))
        self.assertIsNone(parse_monthly_salary_k("1,500-2,000元/天"))
        # 非千分位逗号不被吞掉：仍按原有 K 区间解析。
        self.assertEqual(parse_monthly_salary_k("15-25K,13薪"), (15.0, 25.0))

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


class MalformedRuleConfigTests(unittest.TestCase):
    """Hand-edited YAML can produce scalar/null/non-string rule values."""

    def test_scalar_string_is_one_rule_not_characters(self):
        self.assertIsNone(matching_deal_breaker("海外岗位", "外包"))
        self.assertEqual(matching_deal_breaker("外包岗位", "外包"), "外包")
        self.assertIsNone(matching_blocked_company("某公司", "某外包公司"))
        self.assertEqual(matching_blocked_company("某外包公司", "某外包公司"), "某外包公司")

    def test_null_rules_mean_no_rules(self):
        self.assertIsNone(matching_deal_breaker("需要996", None))
        self.assertIsNone(matching_blocked_company("某公司", None))

    def test_non_string_items_do_not_crash(self):
        # YAML `deal_breakers: [996]` parses the item as int.
        self.assertEqual(matching_deal_breaker("需要996加班", [996]), "996")
        self.assertIsNone(matching_deal_breaker("正常工作制", [996, None, ["外包"], {"k": "v"}]))
        self.assertIsNone(matching_blocked_company("正常公司", [None, ["某公司"]]))


if __name__ == "__main__":
    unittest.main()
