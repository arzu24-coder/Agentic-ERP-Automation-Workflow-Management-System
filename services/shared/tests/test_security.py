"""Tests for docforensic_common.security.crypto."""

from __future__ import annotations

import importlib

import pytest
from cryptography.fernet import Fernet


@pytest.fixture()
def crypto(monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    module = importlib.import_module("docforensic_common.security.crypto")
    module._fernet.cache_clear()
    yield module
    module._fernet.cache_clear()


def test_round_trip(crypto):
    secret = "ijiq tpig pokz zcmi"
    token = crypto.encrypt(secret)
    assert token != secret
    assert crypto.decrypt(token) == secret


def test_ciphertext_fits_column(crypto):
    # Model column is VARCHAR(500).
    assert len(crypto.encrypt("x" * 64)) < 500


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    module = importlib.import_module("docforensic_common.security.crypto")
    module._fernet.cache_clear()
    with pytest.raises(module.EncryptionKeyError):
        module.encrypt("x")
    module._fernet.cache_clear()


def test_wrong_key_raises_decryption_error(crypto, monkeypatch):
    token = crypto.encrypt("secret")
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    crypto._fernet.cache_clear()
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt(token)
