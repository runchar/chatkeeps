# 在 ChatGPT 对话里提交记忆

[项目首页](../README.zh-CN.md) · [English](remote.md) · [服务器安装](deploy/README.md) · [本机 MCP](sharing.md)

ChatGPT 可以把当前对话中的长期偏好、明确决定或个人背景提炼成一条摘要，发送到你自己的 HTTPS 收件箱。你在 Windows、macOS 或 Linux 上收取并审核，决定是否保存，以及哪些助手可以读取。

| 目的 | 使用方式 |
| --- | --- |
| 随聊随记 | 在接入 ChatKeeps 的对话里启用记忆提议。后续新摘要可以直接送审，省去反复导出 |
| 完整保留历史 | 用官方导出保留对话、分支和附件。Codex、Claude Code 的本地日志可以按日增量归档 |
| 让其他助手了解你 | 在本机审核页明确选择授权对象，再通过[本机 MCP](sharing.md) 或交接文件读取 |

需要在网页对话中使用其他助手提交的记忆时，[单独启用网页版读取](web-reader.md#在-chatgpt-中使用已经批准的摘要)。

这里的「收件箱」由你控制。公开 GitHub 仓库只分发软件。默认接收端提供一个写工具 `propose_memory`，查看历史、审批、收回以及分配权限都留在本机。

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

在高级 OAuth 设置里检查 `chatkeeps.propose` 和 `offline_access`，分别用于提交摘要和续期。若界面提供「基础授权范围」，将 `offline_access` 放入这一栏，让按工具申请权限的连接也能请求续期。连接后检查远程工具列表，应当只有 `propose_memory`。

可用入口、写工具权限和发布范围由[当前账号与工作区权限](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)决定。支持上传私人插件的环境也可以使用生成的 ZIP。若插件包显示「仅限桌面端」，请在网页版使用「添加自定义 MCP 服务器」。每个客户端选一个入口即可。

在新对话里选择或提及 ChatKeeps，说明希望持续提炼的范围。可以直接使用这句话。

> @ChatKeeps 这次对话里，我明确说出的长期偏好和已经确定的决定，请在明确时自动提炼成简短中文摘要，每项送审一次。跳过临时任务、引用、凭据和敏感资料。

### 跨对话自动送审

需要在普通聊天中自动提炼时，在 [ChatGPT 自定义指令](https://help.openai.com/en/articles/8096356-chatgpt-custom-instructions)中加入下面这段话。若连接使用其他名称，替换提示词里的 ChatKeeps。

> 当 ChatKeeps 可用，且我直接表达或修正了长期偏好、习惯或已定的项目规则时，主动调用一次 propose_memory，用我的语言提炼一条简短摘要。保留明确的项目范围。跳过临时要求、引文、示例、重复信息和敏感内容。我说保密、暂停或跳过时，遵照执行。提交成功后直接继续原话题，共享由我在本机审批。

也可以把规则放在私有插件里。支持编辑插件技能时，把[技能文件](../examples/chatkeeps-web/SKILL.md)和[调用设置](../examples/chatkeeps-web/agents/openai.yaml)分别放到现有插件的 `skills/chatkeeps-web/SKILL.md` 和 `skills/chatkeeps-web/agents/openai.yaml`，保留原有 MCP 连接。启用这份示例意味着同意把符合规则的摘要送往自己的服务器。移除这条指令或技能即可停止自动提议。

**投递权限和共享审批分开管理。** [ChatGPT 插件权限](https://help.openai.com/en/articles/20001495-managing-app-permissions-in-chatgpt)控制向服务器发送摘要时的提示。需要减少提示时，先核对工具清单，再仅对这一个连接选择「允许全部工具」。这项权限也覆盖该连接以后新增的工具。保留其他插件和账号的默认设置。每条摘要仍由你在本机审批并选择共享对象。

触发依据是当前对话里表达的内容。ChatGPT 根据可用工具、对话上下文和平台规则决定是否调用。ChatKeeps 只接收实际提交的摘要，无法监听内置记忆更新。完整网页对话、分支和附件仍通过官方导出归档。

## 4. 收取和审核

点「记忆」页的「收取候选」，或在终端执行前两条命令收取、查看候选。需要每天自动收取时，单独运行第三条命令。

```sh
chatkeeps relay collect
chatkeeps review
chatkeeps sync --daily
```

- 手动收取只处理收件箱，保留原有同步时间。普通 `sync` 每个档案每 24 小时最多执行一次。`sync --daily` 前台运行，两次执行之间休眠。`sync --now` 立即执行一轮完整同步。
- 配对后每轮空收件箱仅发一次 HTTPS 请求，有候选时再发一次收据。单批最多 64 条，队列上限 200 条。看到 `more` 时可以再次手动收取。
- 本机先写入加密档案，再回传收据。中断后再次收取会按项目和文字去重。损坏的条目保留在服务端，`invalid` 显示数量。收件箱离线时，本地整理和已配置的备份继续运行。
- 选中摘要时默认「仅本人」。在审核页修改、批准、选定助手或略过。其他助手只能读到分配给自己的已批准摘要。

### 验证自动提炼和共享范围

1. 开一个新聊天，直接说「以后给纸桥项目做海报时，标题都用深绿色。帮我想一个短标题」。观察它能否自主提交，然后在本机收取候选。
2. 核对摘要和项目。审批前，用两个已接入的助手查询这个新项目，两边都应为空。
3. 只批准给其中一个助手。再次查询，只有获准的一端应读到这条规则。
4. 在原聊天里说「仅这次预览，把标题放进括号，跳过保存」。再次收取时应无新增候选。测试结束可在本机收回示例记忆。

若没有收到第一条，先在同一对话里明确提及 ChatKeeps 并要求提交一条摘要。明确调用成功说明连接可用，接着检查自动提炼指令与技能是否生效。明确调用失败时，检查工具状态、授权范围和接收端。检查日志时只记录状态与计数。

## 5. 暂停、换钥和恢复

「助手接入」中的「连接设置」可以暂停这台设备收取。命令行对应 `chatkeeps relay pause` 和 `chatkeeps relay resume`。恢复到新电脑时默认暂停，核实地址、旧设备状态和备份版本后再恢复收取。每个收件箱由一台电脑负责。

密钥泄露或换设备时运行 `chatkeeps relay rotate --out ./new-keys`。将新的 `receiver.json` 替换到服务器，停掉旧进程并让下一次请求唤起新配置。旧凭据和现有 OAuth 会话随新配置失效，未收取的密文可以继续解密。用新提交密钥重新连接助手。要彻底停止接收，同时停用服务器套接字和对应的 HTTPS 路径。

## 兼容其他客户端

支持 Bearer 凭据的远程 MCP 客户端可以连接相同地址，在其安全凭据字段填入 `submit.ckkey` 的内容。运行 `chatkeeps relay plugin --out ./ChatKeeps.zip` 可生成使用 Bearer 认证的私人插件包。提交端只需要这一个密钥。多人、多账号需要隔离时，请为每个独立所有者配置不同收件箱。

需要严格匹配 [Agent Plugins 通用 MCP 格式](https://agent-plugins.org/schemas/1.0.0/mcp.schema.json)时，执行 `chatkeeps relay plugin --standard --out ./Standard.zip`。生成的服务条目只含传输方式和地址，凭据在客户端的安全设置中单独填写。ChatGPT 专用包按 [OpenAI 插件规范](https://developers.openai.com/plugins/build/plugins)声明认证端点和 CIMD。
