"""화면 테마: shadcn 풍의 중립 팔레트(React 판 index.css 의 값을 hex 로 옮긴 것)와 공용 CSS. 라이트 모드만 쓴다."""

from __future__ import annotations

from nicegui import ui

from realestate.ui.scroll import HEAD_JS

PRIMARY = "#2256bb"
FOREGROUND = "#131922"
MUTED_FG = "#5c646f"
BORDER = "#e0e3e7"
BACKGROUND = "#f9fafb"

# Tailwind 클래스 묶음
CARD = "rounded-xl border border-[#e0e3e7] bg-white shadow-sm"
MUTED = "text-[#5c646f]"
HINT = "text-xs text-[#5c646f]"
H1 = "text-xl font-semibold"
LABEL = "text-sm font-medium leading-snug"

_CSS = f"""
:root {{ --primary: {PRIMARY}; --border: {BORDER}; --muted-foreground: {MUTED_FG}; }}
html {{ scroll-padding-top: 8rem; }}
body {{
  background: {BACKGROUND}; color: {FOREGROUND};
  font-family: "Pretendard", "Malgun Gothic", "맑은 고딕", "Apple SD Gothic Neo", "Noto Sans KR", ui-sans-serif, system-ui, sans-serif;
  word-break: keep-all; overflow-wrap: anywhere; -webkit-font-smoothing: antialiased;
}}
.q-btn {{ font-weight: 500; letter-spacing: 0; border-radius: 0.5rem; }}
.q-btn.re-btn-outline {{ border: 1px solid {BORDER}; background: #fff; color: {FOREGROUND}; }}
.q-btn.re-btn-outline:hover {{ background: #ecf0f8; }}
.q-btn.re-btn-ghost {{ background: transparent; color: {FOREGROUND}; }}
.q-btn.re-btn-ghost:hover {{ background: #ecf0f8; }}
.q-field--outlined .q-field__control {{ border-radius: 0.5rem; background: #fff; }}
.q-field--outlined .q-field__control:before {{ border-color: #dadee3; }}
.q-field__bottom {{ padding-top: 2px; }}
.q-dialog__inner > .q-card {{ border-radius: 0.75rem; }}
.q-table th {{ font-weight: 500; color: {MUTED_FG}; }}
.nicegui-content {{ padding: 0; gap: 0; }}
.re-nav-link {{ display: flex; height: 2.25rem; align-items: center; gap: 0.625rem; border-radius: 0.375rem; padding: 0 0.75rem;
  font-size: 0.875rem; font-weight: 500; color: #3a4350; cursor: pointer; text-decoration: none; width: 100%; background: transparent; border: 0; text-align: left; }}
.re-nav-link:hover {{ background: #e2e8f2; color: #182846; }}
.re-nav-link.active {{ background: #e2e8f2; color: #182846; }}
.re-nav-link .q-icon {{ font-size: 1.1rem; }}
.re-flash {{ outline: 3px solid #de2024; outline-offset: 3px; border-radius: 0.5rem; transition: outline-color 0.3s; }}
.q-field--outlined.re-required .q-field__control:before {{ border-color: #de2024; }}
@media (prefers-reduced-motion: reduce) {{ * {{ animation-duration: 0.01ms !important; transition-duration: 0.01ms !important; }} }}
"""


def _responsive_display_css() -> str:
    """Quasar 의 .hidden 은 !important 라서 `hidden sm:table-cell` 같은 Tailwind 조합이 먹지 않는다. 같은 조합에서 반응형 쪽이 이기게 한다."""
    rules = []
    for bp, width in (("sm", 640), ("md", 768), ("lg", 1024), ("xl", 1280)):
        inner = "".join(
            f".hidden.{bp}\\:{d}{{display:{d}!important}}" for d in ("table-cell", "inline", "inline-flex", "block", "flex", "grid")
        )
        rules.append(f"@media (min-width:{width}px){{{inner}}}")
    return "".join(rules)


def apply_theme() -> None:
    """화면마다 한 번 호출한다 (page_frame 이 알아서 부른다)."""
    ui.colors(
        primary=PRIMARY, secondary="#eff2f5", accent="#ecf0f8", positive="#007e46", negative="#de2024", info=PRIMARY, warning="#b07100"
    )
    ui.add_css(_CSS + _responsive_display_css())
    ui.add_head_html(HEAD_JS)
