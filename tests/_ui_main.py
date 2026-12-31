"""NiceGUI 사용자 시뮬레이션 메인 파일 (tests/_ui_env.py 참고). 시험 파일이 아니다."""

from nicegui import Client, ui
from starlette.requests import Request

from realestate.ui import register_pages
from realestate.ui.layout import page_frame
from realestate.ui.session import require_user
from tests import _ui_env

assert _ui_env.CURRENT is not None
register_pages(_ui_env.CURRENT.ctx)

# 다른 화면 모듈이 아직 없어도 로그인 뒤 이동을 시험할 수 있게 빈 화면을 둔다
if "/listings" not in set(Client.page_routes.values()):

    @ui.page("/listings")
    def _listings(request: Request) -> None:
        user = require_user(request)
        if user is not None:
            with page_frame("내 매물", user):
                ui.label("내 매물 화면")


ui.run(storage_secret="test-secret", show_welcome_message=False)
