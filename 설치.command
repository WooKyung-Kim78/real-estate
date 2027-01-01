#!/usr/bin/env bash
# 부동산 매물 쇼츠 제작기 - macOS 개발/휴대용 설치 (.venv 만들기 + 패키지 설치 + .env 복사)
# 일반 사용자는 이 파일 대신 .dmg 로 설치하세요 (README 참고).
#
# 처음 한 번 실행 권한을 주세요:   chmod +x 설치.command 실행.command
# Finder 에서 더블클릭해 열 때 "확인되지 않은 개발자" 경고가 뜨면: 파일을 우클릭 → 열기 → 열기.
# 터미널에서는:   bash 설치.command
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

fail() {
    echo
    echo "설치하지 못했습니다. 위의 메시지를 확인하세요."
    pause_and_exit 1
}

is_python_ok() {
    "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1
}

find_python() {
    PY=""
    for name in python3.13 python3.12 python3.11 python3; do
        for dir in "" /opt/homebrew/bin/ /usr/local/bin/; do
            cand="${dir}${name}"
            if [ -z "$dir" ]; then
                cand="$(command -v "$name" 2>/dev/null || true)"
            fi
            if [ -n "$cand" ] && [ -x "$cand" ] && is_python_ok "$cand"; then
                PY="$cand"
                return 0
            fi
        done
    done
    for cand in /Library/Frameworks/Python.framework/Versions/*/bin/python3; do
        if [ -x "$cand" ] && is_python_ok "$cand"; then
            PY="$cand"
            return 0
        fi
    done
    return 1
}

if ! find_python; then
    echo "Python 3.11 이상을 찾을 수 없습니다."
    if command -v brew >/dev/null 2>&1; then
        if [ -t 0 ]; then
            read -r -p "Homebrew 로 Python 3.13 을 설치할까요? (brew install python@3.13) [y/N] " answer || answer=""
        else
            answer=""
        fi
        case "$answer" in
            y|Y|yes|YES)
                brew install python@3.13 || {
                    echo "Homebrew 로 Python 을 설치하지 못했습니다."
                    fail
                }
                hash -r
                find_python || {
                    echo "Python 은 설치했지만 찾을 수 없습니다. 이 창을 닫고 설치.command 를 다시 실행하세요."
                    fail
                }
                ;;
            *)
                echo "Python 3.13 을 https://www.python.org/downloads/ 에서 설치한 뒤 다시 실행하세요."
                fail
                ;;
        esac
    else
        echo "Homebrew 가 없습니다."
        echo "Python 3.13 을 https://www.python.org/downloads/ 에서 설치한 뒤 다시 실행하세요."
        fail
    fi
fi
echo "Python: $PY"

if [ -x ".venv/bin/python" ]; then
    echo "기존 .venv 를 그대로 사용합니다."
else
    echo "가상 환경 .venv 를 만듭니다..."
    "$PY" -m venv .venv || fail
fi

echo "패키지를 설치합니다. 몇 분 걸릴 수 있습니다..."
.venv/bin/python -m pip install --upgrade pip || fail
.venv/bin/python -m pip install -e . || fail

if [ -f ".env" ]; then
    echo "기존 .env 를 그대로 사용합니다."
else
    cp ".env.example" ".env" || fail
    echo ".env.example 을 복사해 .env 를 만들었습니다."
fi

echo
echo "설치가 끝났습니다. 실행.command 를 열어 프로그램을 시작하세요."
pause_and_exit 0
