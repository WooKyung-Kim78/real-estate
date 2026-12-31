"""server/ai 테스트 공용 도우미 (테스트 파일이 아님)"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from realestate.lib.ai.types import CaptionError
from realestate.lib.samples import sample_project
from realestate.lib.schema import Project
from realestate.server.ai.network import FetchInit
from realestate.server.ai.openai import OpenAiProvider
from realestate.server.ai.registry import ProviderRegistry
from realestate.server.ai.service import AiService, AiServiceDeps, sha256_hex
from realestate.server.ai.settings import AiSettings, MemorySettingsStore, default_settings

ROOT = Path(__file__).resolve().parent.parent
SECRET = "sk-test-SECRET-KEY-0123456789"
GOOD = {
    "caption": "싱크대 옆으로 이어지는 조리대",
    "description": "주방 싱크대 옆으로 조리대가 이어져 있습니다.",
    "needsReview": False,
    "reviewReason": None,
}


def ok_response(text: str, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status, json={"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}
    )


def err_response(status: int, code: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "type": "x", "message": f"leak {SECRET} in message"}})


def jpeg_with_exif() -> bytes:
    """테스트용 JPEG (EXIF 설명에 비밀 문자열 포함)"""
    im = Image.open(ROOT / "public" / "sample-media" / "room-1.png").convert("RGB")
    exif = Image.Exif()
    exif[0x010E] = "GPS-SECRET-LOCATION"
    exif[0x8298] = "owner-name"
    out = io.BytesIO()
    im.save(out, format="JPEG", exif=exif.tobytes())
    return out.getvalue()


async def code_of(coro: Any) -> str | None:
    try:
        await coro
        return None
    except CaptionError as e:
        return e.code
    except Exception as e:  # noqa: BLE001
        return f"other:{e}"


@dataclass
class State:
    project: Project


@dataclass
class Setup:
    svc: AiService
    store: MemorySettingsStore
    calls: list[dict[str, Any]]
    logs: list[str]
    state: State
    original: bytes
    bytes: bytes
    registry: ProviderRegistry
    extra: dict[str, Any] = field(default_factory=dict)


def setup(
    *,
    fetch: Any = None,
    env: dict[str, str | None] | None = None,
    settings: dict[str, Any] | None = None,
    timeout_ms: int = 2000,
    max_concurrent: int | None = None,
) -> Setup:
    data = jpeg_with_exif()
    project = sample_project(approved=False)
    project = project.model_copy(
        update={
            "photos": [
                p.model_copy(
                    update={
                        "src": "local-media/p1.jpg",
                        "sha256": sha256_hex(data),
                        "spaceLabel": "주방",
                        "ai": p.ai.model_copy(update={"sendAllowed": True}),
                    }
                )
                if p.photoId == "p1"
                else p
                for p in project.photos
            ]
        }
    )
    calls: list[dict[str, Any]] = []

    async def default_fetch(url: str, init: FetchInit) -> httpx.Response:
        return ok_response(json.dumps(GOOD))

    inner = fetch or default_fetch

    async def recording(url: str, init: FetchInit) -> httpx.Response:
        calls.append({"url": url, "body": json.loads(init.body or b"{}"), "headers": init.headers})
        return await inner(url, init)

    registry = ProviderRegistry().register(OpenAiProvider(recording))
    base = default_settings(registry)
    values = {"enabled": True, "consent": {"provider": "openai", "acknowledgedAt": "x"}, **(settings or {})}
    store = MemorySettingsStore(AiSettings(**{**base.__dict__, **values}))
    logs: list[str] = []
    state = State(project)

    async def read_photo(src: str) -> bytes | None:
        return data

    deps = AiServiceDeps(
        registry=registry,
        store=store,
        env={"OPENAI_API_KEY": SECRET} if env is None else env,
        read_project=lambda pid: state.project if pid == "proj" else None,
        read_photo_file=read_photo,
        timeout_ms=timeout_ms,
        max_concurrent=max_concurrent,
        log=lambda m, f: logs.append(f"{m} {json.dumps(f, ensure_ascii=False)}"),
    )
    return Setup(AiService(deps), store, calls, logs, state, data, data, registry)
