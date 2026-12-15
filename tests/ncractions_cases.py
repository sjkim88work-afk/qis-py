"""NCR 빠른 처리 장면 — tools/make_ncractions_golden.py (v6.1 화면) 와 tests/test_ncr_actions_golden.py 가 함께 씀.

조작: ["notify", id] · ["reply", id] · ["nudge", id, {method · party · text 바꿀 값}] · ["rework", id] · ["delete", id] · ["rca", id]
"""
from ncrform_cases import NOW, TODAY  # noqa: F401

CASES = [
    {"name": "통보 완료 — e1 (요청 · 기한 · D3 다시)", "op": ["notify", "e1"]},
    {"name": "통보 완료 — e8 (요청일 = 발행일)", "op": ["notify", "e8"]},
    {"name": "통보 완료 — e15 단순 통보 (종결)", "op": ["notify", "e15"]},
    {"name": "통보 완료 — e9 회신 있음 (요청일 그대로)", "op": ["notify", "e9"]},
    {"name": "통보 완료 — e22 D3 기한을 손으로 바꾼 건 (그대로 둠)", "op": ["notify", "e22"]},
    {"name": "회신 접수 — n2", "op": ["reply", "n2"]},
    {"name": "회신 접수 — e16 보완요청 (재회신 · 평가 있음)", "op": ["reply", "e16"]},
    {"name": "회신 접수 — e17 보완요청 (재회신 · 평가 없음)", "op": ["reply", "e17"]},
    {"name": "회신 접수 — e4 검토 중 (아무것도 안 함)", "op": ["reply", "e4"]},
    {"name": "독촉 — n2 (담당 메일 없음 → 전화)", "op": ["nudge", "n2", {}]},
    {"name": "독촉 — e18 (품질 담당 · 2차 · 기한 경과)", "op": ["nudge", "e18", {"party": " 박품질 과장 ", "text": " 회신 요청 메일 "}]},
    {"name": "독촉 — e18 내용 비움 (확인)", "op": ["nudge", "e18", {"text": "  "}]},
    {"name": "독촉 — e23 예전 형식 협력사 (contact · email 칸, contacts 없음)", "op": ["nudge", "e23", {}]},
    {"name": "독촉 — e24 예전 형식 협력사 (전화만 → 이름 미입력)", "op": ["nudge", "e24", {}]},
    {"name": "회신 접수 — e23 (지금 평가하기)", "op": ["reply", "e23"]},
    {"name": "재대책 요청 — e19", "op": ["rework", "e19"]},
    {"name": "재대책 요청 — e1 (검증 무효 아님 → 안 함)", "op": ["rework", "e1"]},
    {"name": "삭제 — n2 (연결 불량 · RCA 연결 풀림)", "op": ["delete", "n2"]},
    {"name": "삭제 — e1", "op": ["delete", "e1"]},
    {"name": "RCA — e21 (연결 불량의 RCA 에 연결)", "op": ["rca", "e21"]},
    {"name": "RCA — e1 (연결 불량 없음)", "op": ["rca", "e1"]},
    {"name": "RCA — n3 (새 RCA → 물음에서 취소)", "op": ["rca", "n3"]},
]
