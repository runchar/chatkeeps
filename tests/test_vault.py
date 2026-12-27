import io
import json
import os
import secrets

import pytest

from chatkeeps import library, sharing
from chatkeeps.common import KeepsError, atomic, checked_bytes, digest, encode
from chatkeeps.vault import BLOCK, HEAD, Vault, object_path


def test_encrypted_files_and_access(vault, password, add):
    marker = "I prefer the clay-colored lantern at dusk."
    add(marker)
    for path in vault.root.rglob("*"):
        if path.is_file():
            assert marker.encode() not in path.read_bytes()
            assert password not in path.read_bytes()
            assert b"field.json" not in path.read_bytes()
            if os.name == "posix":
                assert path.stat().st_mode & 0o077 == 0
    if os.name == "posix":
        assert vault.root.stat().st_mode & 0o077 == 0
    with pytest.raises(KeepsError, match="unlock"):
        Vault.unlock(vault.root, secrets.token_bytes(32))
    with pytest.raises(KeepsError):
        Vault.create(vault.root, password)
    with pytest.raises(KeepsError):
        Vault.create(vault.root.parent / "short", b"brief")
    restored = Vault.unlock(vault.root, password)
    with restored.session():
        assert (
            library.evidence(restored, next(iter(restored.state["memories"].values())))[0]["text"]
            == marker
        )
        assert restored.verify()["verified_blocks"] == 2


def test_block_reuse_and_random_seeks(vault):
    sample = b"." * BLOCK + secrets.token_bytes(5000)
    with vault.session(write=True):
        first = vault.put(io.BytesIO(sample))
        second = vault.put(io.BytesIO(sample + b"more"))
    assert first["parts"][0] == second["parts"][0]
    assert first["parts"][1] != second["parts"][1]
    assert vault.verify()["verified_blocks"] == 3
    with vault.reader(second) as stream:
        stream.seek(BLOCK - 10)
        assert stream.read(22) == sample[BLOCK - 10 : BLOCK + 12]
        stream.seek(-4, os.SEEK_END)
        assert stream.read() == b"more"
        stream.seek(1, os.SEEK_END)
        assert stream.read() == b""
        stream.seek(0)
        assert stream.read() == sample + b"more"


def test_atomic_abort_and_stale_owner(vault, password, add):
    other = Vault.unlock(vault.root, password)
    add("I prefer evergreen charts.")
    before = (vault.root / HEAD).read_bytes()
    paths = list((vault.root / "objects").glob("*/*"))
    with pytest.raises(RuntimeError), other.session(write=True):
        assert library.stats(other)["pending"] == 1
        other.put(io.BytesIO(b"unfinished"))
        raise RuntimeError("interrupted")
    assert before == (vault.root / HEAD).read_bytes()
    assert {x for x in (vault.root / "objects").glob("*/*")} == set(paths)
    with vault.session(), pytest.raises(KeepsError):
        vault.put(io.BytesIO(b"nothing"))
    with other.session(write=True), pytest.raises(KeepsError):
        with other.session():
            pass


def test_corrupt_block_and_index(vault, add, password):
    add("I prefer numbered outlines.")
    plain, ref = next(iter(vault.state["blocks"].items()))
    path = object_path(vault.root, ref)
    assert ref == digest(path.read_bytes()) and plain != ref
    damaged = bytearray(path.read_bytes())
    damaged[-1] ^= 1
    path.write_bytes(damaged)
    with pytest.raises(KeepsError, match="checksum"):
        vault.verify()
    head_path = vault.root / HEAD
    raw = json.loads(head_path.read_bytes())
    raw["catalog"] = "AAAA" + raw["catalog"][4:]
    head_path.write_bytes(encode(raw))
    with pytest.raises(KeepsError, match="catalog"):
        Vault.unlock(vault.root, password)


def test_mixed_snapshots_and_layout(vault, add, tmp_path):
    add("I prefer round distances.")
    with vault.session(write=True):
        sharing.connect(vault, "field", tmp_path / "client.ckclient")
    old_feeds = vault.header["feeds"]
    with vault.session(write=True):
        library.decide(vault, library.cards(vault)[0]["id"], "approve", audiences="field")
    vault.header["feeds"] = old_feeds
    with pytest.raises(KeepsError, match="approval"):
        vault.verify()
    with vault.session():
        file = next(iter(vault.state["originals"].values()))
        file["blob"]["size"] += 1
        with pytest.raises(KeepsError, match="layout"):
            vault.verify()


def test_safe_primitives(tmp_path):
    out = tmp_path / "data"
    atomic(out, b"v1", exclusive=True)
    with pytest.raises(FileExistsError):
        atomic(out, b"v2", exclusive=True)
    assert checked_bytes(out, 2) == b"v1"
    with pytest.raises(KeepsError):
        checked_bytes(out, 1)
    with pytest.raises(KeepsError):
        object_path(tmp_path, "../invalid")
    if os.name == "posix":
        link = tmp_path / "link"
        link.symlink_to(out)
        with pytest.raises(KeepsError):
            atomic(link, b"v3")
        assert out.read_bytes() == b"v1"
