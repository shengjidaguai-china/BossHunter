import pytest

from bosshunter.web.resume_upload import ResumeUploadError, prepare_resume_content, safe_resume_filename


def test_markdown_upload_rejects_non_utf8_bytes():
    with pytest.raises(ResumeUploadError, match="UTF-8"):
        prepare_resume_content("resume.md", b"\xff\xfe\x00")


def test_markdown_upload_keeps_valid_utf8_content():
    content = "# 真实简历\n".encode("utf-8")
    filename, normalized = prepare_resume_content("真实简历.md", content)

    assert filename == "真实简历.md"
    assert normalized == content


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        ("resume:v1.md", "resume_v1.md"),
        ("a?b.pdf", "a_b.pdf"),
        ("a*b.docx", "a_b.docx"),
        ("a<b.md", "a_b.md"),
        ("foo|bar.md", "foo_bar.md"),
        ("???.md", "resume.md"),
        ("CON.md", "_CON.md"),
        ("NUL.pdf", "_NUL.pdf"),
        ("aux.md", "_aux.md"),
        ("COM1.md", "_COM1.md"),
        ("COM¹.md", "_COM¹.md"),
        ("lpt².pdf", "_lpt².pdf"),
        ("COM³.foo.docx", "_COM³.foo.docx"),
        ("COM10.md", "COM10.md"),
        ("CON" + " " * 196 + "b.md", "_CON.md"),
        ("NUL." + "a" * 200 + ".md", "_NUL." + "a" * 192 + ".md"),
        ("lpt9.pdf", "_lpt9.pdf"),
        ("CON.tar.md", "_CON.tar.md"),
        ("CON .tar.md", "_CON .tar.md"),
        ("LPT1.foo.pdf", "_LPT1.foo.pdf"),
        ("真实简历.md", "真实简历.md"),
        # Bidi controls must not survive into the stored filename, where
        # they would make the displayed name differ from the real one.
        ("简历\u202egnp.md", "简历gnp.md"),
        ("resume\u202emd.exe.md", "resumemd.exe.md"),
        ("a\u202ab\u202bc\u202cd\u202de.md", "abcde.md"),
        ("a\u2066b\u2067c\u2068d\u2069e.md", "abcde.md"),
        ("resume.m\u202ed", "resume.md"),
        ("resume.md\u202e", "resume.md"),
        # C1 controls were previously kept (only C0/DEL were stripped).
        ("a\x85b\x9fc.md", "abc.md"),
        ("a\x00b\x1bc\x7fd.md", "abcd.md"),
        # Legitimate format characters (ZWJ in emoji sequences) stay.
        ("简历👨\u200d💻.md", "简历👨\u200d💻.md"),
    ],
)
def test_safe_resume_filename_sanitizes_windows_unsafe_names(raw_name, expected):
    assert safe_resume_filename(raw_name) == expected


def test_safe_resume_filename_rejects_name_of_only_bidi_controls():
    with pytest.raises(ResumeUploadError):
        safe_resume_filename("\u202e\u2066.md")


def test_safe_resume_filename_strips_trailing_dot_or_space_after_truncation():
    raw_name = ("a" * 195) + " . " + ("b" * 10) + ".md"
    result = safe_resume_filename(raw_name)
    stem = result[: -len(".md")]
    assert not stem.endswith((" ", "."))
    assert len(result.encode("utf-8")) <= 200
