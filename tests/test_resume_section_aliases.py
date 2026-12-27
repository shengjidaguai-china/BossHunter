"""个人概述/专业技能 are the display names of 个人优势/相关技能, not missing sections.

_resume_display_markdown renames those headings when rendering, but the
quality check only knew the work/education aliases, so a generated resume
using 个人概述/专业技能 was reported as missing two sections and burned the
single correction retry. Symmetrically, a master resume using the alias
names had those sections unprotected against being dropped.
"""

from bosshunter.ai import resume

BASE = """# 张三
## 基本信息
电话 13800000000
## 个人优势
内容策划与数据复盘经验丰富。
## 工作经历
负责内容运营与增长复盘工作。
## 教育经历
示例大学本科毕业。
## 相关技能
熟悉 Python 与数据分析工具。
"""


def _missing(candidate, base=BASE):
    return [
        issue
        for issue in resume._find_resume_quality_issues(candidate, base)
        if "常规栏目" in issue
    ]


def test_display_alias_headings_satisfy_required_sections():
    candidate = BASE.replace("## 个人优势", "## 个人概述").replace("## 相关技能", "## 专业技能")
    assert _missing(candidate) == []


def test_truly_missing_section_is_still_reported():
    candidate = BASE.replace("## 相关技能\n熟悉 Python 与数据分析工具。\n", "")
    assert _missing(candidate) == ["缺少基础简历中的常规栏目：相关技能"]


def test_alias_named_master_sections_are_protected():
    base = BASE.replace("## 个人优势", "## 个人概述").replace("## 相关技能", "## 专业技能")
    candidate = base.replace("## 个人概述\n内容策划与数据复盘经验丰富。\n", "")
    assert _missing(candidate, base) == ["缺少基础简历中的常规栏目：个人优势"]
    assert _missing(base, base) == []
