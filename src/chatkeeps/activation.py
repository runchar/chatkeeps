"""Optional on-demand receiver for small Linux servers using systemd socket activation."""

from __future__ import annotations

import asyncio
import os
import socket

from .common import KeepsError


def listener(port: int) -> socket.socket:
    if (
        os.name != "posix"
        or os.environ.get("LISTEN_FDS") != "1"
        or os.environ.get("LISTEN_PID") != str(os.getpid())
    ):
        raise KeepsError("Start the receiver with its systemd socket unit.")
    try:
        sock = socket.socket(fileno=3)
    except OSError as exc:
        raise KeepsError("The service manager did not supply a listening socket.") from exc
    if (
        sock.family != socket.AF_INET
        or sock.type != socket.SOCK_STREAM
        or sock.getsockname() != ("127.0.0.1", port)
        or not sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
    ):
        sock.close()
        raise KeepsError("Configure one IPv4 loopback listener on the receiver port.")
    sock.set_inheritable(False)
    return sock


class IdleExit:
    """Reset one event-loop timer per HTTP request. Keep an in-flight operation alive."""

    def __init__(self, app, seconds=600):
        self.app = app
        self.seconds = seconds
        self.server = None
        self.timer = None
        self.active = 0

    def disarm(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None

    def stop(self):
        self.server.should_exit = True

    def arm(self):
        self.disarm()
        if not self.active:
            self.timer = asyncio.get_running_loop().call_later(self.seconds, self.stop)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            self.arm()
            try:
                return await self.app(scope, receive, send)
            finally:
                self.disarm()
        self.active += 1
        self.disarm()
        try:
            return await self.app(scope, receive, send)
        finally:
            self.active -= 1
            self.arm()
