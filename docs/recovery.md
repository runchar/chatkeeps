# Back up, recover, and read the archive elsewhere

[Home](../README.md) · [On-disk format](format.md) · [中文指南](guide.zh-CN.md)

Use one active writer per vault. Keep its original passphrase, encrypted backups and a tested installer in separate safe places. A restore creates an independent vault with a new backup ID. Backups are recovery points for one owner, with no two-way merging.

## Choose a schedule

```sh
chatkeeps source add chatgpt ~/Exports/ChatGPT --account personal
chatkeeps source add codex ~/.codex/sessions --account personal
chatkeeps source add claude-code ~/.claude/projects --account personal
chatkeeps source list
chatkeeps scan
chatkeeps status
```

Use only directories you control. A single file is also acceptable. Removing a registration with `chatkeeps source remove SOURCE_ID` preserves archived material. Logs can include commands, attachments and credentials. The original bytes are kept even when some content is excluded from extraction.

| Command | When it runs | Effect |
| --- | --- | --- |
| `scan` | Once now | Collect local proposals and scan local sources |
| `relay collect` | Once now | Collect one batch of remote proposals independently |
| `backup --to DEST` | Once now | Copy the committed archive |
| `sync --to DEST` | Once when due | Collect, scan, and back up |
| `sync --now --to DEST` | Once now | Force a sync and restart the 24-hour interval |
| `sync --daily --to DEST` | Foreground | Sleep between due runs until stopped |

The 24-hour gate is per vault, including when you change the destination. It reserves the next interval before each attempt, so a failure also backs off. Use `--now` for a deliberate retry. The shell reports exit 3 for partial scans or syncs and exit 2 for errors. Review the source ID and retry after a live log finishes writing. A partial sync still backs up the successfully committed files.

The daily process holds the unlocked vault in memory. Ctrl+C stops it. Closing the terminal or restarting the computer ends the foreground process. For noninteractive use, create a separate vault with `chatkeeps init --generate-key /secure/owner.ckkey`, then set `CHATKEEPS_PASSWORD_FILE` to that file's path. Unix permissions must restrict it to the owner. This file opens the full archive. Keep it apart from the backup and any assistant.

## Choose storage

For a mounted disk, check that the intended volume is present before running the command.

```sh
chatkeeps backup --to /mnt/private-backup/chatkeeps
chatkeeps backup --to /mnt/private-backup/chatkeeps --check
```

Native SFTP works on Windows, macOS and Linux. It is included in the portable builds and the `[sftp]` extra. Use a key or SSH agent, create the parent directory first and independently verify the host key in the owner's `~/.ssh/known_hosts`. Supply a simple absolute server path and an optional account and port. Password and keyboard-interactive login are disabled.

```sh
chatkeeps backup --to sftp://storage/backups
chatkeeps backup --check --to sftp://storage/backups
chatkeeps pull sftp://storage/backups/VAULT_ID --out ~/downloaded-archive
```

For the alternative rsync transport, use a dedicated storage account with an existing writable parent directory, enough space, and rsync at both ends. Configure a host alias such as `storage` and verify the host fingerprint independently before the first connection. ChatKeeps asks SSH for strict host key checking, batch mode, disabled forwarding and a connection timeout. Choose a simple absolute path without spaces.

```sh
chatkeeps sync --now --to storage:/backups
chatkeeps backup --check --to storage:/backups
```

Save the returned `location` and `snapshot` in a private record. Each location ends in a random vault ID. The server receives only `objects/` and `snapshots/`. An unchanged local receipt suppresses remote contact. This is a bandwidth optimization, so a matching receipt can outlive a deleted remote copy. Use `--check` after changing the storage server and perform regular test restores.

**Resource cost.** File size, modification time, change time and inode identify unchanged sources. A changed SFTP backup uses one connection. SFTP verifies existing content with `--check` and stops on conflicts. A paired HTTPS inbox adds one request per due sync, plus one receipt for a delivered batch. The rsync transport makes two invocations for a changed backup. The first enumerates the referenced ciphertext and transfers missing objects. The second sends the new encrypted catalog. A local receipt is committed only after both finish. `--check` verifies the local archive and asks rsync to compare checksums, which costs more disk I/O and can repair remote copies from verified local data. On local backup media, conflicting existing objects stop the operation.

Each snapshot includes the full encrypted catalog and authorized feeds. Unchanged blocks are reused. A changed ZIP can still have many different blocks. The backup retains old snapshots and archived versions until you manage storage yourself. To rotate storage, start a new backup in a separate destination, restore and compare it, then decide which older copies to retain. A single snapshot needs all its referenced objects.

## Restore on a clean computer

First practice without any private files using `chatkeeps demo --check`. For your own data, copy the backup folder to a trusted device. For SSH, use the exact location from your receipt, replacing `VAULT_ID` below. Use a new directory for the download.

```sh
chatkeeps pull storage:/backups/VAULT_ID --out ~/downloaded-archive
chatkeeps snapshots ~/downloaded-archive
chatkeeps --vault ~/restored-archive restore ~/downloaded-archive
chatkeeps --vault ~/restored-archive verify
chatkeeps --vault ~/restored-archive status
chatkeeps --vault ~/restored-archive open
```

For a mounted disk, replace `~/downloaded-archive` with the location containing both `objects` and `snapshots`. The default selection is the highest revision. Pass `--snapshot FILE.ck` to select an earlier listed file. Confirm the expected snapshot name against your private record. A server can omit newer snapshots.

Recovery checks the snapshot digest, unlocks the encrypted catalog, verifies every referenced block and client feed, and publishes the new vault only after the checks pass. A failed pull can leave a partial download. Select a new output directory for another attempt. Existing vaults are preserved.

Recovery clears source registrations and client files from the active configuration and pauses remote collection. Check the endpoint and the previous device before running `chatkeeps relay resume`. Re-register sources and issue fresh permissions. Specific grants to previously linked clients are removed. Memories approved for `all` remain available to future linked clients, so review them before linking. A recovered vault keeps the original passphrase and master key. For a new master key, create a fresh vault and import a portable export on trusted storage.

## Keep an offline installer

Save a [portable ZIP](platforms.md) matching the recovery machine and test it offline. For a Python installation, download the wheel and `SHA256SUMS` from [the release](https://github.com/runchar/chatkeeps/releases/tag/v0.2.0). Compare the wheel's SHA-256 with the published checksum. On a computer matching the intended recovery operating system, processor and Python version, cache the wheel and its dependencies.

```sh
python3 -m pip download --only-binary=:all: --dest ./wheelhouse ./chatkeeps-0.2.0-py3-none-any.whl
python3 -m venv ./recovery-env
./recovery-env/bin/python -m pip install --no-index --find-links ./wheelhouse chatkeeps==0.2.0
./recovery-env/bin/chatkeeps demo --check
```

Keep the wheelhouse, a compatible Python installer and these instructions with your recovery media. A matching system can install the archive reader with package indexes disabled. The base package is sufficient for recovery. Rehearse offline installation and refresh the saved copies when changing platform or Python version.

## Export for future readers

```sh
chatkeeps --vault ~/restored-archive export --plaintext --out /secure/owner-copy
```

| File | Contents |
| --- | --- |
| `conversations.jsonl` | One normalized conversation per line, with ordered text messages |
| `approved.json` | All approved entries, including owner-only items |
| `files.json` | Names, providers, account labels, SHA-256 values and output paths |
| `originals/` | Byte-for-byte copies, stored under opaque names |

The export is plaintext and needs a new destination. `--skip-originals` produces the readable views and an empty file inventory. To share a small approved set, see [recipient handoffs](sharing.md). To import a portable copy into another vault, explicitly select `generic` for the conversations and `memories` for the summary file. A backup restore preserves substantially more information, including review history and original versions.
