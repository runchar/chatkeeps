import json
import subprocess
import sys
from pathlib import Path

from chatkeeps import library
from chatkeeps.common import encode

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_public_examples(vault):
    with vault.session(write=True):
        for source, provider in (("conversation.json", "generic"), ("memories.json", "memories")):
            assert (
                library.import_path(vault, EXAMPLES / source, provider=provider)["candidates"] == 2
            )
    assert library.stats(vault)["pending"] == 4


def test_paired_export_can_be_read_without_vendor(tmp_path, vault):
    thread = {"thread_id": "coast", "title": "Tide book", "message_count": 2, "is_subagent": False}
    messages = [
        {"thread_id": "coast", "ordinal": 1, "role": "user", "text": "I prefer bright labels."},
        {
            "thread_id": "coast",
            "ordinal": 2,
            "role": "assistant",
            "text": "These labels will stand out.",
        },
    ]
    (tmp_path / "threads.jsonl").write_bytes(encode(thread))

    def convert(name, *extra):
        dest = tmp_path / name
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(EXAMPLES / "convert_pairs.py"),
                str(tmp_path),
                "--out",
                str(dest),
                *extra,
            ],
            capture_output=True,
        )
        return result, dest

    path = tmp_path / "messages.jsonl"
    path.write_bytes(b"\n".join(map(encode, messages)))
    result, dest = convert("private.jsonl")
    assert result.returncode == 0 and not json.loads(dest.read_bytes())["extract"]
    with vault.session(write=True):
        assert library.import_path(vault, dest, provider="generic")["candidates"] == 0
    assert convert("private.jsonl")[0].returncode != 0
    result, dest = convert("drafts.jsonl", "--allow-drafts")
    assert result.returncode == 0
    with vault.session(write=True):
        assert library.import_path(vault, dest, provider="generic")["candidates"] == 1
    path.write_bytes(encode(messages[1]))
    result, dest = convert("damaged.jsonl")
    assert result.returncode != 0 and not dest.exists()
    assert b"These labels" not in result.stderr


def test_owner_roundtrip_keeps_extraction_blocks(vault, add, tmp_path):
    add("I prefer clear diagrams.", source="individual")
    add("I prefer green lights.", extra={"extract": False}, source="silent")
    add("I prefer private drafts.", child=True, source="assistant")
    target = tmp_path / "portable"
    library.export_owner(vault, target, originals=False)
    with vault.session(write=True):
        imported = library.import_path(
            vault, target / "conversations.jsonl", provider="generic", account="copied"
        )
    assert imported["threads"] == 3 and imported["candidates"] == 0
    threads = [row for row in vault.state["threads"].values() if row["account"] == "copied"]
    assert sum(row["blocked"] for row in threads) == 2
    assert sum(row["child"] for row in threads) == 1
