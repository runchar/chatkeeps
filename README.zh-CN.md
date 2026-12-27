<p align="center"><img src="src/chatkeeps/web/mark.svg" width="72" height="72" alt=""></p>

# ChatKeeps

**把和不同 AI 的对话保存在自己手里，决定哪些记忆可以带到下一个助手。**

[English](README.md) · [中文使用手册](docs/guide.zh-CN.md) · [迁移与恢复](docs/recovery.md) · [MCP 接入](docs/sharing.md) · [安全边界](SECURITY.md)

ChatKeeps 在本机加密保存你选中的聊天文件，整理成可检索的对话档案，再从你的发言里提取偏好、个人背景和长期决定。审核时可以对照原话修改摘要，默认保存范围是**仅本人**。

换了 AI，或者原来的服务停运了，你仍能在新电脑上恢复原件、读取对话，再把选定的记忆交给新助手。

![中文审核页，左侧是不同来源的虚构对话，右侧可以核对原话、编辑摘要和选择可见范围](docs/images/review-zh.png)

## 先用虚构对话试一遍

已安装 [uv](https://docs.astral.sh/uv/guides/tools/) 和 Git 时，运行一条命令即可打开中文演示。

```sh
uvx --from 'git+https://github.com/runchar/chatkeeps.git@v0.1.0' chatkeeps demo --lang zh
```

选中一条候选，修改摘要，授权给演示助手 `studio`，再到「已保存」里收回。演示库使用临时目录，关闭后清理。终端环境可以把 `--lang zh` 换成 `--check`，跑一遍导入、去重、备份、恢复和原件校验。

## 建自己的档案

以下命令适用于 macOS 和 Linux，使用 Python 3.11 及以上版本。

```sh
git clone --branch v0.1.0 --depth 1 https://github.com/runchar/chatkeeps.git
cd chatkeeps
python3 -m venv .venv
source .venv/bin/activate
python -m pip install '.[mcp]'
chatkeeps init
chatkeeps open --lang zh
```

设置独立的长密码，与备份分开保存。**恢复档案需要原密码。** 默认目录为 `~/.local/share/chatkeeps`，可以在初始化前设置 `CHATKEEPS_HOME`。只用本机档案和审核页时，安装命令用 `python -m pip install .` 即可。

审核页在本机浏览器中打开，闲置 15 分钟后锁定。点击「导入对话」选择文件。

| 来源 | 导入方式 |
| --- | --- |
| [ChatGPT](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data) | 官方 ZIP 或 JSON 导出包，支持分片。当前分支用于检索，完整原件保留其他分支和附件 |
| [Claude](https://support.claude.com/en/articles/9450526-export-your-claude-data) | 含有 `chat_messages` 的 ZIP 或 JSON 导出包 |
| Codex、Claude Code | 本机会话日志，支持 JSONL 和压缩的 JSONL.ZST |
| 其他聊天工具 | [通用对话 JSON](examples/conversation.json) 或每行一场对话的 JSONL |
| 已整理的偏好和记忆 | 按[记忆清单格式](examples/memories.json)导入，逐条重新确认共享范围 |

网页端对话需要定期获取新的导出包。放到指定目录后，下一次同步会自动归档。本地工具可以直接登记会话目录。默认提取使用中英文规则，支持可选的本地模型。

## 给不同助手分配记忆

```sh
chatkeeps link studio --out ~/studio.ckclient
chatkeeps open --lang zh
```

把终端打印的 MCP 配置填入客户端。在审核页选择「仅本人」、单个助手或「全部已授权助手」。最后一项包含今后新授权的助手。助手可以读取获准的摘要、类别、项目、条目 ID 和更新时间，原始对话和待确认内容留在私人档案里。

默认接入权限为只读。创建授权时添加 `--proposals`，助手就能提交候选，仍由你确认后共享。对于只支持上传文件的助手，可以运行 `chatkeeps handoff --to studio --out ~/studio.md`，生成专属交接文件。

## 每天一次，或随时手动备份

按实际使用情况登记来源。下面示例中的 `storage` 是你配置的 SSH 主机别名，`/backups` 是服务器上已有的备份目录。

```sh
chatkeeps source add chatgpt ~/Exports/ChatGPT
chatkeeps source add codex ~/.codex/sessions
chatkeeps source add claude-code ~/.claude/projects
chatkeeps sync --now --to storage:/backups
```

日常使用 `chatkeeps sync --daily --to storage:/backups` 时，进程会留在前台，两次执行之间休眠。普通同步每个档案每 24 小时最多运行一次。手动加 `--now` 可以立即运行。也可以把目标换成本机外接硬盘目录。

上一次远端传输成功且档案没有变化时，新一轮备份的 SSH 连接数为 **0**。有变化时先发送新增密文块，再发送一份完整的加密索引。服务器只负责存储和接收文件，记忆提取在本机完成。

## 取回全部内容

```sh
chatkeeps verify
chatkeeps export --plaintext --out /path/to/new-private-folder
```

本人导出包含原件、校验清单、可读对话和已确认记忆。这个目录包含明文，请保存在加密磁盘。给其他 AI 使用时，选择单独的交接文件。

[中文操作与恢复手册](docs/guide.zh-CN.md) · [数据格式](docs/format.md) · [参与开发](CONTRIBUTING.md) · [MIT 许可证](LICENSE)

首个版本请保留一份独立原件，完成恢复演练后再决定长期存储方式。仓库示例和截图全部使用虚构资料。
