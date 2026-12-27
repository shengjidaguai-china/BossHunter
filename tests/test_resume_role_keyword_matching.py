"""Role-keyword direction check: case/full-width variants and substrings."""

from __future__ import annotations

import unittest

from bosshunter.ai.resume import _find_resume_quality_issues

_BASE = (
	"# 张三\n## 个人优势\n后端开发。\n## 工作经历\n示例公司。\n"
	"## 教育经历\n示例大学。\n## 相关技能\nPython。\n"
)


def _issues(title: str, skill_line: str = "Python 后端开发。") -> list[str]:
	markdown = (
		"# 张三\n## 个人优势\n交付稳定。\n## 工作经历\n负责订单系统。\n"
		f"## 教育经历\n示例大学。\n## 相关技能\n{skill_line}\n"
	)
	job = {"title": title, "company": "示例公司", "company_industry": "", "jd": ""}
	return _find_resume_quality_issues(markdown, _BASE, job)


class RoleKeywordMatchingTests(unittest.TestCase):
	def test_lowercase_and_fullwidth_triggers_are_detected(self):
		for title, group in (
			("ai产品经理", "AI/科技"),
			("ＡＩ产品经理", "AI/科技"),
			("pr经理", "媒体/PR/传播"),
			("ＰＲ经理", "媒体/PR/传播"),
		):
			with self.subTest(title=title):
				self.assertIn(f"未体现岗位关键词方向：{group}", _issues(title))

	def test_ascii_substring_inside_other_words_does_not_trigger(self):
		# PRODUCT contains "PR" and MAINTENANCE contains "AI"; neither is
		# a media/PR or AI role.
		for title in ("PRODUCT Manager", "MAINTENANCE工程师"):
			with self.subTest(title=title):
				self.assertEqual(
					[i for i in _issues(title) if "岗位关键词方向" in i], [],
				)

	def test_lowercase_and_fullwidth_resume_keywords_satisfy_direction(self):
		for skill_line in ("ai应用开发。", "ＡＩ应用开发。"):
			with self.subTest(skill_line=skill_line):
				self.assertEqual(
					[i for i in _issues("AI产品经理", skill_line)
					 if "岗位关键词方向" in i],
					[],
				)

	def test_plain_matches_still_behave(self):
		self.assertIn(
			"未体现岗位关键词方向：AI/科技", _issues("AI产品经理"),
		)
		self.assertEqual(
			[i for i in _issues("PR经理", "品牌传播策划。")
			 if "岗位关键词方向" in i],
			[],
		)


if __name__ == "__main__":
	unittest.main()
