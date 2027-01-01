"""업데이트 정보(version.json)를 만든다. 설치 파일의 SHA-256·크기를 계산하고, 비공개 키를 주면 서명(Ed25519)도 넣는다.

사용법 (Windows 설치 파일 하나):
  python tools/make_version_json.py --installer dist\\installer\\RealEstateShorts-Setup-2.1.0.exe \\
      --url https://github.com/<계정>/<저장소>/releases/download/v2.1.0/RealEstateShorts-Setup-2.1.0.exe \\
      --notes "변경 내용 1" --notes "변경 내용 2" [--min-version 2.0.0] [--private-key update-private.pem] [--out dist\\version.json]

운영체제별 파일을 한 version.json 으로 합치기 (--installer/--url 은 --windows/--windows-url 과 같다):
  python tools/make_version_json.py --version 2.1.0 --notes "변경 내용" \\
      --windows dist/installer/RealEstateShorts-Setup-2.1.0.exe --windows-url https://…/RealEstateShorts-Setup-2.1.0.exe \\
      --mac-arm64 dist/RealEstateShorts-2.1.0-mac-arm64.zip --mac-arm64-url https://…/RealEstateShorts-2.1.0-mac-arm64.zip \\
      --mac-x86_64 dist/RealEstateShorts-2.1.0-mac-x86_64.zip --mac-x86_64-url https://…/RealEstateShorts-2.1.0-mac-x86_64.zip
  결과: {"version", "notes", "installer"(Windows 가 있을 때만, 예전 앱 호환), "installers": {"win32": …, "darwin-arm64": …, "darwin-x86_64": …}}
  맥(macOS)은 RealEstateShorts.app 을 담은 .zip(자동 업데이트용)을 주소로 올린다. .dmg 는 처음 설치용이다.

  --merge dist/version.json  이미 만든 같은 버전의 version.json 을 읽어 그 안의 다른 운영체제 항목은 그대로 두고, 이번에 준 파일의 항목만 바꾼다
  (Windows 와 Mac 을 따로 빌드할 때 차례로 합친다. 버전이 다르면 무시하고 새로 만든다).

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
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from realestate.updater import UpdateError, build_multi_version_document, check_url, load_private_key, public_key_b64
from realestate.version import __version__

PLATFORMS: tuple[tuple[str, str, str], ...] = (
    ("windows", "win32", "Windows"),
    ("mac-arm64", "darwin-arm64", "Mac(Apple 실리콘)"),
    ("mac-x86_64", "darwin-x86_64", "Mac(Intel)"),
)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="version.json 만들기")
    p.add_argument("--installer", type=Path, help="빌드한 Windows 설치 파일 경로 (--windows 와 같다)")
    p.add_argument("--url", help="Windows 설치 파일이 올라갈 https 주소 (--windows-url 과 같다)")
    for name, _key, label in PLATFORMS:
        p.add_argument(f"--{name}", type=Path, help=f"{label} 용 파일 경로")
        p.add_argument(f"--{name}-url", help=f"{label} 용 파일이 올라갈 https 주소")
    p.add_argument("--version", default=__version__, help="새 버전 (기본: realestate/version.py)")
    p.add_argument("--notes", action="append", default=[], help="변경 내용 한 줄 (여러 번 지정 가능)")
    p.add_argument("--min-version", help="이 버전보다 낮은 프로그램은 필수 업데이트로 표시")
    p.add_argument("--private-key", type=Path, help="Ed25519 비공개 키 파일 (PEM 또는 base64)")
    p.add_argument("--merge", type=Path, help="이미 만든 같은 버전의 version.json 에 이번 항목만 덧씌운다")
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

    if a.installer and a.windows:
        p.error("--installer 와 --windows 는 함께 쓸 수 없습니다")
    if a.url and a.windows_url:
        p.error("--url 과 --windows-url 은 함께 쓸 수 없습니다")
    a.windows, a.windows_url = a.windows or a.installer, a.windows_url or a.url

    artifacts: dict[str, tuple[Path, str]] = {}
    for name, plat, label in PLATFORMS:
        attr = name.replace("-", "_")
        path: Path | None = getattr(a, attr)
        url: str | None = getattr(a, attr + "_url")
        if path is None and url is None:
            continue
        if path is None or url is None:
            p.error(f"--{name} 과 --{name}-url 을 함께 주세요")
        if not path.is_file():
            print(f"{label} 파일이 없습니다: {path}", file=sys.stderr)
            return 1
        artifacts[plat] = (path, url)
    if not artifacts:
        p.error("--windows/--windows-url, --mac-arm64/--mac-arm64-url, --mac-x86_64/--mac-x86_64-url 중 하나 이상이 필요합니다")

    base: dict[str, Any] | None = None
    if a.merge and a.merge.is_file():
        try:
            loaded = json.loads(a.merge.read_text(encoding="utf-8-sig"))
            base = loaded if isinstance(loaded, dict) else None
        except (OSError, ValueError) as e:
            print(f"--merge 파일을 읽을 수 없습니다: {e}", file=sys.stderr)
            return 1
        if base is not None and base.get("version") != a.version:
            print(f"--merge 파일의 버전({base.get('version')})이 {a.version} 과 달라 무시하고 새로 만듭니다.", file=sys.stderr)
            base = None
    try:
        for _path, url in artifacts.values():
            check_url(url, "설치 파일")
        doc = build_multi_version_document(a.version, artifacts, a.notes, min_version=a.min_version, private_key=key, base=base)
    except UpdateError as e:
        print(e.message, file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"버전 형식 오류: {e}", file=sys.stderr)
        return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"version.json 을 만들었습니다: {a.out}")
    for _name, plat, label in PLATFORMS:
        inst = doc["installers"].get(plat)
        if inst:
            signed = "있음" if "signature" in inst else "없음"
            print(f"  {label} ({plat}) version {doc['version']} · sha256 {inst['sha256']} · {inst['size']:,} bytes · 서명 {signed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
