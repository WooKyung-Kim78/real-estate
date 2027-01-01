# 부동산 매물 쇼츠 제작기 (Windows·Mac 설치형)

개업공인중개사가 의뢰받은 매물(아파트·오피스텔·빌라·상가·토지 등)의 실내 사진(최대 10장)과 확인된 매물 정보로 YouTube Shorts용 세로 영상(1080×1920, 30fps, H.264 MP4 + AAC 소리, 배경 음악·아나운서 음성 선택 가능, 약 45~65초)을 만들고, 아파트는 같은 단지의 **현재 호가**와 **최근 신고 실거래**를 비교해 카드로 넣는 Windows·Mac 로컬 앱이다.

- 스택: Python 3.11+ · FastAPI(API) + NiceGUI(화면) · SQLite · Pillow + OpenCV + FFmpeg(영상). **Node.js·Chrome·Remotion 은 쓰지 않는다.** 일반 사용자는 Windows 는 `Setup.exe`, Mac 은 `RealEstateShorts.app`(zip/dmg)으로 설치만 하면 되고 파이썬을 따로 설치하지 않는다(Mac 은 1-1장).
- **로그인 없음(한 사람·한 PC):** 계정·비밀번호·사용자 관리가 없다. 앱을 열면 바로 ‘내 매물’ 화면이고, 이 PC 의 사용자는 항상 하나뿐인 ‘관리자’(설정·AI·YouTube·업데이트 모두 사용 가능)다. 대신 `127.0.0.1` 에만 접속을 받고, 이 PC 의 브라우저에서 열려 있는 **다른 웹사이트가 앱의 주소로 요청을 보내지 못하게** 막는다(9장 ‘보안’).
- **매물 유형:** 아파트·오피스텔·빌라(다세대)·상가·토지·기타를 지원한다(직거래는 미지원, 검증에서 차단). **유형별 필수 표시 항목은 국토교통부고시 제2024-748호 제5·6조 기준으로 검증**한다(표: [docs/kr-listing-ad-rules.md §3-1](docs/kr-listing-ad-rules.md), 구현: [realestate/lib/property.py](realestate/lib/property.py)). 예: 아파트·오피스텔·빌라는 지번·건물의 동·방·욕실·관리비·주실 기준 방향, 상가는 건축물 용도·욕실(화장실)·**주된 출입구 기준 방향**(방 수·관리비는 생략 가능), 토지는 지목·면적·가격·거래 형태. 아파트가 아닌 유형은 단독주택 여부·용도 분류 같은 앱이 구분하지 못하는 예외가 있어 **검증이 항상 ‘수동 검토 필요’ 경고를 낸다**. **주변 매물 비교 카드는 아파트만** 지원한다(다른 유형은 카드를 생략하고 필수 표시는 유지).
- 지도는 **제외**. 배경 음악·아나운서 음성은 선택 기능이다(5장 ‘영상 소리’). YouTube 게시는 사용자가 직접 누르는 **비공개 업로드**만 지원한다(8장, 자동·예약 공개 없음).
- 실제 매물 자료와 사진은 기본적으로 외부 API로 보내지 않고 Git에 커밋하지 않는다 (`data/`, `out/`, `.env` 는 `.gitignore`). 선택 기능인 ‘AI 사진 설명’(7장)을 켜고 사진별로 전송을 허용한 경우에만, 처리한 사본이 선택한 공급자에 전송된다.
- 이 앱은 광고의 적법성이나 가격의 적정성을 **보증하지 않는다.** 규칙 근거는 [docs/kr-listing-ad-rules.md](docs/kr-listing-ad-rules.md).
- 제3자 소프트웨어(오픈소스·FFmpeg 등)의 라이선스 고지는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

목차: 1 설치(일반 사용자) · 1-1 Mac 설치·사용 · 2 개발자 실행 · 3 샘플·실거래 CSV · 4 앱 사용 · 5 렌더 엔진·영상 소리 · 6 검증·승인 · 7 AI 사진 설명 · 8 YouTube · 9 보안·매물 상태 · 10 배포·업데이트 운영 · 11 문제 해결 · 12 폴더 구조

## 1. 설치 (일반 사용자, Windows)

1. 받은 `RealEstateShorts-Setup-x.y.z.exe` 를 더블클릭한다. 관리자 권한은 필요 없고 `%LOCALAPPDATA%\Programs\RealEstateShorts` 에 설치된다. 바탕 화면 바로 가기는 설치 중 선택할 수 있다.
   - 코드 서명이 없는 설치 파일은 Windows 가 ‘Windows의 PC 보호’(SmartScreen) 경고를 띄울 수 있다. 받은 곳이 믿을 수 있는 곳이면 **추가 정보 → 실행** 을 누른다. 일부 백신이 새 프로그램을 의심할 수 있다.
2. 시작 메뉴의 **‘부동산 매물 쇼츠 제작기’** 를 연다. 검은 창(콘솔)이 뜨고 잠시 뒤 기본 브라우저에 앱이 열린다. **이 창은 앱의 일부이므로 사용하는 동안 닫지 않는다.** 창을 닫거나 `Ctrl+C` 를 누르면 앱이 끝난다(영상을 만들고 있었다면 중단된다).
3. 로그인 없이 바로 ‘내 매물’ 화면이 열린다. 계정이나 비밀번호를 만들 필요가 없다(9장).
4. 앱은 이 PC에서만 접속된다(`127.0.0.1`, 기본 포트 8787, 사용 중이면 다음 빈 포트). 한 PC(Windows 사용자 계정)에서 하나만 실행되고, 이미 실행 중이면 새로 띄우지 않고 열려 있는 앱의 주소를 브라우저로 연다. 같은 PC 의 다른 Windows 사용자 계정은 각자 자기 데이터 폴더를 쓴다.

**데이터 위치:** 설치판은 모든 데이터를 `%APPDATA%\real-estate` (예: `C:\Users\내이름\AppData\Roaming\real-estate`)에 둔다. 탐색기 주소창에 `%APPDATA%\real-estate` 를 붙여 넣으면 열린다.

| 파일/폴더 | 내용 |
| --- | --- |
| `app.db` (+ `app.db-wal`, `app.db-shm`) | 매물·승인 기록·설정·암호화된 API 키 (SQLite) |
| `users\local\` | 업로드 사진, 음성, 만든 영상(MP4) (`local` 은 이 PC 의 하나뿐인 사용자의 고정 이름) |
| `.dev-app-secret` | AI·YouTube 연결 정보를 암호화하는 키. **잃어버리면 저장된 AI 키를 다시 입력해야 한다** |
| `.env` | 선택 설정(없어도 된다). 견본은 저장소의 [.env.example](.env.example) |
| `tmp\`, `update-state.json`, `app.lock`, `instance.json` | 임시 파일·업데이트 상태·실행 중 표시 (백업 불필요) |

**백업·다른 PC로 이전:** 앱을 완전히 끝낸 뒤(검은 창 닫기) `%APPDATA%\real-estate` 폴더 전체를 복사해 둔다(USB·클라우드 등). 새 PC에는 Setup 을 설치하고, 앱을 한 번 실행했다가 끝낸 뒤 복사해 둔 폴더의 내용을 같은 위치에 덮어쓰고 다시 실행한다. 매물·사진·영상·AI 키가 그대로 보인다(`.dev-app-secret` 까지 복사해야 AI 키가 유지된다).

**이전 버전(로그인이 있던 버전)의 데이터:** 로그인이 없는 이 버전은 이전 버전의 `app.db` 를 읽지 않는다(시작할 때 “이전 버전의 데이터베이스라 사용할 수 없습니다” 로 안내하고 끝난다). 데이터가 필요 없으면 `app.db*` 와 `users\` 폴더를 지우거나 다른 곳으로 옮기고 다시 실행한다. 데이터 이전은 지원하지 않는다.

**업데이트:** 업데이트 주소가 설정된 배포판은 새 버전이 있으면 화면 위쪽에 안내가 나타난다. **[업데이트]** 를 눌러야만 내려받아(무결성 검증 후) 설치하며, 누르기 전에는 아무것도 설치하지 않는다. 설정 화면의 ‘프로그램 정보 / 업데이트’에서 지금 확인할 수도 있다. 운영 방법은 10장.

**제거:** Windows ‘설정 → 앱’ 에서 제거한다. **제거해도 `%APPDATA%\real-estate` 의 데이터는 지워지지 않는다**(필요 없으면 직접 삭제한다).

## 1-1. Mac 설치·사용 (macOS 12 이상)

Apple 실리콘(M1 이상)과 Intel Mac 모두 지원한다. 앱의 기능·화면은 Windows 판과 같고, 운영체제에 따라 다른 부분(데이터 폴더·글꼴·한국어 음성·업데이트 방식)만 아래에 적었다. **이 판은 Mac 이 없는 환경에서 만들어져 단위 시험과 GitHub Actions(실제 macOS 러너)로만 확인했다. 처음 배포하기 전에 1-1-6의 확인 목록을 실제 Mac 에서 한 번 해 보는 것을 권한다.**

### 1-1-1. 일반 사용자: 설치와 사용

1. 받을 파일을 고른다: `RealEstateShorts-x.y.z-mac-arm64.dmg`(Apple 실리콘) 또는 `RealEstateShorts-x.y.z-mac-x86_64.dmg`(Intel). 모르면 화면 왼쪽 위  메뉴 → ‘이 Mac에 관하여’의 칩/프로세서를 본다. `.zip` 도 같은 앱이 들어 있다(압축을 풀면 `RealEstateShorts.app`).
2. dmg 를 열어 `RealEstateShorts` 를 옆의 **`Applications`(응용 프로그램)** 폴더로 끌어 놓는다. **반드시 응용 프로그램 폴더로 옮긴 뒤 실행한다**(dmg 안이나 다운로드 폴더에서 바로 열면 앱이 읽기 전용 임시 경로에서 실행되어 나중에 자동 업데이트가 제자리를 바꾸지 못한다).
3. **처음 실행할 때 Gatekeeper 경고가 뜬다.** 이 앱은 Apple Developer ID 서명·공증을 하지 않은(임시 서명) 상태로 배포되기 때문이다(배포자가 Developer ID 로 서명·공증해 두었다면 경고가 없다, 1-1-3).
   - macOS 12~14: `RealEstateShorts` 를 **우클릭(또는 Control+클릭) → 열기 → 열기**.
   - macOS 15(Sequoia) 이상: 한 번 더블클릭해 경고를 닫은 뒤 **시스템 설정 → 개인정보 보호 및 보안 → 아래쪽 ‘그래도 열기’** 를 누르고 암호(또는 Touch ID)를 입력한다.
   - 그래도 “손상되었기 때문에 열 수 없습니다” 라면 터미널에서 `xattr -dr com.apple.quarantine /Applications/RealEstateShorts.app` 를 한 번 실행한다.
4. 실행하면 Dock 에 앱 아이콘이 나타나고 잠시 뒤 **기본 브라우저에 앱 화면이 열린다**(창이 따로 없고 화면은 브라우저다). 로그인 없이 바로 ‘내 매물’ 화면이 나온다. 접속 주소는 Windows 판과 같다(`127.0.0.1`, 기본 포트 8787, 사용 중이면 다음 빈 포트). 한 Mac 사용자 계정에서 하나만 실행된다.
5. **끝내려면:** 설정 화면 ‘프로그램 정보 / 업데이트’ 카드의 **[프로그램 종료]** 를 누르거나 Dock 의 앱 아이콘을 우클릭 → 종료(Dock 종료에 반응이 없으면 [프로그램 종료] 버튼을 쓴다). 영상을 만드는 중이었다면 중단된다. 앱이 이미 실행 중일 때 Finder 에서 앱을 또 열면 새 창이 뜨지 않으니, 브라우저에서 `http://127.0.0.1:8787`(포트가 다르면 로그 파일 첫머리의 주소)을 직접 연다.
6. **데이터 위치:** `~/Library/Application Support/real-estate` (Finder → 이동 → 폴더로 이동… (Shift+Cmd+G)에 붙여 넣으면 열린다). 안의 파일은 1장의 표와 같다(`app.db`, `users/local/`, `.dev-app-secret`, `.env` …). **백업·이전:** 앱을 완전히 끝낸 뒤 이 폴더 전체를 복사해 새 Mac 의 같은 위치에 덮어쓴다(`.dev-app-secret` 포함). 선택 설정 파일은 같은 폴더의 `.env`([.env.example](.env.example) 참고).
7. **로그:** 창이 없으므로 앱의 출력은 `~/Library/Logs/real-estate/real-estate.log` 에 쌓인다(5MB 를 넘으면 `real-estate.log.1` 로 넘김. ‘콘솔’ 앱으로도 볼 수 있다). 시작하지 못하면 이 파일 경로를 알리는 대화상자가 뜬다. 업데이트 도우미의 기록은 같은 폴더의 `update.log`.
8. **영상 글씨체:** `public/fonts` 의 빙그레 삼양체가 없으면 ‘애플 SD 산돌고딕 Neo’(없으면 AppleGothic → Nanum Gothic → …)로 대체되며 ㎡ 같은 기호는 Arial Unicode/Apple Symbols 로 채워진다(5장).
9. **한국어 아나운서 음성:** 시스템 설정 → 손쉬운 사용 → 음성 콘텐츠 → 시스템 음성 → **음성 관리…** 에서 한국어 음성(예: Yuna)을 내려받는다. 앱의 ‘영상 소리 → 목소리’ 목록에 `… (내 Mac 한국어 음성)` 으로 나타나며, macOS 의 `say` 명령으로 이 Mac 안에서만 합성한다(낭독문이 밖으로 나가지 않고 OpenAI 전송 확인도 필요 없다). 앱을 켠 채로 음성을 새로 내려받았다면 앱을 다시 시작해야 목록에 나타난다.
10. **네트워크:** AI·Google 호출은 macOS 키체인의 인증서와 ‘시스템 설정 → 네트워크’의 프록시·자동 프록시 구성(PAC)을 자동으로 따른다(7-5). 사내 루트 인증서는 키체인(시스템 또는 로그인)에 넣고 ‘항상 신뢰’로 두면 된다.
11. **업데이트:** 1장과 같이 [업데이트]를 눌러야 시작된다. Mac 에서는 새 `.zip` 을 내려받아 SHA-256(과 서명)을 확인하고, 앱이 종료되면 작은 도우미가 `RealEstateShorts.app` 을 새 것으로 바꾼 뒤(이전 앱은 백업으로 두었다가 성공하면 지운다) 자동으로 다시 연다. **실패하면 이전 버전으로 되돌리고 이전 앱을 다시 연다**(`update.log` 에 원인). 앱을 응용 프로그램 폴더가 아닌 곳(dmg 안, 다운로드 폴더의 격리 경로)에서 실행 중이면 `/Applications` 에 새로 설치한다. 앱이 있는 폴더에 쓸 권한이 없으면 안내 메시지가 나온다.
12. **제거:** `응용 프로그램` 의 `RealEstateShorts` 를 휴지통으로 옮긴다. **데이터 폴더(`~/Library/Application Support/real-estate`)는 지워지지 않는다.**

### 1-1-2. 개발자 실행 (소스에서, Mac)

필요: Python 3.11 이상(`brew install python@3.13` 또는 <https://www.python.org/downloads/>). FFmpeg 는 `imageio-ffmpeg` 패키지에 macOS 실행 파일이 들어 있다.

```bash
chmod +x 설치.command 실행.command   # 처음 한 번 (ZIP 으로 받으면 실행 권한이 없다)
bash 설치.command                     # 또는 Finder 에서 더블클릭 (경고가 뜨면 우클릭 → 열기)
bash 실행.command                     # .venv/bin/python -m realestate . 옵션은 그대로 붙일 수 있다: bash 실행.command --no-browser --port 8899
```

`설치.command` 는 Python 3.11+ 를 찾고(`python3.13` → `3.12` → `3.11` → `python3`, Homebrew·python.org 위치 포함; 없으면 Homebrew 가 있을 때 `brew install python@3.13` 를 제안하고 없으면 python.org 주소를 알려 준다) `.venv` 를 만들어 `pip install -e .` 하고 `.env` 가 없으면 `.env.example` 을 복사한다. 터미널에서 직접 하려면:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
cp .env.example .env
.venv/bin/python -m realestate
.venv/bin/python -m pytest -q -p no:cacheprovider
.venv/bin/python -m ruff check .
```

개발 실행은 데이터를 저장소의 `data/`, 설정을 프로젝트 루트의 `.env` 에 둔다. 설치판 방식(`~/Library/Application Support/real-estate`)으로 시험하려면 `REALESTATE_INSTALLED=1` 을 준다.

### 1-1-3. Mac 앱 빌드 (Mac 에서)

```bash
bash packaging/build-mac.sh          # .venv 준비 → pip install -e ".[build]" → 아이콘(.icns) → PyInstaller → 서명 → zip·dmg·sha256
```

- 결과: `dist/RealEstateShorts.app`, 업데이트용 `dist/RealEstateShorts-<버전>-mac-<arm64|x86_64>.zip`(`ditto -c -k --keepParent`), 처음 설치용 `….dmg`(`hdiutil`), 각 파일의 `.sha256`. 빌드한 Mac 의 CPU 용만 만들어진다(Apple 실리콘에서 Intel 용을 만들려면 모든 의존 패키지에 x86_64 wheel 이 필요해 지원하지 않는다. CI 가 Intel 러너로 따로 만든다).
- **서명:** 환경 변수가 없으면 임시(ad-hoc) 서명(`codesign --force --deep --sign -`)만 한다. Apple Silicon 에서 실행되게 하는 최소한의 서명이며 개발자 신원을 보증하지 않아 1-1-1 의 우클릭 → 열기(또는 ‘그래도 열기’)가 필요하다.
- **Developer ID 서명 + 공증(선택, Apple Developer Program 유료 계정 필요):** 환경 변수로 켠다. 없으면 건너뛰므로 스크립트는 환경 변수 없이도 동작한다.
  ```bash
  export CODESIGN_IDENTITY="Developer ID Application: 이름 (TEAMID)"
  xcrun notarytool store-credentials "re-notary" --apple-id "you@example.com" --team-id TEAMID --password "앱 암호"
  export NOTARY_PROFILE="re-notary"          # 또는 APPLE_ID + APPLE_TEAM_ID + APPLE_APP_PASSWORD
  bash packaging/build-mac.sh                # 번들 안의 모든 Mach-O 를 안쪽부터 codesign --options runtime 으로 서명 → notarytool submit --wait → stapler staple → zip·dmg
  ```
  (`packaging/entitlements.plist` 를 쓴다. 공증을 받으면 사용자는 경고 없이 더블클릭으로 열 수 있다.)
- **FFmpeg:** `imageio-ffmpeg` 의 macOS 실행 파일(Apple 실리콘/Intel 빌드에 맞는 것)이 앱에 들어가고, 스크립트가 로그에 경로·`ffmpeg -version`·CPU 종류를 남기며 실행 권한과 서명을 확인한다. 다른 FFmpeg 를 쓰려면 환경 변수 `FFMPEG_BIN`. **이 macOS FFmpeg 의 라이선스(GPL 여부)는 CI 로그의 `ffmpeg -version` 에서 확인해야 하며**, [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 2-1 에 적힌 값은 Windows 빌드 기준이다.
- **version.json 까지 한 번에:** `INSTALLER_URL_BASE=https://github.com/<계정>/<저장소>/releases/download/v<버전> NOTES="변경 내용" bash packaging/build-mac.sh` (`UPDATE_PRIVATE_KEY_FILE` 로 서명 키). 같은 버전의 `dist/version.json` 이 이미 있으면 이 CPU 항목만 합친다.
- 로컬에서 스크립트 문법만 확인하려면 `bash -n packaging/build-mac.sh`(Mac 이 아니어도 된다. 실제 빌드는 macOS 에서만 된다).

### 1-1-4. GitHub Actions 로 빌드 (Mac 이 없을 때)

[`.github/workflows/build-mac.yml`](.github/workflows/build-mac.yml) 은 **수동 실행(workflow_dispatch)과 `v*` 태그에서만** 돈다(푸시마다 돌지 않는다).

- 저장소의 Actions 탭 → `build-mac` → Run workflow, 또는 `git tag v2.1.0 && git push origin v2.1.0`(태그와 `realestate/version.py` 의 버전이 같아야 한다).
- 작업 두 개(Apple 실리콘 `macos-14`, Intel `macos-15-intel`)가 각각 전체 시험(`pytest`)·`ruff`·`packaging/build-mac.sh` 를 돌리고, **빌드한 앱을 직접 띄워 스모크 시험**(`/api/health`, `/listings`, `--run-module realestate.cli.render` 로 샘플 영상 렌더, 번들 FFmpeg 실행)까지 한다. 로그에서 ‘번들될 FFmpeg 정보’ 단계의 `ffmpeg -version` 으로 FFmpeg 빌드 옵션을 확인할 수 있다.
- 결과 `zip`·`dmg`·`.sha256` 은 실행의 **Artifacts**(`RealEstateShorts-mac-arm64`, `RealEstateShorts-mac-x86_64`)에서 받는다. 태그로 돌린 경우 `release` 작업이 두 CPU 용 `version.json` 을 만들고(저장소 Secret `UPDATE_PRIVATE_KEY` 가 있으면 서명) GitHub Release 에 zip·dmg·sha256·version.json 을 붙인다. Intel 러너(`macos-15-intel`)는 GitHub 이 2027년 8월까지만 제공한다.
- 시험만 하려면 [`.github/workflows/test.yml`](.github/workflows/test.yml)(수동 실행 전용)이 ubuntu·windows·macos-14 에서 `pytest`+`ruff` 를 돌린다.

### 1-1-5. 업데이트 피드(version.json)의 플랫폼별 설치 파일

`version.json` 은 운영체제·CPU 별 파일을 `installers` 에 둔다. **예전 형식의 `installer`(Windows 설치 파일 하나)도 그대로 읽는다**(Windows 는 `installers.win32` 가 없으면 `installer` 를 쓴다).

```json
{
  "version": "2.1.0",
  "notes": ["Mac 지원 추가"],
  "installer": { "url": "https://…/RealEstateShorts-Setup-2.1.0.exe", "sha256": "…", "size": 123 },
  "installers": {
    "win32":         { "url": "https://…/RealEstateShorts-Setup-2.1.0.exe",        "sha256": "…", "size": 123, "signature": "…" },
    "darwin-arm64":  { "url": "https://…/RealEstateShorts-2.1.0-mac-arm64.zip",    "sha256": "…", "size": 456, "signature": "…" },
    "darwin-x86_64": { "url": "https://…/RealEstateShorts-2.1.0-mac-x86_64.zip",   "sha256": "…", "size": 456, "signature": "…" }
  }
}
```

- 앱은 자기 운영체제·CPU(`platform.machine()`; Rosetta 로 실행 중이면 실행 중인 빌드의 CPU) 키를 찾는다. Mac 용 항목이 없으면 “이 컴퓨터(Mac)용 설치 파일이 없습니다” 로 안내한다. `darwin`(두 CPU 공용)도 받는다. Mac 항목은 `.zip`(권장, 자동 업데이트) 또는 `.dmg` 주소여야 하고 https 여야 한다. SHA-256·서명 검증은 Windows 와 같다.
- 만들기(여러 운영체제를 한 파일로, `--merge` 는 같은 버전 파일에 이번 항목만 덧씌움):
  ```bash
  python tools/make_version_json.py --version 2.1.0 --notes "변경 내용" [--private-key update-private.pem] \
      --windows dist/installer/RealEstateShorts-Setup-2.1.0.exe --windows-url https://…/RealEstateShorts-Setup-2.1.0.exe \
      --mac-arm64 dist/RealEstateShorts-2.1.0-mac-arm64.zip --mac-arm64-url https://…/RealEstateShorts-2.1.0-mac-arm64.zip \
      --mac-x86_64 dist/RealEstateShorts-2.1.0-mac-x86_64.zip --mac-x86_64-url https://…/RealEstateShorts-2.1.0-mac-x86_64.zip
  ```
- **Windows 만 쓰던 앱(이 버전보다 오래된 앱)은 `installer` 만 읽는다.** 같은 버전에 Windows 파일도 넣어 `installer` 가 남게 하거나, Mac 만 새 버전으로 올릴 때는 Windows 사용자가 “설치 파일 항목이 없습니다” 로 보게 될 수 있음을 알고 올린다.

### 1-1-6. 처음 배포 전 실제 Mac 에서 확인할 것

CI 는 앱이 실행·렌더되는 것까지만 본다. 아래는 사람이 직접 확인한다: ① 임시 서명 앱이 우클릭 → 열기(또는 ‘그래도 열기’)로 열리는가, 브라우저가 자동으로 열리는가 ② Dock 종료·[프로그램 종료] 버튼으로 끝나고 렌더 중이었다면 FFmpeg 까지 정리되는가 ③ 로그 파일이 `~/Library/Logs/real-estate/` 에 생기는가 ④ 영상 글씨가 애플 SD 산돌고딕 Neo 굵기(보통/굵게)대로 나오고 ㎡ 가 깨지지 않는가 ⑤ 한국어 음성(Yuna)이 목록에 나오고 ‘음성 만들기’ 후 렌더에 소리가 들어가는가 ⑥ 이전 버전 앱에서 [업데이트] → 앱이 교체되고 다시 열리는가(응용 프로그램 폴더) ⑦ 사내망이면 프록시·인증서 동작.

## 2. 개발자 실행 (소스에서)

필요: Windows(Mac 은 위 1-1-2), Python 3.11 이상(없으면 `설치.bat` 이 WinGet 으로 Python 3.13 설치를 제안한다). FFmpeg 는 `imageio-ffmpeg` 패키지에 들어 있어 따로 설치하지 않는다.

**더블클릭으로:**

1. 저장소를 내려받아(Code → Download ZIP 후 압축 풀기, 또는 `git clone`) [설치.bat](./설치.bat) 을 더블클릭한다. Python 3.11+ 를 찾고(`py -3` → `python` 순서) `.venv` 를 만들고 `pip install -e .` 로 의존성을 설치하며, `.env` 가 없으면 `.env.example` 을 복사한다(기존 `.env` 는 덮어쓰지 않는다). Python 을 방금 설치했다면 창을 닫고 `설치.bat` 을 다시 실행한다.
2. [실행.bat](./실행.bat) 을 더블클릭한다. `.venv\Scripts\python -m realestate` 를 실행하며 브라우저가 저절로 열린다(기본 <http://127.0.0.1:8787>). 로그인 없이 바로 ‘내 매물’ 화면이 나온다. 종료는 창을 닫거나 `Ctrl+C`. `실행.bat --no-browser --port 8899` 처럼 옵션을 붙여 실행할 수도 있다.

**PowerShell 로 직접:**

```powershell
cd C:\Temp\real-estate
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"     # 개발 도구(pytest, ruff) 포함. 실행만 하려면 -e .
Copy-Item .env.example .env                           # 선택. 필요한 줄만 # 을 지우고 값을 채운다
.\.venv\Scripts\python -m realestate                  # 또는 .\.venv\Scripts\real-estate
.\.venv\Scripts\python -m realestate --help           # --no-browser · --port 번호 · --version
```

- 개발 실행은 데이터를 저장소의 `data\`(Git 제외)와 프로젝트 루트의 `.env` 에 둔다. 설치판(`%APPDATA%\real-estate`)과 같은 구조다. 개발 중 설치판 방식으로 시험하려면 환경 변수 `REALESTATE_INSTALLED=1` 을 준다.
- 환경 변수 목록은 [.env.example](.env.example) 에 모두 있다. `.env` 를 바꾸면 앱을 다시 시작한다. 같은 이름의 `$env:` 값이 있으면 그 값이 `.env` 보다 우선한다.

**테스트·정적 검사:**

```powershell
.\.venv\Scripts\python -m pytest -q -p no:cacheprovider     # 모의 네트워크로 약 630개 시험 (몇 분)
.\.venv\Scripts\python -m ruff check .
```

**개발용 명령줄 도구** (`python -m realestate.cli.<이름>`): `render`(MP4 렌더, 5장), `stills`(장면별 확인용 PNG), `import_molit`(실거래 CSV, 3장), `make_samples`(가상 샘플 다시 만들기), `make_music`(합성 배경 음악), `mock_openai`(키 없이 AI 화면 흐름 확인, 7장). 두 영상 비교는 `tools\compare_videos.py`, 렌더 성능 측정은 `scripts\measure-render-py.ps1`(5장).

## 3. 샘플 입력과 국토교통부 실거래 CSV

개발용 샘플(가상 데이터, 직접 그린 단색 도형 이미지 — 사용 권한 문제 없음)은 저장소에 포함되어 있고 다시 만들 수도 있다.

```powershell
.\.venv\Scripts\python -m realestate.cli.make_samples   # public/sample-media/*.png, samples/*.csv, samples/project-*.json 재생성
```

| 파일 | 설명 |
| --- | --- |
| `samples/project-with-compare.json` | 비교 카드가 있는 샘플(유효 실거래 5건, 호가 3건) |
| `samples/project-insufficient-compare.json` | 표본 3건 미만이라 비교 카드가 빠지는 샘플 |
| `samples/molit-apt-sale.csv`, `molit-apt-sale-few.csv`, `molit-apt-rent.csv` | 국토교통부 형식을 흉내 낸 가상 CSV (안내 행·취소·다른 단지·오류 행 포함) |
| `samples/asking.csv` | 호가 CSV (앱 조회/영상 재사용 허용을 별도 열로 기록) |

샘플 프로젝트는 모두 `isTestData: true` 이므로 승인과 무관하게 항상 **‘테스트용 · 게시 금지’** 워터마크가 붙고 게시용 내보내기는 차단된다. 매물 JSON 형식은 [realestate/lib/schema.py](realestate/lib/schema.py) 가 기준이다(매물 `listing`, 중개사무소 `office`, 사진 `photos`, 비교 `comparison`, 승인 `approval`). 금액은 **만원** 단위(`…Manwon`), 관리비는 **원** 단위이며, 값이 없으면 필드를 비워 둔다(0으로 쓰지 않는다).

**실거래 CSV 가져오기.** 국토교통부 실거래가 공개시스템에서 아파트 매매 또는 전월세 CSV를 내려받아 가져온다. API 키는 필요 없다(공공데이터포털 API 연동은 [realestate/lib/compare/molit.py](realestate/lib/compare/molit.py) 의 공급부를 교체해 붙일 수 있게 분리해 두었다). 앱의 편집 화면 **‘주변 매물 비교’ 탭**에서 CSV 를 골라 미리보기(읽은 행/읽을 수 없는 행과 사유)를 확인한 뒤 가져온다. 명령줄도 같은 코드를 쓴다.

```powershell
# 파일만 검사하고 요약 출력 (읽을 수 없는 행은 줄 번호와 사유 출력)
.\.venv\Scripts\python -m realestate.cli.import_molit --csv samples\molit-apt-sale.csv

# 프로젝트 JSON 에 병합 (같은 파일을 다시 가져오면 건너뜀). 확인일/조회일은 --date, 기본은 오늘(KST)
.\.venv\Scripts\python -m realestate.cli.import_molit --csv C:\path\to\실거래.csv --project samples\project-with-compare.json --out data\my-project.json --date 2026-12-29

# 호가 CSV
.\.venv\Scripts\python -m realestate.cli.import_molit --csv samples\asking.csv --kind asking --project data\my-project.json
```

CSV 열 이름은 공식 문서에서 확인하지 못해 방어적으로 읽는다(필수 열이 없거나 금액 단위가 만원이 아니면 파일 전체 거부). CP949(EUC-KR)와 UTF-8을 모두 읽는다.

## 4. 앱 사용

- 로그인이 없다: 앱을 열면 바로 ‘내 매물’ 화면이다(`/` → `/listings`).
- 화면: ‘내 매물’(목록·상태), 편집(① 매물·사무소 ② 사진(업로드·순서·한 번에 사진 확인) ③ 주변 매물 비교 ④ 검증·승인·내보내기 ⑤ 미리보기(장면별 화면 + YouTube 제목·설명란 초안)), ‘설정’(AI·OpenAI 호환 API·YouTube·프로그램 정보/업데이트). 편집 화면 상단의 **‘차단 N’ 알람**을 누르면 게시 차단 사유가 카드로 나오고 ‘고치러 가기’로 해당 탭으로 이동한다.
- ‘가상 샘플로 시작’으로 가상 샘플을 내 매물로 복사해 열어 볼 수 있다. 매물은 `app.db`, 사진·결과 영상은 `users\local\` 에 저장된다(1장).
- 미리보기 탭은 영상과 **같은 그리기 코드**로 만든 정지 화면을 장면별로 보여 주고(슬라이더·장면 이동·재생), 영상 글씨체를 고를 수 있다.
- ‘네이버 부동산 원문 열기’는 사용자가 입력한 **허용 도메인(HTTPS)** 링크를 새 탭으로 여는 기능뿐이다. 앱은 해당 URL을 조회·파싱하지 않는다.
- 편집 화면 ‘더보기 → JSON 입력/보기’로 매물 JSON 을 붙여 넣거나 내려받을 수 있다.
- **새 매물의 기본값:** 빈 매물·메모(AI) 시작 모두 **‘중개의뢰 확인’이 자동으로 체크**되고 중개의뢰일이 만든 날(PC 날짜)로 들어가며, **거래 가능 상태는 ‘거래 가능’, 상태 확인일도 만든 날**로 시작한다(모두 편집 화면에서 고칠 수 있다). 이미 있는 매물은 바뀌지 않는다. 편집 화면에서 거래 가능 상태를 ‘거래 가능’으로 바꾸면 상태 확인일이 그날로 자동 기록된다. 계약 완료·의뢰 철회·미확인 상태는 지금처럼 게시용 내보내기를 막는다.
- **거래 형태별 모든 금액 조건 표시:** 영상 ‘거래 조건’ 카드·YouTube 설명란·아나운서 낭독에는 거래 형태에 해당하는 금액이 **모두** 나온다 — 월세는 보증금과 월 차임을 함께, 관리비는 ‘금액 확인’이면 금액(정액/월평균)·비목별 금액·포함 비목 설명을 모두, ‘없음’이면 ‘없음’을 보여 준다. 더 나아가 ‘가격 조정(협의) 가능’ 표시와 **‘다른 금액 조건’**(예: 월세 매물의 전세·연세·렌트 조건 — 거래 형태별로 보증금·월 차임·매매가·연세 또는 직접 쓴 내용, 최대 5개)을 매물 탭의 ‘소재지·면적·가격’에서 입력하면 카드에 한 줄씩 추가된다. 같은 화면 아래 ‘영상 거래 조건 카드에 표시되는 내용’ 목록이 실제로 나갈 줄을 그대로 보여 준다. 줄이 많으면 글씨를 줄이지 않고 **카드를 나눈다**(높이를 어림해 한 카드가 안전 영역을 넘지 않게). 새 항목은 **가격 승인 버전**에 포함되어(값이 없는 기존 매물은 해시가 그대로여서 승인이 유지된다) 바꾸면 승인이 무효가 되고, 금액 없는 항목은 ‘확인 불가’로 나가지 않도록 게시 검증이 막으며, 의뢰인이 의뢰한 조건과 같은지는 수동 검토 경고로 남는다. 메모(AI)로 시작할 때 대표 조건 외의 거래 조건도 ‘다른 금액 조건’으로 제안된다(메모 숫자와 맞을 때만 기본 체크).
- **입주가능일은 필수 항목이다:** 매물 탭의 ‘입주가능일 구분’에 빨간 별표(*)가 붙고, 비어 있거나 ‘미확인’이면 빨간 안내문이 뜬다(토지·기타 유형은 고시상 요구하지 않아 제외). 저장은 되지만 **입주가능일이 없으면 경고 토스트**가 뜨고, 게시용 내보내기·승인은 이전처럼 `MOVE_IN_UNKNOWN` 으로 차단된다. ‘차단 N’ 카드의 ‘고치러 가기’는 탭만 여는 것이 아니라 **해당 입력 칸으로 스크롤해 빨간 테두리로 강조**한다.
- **선택 상자를 골라도 화면이 위로 올라가지 않는다.** 이전에는 매물 탭에서 거래 형태·입주가능일 구분·주차·관리비 상태 같은 선택 상자를 고르면 탭 전체를 다시 그려서, 그 순간 페이지가 짧아진 브라우저가 스크롤을 위로 당겼다. 이제 보이는 칸이 달라지는 부분만 작은 단위로 다시 그리고, 그래도 다시 그려야 하는 곳(비교 탭·음성·설정 등)은 다시 그리기 전후에 본문 높이를 고정해 스크롤 위치를 되돌린다([realestate/ui/scroll.py](realestate/ui/scroll.py)).
- **사진 탭은 카드 격자다.** 사진마다 작은 카드(썸네일·공간 라벨·영상 사용·짧은 자막·◀▶ 순서·편집·AI 분석)를 한 화면에 3~4열로 보여 주어 10장도 한두 화면이면 다 보인다. 카드나 ‘편집’을 누르면 **오른쪽 상세 패널**이 열리고, 설명·권리·개인정보 확인 상태·AI 초안·가린 사본·사진 교체·삭제는 그 안에 있다(이전/다음 사진 버튼 포함). 위쪽에는 업로드·전체 AI 분석·AI 초안 일괄 적용, 한 줄 요약(영상 사용·확인 전·AI 초안·차단 사유), 접을 수 있는 ‘사진 확인’ 한 줄이 있다.
- 영상은 편집 화면 ‘검증·승인·내보내기’ 탭에서 **검토용**(항상 워터마크 ‘검토용 · 게시 금지’) 또는 **게시용 MP4 내보내기**(승인·검증 통과 필요)로 만든다. 만든 영상은 같은 화면의 ‘… 열기’ 링크로 열어 저장한다.

## 5. 렌더 엔진과 영상 소리

영상은 **앱과 별도의 프로세스**(`python -m realestate.cli.render`, 설치판은 `RealEstateShorts.exe --run-module realestate.cli.render`)가 만든다. 앱을 끄면 진행 중인 렌더도 멈춘다. 방식은 하나뿐이다(이전의 Chrome 방식·`RENDER_ENGINE` 은 없다).

- **글씨·카드:** Pillow 가 투명한 정지 화면(오버레이)을 한 번만 그려 캐시한다.
- **사진:** 원본에서 한 번만 고품질로 줄여 두고, 프레임마다 OpenCV 로 소수점 단위 확대·이동(bicubic)해 움직임이 부드럽다. 장면 전환(12프레임 크로스페이드)·워터마크 합성도 여기서 한다. 움직임 계산식은 [realestate/lib/fast_plan.py](realestate/lib/fast_plan.py), 장면 구성은 [realestate/lib/storyboard.py](realestate/lib/storyboard.py).
- **인코딩:** 완성된 프레임을 **FFmpeg 의 입력 파이프로 바로 보낸다**(중간 파일 없음). H.264(libx264, High 프로필, CRF 18, BT.709) + AAC 192kbps(48kHz). 음악·음성을 섞고 음량을 -16 LUFS 로 맞춘다. FFmpeg 는 `imageio-ffmpeg` 에 들어 있는 것을 쓴다(설치판에도 포함).
- 게시 검증(`plan_render`)은 렌더 전에 항상 먼저 통과해야 한다. 차단되면 CLI 는 종료 코드 2, 파일은 만들지 않는다.

```powershell
# 검토용(기본): 항상 워터마크 ‘검토용 · 게시 금지’ (테스트 데이터는 ‘테스트용 · 게시 금지’)
.\.venv\Scripts\python -m realestate.cli.render --project samples\project-with-compare.json --mode review --out out\with-compare-review.mp4

# 게시용: 앱과 같은 검증을 통과해야만 렌더한다. 실패하면 종료 코드 2, 파일 미생성
.\.venv\Scripts\python -m realestate.cli.render --project data\my-project.json --mode publish --out out\my-listing.mp4

# 장면별 확인용 PNG
.\.venv\Scripts\python -m realestate.cli.stills --project samples\project-with-compare.json --outdir out\stills
```

(업로드한 사진을 쓰는 프로젝트를 CLI 로 렌더하려면 `--media-dir <사진 폴더>` 가 필요하다. 앱의 내보내기 버튼은 자동으로 지정한다.)

**환경 변수(선택, `.env` 또는 `$env:`):**

| 이름 | 기본 | 설명 |
| --- | --- | --- |
| `RENDER_PRESET` | `medium` | x264 preset(`ultrafast`…`slow`). 느릴수록 같은 화질에 파일이 작다 |
| `RENDER_ENCODE_THREADS` | 자동(CPU 수, 최대 8) | FFmpeg 인코딩 스레드 수. 메모리가 적은 PC 에서 낮춘다 |
| `RENDER_FRAME_CONCURRENCY` | 자동 `min(4, CPU 수 ÷ 3)` | 동시에 만드는 프레임 수 |
| `RENDER_INTERPOLATOR` | `bicubic` | 사진 이동 보간. `bilinear` 는 CPU 를 덜 쓰지만 세밀한 질감이 흐려진다 |
| `RENDER_CONCURRENCY` | `1` | 앱이 동시에 돌리는 렌더 작업 수 |
| `FFMPEG_BIN` | (내장) | 다른 FFmpeg 를 쓸 때의 전체 경로 |

**측정값** (이 PC: 12 논리 코어, 샘플 영상 49.8초, `scripts\measure-render-py.ps1` 로 측정. 다른 프로그램이 CPU 를 쓰면 시간은 흔들리므로 CPU 시간을 같이 본다):

| 엔진 | 걸린 시간 | CPU 시간 | 메모리 최대 |
| --- | --- | --- | --- |
| 이전 TypeScript 판(Remotion 기반 fast 엔진) | 약 160초 | 약 443초 | 약 1,650MB |
| **현재 Python 판 (Pillow + FFmpeg 파이프)** | **약 66초** | **약 257초** | **약 946MB** |

```powershell
powershell -File scripts\measure-render-py.ps1 -Project samples\project-with-compare.json -Out out\x.mp4   # 시간·CPU 시간·메모리 최대
.\.venv\Scripts\python tools\compare_videos.py a.mp4 b.mp4                                                 # 같은 시각 프레임의 차이(MAD·PSNR)
```

**사진 자막:** 사진 자막은 배지 배경 없이 글씨만, 가운데 정렬(62px)로 나온다.

**글씨체:** 기본은 **빙그레 삼양체**이고, 미리보기 탭의 **‘영상 글씨체’** 에서 매물마다 ‘빙그레 삼양체’ / ‘시스템 고딕(맑은 고딕 → 애플 SD 산돌고딕 Neo → Noto Sans KR)’ 중에서 고를 수 있다(승인 대상 버전에는 포함되지 않는 표시 방식). 외부 웹폰트는 내려받지 않는다. **빙그레 삼양체 설치:** 글꼴 파일(`BinggraeSamanco.ttf`, `BinggraeSamanco-Bold.ttf`, 각 약 8.7MB)을 `public/fonts/` 에 둔다. 이 파일들은 **라이선스를 확인하기 전에는 Git 에 올리지 않도록** `.gitignore` 에 제외해 두었다(빙그레 서체의 사용·재배포 조건은 제공처에서 확인한다). 파일이 없으면 시스템 고딕으로 대체된다. **`packaging\build.ps1` 로 설치 파일을 만들 때 `public\fonts` 에 글꼴이 있으면 설치 파일에 포함되어 사용자에게 배포되므로, 재배포가 허용되는지 먼저 확인한다.** 글씨체를 더 추가하려면 [realestate/lib/fonts.py](realestate/lib/fonts.py) 의 `FONT_OPTIONS` 에 항목을 넣는다.

**영상 소리 (미리보기 탭 → ‘영상 소리’):**
- **배경 음악:** `public/music` 의 mp3/wav/m4a/ogg 중에서 고르고 볼륨을 정한다(기본 18%, 영상 길이만큼 반복하고 처음·끝은 부드럽게 줄임, 음성이 있으면 한 단계 낮춤). 기본으로 들어 있는 `bright-morning.wav`, `calm-evening.wav` 는 **코드로 직접 합성한 단순한 곡**이라(`python -m realestate.cli.make_music` 으로 다시 만들 수 있음) 저작권 문제는 없지만 작곡된 음악 수준은 아니다. 더 좋은 음악은 **사용 권한이 확인된** 파일을 `public/music` 에 넣으면 목록에 나타난다(저작권이 있는 음악은 권한 확인 없이 쓰지 말 것). 설치판에서는 설치 폴더의 `_internal\public\music` 에 넣을 수 있지만 업데이트하면 설치 파일에 든 내용으로 바뀐다(계속 쓸 음악은 배포자가 설치 파일을 빌드할 때 `public\music` 에 넣는다).
- **아나운서 음성:** 화면에 나오는 사실(인트로·사진 라벨/자막·거래 조건·매물 상세·승인된 비교 카드·중개사무소)만 장면별로 짧게 읽는다. 새 문구(우위·확정 표현)를 만들지 않으며, 소재지·사용승인일 등 긴 항목과 괄호 보충 설명은 읽지 않고 화면으로 보여 준다. 목소리는 세 가지다.
  - **내 PC 한국어 음성**(Windows 의 Microsoft Heami 등): 로컬에서만 합성하며 데이터가 밖으로 나가지 않는다. Windows 에서만 되고, 한국어 음성이 설치되어 있어야 한다.
  - **내 Mac 한국어 음성**(macOS 의 Yuna 등, `say:<음성 이름>`): macOS 의 `/usr/bin/say` 로 AIFF 를 만들고 FFmpeg 로 WAV 로 바꾼다. 로컬에서만 합성하며 데이터가 밖으로 나가지 않는다. 시스템 설정 → 손쉬운 사용 → 음성 콘텐츠 → 시스템 음성 → 음성 관리에서 한국어 음성을 설치해야 한다(없으면 ‘설치된 한국어 음성이 없습니다’ 로 안내).
  - **OpenAI 음성**: 사용자 본인의 OpenAI 키로 낭독문(주소·금액·중개사무소명·연락처 포함)을 OpenAI 로 보낸다. 처음 한 번 전송 확인이 필요하다. (사내망에서 api.openai.com 이 막혀 있으면 쓸 수 없다. 이 경로는 모의 테스트만 했고 실제 호출은 확인하지 못했다.)
- **‘음성 만들기’** 를 눌러 장면별 음성을 **미리 합성해 저장**한다. 미리보기와 MP4 렌더 중에는 음성 합성을 호출하지 않는다. 음성은 낭독문+목소리의 해시로 매칭되어, 매물 정보·자막이 바뀐 장면은 소리 없이 나오고 경고가 표시되니 ‘음성 만들기’를 다시 누른다. 음성이 있는 장면은 음성이 끝날 때까지 길이가 늘어나서 영상이 45~55초 권장 길이를 넘을 수 있다(보통 60~70초, Shorts 한도 3분 이내).
- 소리 설정은 승인 대상 버전에 포함되지 않는다(바꿔도 승인이 무효화되지 않음). 음악·음성 파일이 없으면 렌더가 실패하지 않고 그 소리만 빼고 렌더한다.

**사진 장면 연출:** 사진은 화면 전체를 꽉 채우고(가로 사진은 좌우가 잘림) 사진마다 확대·축소·좌우·상하·대각 이동 중 하나가 랜덤으로 적용된다([realestate/lib/motion.py](realestate/lib/motion.py)). 난수는 사진 ID 기반의 고정 시드라 같은 사진 구성이면 미리보기와 MP4 가 항상 같고, 인접한 사진은 같은 모션을 반복하지 않는다. 배율이 이동량보다 항상 커서 가장자리가 비지 않으며, 장면 사이는 12프레임 크로스페이드로 이어진다. 글자·필수표시가 읽히도록 위·아래에 어두운 그라데이션을 깔지만 사진 자체는 보정하지 않는다. 자르는 정도가 크므로 중요한 부분(예: 가로 사진의 양끝)이 잘릴 수 있다는 점을 사진 선택 때 고려한다.

## 6. 검증·승인 규칙 요약

- `validate_listing_for_export(project)` → `{ blockingErrors, warnings }` ([realestate/lib/validate.py](realestate/lib/validate.py)). 앱 서버·CLI·미리보기 모두 [realestate/lib/export_guard.py](realestate/lib/export_guard.py) 의 `plan_render` 를 거친다.
- 승인 전/차단 사유가 있으면 ‘검토용 · 게시 금지’ 워터마크 미리보기만 가능. 테스트 데이터는 승인과 무관하게 ‘테스트용 · 게시 금지’.
- 승인은 매물·가격·거래 상태·사진·비교 자료·표시 조건의 버전 해시를 기록하며, 하나라도 바뀌면 자동 무효화된다. 가격 버전에는 매매가·보증금·월 차임과 함께 ‘가격 조정(협의) 가능’·‘다른 금액 조건’(값이 있을 때만)이 들어간다. 계약 완료·의뢰 철회는 게시용 내보내기를 막고 기존 게시물 수정·삭제 확인을 안내한다. 입주가능일(건축물 유형)이 없으면 `MOVE_IN_UNKNOWN` 등으로 차단된다.
- 비교 기본값(±5㎡, 실거래 90일, 유효 3건, 호가 확인일 7일)은 **법정 기준이 아닌 변경 가능한 앱 기본값**이다. 유효 3건 미만이면 앱에 ‘비교 자료 부족’을 표시하고 기본 영상에서 카드를 생략한다. 비교 카드가 있는 영상은 인트로 3초 → 사진 → 거래조건 → 매물 상세 → 비교 카드(7초) → 중개사무소·문의 순이며, 표본이 부족하면 카드만 빠지고 매물·중개사무소 필수 표시는 유지된다. 상세 규칙은 [docs/kr-listing-ad-rules.md](docs/kr-listing-ad-rules.md) 6장.

## 7. AI 사진 설명 (선택 기능, 기본 꺼짐)

사진별 **영상 자막 초안**(30자 이내 한 문장)과 편집 화면용 설명을 AI가 작성한다. AI는 사진 자막 초안만 만들며 매물 정보·비교 카드·법정 표시사항은 수정하지 못한다. 공급자는 **OpenAI · Google Gemini · Anthropic Claude** 중 사용자가 고르고, 추가로 **OpenAI 호환 API**(7-4)를 직접 등록할 수 있다(공급자 등록 구조는 [realestate/server/ai/registry.py](realestate/server/ai/registry.py)).

> 공급자별 기본 모델 ID(`gpt-5.4-mini`, Gemini·Claude 의 기본값)와 요청 형식은 실제 키로 호출해 확인하지 못했다. 연결 테스트가 실패하면 설정 화면에서 모델 ID 를 계정에서 쓸 수 있는 값으로 바꾼다. **무료 Gemini 키는 입력 데이터가 Google 제품 개선에 쓰일 수 있으므로 실제 매물 사진에 쓰지 말고 가상 샘플로만 시험한다.**

### 7-1. API 키 설정 (화면에서 입력)

API 키는 **‘설정 → AI 사진 설명’ 화면에서 직접 입력**한다. 앱이 AES-256-GCM 으로 암호화해 DB 에 저장하며(암호화 키는 `APP_SECRET` 환경 변수 또는 데이터 폴더의 `.dev-app-secret` 에서 파생), 저장한 뒤에는 화면·API·로그 어디에도 원문을 돌려주지 않는다(‘설정됨/미설정’만 표시). 프로젝트 JSON·Git 에도 저장하지 않는다.

- `OPENAI_API_KEY` 같은 **환경 변수 키는 사용하지 않는다.**
- `.env` 값을 바꾸면 앱을 다시 시작한다. 같은 이름의 `$env:` 값이 있으면 그 값이 `.env` 보다 우선한다.
- `APP_SECRET`(또는 `.dev-app-secret`)을 바꾸거나 잃어버리면 저장된 키를 복호화할 수 없어 다시 입력해야 한다.

### 7-2. 앱 설정 위치와 연결 테스트

1. 사이드바 **‘설정’ → ‘AI 사진 설명’**.
2. ‘AI 사진 설명 사용’ 켜기(기본 꺼짐), **AI 공급자** 선택(OpenAI / Google Gemini / Anthropic Claude), **모델 ID**(OpenAI 시작값 `gpt-5.4-mini`, 변경 가능 — 바꾸면 연결 테스트 상태가 초기화된다). 공급자를 바꾸면 모델·연결 테스트·외부 전송 확인이 초기화된다.
3. **API 키 입력란**에 본인 키를 붙여넣고 ‘키 저장’ → 상태가 **설정됨**으로 바뀐다(원문은 다시 표시되지 않음). 그다음 **‘연결 테스트’** — 매물 사진이 아닌 개인정보 없는 도형 이미지 1장으로 인증·이미지 입력·구조화된 응답까지 확인한다. 실패하면 인증 실패 / 모델 오류 / 사용량 제한 / 네트워크 오류 / 시간 초과를 구분해 안내한다.

### 7-3. 사진 한 장 생성

1. ‘사진’ 탭 위쪽의 **‘사진 확인’** 줄(‘확인 내용·책임 안내 보기’로 펼쳐 읽는다)을 읽고 **한 번만 체크**한다. 영상에 쓰는 모든 사진의 ‘실제 사진·생성형 보정 없음·사용 권한·개인정보(얼굴·우편물·차량번호·도어락) 확인’이 한꺼번에 기록된다(체크를 풀면 전부 확인 전으로 돌아가고, 확인 뒤에 추가·교체한 사진이 있으면 다시 체크해야 한다). 개인정보가 보이는 사진은 ‘영상에 사용’을 해제하거나 가린 사본을 올린다(원본은 변경하지 않는다). 이 개인정보 확인이 끝나지 않은 사진은 AI 로 보낼 수 없다.
2. 카드의 **‘AI 분석’**(또는 상세 패널의 ‘AI 분석’)을 누르면 **전송 동의 창**이 열린다. 창에는 공급자 이름과 전송처 호스트, 설정 화면의 **데이터 취급 안내**, 전송 내용(메타데이터를 제거한 사진 사본 — 가린 사본이 있으면 가린 사본만 — 과 공간 라벨, 메모에서 가져와 체크해 둔 그 공간의 사실)과 **보내지 않는 것**(주소·가격·연락처·매물 전체 데이터)이 적혀 있고, **‘전송 동의하고 분석’** 을 눌러야만 전송된다(‘취소’하면 아무것도 보내지 않는다). 이전의 사진별 ‘전송 허용’ 체크는 없다. 동의하면 그 사진에 전송 허용이 기록되어(서버가 같은 조건을 다시 검사한다) 분석이 시작되고, 처음이거나 공급자를 바꾼 경우에는 이 동의가 공급자 전송 확인(설정 화면의 ‘사진 전송 확인’)도 함께 기록한다. 창의 **‘이번 작업 중 다시 묻지 않기’** 를 고르면 같은 공급자의 다른 사진은 창 없이 바로 분석한다 — 이 선택은 이 편집 화면의 메모리에만 있고 저장되지 않는다(화면을 새로 열거나 공급자를 바꾸면 다시 묻는다).
3. 분석 중에는 **파란색 진행 표시**가 나온다: 카드에 ‘분석 중입니다’ 표시와 막대, 버튼은 ‘분석 중…’(눌러도 동작하지 않는 로딩 상태), 상세 패널에도 같은 안내와 진행 막대가 뜬다. 공급자 호출은 한 번의 요청이라 사진별 막대는 ‘진행 중’ 표시(불확정)이고, **전체 분석**은 ‘n / 전체 완료’ 막대를 함께 보여 준다. 실패하면 그 사진 카드에 빨간 오류 문구가 남는다. 화면은 분석 중에도 멈추지 않는다.
4. 결과는 **초안**으로만 표시된다. 상세 패널에서 ‘초안 편집’으로 고치고, **‘자막에 적용’** 을 눌러야 영상 자막에 반영된다. 이미 직접 쓴 자막이 있으면 덮어쓸지 확인하며, ‘확인 필요’ 초안은 주의 안내가 함께 표시된다. 자막이 바뀌면 **기존 승인이 무효**가 되므로 다시 검토·승인한다.
5. ‘다시 분석’은 초안을 새로 만든다. 위쪽의 **‘전체 AI 분석’**(일괄 생성)은 자막·설명·초안이 없고 개인정보 확인이 끝난 사진만(최대 10장, 동시 2건) 처리하며 같은 동의 창을 한 번 거친다. 실패한 사진만 ‘⋯ → 실패한 사진만 다시 시도’로 재실행할 수 있다.

전송되는 것: 메타데이터(EXIF 위치정보 등)를 제거하고 긴 변 1280px 이하로 줄인 **사본** 1장과 사용자가 고른 공간 라벨(예: 거실)뿐이다. 주소·연락처·매물 JSON·비교 데이터는 보내지 않고, OpenAI 요청은 `store:false`(응답 저장 안 함, 단 공급자의 오남용 감시 로그는 최대 30일 보관될 수 있음), 웹 검색·도구 없이 보낸다. **미리보기와 MP4 렌더에서는 AI를 호출하지 않는다.** 키가 없거나 요청이 실패해도 수동 편집·기존 렌더는 그대로 쓸 수 있다.

### 7-3-1. 매물 메모로 새 매물 시작 (AI 기초 데이터)

‘새 매물 → 매물 메모로 시작’에서 중개사가 적은 메모(예: `엠베시애비뉴빌 동빙고동1-70 302호 / 전용 68평 / 방4화3 / 주차2대 / (월세: 보증금2억/1200)/즉시입주 / 관리비 50만원`)를 붙여 넣으면 AI 가 항목별 **초안**을 만든다.

- **전송 내용과 동의:** 메모의 주소·금액이 선택한 공급자로 전송된다(최대 3,000자). 사진 전송 확인과 **별개의 ‘매물 메모 전송’ 확인**을 처음 한 번(공급자를 바꾸면 다시) 받는다. 전화번호·이메일은 자동으로 지우고 보내며, 사진·다른 매물 정보는 보내지 않는다. 메모 원문은 서버·프로젝트에 저장하지 않는다.
- **초안일 뿐이다:** 결과는 항목별 표(메모 근거 인용, ‘메모 그대로 / 환산 / AI 추정’ 배지)로 보여 주고, 사용자가 체크한 항목만 새 매물에 들어간다. 메모에 없는 시·도/시·군·구(AI 추정), 즉시입주, 전용 여부가 불명확한 평수, 원문과 금액이 안 맞는 항목은 기본으로 체크되지 않는다.
- **코드로 다시 검산:** 금액(‘3천3백’, ‘2억’ 등)과 평→㎡ 환산(1평=3.3058㎡)은 모델 값에 의존하지 않고 코드가 원문과 대조한다. ‘전용 68평’은 224.79㎡로 환산되지만 평수는 공급면적일 수 있어 확인 안내를 붙인다.
- **자동으로 채우지 않는 것:** 층·호수(‘302호’로 층을 추정하지 않음), 사무소 정보, 승인, 관리비 비목·정액 여부. (중개의뢰 확인·거래 가능 상태는 메모 결과로 채우지 않고 새 매물의 기본값으로 따로 기록된다 — 4장.) 한 매물에는 하나의 거래 형태만 입력할 수 있어 메모에 여러 조건(월세·전세·연세·‘렌트’ 등)이 있으면 **첫 지원 조건(매매·전세·월세)을 대표 조건**으로 제안하고, 나머지는 **‘다른 금액 조건’** 항목으로 함께 제안한다(매매·전세·월세는 금액이 메모 숫자와 맞을 때만 기본 체크, 연세·렌트 등은 메모 원문을 그대로 옮기므로 기본 해제). 같은 내용은 ‘항목에 넣지 못한 메모’로도 보여 주며, 체크하면 새 매물의 **‘매물 메모’(내부 참고용)** 로 저장된다(편집 화면 매물 탭에서 수정 가능). 이 메모는 영상·설명란·승인 버전에 쓰이지 않는다 — 영상에 넣으려면 ‘다른 금액 조건’에 금액을 넣거나 ‘자막 문구’에 직접 옮겨 적는다(우위·미확인 문구는 검증에서 차단). 메모에 유형 낱말(오피스텔·빌라·상가·토지 등)이 있으면 ‘매물 유형’도 제안한다(이름으로 짐작한 유형은 ‘AI 추정’으로 기본 해제).

### 7-3-2. 사진 AI 분석 (공간 라벨 + 자막 초안 + 메모 사실)

‘사진 → 전체 AI 분석’(또는 사진별 ‘AI 분석’)은 사진별로 **공간 라벨 제안**(거실·주방·침실·욕실·현관·발코니·드레스룸·기타 실내)과 자막·설명 초안을 한 번에 만든다.

- 라벨은 초안으로만 저장되고 ‘AI 라벨 적용’이나 ‘AI 초안 일괄 적용’을 눌러야 바뀐다. 사용자가 이미 정한 라벨(기타 실내가 아닌 값)과 직접 쓴 자막은 일괄 적용이 덮어쓰지 않는다. ‘확인 필요’ 초안은 일괄 적용에서 제외되어 사진별로 검토한다.
- 메모를 AI 로 정리해 시작한 매물은 사진 관련 사실(‘욕실 3개’, ‘방 4개’ 등 메모의 사실)이 저장되어, 해당 공간 사진을 분석할 때 **그 공간의 사실만** 함께 보낸다(주소·가격·연락처는 보내지 않음). 모델이 사용한 사실은 ‘메모 기재 사용’으로 표시되고 사진으로 확인된 사실이 아니므로 항상 ‘확인 필요’가 된다. 목록에 없는 문장은 버린다.
- 자막·라벨이 바뀌면 기존 게시 승인은 무효가 된다.

### 7-4. OpenAI 호환 API (사내·사설 게이트웨이)

OpenAI SDK 호환 **Chat Completions** 형식(`POST {베이스 URL}/chat/completions`, `Authorization: Bearer <키>`)을 쓰는 사내·사설 게이트웨이를 추가 공급자로 등록할 수 있다.

1. ‘설정’ 아래쪽 **‘OpenAI 호환 API’** 카드에 베이스 URL(https 만 허용, 예: `https://gateway.example.com/api/v2`; 이 PC 의 `127.0.0.1` 주소는 http 도 허용), 표시 이름, JSON 모드(게이트웨이가 `response_format` 을 거부하면 `prompt`)를 입력하고 ‘호환 API 설정 저장’.
2. 저장하면 공급자 목록에 ‘표시 이름 (직접 등록)’ 이 생기고 키 입력란이 나타난다. 키를 저장하고 그 공급자를 선택해 연결 테스트를 한다.

- 요청에는 처리한 사진 1장과 공간 라벨만 들어가고 `store`·도구 파라미터는 보내지 않는다. 보관·로그·학습 정책은 게이트웨이 운영 주체의 정책을 따른다. 응답은 pydantic 으로 다시 검증한다.
- **조직(회사)의 AI 플랫폼으로 개인 사업(부동산 중개) 자료와 매물 사진을 보내는 것이 허용되는지 먼저 확인하세요.** 사내망 전용 주소는 해당 네트워크에서만 접속된다. 사내 프록시(PAC)와 인증서 설정은 아래 7-5를 따른다.
- 모델의 이미지 입력·구조화 출력 지원 여부는 문서에 없어 확인하지 못했다. 연결 테스트가 이 둘을 함께 확인한다(실패 시 `MODEL`/`INVALID_RESPONSE`/`PROVIDER_ERROR` 로 구분 표시).

### 7-5. 사내망(PAC 프록시)·인증서 설정

AI 공급자·Google 호출은 **운영체제의 프록시/자동 구성 스크립트(PAC)를 자동으로 따르고, 사내 TLS 검사 인증서도 운영체제 인증서 저장소(`truststore`: Windows 인증서 저장소, macOS 키체인)로 처리**한다. 대부분은 아무 설정도 필요 없다. 설정 화면에 현재 경로(직접 연결 / 고정 프록시 / PAC)가 표시된다. 자동으로 안 될 때만 `.env`(설치판은 Windows `%APPDATA%\real-estate\.env`, Mac `~/Library/Application Support/real-estate/.env`)에 아래를 적고 앱을 다시 시작한다.

```powershell
# PAC 주소 확인 (Windows 인터넷 옵션의 '자동 구성 스크립트'에 해당)
(Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings').AutoConfigURL
```

```
AI_PAC_URL=http://wpad.example.com/proxy.pac
# 또는 PAC 대신 고정 프록시:  AI_PROXY_URL=http://proxy.example.com:8080
# 프록시를 거치지 않을 호스트:  NO_PROXY=intranet.example.com,.corp.local
# Windows 인증서 저장소에 없는 사내 인증서 파일(PEM)이면:  AI_CA_BUNDLE=C:\certs\corp-root-ca.pem
```

- 우선순위: `AI_PAC_URL` > `AI_PROXY_URL` > `HTTPS_PROXY`/`HTTP_PROXY` > 운영체제 시스템 설정(Windows 인터넷 옵션, macOS 네트워크 설정) > 직접 연결. 루프백 주소(127.0.0.1, localhost)는 항상 직접 연결한다.
- **macOS:** ‘시스템 설정 → 네트워크 → (연결) → 세부 사항… → 프록시’ 의 자동 프록시 구성(PAC URL)과 웹·보안 웹 프록시, ‘프록시 설정 예외’ 목록을 `scutil --proxy` 로 읽는다(읽지 못하면 직접 연결). PAC 주소 확인: `scutil --proxy | grep ProxyAutoConfigURLString`. 사내 루트 인증서는 키체인 접근에서 시스템/로그인 키체인에 넣고 ‘항상 신뢰’로 설정한다(파일로 지정하려면 `AI_CA_BUNDLE=/path/corp-root-ca.pem`, 이때는 키체인을 쓰지 않는다).
- PAC는 요청 주소마다 평가하고 10분간 캐시한다. 반환값이 여러 개면(`PROXY a; PROXY b; DIRECT`) 순서대로 시도하며 연결에 실패하면 다음으로 넘어간다.
- 프록시에 기본 인증이 필요하면 `http://사용자:비밀번호@host:port` 형식을 쓸 수 있다(로그·화면에는 표시되지 않음).
- **지원하지 않는 것:** SOCKS 프록시, NTLM/Kerberos(통합 Windows 인증) 프록시. PAC가 SOCKS만 반환하면 `PAC_UNSUPPORTED` 로 안내된다. 인증이 필요한 사내 프록시라면 로컬 인증 프록시(예: Px, CNTLM)를 `AI_PROXY_URL` 로 지정하는 방법이 있다.
- 연결 테스트가 `네트워크 오류` 로 실패하면: PAC 주소 접속 여부 → PAC가 대상 호스트에 프록시를 지정하는지 → 인증서(`AI_CA_BUNDLE`) 순서로 확인한다. PAC 로드/해석 실패는 오류 메시지에 `프록시(PAC) 설정 오류` 로 구분되어 나온다.

### 7-6. 오류 해결

| 안내 | 원인 / 조치 |
| --- | --- |
| API 키가 설정되지 않았습니다 | ‘설정 → AI 사진 설명’ 에서 선택한 공급자의 키를 입력·저장 (환경 변수 키는 사용하지 않음) |
| 인증에 실패했습니다 | 키 오타·폐기 여부, 프로젝트의 모델 사용 권한 확인 |
| 모델을 사용할 수 없습니다 | 설정의 모델 ID 확인(계정에서 쓸 수 있는 모델로 변경) 후 연결 테스트 |
| 사용량 제한에 도달했습니다 | 잠시 후 재시도, 요청 한도·결제 한도 확인 |
| 네트워크 오류 / 시간 초과 | 인터넷·프록시·방화벽 확인 후 재시도. 사내망이면 7-5 (`AI_PAC_URL`). `SELF_SIGNED_CERT_IN_CHAIN` 등 인증서 오류는 사내 루트 인증서가 Windows 인증서 저장소(Mac: 키체인)에 있는지 또는 `AI_CA_BUNDLE` 를 확인 |
| 모델 응답이 요구한 형식과 달라 사용할 수 없습니다 | 다시 생성하거나 직접 작성 (자막은 공백 포함 30자 이하 한 문장이어야 함) |
| 외부 전송 조건을 충족하지 않습니다 | 위의 ‘사진 확인’(개인정보 검토) 체크, 개인정보가 보이는 사진은 가린 사본 업로드·검토 후 ‘AI 분석’ → 전송 동의 창에서 ‘전송 동의하고 분석’ |
| 확인 필요 초안 | 사진과 대조해 ‘검토했음’ 체크 후 적용하거나 직접 수정 |

### 7-7. 검증 방법: 모의 테스트와 실호출은 다르다

- **모의 테스트(자동)**: `pytest` 는 공급자 호출을 모의 처리한다. 키·네트워크 없이 키 미설정, 잘못된 모델, 타임아웃, 잘못된 JSON, 수동 설명 보존, 교체된 사진의 응답 폐기, 동의 없는 전송 차단, 자막 변경 후 승인 무효화 등을 검증한다. 이는 **실제 OpenAI 호출이 성공했다는 뜻이 아니다.**
- **화면 흐름 확인(키 없이, 로컬 모의 서버)**: 개발 전용 모의 서버로 OpenAI 공급자의 UI 흐름만 확인할 수 있다 (실제 OpenAI 아님, 운영 환경 표시가 있으면 무시됨). 키 입력란에는 아무 문자열(`mock-not-real`)을 저장한다.
  ```powershell
  .\.venv\Scripts\python -m realestate.cli.mock_openai          # 창 1: 로컬 모의 서버 (MOCK_MODE=auth|rate|model|badjson|slow 로 오류도 재현)
  $env:OPENAI_RESPONSES_URL_LOCAL_TEST = "http://127.0.0.1:8799/v1/responses"   # 루프백 주소만 허용됨
  .\.venv\Scripts\python -m realestate                           # 창 2 → 설정에서 OpenAI 키 입력란에 mock-not-real 저장
  ```
- **실호출 확인 절차**: ① 설정 화면에서 실제 키 저장 → ② AI 켜기 → ③ ‘연결 테스트’ 성공 확인(테스트 이미지만 전송) → ④ 가상 샘플 사진 1장에서 ‘AI 분석’ → 전송 동의 창에서 ‘전송 동의하고 분석’을 눌러 생성 → ⑤ 초안 형식(30자 이내, 한국어)과 `needsReview` 를 사람이 확인. 실제 매물 사진은 개인정보 검토(‘사진 확인’)를 마친 뒤에만 사용한다.

## 8. YouTube Shorts 게시 (선택, 비공개 업로드)

승인된 매물의 **게시용 MP4** 를 사용자 본인의 YouTube 채널에 **항상 비공개(private)로** 올린다. 공개 전환은 YouTube Studio 에서 사람이 직접 한다. 앱은 광고의 적법성·YouTube 정책 적합성을 보증하지 않는다.

### 8-1. 준비 (한 번)
1. [Google Cloud 콘솔](https://console.cloud.google.com/)에서 프로젝트를 만들고 **YouTube Data API v3** 를 사용 설정한다.
2. ‘OAuth 동의 화면’을 구성한다. 사용자 유형 ‘외부’, 범위 `https://www.googleapis.com/auth/youtube`(업로드·비공개 전환·삭제에 필요). 게시 인원이 소수이면 앱을 ‘테스트’ 상태로 두고 **테스트 사용자**에 사용자 구글 계정을 추가한다. 테스트 상태에서는 연결(갱신 토큰)이 약 7일 뒤 만료되어 다시 연결해야 할 수 있다. ‘프로덕션’으로 게시하면 만료는 없어지지만 미인증 앱 경고가 표시된다(범위가 민감 범위라 정식 공개에는 Google 의 앱 인증이 필요할 수 있음). 최신 조건은 Google 문서를 확인한다.
3. ‘사용자 인증 정보’에서 **OAuth 클라이언트 ID(웹 애플리케이션)** 를 만들고, **승인된 리디렉션 URI** 에 앱 ‘설정 → YouTube 채널 연결’ 카드에 표시되는 주소를 등록한다(기본 `http://127.0.0.1:8787/api/youtube/callback`). 앱이 8787 포트가 사용 중이라 다른 포트로 시작되면 주소가 달라져 연결이 실패하므로, 8787 을 비워 두거나 `.env` 에 `PORT` 와 `GOOGLE_REDIRECT_URI` 를 맞춰 적는다.
4. `.env` 에 `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` 을 적고 앱을 다시 시작한다 ([.env.example](.env.example) 참고). 비밀 값은 Git 에 올리지 않는다. 여러 PC에 배포할 때는 PC 마다 `%APPDATA%\real-estate\.env` 에 값을 넣어야 하므로, 각자 본인 Google 프로젝트를 쓰는 편이 안전하다.

### 8-2. 사용
1. ‘설정 → YouTube 채널 연결 → 내 YouTube 채널 연결’ → Google 로그인·권한 허용. 연결 정보(갱신 토큰)는 암호화해 저장하며 화면에는 내려가지 않는다. Google 이 앱으로 돌려보내는 주소(`/api/youtube/callback`)는 앱의 로그인 없이 동작하지만, 연결을 시작할 때 만든 **무작위 `state`(1회용·10분 만료, PKCE 결합)** 가 맞아야만 완료된다.
2. 매물을 승인하고 ‘검증·승인·내보내기’에서 **게시용 MP4 내보내기**를 한다.
3. 같은 화면 아래 ‘YouTube Shorts 게시’에서 ‘비공개로 YouTube에 업로드’ → 확인 체크 후 업로드. 제목·설명은 승인된 같은 데이터로 앱이 만들며(끝에 `#Shorts` 추가) 사용자가 바꿀 수 없다.
4. YouTube Studio 에서 영상·제목·설명을 확인한 뒤 직접 공개로 전환한다.

### 8-3. 업로드가 막히는 경우
승인 전·테스트 데이터·검증 차단(예: 계약 완료), 채널 미연결, **게시용 렌더 이후 매물 정보가 바뀐 경우**(다시 내보내야 함), 설명란이 YouTube 한도(5,000바이트)를 넘는 경우, 자동 생성 문구에 금지 표현이 있는 경우, 삭제 상태 매물. 사유는 화면에 목록으로 나온다.

### 8-4. 게시 이후 관리
- 게시 후 가격·사진·거래 상태·비교 자료·조건이 바뀌면 기존 영상에 ‘수정·삭제 확인 필요’가 표시된다. 계약 완료·의뢰 철회 상태에서 올린 영상이 남아 있으면 담당자 확인 문구가 표시된다.
- ‘비공개로 되돌리기’와 ‘영상 삭제’(되돌릴 수 없음)를 앱에서 할 수 있다. YouTube 에 영상이 남아 있는 매물은 영구 삭제할 수 없다. 사용자가 Studio 에서 공개로 바꾼 상태는 앱이 알 수 없다.
- 채널 연결을 해제하면 Google 에 권한 취소를 요청한다. 구글 계정의 ‘서드파티 앱 액세스’에서도 직접 제거할 수 있다.

### 8-5. 한도·주의
- 업로드는 프로젝트 기본 한도(문서 기준 일 100건 수준)에 따르며, 한도 초과·권한 만료·네트워크 오류는 구분해 안내한다. 한도는 Google 정책에 따라 바뀔 수 있으니 [공식 문서](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits)를 확인한다.
- 사내망에서는 AI 호출과 같은 프록시/PAC 설정(7-5)을 사용한다.
- **실제 Google 계정으로는 아직 업로드를 확인하지 못했다.** 자동 테스트는 Google 호출을 모의 처리한다. 처음에는 가상 샘플이 아닌 실제 승인 매물이 필요하므로, 개인 테스트 채널로 한 건을 비공개 업로드해 보고 삭제하는 절차를 권한다.

## 9. 보안(로그인 없음)·매물 상태

**로그인이 없다.** 한 사람이 자기 PC 에서 쓰는 앱이므로 계정·비밀번호·세션 쿠키·사용자 관리 화면이 없고, 모든 요청은 하나뿐인 로컬 사용자(‘관리자’, 내부 ID `local`)의 것으로 처리한다. 그래서 접근 통제는 “이 PC 의 이 앱 화면만 이 앱의 API 를 쓸 수 있다”로 한정되며, 다음 장치로 지킨다.

- **이 PC 에서만 접속:** 서버는 `127.0.0.1` 에만 바인딩한다. 로그인이 없으므로 **루프백이 아닌 `HOST`(예: `0.0.0.0`) 는 거부**하고 “설정 오류”로 끝난다. 접속하는 누구나 모든 매물·설정·저장된 API 키의 사용 권한을 갖게 되기 때문이다. 위험을 알고도 열려면 `ALLOW_NON_LOOPBACK_HOST=1` 을 함께 주고(`ALLOWED_HOSTS=이름1,이름2` 로 받을 Host 이름을 추가), 방화벽 등으로 직접 보호해야 한다. 권하지 않는다.
- **Host 허용 목록(DNS 리바인딩 방어):** `Host` 가 `127.0.0.1`·`localhost`·`[::1]` 이 아니면 화면·API·파일 모두 403 으로 거부한다. 공격자 도메인이 127.0.0.1 로 풀리게 만들어도 읽을 수 없다.
- **교차 출처 요청 차단(CSRF):** 상태를 바꾸는 요청(POST·PUT·PATCH·DELETE·OPTIONS)은 `Origin` 이 있으면 요청을 받은 Host 와 같은 출처여야 하고, 브라우저가 붙이는 `Sec-Fetch-Site` 가 같은 출처(`same-origin`)가 아니면(같은 PC 의 다른 포트 `same-site` 포함) 거부한다. `/api/` 요청에는 사용자 정의 헤더 `X-Requested-With` 도 필요하며 CORS 는 허용하지 않는다. 그래서 다른 웹사이트가 열려 있어도 `http://127.0.0.1:8787/api/...` 로 매물을 만들거나 키·호환 API 주소를 바꾸는 요청을 보낼 수 없다. 화면(NiceGUI)의 웹소켓·업로드도 같은 검사를 받는다. `/api/` 의 GET 도 다른 사이트에서 부른 것이면 거부한다(Google 이 사용자를 돌려보내는 YouTube 연결 콜백만 예외이며, 위 8-2 의 `state` 검증이 따른다).
- **그 밖의 장치:** 모든 응답에 보안 헤더(`nosniff`·`X-Frame-Options: DENY`·`Cross-Origin-Resource-Policy: same-origin`, JSON API 에는 CSP), 요청 본문 크기 제한(JSON 10KB~, 사진 25MB), 업로드 사진·결과물은 형식이 맞는 파일 이름만 같은 출처로 제공(`..`·경로 이탈 차단), API 키·YouTube 토큰은 AES-256-GCM 으로 암호화해 저장(7-1).
- **한계:** 이 PC 에 이미 들어와 있는 프로그램·다른 Windows 계정의 접근(같은 PC 의 로컬 포트에 직접 연결하는 프로그램)까지는 막지 못한다. 민감한 PC 라면 Windows 계정을 나누고, 데이터 폴더 `%APPDATA%\real-estate` 는 본인 계정만 읽도록 둔다.

**매물 상태:** 매물별 작업 상태는 **저장 · 진행중 · 완료 · 삭제** 이며 목록 또는 편집 화면에서 바꾼다. ‘삭제’는 휴지통(복원 가능)이고, 삭제 상태에서만 ‘영구 삭제’(사진·결과 영상 포함)가 가능하다. 작업 상태는 승인·검증과 별개이며 ‘완료’로 바꿔도 게시용 검증은 그대로 적용된다.

**AI 공급자:** OpenAI / Gemini / Claude 중 선택하고 본인 키를 입력하며(7장), OpenAI 호환 API 를 추가로 등록할 수 있다.

사진 저장 한도는 기본 500MB(`MAX_USER_MEDIA_MB`). 업로드 사진은 `/api/media/…` 로만 볼 수 있다.

## 10. 배포·업데이트 운영 (개발자·운영자용)

구성: **설치 파일(`RealEstateShorts-Setup-x.y.z.exe`, Mac 은 `RealEstateShorts-x.y.z-mac-<arm64|x86_64>.zip/.dmg`)은 GitHub Releases 에, 업데이트 안내 파일(`version.json`, 수 KB)만 Cafe24 호스팅에** 둔다. 앱은 `version.json` 의 https 주소를 확인해 새 버전이 있으면 GitHub Releases 의 설치 파일을 내려받는다. **Mac 앱의 빌드·CI·플랫폼별 version.json 은 1-1-3 ~ 1-1-5.**

> **Cafe24 ‘뉴아우토반’(‘save’ 요금제) 호스팅은 정적 파일만 올릴 수 있다.** 이 앱을 서버에서 실행하거나 영상을 만들 수는 없다. `version.json` 한 파일을 올리는 용도로만 쓴다. 앱은 각 사용자의 Windows PC에서 실행된다.

### 10-1. 설치 파일 빌드

필요: 개발 환경(2장), [Inno Setup 6](https://jrsoftware.org/isdl.php)(설치 파일 생성. 없으면 PyInstaller 결과만 만들고 건너뜀), 한국어 설치 화면을 원하면 `Korean.isl`(없으면 영어 화면, `packaging\Korean.isl` 에 두면 적용). PyInstaller 는 스크립트가 필요하면 자동 설치한다(`pip install -e ".[build]"` 로 미리 설치해도 된다).

```powershell
# 1) 버전을 올린다: realestate\version.py 의 __version__ (pyproject·빌드·설치 파일이 모두 이 값을 쓴다)
# 2) 빌드 (결과: dist\RealEstateShorts\ , dist\installer\RealEstateShorts-Setup-<버전>.exe , dist\version.json)
.\packaging\build.ps1 -Notes "변경 내용 1","변경 내용 2" -PrivateKey C:\keys\update-private.pem
```

옵션: `-CleanVenv`(`build\venv` 에 깨끗한 환경을 새로 만들어 빌드), `-SkipInstaller`(PyInstaller 까지만), `-InstallerUrl`(설치 파일이 올라갈 https 주소. 생략하면 git 원격 주소로 `https://github.com/<계정>/<저장소>/releases/download/v<버전>/RealEstateShorts-Setup-<버전>.exe` 를 추정), `-MinVersion`(이 버전 미만은 ‘필수 업데이트’로 표시), `-PrivateKey`(서명, 10-4). 빌드가 끝나면 설치 파일의 **SHA-256** 이 출력되고 `dist\version.json` 에 크기와 함께 들어간다. 설치 파일은 관리자 권한 없이 `%LOCALAPPDATA%\Programs\RealEstateShorts` 에 설치되고, 제거해도 사용자 데이터는 지우지 않는다. `public\fonts` 에 글꼴이 있으면 함께 포함되므로 재배포 허용 여부를 확인한다(5장).

### 10-2. 올리는 순서

1. **GitHub Releases 에 설치 파일을 먼저 올린다.** 태그 `v<버전>`(예: `v2.1.0`)로 Release 를 만들고 `dist\installer\RealEstateShorts-Setup-<버전>.exe` 를 첨부한다. 사용자가 로그인 없이 내려받을 수 있어야 하므로 저장소(Releases)가 공개여야 한다.
2. **그다음 `dist\version.json` 을 Cafe24 호스팅에 올린다**(FTP 등. 예: `www/real-estate/version.json`). 순서가 바뀌면 사용자가 아직 없는 파일을 내려받으려 할 수 있다. 브라우저로 주소를 열어 JSON 이 보이는지 확인한다.
3. `version.json` 을 직접 만들려면 `build.ps1` 없이도 된다:
   ```powershell
   .\.venv\Scripts\python tools\make_version_json.py --installer dist\installer\RealEstateShorts-Setup-2.1.0.exe `
     --url https://github.com/<계정>/<저장소>/releases/download/v2.1.0/RealEstateShorts-Setup-2.1.0.exe `
     --notes "변경 내용 1" --notes "변경 내용 2" [--min-version 2.0.0] [--private-key update-private.pem] --out dist\version.json
   ```

`version.json` 모양: `{"version", "notes": [...], "minVersion"?, "installer": {"url", "sha256", "size", "signature"?}}`. 설치 파일 주소와 `version.json` 주소는 모두 **https** 여야 한다(앱이 다른 주소는 거부한다).

### 10-3. 앱이 업데이트 주소를 알게 하기 (`UPDATE_URL`)

- **권장(배포판 고정):** `realestate\version.py` 의 `DEFAULT_UPDATE_URL = "https://내도메인.co.kr/real-estate/version.json"` 을 채우고 빌드한다. 사용자는 아무 설정도 하지 않는다.
- 또는 사용자 PC의 `%APPDATA%\real-estate\.env`(Mac: `~/Library/Application Support/real-estate/.env`)에 `UPDATE_URL=https://내도메인.co.kr/real-estate/version.json` 를 적는다(이 값이 `DEFAULT_UPDATE_URL` 보다 우선).
- 주소가 비어 있으면 업데이트 기능은 화면에서 숨겨진다. 앱은 시작 직후와 이후 12시간마다 자동으로 확인하며 설정 화면의 ‘프로그램 정보 / 업데이트’에서 바로 확인할 수도 있다. 업데이트는 [업데이트] 버튼을 눌러야 시작되고, 내려받은 파일을 검증한 뒤 설치 프로그램(`/SILENT`)을 실행하고 앱은 종료되며 설치가 끝나면 다시 시작된다. `minVersion` 은 ‘필수 업데이트’ 표시만 하며 강제 설치는 하지 않는다.

### 10-4. 서명 키 (권장, 처음 배포하기 전에 한 번)

`version.json` 이 있는 호스팅이 뚫려도 가짜 설치 파일이 설치되지 않도록 설치 파일의 SHA-256 에 **Ed25519 서명**을 붙인다. 공개 키가 앱에 들어 있으면 서명이 없거나 틀린 업데이트는 설치하지 않는다(공개 키가 비어 있으면 SHA-256 만 검증).

```powershell
# 1) 비공개 키 만들기 (저장소 밖에 보관! 잃어버리면 기존 사용자에게 새 서명 업데이트를 줄 수 없다)
.\.venv\Scripts\python -c "from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as K; from cryptography.hazmat.primitives import serialization as s; open('update-private.pem','wb').write(K.generate().private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()))"
#    (openssl 이 있으면: openssl genpkey -algorithm ed25519 -out update-private.pem)
# 2) 공개 키(base64) 출력
.\.venv\Scripts\python tools\make_version_json.py --private-key update-private.pem --print-public-key
# 3) 출력된 값을 realestate\version.py 의 UPDATE_PUBLIC_KEY = "..." 에 넣고 다시 빌드한다
# 4) 이후 빌드할 때마다 -PrivateKey update-private.pem 을 준다 (version.json 에 signature 가 들어간다)
```

공개 키를 넣기 **전에** 배포한 버전은 서명을 요구하지 않으므로, 첫 배포 전에 키를 만들어 넣는 것이 좋다. `*.pem` 은 `.gitignore` 에 있다.

### 10-5. 무결성(SHA-256)과 확인 방법

- `make_version_json.py` 가 설치 파일의 SHA-256·크기를 계산해 `version.json` 에 넣는다. 앱은 내려받은 파일의 SHA-256 이 일치하지 않으면(서명 키가 있으면 서명도) 설치하지 않고 파일을 지운다. 설치 파일 최대 크기 한도는 800MB 이다.
- 직접 확인: `Get-FileHash dist\installer\RealEstateShorts-Setup-2.1.0.exe -Algorithm SHA256`
- 배포 전 시험: 이전 버전을 설치한 PC에서 설정 → ‘프로그램 정보 / 업데이트’ → 확인 → 업데이트가 끝까지 되는지, 데이터가 그대로인지 본다.

## 11. 문제 해결

| 증상 | 확인 |
| --- | --- |
| 브라우저가 열리지 않는다 | 검은 창에 적힌 주소(`주소: http://127.0.0.1:…`)를 브라우저에 직접 입력한다. 기본 브라우저 설정이 없으면 이렇게 된다 |
| “이미 실행 중입니다” 라고 나온다 | 이미 열려 있는 앱의 주소를 열어 준 것이다. 응답이 없다고 나오면 작업 관리자에서 `RealEstateShorts`(개발 중이면 `python`)를 끝낸 뒤 다시 실행한다 |
| “…번 포트가 사용 중이어서 … 번 포트를 사용합니다” | 정상이다. 다만 YouTube 연결은 포트가 8787 이어야 한다(8-1) |
| 시작하자마자 “설정 오류: …” 로 끝난다 | 메시지대로 `.env` 를 고친다. 예: `APP_SECRET` 이 32자 미만, 루프백이 아닌 `HOST`(9장), 로그인이 있던 이전 버전의 `app.db`(“이전 버전의 데이터베이스” — `app.db*`·`users\` 를 옮기거나 지운다) |
| 화면이 “허용되지 않은 주소입니다”(BAD_HOST)로 나온다 | 주소창의 주소가 `http://127.0.0.1:포트` 또는 `http://localhost:포트` 가 아니다. 그 주소로 접속한다(9장) |
| 설치할 때 Windows 경고(SmartScreen)가 뜬다 | 코드 서명이 없는 설치 파일의 일반적인 경고다. 추가 정보 → 실행. 백신이 막으면 예외로 허용하거나 배포자에게 문의한다 |
| Mac 에서 “확인되지 않은 개발자” / “손상되었기 때문에 열 수 없습니다” | Developer ID 서명·공증을 하지 않은 앱의 Gatekeeper 경고다. 우클릭 → 열기(macOS 15 는 시스템 설정 → 개인정보 보호 및 보안 → 그래도 열기). 안 되면 `xattr -dr com.apple.quarantine /Applications/RealEstateShorts.app` (1-1-1) |
| Mac 에서 앱을 열었는데 아무 창도 안 뜬다 | 화면은 브라우저에 열린다(잠시 걸릴 수 있다). 안 열리면 `http://127.0.0.1:8787` 을 직접 연다. 계속 안 되면 `~/Library/Logs/real-estate/real-estate.log` 를 확인한다 |
| Mac 에서 ‘내 Mac 한국어 음성’이 없다 / ‘설치된 한국어 음성이 없습니다’ | 시스템 설정 → 손쉬운 사용 → 음성 콘텐츠 → 시스템 음성 → 음성 관리에서 한국어 음성(Yuna 등)을 내려받고 앱을 다시 시작한다 |
| Mac 에서 업데이트 뒤 이전 버전으로 남는다 | `~/Library/Logs/real-estate/update.log` 를 본다. 앱이 있는 폴더(보통 /Applications)에 쓸 권한이 없거나 앱이 dmg 안에서 실행 중이면 실패한다. 앱을 `응용 프로그램` 폴더로 옮겨 다시 시도한다(실패하면 이전 버전으로 되돌리고 다시 연다) |
| 영상 글씨가 다른 글꼴로 나온다 | `public\fonts` 에 `BinggraeSamanco*.ttf` 가 없어 시스템 고딕으로 대체된 것이다(5장). 설치판은 배포자가 글꼴을 넣고 빌드해야 한다 |
| 렌더가 느리거나 메모리가 부족하다 | 다른 프로그램을 끄고, `RENDER_ENCODE_THREADS=2`, `RENDER_FRAME_CONCURRENCY=1`, `RENDER_INTERPOLATOR=bilinear` 로 낮춰 본다(5장). 렌더는 한 번에 한 건만 돈다(`RENDER_CONCURRENCY=1`) |
| 영상에 소리(음성)가 없다 | ‘영상 소리’에서 ‘음성 만들기’를 눌렀는지, ‘내 PC 한국어 음성’은 Windows 에, ‘내 Mac 한국어 음성’은 macOS 에 한국어 음성이 설치되어 있는지 확인한다 |
| AI 연결 테스트가 ‘네트워크 오류’ | 7-5, 7-6 |
| 업데이트가 안 보이거나 ‘확인하지 못했습니다’ | `UPDATE_URL`(또는 `DEFAULT_UPDATE_URL`)이 https 인지, 브라우저로 그 주소를 열면 JSON 이 보이는지, `version.json` 의 버전이 설치된 버전보다 높은지 확인한다(10장) |
| `설치.bat` 이 Python 을 못 찾는다 | Python 3.11+ 설치 후 ‘Add python.exe to PATH’ 를 체크하고 `설치.bat` 을 다시 실행한다(창을 새로 열어야 PATH 가 반영된다) |
| 데이터를 잃었다 | `%APPDATA%\real-estate`(Mac: `~/Library/Application Support/real-estate`, 개발은 `data\`)에서 `app.db`·`users\`·`.dev-app-secret` 을 백업에서 복원한다(1장) |

## 12. 폴더 구조

```
realestate/             Python 패키지
  launcher.py, __main__.py   실행기 (빈 포트·브라우저·단일 실행·종료 처리)
  updater.py, version.py     업데이트 확인·내려받기·검증, 버전(단일 출처)
  lib/                       스키마, 검증, 승인, 비교 엔진·카드, CSV, 스토리보드, 모션, YouTube 초안
  lib/ai/                    AI 사진 설명 공통 로직 (응답 스키마, 초안·자막 적용 규칙, 일괄 실행)
  render/                    Pillow 오버레이 + OpenCV 사진 합성 + FFmpeg 인코딩
  server/                    FastAPI API: 접근 가드(Host·Origin)·DB(SQLite)·키 금고·매물·렌더 작업·YouTube·음성
  server/ai/                 공급자(OpenAI·Gemini·Claude·호환)·레지스트리·네트워크(PAC)·서비스
  ui/                        NiceGUI 화면 (pages/ = 목록·편집 탭·설정)
  cli/                       render / stills / import_molit / make_samples / make_music / mock_openai
tests/                  pytest (약 630개, 모의 네트워크·모의 렌더·가상 macOS 분기)
packaging/              build.ps1, PyInstaller spec(realestate.spec), Inno Setup(installer.iss), 아이콘 / Mac: build-mac.sh, realestate-mac.spec, entitlements.plist
tools/                  make_version_json.py(업데이트 정보 생성), compare_videos.py(영상 비교)
scripts/                measure-render-py.ps1 (렌더 성능 측정)
samples/, public/sample-media/   가상 샘플        public/fonts, public/music   글꼴·배경 음악
docs/                   광고 규칙 정리
설치.bat, 실행.bat       개발·휴대용 설치/실행 (일반 사용자는 Setup.exe)     설치.command, 실행.command   Mac 용 (1-1장)
.github/workflows/      build-mac.yml (Mac 앱 빌드·릴리스), test.yml (수동 시험)
data/                   (개발 실행 시) 앱 데이터(app.db, users/local/…) — Git 제외
```
