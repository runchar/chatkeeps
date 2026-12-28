# Use approved memories in ChatGPT

[中文](#在-chatgpt-中使用已经批准的摘要) · [Connect an inbox](remote.md) · [Deploy](deploy/README.md)

The default relay accepts proposals. Version 0.3 adds an optional, independent web recipient. Only its explicitly selected summaries reach this view. Your device holds the archive and the approval controls. The relay can decrypt this small view to answer questions while the device is offline.

## Pair once

1. [Pair an HTTPS inbox](remote.md) first. On the owner's device run `chatkeeps relay enable-read --out ./web-setup` in a private directory outside the vault. It creates a new recipient with a random suffix. `chatkeeps relay status` shows its name. This command selects zero memories.
2. Copy only the new `reader.json` securely to the server alongside `receiver.json`. Protect both as service credentials. Keep `read.ckkey` on the owner device. The new file contains the key for the selected summaries. The key for the private archive stays on the owner device.
3. Start the current receiver with both `--chatgpt-oauth` and `--reader /path/to/reader.json`. For the [bundled service](deploy/README.md), install the following override using `sudo systemctl edit chatkeeps-relay.service` after storing the new credential at `/etc/chatkeeps/reader.json` with mode `0600`. Reload systemd and stop the worker once. The socket starts it on the next request.

```ini
[Service]
LoadCredential=reader.json:/etc/chatkeeps/reader.json
ExecStart=
ExecStart=/opt/chatkeeps/bin/chatkeeps relay serve --config ${CREDENTIALS_DIRECTORY}/receiver.json --reader ${CREDENTIALS_DIRECTORY}/reader.json --state /var/lib/chatkeeps-relay/queue --port 8787 --socket-activated --chatgpt-oauth
```

4. In ChatGPT, refresh the custom MCP connection and authorize `chatkeeps.read` for the five read tools, `chatkeeps.propose` for proposals and `offline_access` for renewal. Choose [device confirmation](#pair-from-a-trusted-device) on your trusted computer. The previous submission key and grants keep their original scopes. If the screen still shows just submission, finish that connection, refresh tools in the ChatGPT plugin settings and reconnect once. Check that the authorization page now includes `chatkeeps.read`.
5. Install the [optional skill](../examples/chatkeeps-web/SKILL.md) in the private web plugin for automatic retrieval on relevant requests. [ChatGPT selects relevant plugins](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt). For a direct check, explicitly select the plugin and request a project lookup.

### Choose how to read

Use the existing encrypted snapshot with reader 0.4 or later. Refresh the tool list once after an upgrade. Each lookup checks the currently approved selection. Only the assistant sees the conversation and decides what to retrieve.

| Goal | Tool | Result |
| --- | --- | --- |
| Resolve an uncertain name | `list_projects` | Visible names, counts and a separate count of general preferences |
| Read broadly | `read_project` | One named project's approved summaries |
| Explore a directory | `browse_memory` | Short verbatim titles, types and content IDs |
| Follow a lead | `read_memory` | Up to 40 chosen IDs in the same project, in the requested order |
| Find a phrase | `search_memory` | Literal matches for a short topic within the chosen project |

For example, a project handover can draw on the entire project. A question about one chart might need just two directory entries. For general preferences use an empty project in browse, selected reads or search. Keep the original spelling when similar names collide. A blank search topic returns a page of all summaries in scope. A topic with zero matches returns an empty page. Try a shorter phrase or browse instead.

Each page has a count, total and `next_offset` (null at the end). The page size is 40. Continue by passing that offset to the same tool with unchanged filters. Lists reflect the current view on each call. After edits or revocations, refresh the directory if a reference becomes unavailable. Titles are previews. Read the chosen summaries for full details. The service computes them on demand from the approved view.

### Use natural requests in new chats

Add the following text to **ChatGPT → Settings → Personalization → Custom Instructions** if a natural request skips the lookup. Keep your existing instructions. Replace the display name if you chose another one.

> For a named project, consult ChatKeeps Web before doing the work. Choose whether to read the project, explore its directory, open selected entries or search by topic. Follow up when needed. For general preferences, use the general scope. Send only non-sensitive project names, short topics, returned IDs and offsets. Skip temporary chats, sensitive requests and opt-outs. Use the relevant context and follow my current instructions.

A lookup happens during a response. The model decides when to use the connection. One successful direct tool request verifies access. A separate new chat without mentioning the tool tests automatic retrieval. [ChatGPT custom instructions](https://help.openai.com/en/articles/8096356-chatgpt-custom-instructions) are account settings. The app keeps approval in the local vault.

## Approve and verify

- In `chatkeeps open`, review a proposal and select **ChatGPT on the web**. In the CLI, use `chatkeeps approve MEMORY_ID --to WEB_RECIPIENT`, substituting the exact recipient printed during setup. Separate additional names with commas. The local `all` choice stays local.
- Approving, editing and withdrawing in the CLI or review UI immediately updates the dedicated encrypted view over HTTPS. The server sees only selected text, project and kind. A failed update leaves the last published view potentially readable. Retry with `chatkeeps relay publish`. Daily sync retries pending changes. Pausing automatic updates preserves the existing view. Explicit publication can still apply a withdrawal while paused.
- Check with an invented project and a unique style rule. Ask for work in a new chat that names the project and omits the rule. Verify the marker in the answer and the lookup in the tool activity. Explicitly withdraw the rule and verify a new lookup returns zero matches. Earlier app responses and host memory follow the host's settings.
- The publisher sends a snapshot when it changes, limited to 256 entries and 32 KiB per encrypted request. The local relay file `.read-counts.json` holds only aggregate and per-tool call counters, last operation, time, returned count and view version. Request terms, titles, selected IDs and results stay out of those counters.
- To disable reading, stop the worker, remove the reader override, reload systemd and keep the original submission-only service. Revoke the ChatGPT connection as needed. Keep the publication and read credentials private. On recovery, pair a fresh web recipient and explicitly review sharing again.

## 在 ChatGPT 中使用已经批准的摘要

1. 先[连接私人收件箱](remote.zh-CN.md)。在本人设备上运行 `chatkeeps relay enable-read --out ./web-setup`，为网页版创建独立接收端。初始共享条数为 0。
2. 将 `reader.json` 安全交给服务器，按上方配置加载，给接收进程增加 `--reader` 参数。把 `read.ckkey` 留在本人设备，按下文的设备配对流程连接。服务器可以解密专门给网页版的摘要，整库密钥由本人保管。
3. 在 ChatGPT 中刷新工具并重新授权。`chatkeeps.read` 用于检索，`chatkeeps.propose` 用于提交，`offline_access` 用于续期。在私人插件中加入[自动检索规则](../examples/chatkeeps-web/SKILL.md)。
4. 打开本机审核页，选择「ChatGPT 网页版」，确认共享。选择「全部本机助手」时，网页端继续保持独立。每次确认、修改或收回网页摘要后，应用按需更新独立副本。网络中断时，旧版可能仍可读。执行 `chatkeeps relay publish` 可立即补发，每日同步也会重试。
5. 用新项目和独特格式做一次验收。在全新对话中只说明项目名和工作内容，让 ChatGPT 自行查询。核对工具调用和输出格式。工具按相关性触发，手动选择插件也可以检索。收回只影响后续检索，已进入聊天的输出由平台管理。

### 自主查阅

在 0.4 及以上版本刷新工具列表，沿用原有的授权和网页副本。需要了解整个项目时用 `read_project`。寻找具体依据时可先用 `browse_memory` 浏览摘要开头，再将选中的编号交给同项目的 `read_memory`。项目名存疑时用 `list_projects` 核对名称和条数。查找原词用 `search_memory`，查询词留空时按页读取。通用偏好使用空项目名。

每页最多 40 条。返回的 `next_offset` 指向下一页，值为 null 时已读完。目录编号跟随内容，编辑或收回后按最新授权重新读取。每次查阅都从获准的副本生成结果，模型可以继续查阅，也可以在证据充足时结束。

### 让普通请求触发检索

在 ChatGPT 的「设置 → 个性化 → 自定义指令」中保留原有内容，按需追加以下通用规则。插件名称与自己的实际设置保持一致。

> 使用 ChatKeeps Web 时遵循以下约定。每次我请你为具名项目完成任务时，先主动查阅该项目已授权的记忆。根据当前问题自行选择整项目阅读、浏览目录后选读、按关键词查找等方式，线索不足时可以继续查阅。项目名不明确时可查项目列表。需要沿用一般习惯时查通用偏好。只发送必要的非敏感项目名、短主题、条目编号和分页参数，跳过临时聊天、敏感内容和我要求不用记忆的情况。只参考相关记忆，以我当前要求为准。通常直接给结果，无须说明检索过程。

验证时先保留一条待审的虚构规则，在新聊天里给出项目名和任务，查看查询计数是否增加、命中数是否保持原值。审核通过后另开新聊天，再给出普通任务，核对输出和计数。若插件设置里只有投递权限，先恢复投递连接，再点「刷新工具」并重新连接。在授权页核对 `chatkeeps.read` 后完成配对。工具由模型按需选择，调用次数以服务端和聊天记录为准。

## Pair from a trusted device

Version 0.3.1 adds device confirmation. Launch the connection from your own ChatGPT settings. Verify the HTTPS host and the requested permissions on the authorization page. Use the code displayed in **that same browser tab**, valid for five minutes. Keep both setup folders private. Enter this command on the owner device, substituting your own paths, the visible pairing code and exactly the scopes shown on the page.

```sh
chatkeeps relay confirm-device --config ./inbox-setup/receiver.json --key-file ./web-setup/read.ckkey --pairing YOUR-DEVICE-CODE --scope "chatkeeps.propose chatkeeps.read offline_access"
```

For submission-only access, choose the matching `submit.ckkey` and the submission scopes printed on the page. Select **Finish pairing** in the original tab. The local command sends the matching credential directly to the HTTPS host in the private configuration. The code identifies a pending browser session. Use only a code from a login you initiated. A code received by email, chat or another person could authorize someone else's session. The browser still has to complete the original ChatGPT OAuth flow.

**设备配对**　从自己的 ChatGPT 设置发起连接，核对地址和权限。在本机运行上述命令，填入本人本次授权页显示的编号和权限，再回到同一个浏览器页面点「完成设备授权」。编号有效期五分钟。只送审时使用 `submit.ckkey`，需要读取时使用 `read.ckkey`。长期凭据由本机程序直接交给已配置的 HTTPS 服务器，剪贴板和聊天框只需保留普通文字。只处理本人刚刚发起的连接。
