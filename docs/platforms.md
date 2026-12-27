# Windows, macOS and Linux

[Home](../README.md) · [中文使用手册](guide.zh-CN.md) · [Downloads](https://github.com/runchar/chatkeeps/releases/tag/v0.2.0) · [ChatGPT](remote.md)

Pick the ZIP for your operating system and CPU. Compare its SHA-256 with [SHA256SUMS](https://github.com/runchar/chatkeeps/releases/download/v0.2.0/SHA256SUMS) before opening it. Extract the entire folder to a stable location in your own account. Each build includes the runtime, the owner review app, local stdio MCP, the HTTPS receiver, SFTP, licenses and help. These are unsigned community builds. Follow your organization's application policy. A source install is available on all three systems.

下载后先核对校验清单，再完整解压。打开 **Try demo** 体验虚构数据，打开 **Start ChatKeeps** 建立或解锁自己的档案。终端输入密码时屏幕会隐藏字符。把密码单独保管，恢复需要原密码。程序目录和档案目录各自独立。下面各节同时给出便携版命令和源码安装步骤，按使用方式选择一组。

| Platform | ZIP launcher | Terminal command from the extracted folder | Default vault |
| --- | --- | --- | --- |
| Windows x64 | Start ChatKeeps.cmd | `.\chatkeeps.exe` | `%LOCALAPPDATA%\ChatKeeps\Vault` |
| macOS Apple Silicon | Start ChatKeeps.command | `./chatkeeps` | `~/.local/share/chatkeeps` |
| Linux x64, glibc | Start ChatKeeps.sh | `./chatkeeps` | `~/.local/share/chatkeeps` |

The portable interface runs in your local browser and locks after 15 minutes of inactivity. Keep the terminal running until you lock the app. Use `--vault PATH` before the command or set `CHATKEEPS_HOME` for a separate vault. Choose a new folder for first use. Keep the installer, archive, backup and passphrase in distinct locations.

## Windows

In PowerShell, from the download folder, verify and extract. Compare the displayed hash with the matching filename in the checksum list.

```powershell
Get-FileHash .\ChatKeeps-0.2.0-windows-x64.zip -Algorithm SHA256
Expand-Archive .\ChatKeeps-0.2.0-windows-x64.zip -DestinationPath .\Apps
Set-Location .\Apps\ChatKeeps-0.2.0-windows-x64
.\chatkeeps.exe demo --check
.\chatkeeps.exe start --lang zh
```

Use local NTFS storage for the active vault and access files. ChatKeeps applies Windows access control lists to new private files and directories. Credential checks allow the current account, SYSTEM and local Administrators. Choose ordinary directories for the vault and logs. The scanner skips directory junctions and reparse points.

Windows 便携版用资源管理器解压后也可以双击 `Start ChatKeeps.cmd`。档案放在本机 NTFS 目录，按当前 Windows 账号限制权限。备份可以放在外接硬盘，或通过内置 SFTP 上传。先在文件管理器核实实际使用的来源路径，只登记需要的目录。

```powershell
.\chatkeeps.exe source add codex "$HOME\.codex\sessions"
.\chatkeeps.exe source add claude-code "$HOME\.claude\projects"
.\chatkeeps.exe source add chatgpt "$HOME\Exports\ChatGPT"
.\chatkeeps.exe sync --now --to "D:\Backups\ChatKeeps"
.\chatkeeps.exe link writer --out "$HOME\writer.ckclient"
.\chatkeeps.exe open --lang zh
```

To use the source on Windows, install Git and a supported Python 3.11+ distribution. The following PowerShell commands use a project-local interpreter directly and preserve the shell's execution policy.

```powershell
git clone --branch v0.2.0 --depth 1 https://github.com/runchar/chatkeeps.git
Set-Location chatkeeps
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install '.[mcp,sftp]'
.\.venv\Scripts\chatkeeps.exe demo --check
.\.venv\Scripts\chatkeeps.exe start --lang zh
```

## macOS

```sh
shasum -a 256 ChatKeeps-0.2.0-macos-arm64.zip
unzip ChatKeeps-0.2.0-macos-arm64.zip
cd ChatKeeps-0.2.0-macos-arm64
./chatkeeps demo --check
./chatkeeps start
```

The native ZIP targets Apple Silicon. For Intel Macs or a Python environment, use the source instructions below. Keep the complete extracted folder in place after registering a local MCP client.

macOS 便携包对应 Apple Silicon。Intel Mac 可以使用下方的 Python 安装方式。已有私人档案的设备请先核对档案路径，在单独的示例库中验证恢复。

## Linux

```sh
sha256sum ChatKeeps-0.2.0-linux-x64.zip
unzip ChatKeeps-0.2.0-linux-x64.zip
cd ChatKeeps-0.2.0-linux-x64
./chatkeeps demo --check
./chatkeeps start
```

The Linux ZIP targets Ubuntu 22.04 x64 (glibc 2.35) and compatible newer systems. For older distributions, different CPU architectures or an incompatible glibc, use the source with platform-compatible dependencies. For a headless host, use `demo --check`, the CLI or the [dedicated receiver](deploy/README.md). Keep the browser review app on loopback on a trusted device.

在 Linux 桌面使用解压后的程序即可。只有终端的服务器可以单独运行[远程 MCP 接收端](deploy/README.md)，审批与原文查询保留在个人电脑。

## macOS and Linux source installation

```sh
git clone --branch v0.2.0 --depth 1 https://github.com/runchar/chatkeeps.git
cd chatkeeps
python3 -m venv .venv
source .venv/bin/activate
python -m pip install '.[mcp,sftp]'
chatkeeps demo --check
chatkeeps start
```

## Backups and migration

On every platform, register only the directories you own. Replace the program name below with the command in the first table. Pin the backup host key in the account's `.ssh/known_hosts` and configure a key or SSH agent. The server must already have a writable parent folder.

```sh
chatkeeps sync --now --to sftp://storage/backups
chatkeeps sync --daily --to sftp://storage/backups
```

Daily mode stays in the foreground. Stop it with Ctrl+C. A scheduled launcher can instead invoke a single `sync`; a per-vault gate handles the 24-hour interval. Local backups need only a disk folder. A recovery point can travel between platforms. Restore it into a new location using the original password and re-register sources and clients on that computer. [Recovery steps](recovery.md)

更换系统时，把备份回执中的目录完整取回，使用原密码恢复到新目录。重新登记来源、授予本机助手权限并核对远程收件箱。三套程序使用相同档案格式，每个档案由一台主设备负责写入。日常整理可运行 `sync --daily`，临时同步用 `sync --now`。
