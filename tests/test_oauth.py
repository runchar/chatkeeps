"""A local OAuth client, simulated pinned client document, and an in-process HTTPS transport."""

import asyncio
import base64
import hashlib
import json
import re
import secrets
import zipfile
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

import pytest

from chatkeeps import plugin, relay, relay_server
from chatkeeps.common import KeepsError, encode

pytest.importorskip("mcp")
httpx = pytest.importorskip("httpx")
from chatkeeps import oauth  # noqa: E402

HOST = "https://example.org"
MCP = HOST + "/chatkeeps/mcp"
ISSUER = MCP + "/auth"
CLIENT = oauth.CLIENT
DOC = {
    "client_id": CLIENT,
    "client_name": "ChatGPT",
    "redirect_uris": [oauth.CALLBACK],
    "grant_types": ["authorization_code", "refresh_token"],
    "response_types": ["code"],
    "token_endpoint_auth_methods_supported": ["none", "private_key_jwt"],
}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    owner, cfg, key = relay.pair(MCP, "ChatGPT")
    path = tmp_path / "receiver.json"
    path.write_bytes(encode(cfg))
    calls = []

    async def fetch():
        calls.append(1)
        return DOC

    monkeypatch.setattr(oauth, "client_document", fetch)

    @asynccontextmanager
    async def session(enabled=True):
        app = relay_server.application(path, tmp_path / "state", chatgpt_oauth=enabled)
        async with (
            app.app.router.lifespan_context(app.app),
            httpx.AsyncClient(
                base_url=HOST, transport=httpx.ASGITransport(app=app), follow_redirects=False
            ) as client,
        ):
            yield client

    return session, owner, key, calls


def begin():
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    params = {
        "resource": MCP,
        "client_id": CLIENT,
        "response_type": "code",
        "redirect_uri": oauth.CALLBACK,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": secrets.token_urlsafe(20),
        "scope": " ".join(oauth.SCOPES),
    }
    return verifier, params


async def start(client, params):
    reply = await client.get(ISSUER + "/authorize", params=params)
    assert reply.status_code == 200
    assert "HttpOnly" in reply.headers["Set-Cookie"] and "Secure" in reply.headers["Set-Cookie"]
    assert "frame-ancestors 'none'" in reply.headers["Content-Security-Policy"]
    assert reply.headers["Referrer-Policy"] == "strict-origin"
    assert "code_challenge" not in reply.text and "ticket" not in reply.text
    return re.search(r'name="csrf" value="([A-Za-z0-9_-]+)"', reply.text)[1]


async def authorize(client, key, *, offline=True, scopes=None):
    verifier, params = begin()
    if scopes:
        params["scope"] = " ".join(scopes)
    if not offline:
        params["scope"] = oauth.SCOPE
    csrf = await start(client, params)
    decision = {"csrf": csrf, "key": key, "choice": "allow"}
    response = await client.post(ISSUER + "/consent", headers={"Origin": HOST}, data=decision)
    assert response.status_code == 303
    assert response.headers["Location"].startswith(oauth.CALLBACK + "?")
    callback = parse_qs(urlsplit(response.headers["Location"]).query)
    assert callback["state"] == [params["state"]] and callback["iss"] == [ISSUER]
    assert key not in str(response.headers)
    assert (
        await client.post(ISSUER + "/consent", headers={"Origin": HOST}, data=decision)
    ).status_code == 403
    return {
        "resource": MCP,
        "grant_type": "authorization_code",
        "code": callback["code"][0],
        "code_verifier": verifier,
        "client_id": CLIENT,
        "redirect_uri": oauth.CALLBACK,
    }


def bearer(token):
    return {"Authorization": "Bearer " + token}


def test_oauth_discovery_and_transport(setup, tmp_path):
    session, owner, key, calls = setup

    async def run():
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with session() as client:
            denied = await client.post(MCP, json={})
            prm = HOST + "/.well-known/oauth-protected-resource/chatkeeps/mcp"
            assert denied.status_code == 401 and prm in denied.headers["WWW-Authenticate"]
            meta = (await client.get(prm)).json()
            assert meta["resource"] == MCP and meta["authorization_servers"] == [ISSUER]
            meta = (
                await client.get("/.well-known/oauth-authorization-server/chatkeeps/mcp/auth")
            ).json()
            assert meta["issuer"] == ISSUER and meta["code_challenge_methods_supported"] == ["S256"]
            assert meta["client_id_metadata_document_supported"]
            assert meta["authorization_response_iss_parameter_supported"]
            assert not calls
            grant = await authorize(client, key)
            path = meta["token_endpoint"]
            for changed in [
                {"resource": HOST + "/other/mcp"},
                {"redirect_uri": HOST + "/callback"},
                {"code_verifier": secrets.token_urlsafe(48)},
            ]:
                assert (await client.post(path, data=grant | changed)).status_code == 400
            response = await client.post(path, data=grant)
            assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
            assert (await client.post(path, data=grant)).status_code == 400
            data = response.json()
            access = data["access_token"]
            assert data["expires_in"] == oauth.LIFETIME and data["refresh_token"] != access
            client.headers.update(bearer(access))
            assert (await client.post(MCP + "/inbox", json={})).status_code == 401
            async with (
                streamable_http_client(MCP, http_client=client) as (r, w, _),
                ClientSession(r, w) as mcp,
            ):
                await mcp.initialize()
                tools = (await mcp.list_tools()).tools
                assert [t.name for t in tools] == ["propose_memory"]
                assert tools[0].meta["securitySchemes"] == [
                    {"type": "oauth2", "scopes": [oauth.SCOPE]}
                ]
                assert (
                    await mcp.call_tool("propose_memory", {"text": "Use blue labels on charts."})
                ).structuredContent["queued"]
            client.headers.pop("authorization")
            assert calls == [1]
            assert (
                await client.post(
                    MCP + "/inbox",
                    json={"receiver": owner["id"], "operation": "pending"},
                    headers=bearer(owner["collect_token"]),
                )
            ).status_code == 200
            for item in (tmp_path / "state").rglob("*"):
                if item.is_file():
                    raw = item.read_bytes()
                    for secret in (
                        access,
                        key,
                        data["refresh_token"],
                        grant["code"],
                        "Use blue labels",
                    ):
                        assert secret.encode() not in raw
        # Short-lived grants survive an ordinary receiver restart.
        async with session() as client:
            assert (await client.get(MCP, headers=bearer(access))).status_code == 405
            refresh = {
                "resource": MCP,
                "client_id": CLIENT,
                "grant_type": "refresh_token",
                "refresh_token": data["refresh_token"],
            }
            assert (await client.post(path, data=refresh | {"scope": "admin"})).status_code == 400
            result = (await client.post(path, data=refresh)).json()
            assert (
                result["access_token"] != access
                and result["refresh_token"] != refresh["refresh_token"]
            )
            assert (await client.post(path, data=refresh)).status_code == 400
            assert (await client.get(MCP, headers=bearer(access))).status_code == 401
            current = result["access_token"]
            assert (await client.get(MCP, headers=bearer(current))).status_code == 405
            revoked = await client.post(
                ISSUER + "/revoke", data={"client_id": CLIENT, "token": current}
            )
            assert revoked.status_code == 200
            assert (await client.get(MCP, headers=bearer(current))).status_code == 401
            assert (
                await client.post(path, data=refresh | {"refresh_token": result["refresh_token"]})
            ).status_code == 400

    asyncio.run(run())


def test_pinned_client_consent_and_opt_in(setup):
    session, _, key, calls = setup

    async def run():
        _, params = begin()
        async with session(False) as client:
            assert (await client.get(ISSUER + "/authorize", params=params)).status_code == 404
            assert (
                "resource_metadata"
                not in (await client.post(MCP, json={})).headers["WWW-Authenticate"]
            )
        async with session() as client:
            for change in [
                {"client_id": "https://untrusted.invalid/client.json"},
                {"redirect_uri": "https://untrusted.invalid/redirect"},
                {"code_challenge_method": "plain"},
            ]:
                assert (
                    await client.get(ISSUER + "/authorize", params=params | change)
                ).status_code == 400
            assert not calls
            for change in [
                {"resource": "https://untrusted.invalid/mcp"},
                {"code_challenge": "a"},
                {"scope": "chatkeeps.read"},
            ]:
                response = await client.get(ISSUER + "/authorize", params=params | change)
                target = response.headers["Location"]
                assert target.startswith(oauth.CALLBACK + "?") and "error=" in target
                assert parse_qs(urlsplit(target).query)["iss"] == [ISSUER]
            csrf = await start(client, params)
            form = {"csrf": csrf, "choice": "allow", "key": key}
            for origin in ["https://chatgpt.com", "https://untrusted.invalid"]:
                assert (
                    await client.post(ISSUER + "/consent", data=form, headers={"Origin": origin})
                ).status_code == 403
            for change in [{"csrf": "bad"}, {"key": "wrong"}]:
                assert (
                    await client.post(
                        ISSUER + "/consent", data=form | change, headers={"Origin": HOST}
                    )
                ).status_code == 403
            csrf = await start(client, params)
            cancel = await client.post(
                ISSUER + "/consent",
                data={"csrf": csrf, "choice": "cancel"},
                headers={"Origin": HOST},
            )
            assert (
                "error=access_denied" in cancel.headers["Location"]
                and "code=" not in cancel.headers["Location"]
            )
            assert "iss=" in cancel.headers["Location"]
            grant = await authorize(client, key, offline=False)
            assert (
                not (await client.post(ISSUER + "/token", data=grant)).json().get("refresh_token")
            )

    asyncio.run(run())


def test_rotation_ends_oauth_sessions(setup, tmp_path):
    session, owner, key, _ = setup

    async def run():
        async with session() as client:
            grant = await authorize(client, key)
            result = (await client.post(ISSUER + "/token", data=grant)).json()
        _, cfg, new_key = relay.credentials(owner)
        (tmp_path / "receiver.json").write_bytes(encode(cfg))
        async with session() as client:
            for value in (result["access_token"], key):
                assert (await client.get(MCP, headers=bearer(value))).status_code == 401
            assert (await client.get(MCP, headers=bearer(new_key))).status_code == 405

    asyncio.run(run())


@pytest.mark.parametrize(
    "change",
    [
        {"client_id": "https://other.invalid"},
        {"redirect_uris": ["https://other.invalid"]},
        {"token_endpoint_auth_methods_supported": ["private_key_jwt"]},
        {"grant_types": []},
        {"redirect_uris": oauth.CALLBACK},
        {"response_types": ["token"]},
    ],
)
def test_client_document_validation(change):
    with pytest.raises(ValueError):
        oauth.validate_document(DOC | change)


def test_plugin_oauth(tmp_path):
    path = tmp_path / "plugin.zip"
    plugin.package(MCP, path, chatgpt_oauth=True)
    with zipfile.ZipFile(path) as bundle:
        entry = json.loads(bundle.read("chatkeeps/mcp.json"))["mcpServers"]["chatkeeps"]
        auth = entry["extensions"]["com.openai"]["auth"]
        assert auth["type"] == "oauth" and auth["client"] == {"mode": "cimd"}
        assert auth["baseScopes"] == [oauth.SCOPE]
        assert auth["authorizationUrl"] == ISSUER + "/authorize"
        assert auth["tokenUrl"] == ISSUER + "/token"
    _, cfg, _ = relay.pair("http://127.0.0.1/mcp", "test")
    with pytest.raises(KeepsError):
        oauth.ChatGPT(cfg, tmp_path)


def test_per_tool_read_consent_and_projection(tmp_path, monkeypatch):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from chatkeeps import web_reader as web

    owner, cfg, submit = relay.pair(MCP, "ChatGPT")
    profile, config, consent = web.pairing(owner["id"])
    receiver, reader = tmp_path / "receiver.json", tmp_path / "reader.json"
    receiver.write_bytes(encode(cfg))
    reader.write_bytes(encode(config))

    async def fetch():
        return DOC

    monkeypatch.setattr(oauth, "client_document", fetch)

    def app():
        return relay_server.application(
            receiver, tmp_path / "state", chatgpt_oauth=True, reader_config=reader
        )

    @asynccontextmanager
    async def session():
        server = app()
        async with (
            server.app.router.lifespan_context(server.app),
            httpx.AsyncClient(
                base_url=HOST, transport=httpx.ASGITransport(app=server), follow_redirects=False
            ) as client,
        ):
            yield client

    @asynccontextmanager
    async def tools(client, key):
        client.headers.update(bearer(key))
        try:
            async with (
                streamable_http_client(MCP, http_client=client) as (r, w, _),
                ClientSession(r, w) as mcp,
            ):
                await mcp.initialize()
                yield mcp
        finally:
            client.headers.pop("authorization")

    row = {
        "text": "End a caption with the indigo stamp.",
        "project": "Violet",
        "kind": "preference",
    }
    first = web.packet(owner["id"], profile["key"], 1, [row])
    second = web.packet(owner["id"], profile["key"], 2, [])

    async def run():
        async with session() as client:

            async def auth(key, scopes):
                params = await authorize(client, key, scopes=scopes)
                response = await client.post(ISSUER + "/token", data=params)
                assert response.status_code == 200
                return response.json()

            async def send(key, body):
                return await client.post(
                    MCP + "/publish",
                    content=body,
                    headers={**bearer(key), "Content-Type": "application/json"},
                )

            _, params = begin()
            params["scope"] = "chatkeeps.read offline_access"
            csrf = await start(client, params)
            fail = await client.post(
                ISSUER + "/consent",
                headers={"Origin": HOST},
                data={"csrf": csrf, "choice": "allow", "key": submit},
            )
            assert fail.status_code == 403
            old = await auth(submit, oauth.SCOPES)
            read = await auth(consent, [web.SCOPE, "offline_access"])
            both = await auth(consent, [oauth.SCOPE, web.SCOPE, "offline_access"])
            for bad in (
                submit,
                consent,
                owner["collect_token"],
                old["access_token"],
                read["access_token"],
                both["access_token"],
            ):
                assert (await send(bad, first)).status_code == 401
            elevated = await client.post(
                ISSUER + "/token",
                data={
                    "grant_type": "refresh_token",
                    "resource": MCP,
                    "client_id": CLIENT,
                    "refresh_token": old["refresh_token"],
                    "scope": "chatkeeps.read chatkeeps.propose offline_access",
                },
            )
            assert elevated.status_code == 400
            async with tools(client, read["access_token"]) as mcp:
                names = {t.name: t for t in (await mcp.list_tools()).tools}
                calls = {
                    "list_projects": {},
                    "browse_memory": {"project": "Violet"},
                    "read_memory": {"ids": ["m_" + "0" * 16], "project": "Violet"},
                    "read_project": {"project": "Violet"},
                    "search_memory": {"project": "Violet"},
                }
                assert set(names) == {"propose_memory", *calls}
                for op, args in calls.items():
                    assert names[op].annotations.readOnlyHint
                    assert names[op].annotations.openWorldHint is False
                    assert names[op].meta["securitySchemes"] == [
                        {"type": "oauth2", "scopes": [web.SCOPE]}
                    ]
                    empty = await mcp.call_tool(op, args)
                    assert not empty.isError, empty
                    assert empty.structuredContent["count"] == 0
                blocked = await mcp.call_tool("propose_memory", {"text": "Always use violet."})
                assert blocked.isError and "mcp/www_authenticate" in blocked.meta
            result = await send(profile["publish"], first)
            assert result.status_code == 200 and result.json()["count"] == 1
            assert (await send(profile["publish"], first)).status_code == 200
            for key in (submit, old["access_token"]):
                async with tools(client, key) as mcp:
                    for op, args in calls.items():
                        denied = await mcp.call_tool(op, args)
                        assert denied.isError and "mcp/www_authenticate" in denied.meta
                        assert "indigo" not in str(denied)
            async with tools(client, both["access_token"]) as mcp:
                hit = await mcp.call_tool("search_memory", {"project": "Violet"})
                assert hit.structuredContent["memories"] == [row]
                assert (
                    hit.structuredContent["total"] == 1
                    and hit.structuredContent["next_offset"] is None
                )
                names = await mcp.call_tool("list_projects", {})
                assert names.structuredContent["projects"] == [{"project": "Violet", "count": 1}]
                index = await mcp.call_tool("browse_memory", {"project": "Violet"})
                ref = index.structuredContent["entries"][0]["id"]
                assert set(index.structuredContent["entries"][0]) == {"id", "kind", "title"}
                chosen = await mcp.call_tool("read_memory", {"ids": [ref], "project": "Violet"})
                assert chosen.structuredContent["memories"] == [row | {"id": ref}]
                full = await mcp.call_tool("read_project", {"project": "Violet"})
                assert full.structuredContent["memories"] == chosen.structuredContent["memories"]
                assert (
                    await mcp.call_tool("search_memory", {"project": "Violet", "query": "absent"})
                ).structuredContent["count"] == 0
                proposed = await mcp.call_tool(
                    "propose_memory", {"text": "Always use an amber heading."}
                )
                assert proposed.structuredContent["queued"]
            for f in (tmp_path / "state").rglob("*"):
                if f.is_file():
                    assert not any(
                        t in f.read_bytes()
                        for t in (
                            b"indigo",
                            b"Violet",
                            b"amber",
                            consent.encode(),
                            profile["publish"].encode(),
                        )
                    )
        async with session() as client:
            async with tools(client, both["access_token"]) as mcp:
                hit = await mcp.call_tool("search_memory", {"project": "Violet"})
                assert json.loads(hit.content[0].text)["memories"] == [row]
            headers = {**bearer(profile["publish"]), "Content-Type": "application/json"}
            assert (
                await client.post(MCP + "/publish", content=second, headers=headers)
            ).status_code == 200
            assert (
                await client.post(MCP + "/publish", content=first, headers=headers)
            ).status_code == 400
            async with tools(client, both["access_token"]) as mcp:
                for op, args in calls.items():
                    if op == "read_memory":
                        args = {"project": "Violet", "ids": [ref]}
                    gone = await mcp.call_tool(op, args)
                    assert gone.structuredContent["count"] == 0
                    assert "indigo" not in str(gone)

    asyncio.run(run())


@pytest.mark.parametrize("reading", [False, True])
def test_device_pairing_binds_browser_credential_and_scopes(tmp_path, monkeypatch, reading):
    from chatkeeps import web_reader as web

    owner, config, submit = relay.pair(MCP, "Device")
    _, reader, key = web.pairing(owner["id"])
    p = tmp_path / "receiver.json"
    q = tmp_path / "reader.json"
    p.write_bytes(encode(config))
    q.write_bytes(encode(reader))

    async def fetch():
        return DOC

    monkeypatch.setattr(oauth, "client_document", fetch)
    app = relay_server.application(p, tmp_path / "queue", chatgpt_oauth=True, reader_config=q)

    async def run():
        async with (
            app.app.router.lifespan_context(app.app),
            httpx.AsyncClient(
                base_url=HOST, transport=httpx.ASGITransport(app=app), follow_redirects=False
            ) as client,
        ):
            verifier, params = begin()
            if reading:
                params["scope"] += " chatkeeps.read"
            consent = await client.get(ISSUER + "/authorize", params=params)
            assert consent.status_code == 200
            page = consent.text
            label = re.search(r'id="pairing">([0-9A-F-]+)<', page)[1]
            csrf = re.search(r'name="csrf" value="([a-zA-Z0-9_-]+)"', page)[1]
            request = dict(choice="paired", csrf=csrf)
            assert (
                await client.post(ISSUER + "/consent", headers={"Origin": HOST}, data=request)
            ).status_code == 403
            pair = dict(pairing=label, scope=params["scope"])
            good = bearer(key if reading else submit)
            wrong = bearer(submit if reading else key)
            for auth, change in [
                (wrong, {}),
                (good | {"Origin": HOST}, {}),
                (good, {"scope": "chatkeeps.read"}),
                (good, {"pairing": "0000"}),
            ]:
                assert (
                    await client.post(ISSUER + "/pair", headers=auth, data=pair | change)
                ).status_code == 403
            check = await client.post(ISSUER + "/pair", headers=good, data=pair)
            assert check.status_code == 200
            assert check.json() == {"ready": True, "scope": sorted(params["scope"].split())}
            assert (await client.post(ISSUER + "/pair", headers=good, data=pair)).status_code == 403
            async with httpx.AsyncClient(
                base_url=HOST, transport=httpx.ASGITransport(app=app)
            ) as foreign:
                assert (
                    await foreign.post(ISSUER + "/consent", headers={"Origin": HOST}, data=request)
                ).status_code == 403
            ok = await client.post(ISSUER + "/consent", headers={"Origin": HOST}, data=request)
            assert ok.status_code == 303
            callback = parse_qs(urlsplit(ok.headers["Location"]).query)
            exchange = {
                "resource": MCP,
                "client_id": CLIENT,
                "redirect_uri": oauth.CALLBACK,
                "grant_type": "authorization_code",
                "code": callback["code"][0],
                "code_verifier": verifier,
            }
            grant = await client.post(ISSUER + "/token", data=exchange)
            assert grant.status_code == 200
            assert set(grant.json()["scope"].split()) == set(params["scope"].split())
            assert (
                await client.post(ISSUER + "/consent", headers={"Origin": HOST}, data=request)
            ).status_code == 403
            assert all(
                secret not in page
                for secret in [submit, key, owner["collect_token"], reader["key"]]
            )

    asyncio.run(run())


def test_pair_cli_uses_only_pinned_setup(monkeypatch, tmp_path):
    from chatkeeps import web_reader as web
    from chatkeeps.common import output_file

    owner, cfg, submit = relay.pair(MCP, "Web")
    _, reader, read = web.pairing(owner["id"])
    config = tmp_path / "receiver.json"
    key = tmp_path / "submit.ckkey"
    alt = tmp_path / "read.ckkey"
    for path, raw in [
        (config, encode(cfg)),
        (tmp_path / "reader.json", encode(reader)),
        (key, submit.encode()),
        (alt, read.encode()),
    ]:
        output_file(path, raw)
    code = "0123-4567-89AB-CDEF"

    class Secure:
        status = 200

        def __init__(self, hostname, port, timeout, context):
            assert hostname == "example.org" and context.check_hostname

        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/chatkeeps/mcp/auth/pair"
            form = parse_qs(body.decode())
            assert form["pairing"] == [code]
            self.scopes = sorted(form["scope"][0].split())
            expected = read if web.SCOPE in self.scopes else submit
            assert headers["Authorization"] == "Bearer " + expected and expected not in str(form)

        def getresponse(self):
            return self

        def getheader(self, name, default):
            return "application/json"

        def read(self, n):
            return encode({"ready": True, "scope": self.scopes})

        def close(self):
            pass

    monkeypatch.setattr(relay.http.client, "HTTPSConnection", Secure)
    assert relay.confirm_device(config, key, code, "chatkeeps.propose")["ready"]
    assert relay.confirm_device(
        config, alt, code, "chatkeeps.read chatkeeps.propose offline_access"
    )["ready"]
    for credential, scope in [
        (key, "chatkeeps.read"),
        (alt, "chatkeeps.propose"),
        (alt, "offline_access"),
        (key, "chatkeeps.admin"),
    ]:
        with pytest.raises(KeepsError):
            relay.confirm_device(config, credential, code, scope)
