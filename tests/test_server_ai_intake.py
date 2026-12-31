"""매물 메모 분석·사진 AI 분석의 서비스 계층 (server/ai/intake.test.ts 이식)

TS 판은 HTTP 앱(createApp) 전체를 띄우는 통합 테스트였다. 여기서는 AiService 와 공급자 요청 본문 수준만 검사하고,
HTTP 라우트(동의 API·프로젝트 생성 등)와 새 매물 만들기(apply_intake_to_project)는 앱·lib 테스트에서 다룬다.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from realestate.lib.ai.types import CaptionError
from realestate.lib.samples import sample_project
from realestate.lib.schema import Intake, PhotoFact
from realestate.server.ai.network import AiNetwork, FetchInit
from realestate.server.ai.registry import build_registry
from realestate.server.ai.service import AiService, AiServiceDeps, sha256_hex
from realestate.server.ai.settings import AiSettings, MemorySettingsStore, default_settings
from tests._server_ai_helpers import jpeg_with_exif

NOTE = "엠베시애비뉴빌 동빙고동1-70 302호\n전용 68평\n방4화3\n주차2대\n(월세: 보증금2억/1200)/즉시입주\n관리비 50만원\n문의 010-1234-5678"
KEY = "sk-intake-test-KEY-0123456789abcdef"

INTAKE: dict[str, Any] = {
    "propertyType": "UNKNOWN",
    "sido": "서울특별시",
    "sigungu": "용산구",
    "legalDong": "동빙고동",
    "jibun": "1-70",
    "complexName": "엠베시애비뉴빌",
    "buildingDong": None,
    "addressInferred": True,
    "area": {"text": "전용 68평", "value": 68, "unit": "평", "isExclusive": True},
    "rooms": 4,
    "bathrooms": 3,
    "parkingSpaces": 2,
    "offers": [
        {"kind": "MONTHLY_RENT", "text": "(월세: 보증금2억/1200)", "priceManwon": None, "depositManwon": 20000, "monthlyRentManwon": 1200}
    ],
    "maintenanceFee": {"text": "관리비 50만원", "monthlyKrw": 500000},
    "moveIn": {"text": "즉시입주", "kind": "IMMEDIATE", "date": None},
    "photoFacts": [],
    "notes": [],
}
CAPTION = {
    "caption": "욕실 세면대와 거울",
    "description": "욕실에 세면대가 있습니다.",
    "needsReview": False,
    "reviewReason": None,
    "spaceLabel": "욕실",
    "noteFactsUsed": ["욕실 3개", "지어낸 사실"],
}


class Ctx:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.intake_reply: Any = lambda: json.dumps(INTAKE)
        self.net = _FakeNet(self)
        self.registry = build_registry(env={}, network=self.net)

    def service(self, *, enabled: bool = True, key: bool = True, project: Any = None, data: bytes = b"") -> AiService:
        store = MemorySettingsStore(AiSettings(**{**default_settings(self.registry).__dict__, "enabled": enabled}))
        self.store = store

        async def read(src: str) -> bytes | None:
            return data

        return AiService(
            AiServiceDeps(
                registry=self.registry,
                store=store,
                env={"OPENAI_API_KEY": KEY} if key else {},
                read_project=lambda _: project,
                read_photo_file=read,
                log=lambda *_: None,
            )
        )


class _FakeNet(AiNetwork):
    def __init__(self, ctx: Ctx):
        super().__init__({})
        self.ctx = ctx

    async def fetch(self, url: str, init: FetchInit) -> httpx.Response:
        body = json.loads(init.body or b"{}")
        self.ctx.sent.append(body)
        text = self.ctx.intake_reply() if body["text"]["format"]["name"] == "listing_intake" else json.dumps(CAPTION)
        return httpx.Response(
            200, json={"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}
        )


@pytest.fixture
def ctx() -> Ctx:
    return Ctx()


async def test_disabled_or_no_key_sends_nothing(ctx: Ctx) -> None:
    with pytest.raises(CaptionError) as e1:
        await ctx.service(enabled=False).extract_listing(NOTE)
    assert e1.value.code == "AI_DISABLED"
    with pytest.raises(CaptionError) as e2:
        await ctx.service(key=False).extract_listing(NOTE)
    assert e2.value.code == "NO_KEY"
    assert ctx.sent == []


async def test_text_consent_required_and_photo_consent_is_not_enough(ctx: Ctx) -> None:
    svc = ctx.service()
    pub = svc.public_settings()
    assert (pub["consentAcknowledged"], pub["textConsentAcknowledged"]) == (False, False)
    with pytest.raises(CaptionError) as e:
        await svc.extract_listing(NOTE)
    assert e.value.code == "TEXT_CONSENT_REQUIRED"
    assert error_status(e.value) == 409
    svc.acknowledge_consent("openai")  # 사진 동의
    with pytest.raises(CaptionError) as e2:
        await svc.extract_listing(NOTE)
    assert e2.value.code == "TEXT_CONSENT_REQUIRED"
    assert ctx.sent == []
    ack = svc.acknowledge_consent("openai", "text")
    assert (ack["consentAcknowledged"], ack["textConsentAcknowledged"]) == (True, True)


def error_status(e: BaseException) -> int:
    from realestate.server.ai.service import error_body

    return error_body(e)[0]


async def test_redacts_contacts_and_returns_preview_only(ctx: Ctx) -> None:
    svc = ctx.service()
    svc.acknowledge_consent("openai", "text")
    r = await svc.extract_listing(NOTE)
    assert len(ctx.sent) == 1
    body = ctx.sent[0]
    assert body["store"] is False
    assert "tools" not in body
    msg = json.dumps(body["input"], ensure_ascii=False)
    assert "동빙고동1-70" in msg
    assert "010-1234-5678" not in msg
    assert "[연락처]" in msg
    assert "input_image" not in msg
    assert KEY not in repr(r)
    assert r.preview.contactsRedacted is True
    assert (r.provider, r.model) == ("openai", "gpt-5.4-mini")

    def f(path: str) -> Any:
        return next(x for x in r.preview.fields if x.path == path)

    assert (f("listing.monthlyDepositManwon").value, f("listing.monthlyDepositManwon").defaultChecked) == (20000, True)
    assert (f("listing.exclusiveAreaM2").value, f("listing.exclusiveAreaM2").basis) == (224.79, "converted")
    assert (f("listing.location.sido").basis, f("listing.location.sido").defaultChecked) == ("inferred", False)


async def test_provider_switch_resets_text_consent(ctx: Ctx) -> None:
    svc = ctx.service()
    svc.acknowledge_consent("openai", "text")
    svc.update_settings(provider="gemini")
    assert svc.public_settings()["textConsentAcknowledged"] is False


async def test_invalid_model_response_and_bad_memo(ctx: Ctx) -> None:
    svc = ctx.service()
    svc.acknowledge_consent("openai", "text")
    ctx.intake_reply = lambda: "이건 JSON 이 아닙니다"
    with pytest.raises(CaptionError) as e:
        await svc.extract_listing(NOTE)
    assert e.value.code == "INVALID_RESPONSE"
    assert "JSON 형식" in str(e.value)
    ctx.intake_reply = lambda: json.dumps([1, 2])
    with pytest.raises(CaptionError) as e2:
        await svc.extract_listing(NOTE)
    assert e2.value.code == "INVALID_RESPONSE"
    # 설명 문장·코드 펜스로 감싼 JSON 은 읽는다
    ctx.intake_reply = lambda: "결과입니다:\n```json\n" + json.dumps(INTAKE) + "\n```"
    assert (await svc.extract_listing(NOTE)).preview.fields
    ctx.intake_reply = lambda: json.dumps(INTAKE)
    with pytest.raises(ValueError):
        await svc.extract_listing("   ")
    with pytest.raises(ValueError):
        await svc.extract_listing("a" * 3001)


async def test_photo_caption_uses_only_matching_note_facts(ctx: Ctx) -> None:
    data = jpeg_with_exif()
    proj = sample_project(approved=False)
    photo = proj.photos[0].model_copy(
        update={
            "src": "local-media/p1.jpg",
            "sha256": sha256_hex(data),
            "spaceLabel": "욕실",
            "order": 0,
            "caption": "",
            "description": "",
        }
    )
    photo = photo.model_copy(update={"ai": photo.ai.model_copy(update={"sendAllowed": True})})
    proj = proj.model_copy(
        update={
            "photos": [photo],
            "intake": Intake(
                analyzedAt="x",
                provider="openai",
                model="m",
                photoFacts=[PhotoFact(space="욕실", text="욕실 3개"), PhotoFact(space="침실", text="방 4개")],
            ),
        }
    )
    svc = ctx.service(project=proj, data=data)
    svc.acknowledge_consent("openai")
    r = await svc.generate_caption("proj", photo.photoId)
    assert r.ok and r.draft is not None
    user_text: str = ctx.sent[-1]["input"][0]["content"][0]["text"]
    assert "사용자가 확인한 공간 라벨: 욕실" in user_text
    assert "욕실 3개" in user_text
    assert "방 4개" not in user_text  # 다른 공간의 사실은 보내지 않는다
    import re

    assert not re.search(r"동빙고|010-|서울|가상한빛", user_text)  # 주소·연락처·매물 정보 없음
    assert r.draft.spaceLabel == "욕실"
    assert r.draft.noteFactsUsed == ["욕실 3개"]  # 지어낸 문장은 버린다
    assert r.draft.needsReview is True
    assert "메모" in (r.draft.reviewReason or "")
