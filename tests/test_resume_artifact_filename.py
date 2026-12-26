"""Tailored-resume artifact filenames strip bidi/Cc controls from job text."""

from __future__ import annotations

import unittest

from bosshunter.ai.resume import _safe_resume_basename


class SafeResumeBasenameTests(unittest.TestCase):
	def test_bidi_controls_stripped_from_company_and_title(self):
		job = {"company": "科技\u202egnp", "title": "工程师\u2066高级\u2069", "id": "1"}
		self.assertEqual(_safe_resume_basename(job), "科技gnp_工程师高级_1")

	def test_embedding_controls_stripped(self):
		job = {"company": "a\u202ab\u202cc", "title": "x\u202dy\u202ez", "id": "2"}
		self.assertEqual(_safe_resume_basename(job), "abc_xyz_2")

	def test_cc_controls_stripped_including_c1(self):
		job = {"company": "a\x85b\x9fc", "title": "工程师\x00\x07\x7f", "id": "3"}
		self.assertEqual(_safe_resume_basename(job), "abc_工程师_3")

	def test_normal_text_and_zwj_preserved(self):
		job = {"company": "正常公司", "title": "Python工程师👨\u200d💻", "id": "4"}
		self.assertEqual(_safe_resume_basename(job), "正常公司_Python工程师👨\u200d💻_4")

	def test_illegal_path_chars_still_stripped(self):
		job = {"company": "a/b\\c:d", "title": 'e*f?g"h<i>j|k', "id": "5"}
		self.assertEqual(_safe_resume_basename(job), "abcd_efghijk_5")


if __name__ == "__main__":
	unittest.main()
