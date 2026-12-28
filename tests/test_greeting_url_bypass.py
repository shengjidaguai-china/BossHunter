import pytest

from bosshunter.agent_api import AgentRequestError, _validated_agent_greeting
from bosshunter.ai import greeter

BYPASS_URLS = [
    "example。com",
    "example．com",
    "ｅｘａｍｐｌｅ.com",
    "ｅｘａｍｐｌｅ．ｃｏｍ",
    "example\u200b.com",
    "example.\u200bcom",
    "203.0.113.7",
    "203.0.113.7:8080/work",
]

PROSE = [
    "熟悉Vue。React也熟练，做过电商后台和详情页设计",
    "做过电商。Python也熟练，有3.5年相关经验",
    "负责版本1.2.3迭代，2026.12.26前可到岗沟通",
    "期望薪资15.5K左右，熟悉主图与详情页设计流程",
]


@pytest.mark.parametrize("url", BYPASS_URLS)
def test_greeter_detects_obfuscated_untrusted_urls(tmp_path, url):
    config = {"profile": {"resume_path": str(tmp_path / "missing.md")}}
    assert greeter._has_untrusted_greeting_url(f"你好，我的作品集：{url}，欢迎查看", "真实简历", config)


@pytest.mark.parametrize("url", BYPASS_URLS)
def test_agent_greeting_rejects_obfuscated_urls(url):
    with pytest.raises(AgentRequestError, match="不能包含网址"):
        _validated_agent_greeting(f"你好，我做过电商设计，作品集在{url}欢迎查看案例")


@pytest.mark.parametrize("text", PROSE)
def test_prose_is_not_mistaken_for_a_url(tmp_path, text):
    config = {"profile": {"resume_path": str(tmp_path / "missing.md")}}
    assert greeter._extract_urls(text) == set()
    assert not greeter._has_untrusted_greeting_url(text, "真实简历", config)
    assert _validated_agent_greeting(text) == text


def test_user_provided_fullwidth_url_still_matches_itself(tmp_path):
    config = {
        "profile": {
            "resume_path": str(tmp_path / "missing.md"),
            "portfolio_url": "ｅｘａｍｐｌｅ．ｃｏｍ",
        }
    }
    assert not greeter._has_untrusted_greeting_url("作品集：example.com，欢迎查看", "真实简历", config)
    assert not greeter._has_untrusted_greeting_url("作品集：example。com，欢迎查看", "真实简历", config)
