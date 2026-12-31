"""Anthropic Claude (Messages API) 공급자.

도구·웹 검색 없이 사진 1장과 공간 라벨만 보내고, JSON 만 답하도록 지시한 뒤 서버에서 pydantic 으로 다시 검증한다.
"""

from __future__ import annotations

import re
from typing import Any

from realestate.lib.ai.instructions import caption_task
from realestate.lib.ai.types import CaptionError, VisionCaptionInput
from realestate.lib.jsutil import js_trim
from realestate.server.ai.http import b64, post_json, safe_code, url_host
from realestate.server.ai.network import FetchLike, default_fetch

ANTHROPIC_BASE_URL = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"
# 시작값이며 설정에서 바꿀 수 있다. 계정에서 쓸 수 있는 모델인지는 연결 테스트가 확인한다.
CLAUDE_DEFAULT_MODEL = "claude-haiku-5-5"

_BILLING = re.compile(r"credit balance|billing|usage limit", re.IGNORECASE)


def build_claude_request(input: VisionCaptionInput) -> dict[str, Any]:
    t = input.task or caption_task(input.spaceLabel, input.noteFacts)
    content: list[dict[str, Any]] = []
    if input.image:
        content.append({"type": "image", "source": {"type": "base64", "media_type": input.image.mimeType, "data": b64(input.image.bytes)}})
    content.append({"type": "text", "text": t.userText})
    return {
        "model": input.model,
        "max_tokens": t.maxOutputTokens if t.maxOutputTokens is not None else 1000,
        "temperature": 0.3,
        "system": f"{t.instructions}\n\n다른 텍스트 없이 위 형식의 JSON 객체 하나만 출력하세요.",
        "messages": [{"role": "user", "content": content}],
    }


def classify_claude_failure(status: int, body: Any) -> CaptionError:
    err = body.get("error") if isinstance(body, dict) else None
    err = err if isinstance(err, dict) else {}
    type_ = safe_code(err.get("type"))
    detail = f"http {status}{f' {type_}' if type_ else ''}"
    if status in (401, 403) or type_ in ("authentication_error", "permission_error"):
        return CaptionError("AUTH", detail)
    if status == 404 or type_ == "not_found_error":
        return CaptionError("MODEL", detail)
    # 잔액 부족은 400(invalid_request_error)로 오며 메시지에만 나타난다. 메시지는 판별에만 쓰고 노출하지 않는다.
    message = err.get("message")
    if status == 429 or (status == 400 and isinstance(message, str) and _BILLING.search(message)):
        return CaptionError("RATE_LIMIT", detail)
    if status in (408, 529) or status >= 500 or type_ == "overloaded_error":
        return CaptionError("PROVIDER_ERROR", detail)
    return CaptionError("PROVIDER_ERROR", detail, f"공급자가 요청을 거부했습니다({detail}). 사진 형식과 모델 설정을 확인하세요.")


def _extract_text(json: dict[str, Any]) -> str:
    stop = json.get("stop_reason")
    if stop in ("refusal", "max_tokens"):
        raise CaptionError("INVALID_RESPONSE", f"stop {stop}")
    content = json.get("content")
    parts = content if isinstance(content, list) else []
    text = "".join(p["text"] if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str) else "" for p in parts)
    if not js_trim(text):
        raise CaptionError("INVALID_RESPONSE", "no-text")
    return text


class ClaudeProvider:
    id = "anthropic"
    label = "Anthropic Claude"
    defaultModel = CLAUDE_DEFAULT_MODEL
    keyEnvName = "ANTHROPIC_API_KEY"
    dataNotice = "API 로 보낸 내용은 기본적으로 모델 학습에 쓰이지 않으며 입출력은 보통 30일 이내에 삭제됩니다. 일부 모델은 30일 보관이 필수이거나, 정책 위반이 의심되면 더 오래 보관될 수 있습니다."

    def __init__(self, fetch: FetchLike | None = None, base_url: str = ANTHROPIC_BASE_URL):
        self._fetch: FetchLike = fetch or default_fetch
        self._base_url = base_url

    def destination(self) -> str:
        return url_host(self._base_url)

    def is_key_configured(self, env: dict[str, str | None]) -> bool:
        return bool(js_trim(env.get("ANTHROPIC_API_KEY") or ""))

    async def generate(self, input: VisionCaptionInput, env: dict[str, str | None]) -> str:
        key = js_trim(env.get("ANTHROPIC_API_KEY") or "")
        if not key:
            raise CaptionError("NO_KEY")
        body = await post_json(
            self._fetch,
            f"{self._base_url}/v1/messages",
            {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION},
            build_claude_request(input),
            input.timeoutMs,
            classify_claude_failure,
        )
        return _extract_text(body)
