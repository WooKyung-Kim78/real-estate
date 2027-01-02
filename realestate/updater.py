"""프로그램 업데이트: version.json 확인 → 설치 파일 내려받기(SHA-256·서명 검증) → 설치 프로그램 실행.

프레임워크 비종속이다. 네트워크는 fetch(url) 로 주입한다 (async 컨텍스트 매니저로 httpx.Response 를 돌려주는 함수).
기본 fetch(default_fetch)는 실제 인터넷 연결이고, 시험에서는 httpx.MockTransport 로 만든 client_fetch 를 쓴다.

version.json 형식:
  {"version": "2.1.0", "notes": ["변경 내용"], "minVersion": "2.0.0",
   "installer": {"url": "https://…/Setup-2.1.0.exe", "sha256": "<hex>", "size": 123, "signature": "<base64 ed25519(sha256 hex 문자열)>"},
   "installers": {"win32": {…}, "darwin-arm64": {"url": "https://…/RealEstateShorts-2.1.0-mac-arm64.zip", …}}}
`installer` 는 Windows 용 설치 파일이다(예전 형식, 그대로 지원). `installers` 는 운영체제·CPU 별 파일이며 키는 win32 · darwin-arm64 두 가지뿐이다
(Mac 판은 Apple 실리콘(M1 이상) 전용이며 Intel Mac 용 파일은 없다). 앱은 자기 운영체제 키를 찾고, Windows 는 없으면 `installer` 를 쓴다.
macOS 는 RealEstateShorts.app 을 담은 .zip(자동 업데이트 권장) 또는 .dmg 이다.
minVersion, size, signature 는 선택이다. 현재 버전이 minVersion 보다 낮으면 required(필수 업데이트)로 표시만 한다(자동 설치는 하지 않는다).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import hashlib
import json
import os
import platform as _platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import zipfile
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_private_key

CHECK_INTERVAL = timedelta(hours=12)
FEED_TIMEOUT_SEC = 20.0
MAX_FEED_BYTES = 256 * 1024
MAX_INSTALLER_BYTES = 800 * 1024 * 1024
INSTALLER_ARGS = ("/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS")
STATE_FILE = "update-state.json"
MAC_APP_NAME = "RealEstateShorts.app"
MAC_APP_EXECUTABLE = "RealEstateShorts"
MAC_DEFAULT_APP = Path("/Applications") / MAC_APP_NAME
MAC_EXTRACT_LIMIT = 3 * 1024**3
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_ARCH_NAMES = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64", "amd64": "x86_64", "x64": "x86_64"}
INTEL_MAC_KEY = "darwin-x86_64"
INTEL_MAC_NOTICE = "이 Mac(Intel)용 업데이트 파일은 제공되지 않습니다"
FEED_PLATFORM_KEYS = ("win32", "darwin-arm64")

Fetch = Callable[[str], AbstractAsyncContextManager[httpx.Response]]
Progress = Callable[[int, "int | None"], None]


class UpdateError(Exception):
    """사용자에게 그대로 보여줄 수 있는 한글 메시지를 담은 업데이트 오류"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# ---------------------------------------------------------------- 버전
VersionKey = tuple[int, int, int, int, tuple[tuple[int, Any], ...]]


def parse_version(text: str) -> VersionKey:
    """'2.1.0', 'v2.1', '2.1.0-beta.2' 를 비교 가능한 값으로 바꾼다 (정식판 > 같은 번호의 시험판). 형식이 틀리면 ValueError."""
    m = _VERSION_RE.match(text.strip()) if isinstance(text, str) else None
    if not m:
        raise ValueError(f"버전 형식이 올바르지 않습니다: {text!r}")
    major, minor, patch, pre = int(m[1]), int(m[2]), int(m[3] or 0), m[4]
    if pre is None:
        return (major, minor, patch, 1, ())
    ids = tuple((0, int(p)) if p.isdigit() else (1, p) for p in pre.split("."))
    return (major, minor, patch, 0, ids)


def is_newer(candidate: str, current: str) -> bool:
    return parse_version(candidate) > parse_version(current)


# ---------------------------------------------------------------- 주소 검사
def check_url(url: str, what: str, *, allow_local_http: bool = False) -> str:
    """HTTPS 주소만 받는다 (시험에서만 http://127.0.0.1 허용)."""
    try:
        u = urlsplit(url)
        host = u.hostname
        _ = u.port
    except ValueError:
        host = None
    if not host or u.username or u.password:
        raise UpdateError(f"{what} 주소가 올바르지 않습니다")
    if u.scheme == "https":
        return url
    if allow_local_http and u.scheme == "http" and host in _LOCAL_HOSTS:
        return url
    raise UpdateError(f"{what} 주소는 https:// 로 시작해야 합니다")


# ---------------------------------------------------------------- 네트워크
def client_fetch(client: httpx.AsyncClient) -> Fetch:
    """httpx.AsyncClient 로 fetch 를 만든다 (시험: httpx.AsyncClient(transport=httpx.MockTransport(handler)))"""

    def fetch(url: str) -> AbstractAsyncContextManager[httpx.Response]:
        return client.stream("GET", url, headers={"cache-control": "no-cache"})

    return fetch


@asynccontextmanager
async def default_fetch(url: str) -> AsyncIterator[httpx.Response]:
    """실제 인터넷 연결. Windows 인증서 저장소(truststore)와 시스템 프록시 환경 변수를 따른다. 리디렉션(GitHub Releases)을 따라간다."""
    from realestate.server.ai.network import make_ssl_context

    timeout = httpx.Timeout(30.0, connect=10.0)
    async with (
        httpx.AsyncClient(verify=make_ssl_context({}), follow_redirects=True, timeout=timeout, trust_env=True) as client,
        client.stream("GET", url, headers={"cache-control": "no-cache"}) as res,
    ):
        yield res


def _network_error(e: BaseException) -> UpdateError:
    if isinstance(e, TimeoutError | httpx.TimeoutException):
        return UpdateError("서버 응답이 없습니다. 잠시 뒤 다시 시도하세요")
    return UpdateError("업데이트 서버에 연결하지 못했습니다. 인터넷 연결을 확인하세요")


def _check_final_url(res: httpx.Response, allow_local_http: bool) -> None:
    check_url(str(res.url), "내려받는", allow_local_http=allow_local_http)  # 리디렉션으로 http 로 내려가는 경우를 막는다


# ---------------------------------------------------------------- 운영체제·CPU
def platform_key(platform: str | None = None, machine: str | None = None) -> str:
    """업데이트 파일을 고르는 키: win32 · darwin-arm64 (그 밖에는 sys.platform 그대로, Intel Mac 은 darwin-x86_64).
    이미 'darwin-arm64' 처럼 CPU 가 붙어 있으면 그대로 돌려준다. macOS 에서 Rosetta 로 실행 중이면 실행 중인 빌드의 CPU(x86_64)를 따른다.
    피드에 올릴 수 있는 키는 win32 와 darwin-arm64 뿐이다 (Mac 판은 Apple 실리콘 전용)."""
    plat = (platform or sys.platform).lower()
    if plat.startswith("darwin-"):
        return plat
    if plat in ("win32", "windows"):
        return "win32"
    if plat in ("darwin", "macos"):
        m = (machine or _platform.machine()).lower()
        return f"darwin-{_ARCH_NAMES.get(m, m or 'unknown')}"
    return plat


def platform_label(key: str) -> str:
    if key == "win32":
        return "Windows"
    if key.startswith("darwin"):
        return "Mac (" + (key.partition("-")[2].replace("_", "-") or "공용") + ")"
    return key


def _candidate_keys(key: str) -> list[str]:
    if key == "win32":
        return ["win32", "windows"]
    return [key]


# ---------------------------------------------------------------- 정보
@dataclass(frozen=True)
class UpdateInfo:
    version: str
    notes: tuple[str, ...]
    installer_url: str
    sha256: str
    size: int | None = None
    signature: str | None = None
    min_version: str | None = None
    required: bool = False
    platform: str = "win32"
    file_ext: str = ".exe"

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["notes"] = list(self.notes)
        return d


def _select_installer(doc: dict[str, Any], key: str) -> dict[str, Any]:
    if key == INTEL_MAC_KEY:
        raise UpdateError(INTEL_MAC_NOTICE)
    installers = doc.get("installers")
    legacy = doc.get("installer")
    if isinstance(installers, dict):
        for k in _candidate_keys(key):
            entry = installers.get(k)
            if isinstance(entry, dict):
                return entry
    if key == "win32" and isinstance(legacy, dict):
        return legacy
    if isinstance(installers, dict) and installers or isinstance(legacy, dict):
        raise UpdateError(f"업데이트 정보에 이 컴퓨터({platform_label(key)})용 설치 파일이 없습니다")
    raise UpdateError("업데이트 정보에 설치 파일 항목이 없습니다")


def _installer_ext(url: str, key: str) -> str:
    if key == "win32":
        return ".exe"
    ext = Path(urlsplit(url).path).suffix.lower()
    if key.startswith("darwin") and ext not in (".zip", ".dmg"):
        raise UpdateError("Mac 용 업데이트 파일은 .zip 또는 .dmg 여야 합니다")
    return ext or ".bin"


def parse_feed(doc: Any, current_version: str, *, allow_local_http: bool = False, platform: str | None = None) -> UpdateInfo | None:
    """version.json 문서를 검사한다. 현재 버전보다 새롭지 않으면 None. 새 버전인데 설치 파일 정보가 잘못되면 UpdateError.
    platform(win32 · darwin-arm64 …)을 생략하면 지금 실행 중인 운영체제·CPU 용 파일을 고른다."""
    if not isinstance(doc, dict):
        raise UpdateError("업데이트 정보 형식이 올바르지 않습니다")
    version = doc.get("version")
    if not isinstance(version, str):
        raise UpdateError("업데이트 정보의 버전 형식이 올바르지 않습니다")
    try:
        newer = is_newer(version, current_version)
    except ValueError:
        raise UpdateError("업데이트 정보의 버전 형식이 올바르지 않습니다") from None
    if not newer:
        return None
    key = platform_key(platform)
    inst = _select_installer(doc, key)
    url = inst.get("url")
    if not isinstance(url, str):
        raise UpdateError("업데이트 정보에 설치 파일 주소가 없습니다")
    check_url(url, "설치 파일", allow_local_http=allow_local_http)
    ext = _installer_ext(url, key)
    sha = inst.get("sha256")
    if not isinstance(sha, str) or not _SHA256_RE.match(sha):
        raise UpdateError("업데이트 정보의 SHA-256 값이 올바르지 않습니다")
    size = inst.get("size")
    if size is not None and (isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= MAX_INSTALLER_BYTES):
        raise UpdateError("업데이트 정보의 설치 파일 크기가 올바르지 않습니다")
    signature = inst.get("signature")
    if signature is not None and not isinstance(signature, str):
        raise UpdateError("업데이트 정보의 서명 형식이 올바르지 않습니다")
    notes_raw = doc.get("notes", [])
    notes_list = [notes_raw] if isinstance(notes_raw, str) else notes_raw if isinstance(notes_raw, list) else []
    notes = tuple(n.strip()[:300] for n in notes_list if isinstance(n, str) and n.strip())[:20]
    min_version = doc.get("minVersion")
    required = False
    if min_version is not None:
        try:
            required = isinstance(min_version, str) and parse_version(current_version) < parse_version(min_version)
        except ValueError:
            raise UpdateError("업데이트 정보의 minVersion 형식이 올바르지 않습니다") from None
    return UpdateInfo(
        version=version.strip().lstrip("v"),
        notes=notes,
        installer_url=url,
        sha256=sha.lower(),
        size=size,
        signature=signature or None,
        min_version=min_version if isinstance(min_version, str) else None,
        required=required,
        platform=key,
        file_ext=ext,
    )


async def check_for_update(
    current_version: str, url: str, *, fetch: Fetch, allow_local_http: bool = False, platform: str | None = None
) -> UpdateInfo | None:
    """version.json 을 받아 새 버전이 있으면 UpdateInfo, 없으면 None. 연결·형식 문제는 UpdateError."""
    check_url(url, "업데이트 정보", allow_local_http=allow_local_http)
    buf = bytearray()
    try:
        async with asyncio.timeout(FEED_TIMEOUT_SEC), fetch(url) as res:
            _check_final_url(res, allow_local_http)
            if res.status_code != 200:
                raise UpdateError(f"업데이트 정보를 받지 못했습니다 (HTTP {res.status_code})")
            async for chunk in res.aiter_bytes():
                buf += chunk
                if len(buf) > MAX_FEED_BYTES:
                    raise UpdateError("업데이트 정보가 너무 큽니다")
    except UpdateError:
        raise
    except (httpx.HTTPError, OSError, TimeoutError) as e:
        raise _network_error(e) from e
    try:
        doc = json.loads(bytes(buf).decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        raise UpdateError("업데이트 정보를 읽을 수 없습니다 (JSON 형식 오류)") from None
    return parse_feed(doc, current_version, allow_local_http=allow_local_http, platform=platform)


# ---------------------------------------------------------------- 서명

def load_public_key(b64: str) -> Ed25519PublicKey:
    try:
        return Ed25519PublicKey.from_public_bytes(base64.b64decode(b64.strip(), validate=True))
    except (ValueError, binascii.Error):
        raise UpdateError("앱에 설정된 업데이트 공개 키가 올바르지 않습니다") from None


def verify_signature(sha256_hex: str, signature_b64: str | None, public_key_b64: str) -> None:
    """sha256 16진수 문자열에 대한 Ed25519 서명을 확인한다. 실패하면 UpdateError."""
    key = load_public_key(public_key_b64)
    try:
        sig = base64.b64decode((signature_b64 or "").strip(), validate=True)
        if not sig:
            raise ValueError
        key.verify(sig, sha256_hex.lower().encode("ascii"))
    except (ValueError, binascii.Error, InvalidSignature):
        raise UpdateError("설치 파일의 서명이 올바르지 않아 업데이트를 중단했습니다") from None


def load_private_key(data: bytes) -> Ed25519PrivateKey:
    """PEM(PKCS#8) 또는 원본 32바이트를 base64 로 쓴 비공개 키 파일 내용을 읽는다."""
    text = data.strip()
    if text.startswith(b"-----BEGIN"):
        key = load_pem_private_key(text, password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError("Ed25519 비공개 키가 아닙니다")
        return key
    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(text, validate=True))


def public_key_b64(private: Ed25519PrivateKey) -> str:
    return base64.b64encode(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")


def sign_sha256(private: Ed25519PrivateKey, sha256_hex: str) -> str:
    return base64.b64encode(private.sign(sha256_hex.lower().encode("ascii"))).decode("ascii")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _installer_entry(path: Path, url: str, private_key: Ed25519PrivateKey | None) -> dict[str, Any]:
    digest = sha256_file(path)
    inst: dict[str, Any] = {"url": url, "sha256": digest, "size": path.stat().st_size}
    if private_key is not None:
        inst["signature"] = sign_sha256(private_key, digest)
    return inst


def build_version_document(
    version: str,
    installer: Path,
    url: str,
    notes: list[str],
    *,
    min_version: str | None = None,
    private_key: Ed25519PrivateKey | None = None,
) -> dict[str, Any]:
    """tools/make_version_json.py 가 쓰는 version.json 내용을 만든다 (sha256·크기·서명 포함). Windows 설치 파일 하나짜리(예전 형식)."""
    parse_version(version)
    inst = _installer_entry(installer, url, private_key)
    doc: dict[str, Any] = {"version": version, "notes": notes}
    if min_version:
        parse_version(min_version)
        doc["minVersion"] = min_version
    doc["installer"] = inst
    return doc


def build_multi_version_document(
    version: str,
    artifacts: Mapping[str, tuple[Path, str]],
    notes: list[str],
    *,
    min_version: str | None = None,
    private_key: Ed25519PrivateKey | None = None,
    base: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """운영체제·CPU 별 파일(artifacts: 키 → (파일, https 주소))을 한 version.json 으로 합친다. Windows(win32)가 있으면 예전 `installer` 도 함께 쓴다.
    base 는 이미 만든 같은 버전의 version.json 이며, 그 안의 다른 플랫폼 항목은 그대로 두고 artifacts 의 항목만 바꾼다 (버전이 다르면 무시)."""
    parse_version(version)
    doc: dict[str, Any] = {}
    installers: dict[str, Any] = {}
    if base and base.get("version") == version:
        if isinstance(base.get("installers"), dict):
            installers.update(base["installers"])
        if isinstance(base.get("installer"), dict):
            installers.setdefault("win32", base["installer"])  # 예전 형식의 Windows 항목
        doc = {k: v for k, v in base.items() if k in ("notes", "minVersion")}
    if notes or "notes" not in doc:
        doc["notes"] = list(notes)
    if min_version:
        parse_version(min_version)
        doc["minVersion"] = min_version
    for key, (path, url) in artifacts.items():
        if key not in FEED_PLATFORM_KEYS:
            raise ValueError(f"지원하지 않는 플랫폼 키입니다: {key}")
        installers[key] = _installer_entry(path, url, private_key)
    if not installers:
        raise ValueError("설치 파일이 하나도 없습니다")
    out: dict[str, Any] = {"version": version, "notes": doc["notes"]}
    if "minVersion" in doc:
        out["minVersion"] = doc["minVersion"]
    if "win32" in installers:
        out["installer"] = installers["win32"]
    out["installers"] = installers
    return out


# ---------------------------------------------------------------- 내려받기·설치
def installer_filename(info: UpdateInfo) -> str:
    return f"RealEstateShorts-Setup-{re.sub(r'[^0-9A-Za-z.-]', '_', info.version)}{info.file_ext}"


def verify_installer(path: Path, info: UpdateInfo, public_key: str = "") -> None:
    """파일의 SHA-256(과 공개 키가 설정된 경우 서명)을 확인한다. 실패하면 UpdateError (파일은 지우지 않는다)."""
    if sha256_file(path) != info.sha256:
        raise UpdateError("내려받은 설치 파일의 SHA-256 이 일치하지 않아 업데이트를 중단했습니다")
    if public_key:
        verify_signature(info.sha256, info.signature, public_key)


async def download_installer(
    info: UpdateInfo,
    dest_dir: str | Path,
    *,
    fetch: Fetch,
    on_progress: Progress | None = None,
    public_key: str = "",
    allow_local_http: bool = False,
) -> Path:
    """설치 파일을 dest_dir 에 내려받는다 (.part 로 받은 뒤 검증이 끝나면 이름을 바꾼다). 검증에 실패하면 파일을 지우고 UpdateError."""
    check_url(info.installer_url, "설치 파일", allow_local_http=allow_local_http)
    if public_key:
        load_public_key(public_key)
        if not info.signature:
            raise UpdateError("이 업데이트에는 서명이 없어 설치할 수 없습니다")
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    final = dest / installer_filename(info)
    part = final.with_name(final.name + ".part")
    cap = info.size or MAX_INSTALLER_BYTES
    digest = hashlib.sha256()
    done = 0
    try:
        try:
            async with fetch(info.installer_url) as res:
                _check_final_url(res, allow_local_http)
                if res.status_code != 200:
                    raise UpdateError(f"설치 파일을 받지 못했습니다 (HTTP {res.status_code})")
                declared = res.headers.get("content-length")
                total = info.size or (int(declared) if declared and declared.isdigit() else None)
                if total is not None and total > min(cap, MAX_INSTALLER_BYTES):
                    raise UpdateError("설치 파일이 예상보다 큽니다")
                with part.open("wb") as f:
                    async for chunk in res.aiter_bytes():
                        done += len(chunk)
                        if done > cap:
                            raise UpdateError("설치 파일이 예상보다 커서 내려받기를 중단했습니다")
                        f.write(chunk)
                        digest.update(chunk)
                        if on_progress:
                            on_progress(done, total)
        except (httpx.HTTPError, OSError) as e:
            if isinstance(e, httpx.HTTPError) or not part.exists():
                raise _network_error(e) from e
            raise UpdateError("설치 파일을 저장하지 못했습니다. 디스크 공간과 권한을 확인하세요") from e
        if info.size is not None and done != info.size:
            raise UpdateError("내려받은 설치 파일의 크기가 예상과 달라 업데이트를 중단했습니다")
        if digest.hexdigest() != info.sha256:
            raise UpdateError("내려받은 설치 파일의 SHA-256 이 일치하지 않아 업데이트를 중단했습니다")
        if public_key:
            verify_signature(info.sha256, info.signature, public_key)
        os.replace(part, final)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return final


def launch_installer(
    path: str | Path,
    *,
    popen: Callable[..., Any] = subprocess.Popen,
    platform: str | None = None,
    run: Callable[..., Any] = subprocess.run,
    which: Callable[[str], str | None] = shutil.which,
    executable: str | None = None,
    frozen: bool | None = None,
    pid: int | None = None,
    default_app: Path = MAC_DEFAULT_APP,
    log_file: Path | None = None,
) -> None:
    """설치 프로그램을 이 프로그램과 분리해 실행한다. 호출한 쪽은 바로 종료해 파일 교체를 방해하지 않아야 한다.
    Windows: 설치 프로그램(Inno Setup)을 조용히 실행한다.
    macOS: .zip/.dmg 안의 RealEstateShorts.app 을 풀어 검사한 뒤, 이 프로그램이 끝나기를 기다렸다가 앱을 교체하고 다시 여는 작은 셸 도우미를 띄운다."""
    plat = (platform or sys.platform).lower()
    p = Path(path)
    if plat.startswith(("darwin", "macos")):
        _launch_mac_update(
            p,
            popen=popen,
            run=run,
            which=which,
            executable=executable,
            frozen=getattr(sys, "frozen", False) if frozen is None else frozen,
            pid=os.getpid() if pid is None else pid,
            default_app=default_app,
            log_file=log_file,
        )
        return
    if plat not in ("win32", "windows"):
        raise UpdateError("자동 설치는 Windows 와 macOS 에서만 지원합니다")
    if p.suffix.lower() != ".exe" or not p.is_file():
        raise UpdateError("설치 파일을 찾을 수 없습니다")
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        popen(
            [str(p), *INSTALLER_ARGS],
            creationflags=flags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as e:
        raise UpdateError(f"설치 프로그램을 실행하지 못했습니다: {e.strerror or e}") from e


# ---------------------------------------------------------------- macOS: .app 교체
# 앱이 끝난 뒤 실행되는 셸 도우미. 같은 볼륨 안에서 이름을 바꿔(이전 앱은 백업으로) 교체하고, 실패하면 백업을 되돌린 뒤 이전 앱을 다시 연다.
MAC_UPDATE_SCRIPT = r"""#!/bin/sh
# RealEstateShorts 업데이트 도우미: 프로그램이 끝난 뒤 앱을 교체하고 다시 연다.
# 인자: 1=기존 프로세스 PID  2=새 앱  3=설치 위치(.app)  4=작업 폴더(끝나면 지운다)  5=로그 파일
pid="$1"; new="$2"; target="$3"; work="$4"; log="$5"
note() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >>"$log" 2>/dev/null; }
stage="$target.update-new.$$"
backup="$target.update-old.$$"

abort() {
  note "업데이트 실패: $1"
  rm -rf "$stage"
  if [ -e "$target" ]; then open "$target" >/dev/null 2>&1; fi
  rm -rf "$work"
  exit 1
}

note "업데이트 시작: $new -> $target (pid $pid)"
i=0
while kill -0 "$pid" 2>/dev/null; do
  i=$((i + 1))
  if [ "$i" -gt 240 ]; then
    note "기존 프로세스가 끝나지 않았지만 계속합니다"
    break
  fi
  sleep 0.5
done

rm -rf "$stage" "$backup"
if ! ditto "$new" "$stage" 2>>"$log"; then
  rm -rf "$stage"
  cp -R "$new" "$stage" 2>>"$log" || abort "새 앱을 복사하지 못했습니다"
fi
if [ -e "$target" ]; then
  mv "$target" "$backup" 2>>"$log" || abort "기존 앱을 옮기지 못했습니다"
fi
if ! mv "$stage" "$target" 2>>"$log"; then
  note "새 앱을 제자리에 옮기지 못해 이전 버전으로 되돌립니다"
  rm -rf "$target"
  if [ -e "$backup" ]; then mv "$backup" "$target" 2>>"$log"; fi
  abort "새 앱을 설치하지 못했습니다"
fi
xattr -dr com.apple.quarantine "$target" 2>/dev/null
rm -rf "$backup"
note "업데이트 완료"
rm -rf "$work"
open "$target" >/dev/null 2>&1 || note "앱을 자동으로 열지 못했습니다. 응용 프로그램 폴더에서 직접 여세요"
exit 0
"""


def running_app_bundle(executable: str | os.PathLike[str] | None = None) -> Path | None:
    """실행 파일(…/RealEstateShorts.app/Contents/MacOS/RealEstateShorts)이 들어 있는 .app 폴더. 없으면 None."""
    exe = Path(os.path.abspath(executable or sys.executable))
    for parent in exe.parents:
        if parent.suffix.lower() == ".app":
            return parent
    return None


def mac_install_target(*, frozen: bool, executable: str | None = None, default_app: Path = MAC_DEFAULT_APP) -> Path:
    """교체할 앱 위치: 묶은 앱이 실행 중이면 그 .app (Gatekeeper 격리 경로·디스크 이미지에서 열었다면 응용 프로그램 폴더), 아니면 응용 프로그램 폴더의 앱."""
    bundle = running_app_bundle(executable) if frozen else None
    if bundle is not None and "AppTranslocation" not in bundle.parts and bundle.parts[1:2] != ("Volumes",):
        return bundle
    if default_app.is_dir() or bundle is not None:
        return default_app
    raise UpdateError("설치된 앱(RealEstateShorts.app)에서만 자동으로 업데이트할 수 있습니다. 새 버전 파일을 내려받아 직접 설치하세요")


def _extract_zip_python(zip_path: Path, dest: Path) -> None:
    """ditto 가 없을 때의 대체 풀기: 경로 탈출을 막고, 실행 권한과 폴더 안쪽을 가리키는 심볼릭 링크를 보존한다."""
    root = os.path.abspath(dest)
    try:
        with zipfile.ZipFile(zip_path) as z:
            infos = z.infolist()
            if len(infos) > 200_000 or sum(i.file_size for i in infos) > MAC_EXTRACT_LIMIT:
                raise UpdateError("업데이트 파일이 예상보다 커서 풀지 않았습니다")
            for info in infos:
                parts = [x for x in info.filename.split("/") if x not in ("", ".")]
                if not parts:
                    continue
                if info.filename.startswith("/") or ".." in parts or re.match(r"^[A-Za-z]:", parts[0]):
                    raise UpdateError("업데이트 파일에 안전하지 않은 경로가 있어 풀지 않았습니다")
                out = os.path.join(root, *parts)
                mode = (info.external_attr >> 16) & 0xFFFF
                if info.is_dir():
                    os.makedirs(out, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(out), exist_ok=True)
                if stat.S_ISLNK(mode):
                    link_to = z.read(info).decode("utf-8")
                    resolved = os.path.normpath(os.path.join(os.path.dirname(out), link_to))
                    if os.path.isabs(link_to) or os.path.commonpath([root, resolved]) != root:
                        raise UpdateError("업데이트 파일에 앱 밖을 가리키는 링크가 있어 풀지 않았습니다")
                    os.symlink(link_to, out)
                    continue
                with z.open(info) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if mode:
                    os.chmod(out, stat.S_IMODE(mode) | 0o600)
    except zipfile.BadZipFile:
        raise UpdateError("내려받은 업데이트 파일(zip)이 손상되었습니다") from None
    except (OSError, NotImplementedError, ValueError) as e:
        raise UpdateError(f"업데이트 파일을 풀지 못했습니다: {getattr(e, 'strerror', None) or e}") from e


def extract_app_zip(
    zip_path: Path, dest: Path, *, run: Callable[..., Any] = subprocess.run, which: Callable[[str], str | None] = shutil.which
) -> None:
    """앱이 든 zip 을 dest 에 푼다. macOS 의 ditto 가 있으면 그것으로(심볼릭 링크·권한·확장 속성을 그대로 보존), 없으면 파이썬으로 푼다."""
    ditto = which("ditto")
    if not ditto:
        _extract_zip_python(zip_path, dest)
        return
    try:
        run([ditto, "-x", "-k", str(zip_path), str(dest)], check=True, capture_output=True, timeout=600)
    except (subprocess.SubprocessError, OSError) as e:
        raise UpdateError("업데이트 파일(zip)을 풀지 못했습니다") from e


def copy_app_from_dmg(dmg: Path, dest: Path, *, run: Callable[..., Any] = subprocess.run) -> None:
    """디스크 이미지(.dmg)를 읽기 전용으로 붙여 RealEstateShorts.app 을 dest 로 복사하고 다시 뗀다."""
    mount = dest / "dmg-mount"
    mount.mkdir(parents=True, exist_ok=True)
    attach = ["hdiutil", "attach", "-nobrowse", "-readonly", "-noverify", "-noautoopen", "-mountpoint", str(mount), str(dmg)]
    try:
        run(attach, check=True, capture_output=True, timeout=300)
    except (subprocess.SubprocessError, OSError) as e:
        raise UpdateError("업데이트 파일(dmg)을 열지 못했습니다") from e
    try:
        src = mount / MAC_APP_NAME
        if not src.is_dir():
            raise UpdateError(f"업데이트 파일 안에 {MAC_APP_NAME} 이 없습니다")
        try:
            run(["ditto", str(src), str(dest / MAC_APP_NAME)], check=True, capture_output=True, timeout=600)
        except (subprocess.SubprocessError, OSError) as e:
            raise UpdateError("업데이트 파일(dmg)에서 앱을 복사하지 못했습니다") from e
    finally:
        with contextlib.suppress(subprocess.SubprocessError, OSError):
            run(["hdiutil", "detach", str(mount), "-force"], check=False, capture_output=True, timeout=120)


def _launch_mac_update(
    p: Path,
    *,
    popen: Callable[..., Any],
    run: Callable[..., Any],
    which: Callable[[str], str | None],
    executable: str | None,
    frozen: bool,
    pid: int,
    default_app: Path,
    log_file: Path | None,
) -> None:
    if p.suffix.lower() not in (".zip", ".dmg") or not p.is_file():
        raise UpdateError("설치 파일을 찾을 수 없습니다")
    target = mac_install_target(frozen=frozen, executable=executable, default_app=default_app)
    if not os.access(target.parent, os.W_OK):
        raise UpdateError(f"{target.parent} 폴더에 쓸 권한이 없어 업데이트할 수 없습니다. 앱을 응용 프로그램 폴더로 옮긴 뒤 다시 시도하세요")
    if log_file is None:
        from realestate.paths import log_dir

        log_file = log_dir("darwin") / "update.log"
    stage = p.parent / f"stage-{secrets.token_hex(4)}"
    try:
        stage.mkdir(parents=True)
        if p.suffix.lower() == ".zip":
            extract_app_zip(p, stage, run=run, which=which)
        else:
            copy_app_from_dmg(p, stage, run=run)
        new_app = stage / MAC_APP_NAME
        if not (new_app / "Contents" / "MacOS" / MAC_APP_EXECUTABLE).is_file():
            raise UpdateError(f"업데이트 파일 안에 올바른 {MAC_APP_NAME} 이 없습니다")
        script = stage / "apply-update.sh"
        script.write_bytes(MAC_UPDATE_SCRIPT.encode("utf-8"))
        script.chmod(0o700)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        popen(
            ["/bin/sh", str(script), str(pid), str(new_app), str(target), str(stage), str(log_file)],
            start_new_session=True,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as e:
        shutil.rmtree(stage, ignore_errors=True)
        raise UpdateError(f"업데이트 도우미를 실행하지 못했습니다: {e.strerror or e}") from e
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


# ---------------------------------------------------------------- 서비스 (상태 저장 + 12시간 제한)
def _iso(d: datetime) -> str:
    return d.astimezone(UTC).isoformat(timespec="seconds")


class UpdateService:
    """업데이트 확인 상태를 data 폴더에 저장하며 12시간에 한 번만 확인한다. check() 는 예외를 내지 않고 상태에 오류를 남긴다."""

    def __init__(
        self,
        *,
        current_version: str,
        url: str,
        data_dir: str | Path,
        fetch: Fetch | None = None,
        public_key: str = "",
        now: Callable[[], datetime] | None = None,
        launch: Callable[[Path], None] | None = None,
        shutdown: Callable[[], object] | None = None,
        allow_local_http: bool = False,
        platform: str | None = None,
    ) -> None:
        self.current_version = current_version
        self.url = url.strip()
        self.data_dir = Path(data_dir)
        self.fetch = fetch or default_fetch
        self.public_key = public_key.strip()
        self.now = now or (lambda: datetime.now(UTC))
        self.platform = platform_key(platform)
        self._launch = launch or (lambda p: launch_installer(p, platform=self.platform))
        self._shutdown = shutdown
        self.allow_local_http = allow_local_http
        self.url_error = ""
        if self.url:
            try:
                check_url(self.url, "업데이트 정보", allow_local_http=allow_local_http)
            except UpdateError as e:
                self.url_error = e.message
        self.enabled = bool(self.url) and not self.url_error
        self._lock = asyncio.Lock()
        self._downloading = False
        self._state = self._load()
        self.available: UpdateInfo | None = self._restore_available()

    @property
    def updates_dir(self) -> Path:
        return self.data_dir / "updates"

    # --- 상태 파일 ---
    def _load(self) -> dict[str, Any]:
        try:
            d = json.loads((self.data_dir / STATE_FILE).read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.data_dir / (STATE_FILE + ".tmp")
            tmp.write_text(json.dumps(self._state, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.data_dir / STATE_FILE)
        except OSError:
            pass  # 상태를 저장하지 못해도 앱은 계속 동작한다

    def _restore_available(self) -> UpdateInfo | None:
        """지난 확인에서 찾은 새 버전을 다시 불러온다 (그 사이 업데이트해 이미 최신이면 None)."""
        raw = self._state.get("latest")
        if not self.enabled or not isinstance(raw, dict):
            return None
        key = raw.get("platform") or "win32"  # 플랫폼 항목이 없는 예전 상태 파일은 Windows 용이다
        if key != self.platform:
            return None
        try:
            doc = {
                "version": raw.get("version"),
                "notes": raw.get("notes"),
                "minVersion": raw.get("min_version"),
                "installers": {
                    key: {
                        k: raw.get(f)
                        for k, f in (("url", "installer_url"), ("sha256", "sha256"), ("size", "size"), ("signature", "signature"))
                    }
                },
            }
            return parse_feed(doc, self.current_version, allow_local_http=self.allow_local_http, platform=self.platform)
        except UpdateError:
            return None

    @property
    def last_check_at(self) -> str | None:
        v = self._state.get("lastCheckAt")
        return v if isinstance(v, str) else None

    @property
    def last_error(self) -> str | None:
        v = self._state.get("lastError")
        return v if isinstance(v, str) and v else None

    def due(self) -> bool:
        at = self.last_check_at
        if not at:
            return True
        try:
            return self.now() - datetime.fromisoformat(at) >= CHECK_INTERVAL
        except ValueError:
            return True

    # --- 확인 ---
    async def check(self, *, force: bool = False) -> UpdateInfo | None:
        """새 버전을 확인한다 (force 가 아니면 12시간 안에는 지난 결과를 돌려준다). 오류는 last_error 에 남기고 예외는 내지 않는다."""
        if not self.enabled:
            return None
        async with self._lock:
            if not force and not self.due():
                return self.available
            try:
                info = await check_for_update(
                    self.current_version, self.url, fetch=self.fetch, allow_local_http=self.allow_local_http, platform=self.platform
                )
            except UpdateError as e:
                self._state.update(lastCheckAt=_iso(self.now()), lastError=e.message)
            except Exception as e:  # noqa: BLE001 - 어떤 오류도 앱 시작을 막지 않는다
                self._state.update(lastCheckAt=_iso(self.now()), lastError=f"업데이트 확인 중 오류가 났습니다 ({type(e).__name__})")
            else:
                self.available = info
                self._state.update(lastCheckAt=_iso(self.now()), lastError=None, latest=info.to_json() if info else None)
            self._save()
            return self.available

    async def run_background(self, *, first_delay: float = 5.0, interval: float = CHECK_INTERVAL.total_seconds()) -> None:
        """시작 직후(잠시 뒤)와 이후 12시간마다 확인한다. 앱 종료 때 취소한다."""
        if not self.enabled:
            return
        await asyncio.sleep(first_delay)
        while True:
            await self.check()
            await asyncio.sleep(interval)

    # --- 내려받기·설치 ---
    async def download(self, on_progress: Progress | None = None) -> Path:
        info = self.available
        if info is None:
            raise UpdateError("설치할 새 버전이 없습니다")
        if self._downloading:
            raise UpdateError("이미 내려받는 중입니다")
        d = self.updates_dir
        self._downloading = True
        try:
            if d.is_dir():
                for old in d.glob("RealEstateShorts-Setup-*"):
                    with contextlib.suppress(OSError):
                        old.unlink()
                for old_stage in d.glob("stage-*"):  # 지난 macOS 업데이트에서 풀어 둔 임시 폴더
                    shutil.rmtree(old_stage, ignore_errors=True)
            return await download_installer(
                info, d, fetch=self.fetch, on_progress=on_progress, public_key=self.public_key, allow_local_http=self.allow_local_http
            )
        finally:
            self._downloading = False

    async def install(self, path: Path) -> None:
        """내려받은 파일을 다시 검증한 뒤 설치 프로그램(macOS 는 앱 교체 도우미)을 실행하고, 이 프로그램을 종료한다 (사용자가 확인한 뒤에만 호출한다)."""
        info = self.available
        if info is None or path != self.updates_dir / installer_filename(info):
            raise UpdateError("확인한 업데이트 파일이 아닙니다")
        try:
            await asyncio.to_thread(verify_installer, path, info, self.public_key)
        except OSError as e:
            raise UpdateError("설치 파일을 읽을 수 없습니다") from e
        await asyncio.to_thread(self._launch, path)  # macOS 는 zip 을 푸는 데 시간이 걸릴 수 있다
        if self._shutdown:
            self._shutdown()


__all__ = [
    "CHECK_INTERVAL",
    "Fetch",
    "UpdateError",
    "UpdateInfo",
    "UpdateService",
    "build_multi_version_document",
    "build_version_document",
    "check_for_update",
    "client_fetch",
    "default_fetch",
    "download_installer",
    "is_newer",
    "launch_installer",
    "parse_version",
    "platform_key",
]
