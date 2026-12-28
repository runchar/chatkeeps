"""Opt-in single-owner OAuth for ChatGPT. The MCP SDK handles PKCE and token exchange."""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizeError,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .common import KeepsError, atomic, checked_bytes, digest, encode
from .web_reader import SCOPE as READ

CLIENT = "https://chatgpt.com/oauth/client.json"
CALLBACK = "https://chatgpt.com/connector_platform_oauth_redirect"
SCOPE = "chatkeeps.propose"
SCOPES = [SCOPE, "offline_access"]
COOKIE = "__Host-chatkeeps"
LIFETIME = 3600
MONTH = 30 * 86400
MAX_GRANTS = 16
MAX_FLOWS = 64
SECURITY = {
    "Content-Security-Policy": (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
        "form-action 'self' https://chatgpt.com; style-src 'unsafe-inline'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}


def token():
    return secrets.token_urlsafe(36)


def fingerprint(value: str):
    return digest(value.encode())


def invalid(tag="invalid_request", status=400):
    return JSONResponse({"error": tag}, status_code=status, headers=SECURITY)


async def client_document():
    # The URL is a constant. User-controlled client IDs never become fetch targets.
    async with (
        httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=8) as http,
        http.stream("GET", CLIENT, headers={"Accept": "application/json"}) as response,
    ):
        if (
            response.status_code != 200
            or response.headers.get("content-type", "").split(";")[0] != "application/json"
        ):
            raise ValueError
        data = bytearray()
        async for part in response.aiter_bytes():
            if len(data) + len(part) > 16384:
                raise ValueError
            data.extend(part)
        return json.loads(data)


def validate_document(doc):
    if not isinstance(doc, dict) or doc.get("client_id") != CLIENT or not doc.get("client_name"):
        raise ValueError
    required = {
        "redirect_uris": [CALLBACK],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    }
    for key, values in required.items():
        if not isinstance(doc.get(key), list) or not all(v in doc[key] for v in values):
            raise ValueError
    methods = doc.get(
        "token_endpoint_auth_methods_supported", [doc.get("token_endpoint_auth_method")]
    )
    if not isinstance(methods, list) or "none" not in methods:
        raise ValueError
    # Keep only the registered callback and the public-client PKCE method.
    return OAuthClientInformationFull(
        client_id=CLIENT,
        client_name="ChatGPT",
        scope=" ".join(SCOPES),
        token_endpoint_auth_method="none",
        **required,
    )


class ChatGPT:
    """One loopback worker, one pinned client, one resource, explicit per-tool authorization."""

    def __init__(self, cfg: dict, directory: Path, reader=None):
        self.reader = reader
        self.supported = [SCOPE, READ, "offline_access"] if reader else SCOPES
        self.resource = cfg["url"]
        url = urlsplit(self.resource)
        if url.scheme != "https":
            raise KeepsError("ChatGPT OAuth needs a public HTTPS endpoint.")
        self.origin = "https://" + url.netloc
        self.issuer = self.resource + "/auth"
        self.base = url.path + "/auth"
        self.prm = "/.well-known/oauth-protected-resource" + url.path
        self.asm = "/.well-known/oauth-authorization-server" + self.base
        self.challenge = f'Bearer resource_metadata="{self.origin}{self.prm}", scope="{SCOPE}"'
        if reader:
            self.challenge = (
                f'Bearer resource_metadata="{self.origin}{self.prm}", scope="{SCOPE} {READ}"'
            )
        self.submit_hash = cfg["submit_hash"]
        self.grant_file = directory / ".grants"
        self.generation = fingerprint(self.submit_hash + self.resource)
        self.client = None
        self.client_lock = asyncio.Lock()
        self.next_check = 0.0
        self.flows = {}
        self.codes = {}
        self.grants = self.load_grants()
        self.authenticator = ClientAuthenticator(self)
        self.paths = {
            self.prm: "GET",
            self.asm: "GET",
            self.base + "/.well-known/oauth-authorization-server": "GET",
            self.base + "/authorize": "GET",
            self.base + "/consent": "POST",
            self.base + "/pair": "POST",
            self.base + "/token": "POST",
            self.base + "/revoke": "POST",
        }

    def load_grants(self):
        if not self.grant_file.exists():
            return []
        try:
            data = json.loads(checked_bytes(self.grant_file, 16384))
            if data["generation"] != self.generation:
                return []
            rows = data["grants"]
            if not isinstance(rows, list) or len(rows) > MAX_GRANTS:
                raise ValueError
            for row in rows:
                if (
                    any(not re.fullmatch("[0-9a-f]{64}", row[k]) for k in ("access", "refresh"))
                    or any(type(row[k]) is not int for k in ("expires", "until"))
                    or not isinstance(row["scopes"], list)
                    or not {SCOPE, READ}.intersection(row["scopes"])
                    or not set(row["scopes"]).issubset([*SCOPES, READ])
                ):
                    raise ValueError
            return [
                row
                for row in rows
                if READ not in row["scopes"]
                or (self.reader and row.get("reader") == self.reader.consent_hash)
            ]
        except (TypeError, KeyError, ValueError, OSError) as exc:
            raise KeepsError("Check the receiver's OAuth grants file.") from exc

    def save(self, rows):
        atomic(self.grant_file, encode({"generation": self.generation, "grants": rows}))
        self.grants = rows

    async def get_client(self, client_id):
        if client_id != CLIENT:
            return None
        async with self.client_lock:
            if time.monotonic() >= self.next_check:
                self.next_check = time.monotonic() + 60
                self.client = None
                try:
                    self.client = validate_document(await client_document())
                    self.client.scope = " ".join(self.supported)
                except (OSError, ValueError, TypeError, RecursionError, httpx.HTTPError):
                    return None
                self.next_check = time.monotonic() + 86400
        return self.client

    async def authorize(self, client, params):
        if (
            params.resource != self.resource
            or not params.state
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", params.code_challenge)
            or not params.redirect_uri_provided_explicitly
            or str(params.redirect_uri) != CALLBACK
            or len(params.state) > 2048
        ):
            raise AuthorizeError("invalid_request")
        if params.scopes is not None and (
            not set(params.scopes).intersection((SCOPE, READ))
            or not set(params.scopes).issubset(self.supported)
        ):
            raise AuthorizeError("invalid_scope")
        self.flows = {k: v for k, v in self.flows.items() if v[0] > time.time()}
        if len(self.flows) >= MAX_FLOWS:
            raise AuthorizeError("temporarily_unavailable")
        ticket = token()
        # A public rendezvous label identifies this browser flow. It grants no authority.
        tag = "-".join(secrets.token_hex(2).upper() for _ in range(4))
        self.flows[fingerprint(ticket)] = (time.time() + 300, token(), params, tag, False)
        # The handler converts this intermediate redirect into a same-origin form.
        return self.issuer + "/consent?ticket=" + ticket

    async def start(self, request):
        params = request.query_params
        if (
            params.get("client_id") != CLIENT
            or params.get("redirect_uri") != CALLBACK
            or params.get("code_challenge_method") != "S256"
            or len(params) != len(params.multi_items())
        ):
            return invalid()
        response = await AuthorizationHandler(self).handle(request)
        target = response.headers.get("location", "")
        if target.startswith(CALLBACK + "?"):
            response.headers["location"] = construct_redirect_uri(target, iss=self.issuer)
            return response
        prefix = self.issuer + "/consent?ticket="
        if not target.startswith(prefix):
            return invalid()
        ticket = target.removeprefix(prefix)
        _, csrf, selection, tag, _ = self.flows[fingerprint(ticket)]
        # A browser sends Origin: null for a form under no-referrer. Preserve
        # the HTTPS origin for the CSRF check without exposing query parameters.
        response = HTMLResponse(
            consent_form(self.base, csrf, selection.scopes or [SCOPE], tag),
            headers=SECURITY | {"Referrer-Policy": "strict-origin"},
        )
        response.set_cookie(
            COOKIE, ticket, max_age=300, httponly=True, secure=True, samesite="lax", path="/"
        )
        return response

    def pair(self, request, fields):
        # A local owner can authenticate from the trusted device without putting the
        # credential on a clipboard. Do not accept cross-origin browser POSTs here.
        if (
            "origin" in request.headers
            or set(fields) != {"pairing", "scope"}
            or len(request.headers.getlist("authorization")) != 1
        ):
            return invalid("access_denied", 403)
        header = request.headers["authorization"]
        value = re.fullmatch(r"Bearer ([a-zA-Z0-9_-]{48})", header)
        scopes = fields["scope"].split()
        reading = READ in scopes
        if not value or (reading and not self.reader):
            return invalid("access_denied", 403)
        expected = self.reader.consent_hash if reading else self.submit_hash
        if not secrets.compare_digest(fingerprint(value.group(1)), expected):
            return invalid("access_denied", 403)
        match = [
            (ticket, f)
            for ticket, f in self.flows.items()
            if f[3] == fields["pairing"] and f[0] > time.time() and not f[4]
        ]
        if len(match) != 1:
            return invalid("access_denied", 403)
        ticket, entry = match[0]
        approved = entry[2].scopes or [SCOPE]
        if sorted(scopes) != sorted(approved):
            return invalid("access_denied", 403)
        self.flows[ticket] = (*entry[:4], True)
        return JSONResponse({"ready": True, "scope": sorted(approved)}, headers=SECURITY)

    async def consent(self, request, fields):
        if request.headers.getlist("origin") != [self.origin]:
            return invalid("access_denied", 403)
        key = fingerprint(request.cookies.get(COOKIE, ""))
        flow = self.flows.get(key)
        if (
            not flow
            or flow[0] <= time.time()
            or not secrets.compare_digest(flow[1].encode(), fields.get("csrf", "").encode())
        ):
            return invalid("access_denied", 403)
        device = fields.get("choice") == "paired"
        if device and not flow[4]:
            return invalid("access_denied", 403)
        self.flows.pop(key)
        params = flow[2]
        result = {"state": params.state, "iss": self.issuer}
        if device or fields.get("choice") == "allow":
            reading = READ in (params.scopes or [])
            expected = self.reader.consent_hash if reading else self.submit_hash
            if not device and not secrets.compare_digest(
                fingerprint(fields.get("key", "").strip()), expected
            ):
                return HTMLResponse(
                    "<h1>ChatKeeps</h1><p>Check the requested connection key and reconnect from ChatGPT.</p>"
                    "<p>请核对本次授权所需的口令，然后回到 ChatGPT 重新连接。</p>",
                    status_code=403,
                    headers=SECURITY,
                )
            self.codes = {k: v for k, v in self.codes.items() if v.expires_at > time.time()}
            if len(self.codes) >= MAX_FLOWS:
                return invalid("temporarily_unavailable", 503)
            code = AuthorizationCode(
                code=token(),
                client_id=CLIENT,
                expires_at=time.time() + 90,
                code_challenge=params.code_challenge,
                redirect_uri=CALLBACK,
                resource=self.resource,
                scopes=params.scopes or [SCOPE],
                redirect_uri_provided_explicitly=True,
            )
            self.codes[fingerprint(code.code)] = code
            result["code"] = code.code
        else:
            result["error"] = "access_denied"
        response = RedirectResponse(
            construct_redirect_uri(CALLBACK, **result), status_code=303, headers=SECURITY
        )
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        return response

    async def load_authorization_code(self, client, authorization_code):
        return self.codes.get(fingerprint(authorization_code))

    async def exchange_authorization_code(self, client, authorization_code):
        if self.codes.pop(fingerprint(authorization_code.code), None) is not authorization_code:
            raise TokenError("invalid_grant")
        return self.issue(authorization_code.scopes)

    def find(self, value, kind):
        stamp = fingerprint(value)
        return next((row for row in self.grants if secrets.compare_digest(row[kind], stamp)), None)

    def valid(self, value):
        grant = self.find(value, "access")
        return bool(grant and grant["expires"] > time.time())

    async def load_access_token(self, value):
        row = self.find(value, "access")
        if row:
            return AccessToken(
                client_id=CLIENT,
                token=value,
                scopes=row["scopes"],
                expires_at=row["expires"],
                resource=self.resource,
            )
        return None

    async def load_refresh_token(self, client, refresh_token):
        row = self.find(refresh_token, "refresh")
        if row and row["until"] > time.time():
            return RefreshToken(
                client_id=CLIENT,
                token=refresh_token,
                scopes=row["scopes"],
                expires_at=row["until"],
                resource=self.resource,
            )
        return None

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        row = self.find(refresh_token.token, "refresh")
        if not row or row["until"] <= time.time():
            raise TokenError("invalid_grant")
        return self.issue(scopes, row)

    def issue(self, scopes, previous=None):
        if (
            not set(scopes).intersection((SCOPE, READ))
            or not set(scopes).issubset(self.supported)
            or (previous and not set(scopes).issubset(previous["scopes"]))
        ):
            raise TokenError("invalid_scope")
        now = int(time.time())
        access = token()
        refresh = token() if "offline_access" in scopes else None
        row = {
            "access": fingerprint(access),
            "refresh": fingerprint(refresh or token()),
            "expires": now + LIFETIME,
            "until": now + (MONTH if refresh else LIFETIME),
            "scopes": scopes,
        }
        if READ in scopes:
            row["reader"] = self.reader.consent_hash
        rows = [r for r in self.grants if r is not previous and r["until"] > now]
        self.save((rows + [row])[-MAX_GRANTS:])
        return OAuthToken(
            access_token=access, expires_in=LIFETIME, scope=" ".join(scopes), refresh_token=refresh
        )

    async def revoke_token(self, grant):
        row = self.find(grant.token, "access") or self.find(grant.token, "refresh")
        if row:
            self.save([r for r in self.grants if r is not row])

    def metadata(self):
        return {
            "issuer": self.issuer,
            "authorization_endpoint": self.issuer + "/authorize",
            "token_endpoint": self.issuer + "/token",
            "revocation_endpoint": self.issuer + "/revoke",
            "authorization_response_iss_parameter_supported": True,
            "client_id_metadata_document_supported": True,
            "token_endpoint_auth_methods_supported": ["none"],
            "revocation_endpoint_auth_methods_supported": ["none"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "response_types_supported": ["code"],
            "code_challenge_methods_supported": ["S256"],
            "scopes_supported": self.supported,
        }

    async def handle(self, request: Request):
        path = request.scope["path"]
        if request.method != self.paths[path] or len(request.scope["query_string"]) > 8192:
            return invalid()
        if path == self.prm:
            return JSONResponse(
                {
                    "resource": self.resource,
                    "resource_name": "ChatKeeps",
                    "authorization_servers": [self.issuer],
                    "bearer_methods_supported": ["header"],
                    "scopes_supported": self.supported,
                }
            )
        if path.endswith("/authorize"):
            return await self.start(request)
        if request.method == "GET":
            return JSONResponse(self.metadata())
        if (
            request.scope["query_string"]
            or request.headers.get("content-type", "").split(";")[0]
            != "application/x-www-form-urlencoded"
            or not re.fullmatch("[0-9]{1,4}", request.headers.get("content-length", ""))
            or int(request.headers["content-length"]) > 8192
        ):
            return invalid()
        fields = await request.form()
        if len(fields.multi_items()) != len(fields):
            return invalid()
        if path.endswith("/pair"):
            return self.pair(request, fields)
        if path.endswith("/consent"):
            return await self.consent(request, fields)
        if fields.get("client_id") != CLIENT:
            return invalid("invalid_client")
        if path.endswith("/revoke"):
            # This pinned public client has no client_secret. RFC 7009 gives
            # the same response for revoked, expired and unknown tokens.
            value = fields.get("token")
            if not value:
                return invalid()
            match = await self.load_access_token(value) or await self.load_refresh_token(
                None, value
            )
            if match:
                await self.revoke_token(match)
            return Response(status_code=200, headers=SECURITY)
        if fields.get("resource") != self.resource:
            return invalid("invalid_target")
        if fields.get("grant_type") == "authorization_code" and (
            fields.get("redirect_uri") != CALLBACK
            or not re.fullmatch(r"[a-zA-Z0-9._~-]{43,128}", fields.get("code_verifier", ""))
        ):
            return invalid("invalid_grant")
        return await TokenHandler(self, self.authenticator).handle(request)


def consent_form(base, csrf, scopes=None, tag=""):
    scopes = scopes or [SCOPE]
    if READ in scopes:
        heading = "读取已批准的摘要" + ("并提交候选" if SCOPE in scopes else "")
        label = "Reading key · 网页读取口令"
        filename = "read.ckkey"
        en = "Read summaries explicitly shared with ChatGPT" + (
            " and submit proposals for review." if SCOPE in scopes else "."
        )
        zh = "只读取你在设备上勾选给 ChatGPT 网页版的记忆。对话原文和审批权限留在你的设备。"
    else:
        heading = "提交候选"
        label = "Submission key · 提交密钥"
        filename = "submit.ckkey"
        en = "ChatGPT can send short memory proposals for your review. Reading your archive and approving items stay on your device."
        zh = "只授权 ChatGPT 发送简短的记忆候选。原文查看、审批和共享范围由你在本机管理。"
    if "offline_access" in scopes:
        zh += "允许自动续期。"

    # Scope labels are from a fixed allowlist, the pairing tag is random hex.
    permissions = " ".join(s for s in [SCOPE, READ, "offline_access"] if s in scopes)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>ChatKeeps</title>
<style>body{{background:#f6f5ee;color:#193832;font:16px/1.55 system-ui;margin:5vh auto;padding:1rem;max-width:30rem}}
main{{border:1px solid #d7dfd8;background:white;border-radius:18px;padding:clamp(18px,5vw,32px)}}
h1{{font-size:1.48em;line-height:1.25}}b{{color:#15574e}}input,button{{padding:12px;border:1px solid #b6c7bd;border-radius:9px;font:inherit}}
input{{width:100%;box-sizing:border-box;margin:6px 0 18px}}button{{background:#154e45;color:white;cursor:pointer}}
button+button{{background:white;color:#154e45;margin:8px 0}}small{{display:block;color:#50625d}}</style>
<main><b>ChatKeeps</b><h1>Connect ChatGPT<br>授权 ChatGPT {heading}</h1>
<p>{en}</p>
<p lang="zh">{zh}</p>
<form action="{base}/consent" method="post" autocomplete="off">
<input type="hidden" name="csrf" value="{csrf}">
<section style="background:#f1f6f0;border-radius:12px;padding:14px 16px;margin-bottom:16px">
<b>设备配对 · Device pairing</b>
<small>只在本人设备上核对这个编号。五分钟内有效。</small>
<p><code style="font:600 1.14rem monospace;letter-spacing:.04em" id="pairing">{tag}</code></p>
<small>{permissions}</small>
<p>在本机确认编号和权限，再点下方按钮。<br>Verify this code on your device first.</p>
<button name="choice" value="paired" formnovalidate>完成设备授权 · Finish pairing</button>
</section>
<label>{label}<small>备用方式 · {filename}</small>
<input required type="password" pattern="[a-zA-Z0-9_\\-]{{48}}" name="key" autocomplete="off"></label>
<button name="choice" value="allow">Connect · 授权</button>
<button name="choice" value="cancel" formnovalidate>Cancel · 取消</button>
</form></main></html>"""
