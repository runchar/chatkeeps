# ChatKeeps format 1

[Home](../README.md) · [Recovery](recovery.md) · [Security](../SECURITY.md)

The reference implementation lives in [vault.py](../src/chatkeeps/vault.py), [library.py](../src/chatkeeps/library.py) and [backup.py](../src/chatkeeps/backup.py). Keep a tagged source copy and a tested wheelhouse for future recovery.

## Archive layout

```text
active vault/                         backup root/<vault-id>/
  HEAD.ck                               snapshots/
  objects/ab/<ciphertext-digest>          <revision>-<header-digest>.ck
  inbox/<proposal-id>.pending           objects/ab/<ciphertext-digest>
  .schedule.json
  .transfer-<target-digest>.json
```

The active vault also uses process locks. A snapshot is a byte copy of the committed `HEAD.ck`. Its name uses a zero-padded 16-digit revision and the lowercase SHA-256 of the header bytes. Objects are shared across snapshots. Each object name is the lowercase SHA-256 of the ciphertext, under a directory named by its first two characters.

## Read a snapshot

1. Check the snapshot filename digest and compare the revision to a separately retained receipt. Decode the UTF-8 JSON header. The `format` string is `chatkeeps/1`. Binary fields use standard Base64.
2. Derive a 32-byte key from the exact passphrase bytes and the header's decoded 16-byte `salt`, using [PyNaCl Argon2id](https://pynacl.readthedocs.io/en/latest/password_hashing/) with `opslimit=3` and `memlimit=67108864`. Passphrase files store one line. The CLI strips trailing CR and LF.
3. Open the decoded `key` envelope with [PyNaCl SecretBox](https://pynacl.readthedocs.io/en/latest/secret/). The output is the randomly generated 32-byte vault key. SecretBox records include the generated nonce and authenticated ciphertext.
4. Open the decoded `catalog` with the vault key and decompress one zlib stream. Decode JSON, enforce the format and compare its `vault` identity to the header. The encrypted catalog contains the revision, originals, threads, plaintext-to-ciphertext block map, memories, links, proposal key and registered sources.
5. Each file description has a plaintext byte `size`, full `sha256` and ordered `parts`. Resolve each part's plaintext SHA-256 using the private `blocks` map. Validate the ciphertext digest and decrypt using the vault key. Require the ASCII prefix `chatkeeps-object-v1` followed by a zero byte. The next byte is `r` for raw or `z` for one zlib stream.
6. Check each plaintext part digest and concatenate in order. Every part except the last has exactly 4 MiB. Confirm total size and full digest. Original file bytes include any contents the adapters did not index. Thread blobs decode as JSON arrays of messages.

The current reader bounds the header at 128 MiB, the decompressed catalog at 256 MiB and each object at 4 MiB plus framing. It rejects linked object paths, overlong decompression output and trailing compressed data. A safe recovery utility writes only to a fresh location and chooses filenames from validated opaque IDs.

## Review and client views

A memory carries a private evidence list, original statement fingerprints, history, a version and its current audience. Each extracted reference binds the conversation ID, message ID and text to a particular archived message array. This keeps the evidence readable after later transcript edits.

A per-client projection contains `id`, `vault` and `items`, encrypted under that client's own random key. Its dictionary key in the header is the opaque client ID. The owner verifies the set of client IDs and compares each decrypted projection to the current approved audience. Client files have format `chatkeeps-client/1` and live outside the vault.

Optional proposals use a client-authenticated packet inside a [sealed box](https://pynacl.readthedocs.io/en/latest/public/) addressed to the owner's inbox. Collection checks the active client, proposal permission, packet ID and field constraints. The owner accepts a proposal only as a pending item. Collection removes successfully incorporated queue files after the catalog commit.

## Commit and recovery semantics

Owner operations take a per-vault file lock and reload the current header. The writer stores new immutable objects first and replaces the complete header atomically in the same directory. Readers observe the previous or the next committed header. Abrupt power loss may leave unreferenced objects. Remote backups enumerate referenced objects only.

A backup sends the selected objects before publishing its snapshot. A restore uses a staging directory on the destination filesystem, verifies the recovered archive, clears active links and source registrations, rotates the proposal key and assigns a fresh vault ID. The result can start a new backup history without overwriting a previous timeline.
