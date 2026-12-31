"""브라우저·서버 공용 타입. 화면과 API 의 계약이다. 필드 이름은 기존 JSON API 와 같은 camelCase 를 쓴다."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .jsutil import js_len

Role = Literal["admin", "user"]


class SessionUser(BaseModel):
    id: str
    username: str
    displayName: str
    role: Role
    # 관리자가 발급한 임시 비밀번호이면 True: 로그인 직후 비밀번호를 바꿔야 다른 기능을 쓸 수 있다
    mustChangePassword: bool


WorkflowStatus = Literal["saved", "in_progress", "completed", "deleted"]
# 매물 작업 상태 (DB 의 workflow_status). 거래 상태(listing.status: 거래 가능/계약 완료 등)와는 별개다.
WORKFLOW_STATUSES: tuple[WorkflowStatus, ...] = ("saved", "in_progress", "completed", "deleted")
WORKFLOW_LABEL: dict[WorkflowStatus, str] = {"saved": "저장", "in_progress": "진행중", "completed": "완료", "deleted": "삭제"}


class ProjectSummary(BaseModel):
    id: str
    title: str
    workflowStatus: WorkflowStatus
    createdAt: str
    updatedAt: str
    dealType: Literal["SALE", "JEONSE", "MONTHLY_RENT"]
    # 예: "매매 12억 5,000만원"
    priceText: str
    photoCount: int
    # 대표 사진 src (photo_url() 로 URL 변환)
    thumbnail: str | None = None
    # 담당 개업공인중개사 승인이 유효한지
    approved: bool
    isTestData: bool


# WorkflowStatus 와 'all' 별 개수
ProjectCounts = dict[str, int]


class AdminUser(BaseModel):
    id: str
    username: str
    displayName: str
    role: Role
    disabled: bool
    createdAt: str
    lastLoginAt: str | None = None
    # 삭제 상태가 아닌 매물 수 (내용은 관리자도 볼 수 없다)
    projectCount: int


class ConnectionState(BaseModel):
    status: Literal["untested", "ok", "failed"]
    testedAt: str | None = None
    provider: str | None = None
    model: str | None = None
    errorCode: str | None = None
    message: str | None = None


class PublicProvider(BaseModel):
    id: str
    label: str
    defaultModel: str
    # 사진이 전송되는 호스트
    destination: str
    dataNotice: str
    # 이 사용자가 이 공급자의 키를 저장했는지 (키 원문은 어디에도 없다)
    keyConfigured: bool
    # 관리자만 선택·설정할 수 있는 공급자(OpenAI 호환 API)
    adminOnly: bool


class CompatSettings(BaseModel):
    baseUrl: str
    label: str
    jsonMode: Literal["json_schema", "prompt"]


class PublicAiSettings(BaseModel):
    enabled: bool
    provider: str
    model: str
    providers: list[PublicProvider]
    # 현재 선택한 공급자의 키가 저장되어 있는지
    keyConfigured: bool
    consentAcknowledged: bool
    # 매물 메모(주소·금액 등 텍스트)를 이 공급자에 보내도 된다는 확인. 사진 전송 확인과 별개이며 공급자가 바뀌면 다시 받는다
    textConsentAcknowledged: bool
    # 서버가 공급자를 호출하는 경로: direct | proxy | pac
    network: Literal["direct", "proxy", "pac"]
    connection: ConnectionState
    # 관리자에게만 내려간다: OpenAI 호환 API 설정 (키 제외)
    compat: CompatSettings | None = None


class ProjectEnvelope(BaseModel):
    id: str
    project: Any
    workflowStatus: WorkflowStatus
    updatedAt: str


# ---------- YouTube 연결·게시 ----------


class YoutubeChannel(BaseModel):
    id: str
    title: str


class YoutubeStatus(BaseModel):
    """GET /api/youtube/status — 사용자의 YouTube 채널 연결 상태 (토큰은 절대 내려가지 않는다)"""

    # 서버에 Google OAuth 클라이언트(GOOGLE_CLIENT_ID/SECRET)가 설정되어 있는가
    configured: bool
    connected: bool
    channel: YoutubeChannel | None = None
    connectedAt: str | None = None
    # Google Cloud 콘솔에 등록해야 하는 리디렉션 URI
    redirectUri: str
    # 요청하는 권한(범위) 설명
    scopeNote: str


YoutubeUploadStatus = Literal["uploading", "uploaded", "failed", "removed"]


class YoutubeUpload(BaseModel):
    id: str
    status: YoutubeUploadStatus
    # 업로드 당시 공개 범위 또는 이후 앱에서 바꾼 값. 사용자가 YouTube Studio 에서 공개로 바꿨는지는 앱이 알 수 없다
    privacy: Literal["private"]
    videoId: str | None = None
    watchUrl: str | None = None
    file: str
    title: str
    createdAt: str
    error: str | None = None
    # 게시 이후 매물 정보(가격·사진·상태·비교·조건)가 바뀌었다 → 기존 영상 수정·삭제 확인 필요
    stale: bool


class YoutubeBlocker(BaseModel):
    code: Literal[
        "NOT_CONFIGURED",
        "NOT_CONNECTED",
        "NO_RENDER",
        "STALE_RENDER",
        "EXPORT_BLOCKED",
        "COPY_WARNING",
        "DESCRIPTION_TOO_LONG",
        "ALREADY_UPLOADED",
        "UPLOAD_IN_PROGRESS",
        "PROJECT_DELETED",
    ]
    message: str


class YoutubePublishable(BaseModel):
    ok: bool
    blockers: list[YoutubeBlocker]
    file: str | None


class YoutubeCopyInfo(BaseModel):
    title: str
    description: str
    descriptionBytes: int
    descriptionMaxBytes: int


class YoutubeProjectState(BaseModel):
    """GET /api/projects/:id/youtube"""

    model_config = ConfigDict(populate_by_name=True)

    status: YoutubeStatus
    uploads: list[YoutubeUpload]
    # 지금 업로드할 수 있는가. ok=False 이면 blockers 에 사유가 들어 있다
    publishable: YoutubePublishable
    # 업로드될 제목·설명 (승인된 같은 데이터로 서버가 생성. 사용자가 고칠 수 없다). JSON 이름은 copy (BaseModel.copy 와 겹쳐 alias 로 연결)
    copy_: YoutubeCopyInfo = Field(alias="copy")
    # 계약 완료·의뢰 철회 상태에서 게시된 영상이 남아 있으면 담당자 확인 문구가 들어 있다
    attention: str | None


# ---------- 영상 소리 (배경 음악·아나운서 음성) ----------


class MusicTrack(BaseModel):
    # public/music 의 파일명 (project.audio.music.id 에 그대로 넣는다)
    id: str
    label: str


class VoiceInfo(BaseModel):
    # 'sapi:<Windows 음성 이름>' 또는 'openai:<목소리>' (project.audio.narration.voice 에 그대로 넣는다)
    id: str
    label: str
    provider: Literal["sapi", "openai"]
    available: bool
    # 쓸 수 없는 이유 또는 데이터 취급 안내 (openai 는 낭독문이 외부로 전송됨)
    note: str


class NarrationClipInfo(BaseModel):
    textHash: str
    src: str
    seconds: float


class NarrationInfo(BaseModel):
    enabled: bool
    voice: str
    generatedAt: str
    clips: list[NarrationClipInfo]


class NarrationResult(BaseModel):
    narration: NarrationInfo
    scenes: int


PASSWORD_MIN_LENGTH = 10
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}\Z")


def password_problem(pw: str) -> str | None:
    n = js_len(pw)
    if n < PASSWORD_MIN_LENGTH:
        return f"비밀번호는 {PASSWORD_MIN_LENGTH}자 이상이어야 합니다"
    if n > 128:
        return "비밀번호는 128자 이하여야 합니다"
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"[0-9]", pw):
        return "비밀번호에는 영문과 숫자가 모두 포함되어야 합니다"
    return None
