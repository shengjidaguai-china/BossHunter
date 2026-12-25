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
