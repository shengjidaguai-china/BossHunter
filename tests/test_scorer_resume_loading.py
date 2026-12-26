from bosshunter.ai.scorer import _load_resume


def test_load_resume_reads_utf8_file(tmp_path):
    resume = tmp_path / "resume.md"
    resume.write_text("真实简历", encoding="utf-8")

    assert _load_resume({"profile": {"resume_path": str(resume)}}) == "真实简历"


def test_load_resume_missing_file_returns_empty(tmp_path):
    assert _load_resume({"profile": {"resume_path": str(tmp_path / "missing.md")}}) == ""


def test_load_resume_directory_returns_empty(tmp_path):
    assert _load_resume({"profile": {"resume_path": str(tmp_path)}}) == ""


def test_load_resume_binary_pdf_returns_empty(tmp_path):
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4 \xff\xfe\x00binary")

    assert _load_resume({"profile": {"resume_path": str(resume)}}) == ""


def test_load_resume_non_string_path_returns_empty():
    assert _load_resume({"profile": {"resume_path": ["resume.md"]}}) == ""


def test_load_resume_non_dict_profile_returns_empty(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    assert _load_resume({"profile": "resume.md"}) == ""
