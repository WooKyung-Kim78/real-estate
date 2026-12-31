"""개발용 가상 샘플 생성: 직접 그린 단색 도형 이미지(사용 권한 문제 없음), 가상 CSV, 샘플 프로젝트 JSON.

실제 매물·사진·사무소 정보가 아니다.
사용법: python -m realestate.cli.make_samples [--out <폴더>]
  --out 을 주면 <폴더>/sample-media/*.png, <폴더>/samples/* 에 만든다 (기본: public/sample-media, samples).
"""

from __future__ import annotations

import json
import struct
import sys
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..lib.compare.asking import ASKING_CSV_HEADERS, AskingCsvInput, parse_asking_csv
from ..lib.compare.molit import CsvProviderInput, merge_imported_rows, parse_molit_csv
from ..lib.jsutil import js_round
from ..lib.samples import SAMPLE_QUERY_DATE, sample_project
from ..lib.schema import Project
from ..paths import ROOT
from ._args import get_arg, use_utf8_streams

RGB = tuple[int, int, int]
Rect = Callable[[float, float, float, float, RGB], None]


def png_bytes(pixels: NDArray[np.uint8]) -> bytes:
    h, w, _ = pixels.shape
    # 모든 줄에 필터 0(없음)을 붙여 zlib 최고 압축으로 저장한다
    raw = np.concatenate([np.zeros((h, 1), dtype=np.uint8), pixels.reshape(h, w * 3)], axis=1).tobytes()

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


@dataclass
class Room:
    name: str
    w: int
    h: int
    wall: RGB
    floor: RGB
    items: Callable[[Rect, int, int], None]


def _rooms() -> list[Room]:
    def room1(r: Rect, w: int, h: int) -> None:
        r(w * 0.1, h * 0.12, w * 0.35, h * 0.35, (150, 200, 235))
        r(w * 0.2, h * 0.6, w * 0.5, h * 0.18, (110, 120, 135))
        r(w * 0.72, h * 0.55, w * 0.18, h * 0.25, (190, 150, 110))

    def room2(r: Rect, w: int, h: int) -> None:
        r(0, h * 0.3, w, h * 0.12, (130, 110, 90))
        r(w * 0.05, h * 0.42, w * 0.9, h * 0.1, (90, 90, 95))
        r(w * 0.6, h * 0.1, w * 0.3, h * 0.15, (225, 225, 225))

    def room3(r: Rect, w: int, h: int) -> None:
        r(w * 0.15, h * 0.5, w * 0.7, h * 0.22, (245, 245, 245))
        r(w * 0.15, h * 0.42, w * 0.7, h * 0.1, (120, 150, 190))
        r(w * 0.7, h * 0.1, w * 0.2, h * 0.25, (160, 205, 240))

    def room4(r: Rect, w: int, h: int) -> None:
        r(w * 0.1, h * 0.4, w * 0.25, h * 0.3, (250, 250, 250))
        r(w * 0.6, h * 0.15, w * 0.3, h * 0.35, (190, 210, 220))
        r(w * 0.45, h * 0.65, w * 0.12, h * 0.12, (235, 235, 235))

    def room5(r: Rect, w: int, h: int) -> None:
        r(w * 0.2, h * 0.1, w * 0.6, h * 0.55, (140, 100, 70))
        r(w * 0.05, h * 0.7, w * 0.3, h * 0.08, (90, 70, 55))

    def room6(r: Rect, w: int, h: int) -> None:
        r(0, h * 0.1, w, h * 0.45, (165, 210, 245))
        r(w * 0.1, h * 0.55, w * 0.8, h * 0.05, (120, 120, 120))
        r(w * 0.5, h * 0.65, w * 0.2, h * 0.2, (190, 150, 90))

    return [
        Room("room-1", 1200, 900, (233, 224, 205), (170, 130, 90), room1),
        Room("room-2", 1200, 900, (245, 245, 240), (200, 195, 185), room2),
        Room("room-3", 900, 1200, (215, 225, 235), (160, 120, 85), room3),
        Room("room-4", 1280, 720, (210, 230, 232), (150, 170, 175), room4),
        Room("room-5", 900, 1200, (235, 230, 222), (120, 105, 95), room5),
        Room("room-6", 1200, 900, (200, 225, 245), (130, 150, 120), room6),
    ]


def draw_room(rm: Room) -> NDArray[np.uint8]:
    pixels = np.zeros((rm.h, rm.w, 3), dtype=np.uint8)
    for y in range(rm.h):
        t = y / rm.h
        is_floor = t > 0.72
        base = rm.floor if is_floor else rm.wall
        shade = 1 - (t - 0.72) * 0.4 if is_floor else 1 - t * 0.12
        pixels[y, :] = [js_round(c * shade) for c in base]

    def rect(x: float, y: float, rw: float, rh: float, c: RGB) -> None:
        x0, y0, w0, h0 = js_round(x), js_round(y), js_round(rw), js_round(rh)
        pixels[max(0, y0) : min(rm.h, y0 + h0), max(0, x0) : min(rm.w, x0 + w0)] = c

    rm.items(rect, rm.w, rm.h)
    return pixels


# ---- 가상 국토교통부 형식 CSV (안내 행 + 헤더 + 정상/예외 행) ----
NOTE = '"[조건] 아파트(매매) 계약일자 2026-09-30 ~ 2026-12-29 (가상 개발용 데이터, 실제 거래 아님)"\n"※ 이 파일은 테스트용 가상 데이터입니다."\n'
SALE_HEADER = "NO,시군구,번지,본번,부번,단지명,전용면적(㎡),계약년월,계약일,거래금액(만원),동,층,매수자,매도자,건축년도,도로명,해제사유발생일,거래유형,중개사소재지,등기일자"
RENT_HEADER = "NO,시군구,번지,본번,부번,단지명,전월세구분,전용면적(㎡),계약년월,계약일,보증금(만원),월세금(만원),층,건축년도,도로명,계약기간,계약구분,갱신요구권사용,종전계약보증금,종전계약월세"


def _sale_row(no: int, region: str, bunji: str, name: str, area: str, ym: str, day: str, price: str, floor: str, cancel: str = "") -> str:
    main, _, sub = bunji.partition("-")
    return f'{no},{region},{bunji},{main},{sub},{name},{area},{ym},{day},"{price}",,{floor},,,2009,가상로 10,{cancel},중개거래,서울 마포구,'


def _rent_row(no: int, kind: str, dep: str, rent: str, ym: str, day: str) -> str:
    return f'{no},서울특별시 마포구 상암동,123-4,123,4,가상한빛아파트,{kind},84.97,{ym},{day},"{dep}",{rent},8,2009,가상로 10,202701~202901,신규,,,'


def _asking_line(id_: str, floor: int, price: int, video: str, ref: str = "") -> str:
    cells = [
        id_,
        "매매",
        "가상한빛아파트",
        "서울특별시",
        "마포구",
        "상암동",
        "123-4",
        "84.97",
        floor,
        price,
        "",
        "",
        "제휴사 가상데이터",
        "제휴",
        SAMPLE_QUERY_DATE,
        "Y",
        video,
        "제휴 계약서(가상)",
        ref,
    ]
    return ",".join(str(c) for c in cells)


def sample_csvs() -> dict[str, str]:
    region = "서울특별시 마포구 상암동"
    name = "가상한빛아파트"
    good = [
        _sale_row(1, region, "123-4", name, "84.97", "202612", "3", "118,500", "7"),
        _sale_row(2, region, "123-4", name, "84.97", "202612", "10", "121,000", "15"),
        _sale_row(3, region, "123-4", name, "84.50", "202611", "21", "119,800", "9"),
        _sale_row(4, region, "123-4", name, "84.97", "202611", "2", "122,500", "20"),
        _sale_row(5, region, "123-4", name, "84.97", "202610", "14", "117,000", "4"),
    ]
    noise = [
        _sale_row(6, region, "123-4", name, "84.97", "202612", "1", "110,000", "11", "20261215"),  # 취소
        _sale_row(7, region, "123-4", name, "59.90", "202612", "5", "85,000", "8"),  # 면적 범위 밖
        _sale_row(8, region, "123-4", name, "84.97", "202506", "5", "105,000", "8"),  # 90일 밖
        _sale_row(9, region, "200-1", "가상다온아파트", "84.97", "202612", "5", "126,000", "8"),  # 다른 단지
        _sale_row(10, "서울특별시 마포구 성산동", "55-1", name, "84.97", "202612", "6", "99,000", "8"),  # 이름만 같은 다른 동
        _sale_row(11, region, "123-4", name, "84.97", "202612", "7", "12억", "8"),  # 금액 형식 오류
        _sale_row(12, region, "123-4", name, "84.97", "202613", "7", "120,000", "8"),  # 잘못된 계약년월
    ]
    rents = [
        _rent_row(1, "월세", "5,000", "120", "202612", "4"),
        _rent_row(2, "월세", "5,000", "125", "202612", "12"),
        _rent_row(3, "월세", "3,000", "150", "202611", "9"),
        _rent_row(4, "전세", "60,000", "0", "202611", "20"),
        _rent_row(5, "전세", "62,000", "0", "202611", "25"),
        _rent_row(6, "전세", "58,500", "0", "202610", "30"),
    ]
    # 현재 매물 호가 CSV (자체/제휴 가상 데이터. 일부는 영상 재사용 불가)
    asking = [
        _asking_line("A-1", 3, 124000, "Y"),
        _asking_line("A-2", 9, 126500, "Y"),
        _asking_line("A-3", 17, 128000, "Y"),
        _asking_line("A-4", 12, 125000, "Y", "sample-sale-001"),
    ]
    return {
        "molit-apt-sale.csv": f"{NOTE}{SALE_HEADER}\n" + "\n".join([*good, *noise]) + "\n",
        "molit-apt-sale-few.csv": f"{NOTE}{SALE_HEADER}\n" + "\n".join([good[0], good[1], *noise[:4]]) + "\n",
        "molit-apt-rent.csv": f'"[조건] 아파트(전월세) (가상 개발용 데이터)"\n{RENT_HEADER}\n' + "\n".join(rents) + "\n",
        "asking.csv": ",".join(ASKING_CSV_HEADERS) + "\n" + "\n".join(asking) + "\n",
    }


def build_project(samples_dir: Path, csv_name: str, with_asking: bool, photos: int) -> Project:
    base = sample_project(photos=photos, approved=False, is_test_data=True, reported_count=0)
    csv = parse_molit_csv(CsvProviderInput(fileName=csv_name, bytes=(samples_dir / csv_name).read_bytes(), verifiedAt=SAMPLE_QUERY_DATE))
    merged = merge_imported_rows([], csv).rows
    asking_rows = base.comparison.askingRows
    if with_asking:
        asking_rows = parse_asking_csv(AskingCsvInput(fileName="asking.csv", bytes=(samples_dir / "asking.csv").read_bytes())).rows
    data = base.model_dump(mode="json")
    data["comparison"] = {
        **data["comparison"],
        "reportedRows": [r.model_dump(mode="json") for r in merged],
        "askingRows": [r.model_dump(mode="json") for r in asking_rows],
        "cardSelection": {"reported": True, "asking": False, "nearby": False},
    }
    return Project.model_validate(data)


def _dump(p: Project, listing_id: str | None = None) -> str:
    data: dict[str, Any] = p.to_json_dict()
    if listing_id:
        data["listing"]["listingId"] = listing_id
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    use_utf8_streams()
    args = list(sys.argv[1:] if argv is None else argv)
    out = get_arg(args, "out")
    media_dir = Path(out) / "sample-media" if out else ROOT / "public" / "sample-media"
    samples_dir = Path(out) / "samples" if out else ROOT / "samples"
    media_dir.mkdir(parents=True, exist_ok=True)
    samples_dir.mkdir(parents=True, exist_ok=True)

    for rm in _rooms():
        (media_dir / f"{rm.name}.png").write_bytes(png_bytes(draw_room(rm)))
    for file_name, text in sample_csvs().items():
        (samples_dir / file_name).write_text(text, encoding="utf-8", newline="\n")

    (samples_dir / "project-with-compare.json").write_text(
        _dump(build_project(samples_dir, "molit-apt-sale.csv", True, 8)), encoding="utf-8", newline="\n"
    )
    few = build_project(samples_dir, "molit-apt-sale-few.csv", False, 6)
    (samples_dir / "project-insufficient-compare.json").write_text(_dump(few, "sample-sale-002"), encoding="utf-8", newline="\n")
    print("샘플 생성 완료: public/sample-media/*.png, samples/*.csv, samples/project-*.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
