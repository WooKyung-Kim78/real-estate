"""설정 화면 (SettingsPage.tsx): AI 사진 설명 · API 키 · 외부 전송 확인 상태 · OpenAI 호환 API(관리자) · YouTube 채널 연결 · 계정(비밀번호 변경).

서버 라우트(app.py)와 같은 규칙을 서비스 계층(ctx.ai_for / ctx.vault / ctx.youtube)에 직접 적용한다.
"""

# ruff: noqa: SIM117 - NiceGUI 는 with 중첩으로 요소 트리를 만든다

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui
from starlette.requests import Request

from realestate.lib.ai.types import ERROR_MESSAGE
from realestate.lib.app_types import SessionUser
from realestate.server.ai.http import url_host
from realestate.server.ai.openai_compat import validate_compat_input
from realestate.server.vault import validate_api_key_input
from realestate.ui import theme
from realestate.ui.components import (
    alert,
    badge,
    button,
    card,
    card_content,
    card_header,
    change_password_form,
    confirm,
    field,
    format_date_time,
    hint,
    set_busy,
    skeleton,
    text_input,
)
from realestate.ui.layout import ROLE_LABEL, page_frame
from realestate.ui.session import error_message, get_ctx, require_user, revalidate, toast
from realestate.ui.update_ui import update_card

NETWORK_LABEL = {"direct": "직접 연결", "proxy": "고정 프록시 (AI_PROXY_URL)", "pac": "PAC 프록시 (AI_PAC_URL)"}
NETWORK_EXTRA = (
    " 사내망이면 서버 운영자가 AI_PAC_URL(PAC 주소) 또는 AI_PROXY_URL 을 설정하고, "
    "사내 인증서 오류(SELF_SIGNED_CERT_IN_CHAIN 등)이면 사내 루트 인증서가 Windows 인증서 저장소에 있는지 확인하거나 AI_CA_BUNDLE 에 인증서 파일(.pem)을 지정해야 합니다."
)
Settings = dict[str, Any]


def error_help(code: str | None) -> str:
    """연결 테스트 오류 코드별 안내"""
    if not code:
        return ""
    base = ERROR_MESSAGE.get(code)
    if code == "NETWORK":
        return f"{base or '네트워크 오류입니다.'}{NETWORK_EXTRA}"
    if code == "PAC_UNSUPPORTED":
        return "PAC 가 SOCKS 프록시만 반환해 사용할 수 없습니다. 서버 운영자에게 고정 프록시(AI_PROXY_URL) 설정을 요청하세요."
    return base or ""


def _separator() -> None:
    ui.separator().classes("w-full")


class _AiActions:
    """로그인한 사용자 기준의 AI 설정 변경 (app.py 의 /api/settings/ai* 라우트와 같은 규칙)"""

    def __init__(self, user: SessionUser) -> None:
        self.user = user

    def _fresh(self) -> SessionUser:
        u = revalidate(self.user)
        if u is None:
            raise PermissionError("로그인이 필요합니다")
        return u

    def public(self) -> Settings:
        return get_ctx().public_ai(self._fresh())

    def put_settings(self, **patch: Any) -> Settings:
        u = self._fresh()
        ctx = get_ctx()
        ctx.ai_for(u).service.update_settings(**patch)
        return ctx.public_ai(u)

    def set_key(self, provider: str, key: str) -> Settings:
        u = self._fresh()
        ctx = get_ctx()
        ai = ctx.ai_for(u)
        if ai.registry.get(provider) is None and not (ai.is_admin and provider == "openai-compatible"):
            raise ValueError("선택할 수 없는 공급자입니다")
        v = validate_api_key_input(key)
        if not v.ok:
            raise ValueError(v.message)
        ctx.vault.set(u.id, provider, v.key)
        self._reset_connection(ai, provider)
        ctx.log(f"[ai] 키 저장 user={u.id} provider={provider}")
        return ctx.public_ai(u)

    def delete_key(self, provider: str) -> Settings:
        u = self._fresh()
        ctx = get_ctx()
        ai = ctx.ai_for(u)
        if ai.registry.get(provider) is None and not (ai.is_admin and provider == "openai-compatible"):
            raise ValueError("선택할 수 없는 공급자입니다")
        ctx.vault.delete(u.id, provider)
        self._reset_connection(ai, provider)
        ctx.log(f"[ai] 키 삭제 user={u.id} provider={provider}")
        return ctx.public_ai(u)

    @staticmethod
    def _reset_connection(ai: Any, provider: str) -> None:
        from dataclasses import replace

        cur = ai.store.load()
        if cur.provider == provider:  # 키가 바뀌면 그 공급자의 연결 테스트 결과는 더 이상 유효하지 않다
            ai.store.save(replace(cur, connection={"status": "untested"}))

    def put_compat(self, base_url: str, label: str, json_mode: str) -> Settings:
        from dataclasses import replace

        u = self._fresh()
        ctx = get_ctx()
        ai = ctx.ai_for(u)
        if not ai.is_admin:
            raise PermissionError("OpenAI 호환 API 는 관리자만 설정할 수 있습니다")
        v = validate_compat_input({"baseUrl": base_url, "label": label, "jsonMode": json_mode}, allow_loopback_http=not ctx.production)
        if not v.ok or v.config is None:
            raise ValueError(v.message or "")
        ai.store.save_compat(v.config)
        after = ctx.ai_for(u)
        cur = after.store.load()
        if cur.provider == "openai-compatible":
            after.store.save(replace(cur, connection={"status": "untested"}))
        ctx.log(f"[ai] 호환 API 설정 user={u.id} host={url_host(v.config.baseUrl)}")
        return ctx.public_ai(u)

    async def test_connection(self) -> None:
        await get_ctx().ai_for(self._fresh()).service.test_connection()


def _api_key_editor(provider: dict[str, Any], apply: Callable[[Settings], None], actions: _AiActions, prefix: str) -> None:
    """API 키 저장/삭제. 키 원문은 입력칸에만 잠시 있고, 저장하면 비운다. 브라우저 저장소에는 두지 않는다."""
    busy = False
    label = provider["label"]

    def show(msg: str) -> None:
        error_box.set_visibility(bool(msg))
        error_label.set_text(msg)

    def sync_buttons() -> None:
        save_btn.set_enabled(bool((key_input.value or "").strip()) and not busy)
        delete_btn.set_enabled(bool(provider["keyConfigured"]) and not busy)

    async def run(fn: Callable[[], Settings], ok_message: str) -> None:
        nonlocal busy
        busy = True
        sync_buttons()
        show("")
        try:
            result = fn()
        except Exception as e:  # noqa: BLE001
            busy = False
            show(error_message(e))
            sync_buttons()
            return
        busy = False
        key_input.set_value("")
        toast(ok_message, "success")
        apply(result)

    async def save() -> None:
        value = (key_input.value or "").strip()
        if not value or busy:
            return
        await run(lambda: actions.set_key(provider["id"], value), f"{label} API 키를 저장했습니다")

    async def remove() -> None:
        if busy:
            return
        ok = await confirm(
            "삭제하면 이 공급자의 AI 사진 설명을 쓸 수 없고, 다시 사용하려면 키를 새로 입력해야 합니다.",
            title=f"{label} API 키를 삭제할까요?",
            confirm_label="키 삭제",
            danger=True,
        )
        if ok:
            await run(lambda: actions.delete_key(provider["id"]), f"{label} API 키를 삭제했습니다")

    with ui.column().classes("w-full gap-3"):
        with ui.row().classes("items-center gap-2"):
            ui.label(f"API 키 ({label})").classes("text-sm font-semibold")
            badge("설정됨" if provider["keyConfigured"] else "미설정", "success" if provider["keyConfigured"] else "muted")
        with ui.row().classes("w-full items-start gap-2 sm:flex-nowrap"):
            key_input = text_input(
                password=True,
                placeholder="새 키를 입력하면 교체됩니다" if provider["keyConfigured"] else "API 키를 붙여넣으세요",
                marker=f"{prefix}-key",
                classes="min-w-0 flex-1",
                autocomplete="off",
                on_enter=save,
            )
            key_input.props(f'aria-label="{label} API 키"').on_value_change(lambda _: sync_buttons())
            save_btn = button("키 저장", icon="vpn_key", on_click=save, marker=f"{prefix}-key-save")
            delete_btn = button("키 삭제", icon="delete_outline", variant="outline", on_click=remove, marker=f"{prefix}-key-delete")
        hint(
            "키는 서버에 암호화해 보관하며, 저장한 뒤에는 화면 어디에도 다시 표시되지 않습니다. 이 브라우저(localStorage 등)에는 저장하지 않습니다."
        ).classes("leading-relaxed")
        with ui.column().classes("w-full") as error_box:
            with alert("destructive"):
                error_label = ui.label()
        error_box.set_visibility(False)
        sync_buttons()


def _compat_card(s: Settings, apply: Callable[[Settings], None], actions: _AiActions) -> None:
    compat = s.get("compat") or {}
    provider = next((p for p in s["providers"] if p["adminOnly"]), None)
    busy = False

    def show(msg: str) -> None:
        error_box.set_visibility(bool(msg))
        error_label.set_text(msg)

    async def save() -> None:
        nonlocal busy
        if busy:
            return
        base = (base_url.value or "").strip()
        if not base:
            return show("베이스 URL 을 입력하세요")
        busy = True
        set_busy(save_btn, True)
        show("")
        try:
            result = actions.put_compat(base, (label.value or "").strip(), json_mode.value)
        except Exception as e:  # noqa: BLE001
            busy = False
            set_busy(save_btn, False)
            return show(error_message(e))
        busy = False
        set_busy(save_btn, False)
        toast("OpenAI 호환 API 설정을 저장했습니다", "success")
        apply(result)

    with card().mark("compat-card"):
        title_row = card_header(
            "OpenAI 호환 API",
            "OpenAI Chat Completions 형식(POST {베이스 URL}/chat/completions)을 쓰는 사내·사설 게이트웨이를 추가 공급자로 등록합니다. "
            "조직의 AI 플랫폼으로 개인 사업(부동산 중개) 자료와 매물 사진을 보내는 것이 허용되는지 먼저 확인하세요.",
        )
        with title_row:
            badge("관리자 전용", "info")
        with card_content().classes("gap-6"):
            with ui.column().classes("w-full gap-4"):
                with field("베이스 URL"):
                    base_url = text_input(
                        compat.get("baseUrl", ""), placeholder="https://gateway.example.com/api/v2", marker="compat-base", on_enter=save
                    )
                    hint("https 주소만 사용할 수 있습니다. 사진은 이 주소로 전송됩니다.")
                with field("표시 이름"):
                    label = text_input(compat.get("label", ""), placeholder="사내 게이트웨이", marker="compat-label", on_enter=save)
                with field("JSON 모드"):
                    json_mode = (
                        ui.select(
                            {"json_schema": "json_schema (구조화 출력 사용)", "prompt": "prompt (프롬프트로 JSON 요청)"},
                            value=compat.get("jsonMode", "json_schema"),
                        )
                        .props("outlined dense")
                        .classes("w-full sm:w-80")
                    )
                    hint("게이트웨이가 response_format 을 거부하면 prompt 를 선택하세요.")
                with ui.column().classes("w-full") as error_box:
                    with alert("destructive"):
                        error_label = ui.label()
                error_box.set_visibility(False)
                save_btn = button("호환 API 설정 저장", on_click=save, marker="compat-save")
            _separator()
            if provider:
                _api_key_editor(provider, apply, actions, "compat")
            else:
                ui.label("호환 API 설정을 저장하면 이곳에서 호환 API 키를 입력할 수 있습니다.").classes("text-sm " + theme.MUTED)


def _ai_card(s: Settings, apply: Callable[[Settings], None], reload: Callable[[], Awaitable[None]], actions: _AiActions) -> None:
    cur = next((p for p in s["providers"] if p["id"] == s["provider"]), None)
    c = s["connection"]
    busy = False
    testing = False

    def show(msg: str) -> None:
        error_box.set_visibility(bool(msg))
        error_label.set_text(msg)

    async def run(patch: dict[str, Any]) -> None:
        nonlocal busy
        busy = True
        show("")
        try:
            result = actions.put_settings(**patch)
        except Exception as e:  # noqa: BLE001
            busy = False
            show(error_message(e))
            return
        busy = False
        apply(result)

    async def on_enabled(e: Any) -> None:
        if e.value != s["enabled"]:
            await run({"enabled": bool(e.value)})

    async def on_provider(e: Any) -> None:
        if e.value != s["provider"]:
            await run({"provider": e.value})

    async def change_model() -> None:
        value = (model.value or "").strip()
        if value and value != s["model"]:
            await run({"model": value})

    async def test() -> None:
        nonlocal testing
        testing = True
        test_btn.props(add="loading")
        show("")
        try:
            await actions.test_connection()
        except Exception as e:  # noqa: BLE001
            show(error_message(e))
        finally:
            testing = False
            await reload()

    other_keyed = [] if s["keyConfigured"] else [p for p in s["providers"] if p["id"] != s["provider"] and p["keyConfigured"]]

    with card().mark("ai-card"):
        card_header(
            "AI 사진 설명",
            "사진별 영상 자막 초안을 AI가 작성합니다. 기본값은 꺼짐이며, 켜더라도 개인정보 검토를 마치고 외부 전송을 허용한 사진만 처리한 사본으로 전송됩니다. "
            "미리보기와 MP4 렌더 과정에서는 AI 를 호출하지 않습니다.",
        )
        with card_content().classes("gap-6"):
            with ui.column().classes("w-full") as error_box:
                with alert("destructive"):
                    error_label = ui.label()
            error_box.set_visibility(False)

            with ui.row().classes("items-center gap-3"):
                ui.switch(value=s["enabled"], on_change=on_enabled).props('aria-label="AI 사진 설명 사용"').mark("ai-enabled")
                ui.label("AI 사진 설명 사용").classes(theme.LABEL)
                badge("켜짐" if s["enabled"] else "꺼짐", "success" if s["enabled"] else "muted")

            with ui.element("div").classes("grid w-full gap-4 sm:grid-cols-2"):
                with field("AI 공급자"):
                    ui.select(
                        {p["id"]: p["label"] + (" (관리자 전용)" if p["adminOnly"] else "") for p in s["providers"]},
                        value=s["provider"],
                        on_change=on_provider,
                    ).props("outlined dense").classes("w-full").mark("ai-provider")
                    hint("공급자를 바꾸면 모델과 연결 테스트·외부 전송 확인 상태도 다시 확인합니다.")
                with field("모델 ID"):
                    with ui.row().classes("w-full flex-nowrap gap-2"):
                        model = text_input(
                            s["model"],
                            placeholder=cur["defaultModel"] if cur else None,
                            marker="ai-model",
                            classes="min-w-0 flex-1",
                            on_enter=change_model,
                        )
                        button("모델 변경", variant="outline", on_click=change_model, marker="ai-model-save")
                    hint("모델을 바꾸면 기존 연결 테스트 상태가 초기화됩니다." + (f" 기본 모델: {cur['defaultModel']}" if cur else ""))

            if cur:
                with alert("warning", f"데이터 취급 안내 — {cur['label']}", icon="error_outline"):
                    with ui.row().classes("items-center gap-1"):
                        ui.label("사진 전송처:")
                        ui.label(cur["destination"]).classes("font-mono rounded bg-[#eff2f5] px-1 py-0.5 text-xs")
                    ui.label(cur["dataNotice"]).classes("leading-relaxed")

            _separator()
            if cur:
                _api_key_editor(cur, apply, actions, "ai")
            else:
                ui.label("선택할 수 있는 AI 공급자가 없습니다.").classes("text-sm " + theme.MUTED)
            if other_keyed:
                ui.label(
                    f"다른 공급자({', '.join(p['label'] for p in other_keyed)})의 키는 저장되어 있습니다. 위의 ‘AI 공급자’ 목록에서 선택하세요."
                ).classes("text-sm text-[#b07100]")

            _separator()
            with ui.column().classes("w-full gap-3"):
                ui.label("연결 테스트").classes("text-sm font-semibold")
                hint("매물 사진이 아닌 개인정보 없는 테스트 이미지 1장(도형)으로 인증, 이미지 입력, 구조화된 응답까지 확인합니다.")
                with ui.row().classes("items-center gap-3"):
                    test_btn = button("연결 테스트", variant="outline", on_click=test, marker="ai-test")
                    test_btn.set_enabled(bool(s["enabled"] and s["keyConfigured"]))
                    if not s["enabled"]:
                        hint("AI 사용을 켜야 테스트할 수 있습니다.")
                    if s["enabled"] and not s["keyConfigured"]:
                        ui.label(f"선택한 공급자({cur['label'] if cur else ''})의 API 키를 먼저 저장하세요.").classes(
                            "text-xs text-[#b07100]"
                        )
                if c["status"] == "untested":
                    ui.label("연결 테스트 전입니다.").classes("text-sm " + theme.MUTED)
                if c["status"] == "ok":
                    detail = " · ".join(
                        x for x in (c.get("provider"), c.get("model"), format_date_time(c["testedAt"]) if c.get("testedAt") else "") if x
                    )
                    alert("success", "연결 성공", detail)
                if c["status"] == "failed":
                    with alert("destructive", f"연결 실패{' [' + c['errorCode'] + ']' if c.get('errorCode') else ''}"):
                        if c.get("message"):
                            ui.label(c["message"]).classes("leading-relaxed")
                        if error_help(c.get("errorCode")):
                            ui.label(error_help(c.get("errorCode"))).classes("leading-relaxed")

            _separator()
            with ui.element("div").classes("grid w-full gap-4 text-sm sm:grid-cols-2"):
                with ui.element("div"):
                    ui.label("외부 전송 확인").classes("font-medium")
                    with ui.column().classes("mt-1 gap-0 " + theme.MUTED):
                        ui.label(f"사진 전송 확인: {'확인함' if s['consentAcknowledged'] else '아직 — 처음 생성할 때 안내가 표시됩니다'}")
                        ui.label(
                            f"매물 메모 전송 확인: {'확인함' if s['textConsentAcknowledged'] else '아직 — 처음 메모를 분석할 때 안내가 표시됩니다'}"
                        )
                        ui.label("공급자를 바꾸면 다시 확인합니다.")
                with ui.element("div"):
                    ui.label("서버 네트워크 경로").classes("font-medium")
                    ui.label(NETWORK_LABEL.get(s["network"], s["network"])).classes("mt-1 " + theme.MUTED)


def _youtube_card(user: SessionUser) -> None:
    ctx = get_ctx()
    state: dict[str, Any] = {"s": None, "load_error": "", "busy": None}

    def load() -> None:
        try:
            state["s"] = ctx.youtube.status(user.id)
            state["load_error"] = ""
        except Exception as e:  # noqa: BLE001
            state["load_error"] = error_message(e)

    async def connect() -> None:
        if revalidate(user) is None:
            return
        state["busy"] = "connect"
        body.refresh()
        try:
            url = ctx.youtube.begin_connect(user.id)["url"]
        except Exception as e:  # noqa: BLE001
            state.update(busy=None, error=error_message(e))
            body.refresh()
            return
        ui.navigate.to(url)

    async def disconnect() -> None:
        if revalidate(user) is None:
            return
        s = state["s"]
        title = s.get("channel", {}).get("title") if s else None
        ok = await confirm(
            f"{f'‘{title}’ 채널' if title else '채널'} 연결을 해제하면 이 앱에서 업로드·비공개 전환·삭제를 할 수 없습니다. 이미 올린 영상은 그대로 남으며, 다시 연결할 수 있습니다.",
            title="YouTube 채널 연결을 해제할까요?",
            confirm_label="연결 해제",
            danger=True,
        )
        if not ok:
            return
        state["busy"] = "disconnect"
        state["error"] = ""
        try:
            await ctx.youtube.disconnect(user.id)
        except Exception as e:  # noqa: BLE001
            state["error"] = error_message(e)
        else:
            toast("YouTube 채널 연결을 해제했습니다", "success")
        state["busy"] = None
        load()
        header_badge.refresh()
        body.refresh()

    async def copy_uri(uri: str) -> None:
        ui.clipboard.write(uri)
        toast("리디렉션 URI를 복사했습니다", "success")

    load()
    with card().mark("youtube-card"):
        title_row = card_header(
            "YouTube 채널 연결", "승인된 게시용 영상을 내 YouTube 채널에 비공개로 업로드하려면 채널을 연결하세요.", icon="smart_display"
        )

        @ui.refreshable
        def header_badge() -> None:
            s = state["s"]
            if s:
                badge("연결됨" if s["connected"] else "미연결", "success" if s["connected"] else "muted")

        with title_row:
            header_badge()

        @ui.refreshable
        def body() -> None:
            s = state["s"]
            busy = state["busy"]
            with card_content():
                if state["load_error"]:
                    with alert("destructive", "YouTube 연결 상태를 불러오지 못했습니다"):
                        ui.label(state["load_error"])

                        def retry() -> None:
                            load()
                            body.refresh()

                        button("다시 시도", variant="outline", small=True, on_click=retry)
                if s and not s["configured"]:
                    with alert("warning", "서버에 Google OAuth 설정이 없습니다"):
                        ui.label(
                            "관리자가 서버에 Google OAuth 클라이언트(GOOGLE_CLIENT_ID/SECRET)를 설정해야 합니다. Google Cloud 콘솔의 승인된 리디렉션 URI에는 아래 주소를 등록합니다."
                        ).classes("leading-relaxed")
                        with ui.row().classes("w-full flex-nowrap gap-1.5"):
                            ui.input(value=s["redirectUri"]).props('outlined dense readonly aria-label="리디렉션 URI"').classes(
                                "min-w-0 flex-1 font-mono text-xs"
                            ).mark("yt-redirect-uri")
                            button(
                                "복사",
                                icon="content_copy",
                                variant="outline",
                                on_click=lambda: copy_uri(s["redirectUri"]),
                                marker="yt-copy",
                            )
                if s and s["configured"] and s["connected"]:
                    with ui.row().classes("w-full items-center justify-between gap-3 rounded-lg border p-4"):
                        with ui.column().classes("gap-0 text-sm"):
                            ui.label("연결된 채널").classes("text-xs " + theme.MUTED)
                            ui.label((s.get("channel") or {}).get("title") or "(채널명 없음)").classes("font-medium")
                            ui.label("연결일").classes("mt-2 text-xs " + theme.MUTED)
                            ui.label(format_date_time(s.get("connectedAt")))
                        b = button("연결 해제", icon="link_off", variant="outline", on_click=disconnect, marker="yt-disconnect")
                        b.set_enabled(busy is None)
                if s and s["configured"] and not s["connected"]:
                    b = button("내 YouTube 채널 연결", icon="smart_display", on_click=connect, marker="yt-connect")
                    b.set_enabled(busy is None)
                    if busy == "connect":
                        set_busy(b, True)
                if state.get("error"):
                    with alert("destructive"):
                        ui.label(state["error"])
                if s:
                    with ui.element("ul").classes("list-disc space-y-1 pl-5 text-sm leading-relaxed " + theme.MUTED):
                        for t in (
                            s.get("scopeNote"),
                            "업로드는 항상 비공개로 올라가며, 공개 전환은 YouTube Studio에서 직접 합니다.",
                            "토큰은 서버에 암호화되어 저장되고 화면에는 표시되지 않습니다.",
                        ):
                            if t:
                                with ui.element("li"):
                                    ui.label(t)

        body()


@ui.page("/settings")
def settings_page(request: Request, youtube: str | None = None, reason: str | None = None) -> None:
    user = require_user(request)
    if user is None:
        return
    actions = _AiActions(user)
    state: dict[str, Any] = {"s": None, "error": ""}

    def load() -> None:
        try:
            state["s"] = actions.public()
            state["error"] = ""
        except Exception as e:  # noqa: BLE001
            state["error"] = error_message(e)

    async def reload() -> None:
        load()
        ai_section.refresh()

    def apply(s: Settings) -> None:
        state["s"], state["error"] = s, ""
        ai_section.refresh()

    with page_frame("설정", user):
        # Google 인증을 마치고 돌아오면 /settings?youtube=connected|error&reason=... 로 온다. 결과를 알리고 주소를 정리한다.
        if youtube:
            if youtube == "connected":
                toast("YouTube 채널을 연결했습니다", "success")
            else:
                toast(f"YouTube 채널을 연결하지 못했습니다{f': {reason}' if reason else ''}", "error")
            ui.run_javascript("history.replaceState(null, '', '/settings')")

        with ui.column().classes("mx-auto w-full max-w-3xl gap-5"):
            with ui.column().classes("gap-0"):
                ui.label("설정").classes(theme.H1)
                ui.label("AI 사진 설명과 내 계정을 관리합니다. 설정과 API 키는 로그인한 사용자별로 따로 저장됩니다.").classes(
                    "text-sm " + theme.MUTED
                )

            @ui.refreshable
            def ai_section() -> None:
                s = state["s"]
                if state["error"]:
                    with alert("destructive", "설정을 불러오지 못했습니다"):
                        ui.label(state["error"])
                        button("다시 시도", variant="outline", small=True, on_click=reload)
                if s is None and not state["error"]:
                    with ui.column().classes("w-full gap-4"):
                        skeleton("h-72 w-full")
                        skeleton("h-40 w-full")
                if s is not None:
                    _ai_card(s, apply, reload, actions)
                    if "compat" in s:
                        _compat_card(s, apply, actions)

            load()
            ai_section()
            _youtube_card(user)

            with card().mark("account-card"):
                card_header("계정", f"{user.displayName} (@{user.username}) · {ROLE_LABEL[user.role]}")
                with card_content(""):
                    ui.label("비밀번호 변경").classes("text-sm font-semibold")
                    with ui.column().classes("w-full max-w-sm"):
                        change_password_form(lambda _u: None)

            update_card(user)


__all__ = ["error_help", "settings_page"]
