"""귀책 조사(FAR) 창 골든의 장면 — v6.1 editInv · saveInv 와 이 프로그램에 같은 입력을 넣는다.

각 장면: id · stage (req · reply · judge) · set (칸 이름, 값 — v6 창의 name 그대로. inv_farItem 은 목록, inv_costNotice 는 참 · 거짓).
목록 골든: 보기(status) × 검색어(q) 마다의 줄 순서 · 칸 글, 맨 위 숫자.
"""
TODAY = "2026-12-15"
NOW = "2026-12-15T09:00:00.000Z"

CASES = [
    {"name": "요청 — d5 FAR 요청 (회신 기한 자동 · 항목 · 시료 · 비용 통보)", "id": "d5", "stage": "req",
     "set": [["inv_farReq", "2026-12-14"], ["inv_farPurpose", "귀책 판정"], ["inv_farItem", ["외관 관찰", "치수 측정"]],
             ["inv_sample", " 3EA 택배 "], ["inv_costNotice", True]]},
    {"name": "회신 — d13 FAR 회신 · 협력사 판정 · 검토", "id": "d13", "stage": "reply",
     "set": [["inv_farRecv", "2026-12-12"], ["inv_farVerdict", "귀책 불인정"], ["inv_farReview", "수용"],
             ["inv_farResult", "경도 정상, 사용 조건 문제"], ["inv_farNote", "추가 자료 요청"]]},
    {"name": "판정 — d14 협력사 (원인 품번 → 협력사 자동)", "id": "d14", "stage": "judge",
     "set": [["cause_partNo", "QP-10299"], ["inv_verdict", "협력사"], ["inv_basis", "FAR 인정"]]},
    {"name": "판정 — d14 사내", "id": "d14", "stage": "judge", "set": [["inv_verdict", "사내"], ["inv_rca", "조립 토크 과다"]]},
    {"name": "판정 — d14 공동 40%", "id": "d14", "stage": "judge", "set": [["inv_verdict", "공동"], ["inv_share", "40"]]},
    {"name": "판정 — d14 공동 150% → 100", "id": "d14", "stage": "judge", "set": [["inv_verdict", "공동"], ["inv_share", "150"]]},
    {"name": "확인 — d14 공동 비율 없음", "id": "d14", "stage": "judge", "set": [["inv_verdict", "공동"]]},
    {"name": "판정 — d13 원인 불명 · 판정일 직접", "id": "d13", "stage": "judge",
     "set": [["inv_verdictDate", "2026-12-11"], ["inv_verdict", "원인 불명"], ["inv_basis", "사내 부담"]]},
    {"name": "판정 취소 — d6 공동 → 비움 (귀책 미정으로)", "id": "d6", "stage": "judge", "set": [["inv_verdict", ""]]},
    {"name": "판정 취소 — d15 원인 불명 → 비움", "id": "d15", "stage": "judge", "set": [["inv_verdict", ""]]},
    {"name": "FAR 맞춤 chInv — d16 요청 목적 비움 (NCR far 에서 되돌림)", "id": "d16", "stage": "req",
     "set": [["inv_farPurpose", ""]]},
    {"name": "RCA FAR 발행일 — d17 요청", "id": "d17", "stage": "req", "set": [["inv_farReq", "2026-12-11"]]},
    {"name": "원인 협력사만 바꿈 — d18", "id": "d18", "stage": "judge", "set": [["cause_sup", "s2"]]},
    {"name": "요청 — d7 요청일 바꿈 → 회신 기한 다시 (영업일)", "id": "d7", "stage": "req", "set": [["inv_farReq", "2026-11-06"]]},
    {"name": "요청 — d7 (NCR 연결) 회신 기한 직접", "id": "d7", "stage": "req",
     "set": [["inv_farDue", "2026-11-30"], ["inv_farShipDate", "2026-11-06"], ["inv_farShipRef", "CJ-123"]]},
]

VIEWS = [(st, q) for st in ("open", "late", "done", "all") for q in ("", "qp", "공동", "협력사s2")]
