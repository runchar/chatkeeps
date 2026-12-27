"""Exchange fictional encrypted backups between native CI runners and check the exact bytes."""

from __future__ import annotations

import hashlib
import io
import json
import platform
import sys
import tempfile
from pathlib import Path

from chatkeeps import backup, demo, library, sharing
from chatkeeps.common import encode
from chatkeeps.vault import Vault

# Deliberately public. This synthetic format fixture has no access to any user's vault.
FIXTURE_PASSWORD = b"Public ChatKeeps CI fixture for migration tests"
PLATFORM = platform.system()


def make(path: Path):
    path.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        v = Vault.create(root / "example", FIXTURE_PASSWORD)
        original = {}
        with v.session(write=True):
            for filename, provider, data in demo.samples():
                original[filename] = hashlib.sha256(data).hexdigest()
                library.ingest(v, io.BytesIO(data), filename, provider=provider)
            sharing.connect(v, "studio", root / "studio.ckclient")
            first, second, *_ = library.cards(v)
            library.decide(v, first["id"], "approve", audiences="studio")
            library.decide(v, second["id"], "approve", audiences=[])
        receipt = backup.backup(v, str(path / "data"))
        info = library.stats(v)
        manifest = {
            "system": PLATFORM,
            "snapshot": receipt["snapshot"],
            "files": original,
            "counts": {
                k: info[k] for k in ("approved", "pending", "threads", "messages", "originals")
            },
        }
        (path / "manifest.json").write_bytes(encode(manifest))
        print("Created fictional fixture on", PLATFORM, manifest["counts"])


def verify(path: Path):
    manifest = json.loads((path / "manifest.json").read_bytes())
    (source,) = (path / "data").iterdir()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "恢复 vault"
        receipt = backup.restore(source, root, FIXTURE_PASSWORD)
        assert receipt["snapshot"] == manifest["snapshot"]
        restored = Vault.unlock(root, FIXTURE_PASSWORD)
        restored.verify()
        stats = library.stats(restored)
        assert manifest["counts"] == {k: stats[k] for k in manifest["counts"]}
        assert not stats["clients"]
        assert stats["approved"] == 2 and stats["pending"] > 0
        assert not any(item["audiences"] for item in library.cards(restored, "approved"))
        files = {
            item["name"]: hashlib.sha256(restored.reader(item["blob"]).read()).hexdigest()
            for item in restored.state["originals"].values()
        }
        assert files == manifest["files"]
        assert {k for k, _, _ in demo.samples()} == set(files)
        print(
            "PASS",
            manifest["system"],
            "to",
            PLATFORM,
            len(files),
            "original files and reviewed grants",
        )
        return manifest["system"]


if __name__ == "__main__":
    base = Path(sys.argv[2])
    if sys.argv[1] == "make":
        make(base)
    elif sys.argv[1] == "verify":
        systems = {verify(folder) for folder in sorted(base.glob("Synthetic-*"))}
        assert systems == {"Windows", "Darwin", "Linux"}, systems
    else:
        raise SystemExit("Choose make or verify.")
