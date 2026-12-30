"""Prefilter internship signal: Chinese non-offering mentions are not roles."""

import pytest

from bosshunter.ai.prefilter import quick_score

CONFIG = {"profile": {"allow_internship": False, "salary_min": 0, "salary_max": 0}}


def _score(title: str) -> tuple[int, str]:
    # Non-BOSS source: internship_rejection (employment layer) only guards
    # BOSS jobs, so this isolates the prefilter title signal, which is also
    # what yupao collection calls directly.
    job = {
        "title": title,
        "company": "示例科技有限公司",
        "salary": "15-25K",
        "jd": "",
        "source_platform": "zhilian",
    }
    return quick_score(job, CONFIG)


@pytest.mark.parametrize(
    "title",
    [
        "Python工程师（不招实习生）",
        "Java开发（非实习）",
        "谢绝实习生",
        "不接受实习生投递的后端工程师",
        "实习生勿投",
        "实习生导师",
        "实习生带教工程师",
        "带教实习生的Java工程师",
        "实习经验优先的Java工程师",
        "有实习经历者优先",
        "不招管培生",
        "非管培岗位",
        "管培生导师",
        "Python工程师",
    ],
)
def test_non_offering_mentions_are_not_hard_filtered(title):
    score, reason = _score(title)
    assert score == 100, (title, reason)


@pytest.mark.parametrize(
    "title",
    [
        "Java实习生",
        "实习工程师",
        "管培生",
        "管理培训生（管培）",
        # Mixed context: the offered role still counts.
        "不招实习生，但招管培生",
        "不招管培生，但招实习生",
        "实习生导师兼实习生招聘",
        # Only interns may apply: still an internship role.
        "非实习生勿投",
        "非管培生勿投",
    ],
)
def test_offered_internship_roles_still_filtered(title):
    assert _score(title) == (0, "实习/管培岗位")
