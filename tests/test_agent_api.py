import unittest

from bosshunter.agent_api import (
    AgentRequestError,
    _validated_agent_greeting,
    agent_preferences,
    apply_preferences,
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

    def test_salary_range_and_page_limit_are_validated(self):
        with self.assertRaisesRegex(AgentRequestError, "salary.min"):
            apply_preferences(load_config(), {"salary": {"min": 40, "max": 20}})
        with self.assertRaisesRegex(AgentRequestError, "max_pages"):
            apply_preferences(load_config(), {"max_pages": 11})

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



    def test_greeting_with_technology_names_is_accepted(self):
        for greeting in (
            "您好，我熟悉 Node.js 与 Vue.js，做过 ASP.NET 和 Next.js 项目，希望进一步沟通",
            "您好，我的简历 resume.pdf 已准备好，熟悉 socket.io 实时通信，希望沟通",
        ):
            with self.subTest(greeting=greeting):
                self.assertEqual(_validated_agent_greeting(greeting), greeting)

    def test_greeting_with_real_url_is_rejected(self):
        for greeting in (
            "您好，作品集在 example.com 欢迎查看，希望进一步沟通交流",
            "您好，我的作品集在 example.design 欢迎查看，希望进一步沟通",
            "您好，我的演示在 example.zip 欢迎查看，希望进一步沟通",
            "您好，我的文档在 example.com/resume.pdf 欢迎查阅，希望进一步沟通",
            "您好，作品集 https://example.com/work 欢迎查看，希望沟通",
            "您好，作品集 www.example.com 欢迎查看，希望进一步沟通",
            "您好，代码在 github.com/me/proj 欢迎查看，希望进一步沟通",
            "您好，我的邮箱 test@example.com 欢迎联系，希望进一步沟通",
            "您好，熟悉 Node.js，邮箱 test@example.com 欢迎联系沟通",
            "您好，我的邮箱test@example.com欢迎联系，希望进一步沟通",
        ):
            with self.subTest(greeting=greeting):
                with self.assertRaises(AgentRequestError):
                    _validated_agent_greeting(greeting)

if __name__ == "__main__":
    unittest.main()
