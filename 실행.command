#!/usr/bin/env bash
# 부동산 매물 쇼츠 제작기 - macOS 개발/휴대용 실행 (먼저 설치.command 로 설치해야 합니다)
#
# 처음 한 번 실행 권한을 주세요:   chmod +x 설치.command 실행.command
# Finder 에서 더블클릭해 열 때 "확인되지 않은 개발자" 경고가 뜨면: 파일을 우클릭 → 열기 → 열기.
# 터미널에서는:   bash 실행.command
set -u

cd "$(dirname "$0")" || exit 1

pause_and_exit() {
    code="$1"
    if [ -t 0 ]; then
        echo
        read -r -p "Enter 키를 누르면 창을 닫습니다..." _unused || true
    fi
    exit "$code"
}

if [ ! -x ".venv/bin/python" ] || ! .venv/bin/python -c "import realestate, nicegui, uvicorn" >/dev/null 2>&1; then
    echo "먼저 설치.command 를 실행하세요."
    pause_and_exit 1
fi

echo "프로그램을 시작합니다. 잠시 뒤 브라우저가 열립니다."
echo "이 창을 열어 둔 동안 프로그램이 실행됩니다. 끝내려면 Ctrl+C 를 누르거나 창을 닫으세요."
exec .venv/bin/python -m realestate "$@"
