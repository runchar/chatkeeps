# A small HTTPS receiver for ChatKeeps

[Web chat setup](../remote.md) · [中文接入](../remote.zh-CN.md) · [Security](../../SECURITY.md)

This example uses an existing HTTPS virtual host, Nginx, Linux with systemd 249 or newer, and either the portable ZIP or a system-wide Python 3.11+ installation. Keep the host and its TLS termination under your control. Only the receiver needs to be reachable by ChatGPT. Your vault and approval app run on your computer.

本手册用已配置 HTTPS 的 Linux 主机部署独立收件箱。服务器只接收 `receiver.json`，本机保留 `submit.ckkey`、收取凭据、档案密码和解密私钥。以下命令在服务器的 ChatKeeps 源码目录执行。先核对域名、端口和系统路径。

## 1. Install the receiver

On a compatible Linux x64 host, the verified portable ZIP can supply the entire receiver. Keep every file in the extracted directory together under `/opt/chatkeeps/bin`, with the executable at `/opt/chatkeeps/bin/chatkeeps`. This layout replaces the Python installation step. Use the configuration and service commands below from the extracted directory.

Ubuntu 22.04 及兼容的新版 x64 系统可直接使用 Linux 便携包。将解压后的整套文件放在 `/opt/chatkeeps/bin`，确保程序路径为 `/opt/chatkeeps/bin/chatkeeps`，再从安装接收端配置文件这一步继续。源码安装才需要单独准备 Python。

Use the tagged source release. The account running the service must be able to execute Python outside any home directory. For the virtual environment below, `python3` must be version 3.11 or newer with venv support. Copy the paired `receiver.json` to a private staging folder on the server. Choose a fresh `/opt/chatkeeps` path for a first install.

```sh
python3 --version
sudo python3 -m venv /opt/chatkeeps
sudo /opt/chatkeeps/bin/python -m pip install '.[mcp]'
```

Both installation methods use the same configuration. Run these commands from a directory containing `docs/deploy`.

```sh
sudo install -d -m 700 /etc/chatkeeps
sudo install -m 600 "$HOME/receiver.json" /etc/chatkeeps/receiver.json
sudo install -m 644 docs/deploy/chatkeeps-relay.socket /etc/systemd/system/
sudo install -m 644 docs/deploy/chatkeeps-relay.service /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/chatkeeps-relay.{service,socket}
sudo systemctl daemon-reload
sudo systemctl enable --now chatkeeps-relay.socket
```

Only the socket stays active. A request starts a single worker with an isolated account and a private state directory. The worker exits after 10 idle minutes. The example caps memory at 160 MiB and CPU at 35% of one core. Its queue holds up to 200 encrypted summaries. Monitor first-start latency and actual memory on your host.

只有回环套接字常驻。请求到来时唤起一个独立进程，连续空闲 10 分钟后退出。内存上限 160 MiB，CPU 上限为单核的 35%。这是配置上限，实际消耗以本机记录为准。更换端口时同步修改套接字、服务参数和反向代理。

For a foreground receiver on any supported platform, use the following command behind a TLS proxy. The process binds to IPv4 loopback. Leave out `--chatgpt-oauth` for a Bearer-only client. The direct credential works only on the submission route. The owner has a separate inbox credential.

```sh
chatkeeps relay serve --config ./receiver.json --state ./private-queue --port 8787 --chatgpt-oauth
```

## 2. Route HTTPS requests

These snippets assume `https://example.org/chatkeeps/mcp`. Keep a backup of your existing Nginx configuration. Copy the snippets to the paths below and include the rate-limit file once inside the top-level `http` block. Include the locations file once in the HTTPS `server` block for your chosen host.

```sh
sudo install -d -m 755 /etc/nginx/snippets
sudo install -m 644 docs/deploy/chatkeeps-*.conf /etc/nginx/snippets/
```

```nginx
# Inside http {}
include /etc/nginx/snippets/chatkeeps-limit.conf;

# Inside the selected HTTPS server {}
include /etc/nginx/snippets/chatkeeps-locations.conf;
```

```sh
sudo nginx -t && sudo systemctl reload nginx
```

配置前备份现有 Nginx 文件。第一个 include 放在 `http` 块，第二个放进目标域名的 HTTPS `server` 块。使用其他 URL 前缀时同时更新两条业务路由和两条发现路由。用 `nginx -t` 检查后再平滑重载。上游网关也要关闭请求体、查询参数和凭据日志。

The proxy preserves the public Host and full paths, limits request sizes and rate, and disables access logs for this service. Apply the same privacy settings to any upstream gateway, tracing service or CDN. The authorization page, domain, TLS proxy and service account are trusted components. Use a dedicated hostname for isolation from other web applications.

## 3. Check the deployment

Replace the example host. The first check should return HTTP 401 with a `WWW-Authenticate` header pointing at protected resource metadata. The two discovery documents should return HTTP 200 with the exact HTTPS resource and issuer. The checks use public endpoints and require no real conversation data.

```sh
curl -si -X POST -H 'Content-Type: application/json' -d '{}' https://example.org/chatkeeps/mcp
curl -fsS https://example.org/.well-known/oauth-protected-resource/chatkeeps/mcp
curl -fsS https://example.org/.well-known/oauth-authorization-server/chatkeeps/mcp/auth
systemctl show chatkeeps-relay.service -p ActiveState -p MemoryCurrent -p CPUUsageNSec
```

Then run `chatkeeps relay collect` on the owner computer. An empty paired inbox reports one request and zero queued items. Connect ChatGPT using OAuth and CIMD, submit a fictional preference, collect again and dismiss it locally. An inactive service after the idle interval is normal while the socket stays active.

第一条检查预期返回 401，其余两个发现地址预期返回 200。回到本机点「收取候选」验证接收权限，再在 ChatGPT 完成授权并用虚构偏好试投。完整档案备份与本服务相互独立。

## 4. Operations

- The OAuth flow uses [OpenAI's published client metadata](https://chatgpt.com/oauth/client.json), the registered ChatGPT callback, S256 PKCE and issuer identification. The server fetches only that fixed metadata URL on demand, caching a validated result in memory for up to 24 hours. Allow outbound HTTPS to that host. [OpenAI authentication guide](https://developers.openai.com/plugins/build/auth)
- The user enters the submission key only on the owner's domain. An OAuth access token lasts one hour. An `offline_access` request adds a rotating refresh token with a 30-day lifetime. The receiver stores bounded grant hashes. A fresh sign-in can replace the oldest of 16 grants.
- After rotating keys, install the new `receiver.json` and use `sudo systemctl stop chatkeeps-relay.service`. The active socket starts the updated receiver on the next request. Preserve the queue path to retrieve pending items.
- To shut down the receiver, remove the two include lines, verify and reload Nginx, then run `sudo systemctl disable --now chatkeeps-relay.socket` and `sudo systemctl stop chatkeeps-relay.service`. The private queue remains on disk.
