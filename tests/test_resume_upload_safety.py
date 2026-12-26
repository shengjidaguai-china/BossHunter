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


def _docx_table(rows):
    from xml.etree import ElementTree

    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(
        "<w:tr>" + "".join(
            f"<w:tc><w:p><w:r><w:t>{cell}</w:t></w:r></w:p></w:tc>" if cell else "<w:tc><w:p/></w:tc>"
            for cell in row
        ) + "</w:tr>"
        for row in rows
    )
    return ElementTree.fromstring(f'<w:tbl xmlns:w="{ns}">{body}</w:tbl>')


def test_docx_table_keeps_empty_cells_as_column_placeholders():
    from bosshunter.web.resume_upload import _table_to_markdown

    table = _docx_table([
        ["姓名", "", "电话"],
        ["张三", "工程师", ""],
        ["", "", ""],
        ["李四", "", "13800000000"],
    ])

    assert _table_to_markdown(table) == [
        "姓名 |  | 电话",
        "张三 | 工程师 | ",
        "李四 |  | 13800000000",
    ]
