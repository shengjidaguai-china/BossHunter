"""Malformed provider output must degrade to None, not crash greeting generation."""

from bosshunter.ai import greeter


def test_deeply_nested_json_greeting_is_rejected_not_a_crash():
    assert greeter._normalize_greeting_response("[" * 5000 + "]" * 5000) is None
    assert (
        greeter._normalize_greeting_response('{"data":' * 3000 + '"hi"' + "}" * 3000)
        is None
    )


def test_oversized_integer_in_json_greeting_is_rejected_not_a_crash():
    assert (
        greeter._normalize_greeting_response('{"greeting": ' + "9" * 5000 + "}")
        is None
    )



def test_normal_wrapped_greeting_still_extracted():
    assert (
        greeter._normalize_greeting_response(
            '{"data": {"greeting": "您好，我想应聘这个岗位，有相关项目经验。"}}'
        )
        == "您好，我想应聘这个岗位，有相关项目经验。"
    )
