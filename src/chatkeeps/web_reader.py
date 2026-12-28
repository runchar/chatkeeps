"""Optional owner-published, per-recipient summaries for ChatGPT. No archive capability."""

from __future__ import annotations

import http.client
import json
import re
import secrets
import ssl
import time
import unicodedata
from pathlib import Path

from filelock import FileLock
from nacl.exceptions import CryptoError
from nacl.secret import SecretBox

from . import extract, library, relay
from .common import (
    KeepsError,
    atomic,
    checked_bytes,
    clean_id,
    digest,
    encode,
    now,
    private_dir,
    separate,
)
from .platforms import linked
from .vault import b64, un64

SCOPE = "chatkeeps.read"
FORMAT = "chatkeeps-web-view/1"
MAX_BODY = 32768
MAX_ITEMS = 256
EMPTY = digest(encode([]))


def pairing(receiver):
    """Create new capabilities independent of inbox submission and collection."""
    key = b64(secrets.token_bytes(SecretBox.KEY_SIZE))
    publish, consent = (secrets.token_urlsafe(36) for _ in range(2))
    config = dict(
        format=FORMAT,
        receiver=receiver,
        key=key,
        publish_hash=digest(publish.encode()),
        consent_hash=digest(consent.encode()),
    )
    return dict(key=key, publish=publish, sent=EMPTY), config, consent


def prepare(v, destination):
    separate(destination, v.root)
    owner = relay.active(v)
    if owner.get("reader"):
        raise KeepsError("A reader is already configured.")
    if relay.endpoint(owner["url"]).scheme != "https":
        raise KeepsError("Use an HTTPS relay for the ChatGPT reader.")
    profile, cfg, key = pairing(owner["id"])
    label = "chatgpt-web-" + secrets.token_hex(5)
    if label in v.state["links"] or any(
        label in row["audiences"] for row in v.state["memories"].values()
    ):
        raise KeepsError("Choose a fresh recipient. Retry setup.")
    folder = private_dir(destination, new=True)
    atomic(folder / "reader.json", encode(cfg), exclusive=True)
    atomic(folder / "read.ckkey", key.encode() + b"\n", exclusive=True)
    profile["audience"] = label
    owner["reader"] = profile
    v.touch()
    return {"recipient": label, "directory": str(folder), "count": 0}


# Apply these distinctions only to the already reviewed web view. Discovery
# and automated proposals still use the full conservative filters.
_CITATION = re.compile(
    r"(?i)(?<![A-Za-z0-9_])arxiv: ?[0-9]{2}(?:0[1-9]|1[0-2])\.[0-9]{4,5}"
    r"(?:v[1-9][0-9]{0,2})?(?![a-z0-9_]|[.\s-]+[0-9])"
)
_PROTOCOL = re.compile(r"(?i)(?<!\S)SSH(?=\.(?:\s|$)|[。！？!?])")
_KEY_CATEGORY = re.compile(
    r"(?<=[、,])密钥(?=[和与及][\u4e00-\u9fff]{1,16}(?:权限|管理|保护|保管)(?:[\s,。、.;]|$))"
)


def _restricted(value: str) -> bool:
    # Inspect a working copy only. Keep the original text and all other risk
    # matches, including any opt-out that precedes a benign expression.
    normalized = unicodedata.normalize("NFKC", value)
    wording = re.sub(r"(?<!部)分别(?=归档)", "各自", normalized)
    if extract.PRIVATE.search(wording):
        return True
    for reference in (_CITATION, _PROTOCOL, _KEY_CATEGORY):
        normalized = reference.sub(" ", normalized)
    return bool(extract.RISK.search(normalized))


def summary(row):
    item = library.fields(row["text"], row["kind"], row["project"])
    for value in (item["text"], item["project"]):
        if _restricted(value):
            raise KeepsError("Use short, non-sensitive summaries for ChatGPT.")
    return item


def project(rows, label):
    """Project only the explicitly approved audience. A local 'all' grant never counts."""
    return [
        summary(row)
        for row in rows
        if row.get("status") == "approved" and label in row["audiences"]
    ]


def packet(receiver, key, serial, items):
    if len(items) > MAX_ITEMS:
        raise KeepsError("The ChatGPT recipient has too many summaries. Shorten the selection.")
    source = dict(format=FORMAT, receiver=receiver, serial=serial, items=items)
    data = encode({"sealed": b64(SecretBox(un64(key)).encrypt(encode(source)))})
    if len(data) > MAX_BODY:
        raise KeepsError("The ChatGPT view exceeds 32 KiB. Shorten the selection and sync again.")
    return data


def upload(url, token, data):
    """Use a direct TLS connection. Only the distinct publisher key authorizes replacement."""
    import certifi

    loc = relay.endpoint(url)
    if loc.scheme != "https":
        raise KeepsError("Publish only over HTTPS.")
    conn = http.client.HTTPSConnection(
        loc.hostname,
        loc.port,
        timeout=15,
        context=ssl.create_default_context(cafile=certifi.where()),
    )
    try:
        conn.request(
            "POST",
            loc.path + "/publish",
            body=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + token,
                "Cache-Control": "no-store",
            },
        )
        res = conn.getresponse()
        if (
            res.status != 200
            or res.getheader("Content-Type", "").split(";")[0] != "application/json"
        ):
            raise KeepsError("Web publication failed. The previous remote view may remain visible.")
        obj = json.loads(res.read(1025))
        if not isinstance(obj, dict):
            raise ValueError
        return obj
    except (OSError, ValueError, RecursionError, http.client.HTTPException) as exc:
        raise KeepsError("Web publication was not confirmed. Retry sync to apply changes.") from exc
    finally:
        conn.close()


def publish(v, *, force=False):
    """Persist the attempt before I/O. An ambiguous response must not suppress a withdrawal."""
    with v.session(write=True):
        owner = v.state.get("relay") or {}
        reader = owner.get("reader")
        if not reader or (owner.get("paused") and not force):
            return {"requests": 0}
        rows = project(v.state["memories"].values(), reader["audience"])
        stamp = digest(encode(rows))
        if not force and reader.get("sent") == stamp and not reader.get("pending"):
            return {"requests": 0, "count": len(rows)}
        serial = max(time.time_ns(), reader.get("serial", 0) + 1)
        data = packet(owner["id"], reader["key"], serial, rows)
        reader.update(pending=True, serial=serial)
        v.touch()
        url, token = owner["url"], reader["publish"]
    receipt = upload(url, token, data)
    if receipt != {"serial": serial, "count": len(rows), "digest": digest(data)}:
        raise KeepsError("Missing web receipt. Retry publishing this view.")
    with v.session(write=True):
        current = relay.active(v).get("reader", {})
        if current.get("serial") == serial and current.get("publish") == token:
            current.update(pending=False, sent=stamp, checked=now())
            v.touch()
    return {"requests": 1, "count": len(rows)}


def norm(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def search(rows, project_name, query):
    """Exact project filter or literal topic search, with bounded results and no enumeration."""
    if (
        not isinstance(query, str)
        or not isinstance(project_name, str)
        or len(query) > 96
        or len(project_name) > 64
    ):
        raise KeepsError("Use one short topic and an optional exact project name.")
    p, q = norm(project_name), norm(query)
    hits = []
    for item in reversed(rows):
        project_key, text = norm(item["project"]), norm(item["text"])
        if p:
            if p != project_key:
                continue
        elif project_key and not (q and (q == project_key or project_key in q)):
            continue
        rank = int(bool(q and q in text))
        if not p and not project_key and q and not rank:
            continue
        hits.append((rank, item))
    return [row for rank, row in sorted(hits, key=lambda pair: -pair[0])[:8]]


class Reader:
    """Host-readable encrypted projection. This key opens only the dedicated web view."""

    def __init__(self, file: Path, cfg, directory):
        try:
            data = json.loads(checked_bytes(file, 4096))
            if (
                set(data) != {"format", "receiver", "key", "publish_hash", "consent_hash"}
                or data["format"] != FORMAT
                or data["receiver"] != cfg["id"]
                or len(
                    {
                        clean_id(data["publish_hash"]),
                        clean_id(data["consent_hash"]),
                        cfg["submit_hash"],
                        cfg["collect_hash"],
                    }
                )
                != 4
            ):
                raise ValueError
            self.box = SecretBox(un64(data["key"]))
            self.receiver = cfg["id"]
            self.publish_hash = data["publish_hash"]
            self.consent_hash = data["consent_hash"]
            self.file = directory / "web-view.sealed"
            self.lock = directory / ".view.lock"
            self.activity = directory / ".read-counts.json"
        except (OSError, KeyError, TypeError, ValueError, KeepsError) as exc:
            raise KeepsError("Check reader.json and the paired inbox.") from exc

    def unpack(self, data):
        try:
            outer = json.loads(data)
            if set(outer) != {"sealed"} or encode(outer) != data or len(data) > MAX_BODY:
                raise ValueError
            view = json.loads(self.box.decrypt(un64(outer["sealed"])))
            if (
                set(view) != {"format", "receiver", "serial", "items"}
                or view["format"] != FORMAT
                or view["receiver"] != self.receiver
                or type(view["serial"]) is not int
                or not 0 < view["serial"] < 2**63
                or not isinstance(view["items"], list)
                or len(view["items"]) > MAX_ITEMS
                or any(summary(row) != row for row in view["items"])
            ):
                raise ValueError
            return view
        except (
            TypeError,
            AttributeError,
            ValueError,
            KeyError,
            CryptoError,
            RecursionError,
            KeepsError,
        ) as exc:
            raise KeepsError("Invalid web view.") from exc

    def _lock(self):
        if any(linked(path) for path in (self.file, self.file.parent, self.activity, self.lock)):
            raise KeepsError("Check the web view directory.")
        return FileLock(str(self.lock), timeout=2, mode=0o600)

    def replace(self, data):
        view = self.unpack(data)
        with self._lock():
            if self.file.exists():
                before = checked_bytes(self.file, MAX_BODY)
                if self.unpack(before)["serial"] >= view["serial"] and before != data:
                    raise KeepsError("The web view has already advanced.")
            atomic(self.file, data)
        return {"count": len(view["items"]), "serial": view["serial"], "digest": digest(data)}

    def lookup(self, project_name, query):
        with self._lock():
            view = (
                self.unpack(checked_bytes(self.file, MAX_BODY))
                if self.file.exists()
                else {"items": [], "serial": 0}
            )
            rows = search(view["items"], project_name, query)
            # Aggregate diagnostics have no query, IP, text, recipient identity or project.
            try:
                counts = (
                    json.loads(checked_bytes(self.activity, 1024)) if self.activity.exists() else {}
                )
                atomic(
                    self.activity,
                    encode(
                        dict(
                            at=now(),
                            calls=int(counts.get("calls", 0)) + 1,
                            hits=int(counts.get("hits", 0)) + int(bool(rows)),
                            returned=len(rows),
                            serial=view["serial"],
                        )
                    ),
                )
            except (OSError, KeepsError, ValueError, TypeError, AttributeError):
                pass
        return rows


def decide(v, key, action, **params):
    """Publish changes to explicit web recipients immediately, retry later on connection loss."""
    with v.session(write=True):
        owner = v.state.get("relay") or {}
        reader = owner.get("reader", {})
        old = library.lookup(v.state["memories"], key)
        was_visible = reader.get("audience") in old["audiences"]
        result = library.decide(v, key, action, **params)
        visible = reader.get("audience") in result["audiences"]
        if visible:
            # Refuse an unsuitable or oversized selection before committing the local change.
            rows = project(v.state["memories"].values(), reader["audience"])
            packet(owner["id"], reader["key"], 2**63 - 1, rows)
        paused = owner.get("paused")
    if was_visible or visible:
        if paused:
            result["web"] = {"pending": True}
        else:
            try:
                result["web"] = publish(v)
            except (KeepsError, OSError):
                result["web"] = {"pending": True}
    return result
