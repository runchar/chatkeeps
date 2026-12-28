"""Independent client capabilities. A client never receives an owner or inbox decryption key."""

from __future__ import annotations

import json
import re
import secrets
from pathlib import Path

from nacl.exceptions import CryptoError
from nacl.public import PrivateKey, PublicKey, SealedBox
from nacl.secret import SecretBox

from . import library
from .common import (
    KeepsError,
    atomic,
    checked_bytes,
    digest,
    encode,
    name,
    output_file,
    separate,
    uid,
)
from .platforms import check_private, linked
from .vault import HEAD, Vault, b64, read_head, un64

CLIENT_FORMAT = "chatkeeps-client/1"


def connect(v: Vault, label: str, destination: Path, *, proposals: bool = False):
    label = name(label, "client name")
    if label in ("private", "all"):
        raise KeepsError("Use a specific client name.")
    if label == (v.state.get("relay") or {}).get("reader", {}).get("audience"):
        raise KeepsError("Choose a distinct name for this local client.")
    if label in v.state["links"]:
        raise KeepsError("This name is in use. Revoke it before relinking.")
    separate(destination, v.root)
    if destination.suffix.lower() != ".ckclient":
        raise KeepsError("Use a .ckclient file outside the vault.")
    record = {
        "id": uid(),
        "key": b64(secrets.token_bytes(SecretBox.KEY_SIZE)),
        "proposals": proposals,
    }
    client = {**record, "format": CLIENT_FORMAT, "vault": v.state["vault"], "root": str(v.root)}
    if proposals:
        client["inbox"] = b64(bytes(PrivateKey(un64(v.state["proposal_key"])).public_key))
    output_file(destination, encode(client))
    v.state["links"][label] = record
    v.touch()


def revoke(v: Vault, label: str):
    if label not in v.state["links"]:
        raise KeepsError("Unknown client.")
    del v.state["links"][label]
    # A future client with the same nickname gets no old label-specific grants.
    for row in v.state["memories"].values():
        if label in row["audiences"]:
            library.decide(
                v, row["id"], "edit", audiences=[x for x in row["audiences"] if x != label]
            )
    v.touch()


def capability(path: Path) -> dict:
    try:
        check_private(path)
        data = json.loads(checked_bytes(path, 8192))
        if data["format"] != CLIENT_FORMAT or not re.fullmatch("[a-f0-9]{24}", data["id"]):
            raise KeepsError("Choose a ChatKeeps client file.")
        if not Path(data["root"]).is_absolute():
            raise KeepsError("Invalid client path.")
        return data
    except (KeyError, ValueError, OSError, TypeError) as exc:
        raise KeepsError("Could not read the client file.") from exc


def shared_rows(client: dict) -> list:
    head = read_head(Path(client["root"]) / HEAD)
    try:
        if client["vault"] != head["vault"] or client["id"] not in head["feeds"]:
            raise KeepsError("This client is no longer linked.")
        raw = un64(head["feeds"][client["id"]])
        data = json.loads(SecretBox(un64(client["key"])).decrypt(raw))
        if data["id"] != client["id"] or data["vault"] != client["vault"]:
            raise KeepsError("Unexpected memory feed.")
        return [
            {k: row[k] for k in ("id", "text", "project", "kind", "updated")}
            for row in data["items"]
        ]
    except (TypeError, CryptoError, ValueError, KeyError) as exc:
        raise KeepsError("Cannot authenticate the shared feed.") from exc


def submit(client: dict, text: str, kind="preference", project="") -> str:
    if not client.get("proposals"):
        raise KeepsError("This client is read-only.")
    shared_rows(client)
    item = library.fields(text, kind, project)
    root = Path(client["root"]) / "inbox"
    if linked(root) or not root.is_dir() or sum(1 for _ in root.iterdir()) >= 256:
        raise KeepsError("The owner's queue needs attention.")
    identifier = uid()
    packet = SecretBox(un64(client["key"])).encrypt(encode({"id": identifier, **item}))
    sealed = SealedBox(PublicKey(un64(client["inbox"]))).encrypt(
        encode({"client": client["id"], "packet": b64(packet)})
    )
    atomic(root / (identifier + ".pending"), sealed, exclusive=True)
    return identifier


def collect(v: Vault) -> dict:
    """Consume only authenticated suggestions, after committing the new state."""
    saved = []
    invalid = added = 0
    folder = v.root / "inbox"
    if not folder.exists():
        return {"queued": 0, "invalid": 0}
    if linked(folder):
        raise KeepsError("Invalid inbox path.")
    with v.session(write=True):
        opener = SealedBox(PrivateKey(un64(v.state["proposal_key"])))
        links = {r["id"]: (label, r) for label, r in v.state["links"].items() if r.get("proposals")}
        index = library.draft_index(v)
        for path in sorted(folder.glob("*.pending"))[:256]:
            try:
                raw = checked_bytes(path, 16384)
                env = json.loads(opener.decrypt(raw))
                label, link = links[env["client"]]
                item = json.loads(SecretBox(un64(link["key"])).decrypt(un64(env["packet"])))
                if item["id"] != path.stem:
                    raise ValueError
                prepared = library.fields(item["text"], item["kind"], item["project"])
                added += library.enqueue(
                    v, index, dict(prepared, method="proposal"), {"provider": "MCP · " + label}
                )
                saved.append((path, digest(raw)))
            except (ValueError, TypeError, KeyError, AttributeError, CryptoError, KeepsError):
                invalid += 1
    for path, expected in saved:
        try:
            if digest(checked_bytes(path, 16384)) == expected:
                path.unlink(missing_ok=True)
        except (OSError, KeepsError):
            pass
    return {"queued": added, "invalid": invalid}
