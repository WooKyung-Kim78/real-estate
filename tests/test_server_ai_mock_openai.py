"""모의 OpenAI 서버(realestate.cli.mock_openai)와 실제 네트워크 계층(httpx) 연동"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator

import pytest

from realestate.cli.mock_openai import MockOpenAiServer
from realestate.lib.ai.guard import parse_model_json
from realestate.lib.ai.intake import intake_task
from realestate.lib.ai.types import CaptionError, StructuredTask, VisionCaptionInput, VisionImage
from realestate.server.ai.network import create_ai_network
from realestate.server.ai.registry import build_registry


@pytest.fixture
def mock_server() -> Iterator[Callable[[str], str]]:
    servers: list[MockOpenAiServer] = []

    def start(mode: str) -> str:
        s = MockOpenAiServer(0, mode, quiet=True)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        servers.append(s)
        return f"http://127.0.0.1:{s.server_address[1]}/v1/responses"

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


async def call(url: str, task: StructuredTask | None = None) -> str:
    net = create_ai_network({})
    try:
        provider = build_registry(env={"OPENAI_RESPONSES_URL_LOCAL_TEST": url}, network=net).get("openai")
        assert provider is not None
        image = None if task else VisionImage("image/jpeg", b"\x01")
        return await provider.generate(VisionCaptionInput(model="m", image=image, task=task, timeoutMs=5000), {"OPENAI_API_KEY": "k"})
    finally:
        await net.aclose()


async def test_ok_mode_returns_valid_captions(mock_server: Callable[[str], str]) -> None:
    url = mock_server("ok")
    assert parse_model_json(await call(url)).caption == "모의 자막 1번 사진"
    assert parse_model_json(await call(url)).caption == "모의 자막 2번 사진"


@pytest.mark.parametrize(("mode", "code"), [("auth", "AUTH"), ("rate", "RATE_LIMIT"), ("model", "MODEL")])
async def test_error_modes(mock_server: Callable[[str], str], mode: str, code: str) -> None:
    with pytest.raises(CaptionError) as e:
        await call(mock_server(mode))
    assert e.value.code == code


async def test_badjson_mode_and_intake_example(mock_server: Callable[[str], str]) -> None:
    with pytest.raises(CaptionError) as e:
        parse_model_json(await call(mock_server("badjson")))
    assert e.value.code == "INVALID_RESPONSE"
    # 매물 메모 정리 요청에는 고정 예시를 돌려준다
    raw = await call(mock_server("ok"), intake_task("메모"))
    assert json.loads(raw)["complexName"] == "엠베시애비뉴빌"
