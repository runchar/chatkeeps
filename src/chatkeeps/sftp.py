"""Native SFTP for all three desktop platforms. Only encrypted snapshots and blocks travel."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path, PurePosixPath

from .common import KeepsError, atomic, checked_bytes, digest, private_dir, uid
from .vault import BLOCK, MAX_HEAD, Vault, object_path

ADDRESS = re.compile(
    r"sftp://(?:(?P<username>[a-zA-Z0-9_][a-zA-Z0-9._-]{0,62})@)?"
    r"(?P<host>[a-zA-Z0-9][a-zA-Z0-9._-]{0,252})(?::(?P<port>[0-9]{1,5}))?"
    r"(?P<path>/[a-zA-Z0-9._/-]+)"
)
OBJECT = re.compile(r"[0-9a-f]{64}")


def parse(address: str) -> tuple[dict, PurePosixPath]:
    m = ADDRESS.fullmatch(address)
    if (
        not m
        or m["path"].startswith("//")
        or ".." in m["path"].split("/")
        or not m["path"].strip("./")
    ):
        raise KeepsError("Use an existing SFTP directory such as sftp://storage/backups.")
    options = {"host": m["host"]}
    if m["username"]:
        options["username"] = m["username"]
    if m["port"]:
        port = int(m["port"])
        if not 1 <= port <= 65535:
            raise KeepsError("Choose a valid SFTP port.")
        options["port"] = port
    return options, PurePosixPath(m["path"])


def connection_options(address: dict) -> dict:
    """Use the owner's SSH config, keys and known hosts. Never fall back to trust on first use."""
    known_hosts = Path.home() / ".ssh" / "known_hosts"
    if not known_hosts.is_file():
        raise KeepsError("Verify the host key first and add it to your SSH known_hosts file.")
    return {
        **address,
        "known_hosts": str(known_hosts),
        "connect_timeout": 20,
        "login_timeout": 20,
        "password_auth": False,
        "kbdint_auth": False,
        "agent_forwarding": False,
        "keepalive_interval": 30,
        "keepalive_count_max": 2,
    }


def transfer(address: str, operation, *args):
    try:
        import asyncssh
    except ImportError as exc:
        raise KeepsError("Install ChatKeeps with the [sftp] extra for native SFTP.") from exc
    config, root = parse(address)

    async def run():
        async with (
            asyncssh.connect(**connection_options(config)) as conn,
            conn.start_sftp_client() as client,
        ):
            return await operation(client, root, *args)

    try:
        return asyncio.run(asyncio.wait_for(run(), timeout=7200))
    except (OSError, asyncssh.Error, ValueError, EOFError) as exc:
        raise KeepsError(
            "SFTP failed. Check the host key, SSH account, available space and directory."
        ) from exc


async def _attrs(client, path):
    import asyncssh

    try:
        return await client.lstat(str(path))
    except (asyncssh.SFTPNoSuchFile, asyncssh.SFTPNoSuchPath):
        return None


async def _directory(client, path, *, create=False):
    import asyncssh

    attrs = await _attrs(client, path)
    if attrs is None and create:
        await client.mkdir(str(path), asyncssh.SFTPAttrs(permissions=0o700))
        return
    if not attrs or attrs.type != asyncssh.FILEXFER_TYPE_DIRECTORY:
        raise KeepsError("Expected an SFTP directory without symlinks.")


async def _read(client, path, checksum, maximum):
    import asyncssh

    attrs = await _attrs(client, path)
    if (
        not attrs
        or attrs.type != asyncssh.FILEXFER_TYPE_REGULAR
        or attrs.size is None
        or not 0 < attrs.size <= maximum
    ):
        raise KeepsError("Invalid remote file or size.")
    async with client.open(str(path), "rb") as handle:
        data = await handle.read(attrs.size)
    if len(data) != attrs.size or digest(data) != checksum:
        raise KeepsError("Remote backup checksum mismatch.")
    return data


async def _write(client, path, data):
    import asyncssh

    tmp = path.with_name(".ck-" + uid())
    if await _attrs(client, path) is not None:
        raise KeepsError("Remote destination changed. Retry or verify the backup.")
    async with client.open(str(tmp), "xb", asyncssh.SFTPAttrs(permissions=0o600)) as handle:
        await handle.write(data)
    # Standard SFTP rename leaves a conflicting existing recovery point untouched.
    await client.rename(str(tmp), str(path))


async def _push(client, root, vault: Vault, snapshot: str, raw: bytes, check: bool):
    import asyncssh

    await _directory(client, root.parent)
    await _directory(client, root, create=True)
    await _directory(client, root / "objects", create=True)
    sent = 0
    previous = None
    present = {}
    for ref in sorted(vault.state["blocks"].values()):
        source = object_path(vault.root, ref)
        if not source.is_file():
            raise KeepsError("Missing local object.")
        path = root / "objects" / ref[:2] / ref
        if path.parent != previous:
            await _directory(client, path.parent, create=True)
            present = {
                entry.filename: entry.attrs
                async for entry in client.scandir(str(path.parent))
                if OBJECT.fullmatch(entry.filename)
            }
            previous = path.parent
        if ref in present:
            meta = present[ref]
            if meta.type != asyncssh.FILEXFER_TYPE_REGULAR or meta.size != source.stat().st_size:
                raise KeepsError("Unexpected file in the SFTP backup.")
            if check:
                await _read(client, path, ref, BLOCK + 256)
            continue
        data = checked_bytes(source, BLOCK + 256)
        if digest(data) != ref:
            raise KeepsError("Source object is damaged.")
        await _write(client, path, data)
        sent += len(data)
    # The new catalog is published only after all objects are in place.
    await _directory(client, root / "snapshots", create=True)
    dest = root / "snapshots" / snapshot
    if await _attrs(client, dest) is not None:
        await _read(client, dest, digest(raw), MAX_HEAD)
    else:
        await _write(client, dest, raw)
        sent += len(raw)
    return sent


async def _pull(client, root, destination: Path):
    from .backup import SNAPSHOT

    await _directory(client, root)
    await _directory(client, root / "objects")
    await _directory(client, root / "snapshots")
    private_dir(destination / "objects")
    private_dir(destination / "snapshots")
    async for directory in client.scandir(str(root / "objects")):
        shard = directory.filename
        if not re.fullmatch(r"[a-f0-9]{2}", shard):
            continue
        path = root / "objects" / shard
        await _directory(client, path)
        private_dir(destination / "objects" / shard)
        async for entry in client.scandir(str(path)):
            key = entry.filename
            if not OBJECT.fullmatch(key) or key[:2] != shard:
                continue
            raw = await _read(client, path / key, key, BLOCK + 256)
            atomic(object_path(destination, key), raw, exclusive=True)
    async for entry in client.scandir(str(root / "snapshots")):
        if match := SNAPSHOT.fullmatch(entry.filename):
            raw = await _read(client, root / "snapshots" / entry.filename, match[2], MAX_HEAD)
            atomic(destination / "snapshots" / entry.filename, raw, exclusive=True)


def push(address, vault, snapshot, raw, check):
    return transfer(address, _push, vault, snapshot, raw, check)


def pull(address, destination):
    return transfer(address, _pull, destination)
