"""Ephemeral owner interface. Loopback-only, capability authenticated, no cloud session."""

from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files

from . import library, relay, sharing, sync, web_reader
from .common import KeepsError, encode, uid
from .vault import MAX_SOURCE, Vault

STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
}
SECURITY = {
    "Cache-Control": "no-store, private",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; "
        "img-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'none'; object-src 'none'"
    ),
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class Body:
    """Cap reads at the declared request length without buffering an export in RAM."""

    def __init__(self, stream, length):
        self.stream = stream
        self.left = length

    def read(self, size):
        if self.left <= 0:
            return b""
        block = self.stream.read(min(self.left, size))
        if not block:
            raise KeepsError("Upload ended early.")
        self.left -= len(block)
        return block


def operate(v: Vault, args: dict, *, demo: bool):
    op = args["op"]
    if op == "state":
        queue = sharing.collect(v)
        with v.session():
            return {
                **library.stats(v),
                "demo": demo,
                "windows": os.name == "nt",
                "portable": bool(getattr(sys, "frozen", False)),
                "inbox": queue,
                "relay": v.state["relay"]["label"]
                if relay.describe(v)["enabled"] and not demo
                else "",
                "paired": bool(v.state.get("relay")) and not demo,
                "web_recipient": relay.describe(v).get("web_recipient", "") if not demo else "",
                "schedule": sync.window(v.root),
                "sources": [
                    {"id": r["id"], "provider": r["provider"], "indexed": r["indexed"]}
                    for r in sync.listing(v)
                ],
            }
    if op in ("pair", "relay-info", "pause", "resume"):
        if demo:
            raise KeepsError("Open a personal archive to connect a remote inbox.")
        with v.session(write=op != "relay-info"):
            if op == "pair":
                from .plugin import package

                url = args["url"]
                if relay.endpoint(url).scheme != "https":
                    raise KeepsError("A web assistant needs a public HTTPS endpoint.")
                directory = v.root.parent / ("ChatKeeps-Setup-" + uid()[:10])
                relay.prepare(v, url, "ChatGPT", directory)
                package(url, directory / "ChatKeeps.zip", chatgpt_oauth=True)
            elif op in ("pause", "resume"):
                relay.pause(v, op == "pause")
            settings = relay.active(v)
            return {**relay.describe(v), "folder": settings.get("setup_dir", "")}
    if op == "collect":
        with v.session():
            if demo or not relay.describe(v)["enabled"]:
                raise KeepsError("Connect a remote inbox first.")
        return relay.collect(v)
    if op == "scan":
        if demo:
            raise KeepsError("This demo uses only its fictional files.")
        return sync.scan(v)
    if op == "decide":
        if type(args.get("version")) is not int:
            raise KeepsError("Refresh the current memory.")
        return web_reader.decide(
            v,
            args["id"],
            args["action"],
            version=args["version"],
            text=args.get("text"),
            project=args.get("project"),
            kind=args.get("kind"),
            audiences=args.get("audiences"),
        )
    if op == "remember":
        item = library.fields(args["text"], args["kind"], args.get("project", ""))
        with v.session(write=True):
            index = library.draft_index(v)
            added = library.enqueue(v, index, item, {"provider": "Owner"})
            key = index[library.identity(item["text"], item["project"])]["id"]
            return {"id": key, "added": added}
    with v.session():
        if op == "cards":
            rows = library.cards(v, args.get("status", "pending"))
            q = args.get("q", "").strip().casefold()[:180]
            if q:
                rows = [r for r in rows if q in (r["text"] + " " + r["project"]).casefold()]
            offset = max(int(args.get("offset", 0)), 0)
            return {"total": len(rows), "items": rows[offset : offset + 100]}
        if op == "evidence":
            item = library.lookup(v.state["memories"], args["id"])
            refs = library.evidence(v, item)
            for ref in refs:
                if "text" in ref and len(ref["text"]) > 5000:
                    ref["text"] = ref["text"][:5000] + "…"
            return refs
        if op == "threads":
            return library.search(
                v,
                args.get("q", "")[:160],
                args.get("provider", ""),
                60,
                max(int(args.get("offset", 0)), 0),
            )
        if op == "thread":
            item = library.lookup(v.state["threads"], args["id"])
            messages = v.read_json(item["blob"])
            start = max(0, int(args.get("offset", 0)))
            return {
                "id": item["id"],
                "title": item["title"],
                "provider": item["provider"],
                "total": len(messages),
                "messages": messages[start : start + 40],
            }
        if op == "verify":
            return v.verify()
    raise KeepsError("Unknown action.")


class ReviewServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = False
    block_on_close = True
    request_queue_size = 12

    def __init__(self, v: Vault, *, demo=False, idle_seconds=900, lang=None):
        self.vault = v
        self.demo = demo
        self.idle_seconds = idle_seconds
        self.lang = lang
        self.token = secrets.token_urlsafe(36)
        self.closed = threading.Event()
        self.active = 0
        self.guard = threading.Lock()
        super().__init__(("127.0.0.1", 0), ReviewHandler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.url = self.origin + "/#" + self.token
        self.used = time.monotonic()

    def handle_error(self, request, client_address):
        # Never send tracebacks, request headers, or uploaded source text to stderr.
        return

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(45)
        return sock, address

    def end(self):
        self.closed.set()
        threading.Thread(target=self.shutdown, daemon=True).start()

    def service_actions(self):
        if (
            not self.closed.is_set()
            and not self.active
            and time.monotonic() - self.used > self.idle_seconds
        ):
            self.end()


class ReviewHandler(BaseHTTPRequestHandler):
    server: ReviewServer

    def log_message(self, *args):
        pass

    def reply(self, status: int, data: bytes, mime="application/json; charset=utf-8"):
        self.send_response_only(status)
        for k, value in SECURITY.items():
            self.send_header(k, value)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        return self.headers.get_all("Host") == [self.server.host]

    def do_GET(self):
        asset = STATIC.get(self.path)
        if not asset or not self.valid_host():
            return self.reply(404, b"{}")
        filename, mime = asset
        body = files("chatkeeps").joinpath("web", filename).read_bytes()
        self.reply(200, body, mime)

    def do_POST(self):
        srv = self.server
        token = self.headers.get("Authorization", "")
        if (
            not self.valid_host()
            or srv.closed.is_set()
            or self.path not in ("/api", "/import")
            or self.headers.get_all("Origin") != [srv.origin]
            or not secrets.compare_digest(token.encode(), b"Bearer " + srv.token.encode())
        ):
            return self.reply(403, b'{"error":"Local session locked."}')
        with srv.guard:
            if not srv.active and time.monotonic() - srv.used > srv.idle_seconds:
                srv.end()
                return self.reply(403, b'{"error":"Local session expired."}')
            srv.active += 1
            srv.used = time.monotonic()
        try:
            self.request_action()
        except KeepsError as exc:
            self.reply(400, encode({"error": str(exc)}))
        except (OSError, EOFError, KeyError, AttributeError, ValueError, TypeError, RecursionError):
            self.reply(400, b'{"error":"Cannot complete that action. Check the input or refresh."}')
        except Exception:
            self.reply(500, b'{"error":"Local operation failed. Check the source or free space."}')
        finally:
            with srv.guard:
                srv.used = time.monotonic()
                srv.active -= 1

    def request_action(self):
        srv = self.server
        if (
            self.headers.get("Transfer-Encoding")
            or len(self.headers.get_all("Content-Length", [])) != 1
        ):
            raise KeepsError("Declare the exact request size.")
        length = int(self.headers["Content-Length"])
        if length <= 0 or length > (MAX_SOURCE if self.path == "/import" else 16384):
            return self.reply(413, b'{"error":"Unsupported request size."}')
        if self.path == "/import":
            if srv.demo:
                raise KeepsError("Use a real vault to import personal files.")
            if self.headers.get_content_type() != "application/octet-stream":
                raise KeepsError("Expected a file.")
            filename = urllib.parse.unquote(self.headers["X-Filename"])
            with srv.vault.session(write=True):
                result = library.ingest(
                    srv.vault,
                    Body(self.rfile, length),
                    filename,
                    provider=self.headers.get("X-Provider", "auto"),
                    account=self.headers.get("X-Account", "default"),
                    child=self.headers.get("X-Child") == "1",
                    extract_memories=self.headers.get("X-Extract") != "0",
                )
        else:
            if self.headers.get_content_type() != "application/json":
                raise KeepsError("Expected a JSON action.")
            args = json.loads(self.rfile.read(length))
            if args.get("op") == "lock":
                self.reply(200, b"{}")
                srv.end()
                return
            result = operate(srv.vault, args, demo=srv.demo)
            if args.get("op") == "state":
                result.update(idle=srv.idle_seconds, lang=srv.lang)
        self.reply(200, encode(result))


def serve(v: Vault, args, demo=False):
    with ReviewServer(v, demo=demo, idle_seconds=args.idle_minutes * 60, lang=args.lang) as srv:
        print("ChatKeeps · local session · Ctrl+C to lock", flush=True)
        if args.no_open or not webbrowser.open(srv.url):
            print("Open privately on this computer (the fragment grants access):", flush=True)
            print(srv.url, flush=True)
        try:
            srv.serve_forever(poll_interval=1.0)
        except KeyboardInterrupt:
            pass
        finally:
            srv.closed.set()
