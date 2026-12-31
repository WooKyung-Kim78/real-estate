"""프로그램 버전과 업데이트 설정의 단일 출처. pyproject.toml 은 이 파일의 __version__ 을 읽는다(동적 버전)."""

__version__ = "2.0.0"

# 업데이트 정보(version.json) 주소. 비어 있으면 업데이트 기능이 숨겨진다.
# 환경 변수/.env 의 UPDATE_URL 이 있으면 그 값이 우선한다. 예: "https://내도메인.co.kr/real-estate/version.json"
DEFAULT_UPDATE_URL = ""

# 설치 파일 서명 검증용 Ed25519 공개 키(원본 32바이트의 base64). 비워 두면 SHA-256 검증만 한다.
# 채우면 서명이 없거나 틀린 업데이트는 설치하지 않는다. 키 쌍 만들기: tools/make_version_json.py --help 참고.
UPDATE_PUBLIC_KEY = ""
