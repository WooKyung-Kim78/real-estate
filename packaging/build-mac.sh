#!/usr/bin/env bash
# 부동산 매물 쇼츠 제작기 macOS 빌드: PyInstaller(.app) → 서명 → (공증) → zip(업데이트용) + dmg(처음 설치용) + sha256 → (version.json)
#
# 사용법 (Mac 에서, 저장소 루트 어디서나):  bash packaging/build-mac.sh
# 결과 (<버전> 은 realestate/version.py 의 __version__, <arch> 는 arm64 또는 x86_64):
#   dist/RealEstateShorts.app
#   dist/RealEstateShorts-<버전>-mac-<arch>.zip   (앱 안의 업데이트가 내려받는 파일, ditto -c -k --keepParent)
#   dist/RealEstateShorts-<버전>-mac-<arch>.dmg   (처음 설치용: 앱 + Applications 바로가기)
#   각 파일 옆의 .sha256  (내용: "<해시>  <파일 이름>")
#   dist/version.json  (INSTALLER_URL_BASE 또는 ZIP_URL 을 줄 때만)
#
# 환경 변수 (모두 선택. 하나도 없이 실행해도 임시(ad-hoc) 서명본이 만들어진다):
#   PYTHON                 사용할 파이썬. 없으면 .venv/bin/python (없으면 python3 -m venv .venv 로 만든다)
#   TARGET_ARCH            arm64 | x86_64 (PyInstaller 와 파일 이름에 쓴다. 기본: uname -m). universal2 는 업데이트 파일 이름 규칙에 없어 쓰지 않는다
#   CODESIGN_IDENTITY      Developer ID 서명 ID (예: "Developer ID Application: 이름 (TEAMID)"). 주면 번들 안의 모든 Mach-O 를
#                          안쪽부터 --options runtime + packaging/entitlements.plist 로 서명한 뒤 앱을 서명한다
#   NOTARY_PROFILE         xcrun notarytool store-credentials 로 저장한 키체인 프로필 이름 (공증)
#   APPLE_ID, APPLE_TEAM_ID, APPLE_APP_PASSWORD   NOTARY_PROFILE 대신 쓰는 공증 자격 증명 (앱 암호)
#   INSTALLER_URL_BASE     zip 을 올릴 주소의 폴더 (예: https://github.com/<계정>/<저장소>/releases/download/v<버전>). 주면 version.json 을 만든다
#   ZIP_URL                zip 의 전체 주소 (INSTALLER_URL_BASE 보다 우선)
#   NOTES                  version.json 의 변경 내용 (줄마다 한 항목)
#   UPDATE_PRIVATE_KEY_FILE  Ed25519 비공개 키 파일. 주면 version.json 에 서명을 넣는다
#   ALLOW_NON_DARWIN=1     Mac 이 아닌 곳에서 문법 검사(bash -n) 등을 할 때만. 실제 빌드는 macOS 에서만 된다
#
# Developer ID 서명 + 공증 (Apple Developer Program 계정 필요):
#   export CODESIGN_IDENTITY="Developer ID Application: 이름 (TEAMID)"
#   xcrun notarytool store-credentials "re-notary" --apple-id "you@example.com" --team-id TEAMID --password "앱-암호"
#   export NOTARY_PROFILE="re-notary"
#   bash packaging/build-mac.sh
#   (엔타이틀먼트 packaging/entitlements.plist: allow-unsigned-executable-memory 는 파이썬 ctypes/libffi·NumPy·OpenCV 에,
#    disable-library-validation 은 번들 안의 파이썬 런타임과 확장 모듈(.so/.dylib)을 불러오는 데 PyInstaller 앱이 필요로 한다)
#
# Gatekeeper: 임시 서명본은 공증되지 않아 처음 열 때 경고가 뜬다. 앱을 우클릭 → 열기 를 하거나,
#   xattr -dr com.apple.quarantine /Applications/RealEstateShorts.app
# 임시 서명은 Apple Silicon 에서 실행되게 하려는 최소한의 서명이며, 개발자 신원을 보증하지 않는다.
set -euo pipefail

step() { printf '\n== %s\n' "$*"; }
info() { printf '%s\n' "$*"; }
warn() { printf '경고: %s\n' "$*" >&2; }
die() { printf '오류: %s\n' "$*" >&2; exit 1; }

if [ "$(uname -s)" != "Darwin" ] && [ "${ALLOW_NON_DARWIN:-}" != "1" ]; then
    die "이 스크립트는 macOS 에서만 실행할 수 있습니다 (문법 검사만 하려면 bash -n 을 쓰세요)."
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# --- 파이썬 환경
step "빌드 환경 준비"
if [ -n "${PYTHON:-}" ]; then
    PY="$PYTHON"
else
    PY="$ROOT/.venv/bin/python"
    if [ ! -x "$PY" ]; then
        command -v python3 >/dev/null 2>&1 || die "python3 를 찾을 수 없습니다. 설치.command 를 먼저 실행하거나 PYTHON 환경 변수를 지정하세요."
        info ".venv 를 만듭니다..."
        python3 -m venv .venv || die ".venv 를 만들 수 없습니다"
    fi
fi
"$PY" -m pip install --upgrade pip || die "pip 업데이트 실패"
"$PY" -m pip install -e ".[build]" || die "빌드 패키지 설치 실패"

VERSION="$("$PY" -c 'from realestate.version import __version__; print(__version__)')" || die "realestate/version.py 에서 __version__ 을 읽을 수 없습니다"
[ -n "$VERSION" ] || die "버전이 비어 있습니다"

ARCH_RAW="${TARGET_ARCH:-$(uname -m)}"
case "$ARCH_RAW" in
    arm64|aarch64) ARCH="arm64" ;;
    x86_64) ARCH="x86_64" ;;
    *) die "지원하지 않는 아키텍처입니다: $ARCH_RAW (arm64 또는 x86_64)" ;;
esac
if [ -n "${TARGET_ARCH:-}" ]; then export TARGET_ARCH="$ARCH"; fi
info "버전 $VERSION · 아키텍처 $ARCH"

APP="dist/RealEstateShorts.app"
EXE="$APP/Contents/MacOS/RealEstateShorts"
ZIP_NAME="RealEstateShorts-$VERSION-mac-$ARCH.zip"
DMG_NAME="RealEstateShorts-$VERSION-mac-$ARCH.dmg"
ZIP="dist/$ZIP_NAME"
DMG="dist/$DMG_NAME"
STAGE="build/dmg-stage"
NOTARY_ZIP="build/notarize.zip"
trap 'rm -rf "$STAGE" "$NOTARY_ZIP"' EXIT

# --- 번들될 FFmpeg (로그에 남겨 라이선스·아키텍처를 확인할 수 있게 한다)
step "FFmpeg 확인"
FFMPEG_EXE="$("$PY" -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')" || die "imageio_ffmpeg 의 FFmpeg 를 찾을 수 없습니다"
info "$FFMPEG_EXE"
chmod +x "$FFMPEG_EXE" 2>/dev/null || true
{ "$FFMPEG_EXE" -version 2>&1 || true; } | sed -n '1p'
(lipo -archs "$FFMPEG_EXE" 2>/dev/null || file "$FFMPEG_EXE" || true)
if ! command -v ffmpeg >/dev/null 2>&1; then info "(PATH 에 ffmpeg 가 없어도 앱은 번들된 FFmpeg 를 씁니다)"; fi

# --- 글꼴 (라이선스 때문에 저장소에 없다)
FONT_COUNT="$({ find public/fonts -maxdepth 1 -type f \( -iname '*.ttf' -o -iname '*.otf' -o -iname '*.woff2' \) 2>/dev/null || true; } | wc -l | tr -d ' ')"
if [ "$FONT_COUNT" = "0" ]; then
    warn "public/fonts 에 글꼴 파일이 없습니다. 번들에 글꼴이 포함되지 않으며 영상 자막은 시스템 글꼴로 대체됩니다 (README 의 글꼴 안내 참고)."
else
    info "글꼴 ${FONT_COUNT}개 포함"
fi

# --- 아이콘 + PyInstaller
step "아이콘 생성"
"$PY" packaging/make_icon.py build/app.icns || die "아이콘 생성 실패"

step "PyInstaller 빌드"
rm -rf "$APP" dist/RealEstateShorts "$ZIP" "$DMG" "$ZIP.sha256" "$DMG.sha256"
"$PY" -m PyInstaller packaging/realestate-mac.spec --noconfirm --clean --distpath dist --workpath build/pyi || die "PyInstaller 빌드 실패"
[ -x "$EXE" ] || die "$EXE 가 만들어지지 않았습니다"
info "만들었습니다: $APP ($(du -sh "$APP" | cut -f1))"

# 번들 안의 FFmpeg: 실행 권한을 보장한다
FFMPEG_IN_APP_COUNT=0
while IFS= read -r f; do
    [ -n "$f" ] || continue
    chmod +x "$f"
    FFMPEG_IN_APP_COUNT=$((FFMPEG_IN_APP_COUNT + 1))
done < <(find "$APP" -type f -name 'ffmpeg-*' 2>/dev/null)
[ "$FFMPEG_IN_APP_COUNT" -gt 0 ] || die "번들 안에서 FFmpeg(ffmpeg-*)를 찾을 수 없습니다"

# --- 서명
sign_ffmpeg_adhoc() {
    local f
    while IFS= read -r f; do
        [ -n "$f" ] || continue
        codesign --force --sign - "$f"
    done < <(find "$APP" -type f -name 'ffmpeg-*' 2>/dev/null)
}

list_macho_inside_out() {
    local f
    find "$APP" -type f | while IFS= read -r f; do
        if file -b "$f" | grep -q 'Mach-O'; then printf '%s\n' "$f"; fi
    done | awk '{ print length($0) "\t" $0 }' | sort -rn | cut -f2-
}

SIGNED_WITH_DEVELOPER_ID=0
if [ -n "${CODESIGN_IDENTITY:-}" ]; then
    step "Developer ID 서명 (안쪽부터)"
    while IFS= read -r f; do
        [ -n "$f" ] || continue
        codesign --force --timestamp --options runtime --entitlements packaging/entitlements.plist --sign "$CODESIGN_IDENTITY" "$f" || die "서명 실패: $f"
    done < <(list_macho_inside_out)
    codesign --force --timestamp --options runtime --entitlements packaging/entitlements.plist --sign "$CODESIGN_IDENTITY" "$APP" || die "앱 서명 실패"
    codesign --verify --deep --strict --verbose=2 "$APP" || die "서명 검증 실패"
    SIGNED_WITH_DEVELOPER_ID=1
else
    step "임시(ad-hoc) 서명"
    info "CODESIGN_IDENTITY 가 없어 Developer ID 서명은 건너뜁니다 (처음 열 때 우클릭 → 열기 가 필요합니다)."
    sign_ffmpeg_adhoc
    codesign --force --deep --sign - "$APP" || die "임시 서명 실패"
    codesign --verify --deep --strict --verbose=2 "$APP" || warn "서명 검증에 실패했습니다. 앱이 실행되지 않을 수 있으니 실행해 확인하세요."
fi

# --- 공증 (선택)
notary_submit() {
    if [ -n "${NOTARY_PROFILE:-}" ]; then
        xcrun notarytool submit "$NOTARY_ZIP" --wait --keychain-profile "$NOTARY_PROFILE" 2>&1
    else
        xcrun notarytool submit "$NOTARY_ZIP" --wait --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --password "$APPLE_APP_PASSWORD" 2>&1
    fi
}

if [ -n "${NOTARY_PROFILE:-}" ] || { [ -n "${APPLE_ID:-}" ] && [ -n "${APPLE_TEAM_ID:-}" ] && [ -n "${APPLE_APP_PASSWORD:-}" ]; }; then
    if [ "$SIGNED_WITH_DEVELOPER_ID" != "1" ]; then
        warn "공증에는 Developer ID 서명(CODESIGN_IDENTITY)이 필요해 공증을 건너뜁니다."
    else
        step "공증 (notarytool)"
        rm -f "$NOTARY_ZIP"
        ditto -c -k --keepParent "$APP" "$NOTARY_ZIP" || die "공증용 zip 생성 실패"
        NOTARY_OUT="$(notary_submit)" || { printf '%s\n' "$NOTARY_OUT" >&2; die "공증 요청 실패"; }
        printf '%s\n' "$NOTARY_OUT"
        printf '%s\n' "$NOTARY_OUT" | grep -q 'status: Accepted' || die "공증이 승인되지 않았습니다 (위 로그와 xcrun notarytool log 로 확인하세요)"
        xcrun stapler staple "$APP" || die "공증 티켓 붙이기(staple) 실패"
        xcrun stapler validate "$APP" || warn "staple 검증에 실패했습니다"
    fi
else
    info "NOTARY_PROFILE 또는 APPLE_ID+APPLE_TEAM_ID+APPLE_APP_PASSWORD 가 없어 공증은 건너뜁니다."
fi

# --- zip (업데이트용, 공증·staple 이후) + dmg (처음 설치용)
step "zip 만들기"
ditto -c -k --keepParent "$APP" "$ZIP" || die "zip 생성 실패"

step "dmg 만들기"
rm -rf "$STAGE"
mkdir -p "$STAGE"
ditto "$APP" "$STAGE/RealEstateShorts.app" || die "dmg 준비 실패"
ln -s /Applications "$STAGE/Applications"
DMG_OK=0
for attempt in 1 2 3; do
    if hdiutil create -volname "부동산 매물 쇼츠 제작기" -srcfolder "$STAGE" -ov -format UDZO "$DMG"; then DMG_OK=1; break; fi
    warn "hdiutil 이 실패했습니다 (시도 $attempt/3). 잠시 뒤 다시 시도합니다."
    sleep 5
done
[ "$DMG_OK" = "1" ] || die "dmg 생성 실패"
if [ "$SIGNED_WITH_DEVELOPER_ID" = "1" ]; then
    codesign --force --timestamp --sign "$CODESIGN_IDENTITY" "$DMG" || warn "dmg 서명에 실패했습니다"
fi

step "SHA-256"
for name in "$ZIP_NAME" "$DMG_NAME"; do
    (cd dist && shasum -a 256 "$name" > "$name.sha256") || die "sha256 생성 실패: $name"
done
for name in "$ZIP_NAME" "$DMG_NAME"; do
    printf '%s  (%s)\n' "$(cat "dist/$name.sha256")" "$(du -h "dist/$name" | cut -f1)"
done

# --- version.json (선택)
ZIP_URL_FINAL=""
if [ -n "${ZIP_URL:-}" ]; then
    ZIP_URL_FINAL="$ZIP_URL"
elif [ -n "${INSTALLER_URL_BASE:-}" ]; then
    ZIP_URL_FINAL="${INSTALLER_URL_BASE%/}/$ZIP_NAME"
fi

if [ -n "$ZIP_URL_FINAL" ]; then
    step "version.json 만들기"
    MV_ARGS=("$ROOT/tools/make_version_json.py" --version "$VERSION" "--mac-$ARCH" "$ZIP" "--mac-$ARCH-url" "$ZIP_URL_FINAL" --out dist/version.json)
    if [ -f dist/version.json ]; then
        if "$PY" -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1], encoding="utf-8")).get("version") == sys.argv[2] else 1)' dist/version.json "$VERSION" 2>/dev/null; then
            MV_ARGS+=(--merge dist/version.json)
            info "같은 버전의 dist/version.json 에 $ARCH 항목을 합칩니다."
        else
            warn "dist/version.json 이 다른 버전이어서 새로 만듭니다."
        fi
    fi
    while IFS= read -r line; do
        if [ -n "$line" ]; then MV_ARGS+=(--notes "$line"); fi
    done <<NOTES_EOF
${NOTES:-}
NOTES_EOF
    if [ -n "${UPDATE_PRIVATE_KEY_FILE:-}" ]; then MV_ARGS+=(--private-key "$UPDATE_PRIVATE_KEY_FILE"); fi
    "$PY" "${MV_ARGS[@]}" || die "version.json 생성 실패"
else
    info "INSTALLER_URL_BASE 또는 ZIP_URL 이 없어 version.json 은 만들지 않았습니다."
    info "  예: INSTALLER_URL_BASE=https://github.com/<계정>/<저장소>/releases/download/v$VERSION bash packaging/build-mac.sh"
fi

step "끝"
info "  앱 : $APP"
info "  zip: $ZIP"
info "  dmg: $DMG"
info "다음 단계: zip·dmg·.sha256 (과 dist/version.json)을 GitHub Releases(v$VERSION)에 올리고, version.json 을 업데이트 서버에 올리세요."
if [ "$SIGNED_WITH_DEVELOPER_ID" != "1" ]; then
    info "임시 서명본은 처음 열 때 앱을 우클릭 → 열기 하세요 (또는 xattr -dr com.apple.quarantine /Applications/RealEstateShorts.app)."
fi
