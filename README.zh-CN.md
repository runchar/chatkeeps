<p align="center"><img src="src/chatkeeps/web/mark.svg" width="72" height="72" alt=""></p>

# ChatKeeps

**把和不同 AI 的对话保存在自己手里，决定哪些记忆可以带到下一个助手。**

[English](README.md) · [中文使用手册](docs/guide.zh-CN.md) · [迁移与恢复](docs/recovery.md) · [本机 MCP](docs/sharing.md) · [连接 ChatGPT](docs/remote.zh-CN.md) · [安全边界](SECURITY.md)

ChatKeeps 在本机加密保存你选中的聊天文件，整理成可检索的对话档案，再从你的发言里提取偏好、个人背景和长期决定。审核时可以对照原话修改摘要，默认保存范围是**仅本人**。

换了 AI，或者原来的服务停运了，你仍能在新电脑上恢复原件、读取对话，再把选定的记忆交给新助手。

![中文审核页，左侧是不同来源的虚构对话，右侧可以核对原话、编辑摘要和选择可见范围](docs/images/review-zh.png)

## 下载 Windows、macOS 或 Linux 版

[Windows x64](https://github.com/runchar/chatkeeps/releases/download/v0.4.0/ChatKeeps-0.4.0-windows-x64.zip) · [macOS Apple Silicon](https://github.com/runchar/chatkeeps/releases/download/v0.4.0/ChatKeeps-0.4.0-macos-arm64.zip) · [Linux x64](https://github.com/runchar/chatkeeps/releases/download/v0.4.0/ChatKeeps-0.4.0-linux-x64.zip)

解压整个文件夹，双击 **Try demo** 体验虚构档案，或选择 **Start ChatKeeps** 建立自己的档案。Windows 使用 .cmd，macOS 使用 .command，Linux 使用 .sh。便携包包含运行环境、审核界面、本机 MCP、远程接收端和 SFTP 备份工具。[三平台操作说明](docs/platforms.md) · [校验清单](https://github.com/runchar/chatkeeps/releases/download/v0.4.0/SHA256SUMS)

## 在 ChatGPT 聊天时直接送审记忆

进入「助手接入 → 连接 ChatGPT」，填写自己控制的 HTTPS 地址，完成接收端部署和 ChatGPT 授权。可以在单次对话里提出要求，也可以[开启跨对话自动送审](docs/remote.zh-CN.md#跨对话自动送审)，让 ChatGPT 在聊天时提炼新偏好和长期决定。

ChatGPT 每次送审一条摘要。还可以[启用网页版读取](docs/web-reader.md#在-chatgpt-中使用已经批准的摘要)，让 ChatGPT 在新对话中自主查阅你专门勾选的偏好。新记忆可以随聊随记，省去为每次更新重新导出大包。点「收取候选」或等待每日同步，回到本机逐条审核并选择共享对象。完整聊天、分支和附件仍通过官方导出归档。模型可以直接读完整项目，也可以浏览目录后选读几条，或按自己选择的关键词继续查找。[详细接入步骤](docs/remote.zh-CN.md) · [低资源服务器部署](docs/deploy/README.md)

## 先用虚构对话试一遍

已安装 [uv](https://docs.astral.sh/uv/guides/tools/) 和 Git 时，运行一条命令即可打开中文演示。

```sh
uvx --from 'git+https://github.com/runchar/chatkeeps.git@v0.4.0' chatkeeps demo --lang zh
```

选中一条候选，修改摘要，授权给演示助手 `studio`，再到「已保存」里收回。演示库使用临时目录，关闭后清理。终端环境可以把 `--lang zh` 换成 `--check`，跑一遍导入、去重、备份、恢复和原件校验。

## 建自己的档案

便携版直接打开 Start ChatKeeps。以下是 macOS、Linux 下的源码安装命令，使用 Python 3.11 及以上版本。Windows 见 [PowerShell 步骤](docs/platforms.md#windows)。

```sh
git clone --branch v0.4.0 --depth 1 https://github.com/runchar/chatkeeps.git
cd chatkeeps
python3 -m venv .venv
source .venv/bin/activate
python -m pip install '.[mcp,sftp]'
chatkeeps init
chatkeeps open --lang zh
```

设置独立的长密码，与备份分开保存。**恢复档案需要原密码。** Windows 默认目录为 `%LOCALAPPDATA%\ChatKeeps\Vault`，macOS 和 Linux 为 `~/.local/share/chatkeeps`，可以在初始化前设置 `CHATKEEPS_HOME`。只用本机档案和审核页时，安装命令用 `python -m pip install .` 即可。

审核页在本机浏览器中打开，闲置 15 分钟后锁定。点击「导入对话」选择文件。

| 来源 | 导入方式 |
| --- | --- |
| [ChatGPT](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data) | 官方 ZIP 或 JSON 导出包，支持分片。当前分支用于检索，完整原件保留其他分支和附件 |
| [Claude](https://support.claude.com/en/articles/9450526-export-your-claude-data) | 含有 `chat_messages` 的 ZIP 或 JSON 导出包 |
| Codex、Claude Code | 本机会话日志，支持 JSONL 和压缩的 JSONL.ZST |
| 其他聊天工具 | [通用对话 JSON](examples/conversation.json) 或每行一场对话的 JSONL |
| 已整理的偏好和记忆 | 按[记忆清单格式](examples/memories.json)导入，逐条重新确认共享范围 |

把新的官方导出包放到指定目录，下一次同步会自动归档完整对话。本地工具可以直接登记会话目录。默认提取使用中英文规则，支持可选的本地模型。

## 给不同助手分配记忆

```sh
chatkeeps link studio --out ~/studio.ckclient
chatkeeps open --lang zh
```

把终端打印的 MCP 配置填入客户端。在审核页选择「仅本人」、单个助手或「全部已授权助手」。最后一项包含今后新授权的助手。助手可以读取获准的摘要、类别、项目、条目 ID 和更新时间，原始对话和待确认内容留在私人档案里。

默认接入权限为只读。创建授权时添加 `--proposals`，助手就能提交候选，仍由你确认后共享。对于只支持上传文件的助手，可以运行 `chatkeeps handoff --to studio --out ~/studio.md`，生成专属交接文件。

## 每天一次，或随时手动备份

按实际使用情况登记来源。下面示例中的 `storage` 是已核对主机指纹的 SSH 主机，`/backups` 是服务器上已有的备份目录。

```sh
chatkeeps source add chatgpt ~/Exports/ChatGPT
chatkeeps source add codex ~/.codex/sessions
chatkeeps source add claude-code ~/.claude/projects
chatkeeps sync --now --to sftp://storage/backups
```

日常使用 `chatkeeps sync --daily --to sftp://storage/backups` 时，进程会留在前台，两次执行之间休眠。普通同步每个档案每 24 小时最多运行一次。手动加 `--now` 可以立即运行。也可以把目标换成本机外接硬盘目录。

上一次远端传输成功且档案没有变化时，新一轮备份的 SSH 连接数为 **0**。有变化时复用一条 SFTP 连接，先发新增密文块，再发完整加密索引。已配对的远程 MCP 收件箱每轮检查一次，收取成功后再回传一次收据。

## 取回全部内容

```sh
chatkeeps verify
chatkeeps export --plaintext --out /path/to/new-private-folder
```

本人导出包含原件、校验清单、可读对话和已确认记忆。这个目录包含明文，请保存在加密磁盘。给其他 AI 使用时，选择单独的交接文件。

[中文操作与恢复手册](docs/guide.zh-CN.md) · [数据格式](docs/format.md) · [参与开发](CONTRIBUTING.md) · [MIT 许可证](LICENSE)

请保留一份独立原件，首次备份后完成恢复演练。仓库示例和截图全部使用虚构资料。
