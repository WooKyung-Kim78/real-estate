# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 설정 (macOS, onedir → .app). 빌드: packaging/build-mac.sh  또는  pyinstaller packaging/realestate-mac.spec --noconfirm
# 결과: dist/RealEstateShorts.app (실행 파일: Contents/MacOS/RealEstateShorts)
#
# packaging/realestate.spec(Windows)과 같은 자료·모듈을 포함한다.
# 포함: public/(글꼴·배경 음악·샘플 사진·favicon), samples/, NiceGUI 정적 파일·템플릿, FFmpeg 실행 파일(imageio_ffmpeg)
# 제외: data/(사용자 데이터), public/local-media/(사용자 사진), .env
# 글꼴(public/fonts/*.ttf)은 라이선스 때문에 저장소에 없다. 빌드 시점에 폴더에 있으면 포함하고, 없으면 시스템 글꼴로 대체된다.
#
# 환경 변수(모두 선택):
#   CODESIGN_IDENTITY Developer ID 서명 ID. 주면 PyInstaller 가 수집한 바이너리에 서명한다 (엔타이틀먼트: packaging/entitlements.plist)
# Apple 실리콘(M1 이상, arm64) 전용이다. 다른 아키텍처에서는 빌드를 거부한다.
import os
import platform
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

if platform.machine().lower() not in ("arm64", "aarch64"):
    raise SystemExit("이 프로그램의 Mac 판은 Apple 실리콘(M1 이상)만 지원합니다")

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 - PyInstaller 가 채운다
PUBLIC = ROOT / "public"

_m = re.search(r'^__version__\s*=\s*"([^"]+)"', (ROOT / "realestate" / "version.py").read_text(encoding="utf-8"), re.M)
if not _m:
    raise SystemExit("realestate/version.py 에서 __version__ 을 찾을 수 없습니다")
__version__ = _m.group(1)

APP_NAME = "RealEstateShorts"
DISPLAY_NAME = "부동산 매물 쇼츠 제작기"

datas = []
binaries = []

# 읽기 전용 자료: 실행 시 paths.asset_dir() 가 <번들 폴더>/public 을 본다
for sub in ("fonts", "music", "sample-media"):
    if (PUBLIC / sub).is_dir():
        datas.append((str(PUBLIC / sub), f"public/{sub}"))
if (PUBLIC / "favicon.svg").is_file():
    datas.append((str(PUBLIC / "favicon.svg"), "public"))
datas.append((str(ROOT / "samples"), "samples"))

fonts = [p for p in (PUBLIC / "fonts").glob("*") if p.suffix.lower() in (".ttf", ".otf", ".woff2")]
if not fonts:
    print("WARNING: public/fonts 에 글꼴 파일이 없어 번들에 글꼴이 포함되지 않습니다 (영상 자막은 시스템 글꼴로 대체됩니다).", file=sys.stderr)

# NiceGUI: 정적 파일(vue/js/css)·템플릿, 버전을 importlib.metadata 로 읽는다
datas += collect_data_files("nicegui")
datas += copy_metadata("nicegui")
# FFmpeg 실행 파일 (imageio_ffmpeg/binaries/ffmpeg-*; imageio_ffmpeg.get_ffmpeg_exe 가 번들 안에서 찾는다).
# 실행 권한과 서명은 packaging/build-mac.sh 가 번들을 만든 뒤 다시 확인한다.
datas += collect_data_files("imageio_ffmpeg", subdir="binaries")
datas += copy_metadata("imageio_ffmpeg")
# PAC(자동 프록시) 해석용: pypac 은 dukpy(JS 엔진)를 쓴다
datas += collect_data_files("dukpy")
binaries += collect_dynamic_libs("dukpy")
datas += collect_data_files("certifi")

hiddenimports = []
hiddenimports += collect_submodules("realestate")  # 화면 모듈과 cli.* 를 importlib 로 불러온다
hiddenimports += collect_submodules("uvicorn")
hiddenimports += collect_submodules("nicegui", filter=lambda n: not n.startswith("nicegui.testing"))
hiddenimports += collect_submodules("pypac")
hiddenimports += collect_submodules("dukpy")
hiddenimports += collect_submodules("truststore")
hiddenimports += collect_submodules("engineio") + collect_submodules("socketio")

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "tkinter", "IPython", "matplotlib", "ruff"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

icon = ROOT / "build" / "app.icns"  # packaging/make_icon.py 가 만든다
codesign_identity = os.environ.get("CODESIGN_IDENTITY") or None

exe_options = {}
if codesign_identity:
    exe_options["codesign_identity"] = codesign_identity
    exe_options["entitlements_file"] = str(ROOT / "packaging" / "entitlements.plist")

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    strip=False,
    upx=False,
    console=False,  # 창 없는 앱(.app). 출력은 실행기가 ~/Library/Logs/real-estate 로 보낸다
    argv_emulation=False,
    target_arch="arm64",
    **exe_options,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=APP_NAME)  # noqa: F821

app = BUNDLE(  # noqa: F821
    coll,
    name=f"{APP_NAME}.app",
    icon=str(icon) if icon.is_file() else None,
    bundle_identifier="kr.realestate.shorts",
    version=__version__,
    info_plist={
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": DISPLAY_NAME,
        "CFBundleShortVersionString": __version__,
        "CFBundleVersion": __version__,
        "CFBundleDevelopmentRegion": "ko",
        "CFBundleLocalizations": ["ko", "en"],
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "LSUIElement": False,
        "NSAppSleepDisabled": True,  # 창이 없는 서버 앱이 App Nap 으로 느려지지 않게 한다 (렌더·업로드 중)
        "NSHumanReadableCopyright": f"© {DISPLAY_NAME}",
    },
)
