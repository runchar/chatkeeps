import asyncio
import os
import shutil
import socket
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from chatkeeps import activation, relay
from chatkeeps.common import KeepsError, encode


def test_active_requests_defer_idle_exit():
    async def run():
        async def hold(scope, receive, send):
            await asyncio.sleep(0.055)
            assert not idle.server.should_exit

        idle = activation.IdleExit(hold, 0.03)
        idle.server = SimpleNamespace(should_exit=False)
        idle.arm()
        await asyncio.gather(idle({"type": "http"}, None, None), idle({"type": "http"}, None, None))
        assert idle.active == 0 and not idle.server.should_exit
        await asyncio.sleep(0.055)
        assert idle.server.should_exit

    asyncio.run(run())


def test_reject_missing_activation(monkeypatch):
    monkeypatch.delenv("LISTEN_PID", raising=False)
    with pytest.raises(KeepsError):
        activation.listener(8787)


@pytest.mark.skipif(not shutil.which("systemd-socket-activate"), reason="Linux socket activation")
def test_systemd_socket_activation(tmp_path):
    pytest.importorskip("mcp")
    httpx = pytest.importorskip("httpx")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}/mcp"
    owner, config, _ = relay.pair(url, "test")
    path = tmp_path / "receiver.json"
    path.write_bytes(encode(config))
    command = [
        "systemd-socket-activate",
        "-l",
        f"127.0.0.1:{port}",
        sys.executable,
        "-I",
        "-m",
        "chatkeeps",
        "relay",
        "serve",
        "--config",
        str(path),
        "--state",
        str(tmp_path / "queue"),
        "--port",
        str(port),
        "--socket-activated",
    ]
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={"PATH": os.defpath}
    ) as process:
        try:
            for _ in range(100):
                if process.poll() is not None:
                    pytest.fail(process.stderr.read().decode()[-500:])
                try:
                    with httpx.Client(timeout=10, trust_env=False) as client:
                        assert client.post(url, json={}).status_code == 401
                    break
                except httpx.ConnectError:
                    time.sleep(0.05)
            assert relay.exchange(owner, "pending")["items"] == {}
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
