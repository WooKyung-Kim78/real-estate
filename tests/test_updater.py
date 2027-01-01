"""업데이트 확인·내려받기·서명·설치 실행 시험 (httpx.MockTransport 로 가짜 서버를 쓴다)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import subprocess
import sys
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from realestate import updater
from realestate.updater import (
    UpdateError,
    UpdateInfo,
    UpdateService,
    check_for_update,
    client_fetch,
    download_installer,
    is_newer,
    launch_installer,
    parse_version,
)
from realestate.version import __version__

ROOT = Path(__file__).resolve().parent.parent
PAYLOAD = b"MZ-fake-installer-" * 5000
SHA = hashlib.sha256(PAYLOAD).hexdigest()
FEED_URL = "https://example.test/real-estate/version.json"
EXE_URL = "https://github.com/owner/repo/releases/download/v2.1.0/Setup-2.1.0.exe"

_real_platform_key = updater.platform_key


@pytest.fixture(autouse=True)
def _default_to_windows_installer(monkeypatch: pytest.MonkeyPatch) -> None:
    """기존(Windows 설치 파일) 시험이 어느 운영체제에서 돌려도 같도록, 플랫폼을 주지 않으면 win32 로 본다."""
    monkeypatch.setattr(updater, "platform_key", lambda platform=None, machine=None: _real_platform_key(platform or "win32", machine))


def doc(**over: Any) -> dict[str, Any]:
    d: dict[str, Any] = {
        "version": "2.1.0",
        "notes": ["렌더 속도 개선", "버그 수정"],
        "installer": {"url": EXE_URL, "sha256": SHA, "size": len(PAYLOAD)},
    }
    d.update(over)
    return d


def fetcher(routes: dict[str, Callable[[httpx.Request], httpx.Response]] | None = None, feed: Any = None) -> tuple[Any, list[str]]:
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(str(req.url))
        if routes and str(req.url) in routes:
            return routes[str(req.url)](req)
        if str(req.url) == FEED_URL:
            return httpx.Response(200, json=feed if feed is not None else doc())
        if str(req.url) == EXE_URL:
            return httpx.Response(200, content=PAYLOAD, headers={"content-length": str(len(PAYLOAD))})
        return httpx.Response(404)

    return client_fetch(httpx.AsyncClient(transport=httpx.MockTransport(handler))), seen


def info(**over: Any) -> UpdateInfo:
    base = {"version": "2.1.0", "notes": (), "installer_url": EXE_URL, "sha256": SHA, "size": len(PAYLOAD)}
    return UpdateInfo(**{**base, **over})


# ---------------------------------------------------------------- 버전
def test_version_matches_pyproject_dynamic_source() -> None:
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "version" in cfg["project"]["dynamic"]
    assert cfg["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "realestate.version.__version__"}
    assert parse_version(__version__)


@pytest.mark.parametrize(
    ("a", "b", "newer"),
    [
        ("2.1.0", "2.0.0", True),
        ("2.0.10", "2.0.9", True),
        ("10.0.0", "9.9.9", True),
        ("2.0", "2.0.0", False),
        ("v2.1.0", "2.1.0", False),
        ("2.1.0", "2.1.0-beta.1", True),
        ("2.1.0-beta.2", "2.1.0-beta.10", False),
        ("2.1.0-rc.1", "2.1.0-beta.9", True),
        ("2.1.0+build5", "2.1.0", False),
        ("1.9.9", "2.0.0", False),
    ],
)
def test_version_comparison(a: str, b: str, newer: bool) -> None:
    assert is_newer(a, b) is newer


@pytest.mark.parametrize("bad", ["", "abc", "1", "1.2.3.4", "1.2.x", "2.0.0-", "1..2"])
def test_parse_version_rejects_garbage(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_version(bad)


# ---------------------------------------------------------------- 확인
async def test_check_returns_none_when_up_to_date() -> None:
    fetch, _ = fetcher(feed=doc(version="2.0.0"))
    assert await check_for_update("2.0.0", FEED_URL, fetch=fetch) is None
    fetch, _ = fetcher(feed=doc(version="1.9.0", installer=None))  # 오래된 버전이면 설치 파일 항목을 검사하지 않는다
    assert await check_for_update("2.0.0", FEED_URL, fetch=fetch) is None


async def test_check_returns_info() -> None:
    fetch, seen = fetcher(feed=doc(minVersion="2.0.5"))
    got = await check_for_update("2.0.0", FEED_URL, fetch=fetch)
    assert got == UpdateInfo("2.1.0", ("렌더 속도 개선", "버그 수정"), EXE_URL, SHA, len(PAYLOAD), None, "2.0.5", True)
    assert seen == [FEED_URL]
    newer = await check_for_update("2.0.9", FEED_URL, fetch=fetch)
    assert newer is not None and newer.required is False


@pytest.mark.parametrize(
    "bad",
    [
        doc(installer={"url": "http://example.test/a.exe", "sha256": SHA}),
        doc(installer={"url": "ftp://example.test/a.exe", "sha256": SHA}),
        doc(installer={"url": EXE_URL, "sha256": "zz"}),
        doc(installer={"url": EXE_URL}),
        doc(installer={"url": EXE_URL, "sha256": SHA, "size": -5}),
        doc(installer={"url": EXE_URL, "sha256": SHA, "size": 10**12}),
        doc(installer=None),
        doc(version="not-a-version"),
        doc(version=3),
        doc(minVersion="x"),
        ["list"],
    ],
)
async def test_check_rejects_bad_documents(bad: Any) -> None:
    fetch, _ = fetcher(feed=bad)
    with pytest.raises(UpdateError):
        await check_for_update("2.0.0", FEED_URL, fetch=fetch)


async def test_check_https_only_except_loopback_for_tests() -> None:
    fetch, _ = fetcher()
    with pytest.raises(UpdateError, match="https"):
        await check_for_update("2.0.0", "http://example.test/version.json", fetch=fetch)
    with pytest.raises(UpdateError, match="https"):
        await check_for_update("2.0.0", "http://127.0.0.1/version.json", fetch=fetch)
    with pytest.raises(UpdateError):
        await check_for_update("2.0.0", "https://user:pw@example.test/version.json", fetch=fetch)

    local = "http://127.0.0.1:9999/version.json"
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=doc(version="2.0.0"))))
    assert await check_for_update("2.0.0", local, fetch=client_fetch(client), allow_local_http=True) is None


async def test_check_network_and_format_errors() -> None:
    def boom(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    fetch = client_fetch(httpx.AsyncClient(transport=httpx.MockTransport(boom)))
    with pytest.raises(UpdateError, match="연결하지 못했습니다"):
        await check_for_update("2.0.0", FEED_URL, fetch=fetch)
    fetch, _ = fetcher({FEED_URL: lambda _r: httpx.Response(503)})
    with pytest.raises(UpdateError, match="503"):
        await check_for_update("2.0.0", FEED_URL, fetch=fetch)
    fetch, _ = fetcher({FEED_URL: lambda _r: httpx.Response(200, content=b"<html>")})
    with pytest.raises(UpdateError, match="JSON"):
        await check_for_update("2.0.0", FEED_URL, fetch=fetch)
    fetch, _ = fetcher({FEED_URL: lambda _r: httpx.Response(200, content=b"x" * (updater.MAX_FEED_BYTES + 1))})
    with pytest.raises(UpdateError, match="너무 큽니다"):
        await check_for_update("2.0.0", FEED_URL, fetch=fetch)


# ---------------------------------------------------------------- 내려받기
async def test_download_streams_verifies_and_reports_progress(tmp_path: Path) -> None:
    fetch, _ = fetcher()
    seen: list[tuple[int, int | None]] = []
    path = await download_installer(info(), tmp_path, fetch=fetch, on_progress=lambda d, t: seen.append((d, t)))
    assert path.read_bytes() == PAYLOAD
    assert path.name == "RealEstateShorts-Setup-2.1.0.exe"
    assert not list(tmp_path.glob("*.part"))
    assert seen and seen[-1] == (len(PAYLOAD), len(PAYLOAD))
    assert [d for d, _ in seen] == sorted(d for d, _ in seen)


async def test_download_hash_mismatch_deletes_file(tmp_path: Path) -> None:
    fetch, _ = fetcher({EXE_URL: lambda _r: httpx.Response(200, content=b"x" * len(PAYLOAD))})
    with pytest.raises(UpdateError, match="SHA-256"):
        await download_installer(info(), tmp_path, fetch=fetch)
    assert list(tmp_path.iterdir()) == []


async def test_download_size_cap_and_mismatch(tmp_path: Path) -> None:
    big = PAYLOAD + b"extra" * 1000
    fetch, _ = fetcher({EXE_URL: lambda _r: httpx.Response(200, content=big)})
    with pytest.raises(UpdateError, match="커서"):
        await download_installer(info(), tmp_path, fetch=fetch)
    fetch, _ = fetcher({EXE_URL: lambda _r: httpx.Response(200, content=PAYLOAD[:-10])})
    with pytest.raises(UpdateError, match="크기"):
        await download_installer(info(), tmp_path, fetch=fetch)
    fetch, _ = fetcher({EXE_URL: lambda _r: httpx.Response(200, content=b"", headers={"content-length": str(10**10)})})
    with pytest.raises(UpdateError, match="큽니다"):
        await download_installer(info(size=None), tmp_path, fetch=fetch)
    assert list(tmp_path.iterdir()) == []


async def test_download_http_error_and_insecure_url(tmp_path: Path) -> None:
    fetch, _ = fetcher({EXE_URL: lambda _r: httpx.Response(404)})
    with pytest.raises(UpdateError, match="404"):
        await download_installer(info(), tmp_path, fetch=fetch)
    with pytest.raises(UpdateError, match="https"):
        await download_installer(info(installer_url="http://example.test/a.exe"), tmp_path, fetch=fetch)
    assert list(tmp_path.iterdir()) == []


async def test_download_rejects_redirect_to_http(tmp_path: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.scheme == "https":
            return httpx.Response(302, headers={"location": "http://evil.test/a.exe"})
        return httpx.Response(200, content=PAYLOAD)

    fetch = client_fetch(httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True))
    with pytest.raises(UpdateError, match="https"):
        await download_installer(info(), tmp_path, fetch=fetch)
    assert list(tmp_path.iterdir()) == []


async def test_download_signature(tmp_path: Path) -> None:
    key = Ed25519PrivateKey.generate()
    pub = updater.public_key_b64(key)
    good = updater.sign_sha256(key, SHA)
    fetch, _ = fetcher()
    path = await download_installer(info(signature=good), tmp_path, fetch=fetch, public_key=pub)
    assert path.is_file()
    path.unlink()

    other = updater.sign_sha256(Ed25519PrivateKey.generate(), SHA)
    for sig in (other, None, "not base64!!", base64.b64encode(b"short").decode()):
        with pytest.raises(UpdateError, match="서명"):
            await download_installer(info(signature=sig), tmp_path, fetch=fetch, public_key=pub)
        assert list(tmp_path.iterdir()) == []
    with pytest.raises(UpdateError, match="공개 키"):
        await download_installer(info(signature=good), tmp_path, fetch=fetch, public_key="@@@")
    # 공개 키가 설정되지 않은 앱은 서명이 있어도 SHA-256 만 본다
    assert (await download_installer(info(signature=other), tmp_path, fetch=fetch)).is_file()


async def test_download_cancel_cleans_part_file(tmp_path: Path) -> None:
    def on_progress(_d: int, _t: int | None) -> None:
        raise asyncio.CancelledError

    fetch, _ = fetcher()
    with pytest.raises(asyncio.CancelledError):
        await download_installer(info(), tmp_path, fetch=fetch, on_progress=on_progress)
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------- 설치 실행
def test_launch_installer_detached_with_inno_args(tmp_path: Path) -> None:
    exe = tmp_path / "Setup.exe"
    exe.write_bytes(b"MZ")
    calls: list[tuple[list[str], dict[str, Any]]] = []
    launch_installer(exe, popen=lambda cmd, **kw: calls.append((cmd, kw)), platform="win32")
    cmd, kw = calls[0]
    assert cmd == [str(exe), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"]
    assert kw["creationflags"] & 0x00000008  # DETACHED_PROCESS
    assert kw["stdin"] == subprocess.DEVNULL and kw["close_fds"] is True


def test_launch_installer_refuses_bad_input(tmp_path: Path) -> None:
    with pytest.raises(UpdateError, match="Windows"):
        launch_installer(tmp_path / "a.exe", popen=lambda *a, **k: None, platform="linux")
    with pytest.raises(UpdateError, match="찾을 수 없습니다"):
        launch_installer(tmp_path / "missing.exe", popen=lambda *a, **k: None, platform="win32")
    (tmp_path / "a.txt").write_text("x")
    with pytest.raises(UpdateError):
        launch_installer(tmp_path / "a.txt", popen=lambda *a, **k: None, platform="win32")

    def fail(*_a: Any, **_k: Any) -> None:
        raise OSError(5, "액세스 거부")

    (tmp_path / "b.exe").write_bytes(b"MZ")
    with pytest.raises(UpdateError, match="실행하지 못했습니다"):
        launch_installer(tmp_path / "b.exe", popen=fail, platform="win32")


# ---------------------------------------------------------------- 서비스
class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.t


def service(tmp_path: Path, fetch: Any, clock: Clock | None = None, **kw: Any) -> UpdateService:
    return UpdateService(current_version="2.0.0", url=FEED_URL, data_dir=tmp_path, fetch=fetch, now=clock or Clock(), **kw)


async def test_service_checks_at_most_every_12_hours_and_persists(tmp_path: Path) -> None:
    clock = Clock()
    fetch, seen = fetcher()
    svc = service(tmp_path, fetch, clock)
    assert svc.enabled and svc.due()
    found = await svc.check()
    assert found and found.version == "2.1.0" and len(seen) == 1
    clock.t += timedelta(hours=11, minutes=59)
    assert (await svc.check()) == found and len(seen) == 1  # 12시간 안에는 다시 묻지 않는다
    clock.t += timedelta(minutes=2)
    await svc.check()
    assert len(seen) == 2
    await svc.check(force=True)
    assert len(seen) == 3

    # 다시 시작해도 마지막 확인 시각과 찾은 새 버전을 이어받는다 (재확인 없음)
    again = service(tmp_path, fetch, clock)
    assert again.last_check_at and not again.due()
    assert again.available == found
    await again.check()
    assert len(seen) == 3
    # 그 사이 업데이트해 이미 최신이면 새 버전 표시를 지운다
    assert UpdateService(current_version="2.1.0", url=FEED_URL, data_dir=tmp_path, fetch=fetch).available is None


async def test_service_never_raises_on_errors(tmp_path: Path) -> None:
    def boom(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    svc = service(tmp_path, client_fetch(httpx.AsyncClient(transport=httpx.MockTransport(boom))))
    assert await svc.check() is None
    assert svc.last_error and "연결" in svc.last_error
    assert svc.last_check_at and not svc.due()  # 실패해도 12시간 제한은 지킨다

    def weird(_: str) -> Any:
        raise RuntimeError("unexpected")

    svc2 = service(tmp_path / "b", weird)
    assert await svc2.check() is None
    assert svc2.last_error and "RuntimeError" in svc2.last_error


def test_service_disabled_without_url_or_with_insecure_url(tmp_path: Path) -> None:
    assert not UpdateService(current_version="2.0.0", url="", data_dir=tmp_path).enabled
    bad = UpdateService(current_version="2.0.0", url="http://example.test/v.json", data_dir=tmp_path)
    assert not bad.enabled and "https" in bad.url_error


async def test_service_corrupt_state_is_ignored(tmp_path: Path) -> None:
    (tmp_path / updater.STATE_FILE).write_text("{not json", encoding="utf-8")
    fetch, _ = fetcher()
    svc = service(tmp_path, fetch)
    assert svc.last_check_at is None and svc.available is None
    assert await svc.check()


async def test_service_download_and_install_verifies_before_launch(tmp_path: Path) -> None:
    fetch, _ = fetcher()
    launched: list[Path] = []
    stopped: list[bool] = []
    svc = service(tmp_path, fetch, launch=launched.append, shutdown=lambda: stopped.append(True))
    with pytest.raises(UpdateError, match="새 버전이 없습니다"):
        await svc.download()
    await svc.check()
    path = await svc.download()
    assert path.parent == tmp_path / "updates"
    path.write_bytes(b"tampered after download")  # 확인 대화상자를 기다리는 동안 파일이 바뀐 경우
    with pytest.raises(UpdateError, match="SHA-256"):
        await svc.install(path)
    assert launched == [] and stopped == []
    path = await svc.download()
    await svc.install(path)
    assert launched == [path] and stopped == [True]
    with pytest.raises(UpdateError, match="확인한 업데이트 파일이 아닙니다"):
        await svc.install(tmp_path / "other.exe")


async def test_service_background_loop_is_non_blocking_and_cancellable(tmp_path: Path) -> None:
    fetch, seen = fetcher()
    svc = service(tmp_path, fetch)
    task = asyncio.create_task(svc.run_background(first_delay=0.05, interval=3600))
    await asyncio.sleep(0)
    assert seen == []  # 시작을 막지 않고 잠시 뒤에 확인한다
    await asyncio.sleep(0.3)
    assert len(seen) == 1 and svc.available
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    off = UpdateService(current_version="2.0.0", url="", data_dir=tmp_path / "x")
    await asyncio.wait_for(off.run_background(first_delay=0), 1)  # 주소가 없으면 바로 끝난다


# ---------------------------------------------------------------- version.json 만들기
def _tool(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "tools" / "make_version_json.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )


def test_make_version_json_roundtrip(tmp_path: Path) -> None:
    installer = tmp_path / "Setup.exe"
    installer.write_bytes(PAYLOAD)
    key = Ed25519PrivateKey.generate()
    pem = tmp_path / "private.pem"
    pem.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    out = tmp_path / "out" / "version.json"
    run = _tool(
        *("--installer", str(installer), "--url", EXE_URL, "--version", "2.1.0", "--notes", "첫째", "--notes", "둘째"),
        *("--min-version", "2.0.0", "--private-key", str(pem), "--out", str(out)),
    )
    assert run.returncode == 0, run.stderr
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["installer"]["sha256"] == SHA and written["installer"]["size"] == len(PAYLOAD)
    pub = updater.public_key_b64(key)
    parsed = updater.parse_feed(written, "2.0.0")
    assert parsed and parsed.notes == ("첫째", "둘째") and parsed.required is False
    updater.verify_signature(parsed.sha256, parsed.signature, pub)  # 예외 없음

    assert _tool("--private-key", str(pem), "--print-public-key").stdout.strip() == pub
    assert _tool("--installer", str(installer), "--url", "http://x.test/a.exe", "--out", str(out)).returncode == 1
