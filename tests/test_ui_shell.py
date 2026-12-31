"""NiceGUI 화면 껍데기 시험: 로그인·권한·설정·비밀번호 변경·사용자 관리 (사용자 시뮬레이션)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
from nicegui import ui
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation

from realestate.lib.app_types import SessionUser
from tests import _ui_env
from tests._ui_env import ADMIN_PW, MAIN_FILE, NEW_ADMIN_PW, USER_PW


@pytest.fixture
async def env() -> AsyncIterator[_ui_env.UiEnv]:
    e = _ui_env.start()
    yield e
    _ui_env.stop()


@pytest.fixture
async def user(env: _ui_env.UiEnv) -> AsyncIterator[User]:
    async with user_simulation(main_file=MAIN_FILE) as u:
        yield u


def make_user(env: _ui_env.UiEnv, username: str = "bob", role: str = "user", password: str = USER_PW) -> SessionUser:
    """비밀번호 변경을 마친 사용자"""
    return env.ctx.auth.create_user(username, username.title(), password, role, must_change_password=False)  # type: ignore[arg-type]


async def settle() -> None:
    """백그라운드 작업(to_thread 로그인·화면 이동)이 끝나도록 이벤트 루프를 몇 번 돌린다"""
    for _ in range(10):
        await asyncio.sleep(0.05)


async def login(user: User, username: str, password: str, path: str = "/login") -> None:
    await user.open(path)
    user.find(marker="login-username").type(username)
    user.find(marker="login-password").type(password)
    user.find(marker="login-submit").click()
    await settle()


async def login_as_admin(user: User, env: _ui_env.UiEnv) -> None:
    """임시 비밀번호를 바꾼 관리자로 로그인한다"""
    admin = env.ctx.auth.authenticate("admin", ADMIN_PW, "127.0.0.1")
    env.ctx.auth.change_password(admin.id, ADMIN_PW, NEW_ADMIN_PW)
    await login(user, "admin", NEW_ADMIN_PW)


def cookie(user: User) -> str | None:
    return user.http_client.cookies.get("sid")


async def test_login_page_renders(user: User) -> None:
    await user.open("/login")
    await user.should_see("로그인")
    await user.should_see("발급받은 아이디와 비밀번호로 로그인하세요.")


async def test_login_failure_messages(user: User) -> None:
    await login(user, "", "")
    await user.should_see("아이디와 비밀번호를 입력하세요")
    await login(user, "admin", "wrong-password-1")
    await user.should_see("아이디 또는 비밀번호가 올바르지 않습니다")
    await user.should_see("로그인하지 못했습니다")
    assert cookie(user) is None


async def test_disabled_account_message(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    env.ctx.auth.update_user("x", bob.id, disabled=True)
    await login(user, "bob", USER_PW)
    await user.should_see("비활성화된 계정입니다. 관리자에게 문의하세요")


async def test_login_success_sets_session_cookie_and_opens_listings(user: User, env: _ui_env.UiEnv) -> None:
    make_user(env)
    await login(user, "bob", USER_PW)
    token = cookie(user)
    assert token and env.ctx.auth.get_session(token) is not None
    await user.should_see("내 매물")
    await user.should_see("Bob")  # 사용자 메뉴에 표시 이름


async def test_login_ticket_is_single_use(user: User, env: _ui_env.UiEnv) -> None:
    make_user(env)
    await login(user, "bob", USER_PW)
    assert cookie(user)
    user.http_client.cookies.clear()
    r = await user.http_client.get("/auth/finish?t=abc", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login" and "sid=" not in r.headers.get("set-cookie", "")


def test_open_redirect_is_rejected() -> None:
    from realestate.ui import safe_next

    assert safe_next("/projects/abc") == "/projects/abc"
    assert safe_next("/listings?new=1") == "/listings?new=1"
    for bad in ("//evil.example", "https://evil.example", "/login", "/auth/clear", "", None):
        assert safe_next(bad) == "/listings"


async def test_unauthenticated_pages_redirect_to_login(user: User) -> None:
    for path in ("/listings", "/settings", "/admin/users"):
        await user.open(path)
        await user.should_see("발급받은 아이디와 비밀번호로 로그인하세요.")


async def test_temp_password_forces_change(user: User, env: _ui_env.UiEnv) -> None:
    await login(user, "admin", ADMIN_PW)
    await user.should_see("비밀번호를 변경하세요")
    await user.should_see("관리자님은 임시 비밀번호로 로그인했습니다.")
    await user.open("/settings")  # 다른 화면은 쓸 수 없다
    await user.should_see("비밀번호를 변경하세요")
    await user.should_not_see("AI 사진 설명")

    async def submit(current: str, new: str, again: str) -> None:
        await user.open("/login")
        user.find(marker="pw-current").type(current)
        user.find(marker="pw-new").type(new)
        user.find(marker="pw-confirm").type(again)
        user.find(marker="pw-submit").click()
        await settle()

    await submit("", NEW_ADMIN_PW, NEW_ADMIN_PW)
    await user.should_see("현재 비밀번호를 입력하세요")
    await submit(ADMIN_PW, "short1", "short1")
    await user.should_see("비밀번호는 10자 이상이어야 합니다")
    await submit(ADMIN_PW, NEW_ADMIN_PW, "different-pass-1")
    await user.should_see("새 비밀번호와 확인 입력이 다릅니다")
    await submit(ADMIN_PW, ADMIN_PW, ADMIN_PW)
    await user.should_see("새 비밀번호는 현재 비밀번호와 달라야 합니다")
    await submit(ADMIN_PW, NEW_ADMIN_PW, NEW_ADMIN_PW)
    assert user.notify.contains("비밀번호를 변경했습니다")
    changed = env.ctx.auth.authenticate("admin", NEW_ADMIN_PW, "127.0.0.1")
    assert changed.mustChangePassword is False
    await user.open("/settings")
    await user.should_see("AI 사진 설명")


async def test_first_run_admin_setup() -> None:
    _ui_env.start(with_admin=False)
    try:
        async with user_simulation(main_file=MAIN_FILE) as user:
            await user.open("/login")
            await user.should_see("처음 설정")
            user.find(marker="setup-username").type("owner")
            user.find(marker="setup-display-name").type("대표")
            user.find(marker="setup-password").type(NEW_ADMIN_PW)
            user.find(marker="setup-confirm").type(NEW_ADMIN_PW)
            user.find(marker="setup-submit").click()
            await settle()
            assert _ui_env.CURRENT is not None
            created = _ui_env.CURRENT.ctx.auth.list_users()
            assert [(u.username, u.role) for u in created] == [("owner", "admin")]
            assert cookie(user)
            await user.should_see("대표")
            await user.open("/login")  # 이미 로그인한 상태에서 로그인 화면은 내 매물로 보낸다
            await user.should_not_see("처음 설정")
    finally:
        _ui_env.stop()


async def test_logout_clears_session(user: User, env: _ui_env.UiEnv) -> None:
    make_user(env)
    await login(user, "bob", USER_PW)
    token = cookie(user)
    assert token
    user.find(marker="menu-logout").click()
    await settle()
    assert env.ctx.auth.get_session(token) is None
    assert not cookie(user)
    await user.should_see("발급받은 아이디와 비밀번호로 로그인하세요.")


async def test_admin_guard(user: User, env: _ui_env.UiEnv) -> None:
    make_user(env)
    await login(user, "bob", USER_PW)
    await user.open("/admin/users")
    await user.should_see("권한이 없습니다")
    await user.should_see("관리자만 사용할 수 있는 화면입니다.")
    await user.should_not_see("사용자 추가")
    await user.should_not_see("사용자 관리")


async def test_settings_page_for_user(user: User, env: _ui_env.UiEnv) -> None:
    make_user(env)
    await login(user, "bob", USER_PW)
    await user.open("/settings")
    for text in ("AI 사진 설명", "AI 공급자", "연결 테스트", "YouTube 채널 연결", "계정", "Bob (@bob) · 일반 사용자", "비밀번호 변경"):
        await user.should_see(text)
    await user.should_not_see("OpenAI 호환 API")
    await user.should_not_see(marker="compat-card")


async def test_settings_compat_card_for_admin(user: User, env: _ui_env.UiEnv) -> None:
    await login_as_admin(user, env)
    await user.open("/settings")
    await user.should_see("OpenAI 호환 API")
    await user.should_see("관리자 전용")
    user.find(marker="compat-save").click()
    await settle()
    await user.should_see("베이스 URL 을 입력하세요")


async def test_settings_ai_key_and_switch(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    await login(user, "bob", USER_PW)
    await user.open("/settings")
    await user.should_see("연결 테스트 전입니다.")
    sw = next(iter(user.find(marker="ai-enabled").elements))
    sw.set_value(True)
    await settle()
    assert env.ctx.public_ai(bob)["enabled"] is True
    await user.should_see("켜짐")
    user.find(marker="ai-key").type("sk-test-key-0123456789abcdef")
    user.find(marker="ai-key-save").click()
    await settle()
    assert env.ctx.vault.providers(bob.id)
    assert user.notify.contains("API 키를 저장했습니다")
    await user.should_see("설정됨")
    await user.should_not_see("sk-test-key-0123456789abcdef")


async def test_settings_change_password_validation(user: User, env: _ui_env.UiEnv) -> None:
    make_user(env)
    await login(user, "bob", USER_PW)
    await user.open("/settings")
    user.find(marker="pw-current").type(USER_PW)
    user.find(marker="pw-new").type("NewPassw0rd-x")
    user.find(marker="pw-confirm").type("NewPassw0rd-y")
    user.find(marker="pw-submit").click()
    await settle()
    await user.should_see("새 비밀번호와 확인 입력이 다릅니다")
    user.find(marker="pw-confirm").clear().type("NewPassw0rd-x")
    user.find(marker="pw-current").clear().type("wrong-current-1")
    user.find(marker="pw-submit").click()
    await settle()
    await user.should_see("현재 비밀번호가 올바르지 않습니다")
    user.find(marker="pw-current").clear().type(USER_PW)
    user.find(marker="pw-submit").click()
    await settle()
    assert user.notify.contains("비밀번호를 변경했습니다")
    env.ctx.auth.authenticate("bob", "NewPassw0rd-x", "127.0.0.1")


async def test_youtube_return_toast_and_unconfigured_card(user: User, env: _ui_env.UiEnv) -> None:
    make_user(env)
    await login(user, "bob", USER_PW)
    await user.open("/settings?youtube=error&reason=취소됨")
    assert user.notify.contains("YouTube 채널을 연결하지 못했습니다: 취소됨")
    await user.should_see("서버에 Google OAuth 설정이 없습니다")
    await user.should_see("미연결")
    await user.open("/settings?youtube=connected")
    assert user.notify.contains("YouTube 채널을 연결했습니다")


async def test_admin_creates_user(user: User, env: _ui_env.UiEnv) -> None:
    await login_as_admin(user, env)
    await user.open("/admin/users")
    await user.should_see("사용자 관리")
    await user.should_see("매물 내용은 볼 수 없습니다")
    user.find(marker="add-user").click()
    user.find(marker="new-username").type("Carol")
    user.find(marker="new-display").type("캐롤")
    user.find(marker="new-password").type("short")
    user.find(marker="new-submit").click()
    await settle()
    await user.should_see("비밀번호는 10자 이상이어야 합니다")
    user.find(marker="new-password").clear().type("Temp-pass-12345")
    user.find(marker="new-submit").click()
    await settle()
    assert user.notify.contains("캐롤(@carol) 사용자를 추가했습니다")
    created = next(u for u in env.ctx.auth.list_users() if u.username == "carol")
    assert created.role == "user"
    view = env.ctx.auth.get_user(created.id)
    assert view is not None and view.mustChangePassword is True
    await user.should_see("@carol")


async def test_admin_disables_and_deletes_user(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    await login_as_admin(user, env)
    await user.open("/admin/users")
    await user.should_see("@bob")
    user.find(marker="toggle-bob").click()
    await settle()
    assert user.notify.contains("사용자를 비활성화했습니다")
    assert next(u for u in env.ctx.auth.list_users() if u.id == bob.id).disabled is True
    await user.should_see("비활성")
    user.find(marker="toggle-bob").click()
    await settle()
    assert next(u for u in env.ctx.auth.list_users() if u.id == bob.id).disabled is False
    user.find(marker="delete-bob").click()
    await user.should_see("사용자를 삭제할까요?")
    user.find(marker="delete-confirm").click()
    await settle()
    assert all(u.id != bob.id for u in env.ctx.auth.list_users())
    assert user.notify.contains("Bob(@bob) 사용자를 삭제했습니다")


async def test_admin_cannot_change_self_or_last_admin(user: User, env: _ui_env.UiEnv) -> None:
    await login_as_admin(user, env)
    await user.open("/admin/users")
    await user.should_see("본인 계정에는 사용할 수 없습니다")
    assert all(not el.enabled for el in user.find(marker="delete-admin").elements)
    assert all(not el.enabled for el in user.find(marker="role-admin").elements)


async def test_revoked_admin_cannot_act_on_open_page(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    await login_as_admin(user, env)
    await user.open("/admin/users")
    admin = next(u for u in env.ctx.auth.list_users() if u.username == "admin")
    env.ctx.auth.destroy_all_sessions(admin.id)  # 다른 곳에서 세션이 끊김
    user.find(marker="toggle-bob").click()
    await settle()
    assert next(u for u in env.ctx.auth.list_users() if u.id == bob.id).disabled is False
    assert user.notify.contains("로그인이 필요하거나 권한이 없습니다")


def test_issue_and_date_helpers() -> None:
    from realestate.lib.validate import Issue
    from realestate.ui.components import format_date, format_date_time, tab_of_issue

    assert tab_of_issue(Issue(code="X", message="m", field="photos.p1.rights")) == "photos"
    assert tab_of_issue(Issue(code="X", message="m", field="office.brokerName")) == "listing"
    assert tab_of_issue(Issue(code="X", message="m", field="approval")) == "approval"
    assert tab_of_issue(Issue(code="X", message="m")) is None
    assert format_date_time(None) == "-" and format_date("not-a-date") == "not-a-date"
    assert format_date("2026-03-04T12:00:00+09:00").startswith("2026. 03.")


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
            [Issue(code="NOT_APPROVED", message="승인이 필요합니다"), Issue(code="PRICE", message="가격을 입력하세요", field="listing.price")],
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
