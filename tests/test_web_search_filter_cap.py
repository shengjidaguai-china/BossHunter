"""Repeated job-search filter values must stay bounded instead of 500ing."""

import io
import json

import pytest

from bosshunter import db as db_module
from bosshunter.web import server


def _get(qs):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/api/jobs/search",
        "QUERY_STRING": qs,
        "SERVER_NAME": "127.0.0.1",
        "SERVER_PORT": "8686",
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": "http",
        "wsgi.input": io.BytesIO(b""),
        "wsgi.errors": io.StringIO(),
        "wsgi.multithread": False,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
        "REMOTE_ADDR": "127.0.0.1",
        "HTTP_HOST": "127.0.0.1:8686",
    }
    result = {}
    response = server.app(environ, lambda status, headers, exc=None: result.update(status=int(status.split()[0])))
    try:
        payload = json.loads(b"".join(v.encode() if isinstance(v, str) else v for v in response))
    finally:
        if hasattr(response, "close"):
            response.close()
    return result["status"], payload


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for name, value in {
        "BASE_DIR": tmp_path,
        "DATA_DIR": tmp_path / "data",
        "RESUME_DIR": tmp_path / "data/resumes",
        "CONFIG_PATH": tmp_path / "config.yaml",
    }.items():
        monkeypatch.setattr(server, name, value)
    db_module.get_db(tmp_path / "data/bosshunter.db").close()


def test_thousands_of_city_filters_return_400_not_500(runtime):
    qs = "&".join(f"city=City{i}" for i in range(2000))
    status, payload = _get(qs)
    assert status == 400
    assert "city" in payload["error"]


def test_duplicate_filter_values_are_deduplicated(runtime):
    # 500 copies of one value collapse to a single filter instead of
    # building 500 placeholders / OR clauses.
    qs = "&".join("city=Beijing" for _ in range(500))
    status, payload = _get(qs)
    assert status == 200
    assert payload["total"] == 0


def test_overlong_filter_value_and_keyword_return_400(runtime):
    assert _get("status=" + "x" * 101)[0] == 400
    assert _get("q=" + "x" * 201)[0] == 400


def test_normal_multi_value_search_still_works(runtime):
    status, payload = _get("city=Beijing&city=Shanghai&status=pending&status=ready")
    assert status == 200
    assert payload["total"] == 0
