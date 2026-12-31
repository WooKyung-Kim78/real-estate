"""‘네이버 부동산 원문 열기’ 링크 검증.

앱은 사용자가 입력한 허용 도메인의 HTTPS URL 을 새 탭에서 여는 것만 한다.
서버는 이 URL 을 조회·파싱하지 않으며, 화면 캡처·사진·설명문 복제도 하지 않는다.
JavaScript 의 new URL() 과 같은 판정이 나오도록 WHATWG URL 규칙(스킴 뒤 슬래시 개수 무시, 기본 포트 생략, 호스트 소문자화 등)을 따른다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote

from .jsutil import js_trim

ALLOWED_LINK_HOSTS = ("land.naver.com", "new.land.naver.com", "m.land.naver.com", "fin.land.naver.com", "naver.me")

_SPECIAL_SCHEMES = {"http": "80", "https": "443", "ftp": "21", "ws": "80", "wss": "443", "file": ""}
_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*):(.*)\Z", re.DOTALL)
_FORBIDDEN_HOST = set(" #%/:<>?@[\\]^|") | {chr(c) for c in range(0x21)} | {"\x7f"}
_PATH_SAFE = "!$&'()*+,-./:;=@[]^_|~%" + "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789" + "\\"
_QUERY_SAFE = "!$%&()*+,-./:;=?@[\\]^_`{|}~'" + "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
_FRAGMENT_SAFE = "!#$%&'()*+,-./:;=?@[\\]^_{|}~" + "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


@dataclass(frozen=True)
class LinkResult:
    ok: bool
    url: str | None = None
    reason: str | None = None


def _fail(reason: str) -> LinkResult:
    return LinkResult(False, reason=reason)


_INVALID = _fail("URL 형식이 올바르지 않습니다")


def _normalize_path(path: str) -> str:
    segs: list[str] = []
    parts = path.replace("\\", "/").split("/")
    for i, seg in enumerate(parts[1:], start=1):
        low = seg.lower()
        last = i == len(parts) - 1
        if low in (".", "%2e"):
            if last:
                segs.append("")
        elif low in ("..", ".%2e", "%2e.", "%2e%2e"):
            if segs:
                segs.pop()
            if last:
                segs.append("")
        else:
            segs.append(seg)
    return "/" + "/".join(segs)


def _parse_https(rest: str) -> tuple[str, str, str, str, str] | None:
    """(username, password, host, port, 경로 이후 문자열) 또는 형식 오류면 None"""
    rest = rest.lstrip("/\\")
    m = re.search(r"[/\\?#]", rest)
    authority, tail = (rest[: m.start()], rest[m.start() :]) if m else (rest, "")
    userinfo, _, hostport = authority.rpartition("@")
    username, _, password = userinfo.partition(":")
    port = ""
    host = hostport
    pm = re.fullmatch(r"(.*):([^:\]]*)", hostport)
    if pm and not hostport.endswith("]"):
        host, port = pm.group(1), pm.group(2)
    if port:
        if not port.isascii() or not port.isdigit() or int(port) > 65535:
            return None
        port = "" if int(port) == 443 else str(int(port))
    host = host.lower()
    if not host or any(c in _FORBIDDEN_HOST for c in host):
        return None
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return None
    return username, password, host, port, tail


def parse_allowed_external_url(input: str) -> LinkResult:
    raw = js_trim(input)
    if not raw:
        return _fail("링크가 비어 있습니다")
    # WHATWG 규칙: 탭·줄바꿈 제거
    raw = re.sub(r"[\t\n\r]", "", raw)
    sm = _SCHEME.match(raw)
    if not sm:
        return _INVALID
    scheme = sm.group(1).lower()
    if scheme != "https":
        if scheme in _SPECIAL_SCHEMES and scheme != "file" and not re.sub(r"^[/\\]+", "", sm.group(2)).split("/")[0].strip():
            return _INVALID
        return _fail("HTTPS 링크만 열 수 있습니다")
    parsed = _parse_https(sm.group(2))
    if parsed is None:
        return _INVALID
    username, password, host, port, tail = parsed
    if username or password:
        return _fail("인증 정보가 포함된 링크는 열 수 없습니다")
    if port:
        return _fail("포트가 지정된 링크는 열 수 없습니다")
    if host not in ALLOWED_LINK_HOSTS:
        return _fail(f"허용되지 않은 도메인입니다: {host}")
    frag = ""
    if "#" in tail:
        tail, frag = tail.split("#", 1)
    query = ""
    if "?" in tail:
        tail, query = tail.split("?", 1)
    href = f"https://{host}{quote(_normalize_path(tail or '/'), safe=_PATH_SAFE)}"
    if "?" in raw.split("#", 1)[0]:
        href += "?" + quote(query, safe=_QUERY_SAFE)
    if "#" in raw:
        href += "#" + quote(frag, safe=_FRAGMENT_SAFE)
    return LinkResult(True, url=href)
