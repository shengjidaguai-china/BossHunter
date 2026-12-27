from bosshunter.collection.text import clean_job_description


def test_clean_job_description_collapses_crlf_and_cr_blank_lines():
    assert clean_job_description("A\r\n\r\n\r\n\r\nB") == "A\n\nB"
    assert clean_job_description("A\r\r\r\rB") == "A\n\nB"


def test_clean_job_description_strips_control_and_bidi_characters():
    dirty = "负责\x00Python\x07开发\x1b[31m\x7f\x85，\u202e隐藏\u2066要求\u2069"
    assert clean_job_description(dirty) == "负责Python开发[31m，隐藏要求"


def test_clean_job_description_strips_lone_surrogates_so_result_is_encodable():
    cleaned = clean_job_description("负责\ud800Python\udfff开发")
    assert cleaned == "负责Python开发"
    cleaned.encode("utf-8")


def test_clean_job_description_preserves_legitimate_text():
    assert clean_job_description("熟悉 Python\t与 SQL\n负责👩\u200d💻开发") == "熟悉 Python 与 SQL\n负责👩\u200d💻开发"
