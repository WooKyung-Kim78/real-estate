"""업데이트 정보(version.json)를 만든다. 설치 파일의 SHA-256·크기를 계산하고, 비공개 키를 주면 서명(Ed25519)도 넣는다.

사용법:
  python tools/make_version_json.py --installer dist\\installer\\RealEstateShorts-Setup-2.1.0.exe \\
      --url https://github.com/<계정>/<저장소>/releases/download/v2.1.0/RealEstateShorts-Setup-2.1.0.exe \\
      --notes "변경 내용 1" --notes "변경 내용 2" [--min-version 2.0.0] [--private-key update-private.pem] [--out dist\\version.json]

  --version 을 생략하면 realestate/version.py 의 __version__ 을 쓴다.
  만들어진 version.json 만 Cafe24 같은 정적 서버에 올리고(앱의 UPDATE_URL / DEFAULT_UPDATE_URL 이 가리키는 곳), 설치 파일은 GitHub Releases 에 올린다.

서명 키 준비 (한 번만, 비공개 키는 저장소에 올리지 않는다):
  openssl genpkey -algorithm ed25519 -out update-private.pem
  python tools/make_version_json.py --private-key update-private.pem --print-public-key
  → 출력된 값을 realestate/version.py 의 UPDATE_PUBLIC_KEY 에 넣고 다시 빌드한다.
  비공개 키 파일은 PEM(PKCS#8) 또는 원본 32바이트를 base64 로 쓴 한 줄 텍스트를 받는다.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from realestate.updater import UpdateError, build_version_document, check_url, load_private_key, public_key_b64
from realestate.version import __version__


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="version.json 만들기")
    p.add_argument("--installer", type=Path, help="빌드한 설치 파일 경로")
    p.add_argument("--url", help="설치 파일이 올라갈 https 주소 (GitHub Releases)")
    p.add_argument("--version", default=__version__, help="새 버전 (기본: realestate/version.py)")
    p.add_argument("--notes", action="append", default=[], help="변경 내용 한 줄 (여러 번 지정 가능)")
    p.add_argument("--min-version", help="이 버전보다 낮은 프로그램은 필수 업데이트로 표시")
    p.add_argument("--private-key", type=Path, help="Ed25519 비공개 키 파일 (PEM 또는 base64)")
    p.add_argument("--out", type=Path, default=Path("dist") / "version.json")
    p.add_argument("--print-public-key", action="store_true", help="비공개 키에 해당하는 공개 키(UPDATE_PUBLIC_KEY 값)만 출력")
    a = p.parse_args(argv)

    key = None
    if a.private_key:
        try:
            key = load_private_key(a.private_key.read_bytes())
        except (OSError, ValueError) as e:
            print(f"비공개 키를 읽을 수 없습니다: {e}", file=sys.stderr)
            return 1
    if a.print_public_key:
        if key is None:
            print("--private-key 가 필요합니다", file=sys.stderr)
            return 1
        print(public_key_b64(key))
        return 0
    if not a.installer or not a.url:
        p.error("--installer 와 --url 이 필요합니다")
    if not a.installer.is_file():
        print(f"설치 파일이 없습니다: {a.installer}", file=sys.stderr)
        return 1
    try:
        check_url(a.url, "설치 파일")
        doc = build_version_document(a.version, a.installer, a.url, a.notes, min_version=a.min_version, private_key=key)
    except UpdateError as e:
        print(e.message, file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"버전 형식 오류: {e}", file=sys.stderr)
        return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    inst = doc["installer"]
    print(f"version.json 을 만들었습니다: {a.out}")
    print(f"  version {doc['version']} · sha256 {inst['sha256']} · {inst['size']:,} bytes · 서명 {'있음' if key else '없음'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
