# Security and privacy

ChatKeeps is an early release for a single owner on a trusted computer. It has not had an independent security audit. Preserve a separate, verified copy of important exports while evaluating it.

## Report a vulnerability

Use [GitHub private vulnerability reporting](https://github.com/runchar/chatkeeps/security/advisories/new). Include the version, platform, expected behavior and a minimal reproduction using fictional data. Keep personal conversations, passphrases, access files, recovery material and real server addresses out of reports and public issues.

## Trust boundaries

| Boundary | Protection | What remains visible |
| --- | --- | --- |
| Vault at rest | Random vault key, passphrase-derived wrapping key and authenticated encryption | Format, random vault ID, salt, opaque feed IDs, counts and ciphertext sizes |
| Backup host | Local encryption before transfer, pinned SSH host, objects before snapshots | File sizes, transfer times, revision numbers, shared blocks and client count |
| Owner interface | Local loopback, random session token, exact host and origin checks, bundled resources, idle lock | The active browser, its extensions and the local account can access displayed data |
| MCP client | Independent read key per client, separate encrypted projection, explicit grants | Its authorized summaries and metadata, plus the encrypted header and its size |
| Handoff | Recipient-filtered export created at the owner's request | Readable text, available to any recipient or service holding a copy |
| Full owner export | Explicit `--plaintext` acknowledgment and a new destination | Conversations, private memories and original files in plaintext |

### Protect the owner device

Keep the passphrase unique, long and available offline. A generated `.ckkey` file has the same authority as that passphrase. Keep it outside the vault and separate from every backup. If both recovery material and passphrase are lost, the encrypted archive is unrecoverable.

Use a trusted browser profile. Keep a printed `--no-open` URL private, including its fragment. The app removes the fragment from the loaded page, sends the token in a request header and serves the UI with a restrictive content security policy. The lock ends the local review session. Other processes, including an explicitly started daily sync, have their own lifetime.

An agent with shell or filesystem access under your account may already be able to read other applications' logs, credentials and clipboard. MCP scopes apply to the tools in this package. For stronger isolation use OS permissions, a separate account or a sandbox around the assistant. Treat local classifier binaries as trusted software. Keep models and executables outside untrusted import directories.

### Control what travels

Source ZIPs and logs can include private attachments, secrets and account data. Review a file's scope before importing it. Filters reduce accidental suggestions. They cannot establish that every remaining sentence is safe to share. Review summary text, project label, audience and original evidence. A summary may contain an exact phrase from the source.

Each `.ckclient` is a bearer secret. Revocation changes the current feed. Already-delivered text and historical encrypted feeds available to someone who kept the corresponding client key can remain readable. A symmetric client key can also create messages for that client. Owner verification recomputes the intended content of every live feed.

Consider all imported text and client proposals untrusted. Treat them as data when using an assistant. Project labels and reviewed text can themselves contain unwanted instructions.

### Plan recovery

A storage provider can delete snapshots, replay an older backup or refuse service. Preserve a separate receipt for your latest expected snapshot and keep another copy on an independent medium. Test an actual restore. A verified backup proves the selected contents were readable at verification time.

ChatKeeps retains original versions, old snapshots and review history. Dismissal and withdrawal change sharing state. They do not securely erase the original material, filesystem snapshots or earlier backups. Choose retention and deletion policies that cover all copies, including plaintext exports.

See [format details](docs/format.md), [offline recovery](docs/recovery.md) and [MCP permissions](docs/sharing.md).
