"""통보서 · 8D 보고서 출력 장면 — tools/make_print_golden.py (v6.1 화면의 printNotice · print8D) 와 tests/test_print_golden.py 가 함께 씀.

op: ["notice", NCR id] · ["8d", NCR id]. settings: 출력 전에 설정에 넣을 값 (회사 로고 · 서명 · 연락처).
시험 데이터 = ncrform 골든과 같은 것 + fixtures/print_extra.json (출력용 NCR · 불량 · 첨부 파일).
"""
TODAY = "2026-12-15"
NOW = "2026-12-15T09:00:00.000Z"
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
SET = {"company": "한빛 품질 & <Q>", "dept": "품질보증팀", "logo": PNG, "approver": "김승인", "signs": {"홍길동": PNG, "김승인": PNG},
       "issuerPhone": "02-123-4567", "issuerEmail": "qa@hanbit.test"}
CASES = [
    {"name": "통보서 — p10 (사진 · 뺀 사진 · 품질 담당 · 재고 · 긴 사양 · 현장 감사)", "op": ["notice", "p10"]},
    {"name": "통보서 — p10 회사 로고 · 서명 · 연락처", "op": ["notice", "p10"], "settings": SET},
    {"name": "통보서 — p11 (양식 그대로인 서술 → 비움 · PPM 초과 · 간이 · 직접 담당)", "op": ["notice", "p11"]},
    {"name": "통보서 — p12 (단순 통보 · 공정 감사 · 직접 쓴 요구)", "op": ["notice", "p12"], "settings": {"company": "회사", "approver": "김승인"}},
    {"name": "통보서 — p13 (협력사 없음 · 사진 없음 · 재고 기본 줄)", "op": ["notice", "p13"]},
    {"name": "통보서 — e1", "op": ["notice", "e1"]},
    {"name": "통보서 — n2 (FAR · 연결 불량)", "op": ["notice", "n2"]},
    {"name": "통보서 — p14 (사진 12장 중 9장 · 뺀 사진 · 없는 첨부 · 순서)", "op": ["notice", "p14"]},
    {"name": "8D — p14 (사진 모두 · 순서)", "op": ["8d", "p14"]},
    {"name": "8D — p10 (봉쇄 · 검증 LOT · 평가 · 첨부 · 특채 · 감점 · 기록 · 사진)", "op": ["8d", "p10"]},
    {"name": "8D — p10 회사 로고", "op": ["8d", "p10"], "settings": SET},
    {"name": "8D — p11 (PPM 초과)", "op": ["8d", "p11"], "settings": {"company": "회사만"}},
    {"name": "8D — p12 (공정 감사 · 단순 통보)", "op": ["8d", "p12"]},
    {"name": "8D — p13 (기타 근거 · 빈 칸)", "op": ["8d", "p13"]},
    {"name": "8D — e4 (평가 두 회차)", "op": ["8d", "e4"]},
    {"name": "8D — n2 (연결 불량 · 기록)", "op": ["8d", "n2"]},
    {"name": "8D — e19 (검증 무효 · 재발 횟수)", "op": ["8d", "e19"]},
]
