import asyncio
import json
import os
import sys

import pytest

from chatkeeps import library, sharing
from chatkeeps.common import KeepsError


def test_client_capabilities_and_relink(vault, tmp_path, add):
    add("I prefer table captions.", "I prefer cyan icons.", "I prefer yellow badges.")
    first, second, replacement = [tmp_path / (x + ".ckclient") for x in ("a", "b", "replacement")]
    with vault.session(write=True):
        sharing.connect(vault, "research", first)
        sharing.connect(vault, "notes", second)
        public, specific, restricted = library.cards(vault)
        library.decide(vault, public["id"], "approve", audiences="all")
        library.decide(vault, specific["id"], "approve", audiences="research")
        library.decide(vault, restricted["id"], "approve")
    a, b = sharing.capability(first), sharing.capability(second)
    assert a["key"] != b["key"]
    assert {row["text"] for row in sharing.shared_rows(a)} == {public["text"], specific["text"]}
    assert [row["text"] for row in sharing.shared_rows(b)] == [public["text"]]
    with pytest.raises(KeepsError):
        sharing.shared_rows({**a, "key": b["key"]})
    assert set(sharing.shared_rows(a)[0]) == {"id", "text", "project", "kind", "updated"}
    with pytest.raises(KeepsError):
        sharing.submit(b, "Add this idea.")
    with vault.session(write=True):
        sharing.revoke(vault, "research")
        sharing.connect(vault, "research", replacement)
    with pytest.raises(KeepsError):
        sharing.shared_rows(a)
    assert [x["text"] for x in sharing.shared_rows(sharing.capability(replacement))] == [
        public["text"]
    ]
    if os.name == "posix":
        second.chmod(0o644)
        with pytest.raises(KeepsError, match="Restrict"):
            sharing.capability(second)


def test_proposals_are_sealed_pending_and_revocable(vault, tmp_path):
    path = tmp_path / "client.ckclient"
    with vault.session(write=True):
        sharing.connect(vault, "studio", path, proposals=True)
    client = sharing.capability(path)
    phrase = "Use metric units for map legends."
    proposal = sharing.submit(client, phrase, project="Atlas")
    sealed = vault.root / "inbox" / (proposal + ".pending")
    assert phrase.encode() not in sealed.read_bytes()
    assert sharing.collect(vault) == {"queued": 1, "invalid": 0}
    assert not sealed.exists() and not sharing.shared_rows(client)
    with vault.session():
        (item,) = library.cards(vault)
        assert item["text"] == phrase and item["method"] == "proposal" and item["audiences"] == []
    sharing.submit(client, phrase, project="Atlas")
    assert sharing.collect(vault)["queued"] == 0
    sharing.submit(client, "Use a numbered index.")
    with vault.session(write=True):
        sharing.revoke(vault, "studio")
    assert sharing.collect(vault) == {"queued": 0, "invalid": 1}
    assert library.stats(vault)["pending"] == 1
    with pytest.raises(KeepsError):
        sharing.submit(client, "An additional item.")


def test_stdio_mcp_has_no_owner_surface(vault, tmp_path, add):
    mcp = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    add("I prefer a weekly digest.", "I prefer labeled axes.", "I prefer a private library.")
    path = tmp_path / "research.ckclient"
    with vault.session(write=True):
        sharing.connect(vault, "reader", path, proposals=True)
        rows = library.cards(vault)
        general = next(x for x in rows if "weekly" in x["text"])
        project = next(x for x in rows if "axes" in x["text"])
        hidden = next(x for x in rows if "library" in x["text"])
        library.decide(vault, hidden["id"], "approve")

    async def interact():
        params = mcp.StdioServerParameters(
            command=sys.executable, args=["-I", "-m", "chatkeeps.mcp_server", "--client", str(path)]
        )
        async with stdio_client(params) as (read, write), mcp.ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert {t.name for t in tools.tools} == {
                "read_profile",
                "search_memory",
                "list_projects",
                "get_project_context",
                "browse_memory",
                "read_memory",
                "read_project",
                "propose_memory",
            }
            assert not (await session.list_resources()).resources

            async def invoke(name, **params):
                reply = await session.call_tool(name, params)
                assert not reply.isError
                return json.dumps(reply.model_dump(mode="json"), ensure_ascii=False)

            assert "weekly" not in await invoke("read_profile")
            with vault.session(write=True):
                library.decide(vault, general["id"], "approve", audiences="reader")
                library.decide(
                    vault, project["id"], "approve", audiences="reader", project="Poplar"
                )
            profile = await invoke("read_profile")
            assert "weekly" in profile and "axes" not in profile
            assert "Poplar" in await invoke("list_projects")
            assert "axes" in await invoke("get_project_context", project="poplar")
            directory = await session.call_tool("browse_memory", {"project": "Poplar"})
            ref = directory.structuredContent["entries"][0]["id"]
            assert ref != project["id"] and len(ref) == 18
            assert "axes" in await invoke("read_memory", project="Poplar", ids=[ref])
            assert "axes" not in await invoke("read_memory", project="", ids=[ref])
            assert "axes" in await invoke("read_project", project="Poplar")
            assert "library" not in await invoke("browse_memory")
            answer = await invoke("search_memory", query="prefer")
            assert "axes" in answer and "weekly" in answer and "library" not in answer
            assert not any(
                x in answer for x in ("I prefer", "evidence", "Invented field notes", "field.json")
            )
            assert "published" in await invoke("propose_memory", text="Add a table of contents.")
            assert "contents" not in await invoke("search_memory", query="contents")
            assert sharing.collect(vault)["queued"] == 1
            with vault.session(write=True):
                library.decide(vault, general["id"], "withdraw")
            assert "weekly" not in await invoke("read_profile")
            with vault.session(write=True):
                sharing.revoke(vault, "reader")
            assert (await session.call_tool("read_profile", {})).isError
            assert (
                await session.call_tool("read_memory", {"project": "Poplar", "ids": [ref]})
            ).isError

    asyncio.run(asyncio.wait_for(interact(), timeout=50))


def test_readonly_mcp_toolset(vault, tmp_path):
    pytest.importorskip("mcp")
    from chatkeeps.mcp_server import server

    with vault.session(write=True):
        sharing.connect(vault, "reader", tmp_path / "viewer.ckclient")
    app = server(tmp_path / "viewer.ckclient")
    definitions = asyncio.run(app.list_tools())
    assert {t.name for t in definitions} == {
        "read_profile",
        "list_projects",
        "get_project_context",
        "search_memory",
        "browse_memory",
        "read_memory",
        "read_project",
    }
    assert all(tool.annotations.readOnlyHint for tool in definitions)
