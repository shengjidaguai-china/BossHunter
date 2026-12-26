import tempfile
import unittest
from pathlib import Path

import yaml

from bosshunter.ai.scorer import _build_scoring_prompt
from bosshunter.config import DEFAULTS, load_config

TEXT_FIELDS = [
    field
    for field, default in DEFAULTS["profile"].items()
    if isinstance(default, str)
]


def _load(profile):
    with tempfile.TemporaryDirectory() as tmp:
        config_path = Path(tmp) / "config.yaml"
        config_path.write_text(
            yaml.safe_dump({"profile": profile}), encoding="utf-8"
        )
        return load_config(config_path)


class ProfileTextFieldTests(unittest.TestCase):
    def test_non_string_text_fields_fall_back_to_defaults(self):
        malformed_values = [{"level": "本科"}, ["campus"], 123, True, None]
        for field in TEXT_FIELDS:
            for value in malformed_values:
                with self.subTest(field=field, value=value):
                    cfg = _load({field: value})
                    self.assertEqual(
                        cfg["profile"][field], DEFAULTS["profile"][field]
                    )

    def test_string_text_fields_are_preserved(self):
        profile = {
            "resume_path": "./my-resume.md",
            "resume_output_dir": "./out",
            "education": "本科",
            "recruitment_type": "campus",
            "greeting_preference": "不提问",
            "fixed_greeting": "您好，我对这个岗位很感兴趣。",
        }
        cfg = _load(profile)
        for field, value in profile.items():
            self.assertEqual(cfg["profile"][field], value)

    def test_malformed_education_and_recruitment_type_do_not_crash_scorer(self):
        cfg = _load(
            {"education": {"level": "本科"}, "recruitment_type": ["campus"]}
        )
        job = {
            "title": "工程师",
            "company": "某公司",
            "city": "成都",
            "salary": "15-25K",
            "experience": "3年",
            "education": "本科",
            "recruitment_type": "experienced",
            "jd": "做开发",
        }
        prompt = _build_scoring_prompt(job, "简历内容", cfg)
        self.assertIn("最高学历：未填写", prompt)
        self.assertIn("求职招聘类型：未填写", prompt)
        self.assertNotIn("{'level'", prompt)


if __name__ == "__main__":
    unittest.main()
