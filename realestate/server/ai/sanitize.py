"""외부 전송용 이미지 사본 (메타데이터 제거·축소)."""

from __future__ import annotations

import asyncio
import io
from dataclasses import dataclass
from typing import Literal

from PIL import Image, ImageCms, ImageOps

from realestate.lib.ai.types import CaptionError

AI_MAX_EDGE = 1280
_MAX_INPUT_PIXELS = 120_000_000


@dataclass
class SanitizedImage:
    bytes: bytes
    mimeType: Literal["image/jpeg"]
    width: int
    height: int


def _sanitize(data: bytes) -> SanitizedImage:
    with Image.open(io.BytesIO(data)) as im:
        if im.width * im.height > _MAX_INPUT_PIXELS:
            raise ValueError("too many pixels")
        im.load()
        profile = im.info.get("icc_profile")
        img = ImageOps.exif_transpose(im)
        if profile and img.mode in ("RGB", "RGBA"):
            try:
                src = ImageCms.ImageCmsProfile(io.BytesIO(profile))
                img = ImageCms.profileToProfile(img, src, ImageCms.createProfile("sRGB"), outputMode=img.mode)
            except (ImageCms.PyCMSError, OSError, ValueError):
                pass  # 프로파일을 읽지 못하면 변환하지 않는다
        img.info.clear()
        img.thumbnail((AI_MAX_EDGE, AI_MAX_EDGE), Image.Resampling.LANCZOS)
        if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            flat = Image.new("RGB", rgba.size, (255, 255, 255))
            flat.paste(rgba, mask=rgba.getchannel("A"))
            img = flat
        else:
            img = img.convert("RGB")
        out = io.BytesIO()
        # exif·icc 를 넘기지 않으므로 모든 메타데이터(GPS 위치정보 포함)가 빠진다
        img.save(out, format="JPEG", quality=85)
        return SanitizedImage(out.getvalue(), "image/jpeg", img.width, img.height)


async def sanitize_for_upload(data: bytes) -> SanitizedImage:
    """외부 전송용 사본을 메모리에서만 만든다 (원본 파일은 읽기만 하고 변경하지 않는다).

    - EXIF 방향을 적용한 뒤 EXIF·XMP·ICC 등 모든 메타데이터(GPS 위치정보 포함)를 제거하고 JPEG 로 다시 인코딩한다.
    - 긴 변 1280px 이하로 줄인다 (확대하지 않는다).
    """
    try:
        return await asyncio.to_thread(_sanitize, bytes(data))
    except Exception:  # noqa: BLE001 - 어떤 디코딩 실패든 IMAGE_ERROR 로 알린다
        raise CaptionError("IMAGE_ERROR") from None
