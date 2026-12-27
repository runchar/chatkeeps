import asyncio

import pytest

from chatkeeps import backup, library, sftp
from chatkeeps.common import KeepsError
from chatkeeps.vault import Vault


@pytest.mark.parametrize(
    "target",
    [
        "sftp://user:password@storage/backups",
        "sftp://storage",
        "sftp://storage/",
        "sftp://storage/../elsewhere",
        "sftp://storage//backups",
        "sftp://storage:0/backups",
        "sftp://storage:65536/backups",
        "sftp://storage/path?token=example",
        "sftp://storage/backups#here",
        "sftp://-host/path",
    ],
)
def test_sftp_requires_a_dedicated_directory(target):
    with pytest.raises(KeepsError):
        backup.is_remote(target)


def test_sftp_address():
    assert backup.is_remote("sftp://storage/backups")
    details, directory = sftp.parse("sftp://owner@storage:2222/backups/field")
    assert details == {"username": "owner", "host": "storage", "port": 2222}
    assert str(directory) == "/backups/field"


def test_real_sftp_recovery(vault, tmp_path, add, password, monkeypatch):
    """Use only loopback, with a temporary host key and a restricted SFTP root."""
    ssh = pytest.importorskip("asyncssh")
    host = ssh.generate_private_key("ssh-ed25519")
    identity = ssh.generate_private_key("ssh-ed25519")
    folder = tmp_path / "storage"
    (folder / "backups").mkdir(parents=True)
    calls = []

    class Server(ssh.SSHServer):
        def connection_made(self, conn):
            calls.append(1)

        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, key):
            return username == "owner" and key == identity.convert_to_public()

    async def serve():
        def sandbox(channel):
            return ssh.SFTPServer(channel, chroot=str(folder))

        async with await ssh.create_server(
            Server, "127.0.0.1", 0, server_host_keys=[host], sftp_factory=sandbox
        ) as server:
            port = server.get_port()
            target = f"sftp://owner@127.0.0.1:{port}/backups"
            hosts = tmp_path / "known_hosts"

            def options(opts):
                return {
                    **opts,
                    "config": None,
                    "client_keys": [identity],
                    "known_hosts": str(hosts),
                    "agent_path": None,
                }

            monkeypatch.setattr(sftp, "connection_options", options)

            def pin(key):
                hosts.write_bytes(f"[127.0.0.1]:{port} ".encode() + key.export_public_key())

            add("I prefer maps of coastlines.")
            pin(ssh.generate_private_key("ssh-ed25519"))
            with pytest.raises(KeepsError, match="SFTP"):
                await asyncio.to_thread(backup.backup, vault, target)
            assert not list((folder / "backups").iterdir())
            pin(host)
            calls.clear()
            first = await asyncio.to_thread(backup.backup, vault, target)
            assert first["bytes"] > 0 and first["connections"] == 1
            assert (await asyncio.to_thread(backup.backup, vault, target))["connections"] == 0
            assert len(calls) == 1
            assert (await asyncio.to_thread(backup.backup, vault, target, check=True))["bytes"] == 0
            dest = folder / "backups" / vault.state["vault"]
            originals = {p.name: p.read_bytes() for p in (dest / "objects").glob("*/*")}
            assert len(originals) == 2
            assert not any(b"coastlines" in raw for raw in originals.values())
            add("I prefer maps of coastlines.", "I prefer clean lettering.")
            write = sftp._write

            async def interrupt(c, path, data):
                if path.name.endswith(".ck"):
                    raise OSError("interrupted")
                await write(c, path, data)

            with monkeypatch.context() as patch:
                patch.setattr(sftp, "_write", interrupt)
                with pytest.raises(KeepsError):
                    await asyncio.to_thread(backup.backup, vault, target)
            assert len(backup.snapshots(dest)) == 1
            next_backup = await asyncio.to_thread(backup.backup, vault, target)
            assert len(backup.snapshots(dest)) == 2
            assert (
                next_backup["bytes"]
                == (dest / "snapshots" / next_backup["snapshot"]).stat().st_size
            )
            for name, data in originals.items():
                assert (dest / "objects" / name[:2] / name).read_bytes() == data
            out = tmp_path / "download"
            result = await asyncio.to_thread(backup.pull, first["location"], out)
            assert result["snapshots"] == 2
            restored = tmp_path / "second"
            await asyncio.to_thread(backup.restore, out, restored, password)
            assert library.stats(Vault.unlock(restored, password))["messages"] == 2
            changed = next((dest / "objects").glob("*/*"))
            changed.write_bytes(b"x" * changed.stat().st_size)
            with pytest.raises(KeepsError, match="checksum"):
                await asyncio.to_thread(backup.backup, vault, target, check=True)

    asyncio.run(asyncio.wait_for(serve(), timeout=70))
