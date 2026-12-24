import pytest

from bosshunter.web.resume_upload import ResumeUploadError, prepare_resume_content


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
