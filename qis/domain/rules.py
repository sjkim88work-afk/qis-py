"""업무 판정 규칙 — v6.1 records/03-judgement.js · 03b-verify.js · ncr/17d · 17e 에서 옮김.

함수 이름은 v6 이름을 파이썬 식으로 바꾼 것 (sevOf → sev_of). 결과 모양(dict 의 키)도 v6 과 같다.
결과가 v6 과 같은지는 tests/test_rules_golden.py 가 확인한다. 규칙을 고치면 골든도 함께 다시 만든다.
"""
from __future__ import annotations

from .js import add_days, diff_days, js_round, js_trim, num, or_, s, truthy
from .model import Db, type_days

# ---- 심각도 ----
RESP = {"A": "8D 보고서", "B": "간이 대책서", "C": "단순 통보"}
ESC_JUDGE = ["샘플링 한계", "검사 항목 아님", "검사 누락·오판정"]
RULES_FROM = "2026-11-22"
ICA_NONE = "불필요(기록만)"
ICA_LV = ["8D", "간이 대책", ICA_NONE]
ICA_KEYS = ["d1", "d2", "d3", "d4", "d5", "d6", "d7", "d8"]

import re as _re

_ST4 = _re.compile("고객|필드|클레임")
_ST3 = _re.compile("출하")
_ST2 = _re.compile("공정|라인|조립")


def stage_of(src) -> int:
    """유출 단계: 1 수입검사 · 2 공정 · 3 출하 · 4 고객."""
    t = s(src) if truthy(src) else ""
    return 4 if _ST4.search(t) else 3 if _ST3.search(t) else 2 if _ST2.search(t) else 1


def esc_ask(d: dict) -> bool:
    """수입검사 뒤 단계에서 찾은 협력사 · 공동 귀책 → 수입검사 검출 판정 대상."""
    return bool(d) and stage_of(d.get("source")) >= 2 and or_(d.get("resp"), "협력사") in ("협력사", "공동")


def impact_auto(db: Db, typ) -> int:
    v = (db.settings.get("impactMap") or {}).get(typ) if isinstance(typ, str) else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and 1 <= v <= 4 else 2


def scope_auto(db: Db, d: dict) -> int:
    q, i = num(d.get("qty")), num(d.get("inspQty"))
    if q <= 1:
        return 1
    if q >= db.setting_num("ncrQty") or (truthy(i) and q / i >= 0.1):
        return 3
    return 2


def repeat_info(db: Db, d: dict) -> dict:
    S = db.settings
    if not truthy(d.get("supplierId")) or not truthy(d.get("date")):
        return {"v": 1, "n": 1, "re": False}
    lo = add_days(d["date"], -num(S.get("repeatWindow")))
    groups = db.memo("rep_groups")
    if not groups:
        for x in db.defects:
            if truthy(x.get("date")):
                groups.setdefault((x.get("supplierId"), x.get("type")), []).append(x)
    pool = groups.get((d.get("supplierId"), d.get("type")), [])
    dd = s(d["date"])
    same = [x for x in pool if x.get("id") != d.get("id") and lo <= s(x["date"]) <= dd]
    n = len(same) + 1

    def _hit(c: dict) -> bool:
        if c.get("supplierId") != d.get("supplierId"):
            return False
        ok = ((c.get("verifyResult") == "유효" and truthy(c.get("verifyDate")) and s(c["verifyDate"]) < dd)
              or (c.get("validity") == "적정" and truthy(c.get("approvedDate")) and s(c["approvedDate"]) < dd))
        ids = c.get("defectIds") or []
        if not ok or d.get("id") in ids:
            return False
        for i in ids:
            x = db.by_id("defects", i)
            if x and x.get("id") != d.get("id") and x.get("type") == d.get("type") and (
                    not truthy(d.get("partNo")) or x.get("partNo") == d.get("partNo")):
                return True
        return False

    by_sup = db.memo("rep_ncrs")              # 같은 협력사 NCR 만 봄 (_hit 은 다른 협력사면 늘 False) — 큰 DB 에서 빠르게
    if not by_sup:
        by_sup["__all"] = True
        for c in db.ncrs:
            try:
                by_sup.setdefault(("s", c.get("supplierId")), []).append(c)
            except TypeError:                  # 글이 아닌 값 (목록 등) — 이때는 모두 봄
                by_sup["__odd"] = True
    try:
        pool_n = db.ncrs if by_sup.get("__odd") else by_sup.get(("s", d.get("supplierId")), [])
    except TypeError:
        pool_n = db.ncrs
    re_ = _redo(db, d, dd, pool_n, _hit)
    v = 4 if re_ else 3 if n >= num(S.get("ncrRepeat")) else 2 if n == 2 else 1
    return {"v": v, "n": n, "re": re_}


def _redo(db: Db, d: dict, dd: str, pool_n: list, hit) -> bool:
    """대책 후 재발 = any(hit(c) for c in pool_n) 와 같은 답 — 협력사 NCR 마다 연결 불량의 유형으로 찾아 둔 표로 봄.
    (불량마다 협력사 NCR 을 모두 훑으면 데이터가 늘수록 제곱으로 느려짐.) 모양이 이상한 NCR 은 hit 으로 하나씩."""
    if not pool_n:
        return False
    if pool_n is db.ncrs:                        # 협력사로 나누지 못한 경우 (모든 NCR) — 원래대로
        return any(hit(c) for c in pool_n)
    idx = db.memo("rep_redo")
    key = id(pool_n)
    t = idx.get(key)
    if t is None:
        by_type, odd = {}, []
        for c in pool_n:
            ids = c.get("defectIds") or []
            if not isinstance(ids, list):
                odd.append(c)
                continue
            ds = []
            if c.get("verifyResult") == "유효" and truthy(c.get("verifyDate")):
                ds.append(s(c["verifyDate"]))
            if c.get("validity") == "적정" and truthy(c.get("approvedDate")):
                ds.append(s(c["approvedDate"]))
            if not ds:
                continue                         # 효과 확인이 없는 NCR — 어느 불량에도 재발이 아님
            thr = min(ds)
            for i in ids:
                x = db.by_id("defects", i)
                if not x:
                    continue
                try:
                    by_type.setdefault(x.get("type"), []).append((thr, x.get("id"), x.get("partNo"), ids))
                except TypeError:                # 유형이 글이 아님 — 하나씩
                    odd.append(c)
                    break
        t = idx[key] = (pool_n, by_type, odd)    # pool_n 을 쥐어 둠 — id 가 다른 목록에 다시 쓰이지 않게
    _, by_type, odd = t
    did, pn = d.get("id"), d.get("partNo")
    try:
        cand = by_type.get(d.get("type"), ())
    except TypeError:
        return any(hit(c) for c in pool_n)
    for thr, xid, xpn, ids in cand:
        if thr < dd and xid != did and (not truthy(pn) or xpn == pn) and did not in ids:
            return True
    return any(hit(c) for c in odd)


def sev_calc(db: Db, d: dict) -> dict:
    sv = d.get("sev") if truthy(d.get("sev")) else {}
    rp = repeat_info(db, d)
    f = {"impact": or_(sv.get("impact"), impact_auto(db, d.get("type"))), "stage": stage_of(d.get("source")),
         "scope": or_(sv.get("scope"), scope_auto(db, d)), "repeat": rp["v"]}
    score = f["impact"] + f["stage"] + f["scope"] + f["repeat"]
    forced = []
    if truthy(sv.get("special")):
        forced.append("특별특성(CC/SC)")
    if f["stage"] == 4:
        forced.append("고객 클레임")
    if rp["re"]:
        forced.append("대책 후 재발")
    if f["impact"] == 4:
        forced.append("안전·법규·기능 상실")
    auto = "A" if forced else "A" if score >= db.setting_num("sevA") else "B" if score >= db.setting_num("sevB") else "C"
    return {"f": f, "score": score, "forced": forced, "auto": auto, "rp": rp}


def sev_of(db: Db, d: dict) -> dict:
    """심각도. 완료됐거나 NCR 이 발행된 불량은 그 시점 등급(sevLock)을 씀."""
    memo = db.memo("sev")
    key = id(d)
    if key in memo:
        return memo[key]
    sv = d.get("sev") if truthy(d.get("sev")) else {}
    lk = d.get("sevLock")
    if truthy(lk) and truthy(lk.get("f")):
        c = {**lk, "rp": {"v": lk["f"].get("repeat"), "n": or_(lk.get("rn"), 1),
                          "re": "대책 후 재발" in (lk.get("forced") or [])}}
    else:
        c = sev_calc(db, d)
    grade = sv.get("override") if sv.get("override") in ("A", "B", "C") else c.get("auto")
    r = {"f": c.get("f"), "score": c.get("score"), "forced": c.get("forced") or [], "auto": c.get("auto"), "grade": grade,
         "overridden": grade != c.get("auto"), "reason": or_(sv.get("reason"), ""), "resp": RESP.get(grade), "rp": c.get("rp"),
         "locked": truthy(lk)}
    memo[key] = r
    return r


def ncr_reasons(db: Db, d: dict) -> list[str]:
    r = d.get("resp")
    if truthy(d.get("closed")) or (truthy(r) and r not in ("협력사", "공동")):
        return []
    v = sev_of(db, d)
    if v["grade"] == "C":
        return []
    extra = " · " + ", ".join(v["forced"]) if v["forced"] else ""
    return [f"심각도 {v['grade']} ({v['score']}점{extra}) → {v['resp']}"]


# ---- 유효성 검증 (공통) ----
def vf_ok(r) -> bool:
    return r == "유효"


def vf_ng(r) -> bool:
    return (s(r) if truthy(r) else "").startswith("무효")


def vf_info(db: Db, v: dict | None) -> dict | None:
    if not v:
        return None
    if truthy(v.get("verifyDate")) and vf_ok(v.get("verifyResult")):
        return {"k": "ok", "label": "검증 완료", "cls": "ok"}
    if truthy(v.get("verifyDate")) and vf_ng(v.get("verifyResult")):
        return {"k": "ng", "label": "재발(검증 무효)", "cls": "bad"}
    if not truthy(v.get("verifyDue")):
        return {"k": "wait", "label": "검증 대기", "cls": "mut"}
    x = diff_days(db.today, v["verifyDue"])
    if x < 0:
        return {"k": "late", "label": f"검증 지연 D+{-x}", "cls": "bad"}
    return {"k": "wait", "label": f"검증 대기 D-{x}", "cls": "warn" if x <= 3 else "mut"}


def vf_ng_count(v: dict | None) -> int:
    if not v:
        return 0
    return (1 if vf_ng(v.get("verifyResult")) else 0) + sum(1 for h in (v.get("verifyHist") or []) if vf_ng(h.get("result")))


# ---- NCR ----
def ncr_notified(n: dict) -> bool:
    return (truthy(n.get("notifyDate")) or truthy(n.get("replyDate")) or truthy(n.get("d3Date"))
            or n.get("validity") == "적정" or truthy(n.get("verifyDate")))


NOTIFY_GRACE = 1


def notify_late(db: Db, n: dict) -> bool:
    return (not ncr_notified(n)) and truthy(n.get("issueDate")) and db.today > add_days(n["issueDate"], NOTIFY_GRACE)


FORCED = "강제 종결"


def ncr_flow(n: dict) -> str:
    """강제 종결을 보지 않은 원래 단계 (v6.1 ncrStatus)."""
    if truthy(n.get("verifyDate")) and vf_ok(n.get("verifyResult")):
        return "종결"
    if truthy(n.get("verifyDate")) and vf_ng(n.get("verifyResult")):
        return "검증 무효"
    if not ncr_notified(n):
        return "미통보"
    if n.get("reqType") == "단순 통보":
        return "종결"
    if n.get("validity") == "적정":
        return "승인(검증대기)"
    if truthy(n.get("replyDate")):
        return "보완요청" if n.get("validity") == "보완요청" and not truthy(n.get("resubPending")) else "대책서 검토"
    if truthy(n.get("requestDate")):
        return "대책요청"
    return "발행"


def ncr_forced(n: dict) -> bool:
    """협력사 대응이 끝나지 않은 채 강제 종결한 NCR (v6.1 에 없는 규칙, 2026-12-27). 뒤에 '유효'로 검증하면 보통 종결로 봄."""
    return truthy(n.get("forceClose")) and ncr_flow(n) != "종결"


def ncr_status(n: dict) -> str:
    """판정에 쓰는 상태. 강제 종결도 '종결' — 화면에 보일 글은 ncr_label."""
    return "종결" if truthy(n.get("forceClose")) else ncr_flow(n)


def ncr_label(n: dict) -> str:
    """화면에 보일 상태 — 강제 종결을 보통 종결과 나눠 보임."""
    return FORCED if ncr_forced(n) else ncr_status(n)


def ncr_no_reply(db: Db, n: dict) -> bool:
    """대책서 미회신 — 회신 기한이 지났거나, 회신을 받지 못한 채 강제 종결한 NCR."""
    if n.get("reqType") == "단순 통보" or not ncr_notified(n) or truthy(n.get("replyDate")):
        return False
    return ncr_forced(n) or (truthy(n.get("dueDate")) and db.today > s(n["dueDate"]))


def ncr_close_date(n: dict) -> str:
    if ncr_status(n) != "종결":
        return ""
    if ncr_forced(n):
        return s(or_(n["forceClose"].get("date"), ""))
    return or_(n.get("verifyDate"), or_(n.get("notifyDate"), n.get("issueDate"), "") if n.get("reqType") == "단순 통보" else "")


def verify_info(db: Db, n: dict | None) -> dict | None:
    if not n:
        return None
    if n.get("reqType") == "단순 통보" and not truthy(n.get("verifyDate")):
        return None
    return vf_info(db, n)


def far_state(db: Db, n: dict) -> str:
    f = n.get("far") if n else None
    if not (truthy(f) and truthy(f.get("reqDate"))):
        return ""
    if truthy(f.get("replyDate")):
        return "재분석 요청" if f.get("review") == "재분석 요청" else "회신"
    return "지연" if truthy(f.get("due")) and db.today > s(f["due"]) else "요청"


# 대책서 평가 (ncr/17d-ncr-tabs-eval.js)
EVAL_ITEMS = [   # k · 항목 · 배점 · 점검 기준 · 필수 (미흡이면 총점과 관계없이 반려) — v6 과 같은 글
    {"k": "d1", "t": "D1 팀 구성", "w": 5, "c": ["품질·생산·기술 등 다기능팀 구성", "팀 리더(책임자)와 역할 명시"]},
    {"k": "d2", "t": "D2 문제 기술", "w": 10, "c": ["5W2H로 현상 기술 (언제·어디서·무엇·얼마나)", "불량 수량·LOT·발생 범위 정량화", "당사 통보 내용과 일치"]},
    {"k": "d3", "t": "D3 임시조치", "w": 15, "c": ["의심 재고 전수 선별 (공장·창고·운송·당사)", "선별 기준과 결과 수량(OK/NG) 제시", "선별품 식별 표시, 24시간 내 착수"],
     "must": 1},
    {"k": "d4", "t": "D4 근본원인", "w": 25, "c": ["발생원인과 유출원인을 각각 규명", "5Why·특성요인도 등 분석 근거 제시", "재현시험·측정 데이터로 원인 검증"],
     "must": 1},
    {"k": "d5", "t": "D5 영구대책", "w": 15, "c": ["원인별 대책이 1:1로 대응 (발생·유출 각각)", "일시 대책(교육·주의)이 아닌 구조적 대책", "대책별 담당자·완료일 명시"]},
    {"k": "d6", "t": "D6 실행·효과 확인", "w": 15, "c": ["대책 적용일·적용 LOT 명시", "효과 검증 데이터 (전후 비교·Cpk·검사 결과)", "사진·성적서 등 증빙 첨부"]},
    {"k": "d7", "t": "D7 재발방지", "w": 10, "c": ["PFMEA·관리계획서·작업표준서 개정 증빙", "유사 품목·라인 수평전개"]},
    {"k": "d8", "t": "D8 종결·기한 준수", "w": 5, "c": ["회신 기한 내 제출", "작성·승인 서명 완료"]},
]
EVAL_SIMPLE = [
    {"k": "s1", "t": "원인 규명", "w": 35, "c": ["발생원인과 유출원인 명시", "원인의 근거(데이터·확인 결과) 제시"], "must": 1},
    {"k": "s2", "t": "대책 내용", "w": 30, "c": ["원인에 대응하는 대책", "교육·주의 수준이 아닌 실질적 대책"], "must": 1},
    {"k": "s3", "t": "적용 일정", "w": 15, "c": ["대책 적용일·적용 LOT 명시", "작업표준 등 반영 여부"]},
    {"k": "s4", "t": "효과 확인", "w": 20, "c": ["적용 후 검사 결과·사진 등 증빙", "회신 기한 준수"]},
]
EV_LV = [(0, "✕", "미흡"), (0.5, "△", "부분"), (1, "○", "충족")]     # 평가 값 · 기호 · 이름
VD_CLS = {"승인": "ok", "보완요청": "warn", "반려": "bad"}


def ev_items(e: dict | None) -> list[dict]:
    return EVAL_SIMPLE if e and e.get("type") == "간이 대책서" else EVAL_ITEMS


def _sc(e: dict) -> dict:
    sc = e.get("sc")
    return sc if isinstance(sc, dict) else {}


def eval_score(e: dict) -> int:
    sc = _sc(e)
    return js_round(sum((sc[it["k"]] * it["w"]) if sc.get(it["k"]) is not None else 0 for it in ev_items(e)))


def eval_done(e: dict) -> bool:
    sc = _sc(e)
    return truthy(e.get("sc")) and all(sc.get(it["k"]) is not None for it in ev_items(e))


def eval_verdict(db: Db, e: dict) -> str:
    if not eval_done(e):
        return ""
    t, sc = eval_score(e), _sc(e)
    if any(it.get("must") and sc[it["k"]] == 0 for it in ev_items(e)):
        return "반려"
    return "승인" if t >= db.setting_num("evalPass") else "보완요청" if t >= db.setting_num("evalCond") else "반려"


def ncr_rejects(db: Db, n: dict) -> int:
    k = sum(1 for e in (n.get("evals") or []) if eval_done(e) and eval_verdict(db, e) != "승인")
    return k + vf_ng_count(n)


def ncr_esc(db: Db, n: dict) -> bool:
    return ncr_status(n) != "종결" and ncr_rejects(db, n) >= or_(db.setting_num("escCount"), 2)


RESUB_DAYS = 5          # 보완요청한 날부터 다시 받을 때까지 (RCA 의 '보완 회신 확인' 과 같은 5일)


def _last_resub(n: dict) -> str:
    return max((s(or_(x.get("date"), "")) for x in (n.get("resubs") or []) if isinstance(x, dict)), default="")


def resub_due(db: Db, n: dict) -> str:
    """보완 대책서를 다시 받을 기한 (v6.1 에 없음, 2026-12-30). 보완요청이 아니면 ''.
    회신 기한을 보완요청 뒤의 날로 고쳐 두었으면 그 날, 아니면 보완요청한 날 + RESUB_DAYS."""
    if ncr_status(n) != "보완요청":
        return ""
    ev = [s(or_(e.get("date"), "")) for e in (n.get("evals") or []) if isinstance(e, dict) and eval_done(e)]
    base = max(ev[-1] if ev else "", s(or_(n.get("replyDate"), "")), _last_resub(n))
    due = s(or_(n.get("dueDate"), ""))
    return due if due > base else add_days(base, RESUB_DAYS)


def review_due(db: Db, n: dict) -> str:
    """받은 대책서를 우리가 평가할 기한 = 마지막 (재)회신일 + 대책서 승인 기한 (설정). '대책서 검토' 가 아니면 ''."""
    if ncr_status(n) != "대책서 검토":
        return ""
    return add_days(max(s(or_(n.get("replyDate"), "")), _last_resub(n)), or_(num(db.settings.get("approveDays")), 3))


def ncr_flags(db: Db, n: dict) -> dict:
    t, st, info = db.today, ncr_status(n), n.get("reqType") == "단순 통보"
    notified = ncr_notified(n)
    vd = n.get("verifyDue")
    if ncr_forced(n):                 # 강제 종결 — 더 기다릴 기한이 없음
        return dict.fromkeys(("requestLate", "d3Late", "replyLate", "verifyLate", "verifySoon", "farLate", "rework"), False)
    return {
        "requestLate": notify_late(db, n),
        "d3Late": (not info) and notified and truthy(n.get("d3Due")) and not truthy(n.get("d3Date"))
                  and not truthy(n.get("replyDate")) and t > s(n["d3Due"]),
        "replyLate": (not info) and notified and truthy(n.get("requestDate")) and not truthy(n.get("replyDate"))
                     and truthy(n.get("dueDate")) and t > s(n["dueDate"]),
        "verifyLate": st == "승인(검증대기)" and truthy(vd) and t > s(vd),
        "verifySoon": st == "승인(검증대기)" and truthy(vd) and t <= s(vd) and diff_days(t, vd) <= 3,
        "farLate": far_state(db, n) == "지연",
        "rework": st == "검증 무효",
    }


def ncr_type_days(db: Db, t) -> int:
    return type_days(t, db.settings)


# ---- 귀책 조사 (FAR) · 사내 대책 ----
def new_rules(d: dict) -> bool:
    return s(or_(d.get("date"), "")) >= RULES_FROM


def ntf_due(db: Db, d: dict) -> str:
    return add_days(d.get("date"), or_(db.setting_num("ntfDays"), 30))


def inv_info(db: Db, d: dict) -> dict:
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    if not truthy(iv.get("farReq")):
        return {"k": "pre", "label": "귀책 조사 (FAR 요청 전)", "cls": "warn"}
    if not truthy(iv.get("farRecv")):
        again = truthy(iv.get("farRounds"))              # 재요청한 건 (v6.1 에 없음 — far.rounds)
        if not truthy(iv.get("farDue")):
            return {"k": "far", "label": "FAR 회신 대기", "cls": "inf"}
        x = diff_days(db.today, iv["farDue"])
        if again:
            return ({"k": "far", "label": f"FAR 재회신 지연 D+{-x}", "cls": "bad", "late": True} if x < 0
                    else {"k": "far", "label": f"FAR 재회신 대기 D-{x}", "cls": "inf"})
        if x < 0:
            return {"k": "far", "label": f"FAR 회신 지연 D+{-x}", "cls": "bad", "late": True}
        return {"k": "far", "label": f"FAR 회신 대기 D-{x}", "cls": "inf"}
    return {"k": "judge", "label": "귀책 판정 대기", "cls": "inf"}


def inv_open(db: Db, d: dict) -> bool:
    inv = d.get("inv")
    return (not truthy(d.get("ncrId")) and not truthy(d.get("closed")) and d.get("resp") == "미정"
            and not (truthy(inv) and truthy(inv.get("verdict")))
            and not (truthy(d.get("doneDate")) and not truthy(inv) and (sev_of(db, d)["grade"] == "C" or not new_rules(d))))


def ica_level_auto(db: Db, d: dict) -> str:
    g = sev_of(db, d)["grade"]
    return "8D" if g == "A" else "간이 대책" if g == "B" else ICA_NONE


def ica_level(db: Db, d: dict) -> str:
    c = d.get("ica")
    return c["level"] if truthy(c) and c.get("level") in ICA_LV else ica_level_auto(db, d)


def ica_started(c) -> bool:
    return truthy(c) and any(js_trim(s(or_(c.get(k), ""))) for k in ICA_KEYS)


def ica_verify(db: Db, d: dict) -> dict | None:
    c = d.get("ica") if d else None
    return vf_info(db, c) if truthy(c) and truthy(c.get("doneDate")) else None


def def_case(db: Db, d: dict) -> dict | None:
    return db.by_id("cases", d["caseId"]) if d and truthy(d.get("caseId")) else None


def ica_need(db: Db, d: dict) -> bool:
    return (not truthy(d.get("closed")) and ica_level(db, d) != ICA_NONE and not def_case(db, d)
            and ((d.get("resp") == "사내" and not truthy(d.get("ncrId"))) or (d.get("resp") == "공동" and new_rules(d))))


# ---- 불량 단계 ----
def _ncr_of(db: Db, d: dict) -> dict | None:
    if not truthy(d.get("ncrId")):
        return None
    try:
        return db.by_id("ncrs", d["ncrId"])   # 같은 id 가 둘이면 앞의 것 (next 와 같음)
    except TypeError:
        return next((x for x in db.ncrs if x.get("id") == d["ncrId"]), None)


def def_stage0(db: Db, d: dict) -> dict:
    """귀책별 주된 길(NCR · 사내 대책 · RCA · 귀책 조사)의 단계."""
    if truthy(d.get("closed")):
        return {"done": True, "label": "완료(수동)", "cls": "ok"}
    n = _ncr_of(db, d)
    if n:
        st = ncr_status(n)
        if ncr_forced(n):
            return {"done": True, "label": "완료(강제 종결)", "cls": "ok"}
        if st == "검증 무효":
            return {"label": "재발 — 재대책 필요", "cls": "bad"}
        if n.get("reqType") == "단순 통보":
            if ncr_notified(n) and (truthy(d.get("disposition")) or truthy(n.get("verifyDate"))):
                return {"done": True, "label": "완료(통보)", "cls": "ok"}
            return {"label": "처리 대기" if ncr_notified(n) else "NCR 통보 전", "cls": "warn"}
        if st == "종결":
            return {"done": True, "label": "완료(검증 종결)", "cls": "ok"}
        if n.get("validity") == "적정":
            return {"done": True, "label": "대책 승인(검증 대기)", "cls": "ok"}
        lab = {"미통보": "NCR 통보 전", "발행": "대책 요청 전", "대책요청": "대책서 대기", "대책서 검토": "대책서 검토",
               "보완요청": "대책서 보완"}.get(st, st)
        return {"label": lab, "cls": "warn" if st == "보완요청" else "inf"}
    if d.get("status") == "완료":
        return {"done": True, "label": "완료", "cls": "ok"}
    if not truthy(d.get("disposition")):
        return {"label": "처리 대기", "cls": "warn"}
    r = or_(d.get("resp"), "협력사")
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    if r == "미정":
        if iv.get("verdict") == "원인 불명":
            return {"done": True, "label": "완료(원인 불명)", "cls": "ok"}
        if truthy(d.get("doneDate")) and not truthy(d.get("inv")) and (sev_of(db, d)["grade"] == "C" or not new_rules(d)):
            return {"done": True, "label": "완료", "cls": "ok"}
        ii = inv_info(db, d)
        return {"label": ii["label"], "cls": ii["cls"]}
    cs = def_case(db, d)
    if r == "사내" and cs:
        return ({"done": True, "label": "완료(RCA 종결)", "cls": "ok"} if cs.get("Status") == "종결"
                else {"label": f"RCA {cs.get('Stage')}", "cls": "inf"})
    if r == "사내":
        lv = ica_level(db, d)
        if lv != ICA_NONE:
            c = d.get("ica") if truthy(d.get("ica")) else {}
            if truthy(c.get("doneDate")):
                v = ica_verify(db, d)
                return ({"label": "재발 — 재대책 필요", "cls": "bad"} if v and v["k"] == "ng"
                        else {"done": True, "label": "완료(사내 대책)", "cls": "ok"})
            return ({"label": f"사내 {lv} 진행", "cls": "inf"} if ica_started(c) else {"label": f"사내 {lv} 필요", "cls": "bad"})
    if r == "공동" and (iv.get("share") == "" or iv.get("share") is None):
        return {"label": "공동 귀책 — 분담 협의", "cls": "warn"}
    g = sev_of(db, d)["grade"]
    if g != "C" and r in ("협력사", "공동"):
        return {"label": "NCR 발행 필요 (협력사 몫)" if r == "공동" else "NCR 발행 필요", "cls": "bad"}
    if truthy(d.get("doneDate")):
        return {"done": True, "label": "완료", "cls": "ok"}
    return {"label": "처리 중", "cls": "warn"}


def in_house_left(db: Db, d: dict) -> dict | None:
    """NCR 쪽(또는 처리)이 끝난 불량에 남은 사내 일. 없으면 None."""
    r = or_(d.get("resp"), "협력사")
    cs = def_case(db, d)
    if r == "공동":
        if cs:
            if cs.get("Status") != "종결":
                return {"label": f"사내 몫 — RCA {cs.get('Stage')}", "cls": "inf"}
        else:
            lv = ica_level(db, d)
            c = d.get("ica") if truthy(d.get("ica")) else {}
            if lv != ICA_NONE:
                if not truthy(c.get("doneDate")):
                    return ({"label": f"사내 몫 — {lv} 진행", "cls": "inf"} if ica_started(c)
                            else {"label": f"사내 몫 — {lv} 필요", "cls": "bad"})
                v = ica_verify(db, d)
                if v and v["k"] == "ng":
                    return {"label": "재발 — 재대책 필요 (사내 몫)", "cls": "bad"}
    if esc_ask(d) and sev_of(db, d)["grade"] != "C":
        if not truthy(d.get("escJudge")):
            return {"label": "수입검사 검출 판정 필요", "cls": "warn"}
        if d.get("escJudge") != "샘플링 한계":
            n = _ncr_of(db, d)
            c2 = cs or (db.by_id("cases", n["caseId"]) if n and truthy(n.get("caseId")) else None)
            if not c2:
                return {"label": "유출 원인 분석 필요 (사내 RCA)", "cls": "bad"}
            if c2.get("Status") != "종결":
                return {"label": f"유출 RCA {c2.get('Stage')}", "cls": "inf"}
    return None


def def_stage(db: Db, d: dict) -> dict:
    """불량 단계. 주된 길이 끝났어도 남은 사내 일이 있으면 끝나지 않은 것으로 봄 (2026-11-22 이후 불량)."""
    st = def_stage0(db, d)
    if st.get("done") and not truthy(d.get("closed")) and new_rules(d):
        left = in_house_left(db, d)
        if left:
            return left
    return st


def is_done(db: Db, d: dict) -> bool:
    return bool(def_stage(db, d).get("done"))
