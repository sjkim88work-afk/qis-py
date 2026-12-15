"""불량 등록 · 수정 창 골든의 장면 — v6.1 화면과 이 프로그램에 같은 입력을 넣는다.

각 장면: id (None = 새 불량), set (칸 이름, 값 — 차례대로 입력 · 자동 채움 포함),
sev (심각도 칸: impact · scope 는 직접 고른 것으로 표시), closed (수동 종결 체크).
tools/make_form_golden.py 가 v6.1 에서 돌린 결과를 tests/golden/form_v61.json 에 둔다.
"""
TODAY = "2026-12-15"
NOW = "2026-12-15T09:00:00.000Z"

CASES = [
    {"name": "새 불량 — 공정 · 품번 자동 채움 · 새 담당자", "id": None,
     "set": [["date", "2026-12-01"], ["source", "공정"], ["partNo", "QP-10299"], ["type", "치수"], ["qty", "5"],
             ["inspQty", "100"], ["desc", "  치수 OUT  "], ["disposition", "선별"], ["owner", "김철수"]]},
    {"name": "새 불량 — 수입검사 · 수동 A · 특별특성 · 영향도 직접", "id": None,
     "set": [["date", "2026-12-10"], ["partNo", "QP-99"], ["partName", "새 부품"], ["supplierId", "s1"], ["type", "이물"],
             ["qty", "2"], ["inspQty", "50"]],
     "sev": {"impact": 4, "special": True, "override": "A", "reason": " 고객 요청 "}},
    {"name": "새 불량 — 고객 · 귀책 사내 (사내 대책 자동)", "id": None,
     "set": [["date", "2026-12-05"], ["source", "고객(클레임)"], ["resp", "사내"], ["type", "기능불량"], ["qty", "1"]]},
    {"name": "새 불량 — 귀책 공동 · 완성품 · 납품일자", "id": None,
     "set": [["date", "2026-11-30"], ["source", "출하검사"], ["fgNo", "QF-1"], ["fgName", "DOOR MODULE"], ["fgQty", "3"],
             ["partNo", "QP-20305"], ["supplierId", "s1"], ["delivDate", "2026-11-28"], ["resp", "공동"], ["qty", "7"],
             ["spec", "Ø12 ±0.05"], ["actual", "Ø12.2"], ["containment", "격리"]]},
    {"name": "수정 — d1 수량 · 범위 직접", "id": "d1", "set": [["qty", "20"], ["desc", "스크래치 다수"]], "sev": {"scope": 3}},
    {"name": "수정 — d2 귀책 사내", "id": "d2", "set": [["resp", "사내"], ["doneDate", ""]]},
    {"name": "수정 — d5 수동 종결", "id": "d5", "set": [["disposition", "폐기"], ["closedReason", " 중복 등록 "]], "closed": True},
    {"name": "수정 — d3 (NCR 있음) 내용", "id": "d3", "set": [["desc", "NCR 건 내용 보완"]]},
    {"name": "수정 — d4 (비용 · 구상 있음) 처리 완료일", "id": "d4", "set": [["doneDate", "2026-10-25"]]},
    {"name": "수정 — d1 처리 완료일 (등급 고정)", "id": "d1", "set": [["doneDate", "2026-11-01"]]},
    {"name": "수정 — d1 바꾼 것 없음", "id": "d1", "set": []},
    {"name": "수정 — d4 (NCR) 유형 · 수량 → 등급 다시 고정", "id": "d4", "set": [["type", "외관(스크래치)"], ["qty", "60"]]},
    {"name": "수정 — d10 사내 대책 이어 받음", "id": "d10", "set": [["desc", "라인 확인"]]},
    {"name": "수정 — d6 분담 비율 150 → 100", "id": "d6", "set": [["desc", "분담 확인"]]},
    {"name": "수정 — d12 분담 '40'", "id": "d12", "set": [["desc", "분담 글자"]]},
    {"name": "수정 — d9 예전 완료 (처리 완료일 채움)", "id": "d9", "set": [["desc", "예전 기록"]]},
    {"name": "수정 — d11 RCA 있음 (사내 대책 안 만듦)", "id": "d11", "set": [["desc", "RCA 진행"]]},
    {"name": "수정 — d7 (FAR · NCR) 내용", "id": "d7", "set": [["desc", "FAR 회신 반영"]]},
    {"name": "새 불량 — 입고 연결 (LOT · 입고수량)", "id": None, "set": [["date", "2026-12-02"], ["partNo", "QP-10299"], ["qty", "4"]],
     "rcv": "r1"},
    {"name": "수정 — d11 (RCA 연결) 수량 · 처분 → RCA DefectQty · Disposition", "id": "d11",
     "set": [["qty", "75"], ["disposition", "재작업"]]},
    {"name": "수정 — d1 봉쇄 표 고침 (쉼표 · EA · 빈 줄)", "id": "d1", "set": [],
     "contain": [{"loc": "당사 재고", "target": "1,200", "sorted": "300EA", "ng": "5", "act": "선별", "done": ""},
                 {"loc": "생산 라인"}, {"loc": "협력사 재고", "target": "50", "sorted": "", "ng": "", "act": "", "done": "2026-12-10"}]},
    {"name": "새 불량 — 봉쇄 표 기본 줄에 입력", "id": None, "set": [["date", "2026-12-03"], ["qty", "2"]],
     "contain": [{"loc": "당사 재고", "target": "10", "sorted": "10", "ng": "1", "act": "선별 중", "done": ""},
                 {"loc": "생산 라인"}, {"loc": "협력사 재고"}]},
    {"name": "확인 — 발생일 비움", "id": None, "set": [["date", ""]]},
    {"name": "확인 — 미래 발생일", "id": None, "set": [["date", "2026-12-20"]]},
    {"name": "확인 — 불량 수량이 입고 수량보다 큼", "id": None, "set": [["qty", "1200"], ["inspQty", "100"]]},
    {"name": "확인 — 생산수량 문구", "id": None, "set": [["source", "공정"], ["qty", "30"], ["inspQty", "10"]]},
    {"name": "확인 — 수동 조정 사유 없음", "id": "d1", "set": [], "sev": {"override": "C", "reason": "  "}},
    {"name": "확인 — 수동 종결 사유 없음", "id": "d2", "set": [], "closed": True},
]

# 삭제 장면: id · ncr (연결된 NCR 도 지움) · cases (연결된 RCA 마다 지움 여부)
DELETES = [
    {"name": "삭제 — d1 (연결 없음)", "id": "d1"},
    {"name": "삭제 — d3 · NCR 연결만 해제", "id": "d3", "ncr": False},
    {"name": "삭제 — d3 · NCR 도 삭제", "id": "d3", "ncr": True},
    {"name": "삭제 — d4 · 비용 · 구상 있음 · NCR 도 삭제", "id": "d4", "ncr": True},
    {"name": "삭제 — d6 · FAR 원본 → d7 로 옮김", "id": "d6", "ncr": False},
    {"name": "삭제 — d8 · FAR 원본 없음 → NCR far 비움", "id": "d8", "ncr": False},
    {"name": "삭제 — d11 · RCA 연결만 해제", "id": "d11", "cases": False},
    {"name": "삭제 — d11 · RCA 도 삭제", "id": "d11", "cases": True},
]
