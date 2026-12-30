"""Non-finite salary config must not leak into the scoring prompt."""

import math

import pytest

from bosshunter.ai.scorer import _as_number, _build_scoring_prompt

JOB = {
    "title": "工程师",
    "company": "示例公司",
    "city": "成都",
    "salary": "10-15K",
    "experience": "3年",
    "education": "本科",
    "jd": "负责后端开发",
}


def _prompt(profile):
    return _build_scoring_prompt(JOB, "候选人简历", {"profile": profile})


@pytest.mark.parametrize(
    "profile",
    [
        {"salary_min": math.nan, "salary_max": math.inf},
        {"salary_min": "nan", "salary_max": "inf", "salary_ceil_ratio": math.nan},
        {"salary_min": -math.inf, "salary_max": math.nan},
    ],
)
def test_nonfinite_salary_bounds_render_as_unset(profile):
    prompt = _prompt(profile)
    assert "期望薪资区间：0K-0K" in prompt
    assert "薪资上限放宽线：0K" in prompt
    assert "nanK" not in prompt
    assert "infK" not in prompt
    assert "候选人未设置薪资限制" in prompt


def test_nonfinite_ceil_ratio_falls_back_to_default():
    prompt = _prompt({"salary_min": 8, "salary_max": 16, "salary_ceil_ratio": math.inf})
    assert "期望薪资区间：8K-16K" in prompt
    assert "薪资上限放宽线：24K" in prompt


def test_boolean_salary_bounds_are_not_one_k():
    prompt = _prompt({"salary_min": True, "salary_max": False})
    assert "期望薪资区间：0K-0K" in prompt


def test_finite_salary_config_unchanged():
    prompt = _prompt({"salary_min": 8, "salary_max": 16, "salary_ceil_ratio": 1.25})
    assert "期望薪资区间：8K-16K" in prompt
    assert "薪资上限放宽线：20K" in prompt
    assert "月薪交集为10K-15K" in prompt


def test_as_number_defaults():
    assert _as_number(math.nan) == 0
    assert _as_number("inf", default=1.5) == 1.5
    assert _as_number(True, default=1.5) == 1.5
    assert _as_number("12.5") == 12.5
