# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 설정 (onedir). 빌드: packaging/build.ps1  또는  pyinstaller packaging/realestate.spec --noconfirm
# 결과: dist/RealEstateShorts/RealEstateShorts.exe (+ _internal/)
#
# 포함: public/(글꼴·배경 음악·샘플 사진·favicon), samples/, NiceGUI 정적 파일·템플릿, FFmpeg 실행 파일(imageio_ffmpeg)
# 제외: data/(사용자 데이터), public/local-media/(사용자 사진), .env
# 글꼴(public/fonts/*.ttf)은 라이선스 때문에 저장소에 없다. 빌드 시점에 폴더에 있으면 포함하고, 없으면 시스템 글꼴로 대체된다.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 - PyInstaller 가 채운다
PUBLIC = ROOT / "public"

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
# FFmpeg 실행 파일 (imageio_ffmpeg.get_ffmpeg_exe 가 번들 안에서 찾는다)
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

a = Analysis(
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
pyz = PYZ(a.pure)

icon = ROOT / "build" / "app.ico"  # packaging/make_icon.py 가 만든다

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RealEstateShorts",
    debug=False,
    strip=False,
    upx=False,
    console=True,  # 한글 오류·종료 안내가 보이도록 콘솔 창을 유지한다
    icon=str(icon) if icon.is_file() else None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="RealEstateShorts")
