"""The assistant can inspect a whole authorized project or choose individual entries."""

import json

import pytest
from test_web_reader import prepare

from chatkeeps import navigation as nav
from chatkeeps import web_reader as web
from chatkeeps.common import KeepsError, encode


def sample(i, project="Harbor"):
    return {
        "text": f"Use caption number {i} in the report.",
        "project": project,
        "kind": "decision",
    }


def test_all_choices_and_boundaries():
    rows = [sample(i) | {"id": "owner-ref", "evidence": "owner only"} for i in range(25)]
    rows.extend([sample(55, ""), sample(44, "Elsewhere")])
    index = nav.navigate(rows, "list_projects")
    assert index["general_count"] == 1
    assert index["projects"] == [
        {"project": "Elsewhere", "count": 1},
        {"project": "Harbor", "count": 25},
    ]
    menu = nav.navigate(rows, "browse_memory", project="  ＨARBOR ")
    assert menu["total"] == menu["count"] == 25 and menu["next_offset"] is None
    ids = [x["id"] for x in menu["entries"]]
    assert len(set(ids)) == 25
    selected = [ids[-1], ids[0], ids[10]]
    subset = nav.navigate(rows, "read_memory", ids=selected, project="Harbor")
    assert [x["id"] for x in subset["memories"]] == selected
    assert [x["text"] for x in subset["memories"]] == [sample(i)["text"] for i in (24, 0, 10)]
    for scope in ("", "Elsewhere", "Har", "Missing"):
        bad = nav.navigate(rows, "read_memory", ids=selected, project=scope)
        assert bad == {"count": 0, "memories": [], "unavailable": 3}
    assert nav.navigate(rows, "browse_memory")["count"] == 1
    assert nav.navigate(rows, "read_project", project="missing")["count"] == 0
    full = nav.navigate(rows, "read_project", project="Harbor")
    assert [x["id"] for x in full["memories"]] == ids
    assert full["total"] == 25
    assert nav.navigate(rows, "search_memory", project="Harbor", query="number   14")[
        "memories"
    ] == [sample(14)]
    assert nav.navigate(rows, "search_memory", project="Harbor", query="unrelated")["count"] == 0
    for view in (full, menu, subset, index):
        assert not any(k in str(view) for k in ("owner-ref", "evidence", "owner only"))
    # Missing, edited and moved entries cannot resolve to other rows.
    rows.pop(0)
    rows[0]["text"] = "A changed label."
    stale = nav.navigate(rows, "read_memory", ids=ids[:3], project="Harbor")
    assert stale["unavailable"] == 2 and [v["id"] for v in stale["memories"]] == ids[2:3]


@pytest.mark.parametrize(
    "op,key",
    [
        ("read_project", "memories"),
        ("browse_memory", "entries"),
        ("search_memory", "memories"),
        ("list_projects", "projects"),
    ],
)
def test_pages_are_reachable(op, key):
    by_project = op == "list_projects"
    rows = [sample(i, str(i) if by_project else "Harbor") for i in range(93)]
    start = 0
    seen = []
    while start is not None:
        result = nav.navigate(rows, op, project="" if by_project else "Harbor", offset=start)
        seen += result[key]
        assert result["total"] == len(rows) and 0 < result["count"] <= 40
        assert result["next_offset"] is None or result["next_offset"] > start
        start = result["next_offset"]
    assert len(seen) == len({encode(x) for x in seen}) == len(rows)
    assert nav.navigate(rows, op, project="Harbor", offset=99)[key] == []


def test_no_scope_guessing_and_invalid_inputs():
    rows = [sample(1, "Grove"), sample(2, "GROVE"), sample(3, "")]
    for bad in ("grove", "  ", "x" * 65, None, False):
        with pytest.raises(KeepsError):
            nav.navigate(rows, "read_project", project=bad)
    assert nav.navigate(rows, "read_project", project="GROVE")["count"] == 1
    for bad in (-1, 2**50, True, 1.2):
        with pytest.raises(KeepsError):
            nav.navigate(rows, "browse_memory", offset=bad)
    ref = nav.navigate(rows, "browse_memory")["entries"][0]["id"]
    for bad in ([], ["abc"], [ref, ref], [ref] * 41, None, [{}], "*"):
        with pytest.raises(KeepsError):
            nav.navigate(rows, "read_memory", ids=bad)
    with pytest.raises(KeepsError):
        nav.navigate(rows, "get_transcript")
    with pytest.raises(KeepsError):
        nav.navigate(rows, "read_project", project="")


def test_real_projection_reloads_revocations_and_keeps_diagnostics_anonymous(tmp_path, vault):
    _, live = prepare(vault, tmp_path)
    with vault.session():
        cfg = vault.state["relay"]
        key = cfg["reader"]["key"]
        uid = cfg["id"]
    items = [sample(i) for i in range(25)]
    items[0]["text"] = "Use the shorter label for the first entry. " + "Quiet text. " * 5 + "End."
    live.replace(web.packet(uid, key, 1, items))
    live.activity.write_bytes(encode({"calls": 10, "hits": 3, "returned": 0, "serial": 0}))
    menu = live.read("browse_memory", project="Harbor")
    first = menu["entries"][0]
    assert len(first["title"]) <= 48 and first["title"].endswith("…")
    assert live.read("read_memory", project="Harbor", ids=[first["id"]])["count"] == 1
    assert live.read("read_project", project="Harbor")["count"] == 25
    assert live.read("search_memory", project="Harbor", query="caption")["count"] == 24
    live.replace(web.packet(uid, key, 2, items[1:]))
    assert live.read("read_memory", project="Harbor", ids=[first["id"]])["count"] == 0
    stats = json.loads(live.activity.read_bytes())
    assert stats["calls"] == 15 and stats["hits"] == 7 and stats["returned"] == 0
    assert stats["serial"] == 2 and stats["operations"]["read_memory"] == 2
    assert stats["last_tool"] == "read_memory"
    assert not any(v in str(stats) for v in ("caption", "Harbor", first["id"], "Quiet"))
