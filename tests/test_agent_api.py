import math
import unittest

from bosshunter.agent_api import AgentRequestError, agent_preferences, apply_preferences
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

    def test_fractional_and_string_numbers_are_not_silently_truncated_or_coerced(self):
        # int() truncation used to turn salary.max=0.9 into 0 (no upper
        # bound), let 100.9/-0.9 slip past the range check, and accept
        # numeric strings such as "1_0" from a structured agent request.
        for patch in (
            {"salary": {"min": 0, "max": 0.9}},
            {"salary": {"min": -0.5, "max": 20}},
            {"score_threshold": 71.9},
            {"score_threshold": 100.9},
            {"score_threshold": -0.9},
            {"score_threshold": "71"},
            {"score_threshold": "1_0"},
            {"max_pages": 2.9},
            {"max_pages": {"boss": 2.9}},
            {"max_pages": "3"},
        ):
            with self.subTest(patch=patch):
                with self.assertRaisesRegex(AgentRequestError, "必须是整数"):
                    apply_preferences(load_config(), patch)

        # Integral JSON numbers (71.0) and plain ints stay accepted.
        updated, _ = apply_preferences(load_config(), {
            "salary": {"min": 20.0, "max": 35},
            "score_threshold": 71.0,
            "max_pages": 2.0,
        })
        self.assertEqual(updated["profile"]["salary_min"], 20)
        self.assertEqual(updated["profile"]["salary_max"], 35)
        self.assertEqual(updated["scoring"]["threshold"], 71)
        self.assertEqual(updated["search"]["max_pages"], 2)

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


if __name__ == "__main__":
    unittest.main()
