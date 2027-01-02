"""업데이트 화면 시험: 위쪽 새 버전 안내, 설정의 ‘프로그램 정보 / 업데이트’, 내려받기→확인→설치 실행 (가짜 업데이트 서버)."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation

from realestate import launcher
from realestate.server import context as context_module
from realestate.ui import update_ui
from realestate.updater import client_fetch
from tests import _ui_env
from tests._ui_env import MAIN_FILE

PAYLOAD = b"MZ-fake-installer-" * 4000
FEED_URL = "https://updates.example.test/version.json"
EXE_URL = "https://github.com/owner/repo/releases/download/v2.1.0/Setup-2.1.0.exe"


class Feed:
    """시험이 바꿀 수 있는 가짜 업데이트 서버"""

    def __init__(self) -> None:
        self.version = "2.1.0"
        self.sha = hashlib.sha256(PAYLOAD).hexdigest()
        self.payload = PAYLOAD
        self.down = False
        self.hits = 0

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.hits += 1
        if self.down:
            raise httpx.ConnectError("offline")
        if str(req.url) == FEED_URL:
            return httpx.Response(
                200,
                json={
                    "version": self.version,
                    "notes": ["렌더 속도 개선", "화면 오류 수정"],
                    "installer": {"url": EXE_URL, "sha256": self.sha, "size": len(PAYLOAD)},
                },
            )
        if str(req.url) == EXE_URL:
            return httpx.Response(200, content=self.payload, headers={"content-length": str(len(self.payload))})
        return httpx.Response(404)


@pytest.fixture
def feed() -> Feed:
    return Feed()


@pytest.fixture
def launched() -> list[Path]:
    return []


@pytest.fixture
async def env(feed: Feed, launched: list[Path], monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_ui_env.UiEnv]:
    monkeypatch.setattr(context_module, "DEFAULT_UPDATE_URL", FEED_URL)
    e = _ui_env.start(
        update_fetch=client_fetch(httpx.AsyncClient(transport=httpx.MockTransport(feed.handler))),
        update_launch=launched.append,
        update_platform="win32",
    )
    yield e
    _ui_env.stop()


@pytest.fixture
async def user(env: _ui_env.UiEnv) -> AsyncIterator[User]:
    async with user_simulation(main_file=MAIN_FILE) as u:
        yield u


async def wait_for(cond: Callable[[], Any], seconds: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while not cond():
        assert asyncio.get_running_loop().time() < deadline, "시간 안에 끝나지 않았습니다"
        await asyncio.sleep(0.05)


async def test_hidden_when_no_update_url(user: User, env: _ui_env.UiEnv) -> None:
    env.ctx.updates.url = ""
    env.ctx.updates.enabled = False
    await user.open("/settings")
    await user.should_see("프로그램 정보 / 업데이트")
    await user.should_see("현재 버전")
    await user.should_see("설정되지 않음")
    await user.should_not_see(marker="update-check")
    await user.should_not_see(marker="update-banner")


async def test_up_to_date_shows_status_and_check_button(user: User, env: _ui_env.UiEnv, feed: Feed) -> None:
    feed.version = "2.0.0"
    await user.open("/settings")
    await user.should_see(FEED_URL)
    await user.should_see("아직 확인하지 않았습니다")
    await user.should_not_see(marker="update-banner")
    user.find(marker="update-check").click()
    await wait_for(lambda: env.ctx.updates.last_check_at)
    await user.should_see("최신 버전입니다")
    assert feed.hits == 1


async def test_check_now_finds_update_and_banner_appears(user: User, env: _ui_env.UiEnv) -> None:
    await user.open("/settings")
    await user.should_not_see(marker="update-banner")
    user.find(marker="update-check").click()
    await wait_for(lambda: env.ctx.updates.available)
    await user.should_see("새 버전 2.1.0 이 있습니다")
    await user.should_see(marker="update-banner")  # 설정 화면의 위쪽 안내도 바로 나타난다
    await user.should_see("렌더 속도 개선")
    await user.should_see(marker="update-install")


async def test_check_failure_is_reported_not_raised(user: User, env: _ui_env.UiEnv, feed: Feed) -> None:
    feed.down = True
    await user.open("/settings")
    user.find(marker="update-check").click()
    await wait_for(lambda: env.ctx.updates.last_error)
    await user.should_see("업데이트를 확인하지 못했습니다")
    await user.should_see("인터넷 연결을 확인하세요")
    assert env.ctx.updates.available is None


async def test_banner_update_flow_downloads_confirms_and_launches(
    user: User, env: _ui_env.UiEnv, launched: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    stopped = asyncio.Event()
    monkeypatch.setattr(launcher, "SHUTDOWN_DELAY", 0.01)
    launcher.set_shutdown_hook(stopped.set)
    try:
        await env.ctx.updates.check()  # 시작할 때의 백그라운드 확인
        await user.open("/listings")
        await user.should_see("새 버전 2.1.0 이 있습니다")
        await user.should_see(marker="update-banner")
        user.find(marker="update-banner-install").click()
        await user.should_see("업데이트를 설치할까요?")
        assert launched == []  # 확인하기 전에는 실행하지 않는다
        user.find(marker="confirm-ok").click()
        await wait_for(lambda: launched)
        assert launched[0].read_bytes() == PAYLOAD
        assert launched[0].parent == env.dir / "updates"
        await asyncio.wait_for(stopped.wait(), 3)  # 설치 프로그램이 파일을 바꿀 수 있게 앱을 종료한다
    finally:
        launcher.set_shutdown_hook(None)


async def test_cancel_confirmation_does_not_install(user: User, env: _ui_env.UiEnv, launched: list[Path]) -> None:
    await env.ctx.updates.check()
    await user.open("/settings")
    user.find(marker="update-install").click()
    await user.should_see("업데이트를 설치할까요?")
    user.find(marker="confirm-cancel").click()
    await asyncio.sleep(0.3)
    assert launched == []


async def test_tampered_download_is_rejected_before_confirmation(user: User, env: _ui_env.UiEnv, feed: Feed, launched: list[Path]) -> None:
    feed.payload = b"x" * len(PAYLOAD)  # 서버가 정보와 다른 파일을 내려준다
    await env.ctx.updates.check()
    await user.open("/settings")
    user.find(marker="update-install").click()
    await wait_for(lambda: user.notify.contains("SHA-256"))
    await user.should_not_see("업데이트를 설치할까요?")
    assert launched == [] and not list((env.dir / "updates").glob("*"))


async def test_update_notice_and_install_button_need_no_login_or_admin_role(user: User, env: _ui_env.UiEnv) -> None:
    await env.ctx.updates.check()
    await user.open("/settings")
    await user.should_see(marker="update-banner")
    await user.should_see(marker="update-banner-install")
    await user.should_see(marker="update-install")
    await user.should_not_see("관리자에게 업데이트를 요청하세요")
    await user.should_not_see("관리자만")


async def test_quit_button_is_only_for_mac_where_there_is_no_console_window(
    user: User, env: _ui_env.UiEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    stopped = asyncio.Event()
    monkeypatch.setattr(launcher, "SHUTDOWN_DELAY", 0.01)
    launcher.set_shutdown_hook(stopped.set)
    try:
        monkeypatch.setattr(update_ui.sys, "platform", "linux")
        await user.open("/settings")
        await user.should_not_see(marker="app-quit")  # Windows·Linux 는 콘솔 창을 닫아 끝낸다
        monkeypatch.setattr(update_ui.sys, "platform", "darwin")
        await user.open("/settings")
        await user.should_see(marker="app-quit")
        user.find(marker="app-quit").click()
        await user.should_see("프로그램을 종료할까요?")
        user.find(marker="confirm-cancel").click()
        await asyncio.sleep(0.2)
        assert not stopped.is_set()  # 취소하면 끝내지 않는다
        user.find(marker="app-quit").click()
        await user.should_see("프로그램을 종료할까요?")
        user.find(marker="confirm-ok").click()
        await asyncio.wait_for(stopped.wait(), 3)
    finally:
        launcher.set_shutdown_hook(None)
