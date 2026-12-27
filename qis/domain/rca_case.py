"""RCA 건 창 — v6.1 27a (항목 · 단계 · 게이트) · 27c czCaseHTML · czField · czCaseActions · 27d czSetField · czStageNext · czReopen
· 27e 의 되돌림 · 조치 고치기 / 추가 / 지우기 · 기본 항목 줄 · 봉쇄 표 (qis-desktop 6fe15b7).

보기: head() · body() 가 창의 머리 (번호 · 배지 · 단계 줄 · 공 · 게이트 · 탭) 와 탭 내용 (칸 · 안내 · 조치 표) 을 v6 화면과 같은 값으로 낸다.
하는 일: set_field · stage_next · stage_prev · reopen · act_set · add_act · ghost_add · del_act · ct_edit 는 고친 사본으로
v6 save() 가 저장 전에 하는 일 (lockSev · czSyncAll) 까지 한 뒤 저장할 묶음 (Done.changes) 을 낸다.
같은 결과인지는 tests/test_rca_case_golden.py (골든 rca_case_v61.json).
연결 불량 · NCR (연결 · 해제 · NCR 발행) · 귀책 판정 · 이력 탭 · 분석 도구는 다음 단계 (6단계-가2b · 가3).
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field as dfield

from . import Db
from . import contain as K
from . import rules as R
from .defect_form import _after_save, _changed, _Scratch, _work_copy, now_iso, uid
from .defect_list import cost_total, won
from .far import inv_far_src
from .js import add_days, diff_days, has, js_str, locale_num, num, or_, truthy

CZ_STAGES = ["접수", "격리", "처분", "원인분석", "대책", "효과검증", "표준화", "종결"]
CZ_PATH = {"TIER 3": CZ_STAGES, "TIER 2": CZ_STAGES, "TIER 1": ["접수", "격리", "처분", "원인분석", "대책", "종결"], "TIER 0": ["접수", "처분", "종결"]}
NEXT_HINT = {"격리": "격리 수량 확인 · 식별 표시", "처분": "처분 방식 결정", "원인분석": "발생·유출 원인 확정", "대책": "영구대책 수립 · 담당/기한 지정",
             "효과검증": "효과검증 데이터 수집", "표준화": "FMEA · 관리계획서 개정 확인", "종결": "종결 완료"}
STAGE_TAB = {"격리": "contain", "처분": "contain", "원인분석": "cause", "대책": "actions", "효과검증": "verify", "표준화": "close", "종결": "close"}
OPT = {
    "Origin": ["수입검사", "공정", "최종검사", "고객사", "필드", "협력사요청", "고객요청"],
    "RequestType": ["품질문제", "기술지원", "납기조정", "도면·사양변경", "샘플요청", "기타"],
    "Customer": ["", "HKMC", "GM", "유럽OEM", "기타"],
    "Status": ["진행중", "보류", "종결", "취소"],
    "Ball": ["나", "협력사", "고객", "타부서", "보류"],
    "Priority": ["긴급", "높음", "보통", "낮음"],
    "SevS": [["", "-"], ["5", "5 고객 라인 정지"], ["4", "4 고객 불량 유출"], ["3", "3 사내 라인 정지"], ["2", "2 사내 불량 발견"], ["1", "1 경미 · 외관"]],
    "ImpI": [["", "-"], ["5", "5 대량 (1000개↑)"], ["3", "3 중량 (100~1000개)"], ["1", "1 소량 (100개↓)"]],
    "Tier": ["", "TIER 3", "TIER 2", "TIER 1", "TIER 0"],
    "Response": ["", "현장조치", "간이 대책서", "8D", "RCA"],
    "ContainMethod": ["", "적색라벨", "격리구역", "시스템홀드", "기타"],
    "Disposition": ["미정", "선별", "재작업", "수리", "특채", "폐기", "반품"],
    "CustNotify": ["", "불필요", "필요", "완료"],
    "Score": ["", "0", "4", "7", "10"],
    "PokaYoke": ["", "미적용", "검토중", "적용완료"],
    "PokaYokeType": ["", "형상규제", "센서검출", "설비인터록", "자동정지", "경보", "기타"],
    "Yokoten": ["", "해당없음", "검토중", "완료"],
    "Recurred": ["", "없음", "있음"],
    "VerifyResult": ["미검증", "합격", "조건부", "불합격"],
    "Retention": ["3년", "5년", "10년", "부품수명+1년"],
    "ActCat": ["봉쇄", "재작업·재검사", "발생대책", "유출대책", "시스템대책", "효과검증", "문서개정", "수평전개", "교육", "불합격조치", "기타"],
    "ActStatus": ["대기", "진행", "완료", "취소"],
    "RcaScope": [["", "-"], ["없음", "없음 — 협력사 대책으로 충분"], ["발생", "발생 원인 (사내 귀책)"], ["유출", "유출 원인 (왜 못 걸렀나)"], ["발생+유출", "발생 + 유출"]],
}
RCA_LBL = {"없음": "없음 (협력사 대책으로 충분)", "발생": "발생 원인", "유출": "유출 원인", "발생+유출": "발생 + 유출"}
RCA_DAYS = {"TIER 3": "rcaT3", "TIER 2": "rcaT2", "TIER 1": "rcaT1", "TIER 0": "rcaT0"}
RCA_DAYS_DEF = {"TIER 3": 45, "TIER 2": 30, "TIER 1": 20, "TIER 0": 10}
TIER_CLS = {"TIER 3": "t3", "TIER 2": "t2", "TIER 1": "t1", "TIER 0": "t0"}
ST_CLS = {"진행중": "st-ing", "보류": "st-hold", "종결": "st-done", "취소": "st-cancel"}
SEV_CLS = {"A": "svA", "B": "svB", "C": "svC"}
ACT_INTRO = "봉쇄 · 대책 · 문서개정 · 수평전개 · 교육 등 담당자와 기한이 있는 모든 일을 한 줄씩 등록합니다."
ACT_EMPTY = "등록된 조치가 없습니다."
GHOST_PH = {"발생대책": "왜 만들어졌나 → 재발 방지 대책 (예: 금형 수정, 공정 조건 변경)", "유출대책": "왜 못 걸렀나 → 검출 대책 (예: 검사 항목 추가, 전수검사)",
            "효과검증": "대책 적용 후 효과 확인 (예: 3 LOT 연속 무결점 · 불량률 비교)"}
GHOST_CLS = {"발생대책": "t1", "유출대책": "t2", "효과검증": "t0"}
SD_HINT = "‘해당 없음’ 은 사유를 적습니다. ‘미정’ · ‘필요’ 가 남으면 종결할 수 없습니다."
CT_LINKED_HINT = "RCA 의 표가 비어 있으면 연결된 표의 숫자를 판정과 보고서에 씁니다"
ESC_LABEL = "유출 대책 빠른 등록"
ESC_HINT = "RCA 조치에 유출대책 · 문서개정 2건을 추가합니다"


def _s(v) -> str:
    """String(v ?? '') — esc 에 넣은 값."""
    return "" if v is None else js_str(v)


# ---- 판정 (27a) ----
def tier_auto(c: dict) -> str:
    if not has(c.get("SevS")) or not has(c.get("ImpI")):
        return ""
    s = num(c["SevS"]) * num(c["ImpI"])
    return "TIER 3" if s >= 20 else "TIER 2" if s >= 10 else "TIER 1" if s >= 5 else "TIER 0"


def full8d(c: dict) -> bool:
    return c.get("Response") == "8D" and c.get("Tier") in ("TIER 0", "TIER 1")


def path(c: dict) -> list[str]:
    if full8d(c):
        return CZ_STAGES
    if c.get("Tier") == "TIER 0" and truthy(c.get("RcaScope")) and c.get("RcaScope") != "없음":
        return CZ_PATH["TIER 1"]
    return CZ_PATH.get(c.get("Tier"), CZ_STAGES) if isinstance(c.get("Tier"), str) else CZ_STAGES


def _ix(s) -> int:
    return CZ_STAGES.index(s) if s in CZ_STAGES else -1


def next_stage(c: dict) -> str | None:
    ci = _ix(c.get("Stage"))
    return next((s for s in path(c) if _ix(s) > ci), None)


def prev_stage(c: dict) -> str | None:
    ci = _ix(c.get("Stage"))
    p = [s for s in path(c) if _ix(s) < ci]
    return p[-1] if p else None


def far_sum(c: dict):
    return num(c.get("D3Score")) + num(c.get("D7Score")) + num(c.get("D14Score"))


def ncr_of(db: Db, c: dict):
    return next((x for x in db.ncrs if x.get("id") == c.get("NcrId")), None) if c and truthy(c.get("NcrId")) else None


def ncr_st(db: Db, c: dict) -> str:
    n = ncr_of(db, c)
    return R.ncr_label(n) if n else ""        # 강제 종결은 대책 승인 · 검증 완료로 보지 않음


def ncr_ok(db: Db, c: dict) -> bool:
    return ncr_st(db, c) in ("승인(검증대기)", "종결")


def ncr_done(db: Db, c: dict) -> bool:
    return ncr_st(db, c) == "종결" and truthy((ncr_of(db, c) or {}).get("verifyDate"))


def use_far(c: dict) -> bool:
    return c.get("Response") == "FAR" and not truthy(c.get("NcrId"))


def need_occ(c: dict) -> bool:
    return c.get("RcaScope") in ("발생", "발생+유출")


def need_esc(c: dict) -> bool:
    return c.get("RcaScope") in ("유출", "발생+유출")


def acts(db: Db, c: dict) -> list[dict]:
    return [a for a in db.c["actions"] if a.get("CaseId") == c.get("id")]


def me(db: Db) -> str:
    o = db.settings.get("owners") or []
    return o[0] if o and truthy(o[0]) else ""


def days(db: Db, c: dict):
    t = c.get("Tier")
    return or_(num(db.settings.get(RCA_DAYS[t])) if t in RCA_DAYS else 0, RCA_DAYS_DEF.get(t) if isinstance(t, str) else None, 30)


def target_auto(db: Db, c: dict) -> str:
    return add_days(c["Created"], days(db, c)) if has(c.get("Created")) else ""


def target(db: Db, c: dict) -> str:
    return (c["TargetClose"] if has(c.get("TargetClose")) else target_auto(db, c)) if c else ""


def stage_date(c: dict, s: str) -> str:
    L = [x for x in (c.get("Log") or []) if isinstance(x, dict) and x.get("to") == s]
    if L:
        return _s(L[-1].get("date")) if truthy(L[-1].get("date")) else ""
    return _s(c.get("Created") or "") if s == "접수" else _s(c.get("CloseDate") or "") if s == "종결" else ""


def _open_acts(db, c):
    return [a for a in acts(db, c) if a.get("ActionStatus") not in ("완료", "취소")]


def _ws_new(c) -> bool:
    return _s(or_(c.get("Created"), "")) < R.RULES_FROM


@dataclass
class Rule:
    st: str | None
    tab: str
    f: str
    t: str
    ok: Callable[[Db, dict], bool]
    close: bool = False


RULES = [
    Rule("접수", "basic", "Title", "제목", lambda db, c: has(c.get("Title"))),
    Rule("접수", "basic", "PartId", "부품", lambda db, c: has(c.get("PartId"))),
    Rule("접수", "basic", "DefectType", "불량유형", lambda db, c: has(c.get("DefectType"))),
    Rule("접수", "basic", "DefectQty", "불량수량", lambda db, c: has(c.get("DefectQty"))),
    Rule("접수", "basic", "Description", "불량내용", lambda db, c: has(c.get("Description"))),
    Rule("접수", "basic", "SevS", "심각도 S", lambda db, c: has(c.get("SevS"))),
    Rule("접수", "basic", "ImpI", "영향도 I", lambda db, c: has(c.get("ImpI"))),
    Rule("접수", "basic", "Tier", "확정 TIER", lambda db, c: has(c.get("Tier"))),
    Rule("접수", "basic", "TierReason", "TIER 조정사유 (자동 판정과 다름)",
         lambda db, c: not has(c.get("Tier")) or c.get("Tier") == tier_auto(c) or has(c.get("TierReason"))),
    Rule("접수", "basic", "Response", "대응방향", lambda db, c: has(c.get("Response"))),
    Rule("접수", "head", "NextAction", "공 · 다음 행동 · 재확인일", lambda db, c: has(c.get("Ball")) and has(c.get("NextAction")) and has(c.get("RecheckDate"))),
    Rule("격리", "contain", "Contain", "봉쇄 표 — 대상 수량 1줄 이상 (없으면 0)",
         lambda db, c: any(_s(r.get("target")) != "" for r in K.cz_ct_all(db, c))),
    Rule("격리", "contain", "ContainDate", "격리 완료일", lambda db, c: has(c.get("ContainDate"))),
    Rule("격리", "contain", "ContainMethod", "식별 방법", lambda db, c: has(c.get("ContainMethod"))),
    Rule("처분", "contain", "Disposition", "처분 방식 (미정 불가)", lambda db, c: has(c.get("Disposition")) and c.get("Disposition") != "미정"),
    Rule("처분", "contain", "DeviationNo", "특채번호 · 고객 승인자 · 승인일 (특채/수리, IATF 8.7.1.1·8.7.1.5)",
         lambda db, c: c.get("Disposition") not in ("특채", "수리") or (has(c.get("DeviationNo")) and has(c.get("CustApprover")) and has(c.get("CustApproveDate")))),
    Rule("처분", "actions", "", "재작업·재검사 조치 1건 이상 (재작업, IATF 8.7.1.4)",
         lambda db, c: c.get("Disposition") != "재작업" or any(a.get("Category") == "재작업·재검사" for a in acts(db, c))),
    Rule("처분", "contain", "CustNotify", "고객통보 판정 (IATF 8.7.1.6)", lambda db, c: has(c.get("CustNotify"))),
    Rule("처분", "contain", "CustNotify", "고객사·필드 발견 건은 고객통보 필요/완료",
         lambda db, c: c.get("Origin") not in ("고객사", "필드") or c.get("CustNotify") in ("필요", "완료")),
    Rule("처분", "contain", "CustNotifyReason", "고객통보 불필요 사유", lambda db, c: c.get("CustNotify") != "불필요" or has(c.get("CustNotifyReason"))),
    Rule("원인분석", "cause", "RcaScope", "사내 분석 대상 판정 (없음 / 발생 / 유출)", lambda db, c: has(c.get("RcaScope"))),
    Rule("원인분석", "cause", "", "사내 RCA 워크시트 1개 이상",
         lambda db, c: len(c.get("Analyses") or []) > 0 or (not need_occ(c) and not need_esc(c) and (ncr_ok(db, c) or c.get("RcaScope") == "없음"))),
    Rule("원인분석", "cause", "CauseOccur", "발생 원인", lambda db, c: has(c.get("CauseOccur"))),
    Rule("원인분석", "cause", "CauseEscape", "유출 원인", lambda db, c: has(c.get("CauseEscape")) or (not need_esc(c) and ncr_ok(db, c))),
    Rule("원인분석", "cause", "CauseSystem", "시스템 원인 (TIER 3)", lambda db, c: c.get("Tier") != "TIER 3" or has(c.get("CauseSystem"))),
    Rule("원인분석", "far", "D7Reply", "FAR D+7 회신일 · 점수", lambda db, c: not use_far(c) or (has(c.get("D7Reply")) and has(c.get("D7Score")))),
    Rule("대책", "actions", "", "발생대책 조치 1건 이상 (또는 연결 NCR 대책서 승인)",
         lambda db, c: (not need_occ(c) and ncr_ok(db, c)) or any(a.get("Category") == "발생대책" for a in acts(db, c))),
    Rule("대책", "actions", "", "유출대책 조치 1건 이상 (또는 연결 NCR 대책서 승인)",
         lambda db, c: (not need_esc(c) and ncr_ok(db, c)) or any(a.get("Category") == "유출대책" for a in acts(db, c))),
    Rule("대책", "actions", "", "미완료 조치 모두 담당자 · 기한 지정",
         lambda db, c: all((has(a.get("Assignee")) or has(a.get("ExternalOwner"))) and has(a.get("DueDate")) for a in _open_acts(db, c))),
    Rule("대책", "verify", "PokaYoke", "실수방지 판정 (IATF 10.2.4)", lambda db, c: has(c.get("PokaYoke"))),
    Rule("대책", "verify", "PokaYokeReason", "실수방지 미적용 사유", lambda db, c: c.get("PokaYoke") != "미적용" or has(c.get("PokaYokeReason"))),
    Rule("효과검증", "verify", "VerifyStart", "검증 기간 (또는 NCR 유효성 검증 완료)",
         lambda db, c: ncr_done(db, c) or (has(c.get("VerifyStart")) and has(c.get("VerifyEnd")))),
    Rule("효과검증", "verify", "RateBefore", "개선 전 · 후 불량률 (또는 NCR 유효성 검증 완료)",
         lambda db, c: ncr_done(db, c) or (has(c.get("RateBefore")) and has(c.get("RateAfter")))),
    Rule("효과검증", "verify", "Recurred", "동일 불량 재발 여부", lambda db, c: ncr_done(db, c) or has(c.get("Recurred"))),
    Rule("효과검증", "verify", "VerifyResult", "효과검증 판정 합격 또는 조건부", lambda db, c: c.get("VerifyResult") in ("합격", "조건부")),
    Rule("효과검증", "actions", "", "FAR 총점 15점 미만 → 불합격조치 등록",
         lambda db, c: not use_far(c) or far_sum(c) >= 15 or any(a.get("Category") == "불합격조치" for a in acts(db, c))),
    Rule("표준화", "close", "FMEAUpdate", "FMEA 갱신 판정 (완료/해당없음, IATF 10.2.3)", lambda db, c: c.get("FMEAUpdate") in ("완료", "해당없음"), True),
    Rule("표준화", "close", "CPUpdate", "관리계획서 갱신 판정 (완료/해당없음)", lambda db, c: c.get("CPUpdate") in ("완료", "해당없음"), True),
    Rule("표준화", "close", "DocNAReason", "문서 개정 해당없음 사유",
         lambda db, c: not K.sd_has_na(K.sd_of_case(c)) or has(c.get("DocNAReason")), True),
    Rule("표준화", "close", "WSUpdate", "작업표준 갱신 판정 (완료/해당없음)", lambda db, c: _ws_new(c) or K.sd_done(c.get("WSUpdate")), True),
    Rule("표준화", "close", "InspUpdate", "검사기준 갱신 판정 (완료/해당없음)", lambda db, c: _ws_new(c) or K.sd_done(c.get("InspUpdate")), True),
    Rule("표준화", "close", "Yokoten", "수평전개 판정 (해당없음/완료)", lambda db, c: c.get("Yokoten") in ("해당없음", "완료")),
    Rule(None, "actions", "", "미완료 조치 0건", lambda db, c: all(a.get("ActionStatus") in ("완료", "취소") for a in acts(db, c)), True),
    Rule(None, "close", "CloseApprover", "종결 승인자 (TIER 2·3)", lambda db, c: c.get("Tier") not in ("TIER 2", "TIER 3") or has(c.get("CloseApprover")), True),
    Rule(None, "close", "Retention", "보관기간", lambda db, c: has(c.get("Retention")), True),
]


def gate(db: Db, c: dict, tgt: str) -> list[Rule]:
    """tgt 단계로 가기 위해 남은 조건 (v6 czGate)."""
    p = path(c)
    ti = p.index(tgt) if tgt in p else -1

    def on(r):
        si = p.index(r.st) if r.st in p else -1
        return (0 <= si < ti) or (r.close and tgt == "종결")
    return [r for r in RULES if on(r) and not r.ok(db, c)]


# ---- 칸 (27a CZ_TABS) ----
@dataclass
class Fd:
    key: str
    label: str
    type: str
    opt: str | None = None
    w: int = 1
    hint: object = None            # 글 또는 (db, c) → 글
    show: Callable | None = None   # (db, c) → 보일지
    list: str = ""


def _tier_reason_show(db, c):
    return has(c.get("Tier")) and has(tier_auto(c)) and c.get("Tier") != tier_auto(c)


def _target_hint(db, c):
    return f"비워 두면 등록일 + {or_(c.get('Tier'), 'TIER')} 기준 {js_str(days(db, c))}일 = {or_(target_auto(db, c), '-')}"


def _far_issue_hint(db, c):
    return "귀책 조사의 FAR 요청일을 그대로 씁니다 — 수정은 귀책 조사에서" if inv_far_src(lambda i: db.by_id("defects", i), c.get("DefectIds")) else ""


TABS: list[dict] = [
    {"id": "basic", "label": "기본", "fields": [
        Fd("Title", "제목", "text", w=2), Fd("Origin", "발생원천", "select", "Origin"), Fd("RequestType", "요청분류", "select", "RequestType"),
        Fd("PartId", "부품", "part"), Fd("SupplierId", "협력사", "supplier"), Fd("Customer", "고객사", "select", "Customer"),
        Fd("CustomerClaimNo", "고객 클레임번호", "text"), Fd("DefectType", "불량유형", "select", "DefectType"), Fd("DefectQty", "불량수량 (EA)", "number"),
        Fd("Priority", "우선순위", "select", "Priority"), Fd("Owner", "담당자", "text", list="dlOwners"), Fd("Description", "불량내용", "textarea", w=4),
        Fd("SevS", "심각도 S", "select", "SevS"), Fd("ImpI", "영향도 I", "select", "ImpI"), Fd("TierAuto", "판정 TIER (자동)", "calc"),
        Fd("Tier", "확정 TIER", "select", "Tier"), Fd("TierReason", "TIER 조정사유", "textarea", w=4, show=_tier_reason_show),
        Fd("Response", "대응방향", "select", "Response"), Fd("ParentCaseId", "연계 RCA (재발)", "case"), Fd("LegacyNo", "기존 문서번호", "text"),
        Fd("Created", "등록일", "date"), Fd("TargetClose", "목표 종결일", "date", hint=_target_hint)]},
    {"id": "contain", "label": "격리·처분", "note": "IATF 8.7.1 — 부적합품은 식별·격리·기록 후 처분합니다. 봉쇄 표의 대상 수량은 없으면 0을 입력하세요.", "fields": [
        Fd("Contain", "봉쇄 · 재고 처리", "cttable", w=4), Fd("ContainDate", "격리 완료일", "date"), Fd("ContainMethod", "식별 방법", "select", "ContainMethod"),
        Fd("ContainScope", "소급 범위 (로트/기간)", "text", w=2), Fd("Disposition", "처분", "select", "Disposition"), Fd("DispositionDate", "처분 완료일", "date"),
        Fd("DeviationNo", "특채번호", "text"), Fd("DeviationScope", "특채 유효범위 (수량/기한)", "text"), Fd("CustNotify", "고객통보", "select", "CustNotify"),
        Fd("CustNotifyDate", "고객 통보일", "date"), Fd("CustApprover", "고객 승인자", "text"), Fd("CustApproveDate", "고객 승인일", "date"),
        Fd("CustNotifyReason", "고객통보 불필요 사유", "textarea", w=4, show=lambda db, c: c.get("CustNotify") == "불필요")]},
    {"id": "cause", "label": "원인분석", "fields": [
        Fd("RcaScope", "사내 분석 대상 (RCA)", "select", "RcaScope", w=2,
           hint="협력사 귀책이라도 공정·출하·고객 단계에서 발견됐으면 ‘유출’ — 수입검사가 왜 못 걸렀는지 사내에서 분석합니다"),
        Fd("CauseOccur", "발생 원인", "textarea", w=2), Fd("CauseEscape", "유출 원인 (왜 검출되지 않았나)", "textarea", w=2),
        Fd("CauseSystem", "시스템 원인 (왜 시스템이 막지 못했나)", "textarea", w=4)]},
    {"id": "far", "label": "FAR 회신", "show": lambda db, c: use_far(c),
     "note": "점수 기준 — 10 요구 충족·근거 완비 / 7 충족하나 근거 미흡 / 4 형식적 회신 / 0 미회신. 총점 24 이상 합격, 15~23 조건부, 15 미만 불합격.", "fields": [
        Fd("FARIssueDate", "FAR 발행일", "date", hint=_far_issue_hint), Fd("FARDue", "D+3 / D+7 / D+14 마감", "calc", w=2), Fd("FARTotal", "FAR 총점 (30점)", "calc"),
        Fd("D3Reply", "D+3 즉시조치 회신일", "date"), Fd("D3Score", "D+3 점수", "select", "Score"), Fd("D7Reply", "D+7 근본원인 회신일", "date"),
        Fd("D7Score", "D+7 점수", "select", "Score"), Fd("D14Reply", "D+14 영구대책 회신일", "date"), Fd("D14Score", "D+14 점수", "select", "Score")]},
    {"id": "verify", "label": "대책·검증", "fields": [
        Fd("PokaYoke", "실수방지 (IATF 10.2.4)", "select", "PokaYoke"), Fd("PokaYokeType", "적용 방식", "select", "PokaYokeType"),
        Fd("PokaYokeReason", "미적용 사유", "text", w=2), Fd("VerifyStart", "검증 시작일", "date"), Fd("VerifyEnd", "검증 종료일", "date"),
        Fd("RateBefore", "개선 전 불량률 (% 또는 PPM)", "number"), Fd("RateAfter", "개선 후 불량률", "number"), Fd("Recurred", "동일 불량 재발", "select", "Recurred"),
        Fd("VerifyResult", "효과검증 판정", "select", "VerifyResult")]},
    {"id": "actions", "label": "조치", "fields": []},
    {"id": "close", "label": "표준화·종결", "note": "IATF 10.2.3 — 근본원인이 확정되면 FMEA와 관리계획서 갱신 여부를 반드시 판정합니다.", "fields": [
        Fd("StdDocs", "표준화 문서", "sdtable", w=4),
        Fd("DocNAReason", "해당없음 사유", "textarea", w=4, show=lambda db, c: K.sd_has_na(K.sd_of_case(c))),
        Fd("Yokoten", "수평전개", "select", "Yokoten"), Fd("CloseApprover", "종결 승인자", "text"), Fd("Retention", "보관기간 (IATF 7.5.3.2.1)", "select", "Retention"),
        Fd("CloseDate", "종결일", "date")]},
    {"id": "hist", "label": "이력", "fields": []},
]
TAB_IDS = [t["id"] for t in TABS]


def tabs_of(db: Db, c: dict) -> list[dict]:
    return [t for t in TABS if not t.get("show") or t["show"](db, c)]


def opts(db: Db, key: str) -> list[list[str]]:
    """고르기 목록 [[값, 글]] (v6 CZ_OPT — 불량유형은 설정 값)."""
    if key == "DefectType":
        L = [""] + list(db.settings.get("defectTypes") or [])
    else:
        L = OPT[key]
    return [list(x) if isinstance(x, list) else [x, x] for x in L]


def opt_html(L, val) -> list[list[str]]:
    """v6 czOptHTML 의 목록 — 목록에 없는 값이면 덧붙임. 글이 비면 '-'."""
    L = [list(x) if isinstance(x, (list, tuple)) else [x, x] for x in L]
    if has(val) and not any(_s(v) == _s(val) for v, _ in L):
        L.append([val, val])
    return [[_s(v), _s(l) or "-"] for v, l in L]


def shown(L: list[list[str]], val) -> str:
    """고르기 상자에 보이는 값 — 같은 값이 있으면 그것, 없으면 첫 칸."""
    sv = "" if val is None else _s(val)
    return sv if any(v == sv for v, _ in L) else (L[0][0] if L else "")


_NUM = re.compile(r"^-?(\d+(\.\d+)?|\.\d+)([eE][-+]?\d+)?$")
_DATE = re.compile(r"^\d{4,}-\d{2}-\d{2}$")


def in_value(kind: str, v) -> str:
    """HTML 입력 칸의 값 (브라우저가 고쳐 보이는 대로): 글 한 줄은 줄바꿈을 빼고, 숫자 · 날짜 칸은 맞지 않으면 빈 칸."""
    t = _s(v)
    if kind == "number":
        return t if _NUM.match(t) else ""
    if kind == "date":
        if not _DATE.match(t):
            return ""
        y, m, d = (int(x) for x in t.split("-"))
        import calendar
        return t if 1 <= m <= 12 and 1 <= d <= calendar.monthrange(y, m)[1] and y >= 1 else ""
    if kind == "text":
        return t.replace("\r", "").replace("\n", "")
    if kind == "textarea":
        return t.replace("\r\n", "\n").replace("\r", "\n")
    return t


def _ds(db: Db, c: dict) -> list[dict]:
    return [d for d in (db.by_id("defects", i) for i in (c.get("DefectIds") or [])) if d]


def _sum_qty(ds) -> float:
    a = 0
    for d in ds:
        a = a + num(d.get("qty"))
    return a


def sup_opts(db: Db) -> list[list[str]]:
    """v6 supOpts — 협력사 이름 순, '-' 가 첫 칸."""
    from .prog import sup_options
    return [["", "-"]] + [list(x) for x in sup_options(db)]


def case_opts(db: Db, c: dict) -> list[list[str]]:
    """연계 RCA 고르기 — 다른 RCA 를 번호 내림차순으로."""
    L = [x for x in db.c["cases"] if x.get("id") != c.get("id")]
    L.sort(key=lambda x: (_s(x.get("CaseNo") or "").casefold(), _s(x.get("CaseNo") or "")), reverse=True)
    return [["", "-"]] + [[_s(x.get("id")), f"{_s(x.get('CaseNo'))} {_s(x.get('Title') or '')}"] for x in L]


def _calc(db: Db, c: dict, key: str) -> dict:
    """계산 칸: {t (글), badge (배지 cls), hint, span (색)}."""
    if key == "TierAuto":
        a = tier_auto(c)
        o = ({"t": f"{a} S×I = {js_str(num(c['SevS']) * num(c['ImpI']))}", "badge": f"badge {TIER_CLS.get(a, 't0')}"} if a
             else {"t": "S·I 선택 시 계산"})
        if full8d(c):
            o["hint"] = "대응방향 8D — 효과검증·표준화까지 전체 단계 적용"
            o["t"] += o["hint"]          # v6 textContent — 칸 안의 안내 (div) 와 붙음
        return o
    if key == "FARDue":
        f = c.get("FARIssueDate")
        return {"t": f"{add_days(f, 3)} / {add_days(f, 7)} / {add_days(f, 14)}" if has(f) else "발행일 입력 시 계산"}
    s = far_sum(c)
    v, col = ("합격", "grn") if s >= 24 else ("조건부", "amb") if s >= 15 else ("불합격", "red")
    return {"t": f"{js_str(s)} / 30 · {v}", "span": f"color:var(--{col})"}


def field(db: Db, c: dict, fd: Fd, miss: set) -> dict | None:
    """칸 하나 (v6 czField) — 보이지 않으면 None.
    돌려줌: {key, label, type, value, opts, hint, miss, w, calc, …} (cttable: ct · linked, sdtable: sd)."""
    if fd.show and not fd.show(db, c):
        return None
    ds = _ds(db, c)
    if ds and fd.key == "DefectQty":
        return {"key": "", "label": fd.label, "miss": False, "w": 1, "hint": "불량 관리에서 수정하면 자동 반영",
                "calc": f"{locale_num(num(c.get('DefectQty')))} 연결 불량 {len(ds)}건 합계", "type": "calc", "for": "DefectQty"}
    hint = fd.hint(db, c) if callable(fd.hint) else (fd.hint or "")
    if ds and fd.key == "Disposition":
        dp = [d.get("disposition") or "미정" for d in ds]
        u = list(dict.fromkeys(dp))
        if len(u) == 1 and u[0] in OPT["Disposition"] and u[0] != "미정":
            return {"key": "", "label": fd.label, "miss": fd.key in miss, "w": 1, "hint": "연결 불량의 ‘처리’ — 불량 관리에서 수정", "calc": _s(u[0]),
                    "type": "calc", "for": "Disposition"}
        hint = "연결 불량 처리: " + " · ".join(f"{_s(x)} {sum(1 for y in dp if y == x)}" for x in u) + (
            " — 불량의 처리를 입력하면 자동 반영" if "미정" in u else " — 처리가 섞여 있어 RCA 처분은 직접 고릅니다")
    if fd.type == "cttable":
        lk = K.cz_ct_linked(db, c)
        return {"key": "Contain", "type": "cttable", "label": fd.label + " + 위치 추가", "miss": "Contain" in miss, "w": 4, "calc": None,
                "ct": [[in_value("text", r["loc"]), in_value("text", r["target"]), in_value("text", r["sorted"]), in_value("text", r["ng"]),
                        shown([[a, a] for a in K.CT_ACT], r["act"]), in_value("date", r["done"])] for r in K.cz_ct_own(c)],
                "linked": [{"title": x["title"], "rows": [[_s(r.get("loc")), _s(r.get("target")), _s(r.get("sorted")), _s(r.get("ng")), _s(r.get("act")) or "-",
                                                          _s(r.get("done")) or "-"] for r in K.ct_clean(x["rows"])]} for x in lk],
                "hint": CT_LINKED_HINT if lk else ""}
    if fd.type == "sdtable":
        docs = K.sd_of_case(c)
        return {"key": "StdDocs", "type": "sdtable", "label": fd.label, "miss": any(a[0] in miss for a in K.SD_CASE.values()), "w": 4, "calc": None,
                "hint": SD_HINT, "sd": [[[K.SD_CASE[k][0], shown([[v, t] for v, t in K.SD_ST], docs[k]["st"])], [K.SD_CASE[k][1], in_value("text", docs[k]["rev"])],
                                         [K.SD_CASE[k][2], in_value("date", docs[k]["date"])]] for k, _ in K.SD_DOCS]}
    v = c.get(fd.key)
    o = {"key": fd.key, "label": fd.label, "type": fd.type, "miss": fd.key in miss, "w": fd.w, "hint": hint, "calc": None}
    if fd.type in ("text", "number", "date", "textarea"):
        o["value"] = in_value(fd.type, v)
        if fd.list:
            o["list"] = fd.list
    elif fd.type == "select":
        L = opt_html(opts(db, fd.opt), v)
        o.update(opts=L, value=shown(L, v))
    elif fd.type == "supplier":
        L = sup_opts(db)
        o.update(type="select", opts=L, value=shown(L, v))
    elif fd.type == "case":
        L = opt_html(case_opts(db, c), v)
        o.update(type="select", opts=L, value=shown(L, v))
    elif fd.type == "part":
        p = next((x for x in db.c["parts"] if x.get("id") == c.get("PartId")), None) if truthy(c.get("PartId")) else None
        o.update(type="text", value=in_value("text", p.get("partNo")) if p else "", combo="parts")
        if p:
            sf = p.get("safety")
            o["hint"] = _s(p.get("name")) + (" · " + _s(p.get("model")) if truthy(p.get("model")) else "") + (f" · {_s(sf)}" if truthy(sf) and sf != "해당없음" else "")
            if truthy(sf) and sf != "해당없음":
                o["hintB"] = _s(sf)
    elif fd.type == "calc":
        x = _calc(db, c, fd.key)
        o["calc"] = x["t"]
        o.update({k: x[k] for k in ("badge", "hint2", "span") if k in x})
        if "hint" in x:
            o["calcHint"] = x["hint"]
    return o


# ---- 머리 (czCaseHTML 윗부분) ----
def _closed(c) -> bool:
    return c.get("Status") in ("종결", "취소")


def head(db: Db, c: dict, show_gate: bool, tab: str = "basic") -> dict:
    p, ns, ps, closed = path(c), next_stage(c), prev_stage(c), _closed(c)
    missing = gate(db, c, ns) if ns else []
    miss_tabs = {r.tab for r in missing} if show_gate else set()
    ci, pi = _ix(c.get("Stage")), (p.index(c["Stage"]) if c.get("Stage") in p else -1)
    chips = [{"t": _s(c.get("CaseNo")), "cls": "mono", "title": ""},
             {"t": _s(or_(c.get("Tier"), "TIER 미정")), "cls": f"badge {TIER_CLS.get(c.get('Tier'), 't0')}", "title": ""},
             {"t": _s(c.get("Status")), "cls": f"badge {ST_CLS.get(c.get('Status'), 'st-ing')}", "title": ""}]
    if not closed and target(db, c):
        t = target(db, c)
        k = diff_days(db.today, t)
        chips.append({"t": f"목표 종결 {t} " + (f"D+{-k}" if k < 0 else "오늘" if k == 0 else f"D-{k}"), "cls": "bg " + ("bad" if k < 0 else "warn" if k <= 7 else "mut"),
                      "title": "직접 입력한 목표 종결일" if has(c.get("TargetClose")) else f"등록일 + {_s(or_(c.get('Tier'), 'TIER'))} 기준 {js_str(days(db, c))}일 (기본 탭에서 바꿀 수 있음)"})
    sl = opt_html(OPT["Status"], c.get("Status"))
    btns = [{"t": "전체 이력 · A3", "act": "prog"}, {"t": "8D 보고서", "act": "report"}]
    if ps and not closed:
        btns.append({"t": f"← {ps}", "act": "stagePrev"})
    if closed:
        btns.append({"t": "다시 열기", "act": "reopen"})
    elif ns:
        btns.append({"t": "종결 처리" if ns == "종결" else f"{ns}(으)로 →", "act": "stageNext"})
    n, ds = ncr_of(db, c), _ds(db, c)
    lnk = []
    sc = c.get("RcaScope")
    scope = {"t": f"사내 분석: {_s(RCA_LBL.get(sc) if isinstance(sc, str) else None)}", "cls": "bg " + ("mut" if sc == "없음" else "warn")} if truthy(sc) else None
    if n or ds:
        if n:
            lnk.append({"t": f"{_s(n.get('no'))} · {R.ncr_label(n)}", "cls": "bg inf"})
        if ds:
            lnk.append({"t": f"불량 {len(ds)}건 · {locale_num(_sum_qty(ds))}개", "cls": "bg mut"})
            g = sorted(R.sev_of(db, d)["grade"] for d in ds)[0]
            lnk.append({"t": f"불량 심각도 {g}", "cls": f"bg {SEV_CLS.get(g, '')}"})
        cost = 0
        for d in ds:
            cost = cost + cost_total(d)
        if cost:
            lnk.append({"t": f"비용 {won(cost)}원", "cls": "bg mut"})
    if scope:
        lnk.append(scope)
    stages = []
    for i, s in enumerate(CZ_STAGES):
        inp = s in p
        cls = "skip" if not inp else "done" if i < ci else "cur" if i == ci else ""
        is_n = not closed and s == ns
        far = " far" if inp and abs(p.index(s) - pi) > 1 else ""
        d = stage_date(c, s) if inp and i <= ci else ""
        stay = max(0, diff_days(d, db.today)) if i == ci and not closed and d else None
        sub = f"{d[5:]} · {stay}일째" if stay is not None else d[5:] if d else "남은 조건" if is_n and missing else ""
        stages.append({"t": ("✓ " if i < ci and inp else "") + s, "cls": f"stg {cls}{' nx' if is_n else ''}{far}", "sub": sub,
                       "gc": str(len(missing)) if is_n and missing else "",
                       "title": f"누르면 {s} 단계로 가기 위해 남은 조건을 봅니다" if is_n else ((f"{s} 시작 {d}" if d else "") if inp else "이 TIER에서는 건너뜀"),
                       "gate": is_n})
    bl = opt_html(OPT["Ball"], c.get("Ball"))
    tl = tabs_of(db, c)
    cur = next((t for t in tl if t["id"] == tab), tl[0])
    A = acts(db, c)
    n_open = sum(1 for a in A if a.get("ActionStatus") not in ("완료", "취소"))
    ana, log = c.get("Analyses") or [], c.get("Log") or []
    tabs = [{"id": t["id"], "t": t["label"] + (f" ({n_open}/{len(A)})" if t["id"] == "actions" else "") + (f" ({len(ana)})" if t["id"] == "cause" and ana else "")
             + (f" ({len(log)})" if t["id"] == "hist" and log else ""), "on": t["id"] == cur["id"], "dot": t["id"] in miss_tabs} for t in tl]
    return {"chips": chips, "h2": _s(or_(c.get("Title"), "(제목 없음)")), "status": shown(sl, c.get("Status")), "status_opts": sl, "btns": btns, "lnk": lnk,
            "stages": stages, "ball": shown(bl, c.get("Ball")), "ball_opts": bl, "ballMiss": show_gate and any(r.f == "NextAction" for r in missing),
            "next": in_value("text", c.get("NextAction")), "recheck": in_value("date", c.get("RecheckDate")),
            "gate": {"b": f"{ns} 단계로 넘어가려면 {len(missing)}개 항목이 필요합니다.", "items": [{"tab": r.tab, "f": r.f, "t": r.t} for r in missing]}
            if show_gate and missing else None,
            "tabs": tabs, "tab": cur["id"], "next_stage": ns, "prev_stage": ps, "missing": missing}


# ---- 탭 내용 ----
def ncr_note(db: Db, c: dict, where: str) -> str:
    n = ncr_of(db, c)
    if not n:
        return ""
    st, ok = R.ncr_label(n), ncr_ok(db, c)
    no = _s(n.get("no"))
    if where == "cause":
        return ((f"협력사 대책서가 승인되어 {no}의 D4 원인을 발생 원인에 옮겼습니다." if ok else f"협력사 원인분석은 {no}에서 받습니다 (현재: {st}).")
                + (" 유출 원인(왜 못 걸렀나)은 협력사 대책서와 별개로 사내에서 분석해야 합니다." if need_esc(c)
                   else " 사내 분석 대상이 없으면 워크시트 없이 넘어갑니다." if ok else " 사내 분석 대상이 ‘없음’이면 대책서 승인 후 원인분석 단계가 충족됩니다."))
    if where == "actions":
        return (f"협력사 대책은 {no} 대책서(D5·D6)로 승인되었습니다. 여기에는 사내에서 할 일(수입검사 강화, 기준서 개정, 수평전개 등)만 등록하세요."
                + (" 유출 분석 대상이므로 유출대책 조치는 꼭 1건 이상 필요합니다." if need_esc(c) else "")) if ok else (
            f"협력사 대책은 {no}에서 회신·평가합니다. 대책서가 승인되면 발생·유출대책 조치 요건이 충족됩니다. 여기에는 사내 할 일만 등록하세요.")
    return (f"{no} 유효성 검증이 ‘유효’로 끝나 효과검증 판정을 합격으로 반영했습니다." if ncr_done(db, c)
            else f"효과검증은 {no}의 유효성 검증(기한 {_s(or_(n.get('verifyDue'), '-'))})이 ‘유효’로 끝나면 자동으로 충족됩니다.")


def vf_state(db: Db, c: dict) -> dict | None:
    """v6 vfRcaInfo."""
    v = c.get("VerifyResult")
    if v == "합격":
        return {"k": "ok", "label": "검증 완료", "cls": "ok"}
    if v == "조건부":
        return {"k": "ok", "label": "검증 완료(조건부)", "cls": "warn"}
    if v == "불합격":
        return {"k": "ng", "label": "재발(검증 무효)", "cls": "bad"}
    return R.vf_info(db, {"verifyDue": or_(c.get("VerifyEnd"), "")})


def _sort_due(L):
    return sorted(L, key=lambda a: _s(or_(a.get("DueDate"), "9")))


def act_row(db: Db, a: dict) -> dict:
    late = a.get("ActionStatus") not in ("완료", "취소") and has(a.get("DueDate")) and _s(a.get("DueDate")) < db.today
    cl, sl = opt_html(OPT["ActCat"], a.get("Category")), opt_html(OPT["ActStatus"], a.get("ActionStatus"))
    return {"id": a.get("id"), "late": late, "Title": in_value("text", a.get("Title")), "Category": shown(cl, a.get("Category")),
            "Assignee": in_value("text", a.get("Assignee")), "ExternalOwner": in_value("text", a.get("ExternalOwner")),
            "DueDate": in_value("date", a.get("DueDate")), "DoneDate": in_value("date", a.get("DoneDate")),
            "ActionStatus": shown(sl, a.get("ActionStatus")), "catOpts": cl, "stOpts": sl}


def ghost_rows(db: Db, c: dict) -> list[dict]:
    """기본 항목 줄 (v6 czGhostRows) — 발생대책 · 유출대책 (효과검증 단계부터 효과검증) 이 없으면 빈 줄."""
    have = {a.get("Category") for a in acts(db, c)}
    g = [k for k in ("발생대책", "유출대책") if k not in have]
    if "효과검증" in path(c) and _ix(c.get("Stage")) >= _ix("효과검증") and c.get("Stage") != "종결" and "효과검증" not in have:
        g.append("효과검증")
    return [{"ghost": k, "ph": GHOST_PH[k], "badge": f"badge {GHOST_CLS[k]}", "me": me(db) or "-", "note": "기본 항목",
             "due": in_value("date", c.get("VerifyEnd") if k == "효과검증" and has(c.get("VerifyEnd")) else add_days(db.today, 30 if k == "효과검증" else 7))}
            for k in g]


def body(db: Db, c: dict, tab: str, show_gate: bool) -> dict:
    """탭 내용: notes (안내), vf (검증 상태), fields 또는 rows (조치)."""
    ns = next_stage(c)
    missing = gate(db, c, ns) if ns else []
    miss = {r.f for r in missing if r.f} if show_gate else set()
    t = next(x for x in TABS if x["id"] == tab)
    o = {"notes": [], "vf": "", "vfCls": ""}
    if tab == "actions":
        if ncr_of(db, c):
            o["notes"].append(ncr_note(db, c, "actions"))
        o["intro"] = ACT_INTRO
        rows = [act_row(db, a) for a in _sort_due(acts(db, c))] + ghost_rows(db, c)
        o["rows"] = rows or [{"empty": ACT_EMPTY}]
        return o
    fl = [f for f in t["fields"]]
    if tab == "cause":
        if ncr_of(db, c):
            o["notes"].append(ncr_note(db, c, "cause"))
        scope = field(db, c, fl[0], miss)
        o["fields"] = [scope]
        o["escBtn"] = need_esc(c)
        if need_esc(c):
            o["fields"].append({"key": "", "label": ESC_LABEL, "miss": False, "w": 2, "hint": ESC_HINT, "calc": None, "type": "button"})
        if c.get("RcaScope") == "없음":
            o["notes"].append("사내 분석 대상이 ‘없음’입니다. 원인은 협력사 대책서(NCR)로 받습니다. 사내에서 볼 부분이 생기면 위에서 대상을 바꾸십시오.")
        elif not (c.get("Analyses") or []) and not ncr_ok(db, c):
            o["notes"].append("아직 작성한 워크시트가 없습니다. 위에서 상황이나 도구를 고르십시오. 원인분석 단계를 넘기려면 워크시트가 1개 이상 필요합니다"
                              + (" (연결 NCR 대책서가 승인되면 불필요)" if truthy(c.get("NcrId")) else "") + ".")
        o["fields"] += [x for x in (field(db, c, f, miss) for f in fl[1:]) if x]
        return o
    if tab == "verify":
        if ncr_of(db, c):
            o["notes"].append(ncr_note(db, c, "verify"))
        v = vf_state(db, c)
        if v:
            o["vf"] = f"유효성 검증 상태 {v['label']}" + (" — 대책이 효과가 없었습니다. 원인분석 · 대책 단계로 돌아가 다시 진행하세요." if v["k"] == "ng" else "")
            o["vfCls"] = f"bg {v['cls']}"
    if t.get("note"):
        o["notes"].append(t["note"])
    o["fields"] = [x for x in (field(db, c, f, miss) for f in fl) if x]
    return o


# ---- 하는 일 ----
@dataclass
class Done:
    """창에서 한 일의 결과. changes 가 비어 있으면 저장할 것이 없음."""
    changes: list = dfield(default_factory=list)      # [(coll, id, data 또는 None=삭제)]
    toast: str = ""
    tab: str | None = None                           # 옮겨 갈 탭 (None = 그대로)
    show_gate: bool | None = None                    # 게이트 보이기 (None = 그대로)
    ret: object = None
    reopen: str = ""                                 # 상태를 종결에서 바꿈 → 사유를 묻고 reopen(…, to_status=이 값)
    case: dict | None = None                         # 저장할 사건 (맞춤까지 한 것)
    acts: list = dfield(default_factory=list)         # 저장할 이 사건의 조치들
    seq: int = 0                                     # 만든 RCA 번호의 일련번호 (v6 db.meta.caseSeq — 6단계-가4)


class _Ctx:
    """고칠 사본 (v6 save 전) — 사건 · 조치를 고친 뒤 finish() 로 저장 묶음을 만든다."""

    def __init__(self, db: Db, cid: str, now: str | None, new_id: Callable[[], str] | None):
        self.db, self.cid = db, cid
        self.now = now or now_iso()
        self.new_id = new_id or uid
        self.colls = _work_copy(db)
        self.sc = _Scratch(db, colls=self.colls)
        self.c = next((x for x in self.colls["cases"] if x.get("id") == cid), None)
        self.removed: list[tuple[str, str]] = []

    def touch(self, x: dict) -> None:
        x["updatedAt"] = self.now
        if not truthy(x.get("createdAt")):
            x["createdAt"] = self.now

    def log(self, typ: str, text: str, **extra) -> None:
        """v6 czLog — 이력 (지우지 않음)."""
        c = self.c
        if not c:
            return
        c.setdefault("Log", [])
        if not isinstance(c["Log"], list):
            c["Log"] = []
        c["Log"].append({"at": self.now, "date": self.db.today, "by": me(self.db), "type": typ, "text": _s(text or ""), **extra})

    def act(self, aid):
        return next((a for a in self.colls["actions"] if a.get("id") == aid), None)

    def finish(self, d: Done) -> Done:
        rm = set(self.removed)
        for k in self.colls:
            if any(k == x for x, _ in rm):
                self.colls[k] = [x for x in self.colls[k] if (k, x.get("id")) not in rm]
        _after_save(self.db, self.colls, self.db.today, self.now)
        d.changes = _changed(self.db, self.colls) + [(k, i, None) for k, i in self.removed]
        d.case = next((x for x in self.colls["cases"] if x.get("id") == self.cid), None)
        d.acts = [a for a in self.colls["actions"] if a.get("CaseId") == self.cid]
        return d


def set_field(db: Db, cid: str, k: str, v, now: str | None = None) -> Done:
    """칸 하나를 바꿈 (v6 czSetField + touch · save). 종결된 건의 상태를 바꾸면 Done.reopen (사유를 묻고 reopen 을 부름)."""
    x = _Ctx(db, cid, now, None)
    c = x.c
    if not c:
        return Done()
    if k == "PartId":
        t = _s(v).strip()
        d = Done(ret=True)
        if not t:
            c["PartId"] = ""
        else:
            p = next((q for q in x.colls["parts"] if q.get("partNo") == t), None)
            if not p:
                d.toast = "기준정보에 없는 품번입니다. 기준정보 탭에서 먼저 등록하세요."
                c["PartId"] = ""
            else:
                c["PartId"] = p.get("id")
                if truthy(p.get("supplierId")):
                    c["SupplierId"] = p["supplierId"]
        x.touch(c)
        return x.finish(d)
    if k == "Status" and c.get("Status") == "종결" and v != "종결":
        return Done(ret=False, reopen=_s(v))
    d = Done(ret=True)
    if k == "Status" and v == "종결" and c.get("Stage") != "종결":
        m = gate(x.sc, c, "종결")
        if m:
            return Done(ret=False, show_gate=True, toast=f"종결 조건 {len(m)}개가 남아 있습니다 — 단계 진행 버튼으로 하나씩 채운 뒤 종결하세요")
        x.log("종결", f"{_s(c.get('Stage'))} → 종결 (상태 변경)", **{"from": c.get("Stage"), "to": "종결"})
        c["Stage"] = "종결"
        c["Ball"] = "나"
        c["NextAction"] = "종결 완료"
    elif k == "Status" and v != c.get("Status"):
        x.log("상태", f"{_s(or_(c.get('Status'), '-'))} → {_s(v)}")
    before = tier_auto(c)
    c[k] = v
    if k in ("SevS", "ImpI") and (not has(c.get("Tier")) or c.get("Tier") == before):
        c["Tier"] = tier_auto(c)
    if k == "Status":
        if v == "종결" and not has(c.get("CloseDate")):
            c["CloseDate"] = db.today
        if v == "진행중" and c.get("Stage") == "종결":
            ps = prev_stage(c)
            if ps:
                c["Stage"] = ps
    x.touch(c)
    return x.finish(d)


def stage_next(db: Db, cid: str, now: str | None = None) -> Done:
    """다음 단계로 (v6 czStageNext) — 조건이 남으면 게이트를 보이고 첫 조건의 탭으로."""
    x = _Ctx(db, cid, now, None)
    c = x.c
    ns = next_stage(c) if c else None
    if not ns:
        return Done()
    m = gate(x.sc, c, ns)
    if m:
        return Done(show_gate=True, tab=None if m[0].tab == "head" else m[0].tab)
    frm = c.get("Stage")
    c["Stage"] = ns
    sd = stage_date(c, frm)
    x.log("종결" if ns == "종결" else "단계", f"{_s(frm)} → {ns}" + (f" ({_s(frm)} {max(0, diff_days(sd, db.today))}일)" if sd else ""), **{"from": frm, "to": ns})
    if ns == "종결":
        c.update(Status="종결", CloseDate=db.today, Ball="나", NextAction="종결 완료")
    else:
        c["NextAction"] = NEXT_HINT[ns]
        c["RecheckDate"] = add_days(db.today, 3)
    x.touch(c)
    return x.finish(Done(show_gate=False, tab=STAGE_TAB.get(ns), toast="RCA를 종결했습니다." if ns == "종결" else f"{ns} 단계로 넘어갔습니다. 다음 행동을 확인하세요."))


def stage_prev(db: Db, cid: str, reason: str, now: str | None = None) -> Done:
    """앞 단계로 되돌림 (사유를 이력에)."""
    x = _Ctx(db, cid, now, None)
    c = x.c
    ps = prev_stage(c) if c else None
    if not ps:
        return Done(ret="none")
    frm = c.get("Stage")
    c["Stage"] = ps
    x.log("되돌림", f"{_s(frm)} → {ps} — {reason}", **{"from": frm, "to": ps, "reason": reason})
    x.touch(c)
    return x.finish(Done(show_gate=False, ret=ps))


def reopen(db: Db, cid: str, reason: str, to_status: str = "", now: str | None = None) -> Done:
    """종결 취소 · 다시 열기 (v6 czReopen) — 종결일을 지우고 앞 단계로, 사유는 이력에."""
    x = _Ctx(db, cid, now, None)
    c = x.c
    if not c:
        return Done()
    old = c.get("CloseDate")
    c["Status"] = to_status if to_status and to_status != "종결" else "진행중"
    if c.get("Stage") == "종결":
        p = prev_stage(c)
        if p:
            c["Stage"] = p
    c["CloseDate"] = ""
    x.log("다시 열기", f"{reason} (종결일 {_s(or_(old, '-'))} 취소 · {_s(c.get('Stage'))} 단계로)", **{"from": "종결", "to": c.get("Stage"), "reason": reason})
    x.touch(c)
    return x.finish(Done(toast="다시 열었습니다. 사유가 이력에 남았습니다."))


def _new_act(x: _Ctx, **kw) -> dict:
    a = {"Title": "", "CaseId": None, "Category": "발생대책", "Assignee": me(x.db), "ExternalOwner": "", "DueDate": add_days(x.db.today, 7),
         "DoneDate": "", "ActionStatus": "대기", **kw}
    a["id"] = x.new_id()
    x.touch(a)
    x.colls["actions"].append(a)
    return a


def add_act(db: Db, cid: str, now: str | None = None, new_id: Callable[[], str] | None = None) -> Done:
    """'+ 조치 추가' — 빈 조치 한 줄 (구분 발생대책 · 담당 나 · 기한 7일 뒤)."""
    x = _Ctx(db, cid, now, new_id)
    if not x.c:
        return Done()
    a = _new_act(x, CaseId=cid)
    return x.finish(Done(ret=a["id"]))


def ghost_add(db: Db, cid: str, cat: str, title: str, due: str = "", now: str | None = None, new_id: Callable[[], str] | None = None) -> Done:
    """기본 항목 줄에 내용을 쓰면 그 구분의 조치로 등록 (같은 내용이 있으면 하지 않음)."""
    x = _Ctx(db, cid, now, new_id)
    c, t = x.c, (title or "").strip()
    if not c or not t:
        return Done()
    if any(a.get("CaseId") == cid and a.get("Category") == cat and a.get("Title") == t for a in x.colls["actions"]):
        return Done(ret="dup")
    a = _new_act(x, CaseId=cid, Category=cat, Title=t, DueDate=due or add_days(db.today, 7))
    x.log("조치", f"조치 등록 — {cat}: {t}", actId=a["id"])
    x.touch(c)
    return x.finish(Done(toast=f"{cat} 조치를 등록했습니다.", ret=a["id"]))


def act_set(db: Db, aid: str, f: str, v: str, now: str | None = None) -> Done:
    """조치 칸 하나 (RCA 창 · 조치 목록) — 상태 · 완료일을 서로 맞추고, 완료 · 완료 해제 · 첫 내용은 RCA 이력에."""
    a0 = db.by_id("actions", aid)
    if not a0:
        return Done()
    x = _Ctx(db, a0.get("CaseId"), now, None)
    a = x.act(aid)
    old, was = a.get(f), a.get("ActionStatus") == "완료"
    a[f] = v
    if f == "ActionStatus":
        if v == "완료" and not has(a.get("DoneDate")):
            a["DoneDate"] = db.today
        if v != "완료" and was:
            a["DoneDate"] = ""
    if f == "DoneDate":
        if has(v) and a.get("ActionStatus") != "취소":
            a["ActionStatus"] = "완료"
        elif not has(v) and was:
            a["ActionStatus"] = "진행"
    c, done = x.c, a.get("ActionStatus") == "완료"
    if c:
        n0 = len(c.get("Log") or [])
        if not was and done:
            x.log("조치 완료", f"{_s(a.get('Category'))} — {_s(or_(a.get('Title'), ''))}", actId=aid)
        elif was and not done:
            x.log("조치", f"완료 해제 — {_s(a.get('Category'))}: {_s(or_(a.get('Title'), ''))} ({_s(a.get('ActionStatus'))})", actId=aid)
        elif f == "Title" and not has(old) and has(v):
            x.log("조치", f"조치 등록 — {_s(a.get('Category'))}: {v}", actId=aid)
        if len(c.get("Log") or []) > n0:
            x.touch(c)
    x.touch(a)
    return x.finish(Done())


def del_act(db: Db, aid: str, now: str | None = None) -> Done:
    """조치 지우기 — 내용이 있던 조치는 RCA 이력에 남김 (지우기 전에 물음은 화면에서)."""
    a0 = db.by_id("actions", aid)
    if not a0:
        return Done()
    x = _Ctx(db, a0.get("CaseId"), now, None)
    a = x.act(aid)
    if truthy(a.get("Title")) and x.c:
        x.log("조치", f"조치 삭제 — {_s(a.get('Category'))}: {_s(a.get('Title'))}", actId=aid)
        x.touch(x.c)
    x.removed.append(("actions", aid))
    return x.finish(Done())


def ct_edit(db: Db, cid: str, fn: Callable[[list], object], now: str | None = None) -> Done:
    """봉쇄 표 고치기 (v6 czCtEdit — 바꾸면 바로 저장). fn 이 줄 목록을 고침."""
    x = _Ctx(db, cid, now, None)
    if not x.c:
        return Done()
    rows = K.cz_ct_own(x.c)
    fn(rows)
    x.c["Contain"] = rows
    x.touch(x.c)
    return x.finish(Done())


def ct_set(i: int, k: str, v):
    def f(rows):
        if 0 <= i < len(rows):
            rows[i][k] = v
    return f


def ct_del(i: int):
    def f(rows):
        if 0 <= i < len(rows):
            rows.pop(i)
    return f


def ct_add(rows):
    rows.append(K.ct_row({}))


def bump(db: Db, cid: str, now: str | None = None) -> Done:
    """2일 뒤 다시 보기 — 재확인일 = 오늘 + 2일 (목표 종결일은 그대로)."""
    x = _Ctx(db, cid, now, None)
    if not x.c:
        return Done()
    x.c["RecheckDate"] = add_days(db.today, 2)
    x.touch(x.c)
    return x.finish(Done(toast=f"재확인일을 {x.c['RecheckDate']}로 옮겼습니다. 목표 종결일은 그대로입니다."))


def esc_acts(db: Db, cid: str, now: str | None = None, new_id: Callable[[], str] | None = None) -> Done:
    """'수입검사기준 개정 · 검사 강화 조치 등록' (원인분석 탭, 유출 분석 대상) — 유출대책 · 문서개정 조치 2건."""
    x = _Ctx(db, cid, now, new_id)
    c = x.c
    if not c:
        return Done()
    p = next((q for q in x.colls["parts"] if q.get("id") == c.get("PartId")), None) if truthy(c.get("PartId")) else None
    pn = _s(p.get("partNo")) if p else ""
    _new_act(x, CaseId=cid, Category="유출대책", Title=f"수입검사기준서 개정 — {pn} 검사 항목 · 샘플링 · 측정 방법 재검토", DueDate=add_days(db.today, 14))
    _new_act(x, CaseId=cid, Category="문서개정", Title=f"한도견본 · 검사원 교육 · 유사 부품 수평전개 — {pn}", DueDate=add_days(db.today, 21))
    x.touch(c)
    return x.finish(Done(tab="actions", toast="유출 대책 2건을 조치에 추가했습니다."))
