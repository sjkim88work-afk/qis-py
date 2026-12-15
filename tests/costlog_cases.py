"""비용 · 구상 창과 진행 기록 창 골든의 장면 — v6.1 화면과 이 프로그램에 같은 조작을 한다.

비용 장면: id · ops (순서대로) → 마지막에 창의 '저장'.
  ["row", 줄, 칸(date|cat|qty|price|amt|basis|memo), 값] · ["add"] · ["base", qty|price, 값] · ["addBase", 항목] ·
  ["labor", 시간, 명] · ["del", 줄] · ["claim", 칸, 값] · ["addRecv"] · ["recv", 줄, date|amt, 값] · ["delRecv", 줄] ·
  ["reqCosts"] · ["reqBase"]
기록 장면: id · op 하나.
  add / edit: {date, band('' 시각 입력 · 오전 · 오후 · 야간 · '?' 시간 모름), time, kind, party, method, text, result, reason}
  (edit 는 넣은 칸만 바꿈) · void: reason · del · move: dir
"""
TODAY = "2026-12-15"
NOW = "2026-12-15T09:00:00.000Z"

COST = [
    {"name": "비용 — k1 수량×단가 추가 (부품 단가) · 청구액 = 비용 합계", "id": "k1",
     "ops": [["addBase", "선별"], ["claim", "reqDate", "2026-12-10"], ["reqCosts"]]},
    {"name": "비용 — k1 같은 내용 두 번 (둘째는 안 넣음) · 인건비", "id": "k1",
     "ops": [["addBase", "선별"], ["addBase", "선별"], ["labor", "2.5", "3"], ["labor", "", "1"]]},
    {"name": "비용 — k1 줄 추가 · 수량 × 단가 → 금액 · 근거 자동 · 근거 직접", "id": "k1",
     "ops": [["add"], ["row", 0, "qty", "3"], ["row", 0, "price", "1500.5"], ["row", 0, "cat", "폐기"], ["row", 0, "date", "2026-12-09"],
             ["add"], ["row", 1, "basis", " 직접 쓴 근거 "], ["row", 1, "qty", "2"], ["row", 1, "price", "100"], ["row", 1, "memo", "증빙 1"],
             ["add"], ["add"], ["row", 3, "amt", "500"]]},
    {"name": "비용 — k1 발생수량 · 단가 직접 (costBase 저장) · 수량×단가 청구", "id": "k1",
     "ops": [["base", "qty", "7"], ["base", "price", "999.5"], ["addBase", "폐기"], ["reqBase"]]},
    {"name": "비용 — k1 수량 0 · 단가 없음 안내", "id": "k1", "ops": [["base", "qty", "0"], ["addBase", "폐기"], ["base", "qty", ""], ["base", "price", "0"], ["addBase", "폐기"]]},
    {"name": "비용 — k2 공동 40% (USD 단가 · 예전 회수 → 회수 줄 · 청구액 × 40%)", "id": "k2",
     "ops": [["reqCosts"], ["addRecv"], ["recv", 1, "amt", "1500"], ["recv", 1, "date", ""], ["claim", "agreeAmt", "5000"], ["claim", "agreeDate", "2026-12-07"]]},
    {"name": "비용 — k2 줄 삭제 · 발생수량 비움 → costBase 없음 · 수량×단가 × 40%", "id": "k2",
     "ops": [["del", 0], ["base", "qty", ""], ["reqBase"], ["addBase", "재작업"]]},
    {"name": "비용 — k2 회수 줄 삭제 · 이의 · 포기", "id": "k2",
     "ops": [["delRecv", 0], ["claim", "dispute", True], ["claim", "disputeReason", "귀책 불인정"], ["claim", "waive", True], ["claim", "waiveReason", "소액"]]},
    {"name": "비용 — k2 그대로 저장 (숫자 정리)", "id": "k2", "ops": []},
    {"name": "비용 — k3 '비용 없음' 이던 불량에 비용 (noCost 풀림 · 부품 없음 · 고객 → 고객클레임)", "id": "k3",
     "ops": [["base", "price", "300"], ["addBase", "고객클레임"]]},
    {"name": "비용 — k3 그대로 (비용 없음 유지)", "id": "k3", "ops": []},
    {"name": "비용 — k6 청구를 비움 → claim 없음", "id": "k6", "ops": [["claim", "reqDate", ""], ["claim", "reqAmt", ""]]},
    {"name": "비용 — k1 자동 근거는 수량을 바꾸면 따라 바뀜 · 직접 고친 근거는 그대로", "id": "k1",
     "ops": [["add"], ["row", 0, "qty", "3"], ["row", 0, "price", "100"], ["row", 0, "qty", "5"],
             ["add"], ["row", 1, "qty", "2"], ["row", 1, "price", "50"], ["row", 1, "basis", "직접 고침"], ["row", 1, "qty", "4"]]},
    {"name": "비용 — k4 구상 칸 비움 (회수 합계가 남아 claim 유지) · 비용 줄 금액 0", "id": "k4",
     "ops": [["claim", "reqDate", ""], ["claim", "reqAmt", ""], ["claim", "agreeDate", ""], ["claim", "agreeAmt", ""], ["delRecv", 1], ["delRecv", 0],
             ["row", 0, "amt", "0"]]},
]

A = {"date": "2026-12-12", "band": "", "time": "14:30", "kind": "협력사 연락", "party": " 대성 박과장 ", "method": "전화",
     "text": "  시료 5개 전달\n회신 요청  ", "result": " 금요일 회신 약속 "}
LOGS = [
    {"name": "기록 — k4 추가 (시각)", "id": "k4", "op": "add", **A},
    {"name": "기록 — k4 추가 (오후 · 같은 날 기록 있음)", "id": "k4", "op": "add", **{**A, "date": "2026-12-05", "band": "오후", "time": ""}},
    {"name": "기록 — k4 추가 (시간 모름 · 날짜 비움 → 오늘)", "id": "k4", "op": "add", **{**A, "date": "", "band": "?", "time": "", "method": "", "party": ""}},
    {"name": "기록 — k5 첫 기록", "id": "k5", "op": "add", **{**A, "kind": "조사"}},
    {"name": "확인 — 내용 없음", "id": "k4", "op": "add", **{**A, "text": "   "}},
    {"name": "확인 — 내일 날짜", "id": "k4", "op": "add", **{**A, "date": "2026-12-16"}},
    {"name": "수정 — g1 내용 · 결과 (원문은 이력)", "id": "k4", "op": "edit", "i": 0, "text": "선별 실시 (300개)", "result": "불량 3개", "reason": " 수량 정정 "},
    {"name": "수정 — g4 두 번째 수정 (이력에 더함)", "id": "k4", "op": "edit", "i": 3, "kind": "조사", "reason": "구분 정정"},
    {"name": "확인 — 수정 사유 없음", "id": "k4", "op": "edit", "i": 0, "text": "바꿈", "reason": ""},
    {"name": "수정 — 바뀐 것 없음", "id": "k4", "op": "edit", "i": 1, "reason": "사유만"},
    {"name": "수정 — g7 날짜를 바꿈 (두 날의 손 순서 풀림)", "id": "k4", "op": "edit", "i": 6, "date": "2026-12-05", "reason": "날짜 정정"},
    {"name": "수정 — g2 오후 → 시각", "id": "k4", "op": "edit", "i": 1, "band": "", "time": "16:10", "reason": "시각 확인"},
    {"name": "확인 — 수정에서 내일 날짜", "id": "k4", "op": "edit", "i": 0, "date": "2026-12-16", "reason": "x"},
    {"name": "수정 — k6 예전 기록의 다음 행동 칸은 사라짐", "id": "k6", "op": "edit", "i": 0, "text": "예전 기록 정정", "reason": "정정"},
    {"name": "취소 — g3", "id": "k4", "op": "void", "i": 2, "reason": " 다른 건 기록 "},
    {"name": "확인 — 취소 사유 없음", "id": "k4", "op": "void", "i": 2, "reason": "  "},
    {"name": "삭제 — g5 (취소된 기록)", "id": "k4", "op": "del", "i": 4},
    {"name": "순서 — g3 아래로", "id": "k4", "op": "move", "i": 2, "dir": 1},
    {"name": "순서 — g1 위로", "id": "k4", "op": "move", "i": 0, "dir": -1},
    {"name": "순서 — g6 위로 (이미 맨 위)", "id": "k4", "op": "move", "i": 5, "dir": -1},
    {"name": "순서 — g7 위로 (손 순서 있음)", "id": "k4", "op": "move", "i": 6, "dir": -1},
]
