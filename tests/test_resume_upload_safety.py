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


def _make_pdf(page_texts):
    import io

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    for text in page_texts:
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        contents = DecodedStreamObject()
        contents.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = contents
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_pdf_upload_rejects_too_many_pages(monkeypatch):
    import bosshunter.web.resume_upload as resume_upload

    monkeypatch.setattr(resume_upload, "MAX_PDF_PAGES", 2)
    with pytest.raises(ResumeUploadError, match="页数超过"):
        prepare_resume_content("resume.pdf", _make_pdf(["One", "Two", "Three"]))


def test_pdf_upload_rejects_too_many_extracted_chars(monkeypatch):
    import bosshunter.web.resume_upload as resume_upload

    monkeypatch.setattr(resume_upload, "MAX_PDF_TEXT_CHARS", 10)
    with pytest.raises(ResumeUploadError, match="字符限制"):
        prepare_resume_content("resume.pdf", _make_pdf(["12345678", "abcdefgh"]))


def test_pdf_upload_within_caps_still_extracts():
    filename, content = prepare_resume_content("resume.pdf", _make_pdf(["Candidate Name"]))
    assert filename == "resume.md"
    assert b"Candidate Name" in content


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
    ],
)
def test_safe_resume_filename_sanitizes_windows_unsafe_names(raw_name, expected):
    assert safe_resume_filename(raw_name) == expected


def test_safe_resume_filename_strips_trailing_dot_or_space_after_truncation():
    raw_name = ("a" * 195) + " . " + ("b" * 10) + ".md"
    result = safe_resume_filename(raw_name)
    stem = result[: -len(".md")]
    assert not stem.endswith((" ", "."))
    assert len(result.encode("utf-8")) <= 200
