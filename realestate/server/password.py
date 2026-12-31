"""비밀번호 해시 (scrypt). TypeScript 판과 같은 형식·매개변수라 기존 해시를 그대로 검증한다."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import unicodedata
from dataclasses import dataclass

from ._util import b64decode, b64encode


@dataclass(frozen=True)
class ScryptParams:
    N: int = 32768
    r: int = 8
    p: int = 1
    maxmem: int = 64 * 1024 * 1024


# N=2^15 는 약 100ms 안팎(OWASP 권고 범위)이며 형식에 함께 저장되어 나중에 올릴 수 있다
PARAMS = ScryptParams()
KEYLEN = 64


def _scrypt(password: str, salt: bytes, keylen: int, n: int, r: int, p: int, maxmem: int) -> bytes:
    return hashlib.scrypt(
        unicodedata.normalize("NFKC", password).encode("utf-8", errors="replace"), salt=salt, n=n, r=r, p=p, maxmem=maxmem, dklen=keylen
    )


def hash_password(password: str, params: ScryptParams = PARAMS) -> str:
    """형식: scrypt$N$r$p$salt(base64)$hash(base64)"""
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, KEYLEN, params.N, params.r, params.p, params.maxmem)
    return f"scrypt${params.N}${params.r}${params.p}${b64encode(salt)}${b64encode(digest)}"


def verify_password(password: str, stored: str) -> bool:
    parts = stored.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n, r, p = (int(x) for x in parts[1:4])
    except ValueError:
        return False
    salt = b64decode(parts[4])
    expected = b64decode(parts[5])
    if salt is None or not expected:
        return False
    try:
        actual = _scrypt(password, salt, len(expected), n, r, p, PARAMS.maxmem)
    except (ValueError, MemoryError, OverflowError):
        return False
    return hmac.compare_digest(actual, expected)


_dummy: str | None = None


def dummy_hash() -> str:
    """존재하지 않는 아이디로 로그인할 때도 같은 시간이 걸리도록 쓰는 가짜 해시"""
    global _dummy
    if _dummy is None:
        _dummy = hash_password("not-a-real-password-" + secrets.token_hex(8))
    return _dummy


def sha256_hex(s: str | bytes) -> str:
    return hashlib.sha256(s.encode("utf-8") if isinstance(s, str) else s).hexdigest()


def random_token(nbytes: int = 32) -> str:
    """URL 에 안전한 base64(패딩 없음) 토큰"""
    return secrets.token_urlsafe(nbytes)
