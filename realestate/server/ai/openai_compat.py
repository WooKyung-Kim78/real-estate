"""OpenAI 호환 Chat Completions 게이트웨이 공급자 (사내/사설 게이트웨이 등).

주소·표시 이름·JSON 모드는 사용자가 설정 화면에서 입력해 DB 에 저장하고, 키는 다른 공급자와 같이 암호화 보관소에 저장한다.
요청 본문에는 처리된 사진 1장과 사용자가 확인한 공간 라벨만 넣고 도구는 쓰지 않는다. 응답은 항상 pydantic 으로 다시 검증한다.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal
from urllib.parse import quote, urlsplit

from realestate.lib.ai.instructions import caption_task
from realestate.lib.ai.types import CaptionError, VisionCaptionInput
from realestate.lib.jsutil import js_trim
from realestate.server.ai.http import b64, post_json, url_host
from realestate.server.ai.network import FetchLike, default_fetch
from realestate.server.ai.openai import classify_openai_failure

JsonMode = Literal["json_schema", "prompt"]


@dataclass
class CompatConfig:
    baseUrl: str
    label: str
    defaultModel: str
    jsonMode: JsonMode

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> CompatConfig:
        return CompatConfig(
            baseUrl=str(d.get("baseUrl", "")),
            label=str(d.get("label", "")),
            defaultModel=str(d.get("defaultModel", "")),
            jsonMode="prompt" if d.get("jsonMode") == "prompt" else "json_schema",
        )


@dataclass
class CompatValidation:
    ok: bool
    config: CompatConfig | None = None
    message: str | None = None


def _fail(message: str) -> CompatValidation:
    return CompatValidation(False, message=message)


def validate_compat_input(raw: dict[str, Any], *, allow_loopback_http: bool = False) -> CompatValidation:
    """입력 검증. https 만 허용하며(allow_loopback_http 이면 루프백 http 도 허용), 주소에 인증정보·쿼리·해시가 있으면 거부한다.

    이 PC 의 서버가 이 주소로 요청을 보내므로(SSRF 위험) 설정 변경 요청은 CSRF 검사를 통과한 같은 출처의 요청만 받는다(server/http.py).
    """
    v = raw.get("baseUrl")
    base_url = js_trim(v) if isinstance(v, str) else ""
    try:
        u = urlsplit(base_url)
        _ = u.port  # 잘못된 포트는 여기서 ValueError
        valid = bool(u.scheme) and bool(u.hostname) and u.scheme.isascii()
    except ValueError:
        valid = False
    if not valid:
        return _fail("주소 형식이 올바르지 않습니다 (예: https://gateway.example.com/api/v2)")
    loopback = u.hostname in ("127.0.0.1", "localhost")
    if u.username or u.password or "@" in u.netloc:
        return _fail("주소에 사용자 이름·비밀번호를 넣을 수 없습니다")
    if u.query or u.fragment:
        return _fail("주소에 쿼리(?)나 해시(#)를 넣을 수 없습니다")
    if not (u.scheme == "https" or (u.scheme == "http" and loopback and allow_loopback_http)):
        return _fail("https 주소만 사용할 수 있습니다")
    if loopback and not allow_loopback_http:
        return _fail("서버 자신(localhost)을 가리키는 주소는 사용할 수 없습니다")
    label_raw = raw.get("label")
    label = (js_trim(label_raw) if isinstance(label_raw, str) else "")[:40] or "OpenAI 호환 API"
    json_mode: JsonMode = "prompt" if raw.get("jsonMode") == "prompt" else "json_schema"
    model_raw = raw.get("defaultModel")
    default_model = (js_trim(model_raw) if isinstance(model_raw, str) else "") or "gpt-5.1"
    # URL.toString() 과 같게 정규화: 소문자 호스트, 기본 포트 생략, 끝의 / 제거
    normalized = f"{u.scheme}://{url_host(base_url)}{quote(u.path, safe='/%:@!$&()*+,;=-._~')}".rstrip("/")
    return CompatValidation(True, config=CompatConfig(normalized, label, default_model, json_mode))


def build_compat_request(input: VisionCaptionInput, json_mode: JsonMode) -> dict[str, Any]:
    t = input.task or caption_task(input.spaceLabel, input.noteFacts)
    system = f"{t.instructions}\n\n다른 텍스트 없이 위 형식의 JSON 객체 하나만 출력하세요." if json_mode == "prompt" else t.instructions
    content: list[dict[str, Any]] = [{"type": "text", "text": t.userText}]
    if input.image:
        content.append({"type": "image_url", "image_url": {"url": f"data:{input.image.mimeType};base64,{b64(input.image.bytes)}"}})
    body: dict[str, Any] = {
        "model": input.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
    }
    if json_mode == "json_schema":
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": t.name, "strict": True, "schema": t.schema}}
    return body


def _extract_content(json: dict[str, Any]) -> str:
    choices = json.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices else None
    if not isinstance(choice, dict):
        raise CaptionError("INVALID_RESPONSE", "no-choices")
    finish = choice.get("finish_reason")
    if finish in ("length", "content_filter"):
        raise CaptionError("INVALID_RESPONSE", f"finish {finish}")
    msg = choice.get("message")
    msg = msg if isinstance(msg, dict) else {}
    if msg.get("refusal"):
        raise CaptionError("INVALID_RESPONSE", "refusal")
    c = msg.get("content")
    if isinstance(c, str) and js_trim(c):
        return c
    if isinstance(c, list):
        text = "".join(p["text"] if isinstance(p, dict) and isinstance(p.get("text"), str) else "" for p in c)
        if js_trim(text):
            return text
    raise CaptionError("INVALID_RESPONSE", "no-content")


class OpenAiCompatibleProvider:
    id = "openai-compatible"
    keyEnvName = "OPENAI_COMPAT_API_KEY"

    def __init__(self, cfg: CompatConfig, fetch: FetchLike | None = None):
        self._cfg = cfg
        self._fetch: FetchLike = fetch or default_fetch
        self.label = cfg.label
        self.defaultModel = cfg.defaultModel

    @property
    def dataNotice(self) -> str:
        return (
            f"사진은 사용자가 설정한 게이트웨이({self.destination()})로 전송됩니다. 보관·로그·학습 정책은 해당 게이트웨이 운영 주체의 정책을 따르며 "
            "이 앱이 확인하거나 통제할 수 없습니다. 개인 사업 자료를 조직(회사)의 AI 플랫폼으로 보내는 것이 허용되는지 먼저 확인하세요."
        )

    def destination(self) -> str:
        return url_host(self._cfg.baseUrl)

    def is_key_configured(self, env: dict[str, str | None]) -> bool:
        return bool(js_trim(env.get("OPENAI_COMPAT_API_KEY") or ""))

    async def generate(self, input: VisionCaptionInput, env: dict[str, str | None]) -> str:
        key = js_trim(env.get("OPENAI_COMPAT_API_KEY") or "")
        if not key:
            raise CaptionError("NO_KEY")
        body = await post_json(
            self._fetch,
            f"{self._cfg.baseUrl}/chat/completions",
            {"authorization": f"Bearer {key}"},
            build_compat_request(input, self._cfg.jsonMode),
            input.timeoutMs,
            classify_openai_failure,
        )
        return _extract_content(body)
