"""공급자 등록 구조. 등록된(= 실제 구현된) 공급자만 설정 화면에 선택지로 나타난다.

새 공급자는 VisionCaptionProvider 를 구현해 build_registry() 에 register() 한 줄만 추가하면 된다.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Literal
from urllib.parse import urlsplit

from realestate.lib.ai.types import VisionCaptionProvider
from realestate.server.ai.claude import ClaudeProvider
from realestate.server.ai.gemini import GeminiProvider
from realestate.server.ai.http import url_host
from realestate.server.ai.network import AiNetwork, NetworkMode, create_ai_network
from realestate.server.ai.openai import OpenAiProvider
from realestate.server.ai.openai_compat import CompatConfig, OpenAiCompatibleProvider


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, VisionCaptionProvider] = {}
        self._custom: set[str] = set()
        # 공급자 호출이 지나가는 네트워크 경로 (설정 화면 표시용)
        self.network_mode: NetworkMode = "direct"

    def register(self, p: VisionCaptionProvider, *, custom: bool = False) -> ProviderRegistry:
        self._providers[p.id] = p
        if custom:
            self._custom.add(p.id)
        return self

    def get(self, id: str) -> VisionCaptionProvider | None:
        return self._providers.get(id)

    def is_custom(self, id: str) -> bool:
        return id in self._custom

    def selectable(self) -> list[VisionCaptionProvider]:
        """선택 가능한 공급자 목록 (미구현 공급자는 포함되지 않는다)"""
        return list(self._providers.values())

    @property
    def default_id(self) -> str:
        items = self.selectable()
        if not items:
            raise RuntimeError("등록된 AI 공급자가 없습니다")
        return items[0].id


def local_test_endpoint(env: Mapping[str, str | None]) -> str | None:
    """개발·시험 전용: OPENAI_RESPONSES_URL_LOCAL_TEST 에 루프백(127.0.0.1/localhost) 주소를 주면 실제 OpenAI 대신 로컬 모의 서버로 보낸다.

    루프백이 아닌 주소는 무시한다 (API 키가 임의의 외부 주소로 나가지 않게 한다).
    """
    raw = env.get("OPENAI_RESPONSES_URL_LOCAL_TEST")
    if not raw:
        return None
    try:
        u = urlsplit(raw)
        if u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost"):
            return None
        out = f"http://{url_host(raw)}{u.path or '/'}"
        return out + (f"?{u.query}" if u.query else "") + (f"#{u.fragment}" if u.fragment else "")
    except ValueError:
        return None


PROVIDER_IDS: dict[Literal["openai", "gemini", "anthropic", "compat"], str] = {
    "openai": "openai",
    "gemini": "gemini",
    "anthropic": "anthropic",
    "compat": "openai-compatible",
}


_shared_network: AiNetwork | None = None


def shared_network() -> AiNetwork:
    """프로세스 환경 변수 기준의 공용 네트워크 계층 (연결·PAC 캐시를 요청 사이에 재사용한다)"""
    global _shared_network
    if _shared_network is None:
        _shared_network = create_ai_network(os.environ, system_proxy=True)
    return _shared_network


def build_registry(
    *,
    env: Mapping[str, str | None] | None = None,
    network: AiNetwork | None = None,
    compat: CompatConfig | None = None,
) -> ProviderRegistry:
    """공급자 목록을 만든다. OpenAI·Gemini·Claude 에 더해, 설정된 OpenAI 호환 API 가 있으면 그것도 포함한다.

    env 를 생략하면 프로세스 환경 변수와 공용 네트워크 계층을 쓰며, 이때만 Windows 시스템 프록시(인터넷 옵션)도 따른다.
    """
    e: Mapping[str, str | None] = env if env is not None else os.environ
    # 사내 PAC/프록시 환경을 위해 모든 공급자가 같은 네트워크 계층(AI_PAC_URL / AI_PROXY_URL)을 통해 호출한다
    net = network or (shared_network() if env is None else create_ai_network(e))
    registry = (
        ProviderRegistry()
        .register(OpenAiProvider(net.fetch, local_test_endpoint(e)))
        .register(GeminiProvider(net.fetch))
        .register(ClaudeProvider(net.fetch))
    )
    if compat:
        registry.register(OpenAiCompatibleProvider(compat, net.fetch), custom=True)
    registry.network_mode = net.mode
    return registry
