"""화면을 다시 그릴 때 스크롤 위치를 지키는 도우미.

NiceGUI 의 refreshable 을 다시 그리면 내용이 잠깐 비거나 짧아져 브라우저가 문서 높이에 맞춰 스크롤을 위로 당긴다.
그래서 다시 그리기 전에 본문 높이를 고정하고(min-height), 다 그린 뒤 원래 위치로 되돌린 다음 풀어 준다.
셋 다 같은 메시지 대기열에 차례로 들어가므로 순서가 지켜진다.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from nicegui import ui

HEAD_JS = """
<script>
window.reScrollLock = () => {
  window.__reScrollY = window.scrollY;
  document.body.style.minHeight = document.documentElement.scrollHeight + 'px';
};
window.reScrollRelease = () => {
  const y = window.__reScrollY;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    document.body.style.minHeight = '';
    if (y !== undefined && Math.abs(window.scrollY - y) > 1) window.scrollTo(0, Math.min(y, document.documentElement.scrollHeight - window.innerHeight));
  }));
};
window.reFocusField = (names) => {
  for (const n of names) {
    const el = document.querySelector('[data-field="' + n + '"]');
    if (!el) continue;
    el.scrollIntoView({behavior: 'smooth', block: 'center'});
    el.classList.add('re-flash');
    setTimeout(() => el.classList.remove('re-flash'), 2200);
    const inp = el.matches('input,textarea') ? el : el.querySelector('input,textarea');
    if (inp) inp.focus({preventScroll: true});
    return true;
  }
  return false;
};
</script>
"""


class _Refreshable(Protocol):
    def refresh(self, *args: Any, **kwargs: Any) -> Any: ...


def _js(code: str) -> None:
    try:
        ui.run_javascript(code)
    except RuntimeError:  # 화면(클라이언트) 문맥이 없는 곳에서는 건너뛴다
        pass


def run_keeping_scroll(fn: Callable[[], Any]) -> None:
    """화면을 다시 그리는 함수 fn 을 부르면서 스크롤 위치를 유지한다"""
    _js("window.reScrollLock && window.reScrollLock()")
    fn()
    _js("window.reScrollRelease && window.reScrollRelease()")


def refresh_keeping_scroll(*targets: _Refreshable) -> None:
    """refreshable 들을 다시 그리면서 스크롤 위치를 유지한다"""
    run_keeping_scroll(lambda: [t.refresh() for t in targets])


_ALIASES = {
    "listing": ["listing.dealType"],
    "listing.moveIn": ["listing.moveIn.type"],
    "listing.brokerageRequest": ["listing.brokerageRequest.confirmed"],
    "listing.location": ["listing.location.sigungu"],
    "listing.parking": ["listing.parking.status"],
    "listing.maintenanceFee": ["listing.maintenanceFee.status"],
    "listing.floor": ["listing.floor.currentFloor"],
    "listing.buildingRegistry": ["listing.buildingRegistry.violationBuilding"],
    "listing.otherTerms": ["listing.otherTerms"],
}


def field_names(field: str) -> list[str]:
    """검증 항목의 field 경로로 화면에서 찾을 입력 칸 이름(data-field)들을 우선순위대로 돌려준다"""
    out = [field, *_ALIASES.get(field, [])]
    parts = field.split(".")
    while len(parts) > 1:
        parts = parts[:-1]
        out.append(".".join(parts))
        out.extend(_ALIASES.get(".".join(parts), []))
    return list(dict.fromkeys(out))


def focus_field(field: str) -> None:
    import json

    _js(f"window.reFocusField && window.reFocusField({json.dumps(field_names(field))})")
