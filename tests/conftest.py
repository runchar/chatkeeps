"""Fresh vaults and fictional statements. No lookup of user configuration or vendor accounts."""

import io
import secrets

import pytest

from chatkeeps import library
from chatkeeps.common import encode
from chatkeeps.vault import Vault


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.delenv("CHATKEEPS_PASSWORD_FILE", raising=False)
    monkeypatch.setenv("CHATKEEPS_HOME", str(tmp_path / "sandbox"))


@pytest.fixture
def password():
    return secrets.token_urlsafe(28).encode()


@pytest.fixture
def vault(tmp_path, password):
    return Vault.create(tmp_path / "vault", password)


@pytest.fixture
def add(vault):
    def run(*texts, source="session", extra=None, **opts):
        record = {
            "id": source,
            "title": "Invented field notes",
            "messages": [
                {"id": str(index), "role": "user", "text": text, "at": 1000 + index}
                for index, text in enumerate(texts)
            ],
            **(extra or {}),
        }
        with vault.session(write=True):
            return library.ingest(vault, io.BytesIO(encode(record)), "field.json", **opts)

    return run
