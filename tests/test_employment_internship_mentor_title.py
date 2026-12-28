import pytest

from bosshunter.employment import classify_employment, internship_rejection

CONFIG = {"profile": {"allow_internship": False}}


def _job(title):
    return {"title": title, "jd": "", "source_platform": "boss"}


@pytest.mark.parametrize(
    "title",
    [
        "实习生导师",
        "Java实习生导师",
        "实习导师",
        "实习生带教工程师",
        "带教实习生工程师",
        "实习经验优先的Java工程师",
        "有实习经历优先 Python开发",
        "实习背景优先产品经理",
        "实习 经验优先数据分析师",
    ],
)
def test_non_offering_title_mentions_are_not_internship(title):
    assert classify_employment(_job(title)) != "internship"
    assert internship_rejection(_job(title), CONFIG) == ""


@pytest.mark.parametrize(
    "title",
    [
        "Python实习生",
        "实习生",
        "Java开发实习生",
        "招实习生，也招实习生导师",
        "实习生导师（另招实习生）",
        "实习经验优先的实习生",
    ],
)
def test_real_internship_titles_still_internship(title):
    assert classify_employment(_job(title)) == "internship"
    assert internship_rejection(_job(title), CONFIG) == "实习/管培岗位"
