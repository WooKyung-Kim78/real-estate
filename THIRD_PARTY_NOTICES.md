# 제3자 소프트웨어 고지 (Third-party notices)

이 프로그램(부동산 매물 쇼츠 제작기)은 아래 오픈소스·제3자 소프트웨어를 사용하거나 설치 파일에 포함합니다. 아래 표의 버전은 이 저장소를 개발·시험한 환경(Python 3.13)에 설치된 패키지의 PyPI 메타데이터를 읽은 값이며, 라이선스 표기는 각 패키지가 PyPI 에 밝힌 것을 옮긴 것입니다. 전체 라이선스 문구는 각 프로젝트 저장소와 PyPI 페이지, 설치된 패키지의 `dist-info` 폴더(`<가상환경>\Lib\site-packages\<이름>-<버전>.dist-info`)에 있습니다. 이 문서는 법률 자문이 아니며, 재배포(설치 파일 배포) 전에 아래 FFmpeg 항목의 조건을 확인하세요.

이 프로그램 자체의 소스 코드 라이선스는 이 문서에서 정하지 않습니다(저장소 소유자가 정합니다).

## 1. 직접 사용하는 패키지 (`pyproject.toml` 의 `dependencies`)

| 패키지 | 시험한 버전 | 라이선스 (PyPI 메타데이터) | 용도 |
| --- | --- | --- | --- |
| [NiceGUI](https://github.com/zauberzeug/nicegui) | 4.2.0 | MIT | 화면(웹 UI) 프레임워크 |
| [FastAPI](https://github.com/fastapi/fastapi) | 0.170.8 | MIT | API 서버 |
| [Starlette](https://github.com/encode/starlette) | 1.11.2 | BSD-3-Clause | FastAPI·NiceGUI 의 웹 기반 |
| [Uvicorn](https://github.com/encode/uvicorn) | 0.58.0 | BSD-3-Clause | 서버 실행 |
| [Pydantic](https://github.com/pydantic/pydantic) (+ pydantic-core) | 2.14.4 (2.50.5) | MIT | 데이터 검증 |
| [HTTPX](https://github.com/encode/httpx) | 0.29.0 | BSD-3-Clause | 외부 API 호출(AI·Google·업데이트 확인) |
| [Pillow](https://github.com/python-pillow/Pillow) | 13.0.0 | MIT-CMU (HPND 계열) | 글씨·카드 그리기, 사진 처리 |
| [NumPy](https://github.com/numpy/numpy) | 2.6.0 | BSD-3-Clause AND 0BSD AND MIT AND CC0-1.0 | 프레임 배열 처리 |
| [opencv-python-headless](https://github.com/opencv/opencv-python) | 5.1.0.95 | Apache-2.0 (OpenCV). 아래 2-2 참고 | 사진 확대·이동(워프) 합성 |
| [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) | 0.8.2 | BSD-2-Clause (패키지). **포함된 FFmpeg 실행 파일은 아래 2-1 참고** | FFmpeg 실행 파일 제공 |
| [cryptography](https://github.com/pyca/cryptography) | 51.0.1 | Apache-2.0 OR BSD-3-Clause | AES-256-GCM(API 키 암호화), Ed25519(업데이트 서명 검증) |
| [python-multipart](https://github.com/Kludex/python-multipart) | 0.0.37 | Apache-2.0 | 파일 업로드 |
| [PyPAC](https://github.com/carsonyl/pypac) | 0.19.0 | Apache-2.0 | 사내망 자동 프록시(PAC) 해석 |
| [truststore](https://github.com/sethmlarson/truststore) | 0.10.5 | MIT | 운영체제 인증서 저장소(Windows 저장소·macOS 키체인)로 TLS 검증 |

간접으로 설치되는 패키지(위 패키지가 의존하는 것들)도 설치 파일에 들어갑니다. 시험 환경에서 PyPI 메타데이터로 확인한 주요 항목: aiohttp(Apache-2.0 AND MIT)·aiofiles(Apache-2.0)·python-socketio·python-engineio·simple-websocket·wsproto·h11·anyio·attrs·idna·charset-normalizer·urllib3(MIT)·click·httpcore·itsdangerous·Jinja2·MarkupSafe·Pygments·python-dotenv·pycparser(BSD 계열)·requests·multidict·yarl·frozenlist·propcache·opentelemetry-api(Apache-2.0)·markdown2(MIT)·ifaddr(MIT)·typing-extensions·aiohappyeyeballs(PSF-2.0)·**certifi·bidict·publicsuffixlist(MPL-2.0)**·dukpy(MIT, JavaScript 엔진 Duktape 포함)·cffi(MIT-0)·tinycss2·webencodings(BSD 계열). docutils 는 PyPI 메타데이터에 Public Domain·BSD·GPL 이 함께 표기되어 있으니 **PyPI 메타데이터 참조**. 그 밖의 전체 목록과 정확한 문구는 `pip show <이름>` 또는 `python -m pip list` 후 각 패키지의 메타데이터로 확인할 수 있습니다.

## 2. 특별히 알려야 하는 항목

### 2-1. FFmpeg 실행 파일 (GPL) — 설치 파일에 포함됨

영상 인코딩·음악/음성 혼합에는 **FFmpeg 실행 파일**을 사용합니다. 프로그램은 `imageio-ffmpeg` 가 제공하는 `ffmpeg-win-x86_64-v9.0.2.exe`(시험 환경에서 `ffmpeg -version` 으로 확인: `ffmpeg version 9.0.2-essentials_build-www.gyan.dev`)를 쓰며, **설치 파일(Setup.exe)에도 이 실행 파일이 들어 있습니다.**

- 이 빌드의 설정(`configuration`)에는 **`--enable-gpl --enable-version3`** 가 있고 libx264·libx265 등 GPL 라이브러리가 포함되어 있습니다. 따라서 이 FFmpeg 실행 파일은 **GNU General Public License v3(GPLv3)** 조건으로 배포되는 것입니다. LGPL 빌드가 아닙니다.
- 이 프로그램은 FFmpeg 를 **별도의 프로세스(명령줄 실행)** 로 호출할 뿐, 코드를 링크하지 않습니다. FFmpeg 실행 파일은 수정하지 않고 그대로 포함합니다.
- **소스 코드:** FFmpeg 소스는 <https://ffmpeg.org/> (<https://ffmpeg.org/download.html>) 에서, 이 빌드를 만든 프로젝트 안내는 <https://www.gyan.dev/ffmpeg/builds/> 에서, 이 실행 파일을 파이썬 패키지로 배포하는 imageio-ffmpeg 프로젝트는 <https://github.com/imageio/imageio-ffmpeg> 에서 받을 수 있습니다. x264 는 <https://www.videolan.org/developers/x264.html>, x265 는 <https://www.x265.org/> 입니다.
- GPLv3 전문: <https://www.gnu.org/licenses/gpl-3.0.html>. 설치 파일을 배포하는 사람은 위 소스 출처를 사용자에게 알리고(이 문서가 그 안내입니다), 사용자가 FFmpeg 만 다른 빌드로 바꾸고 싶다면 환경 변수 `FFMPEG_BIN` 으로 다른 FFmpeg 를 지정할 수 있습니다(README 5장).
- 필요하면 LGPL 빌드의 FFmpeg 로 바꿔 배포할 수 있지만, 그 빌드에는 libx264 가 없어 영상 인코딩 방식을 바꿔야 합니다.

**macOS 앱(`RealEstateShorts.app`)의 FFmpeg:** macOS 용 앱에는 `imageio-ffmpeg` 의 macOS 실행 파일(`ffmpeg-macos-aarch64-*` 또는 `ffmpeg-macos-x86_64-*`, Apple 실리콘·Intel 빌드에 따라 다름)이 들어갑니다. **이 macOS 빌드의 라이선스(GPL 여부)와 구성은 위 Windows 빌드와 같다고 가정하지 마세요.** 이 문서는 그 값을 추정해 적지 않습니다. 확인 방법: CI(`.github/workflows/build-mac.yml`)의 ‘번들될 FFmpeg 정보’ 단계 로그(또는 Mac 에서 `python -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"` 로 나온 파일에 `-version` 실행)의 `configuration:` 줄에 `--enable-gpl`·`--enable-version3`·`--enable-nonfree` 가 있는지 보고, 그 결과에 맞춰 위 2-1 과 같은 고지(소스 출처·라이선스 전문)를 이 문서에 보완한 뒤 배포하세요. 사용자가 다른 FFmpeg 를 쓰려면 같은 방식으로 `FFMPEG_BIN` 을 지정합니다.

### 2-2. OpenCV 와 함께 들어 있는 FFmpeg 라이브러리 (LGPL)

`opencv-python-headless` 의 Windows 패키지에는 OpenCV 의 영상 입출력용 **FFmpeg 라이브러리(`opencv_videoio_ffmpeg*.dll`)가 함께 들어 있고, 이는 LGPL 2.1 조건**입니다(OpenCV 자체는 Apache-2.0). 이 프로그램은 OpenCV 로 사진을 변형하는 계산만 하며 영상 파일 입출력은 쓰지 않지만, 패키지 구성상 이 라이브러리가 설치 파일에 함께 들어갑니다. 소스는 <https://github.com/opencv/opencv-python> 와 <https://ffmpeg.org/> 에서 받을 수 있습니다.

### 2-3. 화면(웹 UI) 구성요소 — NiceGUI 가 포함

NiceGUI 패키지에는 브라우저에서 쓰는 아래 JavaScript/CSS/글꼴이 들어 있습니다(`nicegui\static`, 파일 머리말에서 확인한 버전).

| 구성요소 | 버전 | 라이선스 |
| --- | --- | --- |
| [Quasar Framework](https://github.com/quasarframework/quasar) | 2.35.3 | MIT |
| [Vue](https://github.com/vuejs/core) | 3.5.44 | MIT |
| [Socket.IO client](https://github.com/socketio/socket.io) | 4.8.4 | MIT |
| [Tailwind CSS](https://github.com/tailwindlabs/tailwindcss) (브라우저용 빌드) | 4.3.4 | MIT |
| [UnoCSS](https://github.com/unocss/unocss) | PyPI 메타데이터·NiceGUI 패키지 참조 | MIT |
| [DOMPurify](https://github.com/cure53/DOMPurify) | 3.5.1 | Apache-2.0 또는 MPL-2.0 (파일 머리말 표기) |
| [Material Icons](https://github.com/google/material-design-icons) 글꼴 | NiceGUI 포함본 | Apache-2.0 |

NiceGUI 는 그 밖에 이 앱이 쓰지 않는 선택 요소(표·차트·3D 등)의 JavaScript 라이브러리도 패키지에 담고 있습니다. 그 라이선스는 NiceGUI 의 저장소(<https://github.com/zauberzeug/nicegui>)와 패키지 안내를 따릅니다.

### 2-4. 설치 파일을 만드는 도구

| 도구 | 라이선스 | 비고 |
| --- | --- | --- |
| [PyInstaller](https://github.com/pyinstaller/pyinstaller) 6.22.3 | GPLv2 이상 **+ 예외 조항**(PyInstaller 로 만든 프로그램은 상용을 포함해 어떤 라이선스로도 배포 가능, 부트로더 예외) | 프로그램을 하나의 실행 폴더로 묶는 빌드 도구. 부트로더(작은 실행 파일)가 설치 파일에 들어가지만 예외 조항이 적용됩니다 |
| [pyinstaller-hooks-contrib](https://github.com/pyinstaller/pyinstaller-hooks-contrib) 2026.11 | PyPI 메타데이터 참조 (Apache-2.0 / GPLv2 분류 병기) | 빌드 시에만 사용 |
| [Python](https://www.python.org/) (CPython) 3.13 | PSF License | 설치 파일에 인터프리터가 포함됩니다(그 안의 OpenSSL·SQLite 등은 Python 배포판의 안내 참조) |
| [Inno Setup](https://jrsoftware.org/isinfo.php) 6 | Inno Setup License (<https://jrsoftware.org/files/is/license.txt>) | Windows 설치 파일 생성 도구. 설치 파일을 만들 때만 필요하며 별도 설치합니다. `Korean.isl` 은 Inno Setup 비공식 번역 파일로 해당 파일의 안내를 따릅니다. macOS 앱(.app·.zip·.dmg)은 PyInstaller 와 macOS 기본 도구(`codesign`·`ditto`·`hdiutil`)로 만들며 Inno Setup 은 쓰지 않습니다 |

개발·시험에만 쓰고 설치 파일에는 넣지 않는 도구: pytest(MIT), pytest-asyncio(Apache-2.0), ruff(MIT).

## 3. 글꼴·음악·샘플·기타 자료

- **글꼴 (빙그레 삼양체):** 글꼴 파일(`BinggraeSamanco.ttf`, `BinggraeSamanco-Bold.ttf`)은 **저장소에 포함하지 않습니다.** 빙그레 서체의 사용·재배포 조건은 제공처에서 직접 확인해야 하며, **라이선스를 확인하기 전에는 Git 에 올리거나 설치 파일에 넣어 배포하지 마세요**(`public/fonts/` 의 글꼴 파일은 `.gitignore` 로 제외되어 있지만, `packaging\build.ps1` 은 그 폴더에 파일이 있으면 설치 파일에 포함합니다). 글꼴 파일이 없으면 영상 글씨는 시스템 고딕(Windows 맑은 고딕, macOS 애플 SD 산돌고딕 Neo, Linux Noto Sans CJK)으로 대체됩니다. macOS 시스템 글꼴은 앱에 포함되지 않고 사용자 Mac 의 글꼴을 읽어 쓸 뿐입니다.
- **배경 음악:** `public/music` 의 `bright-morning.wav`, `calm-evening.wav` 는 이 프로젝트의 코드(`python -m realestate.cli.make_music`)가 **직접 합성한 곡**이라 별도 저작권 이용 허락이 필요하지 않습니다. 다른 음악 파일을 넣을 때는 사용 권한을 직접 확인하세요.
- **샘플 이미지·데이터:** `public/sample-media/*.png` 는 코드로 직접 그린 단색 도형 이미지, `samples/` 의 CSV·JSON 은 가상 데이터입니다.
- **아이콘:** 설치 파일 아이콘은 `packaging/make_icon.py` 가 직접 그립니다.
- **Windows·macOS 한국어 음성(TTS):** ‘내 PC 한국어 음성’(Windows)과 ‘내 Mac 한국어 음성’(macOS, `say` 명령)은 사용자 PC·Mac 에 설치된 운영체제 음성을 호출하는 기능이며 음성 데이터는 이 프로그램에 포함되지 않습니다. 해당 음성의 사용 조건은 Microsoft·Apple 의 안내를 따릅니다.
- **외부 서비스:** OpenAI·Google(Gemini, YouTube Data API)·Anthropic 의 API 는 사용자가 본인 키·계정으로 직접 호출하며, 각 서비스의 이용 약관과 정책이 적용됩니다. 이 프로그램은 서비스 이용 권한을 대신 부여하지 않습니다.
