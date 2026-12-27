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


async def authorize(client, key, *, offline=True):
    verifier, params = begin()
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
