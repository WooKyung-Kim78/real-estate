"""AI 사진 설명 공통 타입.

AI 는 사진별 자막 초안만 만든다. 매물 정보·비교 카드·법정 표시사항에는 접근하지 못한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

CAPTION_MAX_CHARS = 30
DESCRIPTION_MAX_SENTENCES = 2

SpaceLabel = Literal["거실", "주방", "침실", "욕실", "현관", "발코니", "드레스룸", "기타 실내"]
SPACE_LABELS: tuple[str, ...] = ("거실", "주방", "침실", "욕실", "현관", "발코니", "드레스룸", "기타 실내")

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?。])\s+")
_HANGUL = re.compile(r"[가-힣]")


def sentence_count(s: str) -> int:
    return len([p for p in _SENTENCE_SPLIT.split(s.strip()) if p])


def has_hangul(s: str) -> bool:
    return bool(_HANGUL.search(s))


class PhotoCaptionResult(BaseModel):
    """모델 응답 구조. 서버에서 검증한다 (알 수 없는 키는 거부)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    caption: str = Field(min_length=1)
    description: str = Field(min_length=1)
    needsReview: bool
    reviewReason: str | None
    # 사진을 보고 판단한 공간. 자신 없으면 None (이전 응답과의 호환을 위해 없어도 된다)
    spaceLabel: SpaceLabel | None = None
    # 중개사 메모에서 가져와 자막·설명에 쓴 사실 (제공한 목록에 있는 문장만 인정한다)
    noteFactsUsed: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("caption")
    @classmethod
    def _caption(cls, v: str) -> str:
        if len(v) > CAPTION_MAX_CHARS:
            raise ValueError(f"자막은 공백 포함 {CAPTION_MAX_CHARS}자 이하여야 합니다")
        if sentence_count(v) > 1:
            raise ValueError("자막은 한 문장이어야 합니다")
        if not has_hangul(v):
            raise ValueError("자막은 한국어여야 합니다")
        return v

    @field_validator("description")
    @classmethod
    def _description(cls, v: str) -> str:
        if sentence_count(v) > DESCRIPTION_MAX_SENTENCES:
            raise ValueError(f"설명은 최대 {DESCRIPTION_MAX_SENTENCES}문장이어야 합니다")
        if not has_hangul(v):
            raise ValueError("설명은 한국어여야 합니다")
        return v

    @field_validator("noteFactsUsed")
    @classmethod
    def _facts(cls, v: list[str]) -> list[str]:
        for s in v:
            if len(s) > 80:
                raise ValueError("사용한 사실 문장은 80자 이하여야 합니다")
        return v


class AiDraft(BaseModel):
    """요청 당시의 photoId·이미지 버전에 연결된 초안"""

    caption: str
    description: str
    needsReview: bool
    reviewReason: str | None = None
    # AI 가 제안한 공간 라벨 (사용자가 적용하기 전에는 사진의 라벨을 바꾸지 않는다)
    spaceLabel: SpaceLabel | None = None
    noteFactsUsed: list[str] = Field(default_factory=list)
    provider: str
    model: str
    imageVersion: str
    generatedAt: str
    # 사용자가 초안을 직접 편집했는지
    edited: bool = False


CaptionErrorCode = Literal[
    "AI_DISABLED",
    "PROVIDER_UNAVAILABLE",
    "CONSENT_REQUIRED",
    "TEXT_CONSENT_REQUIRED",
    "NO_KEY",
    "AUTH",
    "MODEL",
    "RATE_LIMIT",
    "NETWORK",
    "TIMEOUT",
    "PROVIDER_ERROR",
    "INVALID_RESPONSE",
    "PHOTO_NOT_FOUND",
    "PHOTO_NOT_ALLOWED",
    "IMAGE_ERROR",
]

# 사용자에게 보여 줄 안내문. 공급자 원문 오류 메시지(키 조각이 섞일 수 있음)는 사용하지 않는다.
ERROR_MESSAGE: dict[str, str] = {
    "AI_DISABLED": "AI 사진 설명이 꺼져 있습니다. 설정에서 켜세요.",
    "PROVIDER_UNAVAILABLE": "선택한 AI 공급자를 사용할 수 없습니다. 설정을 확인하세요.",
    "CONSENT_REQUIRED": "사진을 외부 AI 공급자에 전송하기 전에 안내 확인이 필요합니다.",
    "TEXT_CONSENT_REQUIRED": "매물 메모(주소·금액 등)를 외부 AI 공급자에 보내기 전에 안내 확인이 필요합니다.",
    "NO_KEY": "API 키가 저장되어 있지 않습니다. 설정 > AI 사진 설명에서 선택한 공급자의 API 키를 저장하세요.",
    "AUTH": "인증에 실패했습니다. 저장한 API 키가 올바른지, 해당 계정·프로젝트에 모델 사용 권한이 있는지 확인하세요.",
    "MODEL": "모델을 사용할 수 없습니다. 모델 ID 가 올바른지, 계정에서 사용 가능한 모델인지 확인하세요.",
    "RATE_LIMIT": "사용량 제한(요청 한도 또는 결제 한도)에 도달했습니다. 잠시 후 다시 시도하거나 사용량·결제 설정을 확인하세요.",
    "NETWORK": "네트워크 오류로 공급자에 연결하지 못했습니다. 인터넷·프록시·방화벽을 확인하세요.",
    "TIMEOUT": "응답 시간이 초과되었습니다. 잠시 후 다시 시도하세요.",
    "PROVIDER_ERROR": "공급자 서비스에서 오류가 발생했습니다. 잠시 후 다시 시도하세요.",
    "INVALID_RESPONSE": "모델 응답이 요구한 형식(자막 30자 이내 등)과 달라 사용할 수 없습니다. 다시 생성하거나 직접 작성하세요.",
    "PHOTO_NOT_FOUND": "사진을 찾을 수 없습니다. 프로젝트를 저장했는지 확인하세요.",
    "PHOTO_NOT_ALLOWED": "이 사진은 외부 전송 조건을 충족하지 않습니다.",
    "IMAGE_ERROR": "사진을 처리하지 못했습니다. JPG/PNG 파일이 올바른지 확인하세요.",
}

_RETRYABLE = {"NETWORK", "TIMEOUT", "RATE_LIMIT", "PROVIDER_ERROR", "INVALID_RESPONSE"}


class CaptionError(Exception):
    def __init__(self, code: str, detail: str | None = None, message: str | None = None):
        super().__init__(message or ERROR_MESSAGE[code])
        self.code = code
        # 로그·진단용 안전한 보조 정보 (공급자 오류 코드 등, 키·본문 제외)
        self.detail = detail

    @property
    def retryable(self) -> bool:
        return self.code in _RETRYABLE


@dataclass
class StructuredTask:
    # 구조화 응답 이름 (OpenAI json_schema name)
    name: str
    instructions: str
    userText: str
    # JSON Schema (OpenAI strict 호환: 모든 속성 required, additionalProperties:false)
    schema: dict[str, Any]
    maxOutputTokens: int | None = None


@dataclass
class VisionImage:
    mimeType: Literal["image/jpeg", "image/png"]
    bytes: bytes


@dataclass
class VisionCaptionInput:
    model: str
    timeoutMs: int
    # 메타데이터를 제거한 사본. 텍스트 전용 작업(task)이면 None
    image: VisionImage | None = None
    # 사용자가 확인한 공간 라벨 (없으면 보내지 않고, 모델이 사진을 보고 제안한다)
    spaceLabel: str | None = None
    # 중개사 메모에서 뽑은 사진 관련 사실(짧은 문장). 주소·가격·연락처는 포함하지 않는다
    noteFacts: list[str] = field(default_factory=list)
    # 지정하면 사진 자막 대신 이 작업을 수행한다 (예: 매물 메모 정리)
    task: StructuredTask | None = None


class VisionCaptionProvider(Protocol):
    """비전 자막 공급자. 새 공급자는 이 인터페이스를 구현해 server.ai.registry 에 등록한다."""

    id: str
    label: str
    defaultModel: str
    # 자격 증명 맵에서 이 공급자의 키를 찾는 이름
    keyEnvName: str
    # 외부 전송 안내에 표시하는 공급자별 데이터 취급 설명
    dataNotice: str

    def destination(self) -> str:
        """사진이 전송되는 호스트 이름 (예: api.openai.com)"""
        ...

    def is_key_configured(self, env: dict[str, str | None]) -> bool:
        """키가 있는지만 알려 준다. 키 원문은 반환하지 않는다."""
        ...

    async def generate(self, input: VisionCaptionInput, env: dict[str, str | None]) -> str:
        """구조화된 JSON 텍스트(rawText)를 돌려준다. 실패는 CaptionError 로 던진다."""
        ...
