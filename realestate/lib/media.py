"""사진 경로 규칙.

- 'sample-media/…' : 저장소에 포함된 가상 샘플 (public/ 의 정적 파일)
- 'user-media/<파일명>' : 사용자가 올린 사진. 서버가 소유자 확인 후 /api/media/<파일명> 으로만 제공한다.
"""

from __future__ import annotations

import re

USER_MEDIA_PREFIX = "user-media/"
# 사진(jpg/png)과 아나운서 음성 클립(wav/mp3)이 같은 사용자 폴더에 해시 파일명으로 저장된다
USER_MEDIA_FILE_RE = re.compile(r"^[a-f0-9]{16,64}\.(?:jpg|jpeg|png|wav|mp3)\Z", re.IGNORECASE | re.ASCII)


def is_user_media(src: str) -> bool:
    return src.startswith(USER_MEDIA_PREFIX)


def user_media_file(src: str) -> str:
    return src[len(USER_MEDIA_PREFIX) :]


def media_mime(name: str) -> str:
    ext = name[name.rfind(".") + 1 :].lower()
    return "image/png" if ext == "png" else "audio/wav" if ext == "wav" else "audio/mpeg" if ext == "mp3" else "image/jpeg"


def photo_url(src: str, media_base: str = "/api/media") -> str:
    """브라우저 <img> 용 주소"""
    return f"{media_base}/{user_media_file(src)}" if is_user_media(src) else f"/{src}"
