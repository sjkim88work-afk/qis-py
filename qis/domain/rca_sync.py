"""RCA 사건을 연결 불량 · NCR 에 맞춤 — v6.1 rca/27d-rca-actions.js 의 czSyncCase · CZ_NCR_FLOW.

v6 은 저장할 때마다(save → czSyncAll) 모든 RCA 사건을 맞춘다:
  · 연결 불량의 수량 합계(DefectQty) · 처분(Disposition)
  · 원인분석 뒤 단계인데 RCA 범위가 비었으면 채움(RcaScope)
  · FAR 대응 사건의 FAR 발행일(FARIssueDate)
  · 연결 NCR 상태가 바뀌면 공 · 다음 행동 · 재확인일, 원인(CauseOccur) · 검증 결과
"""
from __future__ import annotations

from . import rules as R
from .far import inv_far_src
from .js import add_days, has, js_str, js_trim, num, truthy

CZ_STAGES = ["접수", "격리", "처분", "원인분석", "대책", "효과검증", "표준화", "종결"]
CZ_DISPOSITION = ["미정", "선별", "재작업", "수리", "특채", "폐기", "반품"]


def _flow(st: str, n: dict, today: str):
    no = js_str(n.get("no"))
    return {
        "미통보": lambda: ["나", "협력사에 NCR 통보 (NCR " + no + ")", today],
        "발행": lambda: ["나", "협력사에 대책 요청 발송 (NCR " + no + ")", today],
        "대책요청": lambda: ["협력사", "협력사 대책서 회신 확인", n.get("dueDate") or add_days(today, 2)],
        "대책서 검토": lambda: ["나", "협력사 대책서 평가 (NCR " + no + ")", today],
        "보완요청": lambda: ["협력사", "대책서 보완 회신 확인", add_days(today, 5)],
        "승인(검증대기)": lambda: ["나", "대책 효과(유효성) 검증 — NCR " + no, n.get("verifyDue") or add_days(today, 14)],
        "종결": lambda: ["나", ("NCR 단순 통보 완료" if n.get("reqType") == "단순 통보" and not truthy(n.get("verifyDate"))
                               else "NCR 유효성 검증 완료") + " — RCA 단계 마무리", today],
        R.FORCED: lambda: ["나", "NCR 강제 종결 — 남은 원인 · 대책을 사내에서 마무리 (NCR " + no + ")", today],
        "검증 무효": lambda: ["나", "유효성 검증 무효 — 재대책 요구 여부 결정", today],
    }.get(st)


def _jsstr(v) -> str:
    """String(v ?? '')."""
    return "" if v is None else js_str(v)


def cz_sync_case(c: dict, defects_by_id, ncrs_by_id, today: str, now: str) -> bool:
    """사건 c(고칠 수 있는 사본)를 맞춤. 바뀌었으면 True (updatedAt 새로)."""
    ch = False

    def set_(k, v):
        nonlocal ch
        if _jsstr(c.get(k)) != _jsstr(v):
            c[k] = v
            ch = True

    ds = [d for d in (defects_by_id(i) for i in (c.get("DefectIds") or [])) if d]
    if ds:
        a = 0
        for d in ds:
            a = a + num(d.get("qty"))
        set_("DefectQty", js_str(a))
        dp = list(dict.fromkeys(d.get("disposition") for d in ds if truthy(d.get("disposition"))))
        if len(dp) == 1 and all(truthy(d.get("disposition")) for d in ds) and dp[0] in CZ_DISPOSITION:
            set_("Disposition", dp[0])
    if not has(c.get("RcaScope")) and (CZ_STAGES.index(c["Stage"]) if c.get("Stage") in CZ_STAGES else -1) > 3:
        set_("RcaScope", "없음" if truthy(c.get("NcrId")) else "발생")
    if c.get("Response") == "FAR" and not truthy(c.get("NcrId")):
        fs = inv_far_src(defects_by_id, c.get("DefectIds"))
        if fs:
            set_("FARIssueDate", fs["inv"].get("farReq"))
    n = ncrs_by_id(c["NcrId"]) if truthy(c.get("NcrId")) else None
    if n and c.get("Status") not in ("종결", "취소"):
        st = R.ncr_label(n)
        if c.get("_ncrSt") != st:
            c["_ncrSt"] = st
            ch = True
            f = _flow(st, n, today)
            if f and c.get("Stage") != "종결":
                b, na, rd = f()
                c["Ball"], c["NextAction"], c["RecheckDate"] = b, na, rd
            if st == "대책요청" and c.get("Response") == "FAR" and not has(c.get("FARIssueDate")):
                c["FARIssueDate"] = n.get("requestDate") or ""
        d4 = js_trim(_jsstr(n.get("d4")) if truthy(n.get("d4")) else "")
        if d4 and st in ("승인(검증대기)", "종결", "대책서 검토", "보완요청"):
            tag = "[NCR 대책서] "
            if not has(c.get("CauseOccur")):
                set_("CauseOccur", tag + d4)
            elif str(c["CauseOccur"]).startswith(tag) and c["CauseOccur"] != tag + d4:
                set_("CauseOccur", tag + d4)
        far = n.get("far")
        if truthy(far) and truthy(far.get("reqDate")) and truthy(far.get("replyDate")) and truthy(far.get("summary")) \
                and not has(c.get("CauseOccur")):
            set_("CauseOccur", "[FAR 분석] " + far["summary"])
        if st == "종결" and truthy(n.get("verifyDate")):
            if not has(c.get("VerifyResult")) or c.get("VerifyResult") == "미검증":
                set_("VerifyResult", "합격")
            if not has(c.get("VerifyEnd")) and truthy(n.get("verifyDate")):
                set_("VerifyEnd", n["verifyDate"])
            if not has(c.get("Recurred")):
                set_("Recurred", "없음")
        if st == "검증 무효" and c.get("VerifyResult") != "불합격":
            set_("VerifyResult", "불합격")
    if ch:
        c["updatedAt"] = now
        if not truthy(c.get("createdAt")):
            c["createdAt"] = now
    return ch


def cz_sync_all(colls: dict, today: str, now: str) -> None:
    """v6 czSyncAll 의 사건 부분 (FAR 맞춤은 far.far_sync_all 을 먼저 부름)."""
    dby, nby = {}, {}
    for d in colls.get("defects", []):
        dby.setdefault(d.get("id"), d)
    for n in colls.get("ncrs", []):
        nby.setdefault(n.get("id"), n)
    for c in colls.get("cases", []):
        cz_sync_case(c, dby.get, nby.get, today, now)
    from .qrqc_rca import sync_all            # 순환 import 를 피하려고 여기서
    sync_all(colls, today, now)               # RCA 로 넘긴 신속대응의 항목 상태 (v6 에 없음)
