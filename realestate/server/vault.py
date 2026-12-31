"""사용자별 AI API 키 보관소. 키는 서버에서만 복호화되며 어떤 응답·로그에도 원문이 나가지 않는다.

AES-256-GCM, 키마다 새 IV, AAD = "사용자ID:공급자" 라서 다른 사용자/공급자의 행으로 옮겨 붙여도 복호화되지 않는다.
암호문 형식('v1.iv.tag.ct', 각각 base64)과 키 유도(HKDF-SHA256)는 TypeScript 판과 같아 기존 보관 값을 그대로 읽는다.
마스터 시크릿(APP_SECRET)이 유출되면 보관된 키도 복호화될 수 있으므로 DB 파일과 시크릿을 따로 관리한다.
"""

from __future__ import annotations

import os
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from realestate.lib.jsutil import JS_SPACE, js_len, js_trim

from ._util import b64decode, b64encode
from .db import Db, now_iso

_SALT = b"real-estate-shorts/keyvault/v1"
_TAG_LEN = 16


class SecretConfigError(RuntimeError):
    """마스터 시크릿 설정 오류"""


def derive_key(secret: str) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=_SALT, info=b"aes-256-gcm").derive(secret.encode("utf-8"))


def encrypt_secret(plain: str, secret: str, aad: str) -> str:
    iv = secrets.token_bytes(12)
    sealed = AESGCM(derive_key(secret)).encrypt(iv, plain.encode("utf-8"), aad.encode("utf-8"))
    ct, tag = sealed[:-_TAG_LEN], sealed[-_TAG_LEN:]
    return ".".join(["v1", b64encode(iv), b64encode(tag), b64encode(ct)])


def decrypt_secret(enc: str, secret: str, aad: str) -> str | None:
    parts = enc.split(".")
    v, iv, tag, ct = (parts + ["", "", "", ""])[:4]
    if v != "v1" or not iv or not tag or not ct:
        return None
    iv_b, tag_b, ct_b = b64decode(iv), b64decode(tag), b64decode(ct)
    if iv_b is None or tag_b is None or ct_b is None:
        return None
    try:
        return AESGCM(derive_key(secret)).decrypt(iv_b, ct_b + tag_b, aad.encode("utf-8")).decode("utf-8")
    except (InvalidTag, ValueError):
        return None  # 시크릿이 바뀌었거나 변조됨


def load_app_secret(data_dir: str | Path, env: Mapping[str, str | None]) -> str:
    """마스터 시크릿을 정한다. 운영(NODE_ENV=production)에서는 APP_SECRET(32자 이상)이 필수다.

    개발에서는 없으면 data_dir/.dev-app-secret 을 한 번 만들어 재사용한다(Git 제외).
    """
    from_env = (env.get("APP_SECRET") or "").strip()
    if from_env:
        if len(from_env) < 32:
            raise SecretConfigError(
                "APP_SECRET 은 32자 이상이어야 합니다 (예: PowerShell  [Convert]::ToBase64String((1..48 | % { Get-Random -Max 256 }))  )"
            )
        return from_env
    if env.get("NODE_ENV") == "production":
        raise SecretConfigError("운영 환경에서는 APP_SECRET 환경 변수가 필요합니다 (API 키 암호화용, 32자 이상)")
    file = Path(data_dir) / ".dev-app-secret"
    try:
        s = file.read_text(encoding="utf-8").strip()
        if len(s) >= 32:
            return s
    except OSError:
        pass  # 아래에서 새로 만든다
    file.parent.mkdir(parents=True, exist_ok=True)
    secret = b64encode(secrets.token_bytes(48))
    fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(secret)
    return secret


class KeyVault:
    def __init__(self, db: Db, secret: str) -> None:
        self._db = db
        self._secret = secret

    def set(self, user_id: str, provider: str, api_key: str) -> None:
        self._db.execute(
            "INSERT INTO ai_keys (user_id, provider, enc, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(user_id, provider) DO UPDATE SET enc = excluded.enc, updated_at = excluded.updated_at",
            (user_id, provider, encrypt_secret(api_key, self._secret, f"{user_id}:{provider}"), now_iso()),
        )

    def delete(self, user_id: str, provider: str) -> None:
        self._db.execute("DELETE FROM ai_keys WHERE user_id = ? AND provider = ?", (user_id, provider))

    def get(self, user_id: str, provider: str) -> str | None:
        r = self._db.execute("SELECT enc FROM ai_keys WHERE user_id = ? AND provider = ?", (user_id, provider)).fetchone()
        return decrypt_secret(r["enc"], self._secret, f"{user_id}:{provider}") if r else None

    def has(self, user_id: str, provider: str) -> bool:
        return self.get(user_id, provider) is not None

    def providers(self, user_id: str) -> list[str]:
        """해당 사용자가 키를 저장한 공급자 목록 (복호화에 실패한 키는 제외)"""
        rows = self._db.execute("SELECT provider FROM ai_keys WHERE user_id = ?", (user_id,)).fetchall()
        return [r["provider"] for r in rows if self.has(user_id, r["provider"])]


@dataclass(frozen=True)
class ApiKeyCheck:
    ok: bool
    key: str = ""
    message: str = ""


def validate_api_key_input(raw: object) -> ApiKeyCheck:
    """키 형식을 가볍게 검사한다 (공백·줄바꿈·너무 짧거나 긴 값, 따옴표로 감싼 값을 거른다). 공급자별 접두어는 강제하지 않는다."""
    if not isinstance(raw, str):
        return ApiKeyCheck(False, message="API 키가 올바르지 않습니다")
    key = js_trim(raw)
    if js_len(key) < 16:
        return ApiKeyCheck(False, message="API 키가 너무 짧습니다")
    if js_len(key) > 400:
        return ApiKeyCheck(False, message="API 키가 너무 깁니다")
    if any(c in JS_SPACE for c in key):
        return ApiKeyCheck(False, message="API 키에 공백이나 줄바꿈이 있습니다. 복사한 값을 다시 확인하세요")
    if re.search(r"^[\"'`]|[\"'`]\Z", key):
        return ApiKeyCheck(False, message="API 키를 따옴표 없이 붙여넣으세요")
    if not re.fullmatch(r"[\x21-\x7e]+", key):
        return ApiKeyCheck(False, message="API 키에 허용되지 않는 문자가 있습니다")
    return ApiKeyCheck(True, key=key)
