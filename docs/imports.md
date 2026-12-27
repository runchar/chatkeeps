# Import conversations and existing memories

[Home](../README.md) · [中文指南](guide.zh-CN.md) · [Recovery](recovery.md)

ChatKeeps treats the file you select as the original. It saves the complete bytes inside the encrypted vault and creates a separate view for searching and extracting drafts. Work with exports from accounts you control. An export ZIP may contain other account data alongside your chats.

## Select the source

| CLI provider | Input | Directory scan |
| --- | --- | --- |
| `chatgpt` | ZIP or JSON with a conversation `mapping` | Top-level ZIP and JSON |
| `claude` | ZIP or JSON with `chat_messages` | Top-level ZIP and JSON |
| `codex` | One session per `.jsonl` or `.jsonl.zst` | Recursive session files |
| `claude-code` | One session per `.jsonl` or `.jsonl.zst` | Recursive session files |
| `generic` | Conversation objects with `messages` | Top-level JSON, JSONL and ZIP |
| `memories` | A JSON list of summaries or a handoff with `items` | Top-level JSON |
| `auto` | Detect schema in a selected ZIP, JSON or session log | Top-level ZIP and JSON |

For a web account, request a copy using the [ChatGPT export instructions](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data) or [Claude export instructions](https://support.claude.com/en/articles/9450526-export-your-claude-data). Move each completed download to a dedicated folder. Each new download extends your archive. The collector reads local files and never needs a browser cookie or account password.

```sh
chatkeeps import --provider chatgpt --account personal ~/Exports/ChatGPT/export.zip
chatkeeps import --provider claude --account studio ~/Exports/Claude/conversations.json
chatkeeps import --provider generic examples/conversation.json
chatkeeps import --provider memories examples/memories.json
```

Use stable, different account labels for separate accounts. A conversation key combines provider, account and source ID. Repeated copies of an identical file for one account are skipped. A newer transcript updates search results, while the earlier file and evidence remain available. Prefer a stable ID, message IDs and update time for custom formats.

### What gets indexed

* ChatGPT follows the parent chain from the active node. Missing or cyclic chains produce an archive-only view. Alternate branches, attachments and tool records remain in the original ZIP.
* Claude reads human and assistant turns. For coding agents, the index keeps text turns, skips recognized wrappers and tool results, and favors structured Codex messages over repeated event streams. Recognized child sessions are archive-only. Use `--child` to mark a log manually.
* Recognized temporary, group, incognito and memory opt-out flags suppress draft extraction. Selecting such a file still archives its original bytes. Keep material you want excluded from the archive outside the selected sources.
* The parser recognizes the layouts illustrated in [the synthetic fixtures](../src/chatkeeps/demo.py). Provider formats can change. Check the import counts and compare a few conversations with the source.

### Generic transcripts

Start from [conversation.json](../examples/conversation.json). Use a JSON array, one JSON object, or one conversation object per line with `--provider generic`. Use `role` values `user` and `assistant`, and provide `text` or `content`. Supported timestamps include ISO 8601 strings and numeric Unix seconds or milliseconds. `"extract": false` on a conversation or message preserves it for reading while excluding it from suggestions.

For an older export with ordered `threads.jsonl` and `messages.jsonl`, the [conversion example](../examples/convert_pairs.py) joins each thread to its messages. It expects thread IDs, message counts and one-based message ordinals in thread order. It checks completeness and writes to a new owner-only file. Run it in the source checkout on encrypted storage.

```sh
python examples/convert_pairs.py /path/to/paired-export --out /secure/converted.jsonl
chatkeeps import --provider generic /secure/converted.jsonl
```

The converter sets archive-only mode by default because an older export can omit privacy flags. Add `--allow-drafts` when the individual statements are eligible for extraction. Subagent and multi-participant records remain excluded. The intermediate JSONL contains plaintext.

### Saved preferences

Import a list of strings, objects with `text`, or a ChatKeeps JSON handoff. Optional keys are `project` and `kind` (`preference`, `fact`, `decision`, `other`). See [memories.json](../examples/memories.json). A file from a different application may need conversion to this shape.

The importer queues each accepted item for fresh review. Old audience labels and permissions stay in the encrypted original. The `skipped` count covers blocked, unapproved, oversized and sensitive entries. To add one preference directly, run `chatkeeps remember` in a terminal. This keeps the text out of shell history.

## How suggestions work

English and Chinese rules select short clauses that look like durable preferences, personal facts and settled decisions. They check for known opt-outs, temporary requests, quoted examples, contact details and credential-like strings before classification. They can miss a preference or infer the wrong scope. Read the source and adjust the wording before sharing. A short source clause can appear verbatim in a draft.

```sh
chatkeeps import --archive-only /path/to/conversations.json
chatkeeps extract
chatkeeps review
chatkeeps evidence MEMORY_ID
```

`--archive-only` skips the initial extraction. A later explicit `extract` revisits eligible messages. Duplicate wording and earlier dismissals are remembered. Similar ideas phrased differently may still need human review.

### Optional local classification

On Windows, macOS and Linux, supply a trusted local GGUF and a compatible `llama-completion` executable. The prompt uses ChatML formatting. The optional classifier receives prefiltered clauses through a local owner-only named pipe on Windows or through standard input on macOS and Linux. It may return a preference, fact, decision or rejection label. Summary text stays tied to the owner's statement.

```sh
chatkeeps extract --model /models/local.gguf --llama /path/to/llama-completion
```

The classifier requests offline mode, two threads, at most 20 seconds per call and a shared 45-second budget per run. After a timeout or failure, explicit rule matches still work. The executable runs under your OS account. Verify its provenance before giving it private inputs.

## Limits and failure behavior

The file ceiling is 32 GiB. A selected ZIP may contain at most 100,000 members, with up to 10,000 matching conversation parts and 4 GiB of declared conversation data. The reader accepts `conversations.json` and `conversations-N.json` at the root or one directory deep. Session logs have a 4 GiB decompressed limit and a 64 MiB line limit. Memory-list JSON is capped at 16 MiB.

A JSON conversation and a log's normalized messages are held in memory during parsing. Use smaller exports for unusually long conversations. Large untrusted archives can consume significant memory. A failed CLI import rolls back its batch. A folder scan isolates malformed files and retries them next time. A browser upload commits each selected file separately.
