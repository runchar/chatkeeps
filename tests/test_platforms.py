import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from chatkeeps import backup, library, sharing
from chatkeeps.common import KeepsError, encode, output_file
from chatkeeps.platforms import check_private, client_args, default_vault, linked
from chatkeeps.vault import Vault


def test_unicode_spaces_and_restore(tmp_path, password):
    root = tmp_path / "资料 and records"
    v = Vault.create(root / "对话档案", password)
    source = root / "写作 习惯.json"
    raw = encode({"id": "海图", "messages": [{"role": "user", "text": "我喜欢先看地图图例。"}]})
    source.write_bytes(raw)
    access = root / "授权 文件.ckclient"
    with v.session(write=True):
        report = library.import_path(v, source)
        assert report["candidates"] == 1
        sharing.connect(v, "writer", access)
        library.decide(v, library.cards(v)[0]["id"], "approve", audiences="writer")
    check_private(access)
    assert "地图" in sharing.shared_rows(sharing.capability(access))[0]["text"]
    target = backup.backup(v, str(root / "备份 副本"))
    backup.restore(Path(target["location"]), root / "新档案", password)
    restored = Vault.unlock(root / "新档案", password)
    restored.verify()
    library.export_owner(restored, root / "我的导出")
    exported = next((root / "我的导出" / "originals").iterdir())
    assert exported.read_bytes() == raw
    assert "地图" in library.cards(restored, "approved")[0]["text"]


def test_secret_and_frozen_config(tmp_path):
    key = tmp_path / "saved.ckkey"
    output_file(key, b"synthetic example")
    check_private(key)
    assert client_args(key, frozen=True) == ["mcp", "--client", str(key)]
    assert client_args(key, frozen=False)[0] == "-I"
    with pytest.raises(FileExistsError):
        output_file(key, b"duplicate")
    assert key.read_bytes() == b"synthetic example"


def test_windows_or_unix_default(tmp_path, monkeypatch):
    monkeypatch.delenv("CHATKEEPS_HOME")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    expected = (
        tmp_path / "ChatKeeps" / "Vault" if os.name == "nt" else Path("~/.local/share/chatkeeps")
    )
    assert default_vault() == expected
    monkeypatch.setenv("CHATKEEPS_HOME", str(tmp_path / "personal"))
    assert default_vault() == tmp_path / "personal"


@pytest.mark.skipif(os.name != "nt", reason="NTFS user access checks")
def test_windows_acl_and_junction(tmp_path):
    import ntsecuritycon
    import win32security as sec

    key = tmp_path / "issuer.ckkey"
    output_file(key, b"test fixture")
    descriptor = sec.GetNamedSecurityInfo(
        str(key), sec.SE_FILE_OBJECT, sec.DACL_SECURITY_INFORMATION
    )
    acl = descriptor.GetSecurityDescriptorDacl()
    assert acl.GetAceCount() == 1
    world = sec.CreateWellKnownSid(sec.WinWorldSid, None)
    acl.AddAccessAllowedAce(sec.ACL_REVISION, ntsecuritycon.FILE_GENERIC_READ, world)
    sec.SetNamedSecurityInfo(
        str(key), sec.SE_FILE_OBJECT, sec.DACL_SECURITY_INFORMATION, None, None, acl, None
    )
    with pytest.raises(KeepsError, match="permissions"):
        check_private(key)
    actual = tmp_path / "physical"
    actual.mkdir()
    junction = tmp_path / "junction"
    subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(actual)],
        check=True,
        capture_output=True,
    )
    try:
        assert linked(junction)
        with pytest.raises(KeepsError):
            Vault.unlock(junction, b"unrelated credential")
    finally:
        junction.rmdir()


@pytest.mark.skipif(os.name != "nt", reason="Windows native paths")
def test_drive_letters_are_local():
    assert not backup.is_remote(r"D:\Archives\中文")
    assert not backup.is_remote("C:/Backups")
    assert backup.is_remote("storage:/backup")


def test_stdio_utf8_from_redirected_handles(tmp_path):
    key = tmp_path / "中文 密钥.ckkey"
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "chatkeeps",
            "--vault",
            str(tmp_path / "档案"),
            "init",
            "--generate-key",
            str(key),
        ],
        capture_output=True,
        check=True,
        timeout=60,
    )
    assert "档案" in json.loads(result.stdout.decode("utf-8"))["created"]


def test_classifier_prompt_uses_private_stream():
    import subprocess
    import sys

    from chatkeeps.platforms import prompt_stream

    data = ("Field notebook 标签首选绿色。\n" * 8).encode()
    with prompt_stream(data) as (filename, stdin):
        assert "Field" not in filename
        if os.name == "nt":
            assert filename.startswith(r"\\.\pipe\chatkeeps-") and stdin is None
        else:
            assert filename == "/dev/stdin" and stdin == data
        received = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                "import sys; sys.stdout.buffer.write(open(sys.argv[1],'rb').read())",
                filename,
            ],
            input=stdin,
            stdout=subprocess.PIPE,
            timeout=8,
            check=True,
        )
    assert received.stdout == data


@pytest.mark.skipif(os.name != "nt", reason="Windows named pipe cancellation")
def test_abandoned_prompt_pipe_is_closed():
    from chatkeeps.platforms import prompt_stream

    with pytest.raises(OSError, match="consume"), prompt_stream(b"fictional") as (name, _):
        pass
    with pytest.raises(OSError):
        open(name, "rb")
