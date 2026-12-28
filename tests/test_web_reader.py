"""Only opt-in summaries flow back to an owner's web client."""

import json

import pytest

from chatkeeps import backup, library, relay, sharing, webapp
from chatkeeps import web_reader as reader
from chatkeeps.common import KeepsError, encode

URL = "https://example.org/chatkeeps/mcp"
ITEM = {"text": "Use the orchid heading.", "project": "Station", "kind": "decision"}


def prepare(v, path):
    with v.session(write=True):
        relay.prepare(v, URL, "Web", path / "inbox")
        label = reader.prepare(v, path / "reader")["recipient"]
    config = json.loads((path / "inbox" / "receiver.json").read_bytes())
    queue = path / "queue"
    queue.mkdir()
    live = reader.Reader(path / "reader" / "reader.json", config, queue)
    return label, live


def draft(v, **kwargs):
    with v.session(write=True):
        values = ITEM | kwargs
        index = library.draft_index(v)
        library.enqueue(v, index, values, {"provider": "Editor"})
        return index[library.identity(values["text"], values["project"])]["id"]


def test_only_selected_web_rows_and_withdrawal(tmp_path, vault, monkeypatch, password):
    before = draft(vault, text="Use an ochre stripe.")
    with vault.session(write=True):
        library.decide(vault, before, "approve", audiences="all")
    label, live = prepare(vault, tmp_path)
    with vault.session(write=True), pytest.raises(KeepsError):
        sharing.connect(vault, label, tmp_path / "client.ckclient")
    deliveries = []

    def send(url, token, data):
        assert url == URL and b"orchid" not in data
        deliveries.append(data)
        return live.replace(data)

    monkeypatch.setattr(reader, "upload", send)
    target = draft(vault)
    private = draft(vault, text="Keep drawings separate.")
    assert reader.publish(vault) == {"requests": 0, "count": 0}
    reader.decide(vault, private, "approve", audiences="private")
    assert not deliveries
    assert live.lookup("Station", "") == []
    state = webapp.operate(vault, {"op": "state"}, demo=False)
    assert state["web_recipient"] == label and label not in state["clients"]
    with vault.session():
        version = vault.state["memories"][target]["version"]
    result = webapp.operate(
        vault,
        dict(op="decide", id=target, action="approve", version=version, audiences=label),
        demo=False,
    )
    assert result["web"] == {"requests": 1, "count": 1}
    assert live.lookup("Station", "") == [ITEM]
    assert live.lookup("Other", "orchid") == []
    assert live.lookup("", "") == []
    assert live.lookup("", "Station") == []
    assert live.lookup("STATION", "notes") == []
    assert live.lookup("STATION", "orchid") == [ITEM]
    assert reader.publish(vault)["requests"] == 0
    assert len(deliveries) == 1
    with pytest.raises(KeepsError):
        reader.decide(vault, target, "edit", text="Use https://example.org for the heading.")
    assert live.lookup("Station", "") == [ITEM]
    receipt = backup.backup(vault, str(tmp_path / "copies"))
    assert receipt["snapshot"]
    source = next((tmp_path / "copies").iterdir())
    restored = tmp_path / "restore"
    backup.restore(source, restored, password)
    from chatkeeps.vault import Vault

    with Vault.unlock(restored, password).session() as copy:
        assert "reader" not in copy.state["relay"]
        assert not copy.state["memories"][target]["audiences"]
    reader.decide(vault, target, "edit", text="Use the pale blue heading.")
    assert len(deliveries) == 2
    assert live.lookup("Station", "")[0]["text"] == "Use the pale blue heading."
    reader.decide(vault, target, "withdraw")
    assert len(deliveries) == 3 and live.lookup("Station", "") == []
    with pytest.raises(KeepsError):
        live.replace(deliveries[0])
    assert live.lookup("Station", "") == []


def test_retry_when_receipt_was_lost(tmp_path, vault, monkeypatch):
    label, live = prepare(vault, tmp_path)
    key = draft(vault)

    def lost(url, token, data):
        live.replace(data)
        raise KeepsError("Connection interrupted.")

    monkeypatch.setattr(reader, "upload", lost)
    assert reader.decide(vault, key, "approve", audiences=label)["web"]["pending"]
    assert live.lookup("Station", "") == [ITEM]
    monkeypatch.setattr(reader, "upload", lambda url, token, data: live.replace(data))
    assert reader.decide(vault, key, "edit", audiences="private")["web"]["count"] == 0
    assert live.lookup("Station", "") == []
    assert reader.publish(vault)["requests"] == 0


def test_view_limits_integrity_and_no_sensitive_fields(tmp_path, vault):
    _, live = prepare(vault, tmp_path)
    with vault.session():
        cfg = vault.state["relay"]
        key = cfg["reader"]["key"]
        uid = cfg["id"]
    for invalid in (
        b"{}",
        b"not json",
        reader.packet(uid, key, 1, [ITEM | {"transcript": "private"}]),
        reader.packet("other", key, 1, [ITEM]),
        reader.packet(uid, key, 1, [ITEM | {"text": "see https://example.org"}]),
    ):
        with pytest.raises(KeepsError):
            live.replace(invalid)
    with pytest.raises(KeepsError):
        reader.packet(uid, key, 1, [ITEM] * 300)
    with pytest.raises(KeepsError):
        reader.packet(uid, key, 1, [ITEM | {"text": "a " * 210}] * 100)
    with pytest.raises(KeepsError):
        reader.search([ITEM], "", "long " * 22)
    assert (
        reader.search([ITEM | {"project": ""}] * 15, "", "orchid") == [ITEM | {"project": ""}] * 15
    )
    with pytest.raises(KeepsError):
        live.replace(encode({"sealed": "bad"}))
    assert not live.file.exists()


@pytest.mark.parametrize(
    "text",
    [
        "照片与录音分别归档。",
        "文献表使用 arXiv:2312.00001 的编号格式。",
        "Supported protocols include SSH.",
        "检查网络连接是否支持 SSH。",
        "审计证书、密钥和备份介质的访问权限。",
    ],
)
def test_reviewed_literal_preserves_approved_text(tmp_path, vault, text):
    from chatkeeps import extract

    # An owner-approved summary can name a protocol or publication. Automatic
    # capture keeps the more conservative screening rules.
    assert extract.PRIVATE.search(text) or extract.RISK.search(text)
    label, live = prepare(vault, tmp_path)
    row = ITEM | {"text": text}
    selected = reader.project([row | {"status": "approved", "audiences": [label]}], label)
    assert selected == [row]
    with vault.session():
        cfg = vault.state["relay"]
        packet = reader.packet(cfg["id"], cfg["reader"]["key"], 1, selected)
    assert live.replace(packet)["count"] == 1
    assert live.lookup(ITEM["project"], "") == [row]


@pytest.mark.parametrize(
    "text",
    [
        "别归档这些照片。",
        "这部分别归档。",
        "不要分别归档录音和照片。",
        "分别归档照片，别保存备注。",
        "照片与录音分别归档。仅供本人。",
        "版本编号 1234.56789",
        "arXiv:2313.00001",
        "arXiv:2312.00001-32",
        "arXiv:2312.00001 和 1234.56789",
        "SSH: demo",
        "SSH nobody@example.invalid",
        "Use SSH. Passphrase: example",
        "SSH。口令是示例",
        "证书、密钥和备份介质的访问权限。密钥：示例",
        "证书、密钥和备份介质的访问权限。https://example.org",
        "归档清单、密钥和密码管理。",
        "凭据、密钥和示例",
    ],
)
def test_reviewed_literal_still_rejects_private_data(text):
    with pytest.raises(KeepsError):
        reader.summary(ITEM | {"text": text})
