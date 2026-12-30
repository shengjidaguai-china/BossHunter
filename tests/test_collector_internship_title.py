"""Collector internship title gate: negated/mentor/experience mentions and
English words merely containing "intern" must not filter full-time titles."""

import pytest

from bosshunter.collection.platforms.job51 import _is_internship as job51_is_internship
from bosshunter.collection.platforms.liepin import _is_internship as liepin_is_internship
from bosshunter.collection.platforms.zhilian import _is_internship as zhilian_is_internship
from bosshunter.ai.prefilter import is_internship_title


@pytest.mark.parametrize("title", [
    "Internal Audit Manager",
    "International Sales",
    "Internet产品经理",
    "Python工程师（不招实习生）",
    "Java开发（非实习）",
    "实习生导师",
    "有实习经验者优先",
    "无实习经验要求",
    "实习生勿投",
    "高级工程师",
])
def test_full_time_titles_are_not_internships(title):
    assert is_internship_title(title) is False


@pytest.mark.parametrize("title", [
    "Python实习生",
    "管培生",
    "Software Intern",
    "AllIntern",
    "不接受非实习生",
    "Internship Program",
    "非实习生勿投",
    "不招实习生，但招管培生",
    "实习生/正式工均可",
])
def test_internship_titles_still_match(title):
    assert is_internship_title(title) is True


def test_all_collectors_share_the_gate():
    assert job51_is_internship("Internal Audit Manager", "") is False
    assert zhilian_is_internship("Python工程师（不招实习生）") is False
    assert liepin_is_internship("实习生导师") is False
    assert job51_is_internship("Python实习生", "") is True
    assert zhilian_is_internship("管培生") is True
    assert liepin_is_internship("Software Intern") is True
