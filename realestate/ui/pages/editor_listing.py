"""편집 화면 ‘매물·사무소’ 탭 (ListingTab.tsx)"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from nicegui import ui

from realestate.lib.format import DEAL_LABEL
from realestate.lib.property import PROPERTY_LABEL, direction_basis_label, profile_of, required_items_text
from realestate.ui import theme
from realestate.ui.pages._widgets import Binder, grid, note, row, section
from realestate.ui.pages.editor_state import EditorState

DIRS = ("동", "서", "남", "북", "북동", "북서", "남동", "남서")
MEMO_MAX_LINES = 12
MEMO_MAX_CHARS = 200
_NON_DIGIT = re.compile(r"\D")


def _num_text(v: Any) -> str:
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)


def _parse_items(text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in text.split("\n"):
        a = line.split(",")
        if a[0].strip():
            out.append({"name": a[0].strip(), "amountKrw": int(_NON_DIGIT.sub("", a[1] if len(a) > 1 else "") or 0)})
    return out


def build_listing_tab(state: EditorState, rerender: Callable[[], None]) -> None:
    p = state.project
    l = p.listing
    b = Binder(state, rerender)
    mf = l.maintenanceFee

    with section(
        "지원 범위·기본",
        "개업공인중개사가 의뢰받은 매매·전세·월세를 지원합니다. 매물 유형별 필수 표시 항목은 국토교통부고시 제2024-748호 제5조(토지)·제6조(건축물) 기준으로 검증하며, "
        "단독주택 여부·건축법상 용도 분류 등 앱이 구분하지 못하는 예외는 ‘수동 검토 필요’ 경고로 남습니다. 주변 매물 비교 카드는 아파트만 지원하고, 직거래는 미지원입니다.",
    ):
        with ui.label().classes("text-sm leading-relaxed " + theme.MUTED).mark("required-items"):
            ui.html(
                f"<strong>{PROPERTY_LABEL[l.propertyType]} 필수 표시 항목:</strong> " + " · ".join(required_items_text(l.propertyType)),
                sanitize=False,
            )
        with grid():
            b.text("매물 ID", "listing.listingId")
            b.select(
                "매물 유형",
                "listing.propertyType",
                [
                    ("APARTMENT", "아파트"),
                    ("OFFICETEL", "오피스텔"),
                    ("VILLA", "빌라·다세대"),
                    ("COMMERCIAL", "상가"),
                    ("LAND", "토지"),
                    ("OTHER", "기타"),
                ],
            )
            b.select("거래 형태", "listing.dealType", list(DEAL_LABEL.items()))
            b.select(
                "중개 형태",
                "listing.engagement",
                [("BROKER_COMMISSION", "개업공인중개사 의뢰"), ("DIRECT_DEAL", "직거래 (미지원)")],
                refresh=False,
            )
        with row():
            b.check("테스트용 가상 데이터 (승인과 무관하게 게시 금지)", "listing.isTestData")
            b.check("중개의뢰 확인", "listing.brokerageRequest.confirmed")
        with grid():
            b.text("중개의뢰일", "listing.brokerageRequest.requestedAt", placeholder="YYYY-MM-DD", empty_none=True)
            b.text("중개의뢰 확인 메모", "listing.brokerageRequest.evidenceNote", wide=True)
            b.select(
                "거래 가능 상태",
                "listing.status",
                [
                    ("UNKNOWN", "미확인"),
                    ("AVAILABLE", "거래 가능"),
                    ("CONTRACT_COMPLETED", "계약 완료"),
                    ("REQUEST_WITHDRAWN", "의뢰 철회"),
                ],
                refresh=False,
            )
            b.text("상태 확인일", "listing.statusCheckedAt", placeholder="YYYY-MM-DD", empty_none=True)

    with section("소재지·면적·가격 (금액은 만원 단위, 비우면 ‘미입력’)"):
        with grid():
            b.text("시·도", "listing.location.sido")
            b.text("시·군·구", "listing.location.sigungu")
            b.text("법정동", "listing.location.legalDong")
            b.text("지번", "listing.location.jibun", placeholder="123-4")
            b.text("단지·건물명", "listing.location.complexName")
            b.text("건물의 동", "listing.location.buildingDong", placeholder="101동")
            b.num("면적(㎡)" if l.propertyType == "LAND" else "전용면적(㎡)", "listing.exclusiveAreaM2", step=0.01)
            if l.propertyType == "LAND":
                b.text("지목", "listing.landCategory", placeholder="대, 전, 답 등 (토지대장 기준)", empty_none=True)
            if l.propertyType == "COMMERCIAL":
                b.text("건축물 용도", "listing.buildingUse", placeholder="제1종 근린생활시설 등 (건축법 시행령 별표 1)", empty_none=True)
        with row():
            b.check("소재지 표기 예외 적용(지번·동 생략)", "listing.location.exception.applied", refresh=True)
        if l.location.exception.applied:
            with grid():
                b.text("예외 적용 사유", "listing.location.exception.reason", wide=True)
        with grid():
            if l.dealType == "SALE":
                b.num("매매가(만원)", "listing.salePriceManwon")
            if l.dealType == "JEONSE":
                b.num("전세보증금(만원)", "listing.jeonseDepositManwon")
            if l.dealType == "MONTHLY_RENT":
                b.num("월세 보증금(만원)", "listing.monthlyDepositManwon")
                b.num("월 차임(만원)", "listing.monthlyRentManwon")

    with section("층·입주·구조"):
        with grid():
            b.num("해당 층", "listing.floor.currentFloor", hint="지하는 음수")
            b.num("총 층수", "listing.floor.totalFloors")
            b.num("방 수", "listing.rooms")
            b.num("욕실 수", "listing.bathrooms")
            b.text("사용승인일", "listing.useApprovalDate", placeholder="YYYY-MM-DD", empty_none=True)
        with row():
            b.check("해당 층 표기 예외(저·중·고층으로 대체, 의뢰인 요청 등)", "listing.floor.exception.applied", refresh=True)
        if l.floor.exception.applied:
            with grid():
                b.select(
                    "대체 표기", "listing.floor.band", [("", "선택"), ("저층", "저층"), ("중층", "중층"), ("고층", "고층")], refresh=False
                )
                b.text("예외 적용 사유", "listing.floor.exception.reason", wide=True)
        with grid():
            b.select(
                "입주가능일 구분",
                "listing.moveIn.type",
                [
                    ("UNKNOWN", "미확인"),
                    ("DATE", "날짜"),
                    ("IMMEDIATE", "즉시입주(확인된 경우만)"),
                    ("NEGOTIABLE_PERIOD", "협의 가능 초·중·하순"),
                ],
            )
            if l.moveIn.type == "DATE":
                b.text("입주가능일", "listing.moveIn.date", placeholder="YYYY-MM-DD", empty_none=True)
            if l.moveIn.type == "NEGOTIABLE_PERIOD":
                b.text("월", "listing.moveIn.periodMonth", placeholder="YYYY-MM", empty_none=True)
                b.select(
                    "순기", "listing.moveIn.period", [("", "선택"), ("초순", "초순"), ("중순", "중순"), ("하순", "하순")], refresh=False
                )
        if l.moveIn.type == "IMMEDIATE":
            with row():
                b.check("즉시 입주 가능함을 확인했습니다", "listing.moveIn.immediateConfirmed")
        with grid():
            b.select("방향", "listing.direction.value", [("", "선택"), *[(d, d + "향") for d in DIRS]], refresh=False)
            with ui.column().classes("min-w-0 gap-1.5 text-sm w-full").mark("direction-basis"):
                ui.label("방향 기준 (자동 표시)").classes(theme.LABEL)
                ui.label(f"{direction_basis_label(l.propertyType)} 기준").classes(
                    "w-full rounded-md border border-[#e0e3e7] bg-[#f5f7f9] px-3 py-2"
                )
                basis = (
                    "주거용이 아닌 건축물은 주된 출입구의 방향"
                    if profile_of(l.propertyType).directionBasis == "MAIN_ENTRANCE"
                    else "주거용 건축물은 거실·안방 등 주실의 방향"
                )
                ui.label(f"{basis}으로 영상·설명란에 함께 표시됩니다").classes(theme.HINT)
            b.select("주차", "listing.parking.status", [("UNKNOWN", "미확인"), ("AVAILABLE", "가능"), ("NONE", "없음")])
            if l.parking.status == "AVAILABLE":
                b.num("주차대수", "listing.parking.spaces")
        with grid():
            b.select(
                "위반건축물",
                "listing.buildingRegistry.violationBuilding",
                [("UNKNOWN", "미확인"), ("NO", "해당 없음"), ("YES", "위반건축물")],
                refresh=False,
            )
            b.select(
                "미등기",
                "listing.buildingRegistry.unregistered",
                [("UNKNOWN", "미확인"), ("NO", "등기됨"), ("YES", "미등기건물")],
                refresh=False,
            )

    with section("관리비 (미확인은 0원이 아니라 ‘확인 불가’)"):
        with grid():
            b.select("관리비 상태", "listing.maintenanceFee.status", [("UNKNOWN", "미확인"), ("CONFIRMED", "금액 확인"), ("NONE", "없음")])
            if mf.status == "CONFIRMED":
                b.num("월 관리비(원)", "listing.maintenanceFee.monthlyKrw")
        if mf.status == "CONFIRMED":
            with row():
                b.check("정액 관리비(체크 해제 시 월평균액)", "listing.maintenanceFee.isFixed")
            note("월 10만 원 이상 정액 관리비는 비목별 금액이 필요합니다. 한 줄에 “비목,금액” 형식으로 입력하세요.")
            items = ui.textarea(value="\n".join(f"{i.name},{_num_text(i.amountKrw)}" for i in mf.items)).props(
                'outlined dense rows=5 aria-label="관리비 비목별 금액"'
            )
            items.classes("w-full").mark("maintenance-items")
            items.on_value_change(lambda e: state.update("listing.maintenanceFee.items", _parse_items(e.value or "")))
            with grid():
                b.text("포함 비목 설명(월평균·10만 원 미만)", "listing.maintenanceFee.includedItemsNote", wide=True)
        if mf.status != "NONE":
            with row():
                b.check("비목별 금액/관리비 확인 불가 예외 적용", "listing.maintenanceFee.itemsUnverifiable.applied", refresh=True)
            if mf.itemsUnverifiable.applied:
                with grid():
                    b.text("확인 불가 사유", "listing.maintenanceFee.itemsUnverifiable.reason", wide=True)

    with section(
        "자막 문구 (선택)",
        "우위·확정 표현(최저가·시세보다 저렴·급매 등), 중개보조원 표시, 확인되지 않은 즉시입주·도보시간·옵션 문구는 검증에서 차단됩니다. 한 줄에 하나.",
    ):
        hl = (
            ui.textarea(value="\n".join(l.highlights))
            .props('outlined dense rows=3 aria-label="자막 문구"')
            .classes("w-full")
            .mark("highlights")
        )
        hl.on_value_change(lambda e: state.update("listing.highlights", [s for s in (e.value or "").split("\n") if s]))

    with section(
        "매물 메모 (내부 참고용 · 영상·설명란에 쓰이지 않음)",
        "연세·렌트 조건 등 항목에 없는 내용을 적어 두세요. 영상에 넣으려면 ‘자막 문구’에 직접 옮겨 적으세요(우위·미확인 문구는 검증에서 차단). "
        "한 줄에 메모 하나, 최대 12줄·줄당 200자입니다. 이 메모를 고쳐도 승인은 무효가 되지 않습니다.",
    ):
        memo = (
            ui.textarea(value="\n".join(p.intake.notes if p.intake else []))
            .props('outlined dense rows=4 aria-label="매물 메모"')
            .classes("w-full")
            .mark("memo")
        )
        count = ui.label().classes("text-sm").mark("memo-count")

        def show_count(text: str) -> None:
            lines = [s.strip() for s in text.split("\n") if s.strip()]
            too_many = len(lines) > MEMO_MAX_LINES
            too_long = any(len(s) > MEMO_MAX_CHARS for s in lines)
            msg = f"{len(lines)}/{MEMO_MAX_LINES}줄"
            if too_many:
                msg += f" — {MEMO_MAX_LINES}줄을 넘는 줄은 저장되지 않습니다."
            if too_long:
                msg += f" — {MEMO_MAX_CHARS}자를 넘는 줄은 {MEMO_MAX_CHARS}자까지만 저장됩니다."
            count.text = msg
            count.classes(replace="text-sm " + ("text-[#b07100]" if too_many or too_long else theme.MUTED))

        def memo_changed(e: Any) -> None:
            text = e.value or ""
            show_count(text)
            lines = [s.strip() for s in text.split("\n") if s.strip()]
            notes = [s[:MEMO_MAX_CHARS] for s in lines[:MEMO_MAX_LINES]]
            cur = state.project.intake.model_dump() if state.project.intake else {}
            state.update("intake", {"analyzedAt": "", "provider": "", "model": "", "photoFacts": [], **cur, "notes": notes})

        memo.on_value_change(memo_changed)
        show_count(memo.value)

    with section("중개사무소 프로필 (매물 데이터와 분리)", "개업공인중개사 성명만 기록합니다. 중개보조원 정보는 입력·표시하지 않습니다."):
        with grid():
            b.text("중개사무소 명칭", "office.name")
            b.text("소재지", "office.address", wide=True)
            b.text("전화번호", "office.phone")
            b.text("등록번호", "office.registrationNumber", placeholder="00000-0000-00000")
            b.text("개업공인중개사 성명(법인은 대표자)", "office.brokerName")
        with row():
            b.check("신고된 전화번호임을 확인했습니다", "office.phoneReported")
