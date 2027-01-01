"""AI 관련 전체 앱(HTTP 라우트) 테스트. TypeScript 판 server/ai/intake.test.ts 의 HTTP 부분을 옮긴 것이다
(메모 분석 API·동의 API·메모로 새 매물 만들기·사진 AI 분석에 메모 사실을 넘기는 흐름). 공급자 응답은 모의 네트워크 계층이 돌려준다.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from PIL import Image

from realestate.lib.ai.guard import image_version_of
from realestate.lib.samples import sample_project
from realestate.lib.schema import Project
from tests._server_app_helpers import ROOT, Client, FakeNet, Harness, make_fake_net_registry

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
    "offers": [{"kind": "MONTHLY_RENT", "text": "(월세: 보증금2억/1200)", "priceManwon": None, "depositManwon": 20000, "monthlyRentManwon": 1200}],
    "maintenanceFee": {"text": "관리비 50만원", "monthlyKrw": 500000},
    "moveIn": {"text": "즉시입주", "kind": "IMMEDIATE", "date": None},
    "photoFacts": [],
    "notes": [],
}
CAPTION: dict[str, Any] = {
    "caption": "욕실 세면대와 거울",
    "description": "욕실에 세면대가 있습니다.",
    "needsReview": False,
    "reviewReason": None,
    "spaceLabel": "욕실",
    "noteFactsUsed": ["욕실 3개", "지어낸 사실"],
}


class Replies:
    intake = json.dumps(INTAKE, ensure_ascii=False)


replies = Replies()
net = FakeNet()
net.reply = lambda body: replies.intake if body["text"]["format"]["name"] == "listing_intake" else json.dumps(CAPTION, ensure_ascii=False)


@pytest.fixture
def h() -> Iterator[Harness]:
    with Harness("intake-test-", ai_registry=make_fake_net_registry(net)) as harness:
        yield harness


def new_user(h: Harness, ai: bool = True) -> Client:
    return h.client(key=KEY if ai else None, ai=ai)


def sent() -> list[dict[str, Any]]:
    return [c["body"] for c in net.calls]


# ---------- 매물 메모 분석 (텍스트 전송 동의·연락처 제거·검증) ----------
def test_nothing_is_sent_when_ai_is_off_or_keyless(h: Harness) -> None:
    net.calls.clear()
    off = new_user(h, ai=False)
    assert off.post("/api/intake/analyze", {"text": NOTE}).body["error"]["code"] == "AI_DISABLED"
    off.put("/api/settings/ai", {"enabled": True})
    assert off.post("/api/intake/analyze", {"text": NOTE}).body["error"]["code"] == "NO_KEY"
    assert sent() == []


def test_text_consent_is_required_and_photo_consent_does_not_substitute(h: Harness) -> None:
    net.calls.clear()
    c = new_user(h)
    s = c.get("/api/settings/ai").body
    assert s["consentAcknowledged"] is False and s["textConsentAcknowledged"] is False
    blocked = c.post("/api/intake/analyze", {"text": NOTE})
    assert (blocked.status, blocked.body["error"]["code"]) == (409, "TEXT_CONSENT_REQUIRED")
    c.post("/api/settings/ai/consent", {"provider": "openai"})  # 사진 동의
    assert c.post("/api/intake/analyze", {"text": NOTE}).body["error"]["code"] == "TEXT_CONSENT_REQUIRED"
    assert sent() == []
    ack = c.post("/api/settings/ai/consent", {"provider": "openai", "kind": "text"})
    assert ack.body["consentAcknowledged"] is True and ack.body["textConsentAcknowledged"] is True


def test_after_consent_contacts_are_removed_and_result_is_a_preview_only(h: Harness) -> None:
    net.calls.clear()
    c = new_user(h)
    c.post("/api/settings/ai/consent", {"provider": "openai", "kind": "text"})
    r = c.post("/api/intake/analyze", {"text": NOTE})
    assert r.status == 200
    assert len(sent()) == 1
    body = sent()[0]
    assert body["store"] is False
    assert "tools" not in body
    msg = json.dumps(body["input"], ensure_ascii=False)
    assert "동빙고동1-70" in msg
    assert "010-1234-5678" not in msg
    assert "[연락처]" in msg
    assert "input_image" not in msg  # 사진은 보내지 않는다
    assert KEY not in r.text
    assert r.body["preview"]["contactsRedacted"] is True
    assert r.body["provider"] == "openai" and r.body["model"] and r.body["analyzedAt"].endswith("Z")

    def f(path: str) -> dict[str, Any]:
        return next(x for x in r.body["preview"]["fields"] if x["path"] == path)

    assert f("listing.monthlyDepositManwon")["value"] == 20000 and f("listing.monthlyDepositManwon")["defaultChecked"] is True
    assert f("listing.exclusiveAreaM2")["value"] == 224.79 and f("listing.exclusiveAreaM2")["basis"] == "converted"
    assert f("listing.location.sido")["basis"] == "inferred" and f("listing.location.sido")["defaultChecked"] is False
    assert c.get("/api/projects").body["projects"] == []  # 분석만으로는 매물이 만들어지지 않는다


def test_changing_provider_asks_for_text_consent_again(h: Harness) -> None:
    c = new_user(h)
    c.post("/api/settings/ai/consent", {"provider": "openai", "kind": "text"})
    c.put("/api/settings/ai", {"provider": "gemini"})
    assert c.get("/api/settings/ai").body["textConsentAcknowledged"] is False


def test_bad_model_response_empty_and_too_long_memos_are_rejected(h: Harness) -> None:
    c = new_user(h)
    c.post("/api/settings/ai/consent", {"provider": "openai", "kind": "text"})
    try:
        replies.intake = "이건 JSON 이 아닙니다"
        not_json = c.post("/api/intake/analyze", {"text": NOTE})
        assert not_json.body["error"]["code"] == "INVALID_RESPONSE" and "JSON 형식" in not_json.body["error"]["message"]
        replies.intake = json.dumps([1, 2])
        assert c.post("/api/intake/analyze", {"text": NOTE}).body["error"]["code"] == "INVALID_RESPONSE"
        # 설명 문장·코드 펜스로 감싼 JSON 은 읽는다
        replies.intake = "결과입니다:\n```json\n" + json.dumps(INTAKE, ensure_ascii=False) + "\n```"
        assert c.post("/api/intake/analyze", {"text": NOTE}).status == 200
    finally:
        replies.intake = json.dumps(INTAKE, ensure_ascii=False)
    assert c.post("/api/intake/analyze", {"text": "   "}).status == 400
    assert c.post("/api/intake/analyze", {"text": "a" * 3001}).status == 400
    assert c.post("/api/intake/analyze", {"text": 5}).body["error"]["code"] == "BAD_REQUEST"
    assert c.post("/api/intake/analyze", {}).status == 400


# ---------- 새 매물 만들기 (확인한 항목만 적용) ----------
def test_only_checked_items_are_applied_and_forbidden_paths_are_rejected(h: Harness) -> None:
    c = new_user(h)
    c.post("/api/settings/ai/consent", {"provider": "openai", "kind": "text"})
    a = c.post("/api/intake/analyze", {"text": NOTE}).body
    picked = [{"path": f["path"], "value": f["value"]} for f in a["preview"]["fields"] if f["defaultChecked"]]
    meta = {"provider": a["provider"], "model": a["model"], "analyzedAt": a["analyzedAt"]}

    created = c.post(
        "/api/projects",
        {
            "intake": {
                "fields": picked,
                "photoFacts": [{"space": f["space"], "text": f["text"]} for f in a["preview"]["photoFacts"]],
                "notes": ["( 렌트가능)3천3백/1200년 2년선납"],
                "meta": meta,
            }
        },
    )
    assert created.status == 201
    p = created.body["project"]
    assert p["intake"]["notes"] == ["( 렌트가능)3천3백/1200년 2년선납"]
    lst = p["listing"]
    assert [lst["dealType"], lst["monthlyDepositManwon"], lst["monthlyRentManwon"], lst["rooms"], lst["bathrooms"], lst["exclusiveAreaM2"]] == ["MONTHLY_RENT", 20000, 1200, 4, 3, 224.79]
    assert lst["location"]["legalDong"] == "동빙고동" and lst["location"]["jibun"] == "1-70" and lst["location"]["complexName"] == "엠베시애비뉴빌" and lst["location"]["sido"] == ""
    # 새 매물은 중개의뢰 확인·거래 가능 상태로 시작하며 날짜는 만든 날(로컬)이다. 메모 분석 결과로는 바뀌지 않는다
    today = date.today().isoformat()
    assert lst["brokerageRequest"]["confirmed"] is True and lst["brokerageRequest"]["requestedAt"] == today
    assert lst["status"] == "AVAILABLE" and lst["statusCheckedAt"] == today
    assert "otherTerms" not in lst  # 원문과 대조하지 못한 ‘다른 금액 조건’은 기본 해제라 들어가지 않는다
    assert "approval" not in p
    assert {"욕실 3개", "방 4개"} <= {x["text"] for x in p["intake"]["photoFacts"]}
    assert "010-1234" not in json.dumps(p, ensure_ascii=False)  # 원문 메모는 보관하지 않는다

    forged = c.post("/api/projects", {"intake": {"fields": [{"path": "listing.status", "value": "AVAILABLE"}], "photoFacts": [], "meta": meta}})
    assert (forged.status, forged.body["error"]["code"]) == (400, "BAD_INTAKE")
    # 값의 형식이 틀리면 스키마 검증에서 거부한다
    wrong = c.post("/api/projects", {"intake": {"fields": [{"path": "listing.rooms", "value": "많이"}], "photoFacts": [], "meta": meta}})
    assert (wrong.status, wrong.body["error"]["code"]) == (400, "BAD_INTAKE")


# ---------- 사진 AI 분석: 공간 라벨 제안 + 메모 사실 ----------
def test_note_facts_with_matching_label_only_are_sent_and_invented_ones_dropped(h: Harness) -> None:
    net.calls.clear()
    c = new_user(h)
    c.post("/api/settings/ai/consent", {"provider": "openai"})
    jpg = io.BytesIO()
    Image.open(ROOT / "public" / "sample-media" / "room-1.png").convert("RGB").save(jpg, format="JPEG")
    pid = c.post("/api/projects", {}).body["id"]
    up = c.upload(f"/api/projects/{pid}/photos", jpg.getvalue()).body

    proj = sample_project(approved=False).to_json_dict()
    base_photo = proj["photos"][0]
    photo = {
        **base_photo,
        "photoId": up["photoId"],
        "src": up["src"],
        "sha256": up["sha256"],
        "spaceLabel": "욕실",
        "order": 0,
        "caption": "",
        "description": "",
        "ai": {**base_photo["ai"], "sendAllowed": True},
        "privacy": {**base_photo["privacy"], "status": "CLEARED", "checked": {"faces": True, "mail": True, "vehiclePlate": True, "doorLock": True}},
    }
    proj = {**proj, "photos": [photo], "intake": {"analyzedAt": "x", "provider": "openai", "model": "m", "photoFacts": [{"space": "욕실", "text": "욕실 3개"}, {"space": "침실", "text": "방 4개"}]}}
    assert c.put(f"/api/projects/{pid}", proj).status == 200

    v = c.get(f"/api/projects/{pid}").body["project"]["photos"][0]
    ver = image_version_of(Project.model_validate({**proj, "photos": [v]}).photos[0])
    r = c.post(f"/api/projects/{pid}/photos/{up['photoId']}/caption", {"imageVersion": ver})
    assert r.status == 200, r.text
    user_text: str = sent()[-1]["input"][0]["content"][0]["text"]
    assert "사용자가 확인한 공간 라벨: 욕실" in user_text
    assert "욕실 3개" in user_text
    assert "방 4개" not in user_text  # 다른 공간의 사실은 보내지 않는다
    assert not re.search(r"동빙고|010-|서울|가상한빛", user_text)  # 주소·연락처·매물 정보 없음
    d = r.body["draft"]
    assert d["spaceLabel"] == "욕실" and d["noteFactsUsed"] == ["욕실 3개"] and d["needsReview"] is True
    assert "메모" in d["reviewReason"]
