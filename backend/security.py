"""Small standard-library password and access-token helpers."""
import base64
import hashlib
import hmac
import json
import os
import time
import uuid

from backend.config import AUTH_JWT_SECRET, AUTH_TOKEN_TTL_MINUTES

ISSUER = "gharconnect"
PASSWORD_N = 1 << 14


class TokenError(ValueError):
    pass


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=PASSWORD_N, r=8, p=1, dklen=32)
    return f"scrypt${PASSWORD_N}$8$1${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, n, r, p, salt_text, digest_text = stored.split("$")
        if algorithm != "scrypt":
            return False
        expected = _unb64(digest_text)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=_unb64(salt_text), n=int(n), r=int(r), p=int(p), dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: uuid.UUID, *, now: int | None = None, ttl_minutes: int | None = None) -> tuple[str, int]:
    if len(AUTH_JWT_SECRET.encode("utf-8")) < 32:
        raise RuntimeError("AUTH_JWT_SECRET must be configured with at least 32 bytes")
    issued = int(time.time()) if now is None else now
    ttl = AUTH_TOKEN_TTL_MINUTES if ttl_minutes is None else ttl_minutes
    expires = issued + ttl * 60
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"iss": ISSUER, "sub": str(user_id), "iat": issued, "exp": expires}
    signing_input = f"{_b64(json.dumps(header, separators=(',', ':')).encode())}.{_b64(json.dumps(payload, separators=(',', ':')).encode())}"
    signature = hmac.new(AUTH_JWT_SECRET.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest()
    return f"{signing_input}.{_b64(signature)}", expires


def decode_access_token(token: str, *, now: int | None = None) -> uuid.UUID:
    try:
        header_text, payload_text, signature_text = token.split(".")
        signing_input = f"{header_text}.{payload_text}"
        expected = hmac.new(AUTH_JWT_SECRET.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest()
        if len(AUTH_JWT_SECRET.encode("utf-8")) < 32 or not hmac.compare_digest(expected, _unb64(signature_text)):
            raise TokenError("Invalid access token")
        header = json.loads(_unb64(header_text))
        payload = json.loads(_unb64(payload_text))
        current = int(time.time()) if now is None else now
        if header != {"alg": "HS256", "typ": "JWT"} or payload.get("iss") != ISSUER:
            raise TokenError("Invalid access token")
        if not isinstance(payload.get("exp"), int) or payload["exp"] <= current:
            raise TokenError("Expired access token")
        if not isinstance(payload.get("iat"), int) or payload["iat"] > current + 60:
            raise TokenError("Invalid access token")
        return uuid.UUID(payload["sub"])
    except TokenError:
        raise
    except Exception as exc:
        raise TokenError("Invalid access token") from exc


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
