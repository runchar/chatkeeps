"""Build and exercise a self-contained distribution on the target OS."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from importlib.metadata import distribution, version
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
SYSTEM = {"win32": "windows", "darwin": "macos", "linux": "linux"}[sys.platform]
ARCH = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "x64", "amd64": "x64"}[
    platform.machine().lower()
]
RELEASE = version("chatkeeps")
NAME = f"ChatKeeps-{RELEASE}-{SYSTEM}-{ARCH}"
EXE = "chatkeeps.exe" if os.name == "nt" else "chatkeeps"
OUTPUT = ROOT / "dist"
BUNDLE = OUTPUT / NAME


def licenses(dst):
    """Collect packaged dependency notices, without copying environment-specific records."""
    todo = ["chatkeeps"]
    seen = set()
    while todo:
        name = todo.pop()
        project = distribution(name)
        normalized = project.metadata["Name"]
        if normalized in seen:
            continue
        seen.add(normalized)
        directory = dst / normalized
        directory.mkdir(parents=True)
        for f in project.files or []:
            if ".dist-info/" in str(f) and f.name.lower().startswith(
                ("license", "copying", "notice", "authors")
            ):
                source = Path(f.locate())
                if source.is_file():
                    shutil.copyfile(source, directory / f.name)
        text = project.metadata.get("License-Expression") or project.metadata.get("License") or ""
        (directory / "about.txt").write_text(
            f"{normalized} {project.version}\n{text}\n", encoding="utf-8"
        )
        for spec in project.requires or []:
            requirement = Requirement(spec)
            if requirement.marker is None or any(
                requirement.marker.evaluate({"extra": extra})
                for extra in ("", "mcp", "sftp", "relay")
            ):
                todo.append(requirement.name)
    for home in (Path(os.__file__).parent, Path(sys.base_prefix), Path(sys.executable).parent):
        if (home / "LICENSE.txt").is_file():
            shutil.copyfile(home / "LICENSE.txt", dst / "Python-LICENSE.txt")
            break
    else:
        raise RuntimeError("Include the target interpreter's license.")


def build():
    import PyInstaller.__main__

    OUTPUT.mkdir(exist_ok=True)
    work = ROOT / "build" / "portable"
    work.mkdir(parents=True, exist_ok=True)
    opts = [
        "--noconfirm",
        "--clean",
        "--onedir",
        "--console",
        "--noupx",
        "--name",
        "chatkeeps",
        "--distpath",
        str(work / "output"),
        "--workpath",
        str(work / "tmp"),
        "--specpath",
        str(work),
        "--copy-metadata",
        "chatkeeps",
        "--copy-metadata",
        "mcp",
        "--collect-data",
        "chatkeeps",
        "--collect-submodules",
        "ijson.backends",
        "--hidden-import",
        "_cffi_backend",
        "--hidden-import",
        "anyio._backends._asyncio",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "tkinter",
        "--exclude-module",
        "IPython",
    ]
    if os.name == "nt":
        opts += ["--hidden-import", "win32timezone"]
    PyInstaller.__main__.run([*opts, str(ROOT / "scripts" / "entry.py")])
    # Zip consumers on all three systems should see ordinary files even for bundled dylinks.
    if BUNDLE.exists():
        raise FileExistsError("Choose a clean distribution directory before building.")
    shutil.copytree(work / "output" / "chatkeeps", BUNDLE, symlinks=False)
    for file in ("LICENSE", "SECURITY.md", "README.md", "README.zh-CN.md"):
        shutil.copyfile(ROOT / file, BUNDLE / file)
    shutil.copytree(ROOT / "docs", BUNDLE / "docs")
    shutil.copytree(
        ROOT / "examples", BUNDLE / "examples", ignore=shutil.ignore_patterns("__pycache__")
    )
    licenses(BUNDLE / "licenses")
    for shortcut, args in [("Start ChatKeeps", "start"), ("Try demo", "demo")]:
        if os.name == "nt":
            (BUNDLE / (shortcut + ".cmd")).write_bytes(
                (
                    '@echo off\r\n"%~dp0chatkeeps.exe" ' + args + "\r\nif errorlevel 1 pause\r\n"
                ).encode()
            )
        else:
            path = BUNDLE / (shortcut + (".command" if sys.platform == "darwin" else ".sh"))
            path.write_text(
                '#!/bin/sh\ncd "$(dirname "$0")" || exit 1\nexec ./chatkeeps ' + args + "\n",
                encoding="utf-8",
            )
            path.chmod(0o755)
    readme = """ChatKeeps
Open Try demo to use fictional data. Start ChatKeeps opens your vault and prompts for a passphrase on first use. Keep that passphrase separately. Keep this whole folder together. Run chatkeeps --help from this directory for advanced commands.
选择 Try demo 可以体验虚构档案。选择 Start ChatKeeps 开始使用，首次启动设置独立密码。请单独保存密码，移动时保留整个文件夹。中文指南见 docs/guide.zh-CN.md。
"""
    (BUNDLE / "START HERE.txt").write_text(readme, encoding="utf-8")


def smoke():
    executable = str(BUNDLE / EXE)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        env = {**os.environ, "CHATKEEPS_HOME": str(path / "测试 vault"), "PYTHONNOUSERSITE": "1"}
        for key in ("CHATKEEPS_PASSWORD_FILE", "PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME"):
            env.pop(key, None)

        def call(*args):
            result = subprocess.run(
                [executable, *args], env=env, cwd=path, capture_output=True, timeout=100
            )
            if result.returncode:
                raise RuntimeError(result.stderr.decode("utf-8", errors="replace")[-1500:])
            return json.loads(result.stdout)

        assert call("demo", "--check")["demo"] == "passed"
        key = path / "key.ckkey"
        call("init", "--generate-key", str(key))
        env["CHATKEEPS_PASSWORD_FILE"] = str(key)
        call("import", str(BUNDLE / "examples" / "conversation.json"))
        assert call("status")["pending"] == 2
        cfg = call("link", "reader", "--out", str(path / "tool.ckclient"))["mcpServers"][
            "chatkeeps"
        ]
        assert Path(cfg["command"]).resolve() == Path(executable).resolve()

        async def stdio():
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client

            params = StdioServerParameters(**cfg)
            async with (
                stdio_client(params, errlog=errlog) as (reader, writer),
                ClientSession(reader, writer) as session,
            ):
                await session.initialize()
                tools = (await session.list_tools()).tools
                assert {t.name for t in tools} == {
                    "list_projects",
                    "get_project_context",
                    "read_profile",
                    "search_memory",
                    "read_project",
                    "browse_memory",
                    "read_memory",
                }
                assert all(tool.annotations.readOnlyHint for tool in tools)
                for name, args in (
                    ("browse_memory", {}),
                    ("read_project", {"project": "Orchard"}),
                    ("read_memory", {"ids": ["m_" + "0" * 16]}),
                ):
                    result = await session.call_tool(name, args)
                    assert not result.isError and result.structuredContent["count"] == 0

        with tempfile.TemporaryFile() as errlog:
            asyncio.run(asyncio.wait_for(stdio(), timeout=60))
            errlog.seek(0)
            assert b"Traceback" not in errlog.read()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        url = f"http://127.0.0.1:{port}/chatkeeps/mcp"
        cfg = call("relay", "create", "--url", url, "--out", str(path / "receiver"))
        server_env = {k: v for k, v in env.items() if not k.startswith("CHATKEEPS_")}
        with subprocess.Popen(
            [
                executable,
                "relay",
                "serve",
                "--config",
                cfg["server_configuration"],
                "--port",
                str(port),
                "--state",
                str(path / "receiver-state"),
            ],
            cwd=path,
            env=server_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process:
            try:
                for _ in range(300):
                    if process.poll() is not None:
                        raise RuntimeError(process.stderr.read().decode("utf-8", "replace")[-1000:])
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            break
                    except OSError:
                        time.sleep(0.1)
                else:
                    raise RuntimeError("Receiver did not start.")
                import httpx
                from mcp import ClientSession
                from mcp.client.streamable_http import streamable_http_client

                async def deliver():
                    key = Path(cfg["private_client_key"]).read_text().strip()
                    async with (
                        httpx.AsyncClient(
                            headers={"Authorization": "Bearer " + key}, trust_env=False
                        ) as http,
                        streamable_http_client(url, http_client=http) as (reader, writer, _),
                        ClientSession(reader, writer) as session,
                    ):
                        await session.initialize()
                        assert [t.name for t in (await session.list_tools()).tools] == [
                            "propose_memory"
                        ]
                        response = await session.call_tool(
                            "propose_memory", {"text": "Prefers plant labels in green."}
                        )
                        assert (
                            response.structuredContent["queued"]
                            and not response.structuredContent["published"]
                        )

                asyncio.run(asyncio.wait_for(deliver(), timeout=45))
                assert call("relay", "collect")["queued"] == 1
                assert call("relay", "collect")["queued"] == 0
                assert call("status")["pending"] == 3
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)
        with subprocess.Popen(
            [executable, "start", "--no-open"],
            cwd=path,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as proc:
            try:
                for _ in range(4):
                    line = proc.stdout.readline().decode().strip()
                    if line.startswith("http://127.0.0.1:"):
                        break
                origin, token = line.split("/#")
                local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with local.open(origin + "/app.js", timeout=10) as response:
                    assert b"Review memory" in response.read()
                req = urllib.request.Request(
                    origin + "/api",
                    b'{"op":"lock"}',
                    headers={
                        "Authorization": "Bearer " + token,
                        "Content-Type": "application/json",
                        "Origin": origin,
                    },
                )
                with local.open(req, timeout=10) as response:
                    assert response.status == 200
                assert proc.wait(timeout=12) == 0
            finally:
                if proc.poll() is None:
                    proc.terminate()
        print("PASS binary, vault, UI assets, lock, Unicode, restore, stdio and remote MCP")


def pack():
    out = OUTPUT / (NAME + ".zip")
    with zipfile.ZipFile(out, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(BUNDLE.rglob("*")):
            if path.is_file():
                assert not path.is_symlink()
                archive.write(path, path.relative_to(OUTPUT))
    with zipfile.ZipFile(out) as archive:
        assert archive.testzip() is None
    print(out.name, hashlib.sha256(out.read_bytes()).hexdigest())


if __name__ == "__main__":
    if "--test-only" not in sys.argv:
        build()
    smoke()
    pack()
