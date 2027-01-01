"""macOS 시스템 프록시 읽기 (최선 노력). `scutil --proxy` 의 출력에서 자동 구성 스크립트(PAC)·HTTP/HTTPS 프록시·예외 목록을 해석한다.

출력 예:
  <dictionary> {
    ExceptionsList : <array> {
      0 : *.local
      1 : 169.254/16
    }
    ExcludeSimpleHostnames : 1
    HTTPSEnable : 1
    HTTPSPort : 8080
    HTTPSProxy : proxy.example.com
    ProxyAutoConfigEnable : 1
    ProxyAutoConfigURLString : http://pac.example.com/proxy.pac
  }
읽지 못하거나 해석하지 못하면 ‘프록시 없음’으로 본다 (앱은 직접 연결로 동작한다). SOCKS·FTP 프록시와 ProxyAutoConfigJavaScript 는 쓰지 않는다.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

SCUTIL = "/usr/sbin/scutil"
_KEY_VALUE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*:\s*(.*?)\s*$")
_ARRAY_ITEM = re.compile(r"^\s*\d+\s*:\s*(.*?)\s*$")


@dataclass(frozen=True)
class MacProxySettings:
    pac_url: str | None = None
    http: str | None = None
    https: str | None = None
    exceptions: tuple[str, ...] = ()
    exclude_simple: bool = False

    @property
    def any(self) -> bool:
        return bool(self.pac_url or self.http or self.https)


def _proxy_url(host: str | None, port: str | None) -> str | None:
    if not host:
        return None
    return f"http://{host}:{port}" if port and port.isdigit() else f"http://{host}"


def parse_scutil_proxy(text: str) -> MacProxySettings:
    """`scutil --proxy` 출력을 해석한다. 켜져 있는(…Enable : 1) 항목만 쓴다."""
    values: dict[str, str] = {}
    exceptions: list[str] = []
    in_exceptions = False
    for line in text.splitlines():
        if in_exceptions:
            if line.strip().startswith("}"):
                in_exceptions = False
                continue
            m = _ARRAY_ITEM.match(line)
            if m and m[1]:
                exceptions.append(m[1])
            continue
        m = _KEY_VALUE.match(line)
        if not m:
            continue
        key, value = m[1], m[2]
        if key == "ExceptionsList" and value.startswith("<array>"):
            in_exceptions = not value.rstrip().endswith("}")  # "<array> {}" 는 빈 목록
            continue
        values[key] = value
    on = {k: values.get(k) == "1" for k in ("HTTPEnable", "HTTPSEnable", "ProxyAutoConfigEnable", "ExcludeSimpleHostnames")}
    pac = values.get("ProxyAutoConfigURLString") if on["ProxyAutoConfigEnable"] else None
    http = _proxy_url(values.get("HTTPProxy"), values.get("HTTPPort")) if on["HTTPEnable"] else None
    https = _proxy_url(values.get("HTTPSProxy"), values.get("HTTPSPort")) if on["HTTPSEnable"] else None
    return MacProxySettings(pac or None, http, https, tuple(exceptions), on["ExcludeSimpleHostnames"])


def read_macos_proxy(run: Callable[..., Any] = subprocess.run) -> MacProxySettings:
    try:
        r = run([SCUTIL, "--proxy"], capture_output=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return MacProxySettings()
    if getattr(r, "returncode", 1) != 0:
        return MacProxySettings()
    out = r.stdout.decode("utf-8", errors="replace") if isinstance(r.stdout, bytes) else str(r.stdout or "")
    return parse_scutil_proxy(out)


def _cidr(pattern: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network | None:
    """‘169.254/16’ 처럼 앞자리만 쓴 주소 범위도 받는다"""
    if "/" not in pattern:
        return None
    addr, _, bits = pattern.partition("/")
    if ":" not in addr:
        parts = addr.split(".")
        if not all(p.isdigit() for p in parts) or len(parts) > 4:
            return None
        addr = ".".join(parts + ["0"] * (4 - len(parts)))
    try:
        return ipaddress.ip_network(f"{addr}/{bits}", strict=False)
    except ValueError:
        return None


def macos_bypass(host: str, settings: MacProxySettings) -> bool:
    """‘프록시 설정 예외’ 목록(와 ‘단순 호스트 이름 제외’)에 해당하는 호스트인가"""
    h = host.lower().strip("[]")
    if settings.exclude_simple and "." not in h and ":" not in h:
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        ip = None
    for raw in settings.exceptions:
        pattern = raw.strip().lower()
        if not pattern:
            continue
        net = _cidr(pattern)
        if net is not None:
            if ip is not None and ip.version == net.version and ip in net:
                return True
            continue
        if fnmatch.fnmatchcase(h, pattern) or h == pattern.lstrip("*").lstrip(".") or h.endswith("." + pattern.lstrip("*").lstrip(".")):
            return True
    return False
