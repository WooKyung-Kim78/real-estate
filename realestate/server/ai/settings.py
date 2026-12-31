"""AI 사진 설명 설정은 사용자별로 DB(ai_settings)에 저장한다.

API 키는 여기에 저장하지 않는다 (암호화 보관소 server/vault). 설정에는 ‘설정됨/미설정’ 여부조차 두지 않는다.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Protocol

from realestate.lib.jsutil import js_trim
from realestate.server.ai.openai_compat import CompatConfig
from realestate.server.ai.registry import ProviderRegistry
from realestate.server.db import Db

MODEL_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")


def _untested() -> dict[str, Any]:
    return {"status": "untested"}


@dataclass
class AiSettings:
    # 기본값 꺼짐
    enabled: bool
    provider: str
    model: str
    # 사진 외부 전송 안내를 확인한 공급자. 공급자가 바뀌면 초기화되어 다시 확인받는다. {"provider", "acknowledgedAt"}
    consent: dict[str, str] | None = None
    # 매물 메모(텍스트)를 공급자에 보내는 것에 대한 확인. 사진 전송 확인과 별개
    textConsent: dict[str, str] | None = None
    # ConnectionState: {"status": "untested"|"ok"|"failed", testedAt?, provider?, model?, errorCode?, message?}
    connection: dict[str, Any] = field(default_factory=_untested)


def default_settings(registry: ProviderRegistry) -> AiSettings:
    p = registry.get(registry.default_id)
    assert p is not None
    return AiSettings(enabled=False, provider=p.id, model=p.defaultModel, consent=None, textConsent=None, connection=_untested())


def patch_settings(
    cur: AiSettings,
    registry: ProviderRegistry,
    *,
    enabled: bool | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> AiSettings:
    nxt = replace(cur)
    if isinstance(enabled, bool):
        nxt.enabled = enabled
    if provider is not None and provider != cur.provider:
        p = registry.get(provider)
        if p is None:
            raise ValueError("선택할 수 없는 공급자입니다")
        nxt = replace(nxt, provider=p.id, model=p.defaultModel, consent=None, textConsent=None, connection=_untested())
    if model is not None:
        m = js_trim(model)
        if not MODEL_ID_RE.fullmatch(m):
            raise ValueError("모델 ID 형식이 올바르지 않습니다")
        # 모델을 바꾸면 기존 연결 테스트 상태를 초기화한다
        if m != nxt.model:
            nxt = replace(nxt, model=m, connection=_untested())
    return nxt


class SettingsStore(Protocol):
    def load(self) -> AiSettings: ...

    def save(self, s: AiSettings) -> None: ...


class MemorySettingsStore:
    def __init__(self, s: AiSettings):
        self._s = copy.deepcopy(s)

    def load(self) -> AiSettings:
        return copy.deepcopy(self._s)

    def save(self, s: AiSettings) -> None:
        self._s = copy.deepcopy(s)


class DbSettingsStore:
    """사용자 한 명의 설정(+ 관리자의 OpenAI 호환 API 구성)을 DB 한 행에 보관한다."""

    def __init__(self, db: Db, user_id: str, registry: ProviderRegistry):
        self._db = db
        self._user_id = user_id
        self._registry = registry

    def _raw(self) -> dict[str, Any]:
        r = self._db.execute("SELECT data FROM ai_settings WHERE user_id = ?", (self._user_id,)).fetchone()
        try:
            data = json.loads(r["data"]) if r else {}
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, s: dict[str, Any]) -> None:
        self._db.execute(
            "INSERT INTO ai_settings (user_id, data) VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET data = excluded.data",
            (self._user_id, json.dumps(s, ensure_ascii=False, separators=(",", ":"))),
        )

    def load(self) -> AiSettings:
        base = default_settings(self._registry)
        raw = self._raw()
        # 저장된 공급자를 더 이상 쓸 수 없으면(예: 관리자 권한을 잃음) 기본값으로 되돌린다
        stored_provider = raw.get("provider")
        provider = stored_provider if isinstance(stored_provider, str) and self._registry.get(stored_provider) else base.provider
        model_raw = raw.get("model")
        keep_model = provider == stored_provider and isinstance(model_raw, str) and bool(MODEL_ID_RE.fullmatch(model_raw))
        p = self._registry.get(provider)
        assert p is not None

        def consent(key: str) -> dict[str, str] | None:
            c = raw.get(key)
            if isinstance(c, dict) and c.get("provider") == provider and c.get("acknowledgedAt") is not None:
                return {"provider": provider, "acknowledgedAt": str(c["acknowledgedAt"])}
            return None

        conn = raw.get("connection")
        return AiSettings(
            enabled=raw.get("enabled") is True,
            provider=provider,
            model=model_raw if keep_model else p.defaultModel,
            consent=consent("consent"),
            textConsent=consent("textConsent"),
            connection=conn if provider == stored_provider and isinstance(conn, dict) and conn.get("status") else _untested(),
        )

    def save(self, s: AiSettings) -> None:
        self._write({**self._raw(), **asdict(s)})

    def load_compat(self) -> CompatConfig | None:
        c = self._raw().get("compat")
        return CompatConfig.from_dict(c) if isinstance(c, dict) else None

    def save_compat(self, c: CompatConfig | None) -> None:
        self._write({**self._raw(), "compat": c.to_dict() if c else None})

    def load_tts_consent(self) -> dict[str, str] | None:
        """아나운서 음성(TTS)을 외부 공급자에 보내는 것에 대한 확인. AI 사진 설명 공급자 선택과 별개다."""
        c = self._raw().get("ttsConsent")
        return c if isinstance(c, dict) and isinstance(c.get("provider"), str) else None

    def save_tts_consent(self, c: dict[str, str] | None) -> None:
        self._write({**self._raw(), "ttsConsent": c})


def read_stored_compat(db: Db, user_id: str) -> CompatConfig | None:
    """레지스트리를 만들기 전에 관리자의 OpenAI 호환 API 구성만 읽는다"""
    r = db.execute("SELECT data FROM ai_settings WHERE user_id = ?", (user_id,)).fetchone()
    try:
        data = json.loads(r["data"]) if r else {}
    except ValueError:
        return None
    c = data.get("compat") if isinstance(data, dict) else None
    return CompatConfig.from_dict(c) if isinstance(c, dict) else None
