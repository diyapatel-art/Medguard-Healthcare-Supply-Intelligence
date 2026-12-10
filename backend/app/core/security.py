"""Password hashing (Argon2id), JWT access tokens, and OTP cryptographic helpers."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
import jwt
from jwt import PyJWTError

from app.core.config import get_settings

_password_hasher = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
)


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    if not plain_password or len(plain_password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    if not plain_password or not password_hash:
        return False
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_access_token(subject: str, claims: dict[str, Any], expires_minutes: int | None = None) -> str:
    """Create a signed JWT access token."""
    settings = get_settings()
    expire_delta = timedelta(minutes=expires_minutes or settings.access_token_expire_minutes)
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "iat": now,
        "exp": now + expire_delta,
        **claims,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a signed JWT access token."""
    settings = get_settings()
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
    except PyJWTError as exc:
        raise ValueError("Invalid or expired authentication token.") from exc


def generate_otp_code(length: int = 6) -> str:
    """Generate a cryptographically random numeric OTP code."""
    upper = 10**length
    return f"{secrets.randbelow(upper):0{length}d}"


def hash_otp(otp_code: str, salt: str | None = None) -> tuple[str, str]:
    """Hash an OTP code with HMAC-SHA256 and a random per-job salt."""
    settings = get_settings()
    actual_salt = salt or secrets.token_hex(16)
    key = settings.secret_key.encode("utf-8")
    msg = f"{actual_salt}:{otp_code}".encode("utf-8")
    digest = hmac.new(key, msg, hashlib.sha256).hexdigest()
    return digest, actual_salt


def verify_otp(otp_code: str, expected_digest: str, salt: str) -> bool:
    """Constant-time verification of an OTP code."""
    if not otp_code or not expected_digest or not salt:
        return False
    computed_digest, _ = hash_otp(otp_code, salt=salt)
    return hmac.compare_digest(computed_digest, expected_digest)


def encrypt_otp(otp_code: str) -> str:
    """Authenticated encryption of OTP for authorized receiving-facility retrieval."""
    settings = get_settings()
    nonce = secrets.token_bytes(16)
    enc_key = hashlib.sha256(f"enc:{settings.secret_key}".encode("utf-8")).digest()
    mac_key = hashlib.sha256(f"mac:{settings.secret_key}".encode("utf-8")).digest()

    stream = hashlib.sha256(enc_key + nonce).digest()
    plain_bytes = otp_code.encode("utf-8")
    cipher_bytes = bytes(b ^ stream[i] for i, b in enumerate(plain_bytes))
    tag = hmac.new(mac_key, nonce + cipher_bytes, hashlib.sha256).hexdigest()
    return f"{nonce.hex()}.{cipher_bytes.hex()}.{tag}"


def decrypt_otp(token: str) -> str:
    """Verify MAC and decrypt an authenticated OTP token."""
    settings = get_settings()
    try:
        nonce_hex, cipher_hex, tag_hex = token.split(".")
        nonce = bytes.fromhex(nonce_hex)
        cipher_bytes = bytes.fromhex(cipher_hex)
    except ValueError as exc:
        raise ValueError("Invalid OTP ciphertext format.") from exc

    enc_key = hashlib.sha256(f"enc:{settings.secret_key}".encode("utf-8")).digest()
    mac_key = hashlib.sha256(f"mac:{settings.secret_key}".encode("utf-8")).digest()
    expected_tag = hmac.new(mac_key, nonce + cipher_bytes, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(tag_hex, expected_tag):
        raise ValueError("OTP ciphertext integrity check failed.")

    stream = hashlib.sha256(enc_key + nonce).digest()
    plain_bytes = bytes(b ^ stream[i] for i, b in enumerate(cipher_bytes))
    return plain_bytes.decode("utf-8")
