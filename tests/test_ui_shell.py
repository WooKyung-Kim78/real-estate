"""NiceGUI 화면 껍데기 시험: 로그인 없이 바로 열리는 화면·설정·업데이트 안내 (사용자 시뮬레이션)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
from nicegui import ui
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation

from realestate.lib.app_types import LOCAL_USER
from tests import _ui_env
from tests._ui_env import MAIN_FILE


@pytest.fixture
async def env() -> AsyncIterator[_ui_env.UiEnv]:
    e = _ui_env.start()
    yield e
    _ui_env.stop()


@pytest.fixture
async def user(env: _ui_env.UiEnv) -> AsyncIterator[User]:
    async with user_simulation(main_file=MAIN_FILE) as u:
        yield u


async def settle() -> None:
    """백그라운드 작업(to_thread·화면 이동)이 끝나도록 이벤트 루프를 몇 번 돌린다"""
    for _ in range(10):
        await asyncio.sleep(0.05)


async def test_root_redirects_straight_to_listings_without_login(user: User) -> None:
    r = await user.http_client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/listings"
    await user.open("/")
    await user.should_see("내 매물")
    assert not user.http_client.cookies  # 세션 쿠키가 없다


async def test_login_and_user_admin_pages_do_not_exist(user: User) -> None:
    for path in ("/login", "/admin/users", "/auth/finish", "/auth/clear"):
        r = await user.http_client.get(path, follow_redirects=False)
        assert r.status_code == 404, path


async def test_shell_has_no_user_menu_logout_or_admin_navigation(user: User) -> None:
    await user.open("/listings")
    for text in ("내 매물", "새 매물", "설정", "개업공인중개사 검토용"):
        await user.should_see(text)
    for text in ("로그아웃", "비밀번호 변경", "사용자", "관리자"):
        await user.should_not_see(text)
    await user.should_not_see(marker="user-menu")
    assert not user.http_client.cookies


async def test_settings_page_has_all_cards_and_no_account_or_admin_only_parts(user: User) -> None:
    await user.open("/settings")
    for text in ("AI 사진 설명", "AI 공급자", "연결 테스트", "OpenAI 호환 API", "YouTube 채널 연결", "프로그램 정보 / 업데이트"):
        await user.should_see(text)
    await user.should_see(marker="compat-card")
    for text in ("비밀번호", "관리자 전용", "로그인"):
        await user.should_not_see(text)
    await user.should_not_see(marker="account-card")
    user.find(marker="compat-save").click()
    await settle()
    await user.should_see("베이스 URL 을 입력하세요")


async def test_settings_ai_key_and_switch(user: User, env: _ui_env.UiEnv) -> None:
    await user.open("/settings")
    await user.should_see("연결 테스트 전입니다.")
    sw = next(iter(user.find(marker="ai-enabled").elements))
    sw.set_value(True)
    await settle()
    assert env.ctx.public_ai(LOCAL_USER)["enabled"] is True
    await user.should_see("켜짐")
    user.find(marker="ai-key").type("sk-test-key-0123456789abcdef")
    user.find(marker="ai-key-save").click()
    await settle()
    assert env.ctx.vault.providers(LOCAL_USER.id) == ["openai"]
    assert user.notify.contains("API 키를 저장했습니다")
    await user.should_see("설정됨")
    await user.should_not_see("sk-test-key-0123456789abcdef")


async def test_settings_compat_gateway_can_be_saved_and_selected(user: User, env: _ui_env.UiEnv) -> None:
    await user.open("/settings")
    user.find(marker="compat-base").type("https://gateway.example.com/api/v2")
    user.find(marker="compat-label").type("사내 게이트웨이")
    user.find(marker="compat-save").click()
    await settle()
    assert user.notify.contains("OpenAI 호환 API 설정을 저장했습니다")
    saved = env.ctx.public_ai(LOCAL_USER)["compat"]
    assert isinstance(saved, dict) and saved["baseUrl"] == "https://gateway.example.com/api/v2"
    await user.should_see(marker="compat-key")  # 저장하면 호환 API 의 키 입력란이 나타난다


async def test_youtube_return_toast_and_unconfigured_card(user: User) -> None:
    await user.open("/settings?youtube=error&reason=취소됨")
    assert user.notify.contains("YouTube 채널을 연결하지 못했습니다: 취소됨")
    await user.should_see("Google OAuth 설정이 없습니다")
    await user.should_see("미연결")
    await user.open("/settings?youtube=connected")
    assert user.notify.contains("YouTube 채널을 연결했습니다")


def test_issue_and_date_helpers() -> None:
    from realestate.lib.validate import Issue
    from realestate.ui.components import format_date, format_date_time, tab_of_issue

    assert tab_of_issue(Issue(code="X", message="m", field="photos.p1.rights")) == "photos"
    assert tab_of_issue(Issue(code="X", message="m", field="office.brokerName")) == "listing"
    assert tab_of_issue(Issue(code="X", message="m", field="approval")) == "approval"
    assert tab_of_issue(Issue(code="X", message="m")) is None
    assert format_date_time(None) == "-" and format_date("not-a-date") == "not-a-date"
    assert format_date("2026-03-04T12:00:00+09:00").startswith("2026. 03.")


def test_issue_field_names_point_at_the_input_to_focus() -> None:
    from realestate.ui.scroll import field_names

    assert field_names("listing.moveIn")[:2] == ["listing.moveIn", "listing.moveIn.type"]  # 입주가능일 차단 사유 → 구분 선택 칸
    assert field_names("listing.moveIn.date")[:3] == ["listing.moveIn.date", "listing.moveIn", "listing.moveIn.type"]
    assert "listing.location.sigungu" in field_names("listing.location")
    assert field_names("office.phone")[0] == "office.phone"


async def test_issue_card_passes_the_field_to_the_field_callback(user: User) -> None:
    from realestate.lib.validate import Issue
    from realestate.ui.components import issue_card_groups

    went: list[tuple[str, str | None]] = []

    @ui.page("/_issue_field")
    def page() -> None:
        issue_card_groups(
            [Issue(code="MOVE_IN_UNKNOWN", message="입주가능일이 확인되지 않았습니다", field="listing.moveIn")],
            [],
            lambda _tab: None,
            lambda tab, field: went.append((tab, field)),
        )

    await user.open("/_issue_field")
    await user.should_see("입주가능일이 확인되지 않았습니다")
    user.find("고치러 가기").click()
    assert went == [("listing", "listing.moveIn")]


async def test_components_render(user: User) -> None:
    """확인창·배지·검증 카드를 현재 화면에 그려 본다"""
    from realestate.lib.validate import Issue
    from realestate.ui.components import confirm, issue_card_groups, status_badge, workflow_select

    answers: list[bool] = []

    @ui.page("/_components")
    def page() -> None:
        status_badge("in_progress")
        workflow_select("saved", lambda _s: None, label="작업 상태")
        issue_card_groups(
            [
                Issue(code="NOT_APPROVED", message="승인이 필요합니다"),
                Issue(code="PRICE", message="가격을 입력하세요", field="listing.price"),
            ],
            [Issue(code="W", message="확인 필요", manualReview=True)],
            lambda _tab: None,
        )

        async def ask() -> None:
            answers.append(await confirm("삭제할까요?", title="삭제", confirm_label="삭제", danger=True))

        ui.button("물어보기", on_click=ask).mark("ask")

    await user.open("/_components")
    for text in ("진행중", "차단 사유", "승인 단계에서 해결", "경고·수동 검토", "수동 검토 필요", "매물·사무소", "고치러 가기"):
        await user.should_see(text)
    user.find(marker="ask").click()
    await user.should_see("삭제할까요?")
    user.find(marker="confirm-ok").click()
    await settle()
    user.find(marker="ask").click()
    await user.should_see("삭제할까요?")
    user.find(marker="confirm-cancel").click()
    await settle()
    assert answers == [True, False]
