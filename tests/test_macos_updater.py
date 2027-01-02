"""macOS 업데이트 시험: 플랫폼별 version.json 선택, 여러 플랫폼 파일 합치기, .app 교체(zip/dmg 풀기·검사·셸 도우미·되돌리기).
실제 Mac 대신 가짜 플랫폼·가짜 실행기·임시 폴더(가짜 .app 트리)를 쓴다."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest

from realestate import updater
from realestate.updater import (
    MAC_APP_NAME,
    UpdateError,
    UpdateInfo,
    UpdateService,
    build_multi_version_document,
    check_for_update,
    client_fetch,
    copy_app_from_dmg,
    download_installer,
    extract_app_zip,
    installer_filename,
    launch_installer,
    mac_install_target,
    parse_feed,
    platform_key,
    running_app_bundle,
)
from tests.test_packaging_mac import _find_bash

ROOT = Path(__file__).resolve().parent.parent
ARM = "darwin-arm64"
INTEL = "darwin-x86_64"
BASE = "https://github.com/owner/repo/releases/download/v2.1.0"
ZIP_ARM = f"{BASE}/RealEstateShorts-2.1.0-mac-arm64.zip"
EXE_URL = f"{BASE}/RealEstateShorts-Setup-2.1.0.exe"
SHA = hashlib.sha256(b"x").hexdigest()


def entry(url: str, sha: str = SHA) -> dict[str, Any]:
    return {"url": url, "sha256": sha, "size": 10}


def feed(**over: Any) -> dict[str, Any]:
    d: dict[str, Any] = {
        "version": "2.1.0",
        "notes": ["Mac 지원"],
        "installer": entry(EXE_URL),
        "installers": {"win32": entry(EXE_URL), ARM: entry(ZIP_ARM)},
    }
    d.update(over)
    return d


# ---------------------------------------------------------------- 플랫폼 키·피드 선택
@pytest.mark.parametrize(
    ("plat", "machine", "key"),
    [
        ("win32", "AMD64", "win32"),
        ("darwin", "arm64", ARM),
        ("darwin", "aarch64", ARM),
        ("darwin", "x86_64", INTEL),
        ("darwin", "AMD64", INTEL),
        ("darwin-arm64", "x86_64", ARM),  # 이미 CPU 가 붙은 키는 그대로
        ("linux", "x86_64", "linux"),
    ],
)
def test_platform_key(plat: str, machine: str, key: str) -> None:
    assert platform_key(plat, machine) == key


def test_parse_feed_picks_installer_by_platform_and_cpu() -> None:
    arm = parse_feed(feed(), "2.0.0", platform=ARM)
    assert arm == UpdateInfo("2.1.0", ("Mac 지원",), ZIP_ARM, SHA, 10, None, None, False, ARM, ".zip")
    win = parse_feed(feed(), "2.0.0", platform="win32")
    assert win is not None and win.installer_url == EXE_URL and win.file_ext == ".exe" and win.platform == "win32"
    assert installer_filename(arm) == "RealEstateShorts-Setup-2.1.0.zip" and installer_filename(win) == "RealEstateShorts-Setup-2.1.0.exe"


def test_parse_feed_reports_intel_mac_notice_even_if_feed_has_such_entry() -> None:
    with pytest.raises(UpdateError, match=r"이 Mac\(Intel\)용 업데이트 파일은 제공되지 않습니다"):
        parse_feed(feed(), "2.0.0", platform=INTEL)
    sneaky = feed(installers={"win32": entry(EXE_URL), INTEL: entry(f"{BASE}/x86.zip")})
    with pytest.raises(UpdateError, match="Intel"):
        parse_feed(sneaky, "2.0.0", platform=INTEL)
    assert parse_feed(feed(version="2.0.0"), "2.0.0", platform=INTEL) is None  # 새 버전이 없으면 알릴 것이 없다


def test_parse_feed_keeps_old_single_installer_format_for_windows_only() -> None:
    legacy = {"version": "2.1.0", "installer": entry(EXE_URL)}
    win = parse_feed(legacy, "2.0.0", platform="win32")
    assert win is not None and win.installer_url == EXE_URL
    with pytest.raises(UpdateError, match="Mac"):
        parse_feed(legacy, "2.0.0", platform=ARM)  # 예전 installer 는 Windows 용이다
    # installers 에 win32 가 없으면 예전 installer 를 Windows 용으로 쓴다
    both = {"version": "2.1.0", "installer": entry(EXE_URL), "installers": {ARM: entry(ZIP_ARM)}}
    assert parse_feed(both, "2.0.0", platform="win32") is not None
    assert parse_feed(both, "2.0.0", platform=ARM) is not None


def test_parse_feed_has_no_universal_mac_key_and_bad_inputs() -> None:
    uni = {"version": "2.1.0", "installers": {"darwin": entry(ZIP_ARM)}}
    with pytest.raises(UpdateError, match="Mac"):
        parse_feed(uni, "2.0.0", platform=ARM)
    with pytest.raises(UpdateError, match="설치 파일 항목이 없습니다"):
        parse_feed({"version": "2.1.0"}, "2.0.0", platform=ARM)
    with pytest.raises(UpdateError, match=r"\.zip 또는 \.dmg"):
        parse_feed({"version": "2.1.0", "installers": {ARM: entry(f"{BASE}/a.tar.gz")}}, "2.0.0", platform=ARM)
    with pytest.raises(UpdateError, match="https"):
        parse_feed({"version": "2.1.0", "installers": {ARM: entry("http://example.test/a.zip")}}, "2.0.0", platform=ARM)
    assert parse_feed(feed(version="2.0.0"), "2.0.0", platform=ARM) is None
    dmg = parse_feed({"version": "2.1.0", "installers": {ARM: entry(f"{BASE}/RealEstateShorts.DMG")}}, "2.0.0", platform=ARM)
    assert dmg is not None and dmg.file_ext == ".dmg"


async def test_check_for_update_passes_platform_and_intel_mac_gets_notice() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=feed())

    fetch = client_fetch(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    got = await check_for_update("2.0.0", "https://example.test/version.json", fetch=fetch, platform=ARM)
    assert got is not None and got.installer_url == ZIP_ARM
    with pytest.raises(UpdateError, match="Intel"):
        await check_for_update("2.0.0", "https://example.test/version.json", fetch=fetch, platform=INTEL)


async def test_update_service_on_intel_mac_reports_notice_without_crash(tmp_path: Path) -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=feed())

    fetch = client_fetch(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    svc = UpdateService(
        current_version="2.0.0", url="https://example.test/version.json", data_dir=tmp_path, fetch=fetch, platform="darwin-x86_64"
    )
    assert await svc.check(force=True) is None
    assert svc.available is None and svc.last_error == "이 Mac(Intel)용 업데이트 파일은 제공되지 않습니다"


# ---------------------------------------------------------------- version.json 합치기
def test_build_multi_version_document_and_merge(tmp_path: Path) -> None:
    arm_zip, exe = tmp_path / "arm.zip", tmp_path / "setup.exe"
    arm_zip.write_bytes(b"a" * 11)
    exe.write_bytes(b"MZ")
    doc = build_multi_version_document("2.1.0", {ARM: (arm_zip, ZIP_ARM)}, ["첫째"])
    assert "installer" not in doc and list(doc["installers"]) == [ARM]
    assert doc["installers"][ARM] == {"url": ZIP_ARM, "sha256": hashlib.sha256(b"a" * 11).hexdigest(), "size": 11}
    merged = build_multi_version_document("2.1.0", {"win32": (exe, EXE_URL)}, [], base=doc)
    assert list(merged["installers"]) == [ARM, "win32"] and merged["notes"] == ["첫째"]  # 기존 항목·변경 내용을 보존
    assert merged["installer"] == merged["installers"]["win32"]  # 예전 앱을 위해 Windows 항목을 installer 로도 쓴다
    fresh = build_multi_version_document("2.2.0", {ARM: (arm_zip, ZIP_ARM)}, ["새 변경"], base=doc)  # 버전이 다르면 base 를 쓰지 않는다
    assert list(fresh["installers"]) == [ARM] and fresh["notes"] == ["새 변경"]
    old_style = {"version": "2.1.0", "notes": ["x"], "installer": entry(EXE_URL)}
    assert list(build_multi_version_document("2.1.0", {ARM: (arm_zip, ZIP_ARM)}, [], base=old_style)["installers"]) == ["win32", ARM]
    for bad in ("linux", INTEL, "darwin"):  # 피드 키는 win32 와 darwin-arm64 뿐이다
        with pytest.raises(ValueError, match="플랫폼 키"):
            build_multi_version_document("2.1.0", {bad: (arm_zip, ZIP_ARM)}, [])
    with pytest.raises(ValueError, match="하나도 없습니다"):
        build_multi_version_document("2.1.0", {}, [])


def _tool(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "tools" / "make_version_json.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )


def test_make_version_json_merges_mac_and_windows_artifacts(tmp_path: Path) -> None:
    arm, exe = tmp_path / "arm.zip", tmp_path / "Setup.exe"
    arm.write_bytes(b"arm")
    exe.write_bytes(b"MZ")
    out = tmp_path / "dist" / "version.json"
    first = _tool("--version", "2.1.0", "--notes", "Mac 추가", "--mac-arm64", str(arm), "--mac-arm64-url", ZIP_ARM, "--out", str(out))
    assert first.returncode == 0, first.stderr
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert list(doc["installers"]) == [ARM] and "installer" not in doc
    third = _tool("--version", "2.1.0", "--windows", str(exe), "--windows-url", EXE_URL, "--merge", str(out), "--out", str(out))
    assert third.returncode == 0, third.stderr
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert list(doc["installers"]) == [ARM, "win32"] and doc["notes"] == ["Mac 추가"] and doc["installer"]["size"] == 2
    for plat, expect in ((ARM, ZIP_ARM), ("win32", EXE_URL)):  # 앱이 읽는 형식 그대로다
        info = parse_feed(doc, "2.0.0", platform=plat)
        assert info is not None and info.installer_url == expect
    assert "서명 없음" in third.stdout or "서명" in third.stdout
    # 다른 버전의 --merge 파일은 무시하고 새로 만든다
    other = _tool("--version", "2.2.0", "--mac-arm64", str(arm), "--mac-arm64-url", ZIP_ARM, "--merge", str(out), "--out", str(out))
    assert other.returncode == 0 and "무시" in other.stderr
    assert list(json.loads(out.read_text(encoding="utf-8"))["installers"]) == [ARM]
    # 잘못된 입력
    assert _tool("--mac-x86_64", str(arm), "--mac-x86_64-url", ZIP_ARM, "--out", str(out)).returncode == 2  # Intel 옵션은 없다
    assert _tool("--mac-arm64", str(arm), "--out", str(out)).returncode == 2  # 주소 없음
    assert _tool("--mac-arm64", str(tmp_path / "none.zip"), "--mac-arm64-url", ZIP_ARM, "--out", str(out)).returncode == 1
    assert _tool("--mac-arm64", str(arm), "--mac-arm64-url", "http://x.test/a.zip", "--out", str(out)).returncode == 1
    assert _tool("--out", str(out)).returncode == 2


# ---------------------------------------------------------------- 가짜 .app
def make_app_zip(path: Path, *, version: str = "2.1.0", files: dict[str, bytes] | None = None, top: str = MAC_APP_NAME) -> Path:
    """RealEstateShorts.app 트리를 담은 zip (ditto -c -k --keepParent 와 같은 모양: 맨 위가 .app 폴더)"""
    members = files or {
        f"{top}/Contents/MacOS/RealEstateShorts": b"#!/bin/sh\necho new\n",
        f"{top}/Contents/Info.plist": f"<plist>{version}</plist>".encode(),
        f"{top}/Contents/Resources/public/favicon.svg": b"<svg/>",
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFREG | (0o755 if "MacOS/" in name else 0o644)) << 16
            z.writestr(info, data)
    return path


def make_installed_app(where: Path, marker: str = "old") -> Path:
    app = where / MAC_APP_NAME
    (app / "Contents" / "MacOS").mkdir(parents=True, exist_ok=True)
    (app / "Contents" / "MacOS" / "RealEstateShorts").write_text(marker, encoding="utf-8")
    (app / "Contents" / "Info.plist").write_text(f"<plist>{marker}</plist>", encoding="utf-8")
    return app


class Spawned:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, cmd: list[str], **kw: Any) -> None:
        self.calls.append((cmd, kw))


def test_running_app_bundle_and_install_target_rules(tmp_path: Path) -> None:
    exe = "/Applications/RealEstateShorts.app/Contents/MacOS/RealEstateShorts"
    assert running_app_bundle(exe) == Path("/Applications/RealEstateShorts.app").resolve() or running_app_bundle(exe) is not None
    assert running_app_bundle(exe).name == MAC_APP_NAME  # type: ignore[union-attr]
    assert running_app_bundle("/usr/local/bin/python3") is None
    apps = tmp_path / "Applications"
    apps.mkdir()
    default = apps / MAC_APP_NAME
    mine = tmp_path / "Mine" / "부동산 쇼츠.app" / "Contents" / "MacOS" / "RealEstateShorts"
    # 묶은 앱이 실행 중이면 그 앱 자리 (이름을 바꿔 두었어도)
    assert mac_install_target(frozen=True, executable=str(mine), default_app=default) == mine.parents[2]
    # 격리(AppTranslocation)·디스크 이미지에서 열었다면 응용 프로그램 폴더로 설치한다
    translocated = Path("/private/var/folders/xx/AppTranslocation/ABC/d/RealEstateShorts.app/Contents/MacOS/RealEstateShorts")
    assert mac_install_target(frozen=True, executable=str(translocated), default_app=default) == default
    dmg = Path("/Volumes/부동산 매물 쇼츠 제작기/RealEstateShorts.app/Contents/MacOS/RealEstateShorts")
    assert mac_install_target(frozen=True, executable=str(dmg), default_app=default) == default
    # 소스에서 실행(frozen 아님) 중이면 python 자신의 .app 을 건드리지 않고, 응용 프로그램 폴더의 앱이 있을 때만 쓴다
    py_app = "/Library/Frameworks/Python.framework/Versions/3.13/Resources/Python.app/Contents/MacOS/Python"
    with pytest.raises(UpdateError, match="설치된 앱"):
        mac_install_target(frozen=False, executable=py_app, default_app=default)
    make_installed_app(apps)
    assert mac_install_target(frozen=False, executable=py_app, default_app=default) == default


# ---------------------------------------------------------------- zip 풀기
def test_extract_zip_with_python_fallback_keeps_tree_and_blocks_escapes(tmp_path: Path) -> None:
    z = make_app_zip(tmp_path / "a.zip")
    dest = tmp_path / "out"
    dest.mkdir()
    extract_app_zip(z, dest, which=lambda _n: None)
    assert (dest / MAC_APP_NAME / "Contents" / "MacOS" / "RealEstateShorts").read_bytes().startswith(b"#!/bin/sh")
    if sys.platform != "win32":
        assert os.access(dest / MAC_APP_NAME / "Contents" / "MacOS" / "RealEstateShorts", os.X_OK)  # 실행 권한 보존
    evil = make_app_zip(tmp_path / "evil.zip", files={"../escape.txt": b"x", f"{MAC_APP_NAME}/a": b"y"})
    with pytest.raises(UpdateError, match="안전하지 않은 경로"):
        extract_app_zip(evil, dest, which=lambda _n: None)
    assert not (tmp_path / "escape.txt").exists()
    absolute = make_app_zip(tmp_path / "abs.zip", files={"/etc/passwd": b"x"})
    with pytest.raises(UpdateError, match="안전하지 않은 경로"):
        extract_app_zip(absolute, dest, which=lambda _n: None)
    (tmp_path / "bad.zip").write_bytes(b"not a zip")
    with pytest.raises(UpdateError, match="손상"):
        extract_app_zip(tmp_path / "bad.zip", dest, which=lambda _n: None)


def test_extract_zip_rejects_symlink_pointing_outside(tmp_path: Path) -> None:
    z = tmp_path / "link.zip"
    with zipfile.ZipFile(z, "w") as zf:
        info = zipfile.ZipInfo(f"{MAC_APP_NAME}/Contents/Frameworks/evil")
        info.external_attr = (stat.S_IFLNK | 0o755) << 16
        zf.writestr(info, "../../../../../../etc")
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(UpdateError, match="앱 밖을 가리키는 링크"):
        extract_app_zip(z, dest, which=lambda _n: None)


def test_extract_zip_uses_ditto_when_available(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def fake_run(argv: list[str], **_k: Any) -> Any:
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0)

    extract_app_zip(tmp_path / "a.zip", tmp_path / "d", run=fake_run, which=lambda n: f"/usr/bin/{n}")
    assert calls == [["/usr/bin/ditto", "-x", "-k", str(tmp_path / "a.zip"), str(tmp_path / "d")]]

    def boom(argv: list[str], **_k: Any) -> Any:
        raise subprocess.CalledProcessError(1, argv)

    with pytest.raises(UpdateError, match="풀지 못했습니다"):
        extract_app_zip(tmp_path / "a.zip", tmp_path / "d", run=boom, which=lambda n: f"/usr/bin/{n}")


def test_copy_app_from_dmg_mounts_copies_and_always_detaches(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def fake_run(argv: list[str], **_k: Any) -> Any:
        calls.append(argv)
        if argv[:2] == ["hdiutil", "attach"]:
            mount = Path(argv[argv.index("-mountpoint") + 1])
            make_installed_app(mount, "from-dmg")
        return subprocess.CompletedProcess(argv, 0)

    dest = tmp_path / "stage"
    dest.mkdir()
    copy_app_from_dmg(tmp_path / "x.dmg", dest, run=fake_run)
    kinds = [c[:2] for c in calls]
    assert kinds == [["hdiutil", "attach"], ["ditto", str(dest / "dmg-mount" / MAC_APP_NAME)], ["hdiutil", "detach"]]
    assert "-readonly" in calls[0] and "-nobrowse" in calls[0]

    def empty_dmg(argv: list[str], **_k: Any) -> Any:
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0)

    calls.clear()
    shutil.rmtree(dest / "dmg-mount", ignore_errors=True)
    with pytest.raises(UpdateError, match="이 없습니다"):
        copy_app_from_dmg(tmp_path / "x.dmg", dest, run=empty_dmg)
    assert calls[-1][:2] == ["hdiutil", "detach"]  # 실패해도 디스크 이미지를 뗀다


# ---------------------------------------------------------------- launch_installer (macOS)
def mac_launch(zip_path: Path, tmp_path: Path, **over: Any) -> tuple[Spawned, Path, Path]:
    apps = tmp_path / "Applications"
    apps.mkdir(exist_ok=True)
    target = make_installed_app(apps)
    exe = target / "Contents" / "MacOS" / "RealEstateShorts"
    spawned = Spawned()
    kw: dict[str, Any] = {
        "popen": spawned,
        "platform": "darwin",
        "which": lambda _n: None,
        "executable": str(exe),
        "frozen": True,
        "pid": 4242,
        "log_file": tmp_path / "Logs" / "update.log",
        "default_app": apps / MAC_APP_NAME,
    }
    kw.update(over)
    launch_installer(zip_path, **kw)
    return spawned, target, tmp_path / "Logs" / "update.log"


def test_launch_installer_mac_stages_new_app_and_spawns_detached_helper(tmp_path: Path) -> None:
    updates = tmp_path / "updates"
    updates.mkdir()
    z = make_app_zip(updates / "RealEstateShorts-Setup-2.1.0.zip")
    spawned, target, log = mac_launch(z, tmp_path)
    cmd, kw = spawned.calls[0]
    assert cmd[0] == "/bin/sh" and cmd[2] == "4242"
    script, new_app, target_arg, stage, log_arg = Path(cmd[1]), Path(cmd[3]), Path(cmd[4]), Path(cmd[5]), Path(cmd[6])
    assert target_arg == target and log_arg == log and stage.parent == updates and stage.name.startswith("stage-")
    assert new_app == stage / MAC_APP_NAME and (new_app / "Contents" / "MacOS" / "RealEstateShorts").is_file()
    assert script == stage / "apply-update.sh" and script.read_bytes().startswith(b"#!/bin/sh\n") and b"\r" not in script.read_bytes()
    assert kw["start_new_session"] is True and kw["close_fds"] is True and kw["stdin"] == subprocess.DEVNULL  # 이 프로그램이 끝나도 살아남는다
    assert (target / "Contents" / "Info.plist").read_text(encoding="utf-8") == "<plist>old</plist>"  # 교체는 도우미가 종료 뒤에 한다


def test_launch_installer_mac_refuses_bad_archives_and_cleans_stage(tmp_path: Path) -> None:
    updates = tmp_path / "updates"
    updates.mkdir()
    wrong_name = make_app_zip(updates / "RealEstateShorts-Setup-2.1.0.zip", top="Other.app")
    with pytest.raises(UpdateError, match="올바른 RealEstateShorts.app"):
        mac_launch(wrong_name, tmp_path)
    no_exe = make_app_zip(updates / "RealEstateShorts-Setup-2.1.1.zip", files={f"{MAC_APP_NAME}/Contents/Info.plist": b"x"})
    with pytest.raises(UpdateError, match="올바른 RealEstateShorts.app"):
        mac_launch(no_exe, tmp_path)
    assert [p.name for p in updates.iterdir() if p.name.startswith("stage-")] == []  # 실패한 풀기는 남기지 않는다
    with pytest.raises(UpdateError, match="찾을 수 없습니다"):
        mac_launch(updates / "missing.zip", tmp_path)
    (updates / "a.pkg").write_bytes(b"x")
    with pytest.raises(UpdateError, match="찾을 수 없습니다"):
        mac_launch(updates / "a.pkg", tmp_path)


def test_launch_installer_mac_reports_spawn_failure_and_unwritable_target(tmp_path: Path) -> None:
    updates = tmp_path / "updates"
    updates.mkdir()
    z = make_app_zip(updates / "RealEstateShorts-Setup-2.1.0.zip")

    def fail(*_a: Any, **_k: Any) -> None:
        raise OSError(13, "권한 없음")

    with pytest.raises(UpdateError, match="업데이트 도우미를 실행하지 못했습니다"):
        mac_launch(z, tmp_path, popen=fail)
    assert [p for p in updates.iterdir() if p.name.startswith("stage-")] == []
    orig = os.access
    try:
        os.access = lambda p, mode, **k: False if Path(p).name == "Applications" else orig(p, mode, **k)  # type: ignore[assignment]
        with pytest.raises(UpdateError, match="쓸 권한이 없어"):
            mac_launch(z, tmp_path)
    finally:
        os.access = orig  # type: ignore[assignment]


def test_launch_installer_mac_from_dmg_and_other_platforms(tmp_path: Path) -> None:
    updates = tmp_path / "updates"
    updates.mkdir()
    dmg = updates / "RealEstateShorts-Setup-2.1.0.dmg"
    dmg.write_bytes(b"dmg")

    def fake_run(argv: list[str], **_k: Any) -> Any:
        if argv[:2] == ["hdiutil", "attach"]:
            mount = Path(argv[argv.index("-mountpoint") + 1])
            app = mount / MAC_APP_NAME / "Contents" / "MacOS"
            app.mkdir(parents=True)
            (app / "RealEstateShorts").write_text("new", encoding="utf-8")
        elif argv[0] == "ditto":
            shutil.copytree(argv[1], argv[2])
        return subprocess.CompletedProcess(argv, 0)

    spawned, _target, _log = mac_launch(dmg, tmp_path, run=fake_run)
    assert (Path(spawned.calls[0][0][3]) / "Contents" / "MacOS" / "RealEstateShorts").read_text(encoding="utf-8") == "new"
    with pytest.raises(UpdateError, match="Windows"):
        launch_installer(dmg, platform="linux")  # 자동 설치는 Windows·macOS 만
    with pytest.raises(UpdateError, match="찾을 수 없습니다"):
        launch_installer(dmg, platform="win32")  # .dmg 는 Windows 용이 아니다


# ---------------------------------------------------------------- 셸 도우미 (실제 sh 로 실행)
BASH = _find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="bash 가 없으면 건너뜀")


def _stub_env(tmp_path: Path, *, fail_mv: bool = False, fail_copy: bool = False) -> dict[str, str]:
    """open·xattr·ditto(와 필요하면 실패하는 mv·cp)를 셸 함수로 흉내 낸다 (BASH_ENV 로 불러오므로 PATH 순서나 운영체제와 무관하다)"""
    events = (tmp_path / "events.log").as_posix()
    lines = [
        f'open() {{ echo "open $*" >> "{events}"; }}',
        f'xattr() {{ echo "xattr $*" >> "{events}"; }}',
        "ditto() { " + ("return 1" if fail_copy else 'command cp -R "$1" "$2"') + "; }",
    ]
    if fail_copy:
        lines.append("cp() { return 1; }")
    if fail_mv:
        lines.append(f'mv() {{ case "$*" in *update-new*) echo "mv-failed $*" >> "{events}"; return 1;; esac; command mv "$@"; }}')
    rc = tmp_path / "bash_env.sh"
    rc.write_bytes(("\n".join(lines) + "\n").encode())
    return {**os.environ, "BASH_ENV": rc.as_posix()}


def run_helper(tmp_path: Path, *, fail_mv: bool = False, fail_copy: bool = False, pid: str = "999999") -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    assert BASH is not None
    apps = tmp_path / "Applications"
    apps.mkdir(exist_ok=True)
    target = make_installed_app(apps, "old")
    stage = tmp_path / "updates" / "stage-test"
    new_app = make_installed_app(stage, "new")
    script = stage / "apply-update.sh"
    script.write_bytes(updater.MAC_UPDATE_SCRIPT.encode("utf-8"))
    log = tmp_path / "Logs" / "update.log"
    log.parent.mkdir(exist_ok=True)
    env = _stub_env(tmp_path, fail_mv=fail_mv, fail_copy=fail_copy)
    r = subprocess.run(
        [BASH, script.as_posix(), pid, new_app.as_posix(), target.as_posix(), stage.as_posix(), log.as_posix()],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    return r, target, log


def _events(tmp_path: Path) -> str:
    p = tmp_path / "events.log"
    return p.read_text(encoding="utf-8") if p.exists() else ""


@needs_bash
def test_helper_script_replaces_app_removes_quarantine_and_relaunches(tmp_path: Path) -> None:
    r, target, log = run_helper(tmp_path)
    assert r.returncode == 0, r.stderr
    assert (target / "Contents" / "Info.plist").read_text(encoding="utf-8") == "<plist>new</plist>"
    leftovers = [p.name for p in target.parent.iterdir()]
    assert leftovers == [MAC_APP_NAME]  # 백업·임시 복사본이 남지 않는다
    events = _events(tmp_path)
    assert f"xattr -dr com.apple.quarantine {target.as_posix()}" in events and f"open {target.as_posix()}" in events
    assert events.index("xattr") < events.index("open")
    assert "업데이트 완료" in log.read_text(encoding="utf-8")
    assert not (tmp_path / "updates" / "stage-test").exists()  # 작업 폴더도 지운다


@needs_bash
def test_helper_script_restores_old_app_when_move_fails(tmp_path: Path) -> None:
    r, target, log = run_helper(tmp_path, fail_mv=True)
    assert r.returncode == 1
    assert (target / "Contents" / "Info.plist").read_text(encoding="utf-8") == "<plist>old</plist>"  # 이전 버전으로 되돌렸다
    assert [p.name for p in target.parent.iterdir()] == [MAC_APP_NAME]
    text = log.read_text(encoding="utf-8")
    assert "이전 버전으로 되돌립니다" in text and "업데이트 실패" in text
    assert f"open {target.as_posix()}" in _events(tmp_path)  # 이전 앱을 다시 연다
    assert "xattr" not in _events(tmp_path)


@needs_bash
def test_helper_script_keeps_old_app_when_copy_fails(tmp_path: Path) -> None:
    r, target, log = run_helper(tmp_path, fail_copy=True)
    assert r.returncode == 1
    assert (target / "Contents" / "Info.plist").read_text(encoding="utf-8") == "<plist>old</plist>"
    assert [p.name for p in target.parent.iterdir()] == [MAC_APP_NAME]
    assert "새 앱을 복사하지 못했습니다" in log.read_text(encoding="utf-8")
    assert f"open {target.as_posix()}" in _events(tmp_path)


@needs_bash
@pytest.mark.skipif(sys.platform == "win32", reason="Windows 의 bash 는 윈도우 프로세스 번호를 kill -0 으로 확인하지 못한다")
def test_helper_script_waits_for_the_app_to_exit(tmp_path: Path) -> None:
    import threading
    import time

    sleeper = subprocess.Popen(["sleep", "2"])
    # 끝난 자식 프로세스를 바로 회수해야 kill -0 이 실패한다 (회수 전에는 좀비로 남아 계속 '살아 있는' 것처럼 보인다)
    threading.Thread(target=sleeper.wait, daemon=True).start()
    try:
        t0 = time.monotonic()
        r, target, _log = run_helper(tmp_path, pid=str(sleeper.pid))
        assert r.returncode == 0, r.stderr
        assert time.monotonic() - t0 >= 1.0  # 기존 프로세스가 끝날 때까지 기다렸다가 교체한다
        assert (target / "Contents" / "Info.plist").read_text(encoding="utf-8") == "<plist>new</plist>"
    finally:
        sleeper.kill()
        sleeper.wait()


def test_helper_script_has_unix_line_endings_and_required_steps() -> None:
    s = updater.MAC_UPDATE_SCRIPT
    assert "\r" not in s and s.startswith("#!/bin/sh\n")
    for needle in ("kill -0", "ditto", "xattr -dr com.apple.quarantine", 'open "$target"', 'mv "$target" "$backup"', 'mv "$stage" "$target"', "rm -rf"):
        assert needle in s, needle


# ---------------------------------------------------------------- UpdateService (macOS)
class Clock:
    def __call__(self) -> Any:
        from datetime import UTC, datetime

        return datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


def mac_feed(payload: bytes) -> tuple[Any, dict[str, Any]]:
    sha = hashlib.sha256(payload).hexdigest()
    doc = {"version": "2.1.0", "notes": ["Mac"], "installers": {ARM: {"url": ZIP_ARM, "sha256": sha, "size": len(payload)}}}

    def handler(req: httpx.Request) -> httpx.Response:
        if str(req.url) == "https://example.test/version.json":
            return httpx.Response(200, json=doc)
        if str(req.url) == ZIP_ARM:
            return httpx.Response(200, content=payload, headers={"content-length": str(len(payload))})
        return httpx.Response(404)

    return client_fetch(httpx.AsyncClient(transport=httpx.MockTransport(handler))), doc


async def test_service_on_mac_downloads_zip_verifies_and_launches(tmp_path: Path) -> None:
    payload = make_app_zip(tmp_path / "src.zip").read_bytes()
    fetch, _doc = mac_feed(payload)
    launched: list[Path] = []
    stopped: list[bool] = []
    svc = UpdateService(
        current_version="2.0.0",
        url="https://example.test/version.json",
        data_dir=tmp_path / "data",
        fetch=fetch,
        now=Clock(),
        launch=launched.append,
        shutdown=lambda: stopped.append(True),
        platform="darwin-arm64",
    )
    found = await svc.check()
    assert found is not None and found.platform == ARM and found.file_ext == ".zip"
    path = await svc.download()
    assert path == tmp_path / "data" / "updates" / "RealEstateShorts-Setup-2.1.0.zip" and path.read_bytes() == payload
    path.write_bytes(payload + b"tampered")  # 확인을 기다리는 동안 바뀐 경우
    with pytest.raises(UpdateError, match="SHA-256"):
        await svc.install(path)
    assert launched == [] and stopped == []
    path = await svc.download()
    await svc.install(path)
    assert launched == [path] and stopped == [True]
    # 다시 시작해도 Mac 용 정보를 이어받는다. 다른 CPU 의 상태 파일은 쓰지 않는다
    again = UpdateService(current_version="2.0.0", url="https://example.test/version.json", data_dir=tmp_path / "data", platform="darwin-arm64")
    assert again.available is not None and again.available.installer_url == ZIP_ARM and again.available.file_ext == ".zip"
    other_cpu = UpdateService(current_version="2.0.0", url="https://example.test/version.json", data_dir=tmp_path / "data", platform="darwin-x86_64")
    assert other_cpu.available is None
    windows = UpdateService(current_version="2.0.0", url="https://example.test/version.json", data_dir=tmp_path / "data", platform="win32")
    assert windows.available is None


async def test_service_download_clears_previous_files_and_stage_dirs(tmp_path: Path) -> None:
    payload = b"zipbytes"
    fetch, _doc = mac_feed(payload)
    svc = UpdateService(
        current_version="2.0.0", url="https://example.test/version.json", data_dir=tmp_path, fetch=fetch, now=Clock(), platform="darwin-arm64"
    )
    await svc.check()
    updates = tmp_path / "updates"
    (updates / "stage-old" / "RealEstateShorts.app").mkdir(parents=True)
    (updates / "RealEstateShorts-Setup-2.0.5.dmg").write_bytes(b"old")
    (updates / "RealEstateShorts-Setup-2.0.5.exe.part").write_bytes(b"old")
    await svc.download()
    assert sorted(p.name for p in updates.iterdir()) == ["RealEstateShorts-Setup-2.1.0.zip"]


async def test_mac_download_checks_signature_like_windows(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    payload = b"zip-payload" * 10
    sha = hashlib.sha256(payload).hexdigest()
    key = Ed25519PrivateKey.generate()
    pub = updater.public_key_b64(key)

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=payload)

    fetch = client_fetch(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    base = UpdateInfo("2.1.0", (), ZIP_ARM, sha, len(payload), None, None, False, ARM, ".zip")
    with pytest.raises(UpdateError, match="서명이 없어"):
        await download_installer(base, tmp_path, fetch=fetch, public_key=pub)
    bad = UpdateInfo("2.1.0", (), ZIP_ARM, sha, len(payload), updater.sign_sha256(Ed25519PrivateKey.generate(), sha), None, False, ARM, ".zip")
    with pytest.raises(UpdateError, match="서명이 올바르지 않아"):
        await download_installer(bad, tmp_path, fetch=fetch, public_key=pub)
    assert list(tmp_path.iterdir()) == []
    good = UpdateInfo("2.1.0", (), ZIP_ARM, sha, len(payload), updater.sign_sha256(key, sha), None, False, ARM, ".zip")
    assert (await download_installer(good, tmp_path, fetch=fetch, public_key=pub)).name == "RealEstateShorts-Setup-2.1.0.zip"
