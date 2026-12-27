"""Exercise a local HTTPS consent form in Chrome, using only fictional data."""

import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import uvicorn

from chatkeeps import oauth, relay, relay_server
from chatkeeps.common import encode
from chatkeeps.vault import b64


def run():
    doc = {
        "client_id": oauth.CLIENT,
        "client_name": "ChatGPT",
        "redirect_uris": [oauth.CALLBACK],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    }
    with (
        tempfile.TemporaryDirectory() as directory,
        socket.socket() as sock,
        patch.object(oauth, "client_document", AsyncMock(return_value=doc)),
    ):
        root = Path(directory)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        url = f"https://127.0.0.1:{port}/chatkeeps/mcp"
        owner, config, submit = relay.pair(url, "ChatGPT")
        (root / "receiver.json").write_bytes(encode(config))
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                str(root / "private.key"),
                "-out",
                str(root / "cert.crt"),
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )
        app = relay_server.application(root / "receiver.json", root / "queue", chatgpt_oauth=True)
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=port,
                ssl_certfile=str(root / "cert.crt"),
                ssl_keyfile=str(root / "private.key"),
                log_level="critical",
                ws="none",
                proxy_headers=False,
                access_log=False,
            )
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(150):
                if server.started or not thread.is_alive():
                    break
                time.sleep(0.03)
            assert server.started
            subprocess.run(
                ["node", str(Path(__file__).with_suffix(".cjs"))],
                input=encode(dict(base=url, submit=submit)),
                timeout=45,
                check=True,
            )
            (packet,) = (root / "queue").rglob("*.pending")
            item = relay.open_packet(owner, packet.stem, b64(packet.read_bytes()))
            assert item["text"] == "偏好折线图用三种颜色。"
            print("PASS Chrome consent, local callback, PKCE, MCP and decryption")
        finally:
            server.should_exit = True
            thread.join(timeout=6)
            assert not thread.is_alive()


if __name__ == "__main__":
    run()
