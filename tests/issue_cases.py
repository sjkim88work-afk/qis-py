"""이슈 등록 · 상세 창 장면 — tools/make_issueform_golden.py (v6.1 화면) 와 tests/test_issue_form_golden.py 가 함께 씀.

조작:
  ["new"] · ["edit", id] (등록 · 수정 창을 열고 칸 값을 적어 둠) · ["set", 칸, 값] · ["chk", 'special' · 'contain', 참거짓]
  · ["save", 단추 글, [물음 답]] (창 아래 단추)
  · ["open", id] (상세 창 — 보이는 것을 적어 둠) · ["route", 'close' · 'defect', [물음 답]] (처리 방향 단추)
  · ["reopen", 사유] · ["del", 답] · ["log", {text · kind · party}] (기록 남기기 — 바로 저장) · ["logEdit", 기록 id, 내용, 사유]
  · ["dset", 칸, 값] · ["dsave"] (처리 방향 '불량 등록' 으로 연 불량 창)
  · ["ncrClose", NCR id] (NCR 창 검증 화면에서 검증일 · 유효로 저장)
"""
TODAY = "2026-12-15"
NOW = "2026-12-15T09:00:00.000Z"
NOW_MIN = "2026-12-15T09:00"

FULL = [["set", "title", " 도어 소음 "], ["set", "desc", "주행 중 소음\n3대"], ["set", "partNo", "QP-10299"], ["set", "qty", "1200"],
        ["set", "loc", "조립 1라인"], ["set", "shareTo", " 생산팀장, 품질팀 "], ["chk", "contain", True], ["set", "containText", "재공 40EA 보류"]]

CASES = [
    {"name": "새 이슈 — 기본값 · 모두 채움 · 저장하고 기록 · 분류로", "ops": [["new"], *FULL, ["save", "저장하고 기록 · 분류로", []], ["open", None]]},
    {"name": "새 이슈 — 격리 했음 · 내용 없음 (격리 · 보류함)", "ops": [["new"], ["set", "title", "x"], ["chk", "contain", True], ["set", "urg", "보통"],
                                                       ["save", "저장 (분류는 나중에)", []]]},
    {"name": "새 이슈 — 긴급 · 격리 없음 → 물음에서 취소", "ops": [["new"], ["set", "title", "긴급 건"], ["set", "urg", "긴급"], ["save", "저장 (분류는 나중에)", [False]]]},
    {"name": "새 이슈 — 특별특성 · 격리 없음 → 그래도 저장 · 새 담당 · 야간", "ops": [
        ["new"], ["set", "title", "특별특성 건"], ["chk", "special", True], ["set", "owner", "박신규"], ["set", "iatB", "야간"], ["set", "qty", "0"],
        ["save", "저장 (분류는 나중에)", [True]]]},
    {"name": "새 이슈 — 날짜만 · 시간 모름 · 수입검사", "ops": [["new"], ["set", "title", "수입 건"], ["set", "iatD", "2026-12-01"], ["set", "iatB", "?"],
                                                   ["set", "source", "수입검사"], ["set", "qty", "2.5"], ["save", "저장 (분류는 나중에)", []]]},
    {"name": "새 이슈 — 제목 없음", "ops": [["new"], ["set", "title", "   "], ["save", "저장 (분류는 나중에)", []]]},
    {"name": "새 이슈 — 날짜 없음", "ops": [["new"], ["set", "title", "x"], ["set", "iatD", ""], ["save", "저장 (분류는 나중에)", []]]},
    {"name": "새 이슈 — 날짜가 내일", "ops": [["new"], ["set", "title", "x"], ["set", "iatD", "2026-12-16"], ["save", "저장 (분류는 나중에)", []]]},
    {"name": "수정 — u1 (제목 · 보통 · 수량 비움 · 격리 했음)", "ops": [["edit", "u1"], ["set", "title", "도어 래치 스프링 미조립"], ["set", "urg", "보통"],
                                                         ["set", "qty", ""], ["chk", "contain", True], ["save", "저장", []], ["open", None]]},
    {"name": "수정 — u3 종결된 이슈 (시각 → 오전)", "ops": [["edit", "u3"], ["set", "iatB", "오전"], ["save", "저장", []]]},
    {"name": "상세 — u1 (긴급 · 격리 기록 없음 · 후속 건 없음)", "ops": [["open", "u1"]]},
    {"name": "상세 — u2 종결 대기 → 종결", "ops": [["open", "u2"], ["route", "close", [" 후속 건 모두 끝 "]], ["open", "u2"]]},
    {"name": "상세 — u1 종결 (후속 건 없음 · 사유 물음)", "ops": [["open", "u1"], ["route", "close", ["한도견본 이내"]], ["open", "u1"]]},
    {"name": "상세 — u4 종결 (진행 중인 후속 건 · 취소)", "ops": [["open", "u4"], ["route", "close", [None]]]},
    {"name": "상세 — u3 종결된 이슈 → 다시 열기", "ops": [["open", "u3"], ["reopen", "동일 현상 재발"], ["open", "u3"]]},
    {"name": "상세 — u4 (불량 · RCA · 신속대응 · 기록) → 삭제", "ops": [["open", "u4"], ["del", True]]},
    {"name": "상세 — u4 삭제 물음에서 취소", "ops": [["open", "u4"], ["del", False]]},
    {"name": "상세 — u6 예전 모양 기록 (at · who · edits)", "ops": [["open", "u6"]]},
    {"name": "기록 — u1 남기기 (지금 · 인터뷰)", "ops": [["open", "u1"], ["log", {"text": " 라인 확인 \n 재고 없음 ", "party": "생산팀"}], ["open", "u1"]]},
    {"name": "기록 — u1 남기기 (내용 없음)", "ops": [["open", "u1"], ["log", {"text": "  ", "party": "생산팀"}]]},
    {"name": "기록 — u4 수정 (사유 없이)", "ops": [["open", "u4"], ["logEdit", "d2", "작업자 인터뷰 — 체결 순서 바뀜 (2명)", ""], ["open", "u4"]]},
    {"name": "처리 방향 불량 — u1 (귀책 미정 → FAR 요청 안내)", "ops": [["open", "u1"], ["route", "defect", []], ["dset", "type", "누락/결품"], ["dsave"], ["open", "u1"]]},
    {"name": "처리 방향 불량 — u5 수입검사 (협력사)", "ops": [["open", "u5"], ["route", "defect", []], ["dset", "type", "치수"], ["dsave"]]},
    {"name": "NCR 종결 — un5 → 이슈 종결 안내", "ops": [["ncrClose", "un5"]]},
    {"name": "NCR 종결 — un6 검출 판정 안 한 불량 → 불량 열기 안내", "ops": [["ncrClose", "un6"]]},
    {"name": "NCR 종결 — un7 이슈에 진행 중인 후속 건 → 안내 없음", "ops": [["ncrClose", "un7"]]},
]
