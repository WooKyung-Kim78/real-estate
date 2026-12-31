"""키 없이 화면 흐름을 확인하기 위한 로컬 모의 OpenAI 서버 (개발 전용, 실제 OpenAI 가 아님).

사용: python -m realestate.cli.mock_openai 로 서버를 켠 뒤 앱을
OPENAI_RESPONSES_URL_LOCAL_TEST=http://127.0.0.1:8799/v1/responses 로 시작한다.
이 서버로 확인한 결과는 ‘실호출 성공’이 아니다.
  MOCK_PORT=8799
  MOCK_MODE=ok(기본) | auth | rate | model | badjson | slow
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

LABELS = ["거실", "주방", "침실", "욕실", "현관", "발코니"]

INTAKE_EXAMPLE: dict[str, Any] = {
    "propertyType": "UNKNOWN",
    "sido": "서울특별시",
    "sigungu": "용산구",
    "legalDong": "동빙고동",
    "jibun": "1-70",
    "complexName": "엠베시애비뉴빌",
    "buildingDong": None,
    "addressInferred": True,
    "area": {"text": "전용 68평", "value": 68, "unit": "평", "isExclusive": True},
    "rooms": 4,
    "bathrooms": 3,
    "parkingSpaces": 2,
    "offers": [
        {
            "kind": "OTHER",
            "text": "( 렌트가능)3천3백/1200년 2년선납",
            "priceManwon": None,
            "depositManwon": 3300,
            "monthlyRentManwon": 1200,
        },
        {"kind": "MONTHLY_RENT", "text": "(월세: 보증금2억/1200)", "priceManwon": None, "depositManwon": 20000, "monthlyRentManwon": 1200},
    ],
    "maintenanceFee": {"text": "관리비 50만원", "monthlyKrw": 500000},
    "moveIn": {"text": "즉시입주", "kind": "IMMEDIATE", "date": None},
    "photoFacts": [],
    "notes": [],
}


class MockOpenAiServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, mode: str = "ok", host: str = "127.0.0.1", quiet: bool = False):
        super().__init__((host, port), _Handler)
        self.mode = mode
        self.quiet = quiet
        self.counter = 0
        self._lock = threading.Lock()

    def next_number(self) -> int:
        with self._lock:
            self.counter += 1
            return self.counter


class _Handler(BaseHTTPRequestHandler):
    server: MockOpenAiServer

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send(self, status: int, payload: Any) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        try:
            body = json.loads(raw or "{}")
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        dumped = json.dumps(body, ensure_ascii=False)
        has_image = bool(re.search(r"input_image|image_url", dumped))
        if not self.server.quiet:
            print(
                f"[mock-openai] model={body.get('model')} store={body.get('store')} image={has_image} tools={'tools' in body}", flush=True
            )
        mode = self.server.mode
        if mode == "auth":
            return self._send(401, {"error": {"code": "invalid_api_key", "message": "bad key"}})
        if mode == "rate":
            return self._send(429, {"error": {"code": "rate_limit_exceeded", "message": "slow down"}})
        if mode == "model":
            return self._send(404, {"error": {"code": "model_not_found", "message": "no such model"}})
        is_chat = "/chat/completions" in self.path

        def reply(text: str) -> None:
            if is_chat:
                self._send(200, {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": text}}]})
            else:
                self._send(
                    200, {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}
                )

        if mode == "badjson":
            return reply("JSON 이 아닌 응답")
        # 매물 메모 정리 요청(텍스트 전용)에는 고정된 예시 결과를 돌려준다 (실제 모델이 읽은 결과가 아님)
        text_cfg = body.get("text")
        text_format = text_cfg.get("format") if isinstance(text_cfg, dict) else None
        if (isinstance(text_format, dict) and text_format.get("name") == "listing_intake") or "listing_intake" in dumped:
            return reply(json.dumps(INTAKE_EXAMPLE, ensure_ascii=False))

        if mode == "slow":
            time.sleep(1.5)
        i = self.server.next_number()
        reply(
            json.dumps(
                {
                    "caption": f"모의 자막 {i}번 사진",
                    "description": "로컬 모의 서버가 만든 설명입니다.",
                    "needsReview": i % 3 == 0,
                    "reviewReason": "모의 검토 사유" if i % 3 == 0 else None,
                    "spaceLabel": LABELS[i % len(LABELS)],
                    "noteFactsUsed": [],
                },
                ensure_ascii=False,
            )
        )


def main() -> None:
    port = int(os.environ.get("MOCK_PORT", "8799"))
    mode = os.environ.get("MOCK_MODE", "ok")
    server = MockOpenAiServer(port, mode)
    print(f"mock OpenAI ({mode}): http://127.0.0.1:{port}/v1/responses", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
