"""NCR 진행 기록 장면 — tools/make_ncrlog_golden.py (v6.1 화면) 와 tests/test_ncrlog_golden.py 가 함께 씀."""
from costlog_cases import A, NOW, TODAY  # noqa: F401

LOGS = [
    {"name": "NCR 기록 — nL 추가 (시각)", "id": "nL", "op": "add", **A},
    {"name": "NCR 기록 — nL 추가 (오후 · 같은 날 기록 있음)", "id": "nL", "op": "add", **{**A, "date": "2026-12-04", "band": "오후", "time": ""}},
    {"name": "NCR 기록 — n3 첫 기록 (날짜 비움 → 오늘)", "id": "n3", "op": "add", **{**A, "date": "", "band": "?", "time": "", "kind": "조사"}},
    {"name": "NCR 확인 — 내용 없음", "id": "nL", "op": "add", **{**A, "text": "  "}},
    {"name": "NCR 확인 — 내일 날짜", "id": "nL", "op": "add", **{**A, "date": "2026-12-16"}},
    {"name": "NCR 수정 — m1 내용 (원문은 이력)", "id": "nL", "op": "edit", "i": 0, "text": "통보 확인 전화 (박과장)", "reason": " 상대 추가 "},
    {"name": "NCR 수정 — m6 두 번째 수정", "id": "nL", "op": "edit", "i": 5, "result": "OK", "reason": "결과 추가"},
    {"name": "NCR 수정 — m4 독촉 기록의 날짜", "id": "nL", "op": "edit", "i": 3, "date": "2026-12-12", "reason": "날짜 정정"},
    {"name": "NCR 확인 — 수정 사유 없음", "id": "nL", "op": "edit", "i": 0, "text": "바꿈", "reason": ""},
    {"name": "NCR 취소 — m3", "id": "nL", "op": "void", "i": 2, "reason": " 다른 건 기록 "},
    {"name": "NCR 확인 — 취소 사유 없음", "id": "nL", "op": "void", "i": 2, "reason": ""},
    {"name": "NCR 삭제 — m5 (취소된 기록)", "id": "nL", "op": "del", "i": 4},
    {"name": "NCR 삭제 — m4 (독촉 기록)", "id": "nL", "op": "del", "i": 3},
    {"name": "NCR 순서 — m3 아래로", "id": "nL", "op": "move", "i": 2, "dir": 1},
    {"name": "NCR 순서 — m1 위로", "id": "nL", "op": "move", "i": 0, "dir": -1},
    {"name": "NCR 순서 — m3 위로 (이미 맨 위)", "id": "nL", "op": "move", "i": 2, "dir": -1},
    {"name": "NCR 순서 — nK 하나뿐", "id": "nK", "op": "move", "i": 0, "dir": 1},
]
VIEW_IDS = ["nL", "nK", "n3", "n1"]
