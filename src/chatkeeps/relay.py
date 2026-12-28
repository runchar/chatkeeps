"""One-way remote proposal delivery. Only the owner holds the receiving private key."""

from __future__ import annotations

import base64
import http.client
import json
import re
import secrets
import ssl
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

from nacl.exceptions import CryptoError
from nacl.public import PrivateKey, PublicKey, SealedBox

from . import extract, library
from .common import KeepsError, atomic, digest, encode, name, now, private_dir, separate, uid
from .vault import Vault, b64, un64

FORMAT = "chatkeeps-relay/1"
LIMIT = 200
BATCH = 64
MAX_REPLY = 512 * 1024
IDENTIFIER = re.compile(r"[a-f0-9]{24}")
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
SAFE_PATH = re.compile(r"(?:/[a-zA-Z0-9_-]{1,48}){0,4}/mcp")


def endpoint(value: str):
    try:
        address = urlsplit(value)
        port = address.port
    except (TypeError, ValueError, AttributeError) as exc:
        raise KeepsError("Invalid relay endpoint.") from exc
    if (
        not isinstance(value, str)
        or not value.isascii()
        or value != address.geturl()
        or not address.hostname
        or not HOST.fullmatch(address.hostname)
        or address.username is not None
        or address.password is not None
        or address.netloc != address.hostname + (f":{port}" if port else "")
        or address.query
        or address.fragment
        or not SAFE_PATH.fullmatch(address.path)
        or (
            address.scheme != "https"
            and not (address.scheme == "http" and address.hostname == "127.0.0.1")
        )
    ):
        raise KeepsError(
            "Use a lowercase HTTPS host and a path ending with /mcp. Loopback tests may use http://127.0.0.1."
        )
    return address


def credentials(owner: dict):
    """Rotate both bearer tokens while retaining the receiving key and outstanding queue."""
    submit = secrets.token_urlsafe(36)
    collect = secrets.token_urlsafe(36)
    receiver = {
        "format": FORMAT,
        "url": owner["url"],
        "id": owner["id"],
        "public_key": b64(bytes(PrivateKey(un64(owner["private_key"])).public_key)),
        "submit_hash": digest(submit.encode()),
        "collect_hash": digest(collect.encode()),
    }
    return {**owner, "collect_token": collect}, receiver, submit


def pair(url: str, label: str):
    endpoint(url)
    return credentials(
        {
            "id": uid(),
            "url": url,
            "label": name(label, "source name"),
            "private_key": b64(bytes(PrivateKey.generate())),
        }
    )


def prepare(v: Vault, url: str, label: str, destination: Path, *, rotate=False):
    separate(destination, v.root)
    if rotate:
        if not v.state.get("relay"):
            raise KeepsError("Create the relay first.")
        owner, receiver, submit = credentials(v.state["relay"])
    else:
        if v.state.get("relay"):
            raise KeepsError("This vault already has a relay. Use rotate to renew its credentials.")
        owner, receiver, submit = pair(url, label)
    destination = private_dir(destination, new=True)
    atomic(destination / "receiver.json", encode(receiver), exclusive=True)
    atomic(destination / "submit.ckkey", submit.encode() + b"\n", exclusive=True)
    owner["setup_dir"] = str(destination)
    v.state["relay"] = owner
    v.touch()
    return {
        "url": owner["url"],
        "source": owner["label"],
        "server_configuration": str(destination / "receiver.json"),
        "private_client_key": str(destination / "submit.ckkey"),
        "next": "Copy only receiver.json to the host, then start the receiver. Keep submit.ckkey private.",
    }


def describe(v: Vault):
    owner = v.state.get("relay")
    return (
        {"enabled": False}
        if not owner
        else {
            "enabled": not owner.get("paused"),
            "paused": bool(owner.get("paused")),
            "url": owner["url"],
            "source": owner["label"],
            "access": "proposals and selected summaries"
            if owner.get("reader")
            else "proposals only",
            **({"web_recipient": owner["reader"]["audience"]} if owner.get("reader") else {}),
        }
    )


def active(v: Vault):
    owner = v.state.get("relay")
    if not owner:
        raise KeepsError("Create the relay first.")
    return owner


def pause(v: Vault, paused: bool):
    owner = active(v)
    if bool(owner.get("paused")) != paused:
        owner["paused"] = paused
        v.touch()
    return describe(v)


def draft(text: str, kind: str = "preference", project: str = "") -> dict:
    if not isinstance(text, str) or not isinstance(project, str) or not isinstance(kind, str):
        raise KeepsError("A short summary, type and optional project are required.")
    if len(text) > 320 or len(project) > 56:
        raise KeepsError("Keep the summary within 320 characters and the project within 56.")
    for field in (text, project):
        normalized = unicodedata.normalize("NFKC", field)
        if any(
            unicodedata.category(c).startswith("C") or c in "\u2028\u2029" for c in normalized
        ) or any(
            test.search(normalized)
            for test in (extract.RISK, extract.PRIVATE, extract.CANCEL, extract.QUOTED)
        ):
            raise KeepsError(
                "Send only one non-sensitive, durable summary without quotes, credentials or links."
            )
    return library.fields(text, kind, project)


def seal(public_key: bytes, receiver_id: str, item: dict) -> tuple[str, bytes]:
    key = uid()
    payload = {"id": key, "receiver": receiver_id, "created": now(), "draft": draft(**item)}
    return key, SealedBox(PublicKey(public_key)).encrypt(encode(payload))


def open_packet(owner: dict, key: str, token: str) -> dict:
    try:
        if not IDENTIFIER.fullmatch(key) or not isinstance(token, str) or len(token) > 8192:
            raise ValueError
        raw = base64.b64decode(token, validate=True)
        item = json.loads(SealedBox(PrivateKey(un64(owner["private_key"]))).decrypt(raw))
        if item["id"] != key or item["receiver"] != owner["id"]:
            raise ValueError
        return draft(**item["draft"])
    except (AttributeError, TypeError, ValueError, KeyError, RecursionError, CryptoError) as exc:
        raise KeepsError("Invalid sealed proposal.") from exc


def exchange(owner: dict, operation: str, ids=None) -> dict:
    """Direct HTTPS only. Never forward owner credentials through redirects or environment proxies."""
    location = endpoint(owner["url"])
    kwargs = {"host": location.hostname, "port": location.port, "timeout": 15}
    if location.scheme == "https":
        import certifi

        conn = http.client.HTTPSConnection(
            **kwargs, context=ssl.create_default_context(cafile=certifi.where())
        )
    else:
        conn = http.client.HTTPConnection(**kwargs)
    try:
        message = {"operation": operation, "receiver": owner["id"]}
        if ids is not None:
            message["ids"] = ids
        conn.request(
            "POST",
            location.path + "/inbox",
            body=encode(message),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + owner["collect_token"],
                "Accept": "application/json",
                "Cache-Control": "no-store",
            },
        )
        response = conn.getresponse()
        if (
            response.status != 200
            or response.getheader("Content-Type", "").split(";")[0] != "application/json"
        ):
            raise KeepsError("The receiver declined access or the HTTPS path is incorrect.")
        raw = response.read(MAX_REPLY + 1)
        if len(raw) > MAX_REPLY:
            raise ValueError
        result = json.loads(raw)
        if not isinstance(result, dict) or result.get("receiver") != owner["id"]:
            raise ValueError
        return result
    except (OSError, ValueError, RecursionError, http.client.HTTPException) as exc:
        raise KeepsError(
            "Remote inbox unavailable. Retry after checking the connection and server."
        ) from exc
    finally:
        conn.close()


def receive(owner: dict, accept) -> dict:
    """Commit first, acknowledge second. A failed acknowledgment can be safely repeated."""
    response = exchange(owner, "pending")
    packets = response.get("items")
    if not isinstance(packets, dict) or len(packets) > BATCH:
        raise KeepsError("Unexpected inbox response.")
    records = {}
    invalid = 0
    for key, packet in packets.items():
        try:
            records[key] = open_packet(owner, key, packet)
        except KeepsError:
            invalid += 1
    added = 0
    if records:
        added = accept(records)
        reply = exchange(owner, "ack", list(records))
        if not reply.get("ok"):
            raise KeepsError("Saved locally. Retry later to complete the delivery receipt.")
    return {
        "queued": added,
        "duplicates": len(records) - added,
        "invalid": invalid,
        "requests": 1 + int(bool(records)),
        "more": response.get("more") is True,
    }


def collect(v: Vault) -> dict:
    with v.session():
        owner = v.state.get("relay")
    if not owner or owner.get("paused"):
        return {"queued": 0, "invalid": 0, "requests": 0}

    def accept(records):
        with v.session(write=True):
            if v.state.get("relay") != owner:
                raise KeepsError("Relay settings changed. Retry collection.")
            index = library.draft_index(v)
            return sum(
                library.enqueue(
                    v,
                    index,
                    {**item, "method": "proposal"},
                    {"provider": "MCP · " + owner["label"], "receipt": key, "at": int(time.time())},
                )
                for key, item in records.items()
            )

    return receive(owner, accept)


def confirm_device(config: Path, key_file: Path, code: str, scope: str):
    """Target only the owner's locally configured receiver and exactly the requested scopes."""
    from urllib.parse import urlencode

    import certifi

    from .common import checked_bytes
    from .platforms import check_private
    from .relay_server import receiver
    from .web_reader import SCOPE as READ

    scopes = scope.split()
    if (
        not re.fullmatch(r"[A-F0-9]{4}(?:-[A-F0-9]{4}){3}", code)
        or not set(scopes).issubset({"offline_access", "chatkeeps.propose", READ})
        or not set(scopes).intersection({"chatkeeps.propose", READ})
        or len(set(scopes)) != len(scopes)
    ):
        raise KeepsError("Verify the pairing code and exact scopes on your own authorization page.")
    config = config.expanduser()
    key_file = key_file.expanduser()
    check_private(config)
    check_private(key_file)
    cfg = receiver(config)
    location = endpoint(cfg["url"])
    key = checked_bytes(key_file, 64).strip()
    if location.scheme != "https" or not re.fullmatch(rb"[a-zA-Z0-9_-]{48}", key):
        raise KeepsError("Use the owner's HTTPS receiver and paired credential.")
    expected = cfg["submit_hash"]
    if READ in scopes:
        reader = key_file.parent / "reader.json"
        check_private(reader)
        try:
            info = json.loads(checked_bytes(reader, 4096))
            if info["receiver"] != cfg["id"] or not isinstance(info["consent_hash"], str):
                raise ValueError
            expected = info["consent_hash"]
        except (ValueError, KeyError, TypeError) as exc:
            raise KeepsError(
                "Check that both setup directories belong to the same receiver."
            ) from exc
    if not secrets.compare_digest(digest(key), expected):
        raise KeepsError("Use the correct pairing credential for the requested scopes.")
    connection = http.client.HTTPSConnection(
        location.hostname,
        location.port,
        timeout=15,
        context=ssl.create_default_context(cafile=certifi.where()),
    )
    try:
        connection.request(
            "POST",
            location.path + "/auth/pair",
            body=urlencode({"scope": " ".join(scopes), "pairing": code}).encode(),
            headers={
                "Authorization": "Bearer " + key.decode("ascii"),
                "Content-Type": "application/x-www-form-urlencoded",
                "Cache-Control": "no-store",
            },
        )
        reply = connection.getresponse()
        if (
            reply.status != 200
            or reply.getheader("Content-Type", "").split(";")[0] != "application/json"
            or json.loads(reply.read(1025)) != {"ready": True, "scope": sorted(scopes)}
        ):
            raise KeepsError(
                "Check the device code and permissions, or reconnect to get a fresh code."
            )
        return {
            "ready": True,
            "scope": sorted(scopes),
            "next": "Select Finish pairing in the original browser tab.",
        }
    except (http.client.HTTPException, OSError, ValueError, RecursionError) as exc:
        raise KeepsError(
            "Device confirmation failed. Start again from the ChatGPT connection."
        ) from exc
    finally:
        connection.close()
