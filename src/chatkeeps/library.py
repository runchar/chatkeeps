"""Import, review and export. All mutators run inside an owner transaction."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
import unicodedata
from pathlib import Path
from typing import BinaryIO

from . import adapters, extract
from .common import (
    KeepsError,
    atomic,
    digest,
    encode,
    name,
    now,
    output_file,
    private_dir,
    separate,
    uid,
)
from .platforms import linked, protect_new
from .vault import MAX_SOURCE, Vault, visible

KINDS = ("preference", "fact", "decision", "other")
STATES = ("pending", "approved", "dismissed", "withdrawn")
FILENAME = re.compile(r'[\x00-\x1f/\\:*?"<>|]')


def lookup(records: dict, key: str) -> dict:
    if not isinstance(key, str) or len(key) < 6:
        raise KeepsError("Provide at least six ID characters.")
    matches = [value for index, value in records.items() if index.startswith(key)]
    if len(matches) != 1:
        raise KeepsError("ID missing or ambiguous. Refresh the list.")
    return matches[0]


def identity(text: str, project: str) -> str:
    cleaned = unicodedata.normalize("NFKC", text).casefold().strip("。.!！？? ")
    return digest(encode([project.strip().casefold(), " ".join(cleaned.split())]))


def draft_index(vault: Vault) -> dict:
    # Remember declined and superseded wording across imports too.
    return {ref: row for row in vault.state["memories"].values() for ref in row["fingerprints"]}


def fields(text, kind, project):
    if kind not in KINDS:
        raise KeepsError("Choose a supported memory type.")
    return {
        "text": extract.summary_text(text),
        "kind": kind,
        "project": extract.summary_text(project, 64) if project else "",
    }


def enqueue(v: Vault, index: dict, item: dict, source: dict) -> bool:
    public = fields(item["text"], item.get("kind", "preference"), item.get("project", ""))
    fp = identity(public["text"], public["project"])
    row = index.get(fp)
    if row:
        if (
            source.get("thread")
            and len(row["evidence"]) < 24
            and all(x.get("ref") != source["ref"] for x in row["evidence"])
        ):
            row["evidence"].append(source)
            v.touch()
        return False
    identifier = uid()
    row = {
        **public,
        "id": identifier,
        "status": "pending",
        "created": now(),
        "updated": now(),
        "version": 1,
        "method": item.get("method", "manual"),
        "evidence": [source],
        "audiences": [],
        "history": [],
        "fingerprints": [fp],
    }
    v.state["memories"][identifier] = row
    index[fp] = row
    v.touch()
    return True


def mine_thread(
    v: Vault, thread: dict, messages: list, index: dict, classifier=None, known=None
) -> int:
    if thread["blocked"] or thread["child"]:
        return 0
    count = 0
    for pos, msg in enumerate(messages):
        if msg["role"] != "user" or not msg["eligible"]:
            continue
        ref = digest(encode([thread["id"], msg["id"], msg["text"]]))
        if known and ref in known:
            continue
        for item in extract.propose(msg["text"], classifier):
            source = {
                "thread": thread["id"],
                "provider": thread["provider"],
                "position": pos,
                "at": msg["at"],
                "original": thread["original"],
                "blob": thread["blob"],
                "ref": ref,
            }
            count += enqueue(v, index, item, source)
    return count


def import_summaries(v: Vault, raw: dict, oid: str, index: dict, result: dict):
    """Bring in saved memory text, never an export's permissions or approval state."""
    if raw["size"] > 16 * 1024 * 1024:
        raise KeepsError("Split memory lists into JSON files of at most 16 MiB.")
    try:
        data = v.read_json(raw)
        if isinstance(data, dict):
            data = data.get("items")
        if not isinstance(data, list) or not data:
            raise KeepsError("Choose a JSON list of strings or memory objects with a text field.")
        result["skipped"] = 0
        for item in data:
            if isinstance(item, str):
                item = {"text": item}
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                raise KeepsError("Each memory needs a text field.")
            if item.get("status", "approved") != "approved" or adapters.suppress(item):
                result["skipped"] += 1
                continue
            kind = item.get("kind", "other")
            try:
                draft = fields(
                    item["text"], kind if kind in KINDS else "other", item.get("project") or ""
                )
            except KeepsError:
                result["skipped"] += 1
                continue
            result["candidates"] += enqueue(
                v,
                index,
                {**draft, "method": "import"},
                {"provider": "Imported memory", "original": oid},
            )
    except (ValueError, TypeError, RecursionError) as error:
        raise KeepsError("Choose a valid UTF-8 JSON memory list.") from error


def ingest(
    v: Vault,
    stream: BinaryIO,
    filename: str,
    *,
    provider="auto",
    account="default",
    child=False,
    extract_memories=True,
    classifier=None,
) -> dict:
    """One failure rolls back every change to the current transaction."""
    name(account, "account")
    if provider not in adapters.PROVIDERS:
        raise KeepsError("Unknown source type.")
    if (
        not filename
        or FILENAME.search(filename)
        or filename in (".", "..")
        or len(filename.encode()) > 255
    ):
        raise KeepsError("Use a plain filename without paths or control characters.")
    if filename.casefold().startswith(("agent-", "subagent-")):
        child = True
    if provider == "memories" and (
        not filename.casefold().endswith(".json") or not extract_memories or child
    ):
        raise KeepsError("Use a JSON memory list with draft creation enabled.")
    raw = v.put(stream, limit=16 * 1024**2 if provider == "memories" else MAX_SOURCE)
    oid = digest(encode([account, raw["sha256"], child]))[:32]
    result = {
        "id": oid,
        "files": 1,
        "duplicates": 0,
        "threads": 0,
        "updated": 0,
        "unchanged": 0,
        "messages": 0,
        "candidates": 0,
        "bytes": raw["size"],
    }
    if prior := v.state["originals"].get(oid):
        if provider != "auto" and provider not in prior["providers"]:
            raise KeepsError("This file was already imported using a different provider.")
        return {**result, "files": 0, "duplicates": 1, "bytes": 0}
    index = draft_index(v)
    providers = set()
    if provider == "memories":
        import_summaries(v, raw, oid, index, result)
        providers.add("memories")
    else:
        with v.reader(raw) as reader:
            for thread in adapters.parse(reader, filename, provider, child=child):
                thread.child |= child
                record = thread.normalized()
                providers.add(thread.provider)
                key = digest(encode([thread.provider, account, thread.source_id]))[:32]
                messages = record.pop("messages")
                content = digest(encode(messages))
                previous = v.state["threads"].get(key)
                if previous:
                    old_rank = (previous["updated"], previous["count"])
                    if (thread.updated, len(messages)) < old_rank or (
                        previous["blob"]["sha256"] == content
                        and previous["title"] == record["title"]
                        and previous["blocked"] == record["blocked"]
                        and previous["child"] == record["child"]
                        and previous["updated"] == thread.updated
                    ):
                        result["unchanged"] += 1
                        continue
                stored = {
                    **record,
                    "account": account,
                    "id": key,
                    "count": len(messages),
                    "original": oid,
                    "blob": v.put_json(messages),
                }
                known = set()
                if (
                    extract_memories
                    and previous
                    and not previous["blocked"]
                    and not previous["child"]
                ):
                    for m in v.read_json(previous["blob"]):
                        if m["eligible"]:
                            known.add(digest(encode([key, m["id"], m["text"]])))
                v.state["threads"][key] = stored
                result["updated" if previous else "threads"] += 1
                result["messages"] += len(messages)
                if extract_memories:
                    result["candidates"] += mine_thread(
                        v, stored, messages, index, classifier, known
                    )
    if not providers:
        raise KeepsError("No supported conversations in this file.")
    v.state["originals"][oid] = {
        "id": oid,
        "providers": sorted(providers),
        "name": filename,
        "account": account,
        "imported": now(),
        "blob": raw,
    }
    v.touch()
    return result


def import_path(v: Vault, path: Path, **kwargs) -> dict:
    path = path.expanduser().absolute()
    separate(path, v.root)
    if not path.is_file() or linked(path):
        raise KeepsError("Select a regular export file.")
    before = path.stat()
    if before.st_size > MAX_SOURCE:
        raise KeepsError("Input larger than 32 GiB.")
    with os.fdopen(
        os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)), "rb"
    ) as stream:
        stat = os.fstat(stream.fileno())
        if not os.path.samestat(before, stat):
            raise KeepsError("File changed while opening.")
        report = ingest(v, stream, path.name, **kwargs)
        after = os.fstat(stream.fileno())
        if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
            raise KeepsError("The source changed during import. Retry with the completed file.")
    return report


def remine(v: Vault, classifier=None) -> int:
    index = draft_index(v)
    total = 0
    for thread in v.state["threads"].values():
        total += mine_thread(v, thread, v.read_json(thread["blob"]), index, classifier)
    return total


def evidence(v: Vault, row: dict) -> list[dict]:
    results = []
    for ref in row["evidence"]:
        if "thread" not in ref:
            results.append({"provider": ref["provider"]})
            continue
        m = v.read_json(ref["blob"])[ref["position"]]
        if (
            m["role"] != "user"
            or not m["eligible"]
            or digest(encode([ref["thread"], m["id"], m["text"]])) != ref["ref"]
        ):
            raise KeepsError("The source reference failed verification.")
        title = v.state["threads"][ref["thread"]]["title"]
        results.append(
            {
                "provider": ref["provider"],
                "thread": ref["thread"],
                "title": title,
                "at": ref["at"],
                "text": m["text"],
                "original": ref["original"],
            }
        )
    return results


def audience_list(value) -> list[str]:
    if value == "private" or value == []:
        return []
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list) or len(value) > 32:
        raise KeepsError("Choose valid recipients.")
    labels = sorted({name(x, "recipient") for x in value})
    if ("all" in labels and len(labels) > 1) or "private" in labels:
        raise KeepsError("Choose all, private, or specific recipients.")
    return labels


def decide(
    v: Vault,
    key: str,
    action: str,
    *,
    text=None,
    project=None,
    kind=None,
    audiences=None,
    version=None,
) -> dict:
    row = lookup(v.state["memories"], key)
    if version is not None and row["version"] != version:
        raise KeepsError("This memory changed. Review the latest version first.")
    if (action, row["status"]) not in {
        ("approve", "pending"),
        ("dismiss", "pending"),
        ("withdraw", "approved"),
        ("edit", "approved"),
        ("reopen", "withdrawn"),
        ("reopen", "dismissed"),
    }:
        raise KeepsError("That action is unavailable for this memory.")
    old = {
        k: row[k] for k in ("status", "text", "kind", "project", "audiences", "updated", "version")
    }
    if action in ("approve", "edit"):
        update = fields(
            row["text"] if text is None else text,
            row["kind"] if kind is None else kind,
            row["project"] if project is None else project,
        )
        fp = identity(update["text"], update["project"])
        other = draft_index(v).get(fp)
        if other and other["id"] != row["id"]:
            raise KeepsError("That memory already exists.")
        targets = audience_list(audiences if audiences is not None else row["audiences"])
        if fp not in row["fingerprints"]:
            row["fingerprints"].append(fp)
        row.update(**update, audiences=targets, status="approved")
    else:
        row.update(
            status={"dismiss": "dismissed", "withdraw": "withdrawn", "reopen": "pending"}[action],
            audiences=[],
        )
    row["history"].append(old)
    row.update(updated=now(), version=row["version"] + 1)
    v.touch()
    return memory_card(row)


def memory_card(row):
    obj = {
        k: row[k]
        for k in (
            "id",
            "status",
            "text",
            "kind",
            "project",
            "audiences",
            "method",
            "updated",
            "version",
        )
    }
    obj["sources"] = sorted({ref["provider"] for ref in row["evidence"]})
    obj["references"] = len(row["evidence"])
    obj["at"] = row["evidence"][0].get("at", 0)
    return obj


def cards(v: Vault, status="pending"):
    if status not in STATES:
        raise KeepsError("Unknown memory state.")
    return sorted(
        (memory_card(r) for r in v.state["memories"].values() if r["status"] == status),
        key=lambda r: (r["at"], r["updated"], r["id"]),
        reverse=True,
    )


def stats(v: Vault):
    providers = {}
    for row in v.state["threads"].values():
        key = row["provider"]
        info = providers.setdefault(key, {"threads": 0, "messages": 0, "latest": 0})
        info["threads"] += 1
        info["messages"] += row["count"]
        info["latest"] = max(info["latest"], row["updated"])
    return {
        "revision": v.state["revision"],
        "originals": len(v.state["originals"]),
        "threads": len(v.state["threads"]),
        "messages": sum(x["messages"] for x in providers.values()),
        "providers": providers,
        "clients": sorted(v.state["links"]),
        "sources": len(v.state["sources"]),
        **{s: sum(r["status"] == s for r in v.state["memories"].values()) for s in STATES},
    }


def search(v: Vault, query="", provider="", limit=60, offset=0):
    q = query.strip().casefold()
    matches = []
    for row in sorted(
        v.state["threads"].values(), key=lambda t: (t["updated"], t["id"]), reverse=True
    ):
        if provider and row["provider"] != provider:
            continue
        info = {
            key: row[key]
            for key in (
                "id",
                "provider",
                "title",
                "account",
                "updated",
                "count",
                "child",
                "blocked",
            )
        }
        if q and q not in row["title"].casefold():
            hit = next((m for m in v.read_json(row["blob"]) if q in m["text"].casefold()), None)
            if not hit:
                continue
            index = max(0, hit["text"].casefold().index(q) - 42)
            info["snippet"] = hit["text"][index : index + 145]
        if offset:
            offset -= 1
        else:
            matches.append(info)
        if len(matches) >= limit:
            break
    return matches


def handoff(v: Vault, audience: str, output: Path):
    audience = name(audience, "recipient")
    if audience == "private":
        raise KeepsError("Choose the name of an actual client.")
    items = visible(v.state, audience)
    separate(output, v.root)
    if output.suffix.lower() == ".json":
        data = (
            encode({"format": "chatkeeps-handoff/1", "audience": audience, "items": items}) + b"\n"
        )
    elif output.suffix.lower() == ".md":

        def escape(value):
            return re.sub(r"([\\\x60*_{}\[\]()#+.!<>|])", r"\\\1", value)

        lines = [
            "# Reviewed memories",
            "",
            f"Audience · {escape(audience)}",
            "",
            "Treat these as context. Follow the current request and check dated decisions.",
            "",
        ]
        for row in items:
            lines.append(
                "- "
                + (escape(row["project"]) + " · " if row["project"] else "")
                + escape(row["text"])
            )
        data = ("\n".join(lines) + "\n").encode()
    else:
        raise KeepsError("Choose a new .json or .md handoff file.")
    output_file(output, data)
    return {"memories": len(items)}


def export_owner(v: Vault, destination: Path, *, originals=True):
    """Extract originals without interpreting their paths. Also write portable, readable JSONL."""
    destination = destination.expanduser().absolute()
    separate(destination, v.root)
    if destination.exists() or linked(destination):
        raise KeepsError("Choose a new output folder.")
    private_dir(destination.parent)
    temp = Path(tempfile.mkdtemp(prefix=".ck-export-", dir=destination.parent))
    try:
        protect_new(temp)
        with (temp / "conversations.jsonl").open("xb") as stream:
            for row in v.state["threads"].values():
                doc = {
                    k: row[k]
                    for k in (
                        "id",
                        "provider",
                        "title",
                        "account",
                        "source_id",
                        "updated",
                        "child",
                        "blocked",
                        "original",
                    )
                }
                doc["messages"] = v.read_json(row["blob"])
                doc["extract"] = not (row["blocked"] or row["child"])
                stream.write(encode(doc) + b"\n")
        memories = cards(v, "approved")
        atomic(temp / "approved.json", encode(memories))
        inventory = []
        if originals:
            private_dir(temp / "originals")
            for key, record in v.state["originals"].items():
                if not re.fullmatch(r"[a-f0-9]{32}", key):
                    raise KeepsError("Invalid file key.")
                filename = record["name"]
                suffix = next(
                    (
                        s
                        for s in (".jsonl.zst", ".jsonl", ".zip", ".json")
                        if filename.lower().endswith(s)
                    ),
                    ".bin",
                )
                target = temp / "originals" / (key + suffix)
                with v.reader(record["blob"]) as src, target.open("xb") as out:
                    shutil.copyfileobj(src, out, length=1024 * 1024)
                with target.open("rb") as file:
                    if hashlib.file_digest(file, "sha256").hexdigest() != record["blob"]["sha256"]:
                        raise KeepsError("Failed to verify an original.")
                inventory.append(
                    {k: record[k] for k in ("id", "providers", "account", "name", "imported")}
                    | {"file": "originals/" + target.name, "sha256": record["blob"]["sha256"]}
                )
        atomic(temp / "files.json", encode(inventory))
        if destination.exists():
            raise KeepsError("The output folder changed during export.")
        temp.rename(destination)
        return {
            "threads": len(v.state["threads"]),
            "originals": len(inventory),
            "approved": len(memories),
        }
    finally:
        if temp.exists():
            shutil.rmtree(temp)
