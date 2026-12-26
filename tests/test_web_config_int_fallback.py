import io
import json

from bosshunter.web import server


def _request(path, method="GET", json_body=None):
    path_info, _, query = path.partition("?")
    body = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
    environ = {
        "REMOTE_ADDR": "127.0.0.1",
        "REQUEST_METHOD": method,
        "PATH_INFO": path_info,
        "QUERY_STRING": query,
        "SERVER_NAME": "127.0.0.1",
        "SERVER_PORT": "8686",
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": "http",
        "wsgi.input": io.BytesIO(body),
        "wsgi.errors": io.StringIO(),
        "wsgi.multithread": False,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
    }
    if json_body is not None:
        environ["CONTENT_LENGTH"] = str(len(body))
        environ["CONTENT_TYPE"] = "application/json"
    result = {}
    chunks = server.app(environ, lambda s, h, e=None: result.update(status=s))
    payload = b"".join(c if isinstance(c, bytes) else c.encode("utf-8") for c in chunks)
    return result["status"], payload.decode("utf-8")


def test_workbench_falls_back_for_malformed_threshold_and_daily_limit(tmp_path):
    server.set_base_dir(tmp_path)
    (tmp_path / "config.yaml").write_text(
        "scoring:\n  threshold: .inf\nthrottle:\n  daily_limit: many\n",
        encoding="utf-8",
    )
    status, body = _request("/api/workbench")
    assert status.startswith("200"), body
    assert json.loads(body)["send_quota"]["daily_limit"] == 30


def test_config_int_falls_back_for_malformed_values():
    assert server._config_int({"scoring": {"threshold": "71"}}, "scoring", "threshold", 60) == 71
    for value in ("high", float("inf"), float("nan"), None, True, [71]):
        config = {"scoring": {"threshold": value}}
        assert server._config_int(config, "scoring", "threshold", 60) == 60
    assert server._config_int({"scoring": "bad"}, "scoring", "threshold", 60) == 60
    assert server._config_int({}, "scoring", "threshold", 60) == 60
