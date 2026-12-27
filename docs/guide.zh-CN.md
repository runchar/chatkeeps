# 从第一份对话到异机恢复

[项目首页](../README.zh-CN.md) · [数据格式](format.md) · [安全边界](../SECURITY.md)

ChatKeeps 在个人电脑上整理对话、生成候选、处理授权。服务器保存已经加密的恢复点。只有本人审核过、并且分配给某个助手的记忆，才会进入该助手的可读列表。

## 1. 先决定什么可以入库

从 [ChatGPT 官方导出说明](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data)或 [Claude 官方导出说明](https://support.claude.com/en/articles/9450526-export-your-claude-data)获取档案。每个账号用独立目录和固定标签。ZIP 可能带有附件及账号资料，代码助手的日志可能带有命令和凭据。选择文件时，完整原件会进入本人档案。

```sh
chatkeeps import --provider chatgpt --account personal ~/Exports/ChatGPT/export.zip
chatkeeps import --provider claude --account studio ~/Exports/Claude/conversations.json
chatkeeps import --provider generic examples/conversation.json
chatkeeps import --provider memories examples/memories.json
```

网页端对话以导出文件为准。每次拿到新导出包后放进已登记目录，下一轮同步会自动识别增量。Codex 和 Claude Code 可以直接读本地会话日志。

ChatGPT 默认索引当前分支。分支关系异常时，文件会保留为仅归档资料。系统提示、工具返回和助手回复不会成为本人偏好候选。识别为临时、群聊、禁止记忆或子代理的内容也会跳过提取。导入选项 `--archive-only` 可以推迟本次提取。随后运行 `chatkeeps extract` 会重新检查允许提取的对话。

## 2. 审核候选，按助手授权

```sh
chatkeeps link writer --out ~/.config/chatkeeps/writer.ckclient
chatkeeps link analyst --out ~/.config/chatkeeps/analyst.ckclient --proposals
chatkeeps open --lang zh
```

把各自打印出的配置填入两个客户端。每个助手用一份独立的授权文件。已有其他 MCP 配置时，把新条目合并进去。授权文件相当于访问凭据，客户端只需要它的路径。

| 你的选择 | 生效范围 |
| --- | --- |
| 待确认、已略过、已收回 | 仅本人可查看 |
| 仅本人保存 | 可以自行检索和迁移 |
| 选择指定助手 | 只有被选中的助手能通过 MCP 读取这条摘要 |
| 全部已授权助手 | 包括当前和未来授权的助手 |

在审核页对照「我的原话」，检查摘要、项目和可见范围。一条候选可能保留原句中的短语。涉及具体身份或私人资料时，先改写再授权。助手发来的提议也要经过这一步。提取由本机中英文规则完成。选用本地 GGUF 分类器时，模型只返回类型标签，单次批处理的分类时间预算为 45 秒。详见[导入和提取](imports.md)。

终端里可以把 `MEMORY_ID` 换成完整 ID 或至少六位且唯一的前缀。

```sh
chatkeeps review
chatkeeps evidence MEMORY_ID
chatkeeps approve MEMORY_ID --to writer
chatkeeps edit MEMORY_ID --to writer,analyst
chatkeeps withdraw MEMORY_ID
chatkeeps unlink writer
```

收回对下一次读取生效。已经交给其他服务的副本由对应服务管理。拥有系统文件访问权的助手可能通过别的渠道看到本机资料，给助手授予磁盘权限时要单独考虑这个范围。

## 3. 控制同步成本

先登记实际使用的目录，按需执行其中几行。来源目录要与档案目录分开。

```sh
chatkeeps source add codex ~/.codex/sessions
chatkeeps source add claude-code ~/.claude/projects
chatkeeps source add chatgpt ~/Exports/ChatGPT
chatkeeps source list
chatkeeps scan
chatkeeps status
```

`scan` 只整理本机。运行 `chatkeeps source remove SOURCE_ID` 会停止扫描该来源，已保存的历史继续保留。

使用自己的服务器时，提前建立可写目录，配置 SSH 别名，独立核对主机指纹，确保两端都装有 rsync。下面的 `storage:/backups` 仅为路径示例。也可以直接使用外接硬盘目录。

| 需要 | 命令 |
| --- | --- |
| 立即扫描并备份 | `chatkeeps sync --now --to storage:/backups` |
| 到期时处理一次 | `chatkeeps sync --to storage:/backups` |
| 前台每天处理一次 | `chatkeeps sync --daily --to storage:/backups` |
| 直接备份已提交档案 | `chatkeeps backup --to storage:/backups` |
| 主动核验目标 | `chatkeeps backup --check --to storage:/backups` |

普通同步间隔按档案计算。每次尝试开始时预留 24 小时，失败后也会等到下次。手动重试用 `--now`。前台模式在两次运行间休眠，关闭进程或重启电脑后需要重新启动。运行期间解锁密钥留在进程内存里。

文件大小、时间和文件标识保持一致时，跳过内容读取。远端上次传输成功且当前档案头一致时，SSH 连接数为零。有变化时执行两次 rsync，先传缺少的数据块，再传完整加密索引。每个恢复点都会占用一份索引空间。大 ZIP 重新打包后会产生较多变化块。

普通回执只说明上次发送成功。服务器迁移或存储异常后，用 `--check` 核验，并在新目录做一次实际恢复。已有文件损坏时，远端校验可能使用经本机验证的内容修复远端副本。保留独立的第二份备份。

## 4. 在新电脑上恢复

保存首次备份回执中的 `location` 和最近一次的 `snapshot`，原密码单独存放。将示例里的 `VAULT_ID` 替换为回执中的随机目录名。下载目录和恢复目录都要使用新路径。

```sh
chatkeeps pull storage:/backups/VAULT_ID --out ~/downloaded-archive
chatkeeps snapshots ~/downloaded-archive
chatkeeps --vault ~/restored-archive restore ~/downloaded-archive
chatkeeps --vault ~/restored-archive verify
chatkeeps --vault ~/restored-archive status
chatkeeps --vault ~/restored-archive open --lang zh
```

从硬盘恢复时，直接指定含有 `objects` 和 `snapshots` 的备份子目录。默认选取最高修订版本。恢复旧版本时，在 `restore` 命令后加 `--snapshot 文件名.ck`。恢复会校验块内容和索引，使用新的备份目录标识，清空活动来源和旧客户端授权。重新接入前检查原来选为「全部已授权助手」的条目。

## 5. 给未来留一份可离线使用的工具

从[版本发布页](https://github.com/runchar/chatkeeps/releases/tag/v0.1.0)保存 wheel、校验清单和源码。先核对安装包的 SHA-256。用与恢复环境相同的操作系统、处理器架构及 Python 版本提前下载依赖。

```sh
python3 -m pip download --only-binary=:all: --dest ./wheelhouse ./chatkeeps-0.1.0-py3-none-any.whl
python3 -m venv ./recovery-env
./recovery-env/bin/python -m pip install --no-index --find-links ./wheelhouse chatkeeps==0.1.0
./recovery-env/bin/chatkeeps demo --check
```

一并留存 `wheelhouse`、兼容的 Python 安装包和这份手册。换平台或升级 Python 后重新验证。完整导出和给助手的交接文件分别使用以下命令。

```sh
chatkeeps --vault ~/restored-archive export --plaintext --out /secure/owner-copy
chatkeeps --vault ~/restored-archive handoff --to analyst --out /secure/analyst.md
```

本人导出目录包含原件、校验清单、`conversations.jsonl` 和 `approved.json`。它们都可以直接阅读，适合放到加密磁盘。交接文件只含该接收方当前获准读取的记忆。

旧工具导出的 `threads.jsonl` 和 `messages.jsonl` 可以使用[配对转换工具](../examples/convert_pairs.py)合并，详见[迁移格式说明](imports.md)。已有记忆以 `--provider memories` 导入后逐条重新授权。
