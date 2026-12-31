"""OpenAI Responses API 공급자.

- 키는 로컬 백엔드 환경 변수 OPENAI_API_KEY 에서만 읽는다 (반환·로그·저장 금지).
- store:false, 도구(웹 검색 등) 미사용. 모델에는 처리된 사진 1장과 사용자가 확인한 공간 라벨만 보낸다.
"""

from __future__ import annotations

from typing import Any

from realestate.lib.ai.instructions import caption_task
from realestate.lib.ai.types import CaptionError, VisionCaptionInput
from realestate.lib.jsutil import js_trim
from realestate.server.ai.http import b64, post_json, safe_code, url_host
from realestate.server.ai.network import FetchLike, default_fetch

OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"
OPENAI_DEFAULT_MODEL = "gpt-5.4-mini"


def build_openai_request(input: VisionCaptionInput) -> dict[str, Any]:
    t = input.task or caption_task(input.spaceLabel, input.noteFacts)
    content: list[dict[str, Any]] = [{"type": "input_text", "text": t.userText}]
    if input.image:
        content.append({"type": "input_image", "image_url": f"data:{input.image.mimeType};base64,{b64(input.image.bytes)}"})
    return {
        "model": input.model,
        "store": False,
        "instructions": t.instructions,
        "input": [{"role": "user", "content": content}],
        "text": {"format": {"type": "json_schema", "name": t.name, "strict": True, "schema": t.schema}},
        "max_output_tokens": t.maxOutputTokens if t.maxOutputTokens is not None else 1500,
    }


def classify_openai_failure(status: int, body: Any) -> CaptionError:
    """HTTP 실패를 사용자 안내용 오류로 분류한다. 공급자 원문 메시지는 키 조각이 섞일 수 있어 사용하지 않는다."""
    err = body.get("error") if isinstance(body, dict) else None
    err = err if isinstance(err, dict) else {}
    code = safe_code(err.get("code")) or safe_code(err.get("type"))
    detail = f"http {status}{f' {code}' if code else ''}"
    if status in (401, 403):
        return CaptionError("AUTH", detail)
    if status == 404 or (status == 400 and "model" in (code or "").lower()):
        return CaptionError("MODEL", detail)
    if status == 429:
        return CaptionError("RATE_LIMIT", detail)
    if status == 408 or status >= 500:
        return CaptionError("PROVIDER_ERROR", detail)
    return CaptionError("PROVIDER_ERROR", detail, f"공급자가 요청을 거부했습니다({detail}). 사진 형식과 모델 설정을 확인하세요.")


def _extract_text(json: dict[str, Any]) -> str:
    if json.get("status") == "incomplete":
        raise CaptionError("INVALID_RESPONSE", "incomplete")
    out_text = json.get("output_text")
    if isinstance(out_text, str) and out_text:
        return out_text
    output = json.get("output")
    for item in output if isinstance(output, list) else []:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        contents = item.get("content")
        for c in contents if isinstance(contents, list) else []:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "refusal":
                raise CaptionError("INVALID_RESPONSE", "refusal")
            if c.get("type") == "output_text" and isinstance(c.get("text"), str):
                return c["text"]
    raise CaptionError("INVALID_RESPONSE", "no-output-text")


class OpenAiProvider:
    id = "openai"
    label = "OpenAI"
    defaultModel = OPENAI_DEFAULT_MODEL
    keyEnvName = "OPENAI_API_KEY"
    dataNotice = "응답을 저장하지 않도록(store:false) 요청하지만, 공급자의 오남용 감시용 로그가 기본 최대 30일 보관될 수 있습니다. API 로 보낸 내용은 기본적으로 모델 학습에 쓰이지 않습니다."

    def __init__(self, fetch: FetchLike | None = None, url: str | None = None):
        self._fetch: FetchLike = fetch or default_fetch
        self._url = url or OPENAI_RESPONSES_URL

    def destination(self) -> str:
        try:
            return url_host(self._url)
        except ValueError:
            return self._url

    def is_key_configured(self, env: dict[str, str | None]) -> bool:
        return bool(js_trim(env.get("OPENAI_API_KEY") or ""))

    async def generate(self, input: VisionCaptionInput, env: dict[str, str | None]) -> str:
        key = js_trim(env.get("OPENAI_API_KEY") or "")
        if not key:
            raise CaptionError("NO_KEY")
        body = await post_json(
            self._fetch,
            self._url,
            {"authorization": f"Bearer {key}"},
            build_openai_request(input),
            input.timeoutMs,
            classify_openai_failure,
        )
        return _extract_text(body)
