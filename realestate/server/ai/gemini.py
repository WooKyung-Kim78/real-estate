"""Google Gemini (Generative Language API) 공급자.

주의: Google AI Studio 의 **무료 구간** 키는 보낸 프롬프트·이미지가 Google 제품 개선에 쓰일 수 있다. 실제 매물 사진은 유료(결제 연결) 키로만 보내야 한다.
키는 x-goog-api-key 헤더로 보내고(주소에 넣지 않아 로그에 남지 않음), 모델에는 처리된 사진 1장과 공간 라벨만 보낸다.
"""

from __future__ import annotations

import re
from typing import Any

from realestate.lib.ai.instructions import caption_task
from realestate.lib.ai.types import CaptionError, VisionCaptionInput
from realestate.lib.jsutil import js_trim
from realestate.server.ai.http import b64, post_json, safe_code, url_host
from realestate.server.ai.network import FetchLike, default_fetch

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com"
# 시작값이며 설정에서 바꿀 수 있다. 계정에서 쓸 수 있는 모델인지는 연결 테스트가 확인한다.
GEMINI_DEFAULT_MODEL = "gemini-3.5-flash-lite"

_MODEL_ID = re.compile(r"[A-Za-z0-9._-]{1,80}")


def to_gemini_schema(s: dict[str, Any]) -> dict[str, Any]:
    """공통 JSON Schema → Gemini responseSchema(OpenAPI 부분집합). 길이·문장 수 제한은 서버의 검증이 최종 판단한다.

    type 은 대문자, ['string','null'] 은 nullable, additionalProperties 는 지원하지 않으므로 제거한다.
    """
    out: dict[str, Any] = {}
    type_ = s.get("type")
    if isinstance(type_, list):
        if "null" in type_:
            out["nullable"] = True
        type_ = next((t for t in type_ if t != "null"), None)
    if type_:
        out["type"] = str(type_).upper()
    if isinstance(s.get("enum"), list):
        out["enum"] = [v for v in s["enum"] if v is not None]
    if s.get("properties"):
        out["properties"] = {k: to_gemini_schema(v) for k, v in s["properties"].items()}
    if s.get("required"):
        out["required"] = s["required"]
    if s.get("items"):
        out["items"] = to_gemini_schema(s["items"])
    return out


def build_gemini_request(input: VisionCaptionInput) -> dict[str, Any]:
    t = input.task or caption_task(input.spaceLabel, input.noteFacts)
    parts: list[dict[str, Any]] = [{"text": t.userText}]
    if input.image:
        parts.append({"inline_data": {"mime_type": input.image.mimeType, "data": b64(input.image.bytes)}})
    return {
        "systemInstruction": {"parts": [{"text": t.instructions}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": to_gemini_schema(t.schema),
            "maxOutputTokens": t.maxOutputTokens if t.maxOutputTokens is not None else 1500,
            "temperature": 0.3,
        },
    }


def classify_gemini_failure(status: int, body: Any) -> CaptionError:
    """Google API 오류는 HTTP 400 으로 ‘키 무효’를 보내기도 하므로 error.status 와 details[].reason 으로 구분한다."""
    err = body.get("error") if isinstance(body, dict) else None
    err = err if isinstance(err, dict) else {}
    gstatus = safe_code(err.get("status"))
    details = err.get("details")
    reason = next(
        (
            r
            for r in (safe_code(d.get("reason") if isinstance(d, dict) else None) for d in (details if isinstance(details, list) else []))
            if r
        ),
        None,
    )
    detail = f"http {status}{f' {gstatus}' if gstatus else ''}{f' {reason}' if reason else ''}"
    if status in (401, 403) or reason == "API_KEY_INVALID" or gstatus in ("UNAUTHENTICATED", "PERMISSION_DENIED"):
        return CaptionError("AUTH", detail)
    if status == 404 or gstatus == "NOT_FOUND":
        return CaptionError("MODEL", detail)
    if status == 429 or gstatus == "RESOURCE_EXHAUSTED":
        return CaptionError("RATE_LIMIT", detail)
    if status == 408 or status >= 500:
        return CaptionError("PROVIDER_ERROR", detail)
    return CaptionError("PROVIDER_ERROR", detail, f"공급자가 요청을 거부했습니다({detail}). 사진 형식과 모델 설정을 확인하세요.")


def _extract_text(json: dict[str, Any]) -> str:
    feedback = json.get("promptFeedback")
    if isinstance(feedback, dict) and feedback.get("blockReason"):
        raise CaptionError("INVALID_RESPONSE", f"blocked {safe_code(feedback['blockReason']) or ''}".strip())
    candidates = json.get("candidates")
    cand = candidates[0] if isinstance(candidates, list) and candidates else None
    if not isinstance(cand, dict):
        raise CaptionError("INVALID_RESPONSE", "no-candidates")
    finish = safe_code(cand.get("finishReason"))
    if finish and finish not in ("STOP", "FINISH_REASON_UNSPECIFIED"):
        raise CaptionError("INVALID_RESPONSE", f"finish {finish}")
    content = cand.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    text = "".join(
        p["text"] if isinstance(p, dict) and isinstance(p.get("text"), str) else "" for p in (parts if isinstance(parts, list) else [])
    )
    if not js_trim(text):
        raise CaptionError("INVALID_RESPONSE", "no-text")
    return text


class GeminiProvider:
    id = "gemini"
    label = "Google Gemini"
    defaultModel = GEMINI_DEFAULT_MODEL
    keyEnvName = "GEMINI_API_KEY"
    dataNotice = (
        "무료(체험) 키는 보낸 사진·내용이 Google 의 제품 개선에 사용될 수 있고 검토자가 볼 수 있습니다. "
        "실제 의뢰 매물 사진은 결제가 연결된 유료 키로만 보내세요. 유료 구간도 안전 점검용 로그가 일정 기간 보관될 수 있습니다."
    )

    def __init__(self, fetch: FetchLike | None = None, base_url: str = GEMINI_BASE_URL):
        self._fetch: FetchLike = fetch or default_fetch
        self._base_url = base_url

    def destination(self) -> str:
        return url_host(self._base_url)

    def is_key_configured(self, env: dict[str, str | None]) -> bool:
        return bool(js_trim(env.get("GEMINI_API_KEY") or ""))

    async def generate(self, input: VisionCaptionInput, env: dict[str, str | None]) -> str:
        key = js_trim(env.get("GEMINI_API_KEY") or "")
        if not key:
            raise CaptionError("NO_KEY")
        model = re.sub(r"^models/", "", input.model)
        if not _MODEL_ID.fullmatch(model):
            raise CaptionError("MODEL", "invalid-model-id")
        body = await post_json(
            self._fetch,
            f"{self._base_url}/v1beta/models/{model}:generateContent",
            {"x-goog-api-key": key},
            build_gemini_request(input),
            input.timeoutMs,
            classify_gemini_failure,
        )
        return _extract_text(body)
