"""사내 대책 창 골든의 장면 — v6.1 editIca · saveIca · icaRework 와 이 프로그램에 같은 입력을 넣는다.

각 장면: id · set (칸 이름 = v6 창의 name, 값) · vlots (검증 LOT 줄 전체를 바꿈) · rework (재대책 단추).
ica_level 을 set 에 넣으면 '직접 고름'(touched)이 된다.
"""
TODAY = "2026-12-15"
NOW = "2026-12-15T09:00:00.000Z"
DONE4 = [[f"ica_doc_{k}_st", "완료"] for k in ("fmea", "cp", "ws", "insp")]

CASES = [
    {"name": "저장 — i1 글만 (수준 손대지 않음 → level 없음 · 기한 자동)", "id": "i1",
     "set": [["ica_d4", "  치수 편차\n지그 유격  "], ["ica_d5", "지그 보수"]]},
    {"name": "저장 — i1 수준 8D 직접 고름 · 기한 직접", "id": "i1", "set": [["ica_level", "8D"], ["ica_due", "2026-12-20"], ["ica_d1", "품질 · 생산"]]},
    {"name": "저장 — i1 기록만 (기한 자동 없음)", "id": "i1", "set": [["ica_level", "불필요(기록만)"]]},
    {"name": "확인 — i1 완료일인데 표준화 문서 판정 남음", "id": "i1", "set": [["ica_doneDate", "2026-12-10"], ["ica_doc_fmea_st", "완료"]]},
    {"name": "확인 — i1 해당 없음인데 사유 없음", "id": "i1",
     "set": [["ica_doneDate", "2026-12-10"], *DONE4, ["ica_doc_ws_st", "해당없음"], ["ica_docNA", "   "]]},
    {"name": "완료 — i1 문서 4개 · 개정번호 · 사유 (검증 기한 자동)", "id": "i1",
     "set": [["ica_doneDate", "2026-12-10"], *DONE4, ["ica_doc_ws_st", "해당없음"], ["ica_docNA", " 작업 변경 없음 "],
             ["ica_doc_fmea_rev", " Rev.07 "], ["ica_doc_fmea_date", "2026-12-09"]]},
    {"name": "완료 — i1 기록만이면 문서 확인 안 함", "id": "i1", "set": [["ica_level", "불필요(기록만)"], ["ica_doneDate", "2026-12-10"]]},
    {"name": "완료 — i3 (2026-11-22 전 불량) 문서 없이 완료 · 예전 체크 · 목록에 없는 검증 결과", "id": "i3",
     "set": [["ica_doneDate", "2026-10-20"], ["ica_verifyResult", ""]]},
    {"name": "저장 — i3 그대로 (줄바꿈 · 예전 체크 → 문서 표 · 판정일 기준 기한)", "id": "i3", "set": []},
    {"name": "저장 — i3 검증 결과 비움 (줄바꿈 · 예전 체크 → 문서 표 · 판정일 기준 기한)", "id": "i3", "set": [["ica_verifyResult", ""]]},
    {"name": "확인 — i1 검증 결과만 (완료일 없음)", "id": "i1", "set": [["ica_verifyResult", "유효"]]},
    {"name": "확인 — i1 검증일이 완료일보다 빠름", "id": "i1",
     "set": [["ica_doneDate", "2026-12-10"], *DONE4, ["ica_verifyDate", "2026-12-09"]]},
    {"name": "확인 — i1 유효인데 불합격 LOT", "id": "i1", "set": [["ica_doneDate", "2026-12-10"], *DONE4, ["ica_verifyResult", "유효"]],
     "vlots": [{"lot": "L1", "date": "2026-12-11", "insp": "100", "ng": "0"}, {"lot": "L2", "date": "", "insp": "1,000 EA", "ng": "3개"},
               {"lot": "", "date": "", "insp": "", "ng": ""}]},
    {"name": "검증 — i1 유효 (합격 LOT · 빈 줄 빼기 · 검증일 자동)", "id": "i1",
     "set": [["ica_doneDate", "2026-12-10"], *DONE4, ["ica_verifyResult", "유효"]],
     "vlots": [{"lot": "L1", "date": "2026-12-11", "insp": "100", "ng": "0"}, {"lot": "", "date": "", "insp": "", "ng": ""},
               {"lot": "", "date": "2026-12-12", "insp": "", "ng": ""}, {"lot": "", "date": "", "insp": "", "ng": "0"}]},
    {"name": "저장 — i4 이미 유효 (불합격 LOT 가 있어도 다시 묻지 않음)", "id": "i4", "set": [["ica_d5", "교육"]]},
    {"name": "저장 — i2 무효(재발) 그대로 (이력 · 검증 LOT 이어 받음 · 모르는 칸은 사라짐)", "id": "i2", "set": [["ica_d6", "효과 미흡"]]},
    {"name": "재대책 — i2 (검증 기록을 이력으로 · 완료일 비움 · 기한 다시)", "id": "i2", "set": [], "rework": True},
    {"name": "재대책 — i4 (무효가 아니면 아무것도 안 함)", "id": "i4", "set": [], "rework": True},
    {"name": "저장 — d10 (8D 진행 중 · 기한 있음)", "id": "d10", "set": [["ica_d5", "금형 수정"], ["ica_verifyDue", "2026-12-31"]]},
    {"name": "저장 — d12 공동 귀책의 사내 몫", "id": "d12", "set": [["ica_level", "간이 대책"], ["ica_d4", "검사 누락"]]},
]
