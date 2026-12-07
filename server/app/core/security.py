import hashlib
import hmac
import time
from dataclasses import dataclass
from secrets import token_urlsafe

from pwdlib import PasswordHash

from app.core.config import encryption_key

password_hash = PasswordHash.recommended()
# Missing and ineligible accounts incur a normal password verification.
_DUMMY_PASSWORD_HASH = password_hash.hash(token_urlsafe(32))
SESSION_MAX_AGE_SECONDS = 24 * 60 * 60


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return password_hash.verify(password, hashed_password)


def verify_login_password(password: str, eligible_hash: str | None) -> bool:
    # Always verify one hash and refuse accounts without an eligible local password.
    matches = verify_password(password, eligible_hash or _DUMMY_PASSWORD_HASH)
    return bool(eligible_hash) and matches


def _sign(payload: str) -> str:
    secret = encryption_key().get_secret_value().encode()
    # Retire seven-day cookies at rollout instead of allowing their old expiry to survive.
    signed_payload = f"marketplace-session-v2:{payload}".encode()
    return hmac.new(secret, signed_payload, hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class SessionClaims:
    user_id: int
    session_version: int


def create_session_token(
    user_id: int, now: float | None = None, *, session_version: int = 0
) -> str:
    # Bind each signed cookie to the account's current session generation.
    issued_at = time.time() if now is None else now
    payload = f"{user_id}.{int(issued_at + SESSION_MAX_AGE_SECONDS)}.{session_version}"
    return f"{payload}.{_sign(payload)}"


def read_session_claims(token: str, now: float | None = None) -> SessionClaims | None:
    # Old versionless cookies cannot bypass account-wide session revocation.
    try:
        user_id, expires_at, version, signature = token.split(".")
        if not hmac.compare_digest(
            signature, _sign(f"{user_id}.{expires_at}.{version}")
        ):
            return None
        if int(expires_at) <= (time.time() if now is None else now):
            return None
        claims = SessionClaims(int(user_id), int(version))
        return claims if claims.user_id > 0 and claims.session_version >= 0 else None
    except (TypeError, ValueError):
        return None


def read_session_token(token: str, now: float | None = None) -> int | None:
    # Parsing an ID is diagnostic only; authentication must also check its saved version.
    claims = read_session_claims(token, now)
    return claims.user_id if claims is not None else None
