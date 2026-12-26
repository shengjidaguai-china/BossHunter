import io
from types import SimpleNamespace

from rich.console import Console

from bosshunter import main


def _capture_console(monkeypatch):
    buffer = io.StringIO()
    monkeypatch.setattr(main, "console", Console(file=buffer, width=200))
    return buffer


def test_ai_status_escapes_markup_in_check_text(monkeypatch):
    buffer = _capture_console(monkeypatch)
    monkeypatch.setattr(
        "bosshunter.web.preflight.check_ai_connection",
        lambda config, required=True: [
            {
                "status": "pass",
                "message": "连接 [/] 异常",
                "detail": "地址 http://[/]:9222 不可达",
            }
        ],
    )
    ctx = SimpleNamespace(obj={"config": {}})

    main.ai_status.callback.__wrapped__(ctx)

    output = buffer.getvalue()
    assert "连接 [/] 异常" in output
    assert "http://[/]:9222" in output


def test_scrape_escapes_markup_in_keywords(monkeypatch):
    buffer = _capture_console(monkeypatch)
    monkeypatch.setattr("bosshunter.scraper.jobs.scrape_jobs", lambda *a: 0)
    monkeypatch.setattr(main, "_hint_web", lambda: None)
    monkeypatch.setattr(main, "_hint_star_support", lambda: None)
    ctx = SimpleNamespace(obj={"config": {"search": {"keywords": ["[/]工程师"]}}})

    main.scrape.callback.__wrapped__(ctx, None, None)

    assert "[/]工程师" in buffer.getvalue()
