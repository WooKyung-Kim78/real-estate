"""편집 화면 ‘매물·사무소’ 탭 (ListingTab.tsx)

선택·체크로 보이는 칸이 달라지는 부분(매물 유형·거래 형태·입주가능일 구분·주차·관리비 상태 등)은 탭 전체가 아니라 작은 refreshable 로만 다시 그린다.
탭 전체를 다시 그리면 페이지 높이가 잠깐 줄어 스크롤이 위로 올라가기 때문이다.
"""



from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from typing import Any

from nicegui import ui

from realestate.lib.facts import condition_rows
from realestate.lib.format import DEAL_LABEL
from realestate.lib.property import PROPERTY_LABEL, direction_basis_label, move_in_missing, profile_of, required_items_text
from realestate.ui import theme
from realestate.ui.components import button
from realestate.ui.pages._widgets import Binder, grid, note, row, section
from realestate.ui.pages.editor_state import EditorState
from realestate.ui.scroll import refresh_keeping_scroll, run_keeping_scroll

DIRS = ("동", "서", "남", "북", "북동", "북서", "남동", "남서")
MEMO_MAX_LINES = 12
MEMO_MAX_CHARS = 200
MAX_OTHER_TERMS = 5
_NON_DIGIT = re.compile(r"\D")
OTHER_KIND_OPTIONS = {
    "MONTHLY_RENT": "월세 (보증금 + 월 차임)",
    "JEONSE": "전세 (보증금)",
    "SALE": "매매 (매매가)",
    "YEARLY_RENT": "연세",
    "OTHER": "기타 (직접 입력)",
}
MOVE_IN_HELP = "입주가능일은 필수 표시 항목입니다. 날짜·즉시입주·초중하순 중 하나를 입력하세요. 비어 있으면 게시용 내보내기가 차단됩니다."


def today_text() -> str:
    """오늘 날짜(로컬, YYYY-MM-DD)"""
    return date.today().isoformat()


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
    cur: dict[str, Any] = {}

    def listing() -> Any:
        return state.project.listing

    # ---------- 유형·거래 형태에 따라 달라지는 부분 ----------
    @ui.refreshable
    def required_view() -> None:
        lt = listing()
        with ui.label().classes("text-sm leading-relaxed " + theme.MUTED).mark("required-items"):
            ui.html(
                f"<strong>{PROPERTY_LABEL[lt.propertyType]} 필수 표시 항목:</strong> " + " · ".join(required_items_text(lt.propertyType)),
                sanitize=False,
            )

    @ui.refreshable
    def area_view() -> None:
        lt = listing()
        with grid():
            b.num("면적(㎡)" if lt.propertyType == "LAND" else "전용면적(㎡)", "listing.exclusiveAreaM2", step=0.01)
            if lt.propertyType == "LAND":
                b.text("지목", "listing.landCategory", placeholder="대, 전, 답 등 (토지대장 기준)", empty_none=True)
            if lt.propertyType == "COMMERCIAL":
                b.text("건축물 용도", "listing.buildingUse", placeholder="제1종 근린생활시설 등 (건축법 시행령 별표 1)", empty_none=True)

    @ui.refreshable
    def price_view() -> None:
        lt = listing()
        with grid():
            if lt.dealType == "SALE":
                b.num("매매가(만원)", "listing.salePriceManwon")
            if lt.dealType == "JEONSE":
                b.num("전세보증금(만원)", "listing.jeonseDepositManwon")
            if lt.dealType == "MONTHLY_RENT":
                b.num("월세 보증금(만원)", "listing.monthlyDepositManwon")
                b.num("월 차임(만원)", "listing.monthlyRentManwon")
        with row():
            b.check("가격 조정(협의) 가능 — 영상 ‘거래 조건’ 카드에 ‘가격 조정: 협의 가능’으로 표시", "listing.priceNegotiable")

    def on_deal_type(_v: Any) -> None:
        refresh_keeping_scroll(price_view, other_terms_view)

    def on_property_type(_v: Any) -> None:
        refresh_keeping_scroll(required_view, area_view)
        move_in_sync()

    # ---------- 중개의뢰·거래 상태 ----------
    def on_status(v: Any) -> None:
        # 거래 가능으로 바꾸면 확인일을 오늘로 기록한다 (확인일 칸이 같이 바뀐다)
        if v == "AVAILABLE":
            cur["checked"].set_value(today_text())

    with section(
        "지원 범위·기본",
        "개업공인중개사가 의뢰받은 매매·전세·월세를 지원합니다. 매물 유형별 필수 표시 항목은 국토교통부고시 제2024-748호 제5조(토지)·제6조(건축물) 기준으로 검증하며, "
        "단독주택 여부·건축법상 용도 분류 등 앱이 구분하지 못하는 예외는 ‘수동 검토 필요’ 경고로 남습니다. 주변 매물 비교 카드는 아파트만 지원하고, 직거래는 미지원입니다.",
    ):
        required_view()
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
                on_change=on_property_type,
            )
            b.select("거래 형태", "listing.dealType", list(DEAL_LABEL.items()), on_change=on_deal_type)
            b.select(
                "중개 형태",
                "listing.engagement",
                [("BROKER_COMMISSION", "개업공인중개사 의뢰"), ("DIRECT_DEAL", "직거래 (미지원)")],
            )
        with row():
            b.check("테스트용 가상 데이터 (승인과 무관하게 게시 금지)", "listing.isTestData")
            b.check("중개의뢰 확인 (새 매물은 자동으로 확인됨)", "listing.brokerageRequest.confirmed")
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
                on_change=on_status,
            )
            cur["checked"] = b.text(
                "상태 확인일",
                "listing.statusCheckedAt",
                placeholder="YYYY-MM-DD",
                empty_none=True,
                hint="‘거래 가능’으로 바꾸면 오늘 날짜가 자동으로 기록됩니다 (고칠 수 있음).",
            )

    with section("소재지·면적·가격 (금액은 만원 단위, 비우면 ‘미입력’)"):
        with grid():
            b.text("시·도", "listing.location.sido")
            b.text("시·군·구", "listing.location.sigungu")
            b.text("법정동", "listing.location.legalDong")
            b.text("지번", "listing.location.jibun", placeholder="123-4")
            b.text("단지·건물명", "listing.location.complexName")
            b.text("건물의 동", "listing.location.buildingDong", placeholder="101동")
        area_view()

        def loc_exception(v: bool) -> None:
            cur["loc_reason"].set_visibility(v)

        with row():
            b.check("소재지 표기 예외 적용(지번·동 생략)", "listing.location.exception.applied", on_change=loc_exception)
        with grid() as loc_reason:
            b.text("예외 적용 사유", "listing.location.exception.reason", wide=True)
        cur["loc_reason"] = loc_reason
        loc_reason.set_visibility(bool(l.location.exception.applied))
        price_view()
        other_terms_view = _other_terms_editor(state)

    with section("층·입주·구조"):
        with grid():
            b.num("해당 층", "listing.floor.currentFloor", hint="지하는 음수")
            b.num("총 층수", "listing.floor.totalFloors")
            b.num("방 수", "listing.rooms")
            b.num("욕실 수", "listing.bathrooms")
            b.text("사용승인일", "listing.useApprovalDate", placeholder="YYYY-MM-DD", empty_none=True)

        def floor_exception(v: bool) -> None:
            cur["floor_exc"].set_visibility(v)

        with row():
            b.check("해당 층 표기 예외(저·중·고층으로 대체, 의뢰인 요청 등)", "listing.floor.exception.applied", on_change=floor_exception)
        with grid() as floor_exc:
            b.select("대체 표기", "listing.floor.band", [("", "선택"), ("저층", "저층"), ("중층", "중층"), ("고층", "고층")])
            b.text("예외 적용 사유", "listing.floor.exception.reason", wide=True)
        cur["floor_exc"] = floor_exc
        floor_exc.set_visibility(bool(l.floor.exception.applied))

        # 입주가능일 (필수): 구분 선택 + 구분에 따라 달라지는 칸 + 비었을 때의 빨간 안내
        @ui.refreshable
        def move_in_fields() -> None:
            mi = listing().moveIn
            if mi.type == "DATE":
                b.text("입주가능일", "listing.moveIn.date", placeholder="YYYY-MM-DD", empty_none=True, required=True)
            if mi.type == "NEGOTIABLE_PERIOD":
                b.text("월", "listing.moveIn.periodMonth", placeholder="YYYY-MM", empty_none=True, required=True)
                b.select("순기", "listing.moveIn.period", [("", "선택"), ("초순", "초순"), ("중순", "중순"), ("하순", "하순")], required=True)
            if mi.type == "IMMEDIATE":
                with ui.element("div").classes("col-span-full"):
                    b.check("즉시 입주 가능함을 확인했습니다", "listing.moveIn.immediateConfirmed")

        def move_in_sync() -> None:
            """‘필수’ 별표·빨간 테두리·빨간 안내를 현재 값에 맞춘다"""
            lt = listing()
            required = profile_of(lt.propertyType).moveIn
            missing = move_in_missing(lt)
            cur["move_in_star"].set_visibility(required)
            cur["move_in_help"].set_visibility(missing)
            if missing:
                cur["move_in_sel"].classes(add="re-required")
            else:
                cur["move_in_sel"].classes(remove="re-required")

        def on_move_in_type(_v: Any) -> None:
            refresh_keeping_scroll(move_in_fields)

        with grid():
            sel = b.select(
                "입주가능일 구분",
                "listing.moveIn.type",
                [
                    ("UNKNOWN", "미확인"),
                    ("DATE", "날짜"),
                    ("IMMEDIATE", "즉시입주(확인된 경우만)"),
                    ("NEGOTIABLE_PERIOD", "협의 가능 초·중·하순"),
                ],
                required=True,
                on_change=on_move_in_type,
            )
            cur["move_in_sel"] = sel
            cur["move_in_star"] = sel.star  # type: ignore[attr-defined]
            move_in_fields()
            help_label = (
                ui.label(MOVE_IN_HELP).classes("col-span-full text-sm font-medium text-[#de2024]").mark("move-in-required").props('role="alert"')
            )
            cur["move_in_help"] = help_label
        move_in_sync()
        state.listen("move-in-sync", move_in_sync)

        with grid():
            b.select("방향", "listing.direction.value", [("", "선택"), *[(d, d + "향") for d in DIRS]])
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

            @ui.refreshable
            def parking_spaces() -> None:
                if listing().parking.status == "AVAILABLE":
                    b.num("주차대수", "listing.parking.spaces")

            b.select(
                "주차",
                "listing.parking.status",
                [("UNKNOWN", "미확인"), ("AVAILABLE", "가능"), ("NONE", "없음")],
                on_change=lambda _v: refresh_keeping_scroll(parking_spaces),
            )
            parking_spaces()
        with grid():
            b.select(
                "위반건축물",
                "listing.buildingRegistry.violationBuilding",
                [("UNKNOWN", "미확인"), ("NO", "해당 없음"), ("YES", "위반건축물")],
            )
            b.select(
                "미등기",
                "listing.buildingRegistry.unregistered",
                [("UNKNOWN", "미확인"), ("NO", "등기됨"), ("YES", "미등기건물")],
            )

    with section("관리비 (미확인은 0원이 아니라 ‘확인 불가’)"):

        @ui.refreshable
        def fee_amount() -> None:
            if listing().maintenanceFee.status == "CONFIRMED":
                b.num("월 관리비(원)", "listing.maintenanceFee.monthlyKrw")

        @ui.refreshable
        def fee_detail() -> None:
            m = listing().maintenanceFee
            if m.status == "CONFIRMED":
                with row():
                    b.check("정액 관리비(체크 해제 시 월평균액)", "listing.maintenanceFee.isFixed")
                note("월 10만 원 이상 정액 관리비는 비목별 금액이 필요합니다. 한 줄에 “비목,금액” 형식으로 입력하세요.")
                items = ui.textarea(value="\n".join(f"{i.name},{_num_text(i.amountKrw)}" for i in m.items)).props(
                    'outlined dense rows=5 aria-label="관리비 비목별 금액"'
                )
                items.classes("w-full").mark("maintenance-items")
                items.on_value_change(lambda e: state.update("listing.maintenanceFee.items", _parse_items(e.value or "")))
                with grid():
                    b.text("포함 비목 설명(월평균·10만 원 미만)", "listing.maintenanceFee.includedItemsNote", wide=True)
            if m.status != "NONE":
                with row():
                    b.check(
                        "비목별 금액/관리비 확인 불가 예외 적용",
                        "listing.maintenanceFee.itemsUnverifiable.applied",
                        on_change=lambda v: cur["fee_reason"].set_visibility(v),
                    )
                with grid() as fee_reason:
                    b.text("확인 불가 사유", "listing.maintenanceFee.itemsUnverifiable.reason", wide=True)
                cur["fee_reason"] = fee_reason
                fee_reason.set_visibility(bool(m.itemsUnverifiable.applied))

        with grid():
            b.select(
                "관리비 상태",
                "listing.maintenanceFee.status",
                [("UNKNOWN", "미확인"), ("CONFIRMED", "금액 확인"), ("NONE", "없음")],
                on_change=lambda _v: refresh_keeping_scroll(fee_amount, fee_detail),
            )
            fee_amount()
        fee_detail()

    with section(
        "영상 ‘거래 조건’ 카드에 표시되는 내용 (읽기 전용)",
        "거래 형태에 해당하는 금액 조건(보증금·월 차임·가격 조정·다른 금액 조건·관리비)이 모두 영상과 설명란에 표시됩니다. 위 입력을 고치면 이 목록도 바로 바뀝니다.",
        mark="conditions-preview",
    ):

        @ui.refreshable
        def conditions_view() -> None:
            with ui.column().classes("w-full gap-0 rounded-lg border border-[#e0e3e7] bg-[#f9fafb]"):
                for label, value in condition_rows(listing()):
                    main, *rest = value.split("\n")
                    with ui.row().classes("w-full flex-nowrap items-baseline gap-3 border-b border-[#e0e3e7] px-4 py-2 last:border-b-0"):
                        ui.label(label).classes("w-44 shrink-0 text-sm " + theme.MUTED)
                        with ui.column().classes("min-w-0 gap-0"):
                            ui.label(main).classes("text-sm font-semibold")
                            for r in rest:
                                ui.label(r).classes("text-xs " + theme.MUTED)

        conditions_view()
        state.listen("conditions-view", conditions_view.refresh)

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
        "항목에 없는 내용을 적어 두세요. 영상에 넣으려면 ‘자막 문구’에 직접 옮겨 적으세요(우위·미확인 문구는 검증에서 차단). "
        "연세·렌트 등 다른 거래 조건의 금액은 위 ‘다른 금액 조건’에 넣으면 영상에 함께 표시됩니다. "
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
            cur_intake = state.project.intake.model_dump() if state.project.intake else {}
            state.update("intake", {"analyzedAt": "", "provider": "", "model": "", "photoFacts": [], **cur_intake, "notes": notes})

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


def _other_terms_editor(state: EditorState) -> Any:
    """대표 거래 형태 외에 함께 보여 줄 금액 조건(전세·월세·연세·기타) 목록 편집. 다시 그리는 함수가 든 refreshable 을 돌려준다."""

    def terms() -> list[dict[str, Any]]:
        return [t.model_dump(mode="python") for t in (state.project.listing.otherTerms or [])]

    def push(nxt: list[dict[str, Any]]) -> str | None:
        return state.update("listing.otherTerms", nxt)

    def set_field(i: int, key: str, value: Any, widget: Any | None = None) -> None:
        cur = terms()
        if i >= len(cur):
            return
        cur[i][key] = value
        err = push(cur)
        if widget is not None:
            widget.error = err

    def num_value(x: Any) -> Any:
        return None if x is None or x == "" else int(x) if isinstance(x, float) and x.is_integer() else x

    def add() -> None:
        cur = terms()
        first = "JEONSE" if state.project.listing.dealType == "MONTHLY_RENT" else "MONTHLY_RENT"
        cur.append({"kind": first, "priceManwon": None, "depositManwon": None, "monthlyRentManwon": None, "note": ""})
        if push(cur) is None:
            run_keeping_scroll(view.refresh)

    def remove(i: int) -> None:
        cur = terms()
        if i < len(cur):
            cur.pop(i)
            push(cur)
            run_keeping_scroll(view.refresh)

    @ui.refreshable
    def view() -> None:
        cur = terms()
        with ui.column().classes("w-full gap-2 mt-2").mark("other-terms"):
            ui.label("다른 금액 조건").classes(theme.LABEL)
            note(
                "같은 매물에 다른 거래 형태의 조건도 있으면(예: 월세 매물의 전세·연세 조건) 여기에 추가하세요. "
                "영상 ‘거래 조건’ 카드와 설명란에 모두 표시되며 승인 대상(가격)에 포함됩니다. 최대 5개."
            )
            for i, t in enumerate(cur):
                _term_row(i, t, set_field, num_value, remove)
            add_btn = button("다른 금액 조건 추가", variant="outline", icon="add", small=True, on_click=add, marker="other-term-add")
            add_btn.set_enabled(len(cur) < MAX_OTHER_TERMS)

    view()
    return view


def _term_row(
    i: int, t: dict[str, Any], set_field: Callable[..., None], num_value: Callable[[Any], Any], remove: Callable[[int], None]
) -> None:
    kind = t["kind"]
    labels: dict[str, ui.label] = {}
    cols: dict[str, ui.column] = {}

    def field_col(key: str, text: str) -> Any:
        col = ui.column().classes("min-w-0 gap-1.5")
        with col:
            labels[key] = ui.label(text).classes(theme.LABEL)
        cols[key] = col
        return col

    with ui.row().classes("w-full flex-wrap items-end gap-3 rounded-lg border border-[#e0e3e7] p-3").mark(f"other-term-{i}"):
        with field_col("kind", "거래 형태"):
            sel = ui.select(OTHER_KIND_OPTIONS, value=kind).props('outlined dense options-dense aria-label="다른 조건 거래 형태"')
            sel.classes("w-48").mark(f"other-term-{i}-kind")
        with field_col("dep", "보증금(만원)"):
            dep = ui.number(value=t.get("depositManwon"), format=None).props('outlined dense aria-label="다른 조건 보증금"').classes("w-36")
            dep.mark(f"other-term-{i}-deposit")
        with field_col("rent", "월 차임(만원)"):
            rent = ui.number(value=t.get("monthlyRentManwon"), format=None).props('outlined dense aria-label="다른 조건 월 차임"')
            rent.classes("w-36").mark(f"other-term-{i}-rent")
        with field_col("price", "매매가(만원)"):
            price = ui.number(value=t.get("priceManwon"), format=None).props('outlined dense aria-label="다른 조건 금액"').classes("w-36")
            price.mark(f"other-term-{i}-price")
        with field_col("note", "보충 설명 (예: 2년 선납)"):
            nt = ui.input(value=t.get("note") or "").props('outlined dense maxlength=60 aria-label="다른 조건 보충 설명"').classes("w-64")
            nt.mark(f"other-term-{i}-note")
        button("삭제", variant="outline", small=True, on_click=lambda i=i: remove(i), marker=f"other-term-{i}-remove")

    def fields_for(k: str) -> None:
        cols["dep"].set_visibility(k in ("JEONSE", "MONTHLY_RENT"))
        cols["rent"].set_visibility(k == "MONTHLY_RENT")
        cols["price"].set_visibility(k in ("SALE", "YEARLY_RENT"))
        labels["price"].text = "연세(만원)" if k == "YEARLY_RENT" else "매매가(만원)"
        labels["note"].text = "내용 (직접 입력)" if k == "OTHER" else "보충 설명 (예: 2년 선납)"

    def kind_changed(e: Any) -> None:
        k = e.value
        set_field(i, "kind", k)
        # 표시하지 않는 금액은 비워 둔다 (숨은 값이 승인 대상에 남지 않게)
        if k not in ("JEONSE", "MONTHLY_RENT"):
            dep.set_value(None)
        if k != "MONTHLY_RENT":
            rent.set_value(None)
        if k not in ("SALE", "YEARLY_RENT"):
            price.set_value(None)
        fields_for(k)

    sel.on_value_change(kind_changed)
    dep.on_value_change(lambda e: set_field(i, "depositManwon", num_value(e.value), dep))
    rent.on_value_change(lambda e: set_field(i, "monthlyRentManwon", num_value(e.value), rent))
    price.on_value_change(lambda e: set_field(i, "priceManwon", num_value(e.value), price))
    nt.on_value_change(lambda e: set_field(i, "note", e.value or "", nt))
    fields_for(kind)
