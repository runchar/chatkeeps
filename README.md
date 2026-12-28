<p align="center"><img src="src/chatkeeps/web/mark.svg" width="72" height="72" alt=""></p>

# ChatKeeps

**A private home for your AI conversations and the memories worth carrying forward.**

[简体中文](README.zh-CN.md) · [Try the demo](#try-it-with-fictional-conversations) · [Import formats](docs/imports.md) · [Backup and recovery](docs/recovery.md) · [Local MCP](docs/sharing.md) · [ChatGPT & remote MCP](docs/remote.md) · [Security](SECURITY.md)

ChatKeeps keeps an encrypted copy of the files you choose, builds a searchable conversation archive, and suggests memories from your own words. Read the original statement beside each draft. Edit the summary, save it for yourself, or share it with selected assistants.

If a provider shuts down, restore the files on a new computer, read your conversations in JSONL, and hand a new assistant a small set of reviewed memories.

![The local review screen with fictional coastal survey conversations, original evidence and a private-by-default sharing selector](docs/images/review.png)

## Download for your computer

[Windows x64](https://github.com/runchar/chatkeeps/releases/download/v0.4.0/ChatKeeps-0.4.0-windows-x64.zip) · [macOS Apple Silicon](https://github.com/runchar/chatkeeps/releases/download/v0.4.0/ChatKeeps-0.4.0-macos-arm64.zip) · [Linux x64](https://github.com/runchar/chatkeeps/releases/download/v0.4.0/ChatKeeps-0.4.0-linux-x64.zip)

Extract the complete folder. Open **Try demo** for fictional data or **Start ChatKeeps** for your own vault. Windows uses a .cmd launcher, macOS a .command file, and Linux a .sh script. The ZIPs include Python, local MCP, SFTP, the remote receiver and bilingual guides. [Platform details, verification and source installs](docs/platforms.md) · [Checksums](https://github.com/runchar/chatkeeps/releases/download/v0.4.0/SHA256SUMS)

## Capture new preferences during a ChatGPT conversation

Open **Assistants → Connect ChatGPT**, pair your own HTTPS receiver, and authorize it in a supported ChatGPT workspace. You can ask once per conversation or [opt into automatic proposals across chats](docs/remote.md#automatic-proposals-across-chats). **Collect proposals** brings short summaries into your private review queue. Daily sync can collect them for you.

Each proposal sends one summary. For the reverse direction, [enable a separate web recipient](docs/web-reader.md). ChatGPT can read a project, browse a directory of previews, open selected entries or search for a short phrase. The assistant chooses what to read from the summaries you explicitly shared, even when your computer is offline. Keep full web transcripts and attachments via official exports. [Connect from a web chat](docs/remote.md) · [Deploy on a small server](docs/deploy/README.md)

## Try it with fictional conversations

With [uv](https://docs.astral.sh/uv/guides/tools/) and Git, run one command.

```sh
uvx --from 'git+https://github.com/runchar/chatkeeps.git@v0.4.0' chatkeeps demo
```

The demo opens a temporary archive in your browser. Try editing a draft, choosing the fictional **studio** client, and withdrawing the memory. Personal file imports are disabled in the demo. For a terminal-only recovery exercise, add `--check`.

## Create your archive

For a source installation, use Python 3.11 or newer. See [PowerShell commands](docs/platforms.md#windows) for Windows. On macOS and Linux use the following commands.

```sh
git clone --branch v0.4.0 --depth 1 https://github.com/runchar/chatkeeps.git
cd chatkeeps
python3 -m venv .venv
source .venv/bin/activate
python -m pip install '.[mcp,sftp]'
chatkeeps init
chatkeeps open
```

Choose a unique passphrase and save it separately from your backups. **Recovery requires the passphrase.** The default vault is `%LOCALAPPDATA%\ChatKeeps\Vault` on Windows and `~/.local/share/chatkeeps` on macOS and Linux. Set `CHATKEEPS_HOME` to choose another location before initializing. Install with `python -m pip install .` for the archive and review UI alone.

The review app binds to loopback, uses bundled assets, and locks after 15 minutes of inactivity. Click **Import** and select an export, or use the CLI.

| What you have | What ChatKeeps reads |
| --- | --- |
| [ChatGPT export](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data) | ZIP or JSON, including numbered shards and the current chat branch |
| [Claude export](https://support.claude.com/en/articles/9450526-export-your-claude-data) | ZIP or JSON with `chat_messages` |
| Codex or Claude Code sessions | Local JSONL or Zstandard-compressed JSONL, one session per file |
| Another chat tool | [Generic conversation JSON](examples/conversation.json) or JSONL |
| Previously saved preferences | [Memory list](examples/memories.json) imported as private drafts |

A new web export updates the full archive independently of submitted summaries. Local log folders can be scanned automatically. ChatKeeps works without provider credentials, a paid API, or a hosted database. See [source selection and extraction](docs/imports.md).

## Keep the original, share the summary

```sh
chatkeeps import examples/conversation.json
chatkeeps import --provider memories examples/memories.json
chatkeeps review
chatkeeps link studio --out ~/studio.ckclient
chatkeeps open
```

Paste the printed MCP configuration into your client. In the review screen choose **Only me**, a named client, or **All linked assistants**. The last choice includes future clients. A client sees only its approved summaries, types, project labels, IDs and update times. The source conversation and draft queue stay in the owner's archive.

The default MCP tools are read-only. The optional `--proposals` flag lets an assistant submit drafts for review. For an assistant without MCP, use `chatkeeps handoff --to studio --out ~/studio.md`. [Manage access and withdrawal](docs/sharing.md).

## Back up on your schedule

```sh
chatkeeps source add codex ~/.codex/sessions
chatkeeps source add claude-code ~/.claude/projects
chatkeeps source add chatgpt ~/Exports/ChatGPT
chatkeeps sync --to /path/to/backup
```

Choose only the directories you use. To send encrypted snapshots to an existing SSH storage account, first configure a trusted host alias and an existing backup directory.

```sh
chatkeeps sync --now --to sftp://storage/backups
chatkeeps sync --daily --to sftp://storage/backups
```

A regular sync runs at most once per 24 hours per vault. `--daily` keeps a foreground process asleep between runs. `--now` starts an explicit manual run. An unchanged remote backup with a matching receipt opens **zero SSH connections**. A changed backup uses one SFTP connection, publishing the encrypted objects before the recovery point. The optional rsync transport uses two transfers. Each recovery point includes a full encrypted catalog. A paired HTTPS inbox adds one check per sync and a receipt when it delivers items.

## Take it with you

```sh
chatkeeps verify
chatkeeps export --plaintext --out /path/to/new-private-folder
```

The owner export includes the original files, a checksum inventory, readable conversations and approved memories. It contains **plaintext**, including private material. Store it on an encrypted volume. Use a scoped handoff for sharing.

[Practice a restore](docs/recovery.md) · [Understand the file format](docs/format.md) · [Contribute](CONTRIBUTING.md) · [MIT license](LICENSE)

ChatKeeps is an early release. Keep an independent copy of your exports and test recovery before relying on a single archive. The sample data and screenshots are fictional.
