"""Single-writer, authenticated storage with one atomic commit point.

Plaintext hashes and object order are private. A public object name is the
digest of randomized ciphertext. A changed file reuses its unchanged blocks.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import secrets
import threading
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO

from filelock import FileLock, Timeout
from nacl import pwhash, utils
from nacl.exceptions import CryptoError
from nacl.public import PrivateKey
from nacl.secret import SecretBox

from .common import (
    KeepsError,
    atomic,
    checked_bytes,
    clean_id,
    digest,
    encode,
    now,
    private_dir,
    uid,
)
from .platforms import linked

FORMAT = "chatkeeps/1"
BLOCK = 4 * 1024 * 1024
MAX_HEAD = 128 * 1024 * 1024
MAX_INDEX = 256 * 1024 * 1024
MAX_SOURCE = 32 * 1024**3
HEAD = "HEAD.ck"
MAGIC = b"chatkeeps-object-v1\x00"


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def un64(text: str) -> bytes:
    return base64.b64decode(text, validate=True)


def password_box(passphrase: bytes, salt: bytes) -> SecretBox:
    kdf = pwhash.argon2id
    return SecretBox(
        kdf.kdf(SecretBox.KEY_SIZE, passphrase, salt, opslimit=3, memlimit=64 * 1024**2)
    )


def read_head(path: Path) -> dict:
    try:
        doc = json.loads(checked_bytes(path, MAX_HEAD))
        if not isinstance(doc, dict) or doc.get("format") != FORMAT:
            raise KeepsError("Unrecognized vault format. Check the selected location or version.")
        return doc
    except (ValueError, TypeError) as e:
        raise KeepsError("Invalid vault header.") from e


def decrypt_limited(raw: bytes, limit: int) -> bytes:
    try:
        inflater = zlib.decompressobj()
        data = inflater.decompress(raw, limit + 1)
        if len(data) > limit or not inflater.eof or inflater.unused_data:
            raise KeepsError("Invalid compressed record.")
        return data
    except zlib.error as e:
        raise KeepsError("Invalid compressed data.") from e


def object_path(root: Path, ref: str) -> Path:
    clean_id(ref)
    path = root / "objects" / ref[:2] / ref
    if linked(path) or linked(path.parent) or linked(root / "objects"):
        raise KeepsError("Linked object path.")
    return path


def visible(state: dict, audience: str) -> list[dict]:
    """The sole projection used both by exports and by the per-client encrypted feed."""
    out = []
    for row in state["memories"].values():
        if row["status"] != "approved" or not ({"all", audience} & set(row["audiences"])):
            continue
        out.append({k: row[k] for k in ("id", "text", "kind", "project", "updated")})
    return sorted(out, key=lambda x: (x["updated"], x["id"]), reverse=True)


class Vault:
    def __init__(self, root: Path, box: SecretBox, head: dict):
        self.root = root
        self.box = box
        self.header = head
        self.state: dict = {}
        self.guard = threading.RLock()
        self._dirty = False
        self._writing = False
        self._created: list[Path] = []
        self._load(head)

    @classmethod
    def create(cls, root: Path, passphrase: bytes) -> Vault:
        if not 12 <= len(passphrase) <= 1024:
            raise KeepsError("Use a passphrase of 12 to 1024 UTF-8 bytes. Keep it separately.")
        root = private_dir(root, new=True)
        private_dir(root / "objects")
        private_dir(root / "inbox")
        salt = utils.random(pwhash.argon2id.SALTBYTES)
        raw = utils.random(SecretBox.KEY_SIZE)
        head = {
            "format": FORMAT,
            "vault": uid(),
            "salt": b64(salt),
            "key": b64(password_box(passphrase, salt).encrypt(raw)),
            "feeds": {},
        }
        box = SecretBox(raw)
        state = {
            "format": FORMAT,
            "vault": head["vault"],
            "created": now(),
            "revision": 0,
            "blocks": {},
            "originals": {},
            "threads": {},
            "memories": {},
            "links": {},
            "sources": {},
            "proposal_key": b64(bytes(PrivateKey.generate())),
        }
        head["catalog"] = b64(box.encrypt(zlib.compress(encode(state))))
        atomic(root / HEAD, encode(head), exclusive=True)
        return cls(root, box, head)

    @classmethod
    def unlock(cls, root: Path, passphrase: bytes, *, snapshot: Path | None = None) -> Vault:
        root = root.expanduser()
        if linked(root):
            raise KeepsError("Choose the actual vault folder.")
        root = root.resolve()
        head = read_head(snapshot or root / HEAD)
        try:
            box = SecretBox(password_box(passphrase, un64(head["salt"])).decrypt(un64(head["key"])))
        except (KeyError, ValueError, TypeError, CryptoError) as e:
            raise KeepsError("Could not unlock. Check the passphrase and the vault header.") from e
        return cls(root, box, head)

    def _load(self, head):
        try:
            state = json.loads(decrypt_limited(self.box.decrypt(un64(head["catalog"])), MAX_INDEX))
            if state["format"] != FORMAT or state["vault"] != head["vault"]:
                raise KeepsError("The index does not belong to this vault.")
            self.header, self.state = head, state
            self._dirty = False
        except (KeyError, ValueError, TypeError, CryptoError) as e:
            raise KeepsError("Cannot authenticate the encrypted catalog.") from e

    @contextmanager
    def session(self, *, write: bool = False) -> Iterator[Vault]:
        """Reread after locking, including for a long-running local review server."""
        with self.guard:
            if self._writing:
                raise KeepsError("Nested transaction.")
            lock = self.root / ".lock"
            if linked(lock):
                raise KeepsError("Invalid lock path.")
            try:
                with FileLock(str(lock), timeout=20, mode=0o600):
                    self._load(read_head(self.root / HEAD))
                    previous = self.header
                    self._created = []
                    self._writing = write
                    try:
                        yield self
                        if self._dirty:
                            self._commit()
                    except BaseException:
                        # Never unlink a chunk referenced by a successfully published HEAD.
                        current = read_head(self.root / HEAD)
                        if current == previous:
                            for item in self._created:
                                item.unlink(missing_ok=True)
                        self._load(current)
                        raise
                    finally:
                        self._created = []
                        self._writing = False
            except Timeout as e:
                raise KeepsError(
                    "Vault busy. Finish the current import or backup and retry."
                ) from e

    def touch(self) -> None:
        if not self._writing:
            raise KeepsError("Write outside a transaction.")
        self._dirty = True

    def _commit(self) -> None:
        self.state["revision"] += 1
        data = encode(self.state)
        if len(data) > MAX_INDEX:
            raise KeepsError("Catalog too large. Use a separate vault for further sources.")
        feeds = {}
        for label, link in self.state["links"].items():
            feed = {
                "id": link["id"],
                "vault": self.state["vault"],
                "items": visible(self.state, label),
            }
            feeds[link["id"]] = b64(SecretBox(un64(link["key"])).encrypt(encode(feed)))
        head = {
            **self.header,
            "vault": self.state["vault"],
            "catalog": b64(self.box.encrypt(zlib.compress(data, 3))),
            "feeds": feeds,
        }
        raw = encode(head)
        if len(raw) > MAX_HEAD:
            raise KeepsError("Header too large.")
        atomic(self.root / HEAD, raw)
        self.header = head
        self._dirty = False

    def put(self, stream: BinaryIO, *, limit: int = MAX_SOURCE) -> dict:
        if not self._writing:
            raise KeepsError("Import requires a writing transaction.")
        parts = []
        h = hashlib.sha256()
        size = 0
        while True:
            data = stream.read(BLOCK)
            if not data:
                break
            while len(data) < BLOCK:
                extra = stream.read(BLOCK - len(data))
                if not extra:
                    break
                data += extra
            h.update(data)
            size += len(data)
            if size > limit:
                raise KeepsError("Input exceeds the documented file size limit.")
            plain = digest(data)
            existing = self.state["blocks"].get(plain)
            if existing:
                dest = object_path(self.root, existing)
                if not dest.is_file():
                    raise KeepsError("Missing block. Restore a verified backup.")
            else:
                compressed = zlib.compress(data, 1)
                packet = b"z" + compressed if len(compressed) < len(data) else b"r" + data
                cipher = bytes(self.box.encrypt(MAGIC + packet))
                ref = digest(cipher)
                dest = object_path(self.root, ref)
                dest.parent.mkdir(mode=0o700, exist_ok=True)
                atomic(dest, cipher, exclusive=True)
                self._created.append(dest)
                self.state["blocks"][plain] = ref
                self.touch()
            parts.append(plain)
        return {"size": size, "sha256": h.hexdigest(), "parts": parts}

    def put_json(self, payload: Any) -> dict:
        return self.put(io.BytesIO(encode(payload)))

    def block(self, plain: str) -> bytes:
        try:
            ref = self.state["blocks"][clean_id(plain)]
            raw = checked_bytes(object_path(self.root, ref), BLOCK + 256)
            if not secrets.compare_digest(digest(raw), ref):
                raise KeepsError("Ciphertext checksum mismatch.")
            packet = self.box.decrypt(raw)
            if not packet.startswith(MAGIC):
                raise KeepsError("Wrong object type.")
            tag = packet[len(MAGIC) : len(MAGIC) + 1]
            body = packet[len(MAGIC) + 1 :]
            if tag == b"z":
                body = decrypt_limited(body, BLOCK)
            elif tag != b"r":
                raise KeepsError("Unsupported block encoding.")
            if digest(body) != plain:
                raise KeepsError("Unexpected object content.")
            return body
        except (KeyError, CryptoError) as e:
            raise KeepsError("Object missing or authentication failed.") from e

    def reader(self, record: dict) -> io.BufferedReader:
        return io.BufferedReader(Blob(self, record), buffer_size=128 * 1024)

    def read_json(self, record: dict) -> Any:
        with self.reader(record) as stream:
            raw = stream.read()
        if digest(raw) != record["sha256"]:
            raise KeepsError("Record integrity check failed.")
        return json.loads(raw)

    def verify(self) -> dict:
        # Check whole-file ordering and lengths, including evidence from older revisions.
        pending = set(self.state["blocks"])
        checked = set()

        def verify_record(blob):
            identity = (blob["sha256"], blob["size"], tuple(blob["parts"]))
            if identity in checked:
                return
            fingerprint = hashlib.sha256()
            size = 0
            for index, plain in enumerate(blob["parts"]):
                data = self.block(plain)
                if not data or len(data) != min(BLOCK, blob["size"] - index * BLOCK):
                    raise KeepsError("Invalid block layout.")
                fingerprint.update(data)
                size += len(data)
                pending.discard(plain)
            if size != blob["size"] or fingerprint.hexdigest() != blob["sha256"]:
                raise KeepsError("Record integrity check failed.")
            checked.add(identity)

        for group in ("originals", "threads"):
            for record in self.state[group].values():
                verify_record(record["blob"])
        for row in self.state["memories"].values():
            for reference in row["evidence"]:
                if "blob" in reference:
                    verify_record(reference["blob"])
        for plain in pending:
            self.block(plain)
        expected = {link["id"] for link in self.state["links"].values()}
        if not isinstance(self.header.get("feeds"), dict) or set(self.header["feeds"]) != expected:
            raise KeepsError("Unexpected set of client feeds.")
        for label, link in self.state["links"].items():
            handle = link["id"]
            try:
                payload = json.loads(
                    SecretBox(un64(link["key"])).decrypt(un64(self.header["feeds"][handle]))
                )
                if payload["id"] != handle or payload["vault"] != self.state["vault"]:
                    raise KeepsError("Shared snapshot identity mismatch.")
                if payload["items"] != visible(self.state, label):
                    raise KeepsError("Shared snapshot does not match owner approval.")
            except (KeyError, ValueError, TypeError, CryptoError) as e:
                raise KeepsError("Shared snapshot authentication failed.") from e
        return {"verified_blocks": len(self.state["blocks"]), "revision": self.state["revision"]}


class Blob(io.RawIOBase):
    """Read the encrypted original as a seekable file, including the ZIP directory."""

    def __init__(self, archive: Vault, record: dict):
        self.archive = archive
        self.record = record
        self.pos = 0
        self.idx = -1
        self.buf = b""

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=os.SEEK_SET):
        if whence not in (0, 1, 2):
            raise ValueError("Invalid seek")
        pos = (0, self.pos, self.record["size"])[whence] + offset
        if pos < 0:
            raise OSError("Invalid seek")
        self.pos = pos
        return pos

    def readinto(self, buffer):
        n = min(len(buffer), self.record["size"] - self.pos)
        if n <= 0:
            return 0
        offset = 0
        while offset < n:
            idx, within = divmod(self.pos, BLOCK)
            if self.idx != idx:
                self.buf = self.archive.block(self.record["parts"][idx])
                self.idx = idx
            take = min(n - offset, len(self.buf) - within)
            if take <= 0:
                raise KeepsError("Invalid block layout.")
            buffer[offset : offset + take] = self.buf[within : within + take]
            offset += take
            self.pos += take
        return n
