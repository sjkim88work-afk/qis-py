"""협력사 F/U (첫 화면) 의 '시작하기' — 처음 쓰는 사람이 채울 순서와 끝났는지. 모두 끝나면 카드를 보이지 않음."""
from __future__ import annotations

from .js import truthy
from .model import Db

# (열쇠, 할 일, 까닭, 단추, 관리자만)
STEPS = [
    ("company", "회사명과 담당자를 적습니다", "보고서와 NCR에 나옵니다", "설정 열기", True),
    ("sup", "협력사를 등록합니다", "NCR을 보낼 곳입니다", "협력사 등록", False),
    ("part", "부품을 등록합니다", "품번을 고르면 품명과 협력사가 채워집니다", "부품 등록", False),
    ("defect", "첫 불량을 등록합니다", "여기서부터 귀책 판정과 NCR로 이어집니다", "불량 등록", False),
]


def done(db: Db) -> dict[str, bool]:
    S = db.settings
    return {"company": bool(str(S.get("company") or "").strip()) and any(truthy(x) for x in S.get("owners") or []),
            "sup": bool(db.c["suppliers"]), "part": bool(db.c["parts"]), "defect": bool(db.defects)}
