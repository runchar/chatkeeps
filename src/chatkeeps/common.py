"""Small shared primitives. All state lives outside the installed package."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .platforms import linked, protect_new


class KeepsError(Exception):
    """Safe, actionable diagnostic for the owner. Never interpolate chat text here."""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def uid() -> str:
    return secrets.token_hex(12)


def encode(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clean_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise KeepsError("Invalid object reference.")
    return value


def name(value: str, label: str = "label") -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}", value):
        raise KeepsError(f"Choose a short {label} of letters, digits, dots, dashes or underscores.")
    return value


def private_dir(path: Path, *, new: bool = False) -> Path:
    path = path.expanduser().absolute()
    if linked(path) or (path.exists() and not path.is_dir()):
        raise KeepsError("Choose a directory, not a file or link.")
    if new and path.exists():
        raise KeepsError("Choose a new directory. Existing folders are preserved.")
    if new or not path.exists():
        path.mkdir(mode=0o700, parents=True, exist_ok=False)
        protect_new(path)
    return path.resolve()


def atomic(path: Path, data: bytes, *, exclusive: bool = False) -> None:
    """Publish in the same directory; never follow a final symlink or truncate on failure."""
    if linked(path):
        raise KeepsError("Refusing to write to a linked file.")
    fd, tmp = tempfile.mkstemp(prefix=".ck-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            protect_new(Path(tmp))
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if exclusive and os.name == "nt":
            # Windows rename is an atomic, no-clobber same-volume move.
            os.rename(tmp, path)
        elif exclusive:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
        if os.name == "posix":
            dfd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
    finally:
        Path(tmp).unlink(missing_ok=True)


def output_file(path: Path, data: bytes) -> None:
    private_dir(path.parent)
    atomic(path, data, exclusive=True)


def checked_bytes(path: Path, maximum: int) -> bytes:
    if linked(path) or not path.is_file() or path.stat().st_size > maximum:
        raise KeepsError("A required file is missing, linked or larger than the format allows.")
    with path.open("rb") as src:
        data = src.read(maximum + 1)
    if len(data) > maximum:
        raise KeepsError("File too large.")
    return data


def separate(path: Path, root: Path) -> None:
    if path.expanduser().resolve().is_relative_to(root.resolve()):
        raise KeepsError("Choose a location outside the vault.")
