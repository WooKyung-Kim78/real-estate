"""편집·목록 화면 공용 위젯 (React 의 ui.tsx 에 해당). 카드·버튼·알림·배지는 realestate.ui.components 의 것을 쓰고, 여기에는 입력 묶음만 둔다."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from nicegui import ui

from realestate.ui import theme
from realestate.ui.components import card, card_content, card_header
from realestate.ui.pages.editor_state import EditorState
from realestate.ui.scroll import run_keeping_scroll

EMPTY = "__empty__"


def note(text: str) -> ui.label:
    return ui.label(text).classes(f"text-sm leading-relaxed {theme.MUTED}")


def warn_text(text: str) -> ui.label:
    return ui.label(text).classes("text-sm leading-relaxed text-[#b07100]")


def ok_text(text: str) -> ui.label:
    return ui.label(text).classes("text-sm leading-relaxed text-[#007e46]")


@contextmanager
def section(title: str, note_text: str | None = None, *, mark: str | None = None) -> Iterator[ui.column]:
    """흰 카드 (제목 + 설명 + 본문)"""
    with card("my-2") as c:
        if mark:
            c.mark(mark)
        card_header(title, note_text)
        with card_content() as body:
            yield body


def grid(cols: str = "sm:grid-cols-2 lg:grid-cols-3") -> ui.element:
    return ui.element("div").classes(f"grid grid-cols-1 {cols} gap-4 w-full items-start")


def row(gap: str = "gap-3") -> ui.row:
    return ui.row().classes(f"w-full items-center {gap}")


def link(text: str, href: str, *, new_tab: bool = False) -> ui.link:
    lk = ui.link(text, href, new_tab=new_tab).classes("text-[#2256bb] underline underline-offset-4 font-medium text-sm")
    if new_tab:
        lk.props('rel="noopener noreferrer"')
    return lk


@contextmanager
def labeled(label: str, *, hint: str | None = None, wide: bool = False, required: bool = False) -> Iterator[ui.label | None]:
    """라벨이 위에 있는 입력 묶음 (그리드 안에서 wide 면 한 줄 전체). required 이면 라벨 옆에 빨간 별표(*)를 붙이고 그 요소를 돌려준다."""
    with ui.column().classes("min-w-0 gap-1.5 w-full" + (" col-span-full" if wide else "")):
        star = None
        if required:
            with ui.row().classes("items-baseline gap-1"):
                ui.label(label).classes(theme.LABEL)
                star = ui.label("*").classes("text-sm font-bold text-[#de2024]").props('aria-label="필수"')
        else:
            ui.label(label).classes(theme.LABEL)
        yield star
        if hint:
            ui.label(hint).classes(theme.HINT)


def simple_table(headers: Sequence[str], rows: Sequence[Sequence[str]], *, empty: str = "표본 없음") -> None:
    if not rows:
        note(empty)
        return
    with ui.element("div").classes("w-full overflow-x-auto"), ui.element("table").classes("w-full text-xs border-collapse"):
        with ui.element("thead"), ui.element("tr").classes("border-b border-[#e0e3e7]"):
            for h in headers:
                with ui.element("th").classes("px-2 py-2 text-left font-medium text-[#5c646f] whitespace-nowrap").props("scope=col"):
                    ui.label(h)
        with ui.element("tbody"):
            for r in rows:
                with ui.element("tr").classes("border-b border-[#e0e3e7] align-top"):
                    for c in r:
                        with ui.element("td").classes("px-2 py-2"):
                            ui.label(str(c))


class Binder:
    """EditorState 의 경로에 입력 칸을 묶는다.

    선택·체크가 바뀌어도 탭 전체를 다시 그리지 않는다(다시 그리면 스크롤 위치를 잃는다). 보이는 칸이 달라지는 부분은 호출하는 쪽이
    작은 refreshable 로 나누어 on_change 에서 그 부분만 다시 그린다. rerender 는 탭 전체가 꼭 필요한 드문 경우에만 쓰며 스크롤 위치를 지킨다.
    """

    def __init__(self, state: EditorState, rerender: Callable[[], None] | None = None) -> None:
        self.state = state
        self.rerender = rerender

    def _after(self, refresh: bool) -> None:
        if refresh and self.rerender:
            run_keeping_scroll(self.rerender)

    def text(
        self,
        label: str,
        path: str,
        *,
        hint: str | None = None,
        placeholder: str | None = None,
        wide: bool = False,
        empty_none: bool = False,
        refresh: bool = False,
        required: bool = False,
    ) -> ui.input:
        with labeled(label, hint=hint, wide=wide, required=required):
            inp = (
                ui.input(value=self.state.get(path) or "", placeholder=placeholder)
                .props(f'outlined dense aria-label="{label}" data-field="{path}"')
                .classes("w-full")
                .mark(path)
            )

            def changed(e: Any) -> None:
                inp.error = self.state.update(path, e.value or "", empty_none=empty_none)
                self._after(refresh)

            inp.on_value_change(changed)
        return inp

    def num(self, label: str, path: str, *, hint: str | None = None, step: float | None = None, default: float | None = None) -> ui.number:
        """비어 있으면 None (0 으로 바꾸지 않는다). default 가 있으면 비었을 때 그 값"""
        with labeled(label, hint=hint):
            n = (
                ui.number(value=self.state.get(path), step=step or 1, format=None)
                .props(f'outlined dense aria-label="{label}" data-field="{path}"')
                .classes("w-full")
                .mark(path)
            )

            def changed(e: Any) -> None:
                x = e.value
                if x is None or x == "":
                    x = default
                elif isinstance(x, float) and x.is_integer():
                    x = int(x)
                self.state.update(path, x)

            n.on_value_change(changed)
        return n

    def select(
        self,
        label: str,
        path: str,
        options: Sequence[tuple[str, str]],
        *,
        refresh: bool = False,
        wide: bool = False,
        required: bool = False,
        on_change: Callable[[Any], None] | None = None,
    ) -> ui.select:
        """options 의 값 '' 는 ‘선택 안 함’(None). on_change(값) 은 상태를 바꾼 뒤 부른다. required 이면 돌려주는 select 의 star 속성이 별표 요소다."""
        opts = {(EMPTY if k == "" else k): lab for k, lab in options}
        cur = self.state.get(path)
        with labeled(label, wide=wide, required=required) as star:
            sel = (
                ui.select(opts, value=cur if cur in opts else EMPTY)
                .props(f'outlined dense options-dense aria-label="{label}" data-field="{path}"')
                .classes("w-full")
                .mark(path)
            )
            sel.star = star  # type: ignore[attr-defined]

            def changed(e: Any) -> None:
                value = None if e.value == EMPTY else e.value
                self.state.update(path, value)
                if on_change:
                    on_change(value)
                self._after(refresh)

            sel.on_value_change(changed)
        return sel

    def check(
        self,
        label: str,
        path: str,
        *,
        refresh: bool = False,
        disabled: bool = False,
        on_change: Callable[[bool], None] | None = None,
    ) -> ui.checkbox:
        cb = (
            ui.checkbox(label, value=bool(self.state.get(path)))
            .props(f'dense data-field="{path}"')
            .classes("text-sm leading-snug")
            .mark(path)
        )
        if disabled:
            cb.disable()

        def changed(e: Any) -> None:
            self.state.update(path, bool(e.value))
            if on_change:
                on_change(bool(e.value))
            self._after(refresh)

        cb.on_value_change(changed)
        return cb


