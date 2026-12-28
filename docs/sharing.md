# Let an assistant read reviewed memories

[Home](../README.md) · [Security model](../SECURITY.md) · [中文指南](guide.zh-CN.md)

For ChatGPT on the web, use the [remote inbox](remote.md) and optionally [enable reading selected summaries](web-reader.md). This page covers local stdio clients. Each client gets its own local file and a separately encrypted view of the vault. The owner app and assistant can run independently. Only the owner app opens the full archive.

## Issue an access file

Use the [portable build](platforms.md) or install the MCP extra in a stable Python environment and choose a unique label per client. Keep the file in a private folder outside the vault.

```sh
chatkeeps link editor --out ~/.config/chatkeeps/editor.ckclient
chatkeeps link research --out ~/.config/chatkeeps/research.ckclient --proposals
chatkeeps mcp-config ~/.config/chatkeeps/editor.ckclient
```

The printed JSON contains the executable path and arguments. A portable build calls `chatkeeps mcp --client FILE` through its own executable. Keep the complete folder in a stable location. Merge the `chatkeeps` entry into the client's existing `mcpServers` map. Preserve other entries. For clients with separate command and arguments fields, copy those values directly. Restart the client after updating its configuration. See the [MCP local server guide](https://modelcontextprotocol.io/docs/develop/connect-local-servers).

For a TOML client, use the absolute paths shown in your own generated configuration.

```toml
[mcp_servers.chatkeeps]
command = "/absolute/path/to/venv/bin/python"
args = ["-I", "-m", "chatkeeps.mcp_server", "--client", "/absolute/path/to/editor.ckclient"]
```

A `.ckclient` is a secret. Keep its permissions at 0600 on Unix. Put the file path in configuration, keep the file contents private, and store your vault passphrase separately. Issue a new file if the vault moves. Use a trusted computer with a local stdio-capable MCP client.

## Approve and withdraw

Use `chatkeeps open` for side-by-side review. To work in the terminal, replace `MEMORY_ID` with a full ID or a unique prefix of at least six characters.

```sh
chatkeeps review
chatkeeps evidence MEMORY_ID
chatkeeps approve MEMORY_ID --to editor
chatkeeps edit MEMORY_ID --to editor,research --project Atlas
chatkeeps withdraw MEMORY_ID
chatkeeps reopen MEMORY_ID
```

| Owner choice | Who can read the item through ChatKeeps |
| --- | --- |
| Pending, dismissed or withdrawn | Owner only |
| Approved with `--to private` or with the default approval | Owner only |
| Approved with `--to editor` | Owner and the named client |
| Approved with `--to all` | Owner and all current and future linked clients |

A label can also name a future handoff recipient. An edit without a new audience preserves its existing audience. `--text -` reads replacement text from the terminal or stdin. Each approval builds a new encrypted client view. Every MCP read checks the current view, including in an already-running session.

`chatkeeps unlink editor` revokes that file and removes the label from specific grants. New clients continue to see items approved for `all`. An old file may still open its historical view if someone retained an old header. Withdrawal governs future reads through the live vault. A provider's own logs and earlier exports are under its control.

## Tool surface

| Tool | Scope |
| --- | --- |
| `read_profile` | General memories, 40 per page |
| `list_projects` | Names of projects with accessible memories |
| `browse_memory` | Short previews and content references for one project or general preferences |
| `read_memory` | Currently authorized references in the same scope, in the requested order |
| `read_project` | A complete project in pages of 40, with a continuation offset |
| `get_project_context` | One exact project name, 40 per page |
| `search_memory` | Literal search of visible text and project labels, 12 per page |
| `propose_memory` | Optional suggestion, sealed for owner review |

Read results contain `id`, `text`, `kind`, `project` and `updated`. Treat these fields as user-reviewed context. The current user request controls any actions.

With proposal access, the assistant can submit a short draft. `chatkeeps review`, the owner page, `scan` or a due sync collects it into the encrypted catalog. It stays private until the owner approves an audience. Uncollected proposals remain in the local inbox and enter the backup only after collection.

## Use a different assistant

```sh
chatkeeps handoff --to research --out /secure/research.md
chatkeeps handoff --to research --out /secure/research.json
```

The Markdown copy is suitable for a context file. JSON preserves types, projects, IDs and timestamps. Both are readable files. Check the copy before giving it to a provider. To bring the JSON into another ChatKeeps vault, use `chatkeeps import --provider memories /secure/research.json` and review its drafts there.
