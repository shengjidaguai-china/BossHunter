"""Fact-token extraction must not miss thousand separators or phone grouping.

Before the fix, "1,000元" extracted only "000元", so a generated "9,000元"
compared equal to the source amount; and "138-0000-0000" extracted no token
at all, so a fabricated replacement phone passed the integrity checks.
"""

from bosshunter.ai import resume


def test_grouped_amount_change_is_a_new_fact():
    base = "# 张三\n## 工作经历\n项目预算 1,000元，服务 10,000人。\n"
    candidate = "# 张三\n## 工作经历\n项目预算 9,000元，服务 99,000人。\n"
    assert resume._find_new_fact_tokens(candidate, base) == ["9,000元", "99,000人"]


def test_grouped_and_plain_amounts_are_equivalent():
    assert resume._find_new_fact_tokens("预算 1000元", "预算 1,000元") == []
    assert resume._find_new_fact_tokens("预算 1,000元", "预算 1000元") == []
    assert resume._find_new_fact_tokens("预算 1,000-2,000元", "预算 1000-2000元") == []


def test_dashed_phone_replacement_is_blocked():
    base = "# 张三\n电话：138-0000-0000\n## 工作经历\n内容。\n"
    candidate = "# 张三\n电话：139-1111-2222\n## 工作经历\n内容。\n"
    issues = resume._find_blocking_integrity_issues(candidate, base)
    assert any("139-1111-2222" in issue for issue in issues)
    assert resume._find_missing_core_facts(candidate, base) == ["138-0000-0000"]


def test_phone_grouping_and_country_code_are_equivalent():
    base = "# 张三\n电话：13800000000\n"
    for written in ("138-0000-0000", "138 0000 0000", "+86 138-0000-0000", "8613800000000"):
        candidate = f"# 张三\n电话：{written}\n"
        assert resume._find_new_fact_tokens(candidate, base) == [], written
        assert resume._find_missing_core_facts(candidate, base) == [], written


def test_plain_numbers_still_checked():
    assert resume._find_new_fact_tokens("提升 30%", "提升 20%") == ["30%"]
    assert resume._find_new_fact_tokens("年薪 10-99万", "年薪 10-20万") == ["10-99万"]
