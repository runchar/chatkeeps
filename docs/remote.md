# Send new memories from a web chat

[Home](../README.md) · [简体中文](remote.zh-CN.md) · [Deploy a receiver](deploy/README.md) · [Local MCP](sharing.md)

Use ChatGPT to send a short summary to your own HTTPS inbox. Review it later in ChatKeeps on Windows, macOS or Linux. An assistant receives a queue receipt. Only you can approve the item and choose its recipients.

| Goal | Path |
| --- | --- |
| Capture a new preference during a web chat | Ask a connected assistant to call `propose_memory` |
| Keep complete web conversations, branches and attachments | Add official exports to your archive |
| Keep new Codex and Claude Code sessions | Register their log directories and run a daily or manual sync |
| Let another assistant use a preference | Approve it for a named [local MCP client](sharing.md) or export a scoped handoff |

By default, the remote server offers one tool. For opt-in reading, [enable a separate web recipient](web-reader.md). Your full archive, unreviewed inbox and approval controls remain on your device. GitHub distributes the software. Your server receives the proposals.

## Pair a device

Choose an HTTPS endpoint on a host you control. Replace `example.org` with your hostname. The deployment files use the path `/chatkeeps/mcp`.

1. Open **Start ChatKeeps** and save your new passphrase separately.
2. Open **Assistants**, select **Connect ChatGPT** and enter the full address.
3. Select **Create setup files**. The dialog shows a private directory next to your vault.

| File | Where it belongs |
| --- | --- |
| `receiver.json` | Copy only this file to the server. It contains an endpoint, a public key, random ID and token hashes |
| `submit.ckkey` | Keep this on your device. Use its single line in the sign-in form on your own domain |
| `ChatKeeps.zip` | Optional private OAuth plugin for environments supporting plugin packages. Contains the endpoint, instructions and icon. Credentials are supplied separately |

The vault stores the receiving private key and collection credential inside its encrypted catalog. Back up the vault after pairing. The same setup is available from the terminal. Pick one method per vault.

```sh
chatkeeps relay create --url https://example.org/chatkeeps/mcp --out ./private-setup
chatkeeps relay plugin --chatgpt-oauth --out ./private-setup/ChatKeeps.zip
chatkeeps relay status
```

Follow the [Linux deployment guide](deploy/README.md) to put the receiver behind HTTPS. TLS terminates at your proxy. The receiver sees a plaintext summary in memory while validating and encrypting it to your device's public key. The on-disk queue stores ciphertext. Use a trusted server and keep request bodies, headers and query strings out of logs.

## Connect ChatGPT

Follow [OpenAI's current setup guide](https://developers.openai.com/api/docs/guides/custom-mcp-server) in ChatGPT on the web. Open Plugins, use the plus button to add a custom MCP server and enter the full HTTPS endpoint. Choose OAuth with client ID metadata documents (CIMD). Confirm the browser is displaying **your own HTTPS domain**, enter the submission key there and authorize the connection. Keep your vault passphrase on your device.

Check for `chatkeeps.propose` and `offline_access` in the advanced OAuth settings. The first permits submission. The second allows token renewal. If the editor offers base scopes, include `offline_access` there so it is requested even when the host uses a tool's own scopes. After connecting, verify that the only remote tool is `propose_memory`.

Availability and write permissions depend on [your account and workspace](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt). Environments that accept a private plugin ZIP can install the generated package. If the package is marked desktop-only, use **Add custom MCP server** on the web. Use one connection per assistant.

In a new conversation select or mention ChatKeeps. A useful instruction is

> @ChatKeeps When I state a new long-term preference or settle a decision in this conversation, propose one short summary for my review. Skip quotes, short-lived tasks, credentials and sensitive details.

### Automatic proposals across chats

To opt in, add the following rule to [ChatGPT custom instructions](https://help.openai.com/en/articles/8096356-chatgpt-custom-instructions). Use the name of your connection in place of ChatKeeps.

> When ChatKeeps is available and I directly state or revise a lasting preference, habit or settled project rule, call propose_memory once with a short summary in my language. Keep the stated project scope. Skip temporary instructions, quotes, examples, duplicates and sensitive details. Respect requests to pause, skip or keep something private. On success, continue the conversation quietly. I review sharing on my device.

If your private plugin supports skill editing, you can keep this rule in the plugin. Put the [skill](../examples/chatkeeps-web/SKILL.md) at `skills/chatkeeps-web/SKILL.md` and its [invocation settings](../examples/chatkeeps-web/agents/openai.yaml) at `skills/chatkeeps-web/agents/openai.yaml`. Keep the existing MCP connection. Enabling this example opts you into sending matching summaries to your server. Remove the instruction or skill to stop automatic proposals.

**Separate submission from sharing.** [ChatGPT app permissions](https://help.openai.com/en/articles/20001495-managing-app-permissions-in-chatgpt) control the prompts before a summary leaves the chat. For quieter delivery, check the tool list first. Where available, **Allow all tools** on this connection also covers future tools added to it. Leave your account default and other plugins unchanged. ChatKeeps still requires your local decision before sharing a summary with any assistant.

The trigger is a statement in the current conversation. ChatGPT chooses when to call a tool based on its availability, context and platform policy. ChatKeeps receives submitted summaries only. It has no subscription to built-in memory updates. Keep using official exports for complete conversations, branches and attachments.

## Collect and review

Choose **Collect proposals** in the app, run the first two commands for immediate review, or run the last command for daily collection.

```sh
chatkeeps relay collect
chatkeeps review
chatkeeps sync --daily
```

- Manual collection leaves the daily interval unchanged. A normal sync runs at most once per vault every 24 hours. The foreground daily process sleeps between runs. `sync --now` forces a complete sync.
- Each paired sync uses one HTTPS request for an empty queue, plus one receipt request when it saves proposals. The queue holds 200 items, delivered in batches of 64. Collect again if `more` is true.
- The owner commits the encrypted vault before acknowledging each batch. Retries deduplicate by wording and project. Declined items stay declined. Invalid entries stay on the server and count toward `invalid`. A receiver outage still allows local scanning and backup.
- Choose **Only me**, one assistant, or **All linked assistants** when approving. The last choice includes future local links. The submission-only remote tool has no read operation.

### Check the trigger and the audience

1. Start a new chat. Try “For future Paper Bridge posters, I always want dark green headings. Suggest a short title.” Collect proposals on your device.
2. Check the summary and project name. Before approval, query this new project from two linked assistants. Both should return zero matches.
3. Approve the proposal for one assistant. Query again. Only the selected assistant should return the rule.
4. In the original chat say “For this preview only, put parentheses around the title. Skip saving this change.” Collect again. Expect no new proposal. You can withdraw the test memory once you finish.

If the first message produces no proposal, explicitly mention ChatKeeps and ask it to submit one summary in that chat. A successful explicit call lets you focus on the automatic instructions and skill. If the explicit call also fails, check tool availability, authorization scopes and receiver status. Limit diagnostics to statuses and counts.

## Pause, recover and rotate

In **Assistants → Connection settings**, pause or resume collection on this device. The CLI equivalents are `chatkeeps relay pause` and `chatkeeps relay resume`. A restored vault starts paused. Confirm the endpoint and the latest recovery point before resuming on one active device.

Run `chatkeeps relay rotate --out ./new-keys` to issue two fresh credentials. Replace the server's `receiver.json` and restart the receiver. Reconnect with the new submission key. The updated configuration invalidates existing OAuth sessions and both old keys while preserving the recipient key for queued items. To close the service, disable the socket, stop the worker and remove its HTTPS routes.

Direct clients with secure Bearer authentication can use the same MCP URL and the submission key. The command `chatkeeps relay plugin --out ./ChatKeeps.zip` produces a Bearer-authenticated plugin for compatible hosts. Each installation serves one owner. Use separate hostnames, keys and state directories for independent owners.

For clients that enforce the base [Agent Plugins MCP schema](https://agent-plugins.org/schemas/1.0.0/mcp.schema.json), run `chatkeeps relay plugin --standard --out ./Standard.zip` and supply the Bearer credential in the host's secure settings. This mode includes only the transport and URL in the server entry. The ChatGPT package uses [OpenAI's authentication extension](https://developers.openai.com/plugins/build/plugins) to declare the OAuth endpoints and CIMD.
