"""신속대응 등록 · 상세 창 골든의 장면 (tools/make_qrqc_golden.py 가 v6.1 에서 돌리고, tests/test_qrqc_golden.py 가 같은 조작을 이 프로그램에서 돌림).

조작:
  · ["new"] 새 등록 창 · ["edit", id] 기본 정보 수정 창 · ["issRoute", 이슈 id] 이슈 처리 방향 '신속대응' (채운 등록 창)
  · ["set", 칸, 값] 창의 칸 · ["partFill", 품번] 품번을 넣고 품명 · 차종 채움 · ["save"] 창의 저장 단추
  · ["open", id] 상세 창 (보이는 것을 적음, id 가 없으면 지금 창 그대로) · ["pick", 항목] 항목 열기 · ["cset", 칸, 값] 항목 칸 · ["csave"] 항목 저장
  · ["saveAll"] 상세 창의 저장 · ["log", {칸: 값}] 기록 남기기 · ["logEdit", 기록 id, 내용, 사유] 기록 수정
  · ["del", 답] 삭제 (물음에 답) · ["todef"] 불량 등록 창 · ["dset", 칸, 값] 불량 창 칸 · ["dsave"] 불량 창 저장
"""
TODAY = "2026-12-15"
NOW = "2026-12-15T09:00:00.000Z"
NOW_MIN = "2026-12-15T09:00"

FULL = [["set", "partNo", "QP-10299"], ["set", "part", " 리어 도어래치 "], ["set", "model", "NE1"], ["set", "line", "조립 3라인"],
        ["set", "recur", "재발"], ["set", "dept", "생산"], ["set", "issue", " 래치 걸림\n3개 "], ["set", "action", "봉쇄: 선별"],
        ["set", "fc", "2026-12-28"], ["set", "cc", "2026-12-30"]]

CASES = [
    {"name": "새 등록 — 기본값 · 모두 채움 · 저장 → 상세", "ops": [["new"], *FULL, ["save"], ["open", None]]},
    {"name": "새 등록 — 관련 이슈 · 실제 완료일자 (종결 기록) · 새 담당", "ops": [
        ["new"], ["set", "part", "커버"], ["set", "line", "도장 1"], ["set", "issue", "도장 박리"], ["set", "issueId", "qi1"],
        ["set", "ac", "2026-12-14"], ["set", "owner", "이순신"], ["save"], ["open", None]]},
    {"name": "새 등록 — 확인 (발견일자 · 품명 · 발견장소 · 문제내용 · 실제 완료일자)", "ops": [
        ["new"], ["set", "date", ""], ["save"], ["set", "date", "2026-12-16"], ["save"], ["set", "date", "2026-12-15"], ["save"],
        ["set", "part", "커버"], ["save"], ["set", "line", "L"], ["save"], ["set", "issue", "x"], ["set", "ac", "2026-12-16"], ["save"]]},
    {"name": "새 등록 — 품번으로 품명 · 차종 채움", "ops": [["new"], ["partFill", "QP-10299"], ["set", "line", "L2"], ["set", "issue", "x"], ["save"]]},
    {"name": "수정 — w1 실제 완료일자 넣기 (종결)", "ops": [["edit", "w1"], ["set", "ac", "2026-12-15"], ["save"], ["open", None]]},
    {"name": "수정 — w2 실제 완료일자 지움 (다시 열기)", "ops": [["edit", "w2"], ["set", "ac", ""], ["save"]]},
    {"name": "수정 — w1 이슈 없앰 · 일시", "ops": [["edit", "w1"], ["set", "issueId", ""], ["set", "recur", "일시"], ["save"]]},
    {"name": "상세 — w1 · w4 (계획일 초과) · w3 · w2 (종결)", "ops": [["open", "w1"], ["open", "w4"], ["open", "w3"], ["open", "w2"]]},
    {"name": "항목 — w1 원인분석 → G (완료일 · 확인자 채움) · 항목 저장", "ops": [
        ["open", "w1"], ["pick", "rca"], ["cset", "s", "G"], ["cset", "note", " 지그 마모 확인 "], ["csave"], ["open", None]]},
    {"name": "항목 — w1 봉쇄 상세내용만 고침 (상태 그대로)", "ops": [["open", "w1"], ["pick", "cont"], ["cset", "note", "재공 200EA 선별"], ["csave"]]},
    {"name": "항목 — w4 완료일자 내일 → 거부 · N/A 로 바꿔 창 저장", "ops": [
        ["open", "w4"], ["pick", "act"], ["open", None], ["cset", "s", "G"], ["cset", "done", "2026-12-16"], ["csave"], ["cset", "s", "NA"], ["cset", "done", ""],
        ["saveAll"]]},
    {"name": "기록 — w3 남기기 (지금 · 현장 조치)", "ops": [["open", "w3"], ["log", {"text": "선별 100EA", "party": "생산팀"}], ["open", None]]},
    {"name": "기록 — w1 수정 (사유 없이 → 거부, 사유 넣고 저장)", "ops": [
        ["open", "w1"], ["logEdit", "wl2", "선별 실시 (2차)", ""], ["logEdit", "wl2", "선별 실시 (2차)", "수량 정정"]]},
    {"name": "삭제 — w1 물음에서 취소", "ops": [["open", "w1"], ["del", False]]},
    {"name": "삭제 — w4", "ops": [["open", "w4"], ["del", True]]},
    {"name": "불량 등록 — w3 (이슈 없음)", "ops": [["open", "w3"], ["todef"], ["dset", "type", "치수"], ["dsave"]]},
    {"name": "불량 등록 — w1 (이슈 qi1 에도 연결)", "ops": [["open", "w1"], ["todef"], ["dset", "type", "치수"], ["dsave"]]},
    {"name": "이슈 처리 방향 신속대응 — qi1 (품번 있음)", "ops": [["issRoute", "qi1"], ["save"], ["open", None]]},
    {"name": "이슈 처리 방향 신속대응 — qi2 (품번 없음 · 장소 없음)", "ops": [["issRoute", "qi2"], ["save"], ["set", "part", "커버"], ["set", "line", "출하장"], ["save"]]},
]
