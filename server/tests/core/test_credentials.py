import base64
import traceback

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.core.config import EncryptionConfigurationError, encryption_key
from app.core.credentials import (
    CredentialDecryptionError,
    decrypt_password,
    encrypt_password,
)
from app.core.security import create_session_token, read_session_token


@pytest.fixture
def key(monkeypatch: pytest.MonkeyPatch) -> str:
    value = Fernet.generate_key().decode()
    monkeypatch.setenv("ENCRYPTION_KEY", value)
    return value


def test_authenticated_encryption_round_trip_and_secret_representations(key) -> None:
    password = SecretStr("synthetic-password-with-unicode-\u00e9")
    first = encrypt_password(password)
    second = encrypt_password(password)
    assert first != second
    assert password.get_secret_value() not in first
    recovered = decrypt_password(first)
    assert recovered.get_secret_value() == password.get_secret_value()
    assert password.get_secret_value() not in repr(recovered)
    assert password.get_secret_value() not in str(recovered)
    assert key not in repr(encryption_key())
    assert Fernet(key).decrypt(first.encode()).decode() == password.get_secret_value()


@pytest.mark.parametrize("value", ["", " ", "\t\n"])
def test_blank_passwords_are_rejected(key, value: str) -> None:
    with pytest.raises(ValueError, match="Password must not be blank"):
        encrypt_password(SecretStr(value))


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "synthetic-invalid-secret",
        base64.urlsafe_b64encode(b"short").decode(),
        base64.urlsafe_b64encode(b"x" * 33).decode(),
        base64.urlsafe_b64encode(b"x" * 32).decode() + "\n",
    ],
)
def test_invalid_encryption_configuration_is_clear_and_never_echoed(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    else:
        monkeypatch.setenv("ENCRYPTION_KEY", value)
    monkeypatch.setenv("SESSION_SECRET", "must-not-be-used-as-a-fallback")
    password = SecretStr("synthetic-plaintext")
    ciphertext = "synthetic-ciphertext"
    for operation in (
        encryption_key,
        lambda: encrypt_password(password),
        lambda: decrypt_password(ciphertext),
        lambda: create_session_token(3),
        lambda: read_session_token("3.9999999999.0.signature"),
    ):
        with pytest.raises(
            EncryptionConfigurationError, match="ENCRYPTION_KEY"
        ) as error:
            operation()
        message = "".join(traceback.format_exception(error.value))
        assert "synthetic-plaintext" not in message
        assert "synthetic-ciphertext" not in message
        assert "must-not-be-used-as-a-fallback" not in message
        if value:
            assert value not in str(error.value)
            assert value not in repr(error.value)


def test_missing_key_is_never_automatically_generated(monkeypatch) -> None:
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    with pytest.raises(EncryptionConfigurationError):
        encryption_key()
    import os

    assert "ENCRYPTION_KEY" not in os.environ


def test_tampered_ciphertext_has_sanitized_exception(key) -> None:
    ciphertext = encrypt_password(SecretStr("synthetic-sensitive-password"))
    tampered = (
        ciphertext[:20] + ("A" if ciphertext[20] != "A" else "B") + ciphertext[21:]
    )
    with pytest.raises(CredentialDecryptionError) as error:
        decrypt_password(tampered)
    assert str(error.value) == "Stored credentials could not be decrypted"
    assert error.value.__suppress_context__
    assert ciphertext not in str(error.value)
    assert "synthetic-sensitive-password" not in str(error.value)


def test_wrong_key_does_not_return_plaintext(key, monkeypatch) -> None:
    ciphertext = encrypt_password(SecretStr("synthetic-sensitive-password"))
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    with pytest.raises(CredentialDecryptionError, match="could not be decrypted"):
        decrypt_password(ciphertext)


def test_session_signing_uses_the_configured_key(key, monkeypatch) -> None:
    token = create_session_token(42)
    assert read_session_token(token) == 42
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    assert read_session_token(token) is None
