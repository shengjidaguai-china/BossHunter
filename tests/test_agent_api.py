import math
import unittest

from bosshunter.agent_api import (
    AgentRequestError,
    agent_preferences,
    apply_preferences,
    validate_agent_evaluations,
)
from bosshunter.config import load_config


class AgentPreferencesTests(unittest.TestCase):
    def test_apply_preferences_updates_search_and_profile_without_touching_ai(self):
        config = load_config()
        config["ai"]["api_key"] = "private-key-must-not-be-exposed"

        updated, changes = apply_preferences(config, {
            "keywords": ["AI 应用工程师", "Python 后端"],
            "cities": ["杭州", "南京"],
            "salary": {"min": 20, "max": 35},
            "deal_breakers": ["外包", "996"],
            "score_threshold": 78,
            "platform_order": ["boss"],
            "max_pages": 2,
        })

        self.assertEqual(updated["search"]["keywords"], ["AI 应用工程师", "Python 后端"])
        self.assertEqual(updated["profile"]["target_cities"], ["杭州", "南京"])
        self.assertEqual(updated["profile"]["salary_min"], 20)
        self.assertEqual(updated["profile"]["salary_max"], 35)
        self.assertEqual(updated["platforms"]["boss"]["search"]["max_pages"], 2)
        self.assertFalse(updated["platforms"]["zhilian"]["enabled"])
        self.assertEqual(updated["ai"]["api_key"], "private-key-must-not-be-exposed")
        self.assertTrue(any(change["path"] == "profile.salary_min" for change in changes))
        self.assertFalse(any(change["path"].startswith("ai.") for change in changes))

    def test_agent_preferences_does_not_return_ai_credentials(self):
        config = load_config()
        config["ai"]["api_key"] = "private-key-must-not-be-exposed"

        preferences = agent_preferences(config)

        self.assertNotIn("ai", preferences)
        self.assertNotIn("private-key-must-not-be-exposed", str(preferences))

    def test_credentials_and_delivery_settings_are_rejected(self):
        for patch in (
            {"api_key": "not-allowed"},
            {"throttle": {"daily_limit": 200}},
            {"auto_score": True},
        ):
            with self.subTest(patch=patch):
                with self.assertRaises(AgentRequestError):
                    apply_preferences(load_config(), patch)

    def test_control_characters_in_text_fields_are_rejected(self):
        for patch in (
            {"keywords": ["Java\nPython"]},
            {"cities": ["杭\u202e州"]},
            {"deal_breakers": ["外\x00包"]},
            {"education": "本\x1b[31m科"},
            {"recruitment_type": "campus\u2066"},
        ):
            with self.subTest(patch=patch):
                with self.assertRaisesRegex(AgentRequestError, "控制字符"):
                    apply_preferences(load_config(), patch)

    def test_legitimate_text_is_still_accepted(self):
        updated, _ = apply_preferences(load_config(), {
            "keywords": ["C++", "Node.js", "AI 应用工程师 👩‍💻"],
            "cities": ["杭州"],
            "education": "本科",
        })
        self.assertEqual(updated["search"]["keywords"][2], "AI 应用工程师 👩‍💻")

    def test_salary_range_and_page_limit_are_validated(self):
        with self.assertRaisesRegex(AgentRequestError, "salary.min"):
            apply_preferences(load_config(), {"salary": {"min": 40, "max": 20}})
        with self.assertRaisesRegex(AgentRequestError, "max_pages"):
            apply_preferences(load_config(), {"max_pages": 11})

    def test_malformed_stored_config_degrades_instead_of_crashing(self):
        config = load_config()
        config["collection"]["default_order"] = 5
        config["profile"]["salary_min"] = math.inf
        config["profile"]["education"] = {"level": "本科"}
        config["profile"]["allow_internship"] = "false"
        config["search"]["keywords"] = [None, {"a": 1}, ["x"], " Python ", ""]
        config["platforms"]["boss"]["search"]["max_pages"] = math.inf
        config["scoring"]["threshold"] = math.nan

        preferences = agent_preferences(config)

        self.assertEqual(preferences["platform_order"], ["boss"])
        self.assertEqual(preferences["salary"], {"min": 0, "max": 0})
        self.assertEqual(preferences["education"], "")
        self.assertFalse(preferences["allow_internship"])
        self.assertEqual(preferences["keywords"], ["Python"])
        self.assertEqual(preferences["max_pages"]["boss"], 3)
        self.assertEqual(preferences["score_threshold"], 71)

        updated, _ = apply_preferences(config, {"keywords": ["AI"]})
        self.assertEqual(updated["platforms"]["boss"]["search"]["keywords"], ["AI"])

    def test_non_finite_numbers_are_rejected_as_request_errors(self):
        # JSON parsers may decode Infinity/-Infinity/NaN literals to floats;
        # int(inf) raises OverflowError, which must not escape as a 500.
        for patch in (
            {"salary": {"min": float("inf"), "max": 35}},
            {"salary": {"min": 20, "max": float("-inf")}},
            {"score_threshold": float("nan")},
            {"max_pages": float("inf")},
        ):
            with self.subTest(patch=patch):
                with self.assertRaisesRegex(AgentRequestError, "必须是数字"):
                    apply_preferences(load_config(), patch)


def _passing_score() -> dict:
    return {
        "role_summary": "AI 应用开发岗位",
        "core_duties": {"evidence": "有 RAG 项目经验", "score": 34},
        "transferable_evidence": {"evidence": "负责过后端交付", "score": 21},
        "hard_requirements": {"evidence": "学历与经验符合", "score": 14},
        "tools_industry": {"evidence": "熟悉 Python 与大模型应用", "score": 8},
        "practical_fit": {"evidence": "城市和薪资可接受", "score": 10},
        "caps": [],
        "hard_gaps": [],
        "reason": "岗位职责与已有项目经历高度相关",
        "missing": "",
    }


class AgentEvaluationTextTests(unittest.TestCase):
    def test_greeting_control_characters_are_rejected(self):
        base = "您好，我有三年 Python 后端与 RAG 项目经验，期待与您进一步沟通交流。"
        for greeting in (
            base + "\u202e请查看作品集\u202c",
            base + "\x1b[31m红色\x1b[0m",
            base + "\x00",
        ):
            with self.subTest(greeting=repr(greeting)):
                with self.assertRaisesRegex(AgentRequestError, "控制字符"):
                    validate_agent_evaluations(
                        [{"job_id": "job-1", "score": _passing_score(), "greeting": greeting}],
                        71,
                    )

    def test_greeting_whitespace_is_still_collapsed(self):
        evaluations = validate_agent_evaluations(
            [{
                "job_id": "job-1",
                "score": _passing_score(),
                "greeting": "您好，我有三年 Python 后端经验，\n\t期待与您进一步沟通这个岗位。",
            }],
            71,
        )
        self.assertNotIn("\n", evaluations[0]["greeting"])


if __name__ == "__main__":
    unittest.main()
