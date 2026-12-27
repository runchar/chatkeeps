import io
import os
import shutil
from pathlib import Path

import pytest
from filelock import FileLock

from chatkeeps import backup, demo, library, sharing, sync
from chatkeeps.common import KeepsError, encode
from chatkeeps.vault import HEAD, Vault, object_path


@pytest.fixture
def simulated_ssh(monkeypatch, tmp_path):
    """Run the two-phase sender against an isolated directory, recording every transport call."""
    calls = []
    prefix = "storage:/archive"
    store = tmp_path / "store"
    store.mkdir()

    def local(path):
        if path.startswith(prefix):
            return store / path.removeprefix(prefix).strip("/")
        return Path(path)

    def copy(source, target, check=False):
        src = local(source)
        dst = local(target)
        calls.append((src.name, check))
        if not source.endswith("/"):
            dst = dst / src.name
        shutil.copytree(src, dst, dirs_exist_ok=True)

    monkeypatch.setattr(backup, "run_rsync", copy)
    return prefix, store, calls


def test_daily_window_and_receipt(vault, simulated_ssh, add, monkeypatch):
    target, store, calls = simulated_ssh
    add("I prefer graph paper.")
    tick = 100 * sync.DAY
    first = sync.sync(vault, target, clock=tick)
    assert first["connections"] == 2
    assert calls == [("objects", False), ("snapshots", False)]
    folder = store / vault.state["vault"]
    assert sorted(f.name for f in folder.iterdir()) == ["objects", "snapshots"]
    assert len(backup.snapshots(folder)) == 1
    for f in folder.rglob("*"):
        if f.is_file():
            assert b"graph paper" not in f.read_bytes()
    calls.clear()
    with monkeypatch.context() as patch:
        patch.setattr(sync, "scan", lambda *args, **kwargs: pytest.fail("unexpected early scan"))
        assert sync.sync(vault, target, clock=tick + sync.DAY - 1)["skipped"]
    assert not sync.sync(vault, target, clock=tick + sync.DAY)["skipped"]
    assert not calls
    add("I prefer graph paper.", "We agreed to mark all paths.")
    assert sync.sync(vault, target, clock=tick + sync.DAY + 1, force=True)["connections"] == 2
    assert len(backup.snapshots(folder)) == 2
    backup.backup(vault, target, check=True)
    assert calls[-2:] == [("objects", True), ("snapshots", True)]
    out = vault.root.parent / "download"
    assert backup.pull(first["backup"]["location"], out) == {"snapshots": 2}


def test_interruption_has_no_published_snapshot(vault, simulated_ssh, monkeypatch, add):
    target, store, calls = simulated_ssh
    add("I prefer numbered sections.")
    transfer = backup.run_rsync
    tick = 100 * sync.DAY

    def interrupted(source, target, check):
        if Path(source).name == "snapshots":
            raise KeepsError("interrupted")
        transfer(source, target, check)

    monkeypatch.setattr(backup, "run_rsync", interrupted)
    with pytest.raises(KeepsError, match="interrupted"):
        sync.sync(vault, target, clock=tick)
    assert sync.window(vault.root)["outcome"] == "interrupted"
    assert not list(store.rglob("*.ck"))
    assert sync.sync(vault, target, clock=tick + 1)["skipped"]
    assert len(calls) == 1
    monkeypatch.setattr(backup, "run_rsync", transfer)
    assert sync.sync(vault, target, clock=tick + 2, force=True)["outcome"] == "ok"
    assert len(list(store.rglob("*.ck"))) == 1


def test_local_restore_is_independent(vault, tmp_path, password, add):
    add("I prefer measurements in grams.")
    location = str(tmp_path / "archive")
    source = tmp_path / "source"
    source.mkdir()
    client_path = tmp_path / "first.ckclient"
    with vault.session(write=True):
        sync.add_source(vault, source, "codex", "first")
        sharing.connect(vault, "editor", client_path, proposals=True)
        library.decide(vault, library.cards(vault)[0]["id"], "approve", audiences="editor")
    first = backup.backup(vault, location)
    assert first["bytes"] > 0
    assert backup.backup(vault, location, check=True)["bytes"] == 0
    add("I prefer measurements in grams.", "We decided to keep drafts.")
    latest = backup.backup(vault, location)
    source = Path(first["location"])
    assert latest["snapshot"] != first["snapshot"]
    assert backup.snapshots(source)[0].name == latest["snapshot"]
    out = tmp_path / "recovered"
    backup.restore(source, out, password, snapshot=first["snapshot"])
    recovered = Vault.unlock(out, password)
    assert recovered.verify()["revision"] == recovered.state["revision"]
    assert recovered.state["vault"] != vault.state["vault"]
    assert not recovered.state["links"] and not recovered.state["sources"]
    assert library.stats(recovered)["messages"] == 1
    assert library.cards(recovered, "approved")[0]["audiences"] == []
    old = sharing.capability(client_path)
    with pytest.raises(KeepsError):
        sharing.shared_rows({**old, "root": str(out)})
    assert backup.backup(recovered, location)["location"] != first["location"]
    assert len(backup.snapshots(source)) == 2
    with pytest.raises(KeepsError):
        backup.restore(source, out, password)
    with pytest.raises(KeepsError):
        backup.restore(source, tmp_path / "missing", password, snapshot="../anything.ck")


def test_backup_corruption_and_safe_failure(vault, add, password, tmp_path):
    add("I prefer an index.")
    dest = str(tmp_path / "backup")
    receipt = backup.backup(vault, dest)
    source = Path(receipt["location"])
    path = object_path(source, next(iter(vault.state["blocks"].values())))
    content = path.read_bytes()
    path.write_bytes(bytes([content[0] ^ 1]) + content[1:])
    with pytest.raises(KeepsError):
        backup.backup(vault, dest, check=True)
    with pytest.raises(KeepsError):
        backup.restore(source, tmp_path / "restored", password)
    assert not (tmp_path / "restored").exists() and not list(tmp_path.glob(".restore-*"))
    path.write_bytes(content)
    snapshot = source / "snapshots" / receipt["snapshot"]
    snapshot.write_bytes(snapshot.read_bytes() + b" ")
    with pytest.raises(KeepsError, match="checksum"):
        backup.restore(source, tmp_path / "restored", password)
    with pytest.raises(KeepsError):
        backup.backup(vault, str(vault.root / "duplicate"))


def test_scan_keeps_good_files_and_retries_only_failures(vault, tmp_path):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    with vault.session(write=True):
        key = sync.add_source(vault, incoming, "codex", "work")
        assert key == sync.add_source(vault, incoming, "codex", "work")
    name, _, raw = list(demo.samples())[2]
    (incoming / name).write_bytes(raw)
    (incoming / "broken.jsonl").write_bytes(b'{"type":')
    (incoming / "skip.json").write_bytes(encode([]))
    (incoming / ".ignored.jsonl").write_bytes(raw)
    if os.name == "posix":
        (incoming / "link.jsonl").symlink_to(incoming / name)
    reports = sync.scan(vault)
    assert reports["failed"] == 1 and reports["new_threads"] == 1 and reports["scanned"] == 2
    assert "broken" not in str(reports["errors"])
    (incoming / "broken.jsonl").write_bytes(raw)
    second = sync.scan(vault)
    assert second["failed"] == 0 and second["duplicates"] == 1
    assert second["unchanged_files"] == 1
    head = (vault.root / HEAD).read_bytes()
    assert sync.scan(vault)["unchanged_files"] == 2
    assert head == (vault.root / HEAD).read_bytes()
    (incoming / name).write_bytes(
        raw
        + encode({"type": "event_msg", "payload": {"type": "agent_message", "message": "done"}})
        + b"\n"
    )
    assert sync.scan(vault)["files"] == 1
    with vault.session(write=True):
        sync.remove_source(vault, key[:9])
    assert sync.scan(vault)["scanned"] == 0
    assert library.stats(vault)["threads"] == 1


def test_sync_lock_and_source_boundaries(vault, tmp_path):
    with (
        FileLock(str(vault.root / ".sync.lock")),
        pytest.raises(KeepsError, match="already running"),
    ):
        sync.sync(vault, None)
    for folder in (tmp_path, vault.root, vault.root / "objects"):
        with vault.session(write=True), pytest.raises(KeepsError):
            sync.add_source(vault, folder, "generic", "account")


@pytest.mark.parametrize(
    "path",
    [
        "host:relative",
        "-invalid:/path",
        "host:/path/../other",
        "host:/",
        "host:/new path",
        "ssh://host/server",
        "host:/path?",
    ],
)
def test_remote_boundaries(path):
    with pytest.raises(KeepsError):
        backup.is_remote(path)


@pytest.mark.skipif(not shutil.which("rsync"), reason="optional rsync executable")
def test_real_rsync_directory_layout(tmp_path):
    src = tmp_path / "objects"
    src.mkdir()
    (src / "part").write_bytes(b"ciphertext")
    dest = tmp_path / "target"
    for check in (False, True):
        backup.run_rsync(str(src), str(dest) + "/", check)
        assert (dest / "objects" / "part").read_bytes() == b"ciphertext"


def test_same_content_only_adds_one_original(vault):
    name, _, data = list(demo.samples())[4]
    with vault.session(write=True):
        assert library.ingest(vault, io.BytesIO(data), name)["files"] == 1
        assert library.ingest(vault, io.BytesIO(data), "renamed.json")["duplicates"] == 1
