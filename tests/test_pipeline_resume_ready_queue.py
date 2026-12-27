"""Pipeline must resume an already-approved, ready-to-send queue.

Jobs that were approved and already have a greeting are not "pending
confirmation", so ``show_confirmation`` returns False when nothing else is
pending.  The pipeline used to treat that as a cancellation (and, when new
jobs were all filtered out, returned even earlier), so an interrupted run's
ready-to-send greetings could never be sent by re-running the pipeline and
the monitor never started.
"""

from unittest.mock import MagicMock, patch

from bosshunter import pipeline


def _run(*, scraped, scored, pending, ready, confirmation):
    config = {
        "search": {"keywords": ["AI"]},
        "monitor": {"initial_cooldown_minutes": 0, "interval": 30},
    }
    fake_db = MagicMock()
    send = MagicMock(return_value=1)
    monitor = MagicMock(return_value={"stop_reason": "done"})
    with (
        patch.object(pipeline, "console", MagicMock()),
        patch("bosshunter.pipeline.configure"),
        patch("bosshunter.pipeline.check_chrome_connection", return_value={"Browser": "Chrome"}),
        patch("bosshunter.pipeline.find_boss_tab", return_value={"targetId": "t1"}),
        patch("bosshunter.scraper.jobs.scrape_jobs", return_value=scraped),
        patch("bosshunter.ai.scorer.score_jobs", return_value=scored),
        patch("bosshunter.ui.confirm.show_confirmation", return_value=confirmation),
        patch("bosshunter.ai.greeter.generate_greetings", return_value=0),
        patch("bosshunter.executor.sender.send_greetings", send),
        patch("bosshunter.executor.monitor.monitor_and_send_resumes", monitor),
        patch("bosshunter.db.get_db", return_value=fake_db),
        patch("bosshunter.db.get_jobs_pending_confirmation", return_value=pending),
        patch("bosshunter.db.get_jobs_ready_to_send", return_value=ready),
        patch("time.sleep"),
    ):
        pipeline.run_pipeline(config)
    return send, monitor, fake_db


def test_ready_queue_resumes_when_new_jobs_all_filtered():
    send, monitor, fake_db = _run(
        scraped=1, scored=(0, 1), pending=[], ready=[{"id": "j1"}], confirmation=False
    )
    send.assert_called_once()
    monitor.assert_called_once()
    fake_db.close.assert_called()


def test_ready_queue_resumes_when_nothing_pending_confirmation():
    send, monitor, _ = _run(
        scraped=0, scored=(0, 0), pending=[], ready=[{"id": "j1"}], confirmation=False
    )
    send.assert_called_once()
    monitor.assert_called_once()


def test_user_cancellation_still_blocks_sending():
    # Pending jobs existed and the user declined/cancelled: do not send the
    # pre-existing ready queue behind their back.
    send, monitor, _ = _run(
        scraped=0,
        scored=(0, 0),
        pending=[{"id": "j2"}],
        ready=[{"id": "j1"}],
        confirmation=False,
    )
    send.assert_not_called()
    monitor.assert_not_called()


def test_no_queue_at_all_still_ends_pipeline():
    send, monitor, _ = _run(
        scraped=1, scored=(0, 1), pending=[], ready=[], confirmation=False
    )
    send.assert_not_called()
    monitor.assert_not_called()
