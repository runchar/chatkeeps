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

4. In ChatGPT, refresh the custom MCP connection and authorize `chatkeeps.read` for `search_memory`, `chatkeeps.propose` for proposals and `offline_access` for renewal. Use `read.ckkey` on the owner's HTTPS authorization page when the page requests reading. The old submission key and existing grants keep their original scopes. Check the requested scopes and host. Credentials belong only in the authorization form.
5. Install the [optional skill](../examples/chatkeeps-web/SKILL.md) in the private web plugin for automatic retrieval on relevant requests. [ChatGPT selects relevant plugins](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt). For a direct check, explicitly select the plugin and request a project lookup.

## Approve and verify

- In `chatkeeps open`, review a proposal and select **ChatGPT on the web**. In the CLI, use `chatkeeps approve MEMORY_ID --to WEB_RECIPIENT`, substituting the exact recipient printed during setup. Separate additional names with commas. The local `all` choice stays local.
- Approving, editing and withdrawing in the CLI or review UI immediately updates the dedicated encrypted view over HTTPS. The server sees only selected text, project and kind. A failed update leaves the last published view potentially readable. Retry with `chatkeeps relay publish`. Daily sync retries pending changes. Pausing automatic updates preserves the existing view. Explicit publication can still apply a withdrawal while paused.
- Check with an invented project and a unique style rule. Ask for work in a new chat that names the project and omits the rule. Verify the marker in the answer and the lookup in the tool activity. Explicitly withdraw the rule and verify a new lookup returns zero matches. Earlier app responses and host memory follow the host's settings.
- Project names match after case and Unicode normalization. Leave both fields empty to retrieve up to eight general preferences. The publisher sends a complete snapshot only when it changes, limited to 256 entries and 32 KiB per encrypted request. The server records only aggregate counters, last request time, result count and view version in `.read-counts.json`. The built-in worker never logs query or result text.
- To disable reading, stop the worker, remove the reader override, reload systemd and keep the original submission-only service. Revoke the ChatGPT connection as needed. Keep the publication and read credentials private. On recovery, pair a fresh web recipient and explicitly review sharing again.

## 在 ChatGPT 中使用已经批准的摘要

1. 先[连接私人收件箱](remote.zh-CN.md)。在本人设备上运行 `chatkeeps relay enable-read --out ./web-setup`，为网页版创建独立接收端。初始共享条数为 0。
2. 将 `reader.json` 安全交给服务器，按上方配置加载，给接收进程增加 `--reader` 参数。把 `read.ckkey` 留在本人设备，只在自己域名的授权页使用。服务器可以解密专门给网页版的摘要，整库密钥由本人保管。
3. 在 ChatGPT 中刷新工具并重新授权。`chatkeeps.read` 用于检索，`chatkeeps.propose` 用于提交，`offline_access` 用于续期。在私人插件中加入[自动检索规则](../examples/chatkeeps-web/SKILL.md)。
4. 打开本机审核页，选择「ChatGPT 网页版」，确认共享。选择「全部本机助手」时，网页端继续保持独立。每次确认、修改或收回网页摘要后，应用按需更新独立副本。网络中断时，旧版可能仍可读。执行 `chatkeeps relay publish` 可立即补发，每日同步也会重试。
5. 用新项目和独特格式做一次验收。在全新对话中只说明项目名和工作内容，让 ChatGPT 自行查询。核对工具调用和输出格式。工具按相关性触发，手动选择插件也可以检索。收回只影响后续检索，已进入聊天的输出由平台管理。

## Pair from a trusted device

Version 0.3.1 adds device confirmation. Launch the connection from your own ChatGPT settings. Verify the HTTPS host and the requested permissions on the authorization page. Use the code displayed in **that same browser tab**, valid for five minutes. Keep both setup folders private. Enter this command on the owner device, substituting your own paths, the visible pairing code and exactly the scopes shown on the page.

```sh
chatkeeps relay confirm-device --config ./inbox-setup/receiver.json --key-file ./web-setup/read.ckkey --pairing YOUR-DEVICE-CODE --scope "chatkeeps.propose chatkeeps.read offline_access"
```

For submission-only access, choose the matching `submit.ckkey` and the submission scopes printed on the page. Select **Finish pairing** in the original tab. The local command sends the matching credential directly to the HTTPS host in the private configuration. The code identifies a pending browser session. Use only a code from a login you initiated. A code received by email, chat or another person could authorize someone else's session. The browser still has to complete the original ChatGPT OAuth flow.

**设备配对**　从自己的 ChatGPT 设置发起连接，核对地址和权限。在本机运行上述命令，填入本人本次授权页显示的编号和权限，再回到同一个浏览器页面点「完成设备授权」。编号有效期五分钟。只送审时使用 `submit.ckkey`，需要读取时使用 `read.ckkey`。长期凭据由本机程序直接交给已配置的 HTTPS 服务器，剪贴板和聊天框只需保留普通文字。只处理本人刚刚发起的连接。
