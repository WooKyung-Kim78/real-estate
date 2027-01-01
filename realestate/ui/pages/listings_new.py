"""새 매물 만들기 대화상자 (NewListingDialog.tsx): 빈 매물 / 매물 메모를 AI 로 정리해 초안 만들기"""

from __future__ import annotations

import html
from collections.abc import Callable
from typing import Any

from nicegui import ui

from realestate.lib.ai.intake import INTAKE_TEXT_MAX
from realestate.lib.ai.types import CaptionError
from realestate.lib.app_types import LocalUser
from realestate.ui import theme
from realestate.ui.components import alert, badge, button, set_busy
from realestate.ui.pages._widgets import link
from realestate.ui.session import error_message, get_ctx, toast

PLACEHOLDER = "엠베시애비뉴빌 동빙고동1-70 302호\n전용 68평 / 방4화3 / 주차2대\n(월세: 보증금2억/1200)/즉시입주\n관리비 50만원"
BASIS = {"explicit": ("메모 그대로", "muted"), "converted": ("환산", "info"), "inferred": ("AI 추정", "warning")}


def create_new_listing_dialog(user: LocalUser, on_created: Callable[[str], None]) -> Callable[[], None]:
    """대화상자를 만들고 여는 함수를 돌려준다. 만들어지면 on_created(매물 ID) 를 부른다."""
    ctx = get_ctx()
    st: dict[str, Any] = {
        "stage": "choose",
        "text": "",
        "settings": None,
        "settings_error": "",
        "analysis": None,
        "fields": {},
        "facts": {},
        "notes": {},
        "ack": False,
        "busy": None,
        "error": "",
    }

    dlg = ui.dialog()
    with dlg, ui.card().classes("w-full max-w-xl gap-4 p-6 rounded-xl") as box:

        @ui.refreshable
        def body() -> None:
            box.classes(replace="w-full gap-4 p-6 rounded-xl " + ("max-w-3xl" if st["stage"] == "preview" else "max-w-xl"))
            {"choose": _choose, "memo": _memo, "consent": _consent, "preview": _preview}[st["stage"]]()

        # ---------- 설정 ----------
        def load_settings() -> dict[str, Any] | None:
            try:
                st["settings"] = ctx.ai_for(user).service.public_settings()
                st["settings_error"] = ""
            except Exception as e:  # noqa: BLE001
                st["settings_error"] = error_message(e)
                return None
            return st["settings"]

        def provider() -> dict[str, Any] | None:
            s = st["settings"]
            return next((p for p in s["providers"] if p["id"] == s["provider"]), None) if s else None

        def error_alert() -> None:
            if st["error"]:
                alert("destructive", message=st["error"])

        # ---------- 단계 ----------
        def go(stage: str) -> None:
            st["stage"], st["error"] = stage, ""
            body.refresh()

        def option(icon: str, title: str, desc: str, on_click: Callable[[], Any], *, primary: bool = False, marker: str) -> None:
            tone = "border-[#2256bb]/40 bg-[#2256bb]/5 hover:bg-[#2256bb]/10" if primary else "border-[#e0e3e7] hover:bg-[#ecf0f8]"
            with (
                ui.element("button")
                .props('type="button"')
                .classes(f"flex w-full items-start gap-3 rounded-lg border p-4 text-left cursor-pointer {tone}")
                .on("click", lambda _=None: on_click())
                .mark(marker)
            ):
                ui.icon(icon).classes("mt-0.5 text-xl shrink-0 " + ("text-[#2256bb]" if primary else theme.MUTED))
                with ui.column().classes("gap-0.5"):
                    ui.label(title).classes("font-medium")
                    ui.label(desc).classes("text-sm " + theme.MUTED)

        def _choose() -> None:
            with ui.column().classes("w-full gap-1.5"):
                ui.label("새 매물 만들기").classes("text-lg font-semibold leading-none")
                ui.label("매물 정보를 직접 입력하거나, 중개사가 적어 둔 메모를 AI 로 분석해 기초 데이터 초안을 만들 수 있습니다.").classes(
                    theme.MUTED + " text-sm leading-relaxed"
                )
            with ui.column().classes("w-full gap-3"):
                option(
                    "description",
                    "직접 입력 (빈 매물)",
                    "빈 매물을 만들고 편집 화면에서 항목을 직접 채웁니다.",
                    create_blank,
                    marker="new-blank",
                )
                option(
                    "auto_awesome",
                    "매물 메모로 시작 (AI)",
                    "메모를 붙여넣으면 주소·면적·금액 등을 항목별 초안으로 정리합니다. 확인한 항목만 새 매물에 들어갑니다.",
                    go_memo,
                    primary=True,
                    marker="new-memo",
                )

        def create_blank() -> None:
            try:
                rec = ctx.store.create(user.id, {})
            except Exception as e:  # noqa: BLE001
                toast(f"매물을 만들지 못했습니다: {error_message(e)}", "error")
                return
            dlg.close()
            on_created(rec.id)

        def go_memo() -> None:
            if st["settings"] is None:
                load_settings()
            go("memo")

        def _memo() -> None:
            s = st["settings"]
            prov = provider()
            ai_off = bool(s) and (not s["enabled"] or not s["keyConfigured"])
            analyzing = st["busy"] == "analyze"
            with ui.column().classes("w-full gap-1.5"):
                ui.label("매물 메모로 시작").classes("text-lg font-semibold leading-none")
                ui.label("중개사가 적어 둔 매물 메모를 붙여넣으세요.").classes(theme.MUTED + " text-sm leading-relaxed")
            with ui.column().classes("w-full gap-1.5"):
                ui.label("매물 메모").classes(theme.LABEL)
                ta = (
                    ui.textarea(value=st["text"], placeholder=PLACEHOLDER)
                    .props(f'outlined dense rows=7 maxlength={INTAKE_TEXT_MAX} aria-label="매물 메모"')
                    .classes("w-full")
                    .mark("intake-text")
                )
                ta.set_enabled(not analyzing)
                counter = ui.label(f"{len(st['text']):,} / {INTAKE_TEXT_MAX:,}자").classes(
                    "w-full text-right text-xs tabular-nums " + theme.MUTED
                )

                def text_changed(e: Any) -> None:
                    st["text"] = e.value or ""
                    counter.text = f"{len(st['text']):,} / {INTAKE_TEXT_MAX:,}자"
                    analyze_btn.set_enabled(bool(st["text"].strip()) and not ai_off and s is not None and not analyzing)

                ta.on_value_change(text_changed)
            with alert("info"):
                if prov:
                    with ui.row().classes("items-baseline gap-1 text-sm"):
                        ui.label("공급자:")
                        ui.label(prov["label"]).classes("font-bold")
                        ui.html(f"(전송처 <code>{html.escape(prov['destination'])}</code>)", sanitize=False)
                elif st["settings_error"]:
                    ui.label(f"AI 설정을 불러오지 못했습니다: {st['settings_error']}").classes("text-sm")
                else:
                    ui.label("AI 설정을 불러오는 중…").classes("text-sm")
                ui.label(
                    "메모의 주소·금액이 선택한 AI 공급자(이름·전송처 호스트 표시)로 전송됩니다. 전화번호·이메일은 자동으로 지우고 보냅니다. 사진은 보내지 않습니다. "
                    "결과는 초안이며 아래에서 항목별로 확인한 것만 새 매물에 들어갑니다."
                ).classes("text-sm")
            if ai_off:
                with alert("warning"):
                    ui.label(
                        "AI 사진·메모 분석이 꺼져 있습니다." if not s["enabled"] else "선택한 AI 공급자의 API 키가 저장되어 있지 않습니다."
                    ).classes("text-sm")
                    link("설정에서 AI 를 켜고 키를 저장하세요", "/settings")
            error_alert()
            with ui.row().classes("w-full justify-end gap-2"):
                back = button("뒤로", variant="outline", icon="arrow_back", on_click=lambda: go("choose"))
                back.set_enabled(st["busy"] is None)
                analyze_btn = button(
                    "분석 중…" if analyzing else "AI로 분석", icon="auto_awesome", on_click=start_analyze, marker="intake-analyze"
                )
                analyze_btn.set_enabled(bool(st["text"].strip()) and not ai_off and s is not None and st["busy"] is None)
                set_busy(analyze_btn, analyzing)

        async def analyze() -> None:
            st["busy"], st["error"] = "analyze", ""
            body.refresh()
            try:
                r = await ctx.ai_for(user).service.extract_listing(st["text"].strip())
                st["analysis"] = r
                st["fields"] = {f.key: f.defaultChecked for f in r.preview.fields}
                st["facts"] = {f.key: f.defaultChecked for f in r.preview.photoFacts}
                st["notes"] = {n: True for n in r.preview.notes}
                st["stage"] = "preview"
            except CaptionError as e:
                if e.code == "TEXT_CONSENT_REQUIRED":
                    load_settings()
                    st["ack"], st["stage"] = False, "consent"
                else:
                    st["error"] = error_message(e)
            except Exception as e:  # noqa: BLE001
                st["error"] = error_message(e)
            finally:
                st["busy"] = None
            body.refresh()

        async def start_analyze() -> None:
            s = st["settings"] or load_settings()
            if s and not s["textConsentAcknowledged"]:
                st["ack"], st["stage"] = False, "consent"
                body.refresh()
                return
            await analyze()

        def _consent() -> None:
            prov = provider()
            busy = st["busy"] is not None
            with ui.column().classes("w-full gap-1.5"):
                ui.label(f"메모를 외부 AI 공급자({prov['label'] if prov else '선택한 공급자'})로 전송합니다").classes(
                    "text-lg font-semibold leading-snug"
                )
                ui.label("처음 한 번 확인이 필요합니다. 공급자를 바꾸면 다시 확인합니다.").classes(theme.MUTED + " text-sm leading-relaxed")
            with ui.element("ul").classes("list-disc space-y-1.5 pl-5 text-sm leading-relaxed"):
                with ui.element("li"):
                    ui.html(f"전송처: <code>{html.escape(prov['destination']) if prov else '-'}</code>", sanitize=False)
                with ui.element("li"):
                    ui.label("전송 내용: 입력한 메모(주소·금액 포함). 전화번호·이메일은 지우고 보내며 사진은 보내지 않습니다.")
                if prov and prov.get("dataNotice"):
                    with ui.element("li"):
                        ui.html(f"<strong>데이터 취급:</strong> {html.escape(prov['dataNotice'])}", sanitize=False)
            ack = (
                ui.checkbox("메모(주소·금액 포함)를 이 공급자에 보내는 것에 동의합니다", value=st["ack"])
                .props("dense")
                .classes("text-sm")
                .mark("intake-consent-check")
            )
            ack.set_enabled(not busy)
            error_alert()
            with ui.row().classes("w-full justify-end gap-2"):
                cancel = button("취소", variant="outline", on_click=lambda: go("memo"))
                cancel.set_enabled(not busy)
                ok = button("동의하고 분석", on_click=consent_and_analyze, marker="intake-consent-ok")
                ok.set_enabled(st["ack"] and not busy and st["settings"] is not None)
                set_busy(ok, st["busy"] == "analyze")

            def ack_changed(e: Any) -> None:
                st["ack"] = bool(e.value)
                ok.set_enabled(st["ack"] and not busy and st["settings"] is not None)

            ack.on_value_change(ack_changed)

        async def consent_and_analyze() -> None:
            s = st["settings"]
            if not s:
                return
            st["busy"], st["error"] = "analyze", ""
            body.refresh()
            try:
                st["settings"] = ctx.ai_for(user).service.acknowledge_consent(s["provider"], "text")
            except Exception as e:  # noqa: BLE001
                st["error"] = error_message(e)
                st["busy"] = None
                body.refresh()
                return
            st["busy"], st["stage"] = None, "memo"
            await analyze()

        def _preview() -> None:
            a = st["analysis"]
            pv = a.preview
            busy = st["busy"] is not None
            with ui.column().classes("w-full gap-1.5"):
                ui.label("AI 분석 결과 확인").classes("text-lg font-semibold leading-none")
                ui.label(
                    f"초안입니다. 체크한 항목만 새 매물에 들어가며, 값은 새 매물 편집 화면에서 고칠 수 있습니다. ({a.provider} · {a.model})"
                ).classes(theme.MUTED + " text-sm leading-relaxed")
            with ui.column().classes("w-full gap-4"):
                for w in pv.warnings:
                    alert("warning", message=w)
                if pv.contactsRedacted:
                    ui.label("연락처(전화번호·이메일)를 지우고 보냈습니다.").classes("text-xs " + theme.MUTED)
                ui.label("새 매물에 넣을 항목").classes("font-semibold")
                if pv.fields:
                    with ui.column().classes("w-full gap-0 rounded-lg border border-[#e0e3e7]"):
                        for f in pv.fields:
                            on = bool(st["fields"].get(f.key))
                            label, tone = BASIS[f.basis]
                            with (
                                ui.row()
                                .classes("w-full flex-nowrap items-start gap-3 border-b border-[#e0e3e7] px-3 py-3 last:border-b-0")
                                .classes("" if on else "opacity-60") as rowel
                            ):
                                cb = ui.checkbox(value=on).props(f'dense aria-label="{f.label} 포함"').mark(f"intake-field-{f.path}")

                                def toggled(e: Any, key: str = f.key, el: Any = rowel) -> None:
                                    st["fields"][key] = bool(e.value)
                                    el.classes(remove="opacity-60") if e.value else el.classes(add="opacity-60")

                                cb.on_value_change(toggled)
                                ui.label(f.label).classes("w-28 shrink-0 text-sm font-medium")
                                with ui.column().classes("min-w-0 flex-1 gap-1"):
                                    ui.label(f.display).classes("text-sm")
                                    if f.evidence:
                                        ui.label(f"메모: “{f.evidence}”").classes("text-xs " + theme.MUTED)
                                    if f.review:
                                        ui.label(f.review).classes("text-xs text-[#7a4f00]")
                                badge(label, tone).classes("hidden sm:inline-flex")
                else:
                    ui.label("메모에서 새 매물에 넣을 수 있는 항목을 찾지 못했습니다.").classes("text-sm " + theme.MUTED)
                if pv.photoFacts:
                    ui.label("사진 설명에 참고할 메모 정보").classes("font-semibold")
                    ui.label("체크한 정보는 사진의 AI 자막 초안을 만들 때 참고합니다.").classes("text-xs " + theme.MUTED)
                    with ui.column().classes("w-full gap-2 rounded-lg border border-[#e0e3e7] p-3"):
                        for f in pv.photoFacts:
                            with ui.row().classes("flex-nowrap items-start gap-2"):
                                ui.checkbox(
                                    value=bool(st["facts"].get(f.key)),
                                    on_change=lambda e, k=f.key: st["facts"].__setitem__(k, bool(e.value)),
                                ).props("dense")
                                with ui.column().classes("min-w-0 gap-0.5"):
                                    with ui.row().classes("items-center gap-1.5 text-sm"):
                                        ui.label(f.space).classes("font-medium")
                                        ui.label(f": {f.text}")
                                        if f.source == "derived":
                                            badge("자동 집계", "info")
                                    if f.evidence:
                                        ui.label(f"메모: “{f.evidence}”").classes("text-xs " + theme.MUTED)
                if pv.notes:
                    ui.label("항목에 넣지 못한 메모").classes("font-semibold")
                    ui.label("체크하면 새 매물의 ‘매물 메모’(내부 참고용)로 저장됩니다. 영상·설명란에는 쓰이지 않습니다.").classes(
                        "text-xs " + theme.MUTED
                    )
                    with ui.column().classes("w-full gap-2 rounded-lg border border-[#e0e3e7] p-3"):
                        for n in pv.notes:
                            ui.checkbox(
                                n, value=bool(st["notes"].get(n)), on_change=lambda e, k=n: st["notes"].__setitem__(k, bool(e.value))
                            ).props("dense").classes("text-sm")
            error_alert()
            with ui.row().classes("w-full justify-end gap-2"):
                c1 = button("취소", variant="outline", on_click=dlg.close)
                c2 = button("다시 쓰기", variant="outline", on_click=go_memo)
                ok = button("선택한 항목으로 새 매물 만들기", on_click=create_from_intake, marker="intake-create")
                for b in (c1, c2, ok):
                    b.set_enabled(not busy)
                set_busy(ok, st["busy"] == "create")

        async def create_from_intake() -> None:
            a = st["analysis"]
            if a is None:
                return
            pv = a.preview
            st["busy"], st["error"] = "create", ""
            body.refresh()
            try:
                rec = ctx.store.create(
                    user.id,
                    {
                        "intake": {
                            "fields": [{"path": f.path, "value": f.value} for f in pv.fields if st["fields"].get(f.key)],
                            "photoFacts": [{"space": f.space, "text": f.text} for f in pv.photoFacts if st["facts"].get(f.key)],
                            "notes": [n for n in pv.notes if st["notes"].get(n)],
                            "meta": {"provider": a.provider, "model": a.model, "analyzedAt": a.analyzedAt},
                        }
                    },
                )
            except Exception as e:  # noqa: BLE001
                st["error"] = error_message(e)
                st["busy"] = None
                body.refresh()
                return
            st["busy"] = None
            ui.notify(
                "AI 초안으로 만들었습니다. 층·중개사무소·사진은 직접 입력·확인하세요 (중개의뢰 확인·거래 가능 상태는 오늘 날짜로 자동 기록됨).",
                type="positive",
                position="bottom-right",
                timeout=10000,
            )
            dlg.close()
            on_created(rec.id)

        body()

    def open_dialog() -> None:
        st.update(stage="choose", analysis=None, error="", ack=False, busy=None)
        body.refresh()
        dlg.open()

    return open_dialog
