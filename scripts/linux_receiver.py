"""Exercise the released Linux ZIP behind the shipped Nginx routes, entirely on loopback."""

from __future__ import annotations

import os
import socket
import ssl
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

from chatkeeps import relay
from chatkeeps.common import encode

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "docs/deploy"


def port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def run(command, cwd):
    with subprocess.Popen(
        command, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
    ) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            elif process.returncode:
                raise RuntimeError(process.stderr.read().decode("utf-8", "replace")[-700:])


def configure(root, executable, internal, public):
    service = "chatkeeps-relay.service"
    (root / service).write_text(
        (DEPLOY / service).read_text().replace("/opt/chatkeeps/bin/chatkeeps", str(executable))
    )
    (root / "chatkeeps-relay.socket").write_bytes((DEPLOY / "chatkeeps-relay.socket").read_bytes())
    subprocess.run(
        ["systemd-analyze", "verify", "--man=no", root / service, root / "chatkeeps-relay.socket"],
        check=True,
        timeout=20,
    )
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            root / "private.key",
            "-out",
            root / "cert.crt",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    limit = (DEPLOY / "chatkeeps-limit.conf").read_text()
    locations = (
        (DEPLOY / "chatkeeps-locations.conf")
        .read_text()
        .replace("/etc/nginx/snippets/", str(root) + "/")
    )
    proxy = (
        (DEPLOY / "chatkeeps-proxy.conf")
        .read_text()
        .replace("127.0.0.1:8787", f"127.0.0.1:{internal}")
    )
    (root / "chatkeeps-proxy.conf").write_text(proxy)
    conf = f"""worker_processes 1;
pid {root}/nginx.pid;
error_log stderr crit;
events {{ worker_connections 128; }}
http {{
    access_log off;
    client_body_temp_path {root}/body;
    proxy_temp_path {root}/proxy;
    fastcgi_temp_path {root}/fastcgi;
    uwsgi_temp_path {root}/uwsgi;
    scgi_temp_path {root}/scgi;
    {limit}
    server {{
        listen 127.0.0.1:{public} ssl;
        server_name 127.0.0.1;
        ssl_certificate {root}/cert.crt;
        ssl_certificate_key {root}/private.key;
        {locations}
        location / {{ return 404; }}
    }}
}}
"""
    (root / "nginx.conf").write_text(conf)
    command = ["nginx", "-p", str(root), "-c", str(root / "nginx.conf"), "-g", "daemon off;"]
    subprocess.run([*command, "-t"], check=True, timeout=10)
    return command


def exercise(client, origin, url, who, key):
    for _ in range(100):
        try:
            response = client.post(url, json={})
            break
        except httpx.ConnectError:
            time.sleep(0.05)
    else:
        raise RuntimeError("Local TLS proxy did not start.")
    prm = origin + "/.well-known/oauth-protected-resource/chatkeeps/mcp"
    assert response.status_code == 401 and prm in response.headers["WWW-Authenticate"]
    meta = client.get(prm).json()
    assert meta["resource"] == url
    assert (
        client.get(origin + "/.well-known/oauth-authorization-server/chatkeeps/mcp/auth").json()[
            "issuer"
        ]
        == meta["authorization_servers"][0]
    )
    assert client.get(origin + "/").status_code == 404
    headers = {
        "Authorization": "Bearer " + key,
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-11-25",
    }

    def rpc(method, params):
        response = client.post(
            url,
            headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        assert response.status_code == 200, response.status_code
        return response.json()["result"]

    rpc(
        "initialize",
        {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "qa", "version": "1"},
        },
    )
    assert [t["name"] for t in rpc("tools/list", {})["tools"]] == ["propose_memory"]
    sent = rpc(
        "tools/call", {"name": "propose_memory", "arguments": {"text": "Use blue plot labels."}}
    )
    assert sent["structuredContent"]["queued"]
    assert client.post(url + "/inbox", headers=headers, json={}).status_code == 401
    owner = {"Authorization": "Bearer " + who["collect_token"]}
    response = client.post(
        url + "/inbox", headers=owner, json={"receiver": who["id"], "operation": "pending"}
    )
    ((packet, ciphertext),) = response.json()["items"].items()
    assert relay.open_packet(who, packet, ciphertext)["text"] == "Use blue plot labels."
    response = client.post(
        url + "/inbox",
        headers=owner,
        json={"receiver": who["id"], "operation": "ack", "ids": [packet]},
    )
    assert response.json()["ok"]


def main():
    (archive,) = (ROOT / "dist").glob("ChatKeeps-*-linux-x64.zip")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(["unzip", "-q", archive, "-d", root], check=True, timeout=45)
        executable = root / archive.stem / "chatkeeps"
        internal = port()
        public = port()
        while internal == public:
            public = port()
        origin = f"https://127.0.0.1:{public}"
        url = origin + "/chatkeeps/mcp"
        who, config, key = relay.pair(url, "ChatGPT")
        (root / "receiver.json").write_bytes(encode(config))
        proxy = configure(root, executable, internal, public)
        command = [
            "systemd-socket-activate",
            "-l",
            f"127.0.0.1:{internal}",
            executable,
            "relay",
            "serve",
            "--port",
            str(internal),
            "--config",
            root / "receiver.json",
            "--state",
            root / "state",
            "--chatgpt-oauth",
            "--socket-activated",
        ]
        tls = ssl.create_default_context(cafile=str(root / "cert.crt"))
        with (
            run(command, root) as worker,
            run(proxy, root),
            httpx.Client(verify=tls, trust_env=False, timeout=25) as client,
        ):
            time.sleep(0.15)
            exercise(client, origin, url, who, key)
            assert not list((root / "state").rglob("*.pending"))
            usage = Path(f"/proc/{worker.pid}/status").read_text()
            peak = next(line for line in usage.splitlines() if line.startswith("VmHWM"))
            print(
                "PASS",
                os.confstr("CS_GNU_LIBC_VERSION"),
                "unpacked Linux ZIP, socket activation, HTTPS, OAuth discovery, submission and acknowledgment.",
                peak,
            )


if __name__ == "__main__":
    main()
