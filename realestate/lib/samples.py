"""가상 데이터 생성기. 실제 매물·실존 중개사무소와 무관하며 테스트·샘플 파일 생성에만 쓴다."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .approval import create_approval
from .schema import ComparisonRow, Photo, Project

SAMPLE_QUERY_DATE = "2026-12-29"
SAMPLE_LABELS = ("거실", "주방", "침실", "욕실", "현관", "발코니", "침실", "드레스룸", "거실", "기타 실내")


def sample_photos(n: int = 8) -> list[Photo]:
    return [
        Photo.model_validate(
            {
                "photoId": f"p{i + 1}",
                "src": f"sample-media/room-{(i % 6) + 1}.png",
                "spaceLabel": SAMPLE_LABELS[i % len(SAMPLE_LABELS)],
                "order": i + 1,
                "useInVideo": True,
                "isActualPhotoOfListing": True,
                "generativeEdited": False,
                "rights": {"status": "CONFIRMED", "basis": "자체 생성 테스트 이미지"},
                "privacy": {
                    "status": "CLEARED",
                    "checked": {"faces": True, "mail": True, "vehiclePlate": True, "doorLock": True},
                    "reviewedBy": "테스트",
                },
                "caption": "",
            }
        )
        for i in range(n)
    ]


def reported_row(i: int, **over: Any) -> ComparisonRow:
    return ComparisonRow.model_validate(
        {
            "rowId": f"rt-{i}",
            "kind": "REPORTED_TRANSACTION",
            "dealType": "SALE",
            "complex": {"name": "가상한빛아파트", "sido": "서울특별시", "sigungu": "마포구", "legalDong": "상암동", "jibun": "123-4"},
            "exclusiveAreaM2": 84.97,
            "floor": 5 + i,
            "priceManwon": 118000 + i * 1500,
            "source": {"name": "국토교통부 실거래가 공개시스템 CSV", "kind": "MOLIT_CSV", "fileName": "sample.csv"},
            "verifiedAt": SAMPLE_QUERY_DATE,
            "contractDate": f"2026-11-{5 + i:02d}",
            "cancelled": "NO",
            "usage": {"appViewAllowed": True, "videoReuseAllowed": True, "basis": "공공 공개자료"},
            "rawHash": f"raw{i}",
            "importBatchId": "b1",
            "sourceRowNumber": 20 + i,
            **over,
        }
    )


def asking_row(i: int, **over: Any) -> ComparisonRow:
    return ComparisonRow.model_validate(
        {
            "rowId": f"ask-{i}",
            "kind": "ASKING",
            "dealType": "SALE",
            "complex": {"name": "가상한빛아파트", "sido": "서울특별시", "sigungu": "마포구", "legalDong": "상암동", "jibun": "123-4"},
            "exclusiveAreaM2": 84.97,
            "floor": 3 + i * 2,
            "priceManwon": 124000 + i * 1000,
            "source": {"name": "제휴사 가상데이터", "kind": "PARTNER_CSV"},
            "verifiedAt": "2026-12-28",
            "cancelled": "UNKNOWN",
            "usage": {"appViewAllowed": True, "videoReuseAllowed": True, "basis": "제휴 계약서 가상 근거"},
            "rawHash": f"ask-raw{i}",
            "importBatchId": "b2",
            **over,
        }
    )


def sample_project(photos: int = 8, reported_count: int = 5, is_test_data: bool = False, approved: bool = True) -> Project:
    """is_test_data=False, 모든 검증을 통과하는 승인된 기본 프로젝트(테스트용). 샘플 JSON 은 is_test_data=True 로 만든다."""
    project = Project.model_validate(
        {
            "schemaVersion": 1,
            "listing": {
                "listingId": "sample-sale-001",
                "isTestData": is_test_data,
                "propertyType": "APARTMENT",
                "dealType": "SALE",
                "engagement": "BROKER_COMMISSION",
                "brokerageRequest": {"confirmed": True, "requestedAt": "2026-12-20", "evidenceNote": "가상 중개의뢰 확인"},
                "status": "AVAILABLE",
                "statusCheckedAt": SAMPLE_QUERY_DATE,
                "location": {
                    "sido": "서울특별시",
                    "sigungu": "마포구",
                    "legalDong": "상암동",
                    "jibun": "123-4",
                    "complexName": "가상한빛아파트",
                    "buildingDong": "101동",
                },
                "exclusiveAreaM2": 84.97,
                "salePriceManwon": 125000,
                "floor": {"currentFloor": 12, "totalFloors": 25},
                "moveIn": {"type": "DATE", "date": "2027-02-15"},
                "rooms": 3,
                "bathrooms": 2,
                "useApprovalDate": "2009-06-12",
                "parking": {"status": "AVAILABLE", "spaces": 1},
                "maintenanceFee": {
                    "status": "CONFIRMED",
                    "monthlyKrw": 150000,
                    "isFixed": True,
                    "items": [
                        {"name": "일반관리비", "amountKrw": 60000},
                        {"name": "전기", "amountKrw": 20000},
                        {"name": "수도", "amountKrw": 10000},
                        {"name": "난방", "amountKrw": 40000},
                        {"name": "기타관리비", "amountKrw": 20000},
                    ],
                },
                "direction": {"value": "남", "basis": "거실 기준"},
                "buildingRegistry": {"violationBuilding": "NO", "unregistered": "NO"},
                "highlights": [],
            },
            "office": {
                "name": "가상 한빛공인중개사사무소",
                "address": "서울특별시 마포구 가상로 1, 101호",
                "phone": "02-000-0000",
                "phoneReported": True,
                "registrationNumber": "11000-2026-00001",
                "brokerName": "김가상",
            },
            "photos": [p.model_dump(mode="json") for p in sample_photos(photos)],
            "comparison": {
                "queryDate": SAMPLE_QUERY_DATE,
                "reportedRows": [reported_row(i).model_dump(mode="json") for i in range(reported_count)],
                "askingRows": [],
                "cardSelection": {"reported": True, "asking": False, "nearby": False},
            },
        }
    )
    if not approved:
        return project
    approval = create_approval(project, project.office.brokerName, "가상 승인", datetime(2026, 12, 29, 9, 0, tzinfo=UTC))
    return project.model_copy(update={"approval": approval})
