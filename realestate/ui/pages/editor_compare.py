"""편집 화면 ‘주변 매물 비교’ 탭 (CompareTab.tsx)"""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

from nicegui import events, ui

from realestate.lib.compare.asking import AskingCsvInput, parse_asking_csv
from realestate.lib.compare.cards import subject_price_text
from realestate.lib.compare.engine import REASON_LABEL, CompareResult, GroupResult, compare_rows, rank_subject_among_asking
from realestate.lib.compare.molit import CsvProviderInput, ImportResult, merge_imported_rows, parse_molit_csv
from realestate.lib.format import DEAL_LABEL, format_area, format_manwon, today_kst
from realestate.lib.links import ALLOWED_LINK_HOSTS, parse_allowed_external_url
from realestate.lib.schema import CompareKind, ComparisonRow
from realestate.ui import theme
from realestate.ui.components import alert, button
from realestate.ui.pages._widgets import Binder, grid, labeled, note, row, section, simple_table, warn_text
from realestate.ui.pages.editor_state import EditorState

MAX_CSV_BYTES = 20 * 1024 * 1024


def _amount(r: ComparisonRow) -> str:
    if r.dealType == "SALE":
        return format_manwon(r.priceManwon)
    if r.dealType == "JEONSE":
        return f"전세 {format_manwon(r.depositManwon)}"
    return f"보증금 {format_manwon(r.depositManwon)} / 월 {format_manwon(r.monthlyRentManwon)}"


def _row_table(rows: list[ComparisonRow], kind: CompareKind) -> None:
    headers = [
        "단지(소재지)",
        "유형",
        "전용",
        "층",
        "금액",
        "확인일" if kind == "ASKING" else "계약일",
        "취소" if kind == "REPORTED_TRANSACTION" else "영상 권한",
        "출처",
    ]
    body = []
    for r in rows:
        if kind == "REPORTED_TRANSACTION":
            extra = "아니오" if r.cancelled == "NO" else "취소" if r.cancelled == "YES" else "확인 불가"
        else:
            extra = "허용" if r.usage.videoReuseAllowed else "미확인"
        body.append(
            [
                f"{r.complex.name} ({r.complex.sigungu} {r.complex.legalDong} {r.complex.jibun})",
                DEAL_LABEL[r.dealType],
                format_area(r.exclusiveAreaM2),
                "-" if r.floor is None else f"{r.floor:g}",
                _amount(r),
                (r.verifiedAt if kind == "ASKING" else r.contractDate) or "",
                extra,
                r.source.name,
            ]
        )
    simple_table(headers, body)


def _group(title: str, g: GroupResult, kind: CompareKind) -> None:
    with ui.column().classes("w-full gap-2"):
        ui.label(title).classes("text-sm font-semibold")
        if g.insufficient:
            warn_text(
                f"비교 자료 부족 — 유효 표본 {len(g.comparable)}건 (3건 미만이면 영상용 범위를 만들지 않고 기본 영상에서 카드를 생략합니다)"
            )
        else:
            s = g.summary
            assert s is not None
            rng = (
                format_manwon(s.minManwon) if s.minManwon == s.maxManwon else f"{format_manwon(s.minManwon)} ~ {format_manwon(s.maxManwon)}"
            )
            dep = f" · 보증금 {format_manwon(s.depositManwon)} 동일 거래의 월 차임" if s.depositManwon else ""
            with ui.row().classes("items-baseline gap-2"):
                ui.label(f"유효 {s.n}건 · {rng}").classes("text-sm font-semibold")
                ui.label(f"(중앙값 {format_manwon(s.medianManwon)}{dep})").classes("text-xs " + theme.MUTED)
        if g.summaryOmittedReason:
            note(g.summaryOmittedReason)
        _row_table(g.included, kind)


def build_compare_tab(state: EditorState, rerender: Callable[[], None]) -> None:
    p = state.project
    c = p.comparison
    ls = p.listing
    ui_state: dict[str, Any] = state.ui.setdefault(
        "compare",
        {
            "tab": "ASKING",
            "msg": "",
            "pending": None,
            "manual": {
                "name": None,
                "area": None,
                "floor": None,
                "price": None,
                "deposit": None,
                "rent": None,
                "source": "",
                "verifiedAt": None,
                "app": False,
                "video": False,
                "basis": "",
            },
        },
    )
    tab: CompareKind = ui_state["tab"]
    manual: dict[str, Any] = ui_state["manual"]
    if manual["name"] is None:
        manual.update(name=ls.location.complexName, area=ls.exclusiveAreaM2, verifiedAt=today_kst())
    b = Binder(state, rerender)

    with ui.element("div").classes("my-2 w-full rounded-lg bg-[#2256bb] px-4 py-3 text-sm text-white shadow-sm"):
        ui.html(
            f"<strong>홍보 대상 매물</strong> {_esc(ls.location.complexName or '(단지명 없음)')} · {DEAL_LABEL[ls.dealType]} · 전용 {format_area(ls.exclusiveAreaM2)} · "
            f"{'-' if ls.floor.currentFloor is None else f'{ls.floor.currentFloor:g}'}층 · <strong>이 매물 호가 {_esc(subject_price_text(ls))}</strong>",
            sanitize=False,
        )

    with section(
        "비교 조건",
        "±5㎡, 90일, 3건, 호가 확인일 7일은 법정 기준이 아니라 변경 가능한 앱 기본값입니다. 인근 단지는 명시적으로 넓힌 경우에만 포함되며 같은 단지와 섞이지 않고 별도 그룹으로 표시됩니다.",
    ):
        with grid():
            b.text("조회일(비교 기준일)", "comparison.queryDate", placeholder="YYYY-MM-DD", empty_none=True)
            b.num("전용면적 허용 범위 ±㎡", "comparison.options.areaToleranceM2", step=0.5, default=5)
            b.num("실거래 기간(일)", "comparison.options.recentDays", default=90)
            b.num("최소 유효 표본(건)", "comparison.options.minSample", default=3)
            b.num("호가 확인일 허용(일)", "comparison.options.askingMaxAgeDays", default=7)
        with row():
            b.check("인근 단지까지 범위 넓히기", "comparison.options.nearby.enabled", refresh=True)
            if c.options.nearby.enabled:
                sel = ui.select(
                    {"SAME_LEGAL_DONG": "같은 법정동의 다른 단지", "LISTED_COMPLEXES": "지정한 단지만"}, value=c.options.nearby.scope
                )
                sel.props('outlined dense options-dense aria-label="인근 단지 범위"').classes("w-56").mark(
                    "comparison.options.nearby.scope"
                )

                def scope_changed(e: events.ValueChangeEventArguments) -> None:
                    state.update("comparison.options.nearby.scope", e.value)
                    rerender()

                sel.on_value_change(scope_changed)
        if c.options.nearby.enabled and c.options.nearby.scope == "LISTED_COMPLEXES":
            with grid("sm:grid-cols-1"):
                with labeled("인근 단지명 (쉼표로 구분)"):
                    names = (
                        ui.input(value=", ".join(c.options.nearby.complexNames))
                        .props('outlined dense aria-label="인근 단지명"')
                        .classes("w-full")
                        .mark("nearby-names")
                    )
                    names.on_value_change(
                        lambda e: state.update(
                            "comparison.options.nearby.complexNames", [s.strip() for s in (e.value or "").split(",") if s.strip()]
                        )
                    )
        ui.label("영상 카드 선택").classes("text-sm font-semibold mt-2")
        with row():
            b.check("‘최근 신고 실거래 참고’ 카드", "comparison.cardSelection.reported")
            b.check("‘현재 유사 매물 호가’ 카드 (영상 재사용 권한이 확인된 자료만)", "comparison.cardSelection.asking")
            b.check("인근 단지(별도 집계) 포함", "comparison.cardSelection.nearby", disabled=not c.options.nearby.enabled)

    with section(
        "네이버 부동산 원문 열기",
        f"사용자가 입력한 링크를 새 탭에서 여는 기능만 제공합니다. 앱·서버가 해당 URL 을 조회·파싱하거나 화면·사진·설명문을 복제하지 않습니다. 허용 도메인: {', '.join(ALLOWED_LINK_HOSTS)} (HTTPS)",
    ):
        with row():
            url = (
                ui.input(value=c.naverUrl, placeholder="https://new.land.naver.com/...")
                .props('outlined dense aria-label="네이버 부동산 링크"')
                .classes("min-w-60 flex-1")
            )
            url.mark("comparison.naverUrl")
            open_btn = button("네이버 부동산 원문 열기", variant="outline", marker="naver-open")
        why = warn_text("")

        def link_changed(v: str) -> None:
            r = parse_allowed_external_url(v)
            open_btn.set_enabled(r.ok)
            why.text = r.reason or "" if (v and not r.ok) else ""
            why.set_visibility(bool(v and not r.ok))

        def url_changed(e: events.ValueChangeEventArguments) -> None:
            state.update("comparison.naverUrl", e.value or "")
            link_changed(e.value or "")

        def open_link() -> None:
            r = parse_allowed_external_url(url.value or "")
            if r.ok and r.url:
                ui.navigate.to(r.url, new_tab=True)

        url.on_value_change(url_changed)
        open_btn.on_click(open_link)
        link_changed(c.naverUrl)

    def set_tab(e: events.ValueChangeEventArguments) -> None:
        ui_state["tab"] = e.value
        rerender()

    with ui.tabs(value=tab, on_change=set_tab).props("dense align=left").classes("mt-4").props('aria-label="비교 자료 종류"'):
        ui.tab("ASKING", "현재 매물 호가")
        ui.tab("REPORTED_TRANSACTION", "최근 신고 실거래")
    note("두 자료는 서로 다른 성격이므로 합산·평균·순위에 섞지 않습니다.")

    async def read_file(e: events.UploadEventArguments, kind: CompareKind) -> None:
        data = await e.file.read()
        if len(data) > MAX_CSV_BYTES:
            ui_state["msg"] = "파일이 너무 큽니다 (20MB 이하)"
            rerender()
            return
        qd = state.project.comparison.queryDate or ""
        if kind == "ASKING":
            result = await asyncio.to_thread(parse_asking_csv, AskingCsvInput(e.file.name, data))
        else:
            result = await asyncio.to_thread(parse_molit_csv, CsvProviderInput(e.file.name, data, qd or today_kst()))
        ui_state["pending"] = (result, kind)
        ui_state["msg"] = ""
        rerender()

    if tab == "ASKING":
        with section(
            "호가 가져오기 (자체·제휴 데이터, 앱에서 사용 권한이 확인된 자료만)",
            "네이버 부동산 등 외부 사이트 자료를 크롤링·복사해 넣지 마세요. CSV 열: 행ID, 거래유형, 단지명, 시도, 시군구, 법정동, 지번, 전용면적, 층, 매매가(만원), "
            "보증금(만원), 월차임(만원), 출처, 출처구분, 확인일, 앱조회허용, 영상재사용허용, 권한근거, 매물참조ID",
        ):
            ui.upload(label="호가 CSV 파일", auto_upload=True, on_upload=lambda e: read_file(e, "ASKING")).props(
                'accept=".csv,text/csv" flat bordered aria-label="호가 CSV 파일"'
            ).classes("w-full").mark("upload-asking")
            with ui.expansion("수동 입력").classes("w-full rounded-md border border-[#e0e3e7]"):
                _manual_form(state, manual, rerender)
    else:
        with section(
            "신고 실거래 가져오기 (국토교통부 실거래가 공개시스템 CSV)",
            "국토교통부 실거래가 공개시스템에서 내려받은 아파트 매매 또는 전월세 CSV 를 선택하세요. API 키는 필요하지 않습니다. 읽을 수 없는 행은 사유와 함께 표시되며 누락 값은 0원으로 바꾸지 않습니다.",
        ):
            ui.upload(label="실거래 CSV 파일", auto_upload=True, on_upload=lambda e: read_file(e, "REPORTED_TRANSACTION")).props(
                'accept=".csv,text/csv" flat bordered aria-label="실거래 CSV 파일"'
            ).classes("w-full").mark("upload-reported")

    pending = ui_state["pending"]
    if pending and pending[1] == tab:
        _pending_section(state, ui_state, pending[0], pending[1], rerender)
    if ui_state["msg"]:
        note(ui_state["msg"]).mark("compare-msg")

    if not c.queryDate:
        warn_text("조회일을 입력하면 비교 결과가 계산됩니다.")
        return
    results: dict[str, CompareResult] = {
        "ASKING": compare_rows("ASKING", ls, c.askingRows, c.queryDate, c.options),
        "REPORTED_TRANSACTION": compare_rows("REPORTED_TRANSACTION", ls, c.reportedRows, c.queryDate, c.options),
    }
    res = results[tab]
    rows = c.askingRows if tab == "ASKING" else c.reportedRows
    with section(
        "현재 매물 호가 비교 결과" if tab == "ASKING" else "최근 신고 실거래 비교 결과",
        f"조회일 {res.queryDate} · 총 {len(rows)}건 중 유효 {len(res.same.included) + (len(res.nearby.included) if res.nearby else 0)}건",
        mark="compare-result",
    ):
        _group("같은 단지", res.same, tab)
        if res.nearby:
            _group("인근 단지 (별도 집계 · 같은 단지와 섞지 않음)", res.nearby, tab)
        rank = rank_subject_among_asking(ls, results["ASKING"]) if tab == "ASKING" else None
        if rank:
            note(
                f"참고(앱 화면 전용, 영상·설명란에는 쓰지 않음): 호가 표본 {rank.of}건 중 이 매물은 금액 오름차순 {rank.rank}번째입니다. 우열을 뜻하지 않습니다."
            )
        for n in res.notes:
            note(n)
        if res.review:
            with alert("warning", f"검토 필요 {len(res.review)}건 (자동 집계에서 제외됨)"):
                for v in res.review:
                    ui.label(
                        f"• {v.row.complex.name} · {format_area(v.row.exclusiveAreaM2)} · {'-' if v.row.floor is None else f'{v.row.floor:g}'}층 · {_amount(v.row)} — "
                        f"{REASON_LABEL[v.reason]}: {v.detail}"
                    ).classes("text-sm")
        with ui.expansion(f"제외된 행 {len(res.excluded)}건").classes("w-full rounded-md border border-[#e0e3e7]"):
            simple_table(
                ["단지", "금액", "사유"],
                [[v.row.complex.name, _amount(v.row), f"{REASON_LABEL[v.reason]} {v.detail}"] for v in res.excluded],
                empty="제외된 행이 없습니다",
            )
        if rows:
            key = "comparison.askingRows" if tab == "ASKING" else "comparison.reportedRows"

            def clear_rows() -> None:
                state.update(key, [])
                rerender()

            button("이 탭 자료 모두 삭제", variant="destructive", on_click=clear_rows, marker="compare-clear")


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _manual_form(state: EditorState, manual: dict[str, Any], rerender: Callable[[], None]) -> None:
    deal = state.project.listing.dealType

    def text(label: str, key: str, wide: bool = False) -> None:
        with labeled(label, wide=wide):
            ui.input(value=manual[key] or "", on_change=lambda e, k=key: manual.__setitem__(k, e.value or "")).props(
                f'outlined dense aria-label="{label}"'
            ).classes("w-full")

    def num(label: str, key: str, step: float = 1) -> None:
        with labeled(label):
            ui.number(value=manual[key], step=step, format=None, on_change=lambda e, k=key: manual.__setitem__(k, e.value)).props(
                f'outlined dense aria-label="{label}"'
            ).classes("w-full")

    with grid():
        text("단지명", "name")
        num("전용면적(㎡)", "area", 0.01)
        num("층", "floor")
        if deal == "SALE":
            num("매매가(만원)", "price")
        else:
            num("보증금(만원)", "deposit")
        if deal == "MONTHLY_RENT":
            num("월 차임(만원)", "rent")
        text("출처", "source")
        text("확인일", "verifiedAt")
        text("권한 근거", "basis", wide=True)

    def add() -> None:
        p = state.project
        dt = p.listing.dealType
        rowd = {
            "rowId": f"manual-{int(time.time() * 1000)}",
            "kind": "ASKING",
            "dealType": dt,
            "complex": {
                "name": manual["name"] or "",
                "sido": p.listing.location.sido,
                "sigungu": p.listing.location.sigungu,
                "legalDong": p.listing.location.legalDong,
                "jibun": p.listing.location.jibun,
            },
            "exclusiveAreaM2": manual["area"],
            "floor": manual["floor"],
            "priceManwon": manual["price"] if dt == "SALE" else None,
            "depositManwon": None if dt == "SALE" else manual["deposit"],
            "monthlyRentManwon": manual["rent"] if dt == "MONTHLY_RENT" else None,
            "source": {"name": manual["source"], "kind": "MANUAL"},
            "verifiedAt": manual["verifiedAt"] or None,
            "cancelled": "UNKNOWN",
            "usage": {"appViewAllowed": manual["app"], "videoReuseAllowed": manual["video"], "basis": manual["basis"]},
        }
        rows = [r.model_dump(mode="python") for r in p.comparison.askingRows]
        err = state.update("comparison.askingRows", [*rows, rowd])
        if err:
            state.notify(f"호가 행을 추가하지 못했습니다: {err}")
            return
        rerender()

    with row():
        ui.checkbox("앱 조회 허용", value=manual["app"], on_change=lambda e: manual.__setitem__("app", bool(e.value))).props(
            "dense"
        ).classes("text-sm")
        ui.checkbox("영상 재사용 허용", value=manual["video"], on_change=lambda e: manual.__setitem__("video", bool(e.value))).props(
            "dense"
        ).classes("text-sm")
        button("호가 행 추가", variant="outline", on_click=add, marker="manual-add")


def _pending_section(
    state: EditorState, ui_state: dict[str, Any], result: ImportResult, kind: CompareKind, rerender: Callable[[], None]
) -> None:
    def commit() -> None:
        key = "askingRows" if kind == "ASKING" else "reportedRows"
        cur = getattr(state.project.comparison, key)
        merged = merge_imported_rows(cur, result)
        err = state.update(f"comparison.{key}", [r.model_dump(mode="python") for r in merged.rows])
        if err:
            state.notify(f"가져오기 실패: {err}")
            return
        if not state.project.comparison.queryDate:
            state.update("comparison.queryDate", today_kst())
        ui_state["msg"] = (
            "이미 가져온 파일이라 건너뛰었습니다."
            if merged.skipped
            else f"{len(result.rows)}건을 가져왔습니다. 비교 자료가 바뀌었으므로 기존 승인은 무효가 됩니다."
        )
        ui_state["pending"] = None
        rerender()

    def cancel() -> None:
        ui_state["pending"] = None
        rerender()

    with section(f"가져오기 미리보기 ({result.encoding})", mark="import-preview"):
        for fe in result.fileErrors:
            warn_text(f"파일 오류: {fe}")
        ui.label(f"읽은 행 {len(result.rows)}건 · 읽을 수 없는 행 {len(result.errors)}건").classes("text-sm")
        if result.errors:
            simple_table(["줄", "사유", "원본"], [[str(e.lineNumber), e.reason, e.raw] for e in result.errors])
        with row():
            button(f"{len(result.rows)}건 가져오기", on_click=commit, marker="import-commit").set_enabled(
                not result.fileErrors and bool(result.rows)
            )
            button("취소", variant="outline", on_click=cancel)
