"""연결 테스트용 이미지."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image

from realestate.lib.ai.types import VisionImage


async def make_connection_test_image() -> VisionImage:
    """파란 배경 위의 빨간 사각형과 노란 원. 매물 사진이 아니며 개인정보가 없다."""
    size = 256
    y, x = np.mgrid[0:size, 0:size]
    raw = np.empty((size, size, 3), dtype=np.uint8)
    raw[:] = (30, 91, 216)
    raw[(x > 30) & (x < 120) & (y > 40) & (y < 130)] = (220, 40, 40)
    raw[(x - 180) ** 2 + (y - 170) ** 2 < 45**2] = (250, 210, 40)
    out = io.BytesIO()
    Image.fromarray(raw, "RGB").save(out, format="PNG")
    return VisionImage("image/png", out.getvalue())
