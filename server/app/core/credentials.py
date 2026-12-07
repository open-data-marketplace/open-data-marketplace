"""Authenticated credential encryption, independent of persistence and connectors."""

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

from app.core.config import encryption_key


class CredentialDecryptionError(RuntimeError):
    pass


def encrypt_password(password: SecretStr) -> str:
    if not password.get_secret_value().strip():
        raise ValueError("Password must not be blank")
    cipher = Fernet(encryption_key().get_secret_value())
    try:
        plaintext = password.get_secret_value().encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Password must be valid UTF-8") from None
    return cipher.encrypt(plaintext).decode("ascii")


def decrypt_password(encrypted_password: str) -> SecretStr:
    cipher = Fernet(encryption_key().get_secret_value())
    try:
        plaintext = cipher.decrypt(encrypted_password.encode("utf-8")).decode("utf-8")
    except (InvalidToken, UnicodeError):
        raise CredentialDecryptionError(
            "Stored credentials could not be decrypted"
        ) from None
    return SecretStr(plaintext)
