import io
from unittest.mock import patch

from rich.console import Console

from bosshunter import pipeline


def test_pipeline_monitor_loop_escapes_rich_markup_in_errors():
    config = {"search": {"keywords": ["AI"]}, "monitor": {"initial_cooldown_minutes": 0, "interval": 30}}
    buf = io.StringIO()
    test_console = Console(file=buf, force_terminal=False, color_system=None, width=120)
    with (
        patch.object(pipeline, "console", test_console),
        patch("bosshunter.pipeline.configure"),
        patch("bosshunter.pipeline.check_chrome_connection", return_value={"Browser": "Chrome"}),
        patch("bosshunter.pipeline.find_boss_tab", return_value={"targetId": "t1"}),
        patch("bosshunter.scraper.jobs.scrape_jobs", return_value=0),
        patch("bosshunter.ai.scorer.score_jobs", return_value=(1, 0)),
        patch("bosshunter.ui.confirm.show_confirmation", return_value=1),
        patch("bosshunter.ai.greeter.generate_greetings", return_value=1),
        patch("bosshunter.executor.sender.send_greetings", return_value=1),
        patch("bosshunter.executor.monitor.monitor_and_send_resumes", side_effect=[RuntimeError("err [/][/]"), {"stop_reason": "done"}]),
        patch("time.sleep"),
    ):
        pipeline.run_pipeline(config)

    assert "err [/][/]" in buf.getvalue()
