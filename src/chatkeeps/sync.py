"""Explicit source selection and low-frequency local batching. No filesystem watcher."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from filelock import FileLock, Timeout

from . import adapters, backup, library, relay, sharing, web_reader
from .common import KeepsError, atomic, checked_bytes, digest, encode, name, separate, uid
from .platforms import linked
from .vault import Vault

DAY = 86400


def add_source(v: Vault, path: Path, provider: str, account: str) -> str:
    if provider not in adapters.PROVIDERS:
        raise KeepsError("Unsupported source.")
    path = path.expanduser().absolute()
    if linked(path) or not (path.is_dir() or path.is_file()):
        raise KeepsError("Choose a specific export folder, file or session directory.")
    path = path.resolve()
    separate(path, v.root)
    if v.root.is_relative_to(path):
        raise KeepsError("Choose a source outside the vault and its parent folders.")
    name(account, "account")
    for key, r in v.state["sources"].items():
        if (r["path"], r["provider"], r["account"]) == (str(path), provider, account):
            return key
    key = uid()
    v.state["sources"][key] = {
        "id": key,
        "path": str(path),
        "provider": provider,
        "account": account,
        "seen": {},
    }
    v.touch()
    return key


def remove_source(v: Vault, key: str):
    record = library.lookup(v.state["sources"], key)
    del v.state["sources"][record["id"]]
    v.touch()


def listing(v: Vault):
    return [
        {k: r[k] for k in ("id", "provider", "account", "path")} | {"indexed": len(r["seen"])}
        for r in v.state["sources"].values()
    ]


def files(path: Path, provider: str):
    if not path.exists() or linked(path) or path != path.resolve():
        raise KeepsError("Source missing or moved.")
    if path.is_file():
        yield path
        return
    logs = provider in adapters.LOG_PROVIDERS
    if logs:

        def failed(exc):
            raise exc

        for base, dirs, entries in os.walk(path, followlinks=False, onerror=failed):
            dirs[:] = [
                x
                for x in dirs
                if not x.startswith(".")
                and x not in ("tool-results", "node_modules")
                and not linked(Path(base) / x)
            ]
            for entry in sorted(entries):
                if entry.lower().endswith((".jsonl", ".jsonl.zst")) and not entry.startswith("."):
                    yield Path(base) / entry
    else:
        allowed = (".json", ".jsonl", ".zip") if provider == "generic" else (".zip", ".json")
        if provider == "memories":
            allowed = (".json",)
        for f in sorted(path.iterdir()):
            if f.name.lower().endswith(allowed) and not f.name.startswith("."):
                yield f


def fingerprint(f: Path):
    st = f.stat()
    return [st.st_size, st.st_mtime_ns, st.st_ino, st.st_ctime_ns]


def scan(v: Vault, *, classifier=None) -> dict:
    result = {
        "scanned": 0,
        "unchanged_files": 0,
        "files": 0,
        "duplicates": 0,
        "candidates": 0,
        "failed": 0,
        "new_threads": 0,
        "updated": 0,
    }
    errors = []
    with v.session():
        sources = listing(v)
        seen = {sid: r["seen"].copy() for sid, r in v.state["sources"].items()}

    def batch(entries):
        if not entries:
            return
        reports = []
        try:
            with v.session(write=True):
                for sid, f, key, stamp in entries:
                    src = v.state["sources"].get(sid)
                    if not src:
                        raise KeepsError("Source registration changed.")
                    if src["seen"].get(key) == stamp:
                        continue
                    if linked(f) or f.resolve() != f or not f.is_file() or stamp != fingerprint(f):
                        raise KeepsError("Source changed during scanning.")
                    reports.append(
                        library.import_path(
                            v,
                            f,
                            provider=src["provider"],
                            account=src["account"],
                            child="subagents" in f.parts,
                            classifier=classifier,
                        )
                    )
                    src["seen"][key] = stamp
                    v.touch()
        except (OSError, KeepsError):
            if len(entries) > 1:
                half = len(entries) // 2
                batch(entries[:half])
                batch(entries[half:])
            else:
                result["failed"] += 1
                errors.append({"source": entries[0][0], "file_id": entries[0][2][:10]})
            return
        for info in reports:
            for field in ("files", "candidates", "duplicates", "updated"):
                result[field] += info[field]
            result["new_threads"] += info["threads"]

    queued = []
    for src in sources:
        sid = src["id"]
        try:
            for f in files(Path(src["path"]), src["provider"]):
                if linked(f) or not f.is_file() or f.resolve() != f:
                    continue
                result["scanned"] += 1
                key = digest(str(f).encode("utf8", "surrogateescape"))
                stamp = fingerprint(f)
                if seen[sid].get(key) == stamp:
                    result["unchanged_files"] += 1
                    continue
                queued.append((sid, f, key, stamp))
                if len(queued) >= 24:
                    batch(queued)
                    queued = []
        except (KeepsError, OSError):
            result["failed"] += 1
            errors.append({"source": sid})
    batch(queued)
    return {**result, "errors": errors[:20]}


def window(root: Path):
    path = root / ".schedule.json"
    if not path.exists():
        return {"attempt": 0, "next_run": 0}
    try:
        data = json.loads(checked_bytes(path, 8192))
        attempt = int(data["attempt"])
        return {
            "attempt": attempt,
            "next_run": attempt + DAY,
            "outcome": data.get("outcome", "started"),
        }
    except (ValueError, TypeError, KeyError) as e:
        raise KeepsError("Invalid local schedule state.") from e


def sync(v: Vault, target: str | None, *, force=False, clock=None, classifier=None):
    """An explicit retry reserves a fresh window. A failure cannot trigger a retry storm."""
    tick = int(time.time()) if clock is None else int(clock)
    gate = v.root / ".schedule.json"
    lock = v.root / ".sync.lock"
    if linked(lock):
        raise KeepsError("Invalid lock path.")
    try:
        with FileLock(str(lock), timeout=0, mode=0o600):
            w = window(v.root)
            if not force and tick < w["next_run"]:
                return {"skipped": True, "next_run": w["next_run"], "connections": 0}

            def save(outcome):
                atomic(gate, encode({"attempt": tick, "outcome": outcome}))

            save("started")
            try:
                queue = sharing.collect(v)
                result = scan(v, classifier=classifier)
                try:
                    remote = relay.collect(v)
                except (KeepsError, OSError):
                    # A remote outage must not suppress the owner's encrypted backup.
                    remote = {"failed": True, "requests": None, "invalid": 0}
                try:
                    published = web_reader.publish(v)
                    if published["requests"]:
                        remote["published"] = published["count"]
                        if remote.get("requests") is not None:
                            remote["requests"] += published["requests"]
                except (KeepsError, OSError):
                    remote["failed"] = True
                receipt = backup.backup(v, target) if target else None
                outcome = (
                    "partial"
                    if result["failed"]
                    or queue["invalid"]
                    or remote.get("failed")
                    or remote["invalid"]
                    else "ok"
                )
                save(outcome)
                return {
                    "skipped": False,
                    "next_run": tick + DAY,
                    "outcome": outcome,
                    "local": result,
                    "proposals": queue,
                    "relay": remote,
                    "backup": receipt,
                    "connections": receipt["connections"] if receipt else 0,
                }
            except BaseException:
                save("interrupted")
                raise
    except Timeout as e:
        raise KeepsError("A sync is already running.") from e
