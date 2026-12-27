"""Unreadable resume files must degrade to the '无法读取简历' pause, not crash."""

from bosshunter.ai import greeter


def test_gbk_encoded_resume_degrades_to_empty(tmp_path):
    resume = tmp_path / "resume.md"
    resume.write_bytes("我的简历：三年开发经验".encode("gbk"))
    config = {"profile": {"resume_path": str(resume)}}
    assert greeter._get_resume_text(config) == ""


def test_resume_path_pointing_at_directory_degrades_to_empty(tmp_path):
    config = {"profile": {"resume_path": str(tmp_path)}}
    assert greeter._get_resume_text(config) == ""


def test_non_string_resume_path_degrades_to_empty():
    assert greeter._get_resume_text({"profile": {"resume_path": 123}}) == ""


def test_utf8_resume_still_read(tmp_path):
    resume = tmp_path / "resume.md"
    resume.write_text("三年开发经验", encoding="utf-8")
    config = {"profile": {"resume_path": str(resume)}}
    assert greeter._get_resume_text(config) == "三年开发经验"
