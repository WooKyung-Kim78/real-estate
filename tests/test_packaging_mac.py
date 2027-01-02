"""macOS 설치판 패키징 파일 시험. Mac 이 없어도 Windows·Linux·macOS 어디서든 통과하는 정적 검사다 (실제 빌드는 CI 의 build-mac.yml 이 한다)."""

from __future__ import annotations

import ast
import importlib.util
import plistlib
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "packaging"
WORKFLOWS = ROOT / ".github" / "workflows"

SHELL_SCRIPTS = [ROOT / "설치.command", ROOT / "실행.command", PKG / "build-mac.sh"]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _version() -> str:
    spec = importlib.util.spec_from_file_location("re_version", ROOT / "realestate" / "version.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.__version__


def _find_bash() -> str | None:
    """WSL 의 System32\\bash.exe 는 배포판이 없으면 쓸 수 없으므로 실제로 실행해 보고 고른다."""
    candidates = [r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe", shutil.which("bash")]
    for c in candidates:
        if not c or not Path(c).exists():
            continue
        try:
            r = subprocess.run([c, "-c", "echo ok"], capture_output=True, timeout=30, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0 and r.stdout.strip() == b"ok":
            return c
    return None


# ---------------------------------------------------------------- PyInstaller 설정
def test_mac_spec_is_valid_python_with_required_settings() -> None:
    src = _read(PKG / "realestate-mac.spec")
    ast.parse(src)  # PyInstaller 전역(Analysis 등)을 쓰므로 실행하지 않고 문법만 본다
    for needle in (
        "kr.realestate.shorts",
        "RealEstateShorts.app",
        "console=False",
        "BUNDLE(",
        "COLLECT(",
        '"12.0"',
        '"LSMinimumSystemVersion"',
        '"NSHighResolutionCapable": True',
        '"LSUIElement": False',
        '"CFBundleShortVersionString": __version__',
        '"CFBundleVersion": __version__',
        '"CFBundleDisplayName"',
        "부동산 매물 쇼츠 제작기",
        "imageio_ffmpeg",
        "pypac",
        "truststore",
        "dukpy",
        "certifi",
        "copy_metadata",
        "collect_data_files",
        "platform.machine()",
        "Apple 실리콘(M1 이상)만 지원합니다",
        'target_arch="arm64"',
        "CODESIGN_IDENTITY",
        "entitlements.plist",
        "app.icns",
    ):
        assert needle in src, needle
    assert "realestate" in src and "version.py" in src  # 버전은 realestate/version.py 에서 읽는다
    assert not re.search(r'__version__\s*=\s*"\d', src)  # 버전 숫자를 복사해 두지 않는다
    assert "TARGET_ARCH" not in src and "x86_64" not in src and "universal2" not in src  # arm64 전용


def test_mac_spec_mirrors_windows_spec_collections() -> None:
    win = _read(PKG / "realestate.spec")
    mac = _read(PKG / "realestate-mac.spec")
    for line in win.splitlines():
        s = line.strip()
        if s.startswith(("hiddenimports +=", "datas += collect_data_files", "excludes=")):
            assert s in mac, s


def test_entitlements_plist_is_valid() -> None:
    data = plistlib.loads((PKG / "entitlements.plist").read_bytes())
    assert data["com.apple.security.cs.allow-unsigned-executable-memory"] is True
    assert data["com.apple.security.cs.disable-library-validation"] is True
    assert all(k.startswith("com.apple.security.") for k in data)


# ---------------------------------------------------------------- 쉘 스크립트
@pytest.mark.parametrize("path", SHELL_SCRIPTS, ids=lambda p: p.name)
def test_shell_scripts_have_lf_and_shebang(path: Path) -> None:
    raw = path.read_bytes()
    assert b"\r" not in raw, "CRLF 가 있으면 macOS 에서 실행되지 않는다"
    assert raw.startswith(b"#!/usr/bin/env bash\n")
    assert not raw.startswith(b"\xef\xbb\xbf")
    raw.decode("utf-8")


@pytest.mark.parametrize("path", SHELL_SCRIPTS, ids=lambda p: p.name)
def test_shell_scripts_avoid_bash4_features(path: Path) -> None:
    """macOS 기본 bash 는 3.2 라서 mapfile, ${var,,}, 연관 배열 등을 쓰면 안 된다."""
    src = _read(path)
    assert "mapfile" not in src and "readarray" not in src
    assert "declare -A" not in src
    assert not re.search(r"\$\{[A-Za-z_]+(,,|\^\^)\}", src)


@pytest.mark.parametrize("path", SHELL_SCRIPTS, ids=lambda p: p.name)
def test_shell_scripts_pass_bash_syntax_check(path: Path) -> None:
    bash = _find_bash()
    if bash is None:
        pytest.skip("사용할 수 있는 bash 가 없다")
    r = subprocess.run([bash, "-n"], input=path.read_bytes(), capture_output=True, timeout=60, check=False)  # 경로 변환을 피하려고 표준 입력으로 준다
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")


def test_install_command_contents() -> None:
    src = _read(ROOT / "설치.command")
    for needle in (
        "set -u",
        'cd "$(dirname "$0")"',
        "python3.13 python3.12 python3.11 python3",
        "/opt/homebrew/bin/",
        "/usr/local/bin/",
        "/Library/Frameworks/Python.framework/Versions/*/bin/python3",
        "sys.version_info >= (3, 11)",
        "brew install python@3.13",
        "https://www.python.org/downloads/",
        "-m venv .venv",
        "pip install --upgrade pip",
        "pip install -e .",
        ".env.example",
        "실행.command",
        "read -r -p",
        "[ -t 0 ]",
        "chmod +x 설치.command 실행.command",
    ):
        assert needle in src, needle
    assert src.index("[ -f \".env\" ]") < src.index('cp ".env.example" ".env"')  # 이미 있는 .env 는 덮어쓰지 않는다


def test_run_command_contents() -> None:
    src = _read(ROOT / "실행.command")
    for needle in (
        'cd "$(dirname "$0")"',
        ".venv/bin/python",
        "import realestate, nicegui, uvicorn",
        "설치.command",
        'exec .venv/bin/python -m realestate "$@"',
        "Ctrl+C",
        "chmod +x 설치.command 실행.command",
    ):
        assert needle in src, needle


def test_build_mac_script_contents() -> None:
    src = _read(PKG / "build-mac.sh")
    for needle in (
        "set -euo pipefail",
        "Darwin",
        "ALLOW_NON_DARWIN",
        "realestate.version",
        'pip install -e ".[build]"',
        "imageio_ffmpeg",
        "lipo -archs",
        "public/fonts",
        "make_icon.py build/app.icns",
        "PyInstaller packaging/realestate-mac.spec --noconfirm --clean --distpath dist --workpath build/pyi",
        "Contents/MacOS/RealEstateShorts",
        "codesign --force --deep --sign -",
        "codesign --verify --deep --strict",
        "CODESIGN_IDENTITY",
        "--options runtime",
        "packaging/entitlements.plist",
        "notarytool",
        "NOTARY_PROFILE",
        "APPLE_ID",
        "APPLE_TEAM_ID",
        "APPLE_APP_PASSWORD",
        "stapler staple",
        "ditto -c -k --keepParent",
        "hdiutil create",
        "-format UDZO",
        "부동산 매물 쇼츠 제작기",
        'ln -s /Applications',
        "shasum -a 256",
        "INSTALLER_URL_BASE",
        "ZIP_URL",
        "UPDATE_PRIVATE_KEY_FILE",
        "tools/make_version_json.py",
        "--merge dist/version.json",
        "RealEstateShorts-$VERSION-mac-$ARCH.zip",
        "RealEstateShorts-$VERSION-mac-$ARCH.dmg",
        "xattr -dr com.apple.quarantine",
        "store-credentials",
    ):
        assert needle in src, needle
    # 공증 zip 은 staple 전에, 배포용 zip 은 staple 뒤에 만든다
    assert src.index("stapler staple") < src.index('ditto -c -k --keepParent "$APP" "$ZIP"')
    # Apple 실리콘(arm64) 전용: 다른 아키텍처 선택지는 없고, 빌드 작업 전에 거부한다
    assert "TARGET_ARCH" not in src and "x86_64" not in src and "universal2" not in src
    assert 'ARCH="arm64"' in src and "Apple 실리콘(M1 이상)만 지원합니다" in src
    assert src.index("Apple 실리콘(M1 이상)만 지원합니다") < src.index("pip install")


def test_build_mac_script_refuses_non_darwin_before_doing_work() -> None:
    bash = _find_bash()
    if bash is None:
        pytest.skip("사용할 수 있는 bash 가 없다")
    uname = subprocess.run([bash, "-c", "uname -s"], capture_output=True, timeout=30, check=False).stdout.strip()
    if uname == b"Darwin":
        pytest.skip("macOS 에서는 실제 빌드가 시작된다")
    r = subprocess.run([bash, "-s"], input=_read(PKG / "build-mac.sh").encode("utf-8"), capture_output=True, timeout=60, check=False, cwd=ROOT)
    assert r.returncode == 1
    assert "macOS" in r.stderr.decode("utf-8", "replace")


# ---------------------------------------------------------------- .gitattributes
def test_gitattributes_pins_line_endings() -> None:
    rules = {}
    for line in _read(ROOT / ".gitattributes").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            pattern, *attrs = line.split()
            rules[pattern] = attrs
    assert rules["*.sh"] == ["text", "eol=lf"]
    assert rules["*.command"] == ["text", "eol=lf"]
    assert rules["*.plist"] == ["text", "eol=lf"]
    assert rules["*.yml"] == ["text", "eol=lf"]
    assert rules["*.spec"] == ["text", "eol=lf"]
    assert rules["*.bat"] == ["text", "eol=crlf"]
    assert rules["*.icns"] == ["binary"]
    assert "*" not in rules  # 전체에 text=auto 를 걸지 않는다


# ---------------------------------------------------------------- 워크플로
def test_build_mac_workflow_text() -> None:
    src = _read(WORKFLOWS / "build-mac.yml")
    assert src.startswith("name: build-mac\n")
    assert "workflow_dispatch:" in src
    assert "tags:" in src and '"v*"' in src
    assert "pull_request" not in src
    assert "- usingpython" in src  # 브랜치 푸시는 usingpython 의 packaging/ 변경에만 반응한다
    for needle in (
        "macos-15",
        "arch: arm64",
        "fail-fast: false",
        "timeout-minutes: 60",
        "runs-on: ${{ matrix.os }}",
        "actions/checkout@v4",
        "actions/setup-python@v5",
        "python-version: '3.13'",
        'pip install -e ".[dev,build]"',
        "pytest -q -p no:cacheprovider",
        "ruff check .",
        "bash packaging/build-mac.sh",
        "REALESTATE_DATA_DIR",
        "REALESTATE_LOG=stdout",
        "/api/health",
        "/listings",
        "--run-module realestate.cli.render",
        "samples/project-with-compare.json",
        "if: always()",
        "codesign --verify --deep --strict",
        "spctl -a -vv",
        "actions/upload-artifact@v4",
        "RealEstateShorts-mac-${{ matrix.arch }}",
        "if-no-files-found: error",
        "retention-days: 30",
        "softprops/action-gh-release@v2",
        "generate_release_notes: true",
        "needs: build",
        "startsWith(github.ref, 'refs/tags/v')",
        "contents: write",
        "tools/make_version_json.py",
        "--mac-arm64-url",
        "UPDATE_PRIVATE_KEY",
        "realestate.version",
    ):
        assert needle in src, needle
    for gone in ("macos-15-intel", "x86_64", "x86", "Intel"):
        assert gone not in src, gone
    assert src.count("contents: write") == 1  # 쓰기 권한은 release 작업에만 준다


def test_test_workflow_text() -> None:
    src = _read(WORKFLOWS / "test.yml")
    assert src.startswith("name: test\n")
    assert "workflow_dispatch:" in src
    for bad in ("pull_request", "schedule:"):
        assert bad not in src
    for needle in ("ubuntu-latest", "windows-latest", "macos-15", "fail-fast: false", "python-version: '3.13'", "shell: bash", 'pip install -e ".[dev]"'):
        assert needle in src, needle
    assert "python -m pytest -q -p no:cacheprovider" in src and "python -m ruff check ." in src


def _triggers(doc: dict) -> dict:
    return doc.get(True) or doc.get("on") or {}  # PyYAML 은 키 on 을 True 로 읽는다


def test_workflows_parse_with_yaml() -> None:
    yaml = pytest.importorskip("yaml")
    build = yaml.safe_load(_read(WORKFLOWS / "build-mac.yml"))
    assert set(_triggers(build)) == {"workflow_dispatch", "push"}
    assert _triggers(build)["push"] == {
        "branches": ["usingpython"],
        "paths": ["packaging/**", "realestate/**", "tests/**", "pyproject.toml", ".github/workflows/build-mac.yml"],
        "tags": ["v*"],
    }
    assert build["permissions"] == {"contents": "read"}
    job = build["jobs"]["build"]
    assert job["strategy"]["fail-fast"] is False
    assert {(m["os"], m["arch"]) for m in job["strategy"]["matrix"]["include"]} == {("macos-15", "arm64")}
    assert all(isinstance(s, dict) and ("run" in s or "uses" in s) for s in job["steps"])
    release = build["jobs"]["release"]
    assert release["needs"] == "build" and release["permissions"] == {"contents": "write"}
    assert any(str(s.get("uses", "")).startswith("softprops/action-gh-release@v2") for s in release["steps"])

    test = yaml.safe_load(_read(WORKFLOWS / "test.yml"))
    assert set(_triggers(test)) == {"workflow_dispatch", "push"}
    assert test["jobs"]["test"]["strategy"]["matrix"]["os"] == ["ubuntu-latest", "windows-latest", "macos-15"]
    assert test["jobs"]["test"]["strategy"]["fail-fast"] is False
