"""browse_duration_min/max 畸形配置清洗：不再让发送批次崩溃。"""

import math
from unittest.mock import patch

import pytest

from bosshunter.executor import sender
from bosshunter.executor.sender import _browse_duration_range, _send_greeting_once


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({}, (15.0, 30.0)),
        ({"browse_duration_min": 5, "browse_duration_max": 10}, (5.0, 10.0)),
        # 引号数字保留数值
        ({"browse_duration_min": "5", "browse_duration_max": "10"}, (5.0, 10.0)),
        # 非有限/布尔/容器/非数字回退默认
        ({"browse_duration_min": float("inf")}, (15.0, 30.0)),
        ({"browse_duration_max": float("nan")}, (15.0, 30.0)),
        ({"browse_duration_min": True, "browse_duration_max": [30]}, (15.0, 30.0)),
        ({"browse_duration_min": "soon", "browse_duration_max": None}, (15.0, 30.0)),
        ({"browse_duration_min": 10**400}, (15.0, 30.0)),
        # 负数钳制为 0，倒置区间交换
        ({"browse_duration_min": -5, "browse_duration_max": -1}, (0.0, 0.0)),
        ({"browse_duration_min": 30, "browse_duration_max": 15}, (15.0, 30.0)),
    ],
)
def test_browse_duration_range_sanitizes(config, expected):
    assert _browse_duration_range(config) == expected


def test_send_greeting_once_survives_malformed_browse_duration():
    sleeps = []
    job = {"company": "示例公司", "title": "工程师", "url": "https://example.com/job/1"}
    config = {"browse_duration_min": "15", "browse_duration_max": float("inf")}
    with (
        patch.object(sender, "get_page_targets", return_value=[]),
        patch.object(sender, "new_tab", return_value="target-1"),
        patch.object(sender, "close_tab"),
        patch.object(
            sender,
            "_sleep_or_stop",
            side_effect=lambda seconds, _event: sleeps.append(seconds) or False,
        ),
        patch.object(
            sender,
            "evaluate",
            return_value='{"success": false, "error": "job_page_unavailable"}',
        ),
    ):
        result, _ = _send_greeting_once(job, "您好", config)
    assert result["error"] == "job_page_unavailable"
    assert len(sleeps) == 1
    assert math.isfinite(sleeps[0]) and 15.0 <= sleeps[0] <= 30.0
