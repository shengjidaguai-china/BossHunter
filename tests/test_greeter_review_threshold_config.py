import unittest
from unittest.mock import MagicMock, patch

from bosshunter.ai import greeter


def _job() -> dict:
    return {
        "id": "threshold-job",
        "title": "工程师",
        "company": "示例公司",
        "salary": "20-30K",
        "experience": "3-5年",
        "jd": "负责开发与交付。" * 50,
        "score_reason": "匹配",
    }


def _generate(threshold):
    db = MagicMock()
    with (
        patch("bosshunter.ai.greeter.get_db", return_value=db),
        patch("bosshunter.ai.greeter.get_jobs_by_status", return_value=[_job()]),
        patch("bosshunter.ai.greeter._get_resume_summary", return_value="简历摘要"),
        patch(
            "bosshunter.ai.greeter._call_claude",
            side_effect=["这是一条招呼语。", '{"avg": 5, "critique": "太泛"}'],
        ),
        patch(
            "bosshunter.ai.greeter.save_generated_greeting_preview",
            return_value=True,
        ) as save_preview,
    ):
        count = greeter.generate_greetings(
            {
                "ai": {
                    "greeting_style_suggestions": True,
                    "greeting_review_threshold": threshold,
                }
            }
        )
    return count, save_preview


class GreetingReviewThresholdConfigTests(unittest.TestCase):
    def test_malformed_threshold_falls_back_to_default_without_crashing(self):
        # avg=5 < default 7.0, so the critique must still be recorded and
        # the already-generated greeting must be saved.
        for threshold in ("high", {"min": 7}, [7], None, True, float("nan"), float("inf")):
            with self.subTest(threshold=repr(threshold)):
                count, save_preview = _generate(threshold)
                self.assertEqual(count, 1)
                save_preview.assert_called_once()
                self.assertIn("太泛", save_preview.call_args.kwargs["style_issues"])

    def test_numeric_string_threshold_keeps_its_value(self):
        # avg=5 is not below 4, so no critique: the quoted number is parsed
        # rather than replaced by the default.
        count, save_preview = _generate("4")
        self.assertEqual(count, 1)
        self.assertNotIn("太泛", save_preview.call_args.kwargs["style_issues"])

    def test_threshold_normalization(self):
        self.assertEqual(greeter._greeting_review_threshold({}), 7.0)
        self.assertEqual(
            greeter._greeting_review_threshold({"greeting_review_threshold": 6.5}),
            6.5,
        )
        self.assertEqual(
            greeter._greeting_review_threshold({"greeting_review_threshold": "8"}),
            8.0,
        )
        self.assertEqual(
            greeter._greeting_review_threshold({"greeting_review_threshold": 0}),
            0.0,
        )


if __name__ == "__main__":
    unittest.main()
