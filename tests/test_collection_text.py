from bosshunter.collection.text import clean_job_description


def test_clean_job_description_collapses_crlf_and_cr_blank_lines():
    assert clean_job_description("A\r\n\r\n\r\n\r\nB") == "A\n\nB"
    assert clean_job_description("A\r\r\r\rB") == "A\n\nB"
