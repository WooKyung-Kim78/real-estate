"""프로그램 업데이트: version.json 확인 → 설치 파일 내려받기(SHA-256·서명 검증) → 설치 프로그램 실행.

프레임워크 비종속이다. 네트워크는 fetch(url) 로 주입한다 (async 컨텍스트 매니저로 httpx.Response 를 돌려주는 함수).
기본 fetch(default_fetch)는 실제 인터넷 연결이고, 시험에서는 httpx.MockTransport 로 만든 client_fetch 를 쓴다.

version.json 형식:
  {"version": "2.1.0", "notes": ["변경 내용"], "minVersion": "2.0.0",
   "installer": {"url": "https://…/Setup-2.1.0.exe", "sha256": "<hex>", "size": 123, "signature": "<base64 ed25519(sha256 hex 문자열)>"}}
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
import re
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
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
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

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

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["notes"] = list(self.notes)
        return d


def parse_feed(doc: Any, current_version: str, *, allow_local_http: bool = False) -> UpdateInfo | None:
    """version.json 문서를 검사한다. 현재 버전보다 새롭지 않으면 None. 새 버전인데 설치 파일 정보가 잘못되면 UpdateError."""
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
    inst = doc.get("installer")
    if not isinstance(inst, dict):
        raise UpdateError("업데이트 정보에 설치 파일 항목이 없습니다")
    url = inst.get("url")
    if not isinstance(url, str):
        raise UpdateError("업데이트 정보에 설치 파일 주소가 없습니다")
    check_url(url, "설치 파일", allow_local_http=allow_local_http)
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
    )


async def check_for_update(current_version: str, url: str, *, fetch: Fetch, allow_local_http: bool = False) -> UpdateInfo | None:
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
    return parse_feed(doc, current_version, allow_local_http=allow_local_http)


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


def build_version_document(
    version: str,
    installer: Path,
    url: str,
    notes: list[str],
    *,
    min_version: str | None = None,
    private_key: Ed25519PrivateKey | None = None,
) -> dict[str, Any]:
    """tools/make_version_json.py 가 쓰는 version.json 내용을 만든다 (sha256·크기·서명 포함)."""
    parse_version(version)
    digest = sha256_file(installer)
    inst: dict[str, Any] = {"url": url, "sha256": digest, "size": installer.stat().st_size}
    if private_key is not None:
        inst["signature"] = sign_sha256(private_key, digest)
    doc: dict[str, Any] = {"version": version, "notes": notes}
    if min_version:
        parse_version(min_version)
        doc["minVersion"] = min_version
    doc["installer"] = inst
    return doc


# ---------------------------------------------------------------- 내려받기·설치
def installer_filename(info: UpdateInfo) -> str:
    return f"RealEstateShorts-Setup-{re.sub(r'[^0-9A-Za-z.-]', '_', info.version)}.exe"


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


def launch_installer(path: str | Path, *, popen: Callable[..., Any] = subprocess.Popen, platform: str | None = None) -> None:
    """설치 프로그램(Inno Setup)을 이 프로그램과 분리해 실행한다. 호출한 쪽은 바로 종료해 파일 교체를 방해하지 않아야 한다."""
    if (platform or sys.platform) != "win32":
        raise UpdateError("자동 설치는 Windows 에서만 지원합니다")
    p = Path(path)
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
    ) -> None:
        self.current_version = current_version
        self.url = url.strip()
        self.data_dir = Path(data_dir)
        self.fetch = fetch or default_fetch
        self.public_key = public_key.strip()
        self.now = now or (lambda: datetime.now(UTC))
        self._launch = launch or launch_installer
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
        try:
            doc = {
                "version": raw.get("version"),
                "notes": raw.get("notes"),
                "minVersion": raw.get("min_version"),
                "installer": {
                    k: raw.get(f) for k, f in (("url", "installer_url"), ("sha256", "sha256"), ("size", "size"), ("signature", "signature"))
                },
            }
            return parse_feed(doc, self.current_version, allow_local_http=self.allow_local_http)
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
                info = await check_for_update(self.current_version, self.url, fetch=self.fetch, allow_local_http=self.allow_local_http)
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
                for old in d.glob("RealEstateShorts-Setup-*.exe*"):
                    with contextlib.suppress(OSError):
                        old.unlink()
            return await download_installer(
                info, d, fetch=self.fetch, on_progress=on_progress, public_key=self.public_key, allow_local_http=self.allow_local_http
            )
        finally:
            self._downloading = False

    async def install(self, path: Path) -> None:
        """내려받은 파일을 다시 검증한 뒤 설치 프로그램을 실행하고, 이 프로그램을 종료한다 (사용자가 확인한 뒤에만 호출한다)."""
        info = self.available
        if info is None or path != self.updates_dir / installer_filename(info):
            raise UpdateError("확인한 업데이트 파일이 아닙니다")
        try:
            await asyncio.to_thread(verify_installer, path, info, self.public_key)
        except OSError as e:
            raise UpdateError("설치 파일을 읽을 수 없습니다") from e
        self._launch(path)
        if self._shutdown:
            self._shutdown()


__all__ = [
    "CHECK_INTERVAL",
    "Fetch",
    "UpdateError",
    "UpdateInfo",
    "UpdateService",
    "build_version_document",
    "check_for_update",
    "client_fetch",
    "default_fetch",
    "download_installer",
    "is_newer",
    "launch_installer",
    "parse_version",
]
