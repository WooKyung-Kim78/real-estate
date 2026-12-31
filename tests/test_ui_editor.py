"""NiceGUI 편집 화면 시험 (매물 목록·편집·사진·비교·승인·미리보기). 사용자 시뮬레이션을 쓴다."""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import AsyncIterator

import pytest
from nicegui import ui
from nicegui.elements.upload_files import SmallFileUpload
from nicegui.testing import User
from nicegui.testing.user_simulation import user_simulation
from PIL import Image

from realestate.lib.app_types import SessionUser
from realestate.lib.compare.asking import ASKING_CSV_HEADERS
from realestate.lib.schema import Project
from realestate.ui.preview import render_frame
from tests import _ui_env
from tests._server_app_helpers import FakeNet, RenderLog, make_fake_net_registry
from tests._ui_env import MAIN_FILE, USER_PW


@pytest.fixture
async def env() -> AsyncIterator[_ui_env.UiEnv]:
    e = _ui_env.start()
    yield e
    _ui_env.stop()


@pytest.fixture
async def user(env: _ui_env.UiEnv) -> AsyncIterator[User]:
    async with user_simulation(main_file=MAIN_FILE) as u:
        yield u


def make_user(env: _ui_env.UiEnv, username: str = "bob") -> SessionUser:
    return env.ctx.auth.create_user(username, username.title(), USER_PW, "user", must_change_password=False)  # type: ignore[arg-type]


async def settle(n: int = 10) -> None:
    for _ in range(n):
        await asyncio.sleep(0.05)


async def login(user: User, username: str = "bob") -> None:
    await user.open("/login")
    user.find(marker="login-username").type(username)
    user.find(marker="login-password").type(USER_PW)
    user.find(marker="login-submit").click()
    await settle()


def first_sample(env: _ui_env.UiEnv) -> str:
    names = env.ctx.store.sample_names()
    assert names, "samples 폴더에 샘플이 있어야 한다"
    return names[0]


def create_project(env: _ui_env.UiEnv, bob: SessionUser, sample: bool = False) -> str:
    return env.ctx.store.create(bob.id, {"sample": first_sample(env)} if sample else {}).id


def stored(env: _ui_env.UiEnv, bob: SessionUser, pid: str) -> Project:
    rec = env.ctx.repo.get(bob.id, pid)
    assert rec is not None
    return rec.project


async def test_listings_shows_projects_and_filters(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    pid = create_project(env, bob, sample=True)
    await login(user)
    await user.open("/listings")
    await user.should_see("내 매물")
    await user.should_see(marker=f"project-{pid}")
    user.find(marker="filter-deleted").click()
    await settle()
    await user.should_see("‘삭제’ 상태의 매물이 없습니다.")


async def test_listings_purge_requires_trash_and_confirm(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    pid = create_project(env, bob, sample=True)
    await login(user)
    await user.open("/listings")
    env.ctx.store.set_status(bob.id, pid, "deleted")
    user.find(marker="filter-deleted").click()
    await settle()
    await user.should_see(marker=f"project-{pid}")
    user.find(marker=f"purge-{pid}").click()
    await settle()
    await user.should_see("매물을 영구 삭제할까요?")
    user.find(marker="confirm-ok").click()
    await settle()
    assert env.ctx.repo.get(bob.id, pid) is None


async def test_listings_new_dialog_creates_blank_project(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    await login(user)
    await user.open("/listings?new=1")
    await user.should_see("새 매물 만들기")
    user.find(marker="new-blank").click()
    await settle()
    assert len(env.ctx.repo.list(bob.id)) == 1
    await user.should_see("저장됨")


async def test_editor_edit_save_persists_and_issue_panel(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    pid = create_project(env, bob)
    await login(user)
    await user.open(f"/projects/{pid}")
    await user.should_see("새 매물 (단지명 미입력)")
    await user.should_see("저장됨")
    user.find(marker="listing.location.complexName").type("테스트단지")
    await settle()
    await user.should_see("저장 안 됨")
    user.find(marker="save").click()
    await settle()
    assert stored(env, bob, pid).listing.location.complexName == "테스트단지"
    await user.should_see("저장했습니다")
    # 빈 매물은 차단 사유가 있다
    await user.should_see("게시 차단 사유가")
    user.find(marker="issue-alarm").click()
    await settle()
    await user.should_see("게시 전 차단 사유")


async def test_editor_invalid_date_is_not_applied(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    pid = create_project(env, bob)
    await login(user)
    await user.open(f"/projects/{pid}")
    user.find(marker="listing.useApprovalDate").type("2020-0")
    await settle()
    user.find(marker="save").click()
    await settle()
    await user.should_see("저장 실패: 매물 형식 오류")
    assert stored(env, bob, pid).listing.useApprovalDate is None


async def test_editor_json_dialog(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    pid = create_project(env, bob, sample=True)
    await login(user)
    await user.open(f"/projects/{pid}")
    data = stored(env, bob, pid).to_json_dict()
    data["office"]["name"] = "JSON중개"
    user.find(marker="menu-json").click()
    await settle()
    user.find(marker="json-text").type("{")
    user.find(marker="json-apply").click()
    await settle()
    await user.should_see("JSON 파싱 실패")
    area = user.find(marker="json-text").elements.pop()
    area.set_value(json.dumps(data, ensure_ascii=False))
    user.find(marker="json-apply").click()
    await settle()
    await user.should_see("JSON 을 불러왔습니다. 저장하면 반영됩니다.")
    user.find(marker="save").click()
    await settle()
    assert stored(env, bob, pid).office.name == "JSON중개"


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 120, 60)).save(buf, "PNG")
    return buf.getvalue()


async def test_editor_photos_upload_reorder_attest_and_delete(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    pid = create_project(env, bob)
    await login(user)
    await user.open(f"/projects/{pid}")
    user.find(marker="tab-photos").click()
    await settle()
    await user.should_see("사진 (0/10)")
    uploader = user.find(marker="photo-upload").elements.pop()
    await uploader.handle_uploads([SmallFileUpload("a.png", "image/png", _png()), SmallFileUpload("b.txt", "text/plain", b"x")])
    await settle()
    await user.should_see("JPG/PNG 만 가능합니다: b.txt")
    await user.should_see("사진 (1/10)")
    photos = stored(env, bob, pid).photos
    assert photos == []  # 저장 전에는 서버에 반영되지 않는다
    user.find(marker="save").click()
    await settle()
    photos = stored(env, bob, pid).photos
    assert len(photos) == 1 and photos[0].src.startswith("user-media/") and photos[0].spaceLabel == "기타 실내"
    assert env.ctx.files.media_path(bob.id, photos[0].src.split("/")[1]) is not None
    # 사진 확인(한 번)
    user.find(marker="photo-attestation-check").click()
    await settle()
    await user.should_see("확인 완료 (1/1장)")
    user.find(marker=f"photo-caption-{photos[0].photoId}").type("거실")
    await settle()
    user.find(marker="save").click()
    await settle()
    saved = stored(env, bob, pid).photos[0]
    assert saved.caption == "거실" and saved.rights.status == "CONFIRMED"
    # 삭제
    user.find(marker=f"photo-delete-{photos[0].photoId}").click()
    await settle()
    await user.should_see("사진 (0/10)")


async def test_editor_compare_import_csv(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    pid = create_project(env, bob, sample=True)
    deal = stored(env, bob, pid).listing.dealType
    await login(user)
    await user.open(f"/projects/{pid}")
    user.find(marker="tab-compare").click()
    await settle()
    await user.should_see("호가 가져오기")
    await user.should_see("홍보 대상 매물")
    price = "100000" if deal == "SALE" else ""
    deposit = "" if deal == "SALE" else "50000"
    kind = {"SALE": "매매", "JEONSE": "전세", "MONTHLY_RENT": "월세"}[deal]
    row = f"row-1,{kind},테스트단지,서울특별시,강남구,역삼동,1-1,84.9,10,{price},{deposit},,자체 자료,자체,2026-12-30,Y,Y,자체 데이터,"
    csv = ",".join(ASKING_CSV_HEADERS) + "\n" + row + "\n"
    uploader = user.find(marker="upload-asking").elements.pop()
    await uploader.handle_uploads([SmallFileUpload("asking.csv", "text/csv", csv.encode("utf-8"))])
    await settle()
    await user.should_see("가져오기 미리보기")
    await user.should_see("읽은 행 1건")
    user.find(marker="import-commit").click()
    await settle()
    await user.should_see("1건을 가져왔습니다")
    p = stored(env, bob, pid)
    assert len(p.comparison.askingRows) == 0  # 저장 전
    user.find(marker="save").click()
    await settle()
    assert len(stored(env, bob, pid).comparison.askingRows) == 1


async def test_editor_approval_flow(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    pid = create_project(env, bob, sample=True)
    await login(user)
    await user.open(f"/projects/{pid}")
    user.find(marker="tab-approval").click()
    await settle()
    await user.should_see("담당 개업공인중개사 최종 승인")
    await user.should_see("승인 전입니다.")
    broker = stored(env, bob, pid).office.brokerName
    assert broker
    for key in ("facts", "compare", "noGuarantee"):
        user.find(marker=f"ack-{key}").click()
    user.find(marker="approver-name").type(broker)
    await settle()
    user.find(marker="approve").click()
    await settle()
    await user.should_see("승인 기록:")
    user.find(marker="save").click()
    await settle()
    assert stored(env, bob, pid).approval is not None
    # 승인 이후 가격을 바꾸면 승인이 무효가 된다
    user.find(marker="tab-listing").click()
    await settle()
    price_path = {"SALE": "listing.salePriceManwon", "JEONSE": "listing.jeonseDepositManwon", "MONTHLY_RENT": "listing.monthlyDepositManwon"}[
        stored(env, bob, pid).listing.dealType
    ]
    user.find(marker=price_path).type("1")
    await settle()
    await user.should_see("승인이 무효화되었습니다")
    user.find(marker="save").click()
    await settle()
    assert stored(env, bob, pid).approval is None


async def test_editor_preview_tab_renders_frame(user: User, env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    pid = create_project(env, bob, sample=True)
    await login(user)
    await user.open(f"/projects/{pid}")
    user.find(marker="tab-preview").click()
    await settle(20)
    await user.should_see("개 장면")
    for _ in range(100):
        images = [e for e in user.find(marker="preview-image").elements if isinstance(e, ui.image)]
        if images and str(images[0].source).startswith("data:image/jpeg;base64,"):
            break
        await asyncio.sleep(0.1)
    assert images and str(images[0].source).startswith("data:image/jpeg;base64,")
    user.find(marker="preview-mode-publish").click()
    await settle(20)
    await user.should_see("게시용 조건을 충족하지 못해 워터마크")


INTAKE = {
    "propertyType": "UNKNOWN",
    "sido": "서울특별시",
    "sigungu": "용산구",
    "legalDong": "동빙고동",
    "jibun": "1-70",
    "complexName": "엠베시애비뉴빌",
    "buildingDong": None,
    "addressInferred": True,
    "area": {"text": "전용 68평", "value": 68, "unit": "평", "isExclusive": True},
    "rooms": 4,
    "bathrooms": 3,
    "parkingSpaces": 2,
    "offers": [{"kind": "MONTHLY_RENT", "text": "(월세: 보증금2억/1200)", "priceManwon": None, "depositManwon": 20000, "monthlyRentManwon": 1200}],
    "maintenanceFee": {"text": "관리비 50만원", "monthlyKrw": 500000},
    "moveIn": {"text": "즉시입주", "kind": "IMMEDIATE", "date": None},
    "photoFacts": [],
    "notes": ["연세 문의"],
}
CAPTION = {"caption": "욕실 세면대와 거울", "description": "욕실에 세면대가 있습니다.", "needsReview": False, "reviewReason": None, "spaceLabel": "욕실", "noteFactsUsed": []}


@pytest.fixture
async def ai_env() -> AsyncIterator[_ui_env.UiEnv]:
    net = FakeNet()
    net.reply = lambda body: json.dumps(INTAKE if body["text"]["format"]["name"] == "listing_intake" else CAPTION, ensure_ascii=False)
    e = _ui_env.start(ai_registry=make_fake_net_registry(net))
    e.net = net  # type: ignore[attr-defined]
    yield e
    _ui_env.stop()


@pytest.fixture
async def ai_user(ai_env: _ui_env.UiEnv) -> AsyncIterator[User]:
    async with user_simulation(main_file=MAIN_FILE) as u:
        yield u


async def test_editor_ai_caption_flow(ai_user: User, ai_env: _ui_env.UiEnv) -> None:
    env, user = ai_env, ai_user
    bob = make_user(env)
    env.ctx.vault.set(bob.id, "openai", "sk-ui-test-KEY-0123456789abcdef")
    env.ctx.ai_for(bob).service.update_settings(enabled=True)
    pid = create_project(env, bob, sample=True)
    await login(user)
    await user.open(f"/projects/{pid}")
    user.find(marker="tab-photos").click()
    await settle()
    # 외부 전송 허용 → 생성 (처음에는 사진 전송 동의 창)
    user.find(marker="ai-allow").click()
    await settle()
    user.find(marker="confirm-ok").click()
    await settle()
    user.find(marker="ai-generate-p1").click()
    await settle(20)
    await user.should_see("사진을 외부 AI 공급자")
    user.find(marker="ai-consent-ok").click()
    await settle(30)
    await user.should_see("AI 제안 공간: 욕실")
    assert len(env.net.calls) == 1  # type: ignore[attr-defined]
    assert stored(env, bob, pid).photos[0].ai.sendAllowed  # 생성 전에 저장했으므로 전송 허용 설정은 서버에도 있다
    user.find(marker="ai-apply-caption-p1").click()
    await settle()
    await user.should_see("자막에 적용했습니다")
    user.find(marker="save").click()
    await settle()
    assert stored(env, bob, pid).photos[0].caption == "욕실 세면대와 거울"

async def test_listings_new_from_memo_intake(ai_user: User, ai_env: _ui_env.UiEnv) -> None:
    env, user = ai_env, ai_user
    bob = make_user(env)
    env.ctx.vault.set(bob.id, "openai", "sk-ui-test-KEY-0123456789abcdef")
    env.ctx.ai_for(bob).service.update_settings(enabled=True)
    await login(user)
    await user.open("/listings?new=1")
    user.find(marker="new-memo").click()
    await settle()
    user.find(marker="intake-text").type("엠베시애비뉴빌 동빙고동1-70 302호\n전용 68평\n관리비 50만원")
    await settle()
    user.find(marker="intake-analyze").click()
    await settle()
    await user.should_see("메모를 외부 AI 공급자")
    user.find(marker="intake-consent-check").click()
    await settle()
    user.find(marker="intake-consent-ok").click()
    await settle(30)
    await user.should_see("AI 분석 결과 확인")
    await user.should_see("연세 문의")
    user.find(marker="intake-create").click()
    await settle(20)
    created = env.ctx.repo.list(bob.id)
    assert len(created) == 1
    project = stored(env, bob, created[0].id)
    assert project.listing.location.complexName == "엠베시애비뉴빌" and project.intake is not None and project.intake.notes == ["연세 문의"]
    await user.should_see("저장됨")

@pytest.fixture
async def render_env() -> AsyncIterator[_ui_env.UiEnv]:
    e = _ui_env.start(run_render=RenderLog())
    yield e
    _ui_env.stop()


@pytest.fixture
async def render_user(render_env: _ui_env.UiEnv) -> AsyncIterator[User]:
    async with user_simulation(main_file=MAIN_FILE) as u:
        yield u


async def test_editor_render_review_job_shows_progress_and_download(render_user: User, render_env: _ui_env.UiEnv) -> None:
    env, user = render_env, render_user
    bob = make_user(env)
    pid = create_project(env, bob, sample=True)
    await login(user)
    await user.open(f"/projects/{pid}")
    user.find(marker="tab-approval").click()
    await settle()
    user.find(marker="render-review").click()
    await settle(30)
    await user.should_see("검토용 렌더: 완료")
    files = list(env.ctx.files.out_dir(bob.id).glob("*.mp4"))
    assert len(files) == 1 and files[0].name.startswith(pid)
    await user.should_see(f"{files[0].name} 열기")

async def test_editor_hides_other_users_project(user: User, env: _ui_env.UiEnv) -> None:
    alice = make_user(env, "alice")
    make_user(env, "bob")
    pid = create_project(env, alice, sample=True)
    await login(user, "bob")
    await user.open(f"/projects/{pid}")
    await user.should_see("매물을 불러오지 못했습니다")
    await user.should_see("매물을 찾을 수 없습니다")

def test_preview_frame_renders_jpeg(env: _ui_env.UiEnv) -> None:
    bob = make_user(env)
    pid = create_project(env, bob, sample=True)
    project = stored(env, bob, pid)
    data = render_frame(project, "review", 10, 0.25, media_dir=env.ctx.files.media_dir(bob.id), root=_ui_env.ROOT)
    assert data[:3] == b"\xff\xd8\xff" and len(data) > 1000
    img = Image.open(io.BytesIO(data))
    assert img.size == (270, 480)
