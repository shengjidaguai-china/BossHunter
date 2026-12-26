"""Unknown/NULL job status must not crash the status table.

jobs.status is nullable and may hold values this version does not know
(future version, manual DB edit, imported data). Such rows have no entry
in STATUS_STYLES, and wrapping the label as "[]label[/]" raised
rich MarkupError, crashing `bosshunter status` entirely.
"""

import io
from unittest.mock import MagicMock, patch

from rich.console import Console

from bosshunter.tracker import status as tracker_status


def _render(stats):
    out = io.StringIO()
    db = MagicMock()
    with patch.object(tracker_status, "get_db", return_value=db), patch.object(
        tracker_status, "get_stats", return_value=stats
    ), patch.object(
        tracker_status, "console", Console(file=out, width=80, legacy_windows=False)
    ):
        tracker_status.show_status()
    db.close.assert_called_once()
    return out.getvalue()


def test_unknown_status_renders_unstyled():
    text = _render({"sent": 2, "archived": 1})
    assert "archived" in text
    assert "已发送" in text


def test_null_status_renders_as_unknown():
    text = _render({None: 1, "sent": 2})
    assert "未知状态" in text
    assert "None" not in text


def test_markup_like_unknown_status_is_escaped():
    text = _render({"weird[/]": 1})
    assert "weird[/]" in text
