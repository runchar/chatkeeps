# 在 ChatGPT 对话里提交记忆

[项目首页](../README.zh-CN.md) · [English](remote.md) · [服务器安装](deploy/README.md) · [本机 MCP](sharing.md)

ChatGPT 可以把当前对话中的长期偏好、明确决定或个人背景提炼成一条摘要，发送到你自己的 HTTPS 收件箱。你在 Windows、macOS 或 Linux 上收取并审核，决定是否保存，以及哪些助手可以读取。

| 目的 | 使用方式 |
| --- | --- |
| 随聊随记 | 在接入 ChatKeeps 的对话里启用记忆提议。后续新摘要可以直接送审，省去反复导出 |
| 完整保留历史 | 用官方导出保留对话、分支和附件。Codex、Claude Code 的本地日志可以按日增量归档 |
| 让其他助手了解你 | 在本机审核页明确选择授权对象，再通过[本机 MCP](sharing.md) 或交接文件读取 |

这里的「收件箱」由你控制。公开 GitHub 仓库只分发软件。远程接口只提供一个写工具 `propose_memory`，查看历史、审批、收回以及分配权限都留在本机。

## 1. 在常用电脑配对

准备一个自己控制的 HTTPS 域名。以下示例统一使用 `https://example.org/chatkeeps/mcp`，部署时换成你的真实地址。

1. 解压下载的程序，打开 **Start ChatKeeps**，首次使用时设置并另存档案密码。
2. 进入「助手接入」，点击「连接 ChatGPT」。填写完整 HTTPS 地址并生成配置文件。
3. 在弹出的「远程收件箱设置」中找到配置目录。浏览器只显示文件位置。记下该位置，按下表分别保管。

| 文件 | 存放与用途 |
| --- | --- |
| `receiver.json` | 仅将这一份传到服务器，包含接收公钥、地址和随机凭据的校验值 |
| `submit.ckkey` | 留在本机。连接时在自己域名的授权页输入里面的一行密钥，权限仅限提交 |
| `ChatKeeps.zip` | 支持私人插件包的环境可以用它加载工具和提炼规则。包含你的域名，密钥单独保管 |

收取凭据和解密私钥由本机档案加密保存。完成配对后做一份新的[备份](guide.zh-CN.md#3-控制同步成本)。

命令行也能完成配对。下方命令与界面操作二选一。Windows 便携版请在 PowerShell 中将 `chatkeeps` 写成 `.\chatkeeps.exe`，macOS 和 Linux 便携版写成 `./chatkeeps`。

```sh
chatkeeps relay create --url https://example.org/chatkeeps/mcp --out ./private-setup
chatkeeps relay plugin --chatgpt-oauth --out ./private-setup/ChatKeeps.zip
chatkeeps relay status
```

## 2. 部署接收端

按[服务器安装手册](deploy/README.md)配置 Linux 上的 HTTPS、systemd 和 Nginx。服务器只需安装接收端程序与 `receiver.json`。独立进程按请求启动，连续空闲 10 分钟后释放内存。接收时先通过 TLS 解析摘要，再在内存中用电脑的公钥加密，磁盘队列只保存密文。请使用受信任的主机和反向代理，并关闭请求内容记录。

## 3. 在 ChatGPT 网页端完成一次授权

按 [OpenAI 的接入文档](https://developers.openai.com/api/docs/guides/custom-mcp-server)，在网页端打开插件列表，通过加号选择添加自定义 MCP 服务。填入完整地址，认证选择 OAuth，客户端注册选择 CIMD。连接时，核对地址栏确实是你控制的 HTTPS 域名，在 ChatKeeps 授权页输入 `submit.ckkey` 中的一行密钥。档案密码始终留在本机。

可用入口、写工具权限和发布范围由[当前账号与工作区权限](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)决定。支持上传私人插件的环境也可以直接使用生成的 ZIP 并完成授权。只需选择一种接入方式。

在新对话里选择或提及 ChatKeeps，说明希望持续提炼的范围。可以直接使用这句话。

> @ChatKeeps 这次对话里，我明确说出的长期偏好和已经确定的决定，请在明确时自动提炼成简短中文摘要，每项送审一次。跳过临时任务、引用、凭据和敏感资料。

ChatGPT 只在调用工具时发送摘要。工具调用受当前对话、账号权限和平台确认设置约束。网页端可能先要求你确认发送，这与本机批准共享是两个步骤。若有「本次对话记住选择」选项，它的生效范围由 ChatGPT 管理。每个新会话都需要能使用该工具。完整网页历史与厂商内部的记忆库仍需通过厂商提供的导出渠道保存。

## 4. 收取和审核

点「记忆」页的「收取候选」，或使用以下任意一种方式。首次测试可提交一条虚构偏好，核对其来源和范围，再点「略过」。

```sh
chatkeeps relay collect
chatkeeps review
chatkeeps sync --daily
```

- 手动收取只处理收件箱，保留原有同步时间。普通 `sync` 每个档案每 24 小时最多执行一次。`sync --daily` 前台运行，两次执行之间休眠。`sync --now` 立即执行一轮完整同步。
- 配对后每轮空收件箱仅发一次 HTTPS 请求，有候选时再发一次收据。单批最多 64 条，队列上限 200 条。看到 `more` 时可以再次手动收取。
- 本机先写入加密档案，再回传收据。中断后再次收取会按项目和文字去重。损坏的条目保留在服务端，`invalid` 显示数量。收件箱离线时，本地整理和已配置的备份继续运行。
- 选中摘要时默认「仅本人」。在审核页修改、批准、选定助手或略过。其他助手只能读到分配给自己的已批准摘要。

## 5. 暂停、换钥和恢复

「助手接入」中的「连接设置」可以暂停这台设备收取。命令行对应 `chatkeeps relay pause` 和 `chatkeeps relay resume`。恢复到新电脑时默认暂停，核实地址、旧设备状态和备份版本后再恢复收取。每个收件箱由一台电脑负责。

密钥泄露或换设备时运行 `chatkeeps relay rotate --out ./new-keys`。将新的 `receiver.json` 替换到服务器，停掉旧进程并让下一次请求唤起新配置。旧凭据和现有 OAuth 会话随新配置失效，未收取的密文可以继续解密。用新提交密钥重新连接助手。要彻底停止接收，同时停用服务器套接字和对应的 HTTPS 路径。

## 兼容其他客户端

支持 Bearer 凭据的远程 MCP 客户端可以连接相同地址，在其安全凭据字段填入 `submit.ckkey` 的内容。运行 `chatkeeps relay plugin --out ./ChatKeeps.zip` 可生成使用 Bearer 认证的私人插件包。提交端只需要这一个密钥。多人、多账号需要隔离时，请为每个独立所有者配置不同收件箱。

需要严格匹配 [Agent Plugins 通用 MCP 格式](https://agent-plugins.org/schemas/1.0.0/mcp.schema.json)时，执行 `chatkeeps relay plugin --standard --out ./Standard.zip`。生成的服务条目只含传输方式和地址，凭据在客户端的安全设置中单独填写。ChatGPT 专用包按 [OpenAI 插件规范](https://developers.openai.com/plugins/build/plugins)声明认证端点和 CIMD。
