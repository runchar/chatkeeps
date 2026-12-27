import http.client
import io
import json
import threading
from contextlib import contextmanager

import pytest

from chatkeeps import library
from chatkeeps.common import KeepsError, encode
from chatkeeps.webapp import Body, ReviewServer


@contextmanager
def serving(vault, **opts):
    with ReviewServer(vault, **opts) as srv:
        thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield srv
        finally:
            srv.shutdown()
            thread.join(timeout=4)
            assert not thread.is_alive()


def request(server, action=None, *, path="/api", headers=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        if action is None and body is None:
            connection.request("GET", path, headers=headers or {})
        else:
            extra = {
                "Authorization": "Bearer " + server.token,
                "Origin": server.origin,
                "Content-Type": "application/json",
            }
            connection.request(
                "POST",
                path,
                body=encode(action) if body is None else body,
                headers=extra | (headers or {}),
            )
        response = connection.getresponse()
        return response.status, response.read(), dict(response.getheaders())
    finally:
        connection.close()


def test_local_security_policy(vault):
    with serving(vault, lang="zh") as srv:
        assert srv.server_address[0] == "127.0.0.1"
        for path in ("/", "/app.js", "/style.css", "/mark.svg"):
            status, blob, headers = request(srv, path=path)
            assert status == 200 and blob
            assert srv.token.encode() not in blob
            assert "no-store" in headers["Cache-Control"]
            assert "connect-src 'self'" in headers["Content-Security-Policy"]
            assert headers["Referrer-Policy"] == "no-referrer"
            assert "Access-Control-Allow-Origin" not in headers
        assert request(srv, path="/HEAD.ck")[0] == 404
        assert request(srv, path="/", headers={"Host": "untrusted.invalid"})[0] == 404
        for header in [
            {"Authorization": ""},
            {"Host": "untrusted.invalid"},
            {"Origin": "https://untrusted.invalid"},
            {"Origin": "null"},
        ]:
            assert request(srv, {"op": "state"}, headers=header)[0] == 403
        status, data, _ = request(srv, {"op": "state"})
        assert status == 200 and json.loads(data)["lang"] == "zh"
        assert request(srv, {"op": "export"})[0] == 400
        assert request(srv, body=b" " * 16385)[0] == 413
        assert request(srv, {"op": "lock"})[0] == 200
        assert srv.closed.wait(timeout=1)


def test_upload_and_review_are_owner_only(vault):
    data = encode(
        {"id": "fixture", "messages": [{"role": "user", "text": "I prefer field notebooks."}]}
    )
    upload = {"Content-Type": "application/octet-stream", "X-Filename": "field.json"}
    with serving(vault, demo=True) as srv:
        assert request(srv, path="/import", body=data, headers=upload)[0] == 400
        assert request(srv, {"op": "scan"})[0] == 400
    assert library.stats(vault)["originals"] == 0
    with serving(vault) as srv:
        assert (
            request(
                srv, path="/import", body=data, headers=upload | {"X-Filename": "..%2Ffile.json"}
            )[0]
            == 400
        )
        code, body, _ = request(srv, path="/import", body=data, headers=upload)
        assert code == 200 and json.loads(body)["candidates"] == 1
        _, items, _ = request(srv, {"op": "cards"})
        (row,) = json.loads(items)["items"]
        args = {"op": "decide", "action": "approve", "id": row["id"]}
        assert request(srv, args)[0] == 400
        args["version"] = row["version"]
        status, result, _ = request(srv, args)
        assert status == 200 and not json.loads(result)["audiences"]
        assert request(srv, args)[0] == 400
        _, proof, _ = request(srv, {"op": "evidence", "id": row["id"]})
        assert json.loads(proof)[0]["text"] == "I prefer field notebooks."
        _, threads, _ = request(srv, {"op": "threads", "q": "notebook"})
        (thread,) = json.loads(threads)
        assert json.loads(request(srv, {"op": "thread", "id": thread["id"]})[1])["total"] == 1
        assert json.loads(request(srv, {"op": "verify"})[1])["verified_blocks"] == 2
        broken = b'{"id":"private-sentinel",'
        code, body, _ = request(srv, path="/import", body=broken, headers=upload)
        assert code == 400 and b"private-sentinel" not in body


def test_idle_expiry(vault):
    with serving(vault, idle_seconds=0.12) as srv:
        assert srv.closed.wait(timeout=3)


def test_length_limited_body():
    stream = Body(io.BytesIO(b"abcde"), 3)
    assert stream.read(10) == b"abc" and stream.read(1) == b""
    partial = Body(io.BytesIO(b"xy"), 4)
    assert partial.read(4) == b"xy"
    with pytest.raises(KeepsError, match="early"):
        partial.read(2)
