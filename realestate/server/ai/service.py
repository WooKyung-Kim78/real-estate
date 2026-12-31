"""AI 서비스: 사진 자막 생성, 매물 메모 분석, 연결 테스트, 설정·동의 관리.

AI 는 사진별 자막 초안과 매물 메모의 항목 초안만 만든다. 이 모듈은 프로젝트를 수정하지 않는다.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, TypeVar

from pydantic import ValidationError

from realestate.lib.ai.guard import ai_send_eligibility, image_version_of, make_draft, parse_json_text, parse_model_json
from realestate.lib.ai.intake import INTAKE_TEXT_MAX, IntakePreview, IntakeResult, build_intake_preview, intake_task, redact_for_ai
from realestate.lib.ai.types import ERROR_MESSAGE, AiDraft, CaptionError, VisionCaptionInput, VisionImage
from realestate.lib.jsutil import js_trim
from realestate.lib.schema import Project
from realestate.server.ai.registry import ProviderRegistry
from realestate.server.ai.sanitize import SanitizedImage, sanitize_for_upload
from realestate.server.ai.settings import AiSettings, SettingsStore, patch_settings
from realestate.server.ai.test_image import make_connection_test_image

T = TypeVar("T")


class Semaphore:
    """동시에 공급자에 보내는 요청 수를 제한한다 (먼저 기다린 요청부터 처리)."""

    def __init__(self, max_count: int):
        self._sem = asyncio.Semaphore(max_count)

    async def run(self, fn: Callable[[], Awaitable[T]]) -> T:
        async with self._sem:
            return await fn()


def sha256_hex(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _iso(now: datetime) -> str:
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    u = now.astimezone(UTC)
    return f"{u:%Y-%m-%dT%H:%M:%S}.{u.microsecond // 1000:03d}Z"


def _default_log(msg: str, fields: dict[str, Any]) -> None:
    print(f"[ai] {msg} {json.dumps(fields, ensure_ascii=False, default=str)}")


@dataclass
class AiServiceDeps:
    registry: ProviderRegistry
    store: SettingsStore
    # 사용자의 자격 증명 맵: 공급자의 keyEnvName → 복호화된 키. 서버 밖으로 나가지 않는다.
    env: dict[str, str | None]
    read_project: Callable[[str], Project | None]
    # 사진 src 에 해당하는 파일을 읽는다 (허용 폴더 밖이거나 다른 사용자의 파일이면 None)
    read_photo_file: Callable[[str], Awaitable[bytes | None]]
    sanitize: Callable[[bytes], Awaitable[SanitizedImage]] | None = None
    make_test_image: Callable[[], Awaitable[VisionImage]] | None = None
    now: Callable[[], datetime] | None = None
    timeout_ms: int | None = None
    # 동시에 공급자에 보내는 요청 수 (기본 2). limiter 를 주입하면 여러 요청·사용자가 한도를 공유한다.
    max_concurrent: int | None = None
    limiter: Semaphore | None = None
    log: Callable[[str, dict[str, Any]], None] | None = None


@dataclass
class GenerateResult:
    ok: bool
    draft: AiDraft | None = None
    # 요청 당시의 {photoId, imageVersion}
    request: dict[str, str] | None = None
    discarded: bool = False
    reason: Literal["PHOTO_REPLACED", "PHOTO_NOT_FOUND"] | None = None


@dataclass
class IntakeAnalysis:
    preview: IntakePreview
    provider: str
    model: str
    analyzedAt: str


_INTAKE_INVALID = "모델 응답을 해석하지 못했습니다. 모델이 JSON 형식으로 답하지 않았을 수 있습니다. 관리자 호환 API 라면 설정의 JSON 모드를 ‘prompt’ 로 바꾸거나 다른 모델을 사용해 보세요."


def _or(value: int | None, default: int) -> int:
    return default if value is None else value


class AiService:
    def __init__(self, d: AiServiceDeps):
        self.d = d
        self._limiter = d.limiter or Semaphore(_or(d.max_concurrent, 2))

    def _now(self) -> datetime:
        return (self.d.now or (lambda: datetime.now(UTC)))()

    def _log(self, msg: str, fields: dict[str, Any]) -> None:
        (self.d.log or _default_log)(msg, fields)

    def public_settings(self) -> dict[str, Any]:
        """PublicAiSettings (키 원문은 어디에도 없다). compat 는 호출 측(AppContext.public_ai)이 덧붙인다."""
        s = self.d.store.load()
        p = self.d.registry.get(s.provider)
        return {
            "enabled": s.enabled,
            "provider": s.provider,
            "model": s.model,
            "providers": [
                {
                    "id": x.id,
                    "label": x.label,
                    "defaultModel": x.defaultModel,
                    "destination": x.destination(),
                    "dataNotice": x.dataNotice,
                    "keyConfigured": x.is_key_configured(self.d.env),
                    "custom": self.d.registry.is_custom(x.id),
                }
                for x in self.d.registry.selectable()
            ],
            "keyConfigured": bool(p and p.is_key_configured(self.d.env)),
            "consentAcknowledged": bool(s.consent and s.consent.get("provider") == s.provider),
            "textConsentAcknowledged": bool(s.textConsent and s.textConsent.get("provider") == s.provider),
            "network": self.d.registry.network_mode,
            "connection": s.connection,
        }

    def update_settings(self, *, enabled: bool | None = None, provider: str | None = None, model: str | None = None) -> dict[str, Any]:
        self.d.store.save(patch_settings(self.d.store.load(), self.d.registry, enabled=enabled, provider=provider, model=model))
        return self.public_settings()

    def acknowledge_consent(self, provider: str, kind: Literal["photo", "text"] = "photo") -> dict[str, Any]:
        s = self.d.store.load()
        if provider != s.provider:
            raise ValueError("현재 선택된 공급자에 대해서만 확인할 수 있습니다")
        rec = {"provider": provider, "acknowledgedAt": _iso(self._now())}
        if kind == "text":
            s.textConsent = rec
        else:
            s.consent = rec
        self.d.store.save(s)
        return self.public_settings()

    async def extract_listing(self, text: str) -> IntakeAnalysis:
        """매물 메모 → 기초 데이터 초안.

        메모(주소·금액 포함)는 사용자가 텍스트 전송에 동의한 공급자에만 보내고, 연락처는 지운 뒤 보낸다.
        사진·다른 매물 정보는 보내지 않으며 결과는 저장하지 않는다(초안). 모델 응답은 pydantic 으로 검증하고 금액·면적은 코드로 다시 대조한다.
        """
        s = self.d.store.load()
        provider = self._require_ready(s)
        if not (s.textConsent and s.textConsent.get("provider") == s.provider):
            raise CaptionError("TEXT_CONSENT_REQUIRED")
        source = js_trim(text.replace("\r\n", "\n"))
        if not source:
            raise ValueError("매물 메모를 입력하세요")
        if len(source) > INTAKE_TEXT_MAX:
            raise ValueError(f"매물 메모는 {INTAKE_TEXT_MAX}자 이하여야 합니다")
        red = redact_for_ai(source)
        inp = VisionCaptionInput(model=s.model, task=intake_task(red.text), timeoutMs=_or(self.d.timeout_ms, 60_000))
        try:
            raw_text = await self._limiter.run(lambda: provider.generate(inp, self.d.env))
        except Exception as e:  # noqa: BLE001 - 공급자 오류는 모두 CaptionError 로 정리한다
            ce = e if isinstance(e, CaptionError) else CaptionError("NETWORK")
            self._log(
                "intake failed", {"provider": s.provider, "model": s.model, "code": ce.code, "detail": ce.detail}
            )  # 메모 내용은 기록하지 않는다
            raise ce from None
        try:
            data = parse_json_text(raw_text)
        except CaptionError:
            self._log(
                "intake invalid", {"provider": s.provider, "model": s.model, "reason": "json-parse", "length": len(raw_text)}
            )  # 응답 본문은 기록하지 않는다
            raise CaptionError("INVALID_RESPONSE", "intake-json", _INTAKE_INVALID) from None
        try:
            parsed = IntakeResult.model_validate(data)
        except ValidationError as e:
            paths = list(dict.fromkeys(".".join(str(p) for p in err["loc"]) or "(최상위)" for err in e.errors()))[:5]
            self._log("intake invalid", {"provider": s.provider, "model": s.model, "issues": paths})
            raise CaptionError("INVALID_RESPONSE", "intake-zod", f"{_INTAKE_INVALID} (문제 항목: {', '.join(paths)})") from None
        self._log("intake ok", {"provider": s.provider, "model": s.model})
        return IntakeAnalysis(
            preview=build_intake_preview(parsed, source, contacts_redacted=red.redacted),
            provider=s.provider,
            model=s.model,
            analyzedAt=_iso(self._now()),
        )

    def _require_ready(self, s: AiSettings) -> Any:
        if not s.enabled:
            raise CaptionError("AI_DISABLED")
        provider = self.d.registry.get(s.provider)
        if provider is None:
            raise CaptionError("PROVIDER_UNAVAILABLE")
        if not provider.is_key_configured(self.d.env):
            raise CaptionError("NO_KEY")
        return provider

    async def test_connection(self) -> dict[str, Any]:
        """연결 테스트: 개인정보 없는 테스트 이미지 1장으로 인증·이미지 입력·구조화 응답을 확인한다. 매물 사진은 보내지 않는다."""
        s = self.d.store.load()
        provider = self._require_ready(s)
        image = await (self.d.make_test_image or make_connection_test_image)()
        inp = VisionCaptionInput(model=s.model, image=image, timeoutMs=_or(self.d.timeout_ms, 30_000))
        try:
            raw = await self._limiter.run(lambda: provider.generate(inp, self.d.env))
            parse_model_json(raw)
            conn: dict[str, Any] = {"status": "ok", "testedAt": _iso(self._now()), "provider": s.provider, "model": s.model}
        except Exception as e:  # noqa: BLE001 - 공급자 오류는 모두 CaptionError 로 정리한다
            ce = e if isinstance(e, CaptionError) else CaptionError("NETWORK")
            self._log("connection-test failed", {"provider": s.provider, "model": s.model, "code": ce.code, "detail": ce.detail})
            conn = {
                "status": "failed",
                "testedAt": _iso(self._now()),
                "provider": s.provider,
                "model": s.model,
                "errorCode": ce.code,
                "message": str(ce),
            }
        # 테스트 중 모델·공급자가 바뀌었다면 결과를 저장하지 않는다
        cur = self.d.store.load()
        if cur.provider != s.provider or cur.model != s.model:
            return {"status": "untested"}
        cur.connection = conn
        self.d.store.save(cur)
        return conn

    async def generate_caption(self, project_id: str, photo_id: str, expected_version: str | None = None) -> GenerateResult:
        """사진 1장 = 요청 1건. 저장된 프로젝트의 사진만 사용하며(사용자가 편집 중인 미저장 상태는 쓰지 않음),

        응답 전에 사진이 교체되었으면 결과를 폐기한다. 이 메서드는 프로젝트를 수정하지 않는다.
        """
        s = self.d.store.load()
        provider = self._require_ready(s)
        if not (s.consent and s.consent.get("provider") == s.provider):
            raise CaptionError("CONSENT_REQUIRED")

        project = self.d.read_project(project_id)
        photo = next((p for p in project.photos if p.photoId == photo_id), None) if project else None
        if project is None or photo is None:
            raise CaptionError("PHOTO_NOT_FOUND")
        eligibility = ai_send_eligibility(photo)
        if not eligibility.ok:
            raise CaptionError("PHOTO_NOT_ALLOWED", None, f"{ERROR_MESSAGE['PHOTO_NOT_ALLOWED']} ({eligibility.reason})")

        version = image_version_of(photo)
        if expected_version and expected_version != version:
            return GenerateResult(False, discarded=True, reason="PHOTO_REPLACED")

        original = await self.d.read_photo_file(eligibility.src or "")
        if original is None:
            raise CaptionError("PHOTO_NOT_FOUND")
        recorded = photo.ai.maskedSha256 if eligibility.source == "masked" else photo.sha256
        if recorded and sha256_hex(original) != recorded:
            return GenerateResult(False, discarded=True, reason="PHOTO_REPLACED")

        # 모델에는 처리한 사진(메타데이터 제거), 사용자가 고른 공간 라벨, 그리고 메모에서 가져온 사진 관련 사실(짧은 문장)만 보낸다
        image = await (self.d.sanitize or sanitize_for_upload)(original)
        space_label = photo.spaceLabel if photo.spaceLabel != "기타 실내" else None
        facts = project.intake.photoFacts if project.intake else []
        note_facts = list(dict.fromkeys(f.text for f in facts if not space_label or f.space == space_label))[:8]

        inp = VisionCaptionInput(
            model=s.model,
            image=VisionImage(image.mimeType, image.bytes),
            spaceLabel=space_label,
            noteFacts=note_facts,
            timeoutMs=_or(self.d.timeout_ms, 30_000),
        )
        try:
            raw_text = await self._limiter.run(lambda: provider.generate(inp, self.d.env))
        except Exception as e:  # noqa: BLE001 - 공급자 오류는 모두 CaptionError 로 정리한다
            ce = e if isinstance(e, CaptionError) else CaptionError("NETWORK")
            self._log(
                "caption failed", {"provider": s.provider, "model": s.model, "photoId": photo_id, "code": ce.code, "detail": ce.detail}
            )
            raise ce from None
        result = parse_model_json(raw_text)

        # 응답을 기다리는 동안 사진이 교체·변경되었는지 다시 확인한다
        latest_project = self.d.read_project(project_id)
        latest = next((p for p in latest_project.photos if p.photoId == photo_id), None) if latest_project else None
        if latest is None:
            return GenerateResult(False, discarded=True, reason="PHOTO_NOT_FOUND")
        if image_version_of(latest) != version or not ai_send_eligibility(latest).ok:
            return GenerateResult(False, discarded=True, reason="PHOTO_REPLACED")

        self._log("caption ok", {"provider": s.provider, "model": s.model, "photoId": photo_id})
        draft = make_draft(result, provider=s.provider, model=s.model, image_version=version, now=self._now(), allowed_facts=note_facts)
        return GenerateResult(True, draft=draft, request={"photoId": photo_id, "imageVersion": version})


_CONFLICT = {"AI_DISABLED", "CONSENT_REQUIRED", "TEXT_CONSENT_REQUIRED", "NO_KEY", "PHOTO_NOT_ALLOWED", "PROVIDER_UNAVAILABLE"}


def error_body(e: BaseException) -> tuple[int, dict[str, Any]]:
    """예외 → (HTTP 상태, {"error": {"code", "message"}})"""
    if isinstance(e, CaptionError):
        status = 409 if e.code in _CONFLICT else 404 if e.code == "PHOTO_NOT_FOUND" else 502
        return status, {"error": {"code": e.code, "message": str(e)}}
    return 400, {"error": {"code": "BAD_REQUEST", "message": str(e) or "요청이 올바르지 않습니다"}}
