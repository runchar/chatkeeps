import io
import json
import zipfile

import pytest

from chatkeeps import adapters, demo, library
from chatkeeps.common import KeepsError, encode


def parse(data, filename="example.json", provider="auto"):
    result = list(adapters.parse(io.BytesIO(data), filename, provider))
    return [r.normalized() for r in result]


def example_chat():
    filename, _, raw = next(iter(demo.samples()))
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return json.loads(z.read("conversations-000.json"))[0]


def test_auto_identifies_each_source():
    for filename, expected, raw in demo.samples():
        rows = parse(raw, filename)
        assert rows
        assert {r["provider"] for r in rows} == {expected}
        assert all([m["role"] for m in r["messages"]] == ["user", "assistant"] for r in rows)
        assert all(not r["messages"][1]["eligible"] for r in rows)


def test_active_branch_and_ambiguous_nodes():
    row = example_chat()
    row["mapping"]["abandoned"] = json.loads(json.dumps(row["mapping"]["u"]))
    row["mapping"]["abandoned"]["message"]["content"]["parts"] = ["I prefer discarded edits."]
    assert len(parse(encode([row]))[0]["messages"]) == 2
    row["current_node"] = "unknown"
    fallback = parse(encode(row))[0]
    assert fallback["blocked"] and len(fallback["messages"]) == 3
    assert not any(msg["eligible"] for msg in fallback["messages"])
    row["current_node"] = "a"
    row["mapping"]["u"]["parent"] = "a"
    assert parse(encode(row))[0]["blocked"]


@pytest.mark.parametrize(
    "flag", ["is_group_chat", "is_temporary", "is_do_not_remember", "is_incognito", "is_sidechain"]
)
def test_privacy_flags(flag):
    row = example_chat()
    row[flag] = True
    result = parse(encode(row))[0]
    assert result["blocked"]
    assert all(not msg["eligible"] for msg in result["messages"])


def test_exported_eligibility_and_bom():
    row = {
        "id": "e",
        "messages": [{"role": "user", "text": "I prefer graphite.", "eligible": False}],
    }
    doc = parse(b"\xef\xbb\xbf" + encode([row]))[0]
    assert not doc["messages"][0]["eligible"]
    assert len(parse(encode(row) + b"\n" + encode(row), "input.jsonl", "generic")) == 2
    with pytest.raises(KeepsError):
        parse(encode(row), provider="claude")


def test_jsonl_filters_tools_and_children():
    records = [
        {
            "type": "user",
            "sessionId": "plots",
            "message": {"content": [{"type": "tool_result", "content": "I prefer hidden bytes."}]},
        },
        {
            "type": "user",
            "sessionId": "plots",
            "message": {"content": "<system-reminder>Routine wrapper"},
        },
        {"type": "user", "sessionId": "plots", "message": {"content": "I prefer simple tables."}},
        {
            "type": "assistant",
            "isSidechain": True,
            "message": {
                "content": [
                    {"type": "text", "text": "OK."},
                    {"type": "thinking", "thinking": "internal"},
                ]
            },
        },
    ]
    doc = parse(b"\n".join(map(encode, records)), "plots.jsonl")[0]
    assert [m["text"] for m in doc["messages"]] == ["I prefer simple tables.", "OK."]
    assert doc["child"] and not doc["messages"][0]["eligible"]
    records[-1]["sessionId"] = "other"
    with pytest.raises(KeepsError, match="one file"):
        parse(b"\n".join(map(encode, records)), "plots.jsonl")


def test_codex_multiple_streams_and_fallback():
    events = [
        {"type": "session_meta", "payload": {"id": "atlas"}},
        {
            "type": "event_msg",
            "payload": {"type": "user_message", "message": "I prefer the duplicated copy."},
        },
        {"type": "event_msg", "payload": {"type": "agent_message", "message": "First draft."}},
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "developer",
                "content": "I prefer a hidden chart.",
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "I prefer a small map."}],
            },
        },
        {
            "type": "response_item",
            "payload": {"type": "function_call_output", "output": "not a user statement"},
        },
    ]
    doc = parse(b"\n".join(map(encode, events)), "session.jsonl")[0]
    assert {m["text"] for m in doc["messages"]} == {"I prefer a small map.", "First draft."}
    events[1]["is_temporary"] = True
    doc = parse(b"\n".join(map(encode, events[:2])), "session.jsonl")[0]
    assert not doc["messages"][0]["eligible"]
    events[0]["payload"]["source"] = {"subagent": {}}
    assert parse(b"\n".join(map(encode, events)), "x.jsonl")[0]["child"]


def test_compressed_session():
    compress = adapters.zstd.compress
    name, _, raw = list(demo.samples())[2]
    assert parse(compress(raw), name + ".zst") == parse(raw, name)


@pytest.mark.parametrize(
    "member", ["C:/data/file", "../file.txt", "/file.txt", "parent/../child", "data\\untrusted"]
)
def test_unsafe_zip_names(member):
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("conversations.json", encode([example_chat()]))
        # The Windows ZIP writer normalizes backslashes. Supply literal archive bytes.
        z.writestr(member.replace(chr(92), "|"), b"unknown file")
    raw = f.getvalue().replace(b"data|untrusted", b"data" + bytes([92]) + b"untrusted")
    with pytest.raises(KeepsError):
        parse(raw, "review.zip")


def test_failed_import_is_atomic(vault):
    data = encode([example_chat(), {"id": "invalid"}])
    with pytest.raises(KeepsError), vault.session(write=True):
        library.ingest(vault, io.BytesIO(data), "broken.json")
    assert vault.verify() == {"verified_blocks": 0, "revision": 0}
    assert library.stats(vault)["threads"] == 0
    with pytest.raises(KeepsError, match="line"):
        parse(b'{"type":"user","message":', "unfinished.jsonl")


@pytest.mark.parametrize("truncate", [True, False])
def test_damaged_zstd_input(truncate):
    name, _, data = list(demo.samples())[2]
    raw = adapters.zstd.compress(data)[:-8] if truncate else b"broken stream"
    with pytest.raises(KeepsError):
        parse(raw, name + ".zst")
