"""Fictional fixtures only. Running the demo never enumerates your home directory."""

from __future__ import annotations

import io
import secrets
import tempfile
import zipfile
from pathlib import Path

from . import backup, library, sharing
from .common import KeepsError, encode
from .vault import Vault


def samples():
    """Small, format-faithful examples generated in memory, with no real account identifiers."""

    def conversation(key, title, body, reply, day, **extra):
        t = 1778400000 + day * 86400
        return {
            "id": key,
            "title": title,
            "current_node": "a",
            "update_time": t + 42,
            **extra,
            "mapping": {
                "u": {
                    "parent": None,
                    "message": {
                        "id": "u",
                        "author": {"role": "user"},
                        "content": {"content_type": "text", "parts": [body]},
                        "create_time": t,
                    },
                },
                "a": {
                    "parent": "u",
                    "message": {
                        "id": "a",
                        "author": {"role": "assistant"},
                        "content": {"content_type": "text", "parts": [reply]},
                        "create_time": t + 42,
                    },
                },
            },
        }

    web = [
        conversation(
            "atlas",
            "Field notes for the coastal atlas",
            "I prefer a short summary before the supporting data.\nCan you outline the next survey?",
            "A short overview first, followed by the stations and measurements.",
            11,
        ),
        conversation(
            "solo",
            "A quiet weekend",
            "For today, use a playful tone.",
            "I think you always prefer jokes.",
            3,
        ),
        conversation(
            "private",
            "Private field journal",
            "I prefer to keep these locations offline.",
            "Understood.",
            4,
            is_do_not_remember=True,
        ),
        conversation(
            "units",
            "Units in the field guide",
            "I prefer distances in kilometers and elevations in meters.",
            "I will label both units.",
            5,
        ),
    ]
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("conversations-000.json"), encode(web[:2]))
        z.writestr(zipfile.ZipInfo("conversations-001.json"), encode(web[2:]))
        z.writestr(zipfile.ZipInfo("attachments/stations.csv"), "station,visits\nPine,12\nDune,9\n")
    yield "chatgpt-demo.zip", "chatgpt", packed.getvalue()

    def claude(ref, title, statement, response, date):
        return {
            "uuid": ref,
            "name": title,
            "updated_at": date,
            "chat_messages": [
                {"uuid": "u", "sender": "human", "text": statement, "created_at": date},
                {"uuid": "a", "sender": "assistant", "text": response, "created_at": date},
            ],
        }

    web = [
        claude(
            "wetland",
            "Restoring the salt marsh",
            "I work as a coastal ecologist.\nHelp me introduce the monitoring program.",
            "Let's introduce the habitats and the people studying them.",
            "2026-05-20T10:15:00Z",
        ),
        claude(
            "journal",
            "野外记录的写法",
            "我习惯用中文写野外手记。",
            "明白，我会保留中文手记。",
            "2026-05-15T08:10:00Z",
        ),
    ]
    yield "claude-demo.json", "claude", encode(web)

    def log(rows):
        return b"\n".join(encode(x) for x in rows) + b"\n"

    yield (
        "survey-tools.jsonl",
        "codex",
        log(
            [
                {"type": "session_meta", "payload": {"id": "demo-survey-tools"}},
                {
                    "type": "response_item",
                    "timestamp": "2026-05-19T12:10:00Z",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [
                            {
                                "type": "input_text",
                                "text": "We decided to keep the atlas data in GeoJSON.\nPlease update the import script.",
                            }
                        ],
                    },
                },
                {
                    "type": "response_item",
                    "timestamp": "2026-05-19T12:11:00Z",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {
                                "type": "output_text",
                                "text": "I'll keep the survey metadata with each feature.",
                            }
                        ],
                    },
                },
            ]
        ),
    )
    yield (
        "plots.jsonl",
        "claude-code",
        log(
            [
                {
                    "type": "user",
                    "uuid": "m1",
                    "sessionId": "demo-plots",
                    "timestamp": "2026-05-18T09:40:00Z",
                    "message": {
                        "role": "user",
                        "content": "我喜欢给图表标上坐标轴名称，并采用色觉友好的配色。",
                    },
                },
                {
                    "type": "assistant",
                    "uuid": "m2",
                    "sessionId": "demo-plots",
                    "timestamp": "2026-05-18T09:41:00Z",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "绘图时会同时区分标记的形状。"}],
                    },
                },
            ]
        ),
    )
    yield (
        "writing.json",
        "generic",
        encode(
            {
                "id": "writing",
                "title": "Writing for a broad audience",
                "messages": [
                    {
                        "role": "user",
                        "content": "I prefer plain language when writing for volunteers.",
                        "timestamp": "2026-05-17T09:00:00Z",
                    },
                    {
                        "role": "assistant",
                        "content": "I'll explain the survey steps in everyday language.",
                    },
                ],
            }
        ),
    )


def seed(root: Path) -> tuple[Vault, bytes]:
    secret = secrets.token_bytes(32)
    v = Vault.create(root / "example", secret)
    with v.session(write=True):
        for filename, provider, data in samples():
            library.ingest(v, io.BytesIO(data), filename, provider=provider)
        sharing.connect(v, "studio", root / "studio.ckclient")
        for row in library.cards(v):
            if "kilometers" in row["text"]:
                library.decide(v, row["id"], "approve", audiences="studio")
            elif "野外手记" in row["text"]:
                library.decide(v, row["id"], "approve", audiences=[])
    return v, secret


def rehearse() -> dict:
    with tempfile.TemporaryDirectory(prefix="chatkeeps-demo-") as path:
        root = Path(path)
        v, secret = seed(root)
        original = library.stats(v)
        with v.session(write=True):
            for filename, provider, data in samples():
                if (
                    library.ingest(v, io.BytesIO(data), filename, provider=provider)["duplicates"]
                    != 1
                ):
                    raise KeepsError("Repeat import check failed.")
        first = backup.backup(v, str(root / "backups"))
        second = backup.backup(v, str(root / "backups"))
        receipt = backup.restore(Path(first["location"]), root / "restored", secret)
        restored = Vault.unlock(root / "restored", secret)
        library.export_owner(restored, root / "export")
        for item in restored.state["originals"].values():
            if restored.reader(item["blob"]).read() != next(
                raw for n, _, raw in samples() if n == item["name"]
            ):
                raise KeepsError("Original did not round-trip.")
        shared = sharing.shared_rows(sharing.capability(root / "studio.ckclient"))
        if (
            len(shared) != 1
            or second["bytes"] != 0
            or library.stats(restored)["threads"] != original["threads"]
            or not original["pending"]
            or original["approved"] != 2
        ):
            raise KeepsError("Synthetic round-trip verification failed.")
        return {
            "demo": "passed",
            "threads": original["threads"],
            "messages": original["messages"],
            "awaiting_review": original["pending"],
            "owner_approved": original["approved"],
            "visible_to_studio": len(shared),
            "second_backup_bytes": second["bytes"],
            "restored_originals": original["originals"],
            "verified_blocks": receipt["verified_blocks"],
        }
