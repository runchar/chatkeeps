import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from chatkeeps.common import encode


def cli(*args, status=0, value=""):
    result = subprocess.run(
        [sys.executable, "-I", "-m", "chatkeeps", *map(str, args)],
        input=value.encode(),
        capture_output=True,
        timeout=60,
    )
    assert result.returncode == status, result.stderr.decode("utf-8", "replace")
    if status:
        assert b"Traceback" not in result.stderr
        return result.stderr.decode()
    return json.loads(result.stdout)


def test_isolated_cli(tmp_path, monkeypatch):
    key = tmp_path / "recovery.ckkey"
    assert "created" in cli("init", "--generate-key", key)
    assert "terminal" in cli("status", status=2)
    monkeypatch.setenv("CHATKEEPS_PASSWORD_FILE", str(key))
    assert cli("status")["threads"] == 0
    example = tmp_path / "note.json"
    example.write_bytes(
        encode({"id": "demo", "messages": [{"role": "user", "text": "I prefer a monthly digest."}]})
    )
    result = cli("import", example, "--archive-only")
    assert result["imports"][0]["candidates"] == 0
    assert cli("extract")["candidates"] == 1
    assert cli("read", cli("search", "digest")[0]["id"])["messages"][0]["role"] == "user"
    item = cli("review")["memories"][0]
    assert "monthly" in cli("evidence", item["id"])[0]["text"]
    assert cli("approve", item["id"][:10], "--to", "reader")["audiences"] == ["reader"]
    client = tmp_path / "reader.ckclient"
    config = cli("link", "reader", "--out", client)
    assert config == cli("mcp-config", client) and str(key) not in str(config)
    assert config["mcpServers"]["chatkeeps"]["args"][-1] == str(client.resolve())
    assert cli("remember", value="Use numbered diagrams.")["added"]
    assert cli("handoff", "--to", "reader", "--out", tmp_path / "review.md")["memories"] == 1
    assert cli("verify")["verified_blocks"] == 2
    assert "--plaintext" in cli("export", "--out", tmp_path / "plain", status=2)
    assert not (tmp_path / "plain").exists()
    assert cli("export", "--plaintext", "--out", tmp_path / "plain")["threads"] == 1
    assert cli("unlink", "reader")["revoked"] == "reader"


def test_file_safety(tmp_path, monkeypatch):
    root = Path(os.environ["CHATKEEPS_HOME"])
    assert "outside" in cli("init", "--generate-key", root / "key", status=2)
    assert not root.exists()
    key = tmp_path / "credentials"
    key.write_bytes(b"existing")
    assert "exists" in cli("init", "--generate-key", key, status=2)
    assert key.read_bytes() == b"existing"
    if os.name == "posix":
        key.chmod(0o644)
        monkeypatch.setenv("CHATKEEPS_PASSWORD_FILE", str(key))
        assert "chmod 600" in cli("init", status=2)


def test_demo_ignores_owner_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATKEEPS_PASSWORD_FILE", str(tmp_path / "nonexistent"))
    report = cli("demo", "--check")
    assert report["demo"] == "passed" and report["second_backup_bytes"] == 0
    assert not Path(os.environ["CHATKEEPS_HOME"]).exists()


@pytest.mark.parametrize("field", ["api key", "password"])
def test_import_error_sanitized(tmp_path, monkeypatch, field):
    key = tmp_path / "key"
    cli("init", "--generate-key", key)
    monkeypatch.setenv("CHATKEEPS_PASSWORD_FILE", str(key))
    source = tmp_path / "private.json"
    source.write_text('{"field":"' + field + '","value":"private-sentinel"', encoding="utf8")
    error = cli("import", source, status=2)
    assert "private-sentinel" not in error and field not in error
