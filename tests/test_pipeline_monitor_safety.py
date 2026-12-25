from unittest.mock import patch

import pytest

from bosshunter.pipeline import run_pipeline


@pytest.mark.parametrize("bad_value", [float("inf"), float("-inf"), float("nan")])
def test_pipeline_nonfinite_initial_cooldown_falls_back_to_default(bad_value):
    config = {
        "search": {"keywords": ["AI"]},
        "monitor": {"initial_cooldown_minutes": bad_value, "interval": 30},
    }
    with (
        patch("bosshunter.pipeline.configure"),
        patch("bosshunter.pipeline.check_chrome_connection", return_value={"Browser": "Chrome"}),
        patch("bosshunter.pipeline.find_boss_tab", return_value={"targetId": "t1"}),
        patch("bosshunter.scraper.jobs.scrape_jobs", return_value=0),
        patch("bosshunter.ai.scorer.score_jobs", return_value=(1, 0)),
        patch("bosshunter.ui.confirm.show_confirmation", return_value=1),
        patch("bosshunter.ai.greeter.generate_greetings", return_value=1),
        patch("bosshunter.executor.sender.send_greetings", return_value=1),
        patch("bosshunter.executor.monitor.monitor_and_send_resumes", return_value={"stop_reason": "risk"}),
        patch("time.sleep") as sleep,
    ):
        run_pipeline(config)

    sleep.assert_called_once_with(10 * 60)
