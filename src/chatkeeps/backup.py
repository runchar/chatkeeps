"""Append encrypted snapshots to a directory or to an SSH host via rsync.

The destination is always namespaced by the random vault ID. Objects transfer
before the snapshot. A reader can recover without ChatKeeps on the server.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from nacl.public import PrivateKey

from . import sftp
from .common import (
    KeepsError,
    atomic,
    checked_bytes,
    digest,
    encode,
    now,
    private_dir,
    separate,
    uid,
)
from .platforms import linked, protect_new
from .sharing import revoke
from .vault import BLOCK, HEAD, MAX_HEAD, Vault, b64, object_path

REMOTE = re.compile(
    r"(?:(?:[A-Za-z0-9_][A-Za-z0-9._-]{0,62})@)?[A-Za-z0-9][A-Za-z0-9._-]{0,252}:/[A-Za-z0-9._/-]+"
)
SNAPSHOT = re.compile(r"([0-9]{16})-([a-f0-9]{64})\.ck")
SHELL = (
    "ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ClearAllForwardings=yes "
    "-o ForwardAgent=no -o ConnectionAttempts=1 -o ConnectTimeout=15 -o ServerAliveInterval=30 "
    "-o ServerAliveCountMax=2 -o ControlMaster=no -o ControlPath=none"
)


def is_remote(target: str) -> bool:
    if os.name == "nt" and re.match(r"^[A-Za-z]:[\\/]", target):
        return False
    if target.startswith("sftp://"):
        sftp.parse(target)
        return True
    if REMOTE.fullmatch(target):
        path = target.split(":", 1)[1]
        if path.startswith("//") or ".." in path.split("/") or path.strip("/.") == "":
            raise KeepsError("Choose a dedicated remote directory.")
        return True
    if ":" in target:
        raise KeepsError("Use an SSH alias and an absolute path like storage:/backups.")
    return False


def run_rsync(source: str, target: str, check: bool = False) -> None:
    exe = shutil.which("rsync")
    if not exe:
        raise KeepsError("Install rsync locally and on the SSH server.")
    args = [
        exe,
        "-r",
        "-e",
        SHELL,
        "--checksum" if check else "--ignore-existing",
        "--",
        source,
        target,
    ]
    try:
        subprocess.run(
            args,
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=7200,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise KeepsError(
            "Transfer interrupted. Verify SSH access, space and the destination directory. Retry to resume."
        ) from exc


def copy_block(src: Path, dst: Path, checksum: str, *, verify_existing=False) -> int:
    if dst.exists():
        if linked(dst) or not dst.is_file() or dst.stat().st_size != src.stat().st_size:
            raise KeepsError(
                "A backup object conflicts with this vault. Preserve both copies for inspection."
            )
        if verify_existing and digest(checked_bytes(dst, BLOCK + 256)) != checksum:
            raise KeepsError("Backup integrity error. Existing objects were preserved.")
        return 0
    data = checked_bytes(src, BLOCK + 256)
    if digest(data) != checksum:
        raise KeepsError("Source object is damaged.")
    dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic(dst, data, exclusive=True)
    if digest(checked_bytes(dst, BLOCK + 256)) != checksum:
        raise KeepsError("Copy verification failed.")
    return len(data)


def backup(v: Vault, target: str, *, check=False) -> dict:
    if not target.strip():
        raise KeepsError("Choose a backup destination.")
    remote = is_remote(target)
    with v.session():
        if check:
            v.verify()
        raw = checked_bytes(v.root / HEAD, MAX_HEAD)
        stamp = digest(raw)
        vault = v.state["vault"]
        if not re.fullmatch(r"[a-f0-9]{24}", vault):
            raise KeepsError("Invalid vault identifier.")
        snapshot = f"{v.state['revision']:016d}-{stamp}.ck"
        receipt = v.root / (".transfer-" + digest(target.encode()) + ".json")
        sent = connections = 0
        if remote:
            location = target.rstrip("/") + "/" + vault
            if (
                not check
                and receipt.exists()
                and json.loads(checked_bytes(receipt, 8192)).get("head") == stamp
            ):
                return {
                    "changed": False,
                    "connections": 0,
                    "bytes": 0,
                    "snapshot": snapshot,
                    "location": location,
                }
            if linked(v.root / "objects"):
                raise KeepsError("Invalid object directory.")
            if target.startswith("sftp://"):
                sent = sftp.push(location, v, snapshot, raw, check)
                connections = 1
            else:
                # Only transmit checked, referenced objects. Never recurse over the user's source tree.
                with tempfile.TemporaryDirectory(dir=v.root, prefix=".send-") as tmp:
                    working = Path(tmp)
                    objects = private_dir(working / "objects")
                    for ref in v.state["blocks"].values():
                        src = object_path(v.root, ref)
                        if not src.is_file():
                            raise KeepsError("Missing local object.")
                        dst = object_path(working, ref)
                        dst.parent.mkdir(mode=0o700, exist_ok=True)
                        if os.name == "nt":
                            os.link(src, dst)
                        else:
                            os.link(src, dst, follow_symlinks=False)
                    snapdir = private_dir(working / "snapshots")
                    atomic(snapdir / snapshot, raw)
                    run_rsync(str(objects), location + "/", check)
                    run_rsync(str(snapdir), location + "/", check)
                    connections = 2
                    sent = None
            changed = True
        else:
            dest = Path(target).expanduser()
            separate(dest, v.root)
            base = private_dir(dest)
            copy = private_dir(base / vault)
            separate(v.root, copy)
            location = str(copy)
            private_dir(copy / "objects")
            directory = private_dir(copy / "snapshots")
            snap = directory / snapshot
            for ref in v.state["blocks"].values():
                sent += copy_block(
                    object_path(v.root, ref), object_path(copy, ref), ref, verify_existing=check
                )
            if snap.exists():
                if digest(checked_bytes(snap, MAX_HEAD)) != stamp:
                    raise KeepsError("Backup snapshot checksum mismatch.")
            else:
                atomic(snap, raw, exclusive=True)
                sent += len(raw)
            changed = sent > 0
        if changed:
            atomic(receipt, encode({"head": stamp, "time": now(), "remote": remote, "bytes": sent}))
        return {
            "changed": changed,
            "connections": connections,
            "bytes": sent,
            "snapshot": snapshot,
            "location": location,
        }


def snapshots(source: Path) -> list[Path]:
    directory = source / "snapshots"
    if linked(directory) or not directory.is_dir():
        raise KeepsError("Select the backup subfolder containing objects and snapshots.")
    rows = sorted(
        (p for p in directory.iterdir() if SNAPSHOT.fullmatch(p.name) and not linked(p)),
        reverse=True,
    )
    if not rows:
        raise KeepsError("No completed snapshots.")
    return rows


def restore(source: Path, root: Path, passphrase: bytes, *, snapshot: str | None = None):
    source = source.expanduser().resolve()
    root = root.expanduser().absolute()
    separate(root, source)
    if root.exists() or linked(root):
        raise KeepsError("Use a new vault folder for restoration.")
    choices = snapshots(source)
    if snapshot:
        choices = [x for x in choices if x.name == snapshot]
        if not choices:
            raise KeepsError("Unknown snapshot.")
    elif len(choices) > 1 and choices[0].name[:16] == choices[1].name[:16]:
        raise KeepsError(
            "Two snapshots have the same revision. Select one explicitly with --snapshot."
        )
    latest = choices[0]
    content = checked_bytes(latest, MAX_HEAD)
    if digest(content) != latest.name[17:-3]:
        raise KeepsError("Snapshot checksum mismatch.")
    v = Vault.unlock(source, passphrase, snapshot=latest)
    if f"{v.state['revision']:016d}" != latest.name[:16]:
        raise KeepsError("Snapshot revision mismatch.")
    private_dir(root.parent)
    temp = Path(tempfile.mkdtemp(dir=root.parent, prefix=".restore-"))
    try:
        protect_new(temp)
        private_dir(temp / "objects")
        private_dir(temp / "inbox")
        for ref in v.state["blocks"].values():
            copy_block(object_path(source, ref), object_path(temp, ref), ref)
        atomic(temp / HEAD, content, exclusive=True)
        restored = Vault.unlock(temp, passphrase)
        with restored.session(write=True):
            checks = restored.verify()
            if restored.state.get("relay"):
                retired = restored.state["relay"].pop("reader", None)
                if retired:
                    for row in restored.state["memories"].values():
                        if retired["audience"] in row["audiences"]:
                            row["audiences"].remove(retired["audience"])
            # No old client tokens or scheduled source paths become active on a new device.
            for label in list(restored.state["links"]):
                revoke(restored, label)
            restored.state["sources"] = {}
            if restored.state.get("relay"):
                restored.state["relay"]["paused"] = True
                restored.state["relay"].pop("setup_dir", None)
            # Keep future backups distinct even after restoring an older recovery point.
            restored.state["vault"] = uid()
            restored.state["proposal_key"] = b64(bytes(PrivateKey.generate()))
            restored.touch()
        if root.exists():
            raise KeepsError("Restore destination appeared while working.")
        temp.rename(root)
        return {
            **checks,
            "revision": restored.state["revision"],
            "snapshot": latest.name,
            "relink_clients": True,
        }
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def pull(remote: str, folder: Path):
    if not is_remote(remote):
        raise KeepsError("Supply the remote backup subfolder from the receipt.")
    folder = private_dir(folder, new=True)
    if remote.startswith("sftp://"):
        sftp.pull(remote, folder)
    else:
        run_rsync(remote.rstrip("/") + "/", str(folder) + "/")
    return {"snapshots": len(snapshots(folder))}
