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


def test_workbench_batch_routes_reject_more_than_max_job_ids(tmp_path):
    server.set_base_dir(tmp_path)
    job_ids = [f"job-{index}" for index in range(1001)]
    for path, payload in (
        ("/api/workbench/deliver", {"job_ids": job_ids, "direct_send": True}),
        ("/api/workbench/reject", {"job_ids": job_ids}),
        ("/api/workbench/greetings", {"job_ids": job_ids}),
    ):
        status, body = _request(path, "POST", payload)
        assert status.startswith("400"), body
        assert "一次最多处理 1000 个岗位" in json.loads(body)["error"]
