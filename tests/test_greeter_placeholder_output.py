"""Unfilled template placeholders in model output must not reach an HR.

A greeting still containing slots such as ``[您的姓名]``, ``XX公司`` or
``{company}`` is malformed output: it should degrade to ``None`` so the
existing retry path regenerates it instead of saving/sending the template.
"""

from unittest.mock import patch

import pytest

from bosshunter.ai import greeter


@pytest.mark.parametrize(
    "response",
    [
        "您好，我是[您的姓名]，想应聘贵公司的后端开发岗位，有三年相关经验。",
        "您好，我对【公司名称】的【岗位名称】很感兴趣，做过类似的系统。",
        "您好，我想应聘<岗位名称>，此前负责过订单系统的开发。",
        "您好，我是XX，想应聘贵公司XX岗位，有相关项目经验。",
        "您好，我是××，此前在××公司做后端开发。",
        "您好，我叫____，想应聘这个岗位。",
        "您好，我想应聘{company}的{title}岗位，有相关经验。",
        "您好，我是{{name}}，想应聘贵公司的开发岗位。",
        "您好，我是${name}，做过支付系统，想应聘这个岗位。",
        "您好，我的经历是[待填写]，想应聘这个岗位。",
        "您好，相关经历待补充，想应聘贵公司的开发岗位。",
        "您好，我是您的姓名，想应聘这个岗位。",
        '{"greeting": "您好，我是[姓名]，想应聘贵公司的开发岗位。"}',
        "```text\n您好，我想应聘贵司[职位]，有相关经验。\n```",
        "您好，我想应聘某某公司的开发岗位，有相关经验。",
        "您好，我是%s，想应聘贵公司的开发岗位。",
        "您好，我想应聘{0}岗位，此前做过类似系统。",
    ],
)
def test_placeholder_greeting_is_rejected(response):
    assert greeter._normalize_greeting_response(response) is None


@pytest.mark.parametrize(
    "response",
    [
        "您好，我做过订单系统后端，想应聘这个岗位，熟悉 Python 和 MySQL。",
        "您好，我熟悉 [Python] 生态和 Node.js，做过 TODO 清单应用。",
        "您好，我在（成都）做过支付系统，负责过【急聘】方向的接口开发。",
        "您好，我用过 {a: 1} 这类结构做配置，也熟悉 DirectX 和 Xbox 平台。",
    ],
)
def test_legitimate_greeting_is_kept(response):
    assert greeter._normalize_greeting_response(response) == response


def test_placeholder_retry_feedback_names_the_problem():
    job = {"title": "后端开发", "company": "示例公司", "salary": "10-15K", "jd": "负责后端开发"}
    feedback: list[str] = []
    with patch.object(
        greeter, "_call_claude", return_value="您好，我是[您的姓名]，想应聘这个岗位。"
    ):
        result = greeter._generate_greeting_once(
            job, "真实简历摘要", {"profile": {}, "ai": {}}, failure_feedback=feedback
        )
    assert result is None
    assert feedback and "占位符" in feedback[0]
