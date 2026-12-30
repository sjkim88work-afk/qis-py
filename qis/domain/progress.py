"""진행 현황의 건 목록 · 지연 판정 · 정기검사 판정 — v6.1 report/13-progress.js · inspection/12a-insp.js ·
rca/27a-rca-model.js · master/21-bom.js · records/15e-defect-log.js 에서 옮김.

한 건 = 끝나지 않은 NCR · 불량(NCR 없음) · RCA · 정기검사 부품. 대시보드 · 진행 현황 · 주간 보고가 같은 목록과 같은 지연 기준을 쓴다.
"""
from __future__ import annotations

from . import rules as R
from .collate import kcmp_key
from .far import rounds
from .js import add_days, add_months, diff_days, has, js_str, js_trim, locale_num, mkey, num, or_, s, truthy
from .model import Db

SEV_ORD = {"A": 0, "B": 1, "C": 2}
INSP_SOON = 30
INSP_CO = "C/O"
INSP_ST = {"late": ["bad", "지연"], "ng": ["bad", "불합격 · 재검사"], "none": ["warn", "미검사"], "soon": ["warn", "도래"],
           "ok": ["ok", "정상"]}
RCA_DAYS = {"TIER 3": "rcaT3", "TIER 2": "rcaT2", "TIER 1": "rcaT1", "TIER 0": "rcaT0"}
RCA_DAYS_DEF = {"TIER 3": 45, "TIER 2": 30, "TIER 1": 20, "TIER 0": 10}


# ---- 공통 ----
def sup_name(db: Db, sid) -> str:
    sp = next((x for x in db.c["suppliers"] if x.get("id") == sid), None)
    return or_(sp.get("name"), "") if sp else ""


def _defs(db: Db, ids) -> list[dict]:
    return [d for d in (db.by_id("defects", i) for i in (ids or [])) if d]


HAND_CLOSE = True     # 시험: v6.1 골든과 비교할 때는 False (tests/conftest.py 의 v61_rules)


LINKS = True          # 불량 · NCR 의 이력과 주간 · 월간 보고에 신속대응 · 정기검사 · 이슈 · 협력사 심사를 넣음 (v6.1 에 없음). 시험은 v61_rules 에서 끔


FU_RULES = True       # 보완 미회신 · 우리 검토 지연도 지연으로 봄, D3 · 보완 · FAR 도 독촉 (v6.1 에 없음, 2026-12-30). 시험은 v61_rules 에서 끔


def ncr_hand_closed(db: Db, n: dict) -> bool:
    """NCR 은 끝나지 않았지만 묶인 불량을 모두 '수동 종결 (예외)' 로 닫은 건 (v6.1 에 없는 규칙, 2026-12-19).
    이런 NCR 은 진행 현황 · 대시보드의 끝나지 않은 건에서 빼고 끝난 건에 넣는다. 묶인 불량이 없으면 해당 없음."""
    if not HAND_CLOSE:
        return False
    ds = _defs(db, n.get("defectIds"))
    return bool(ds) and all(truthy(d.get("closed")) for d in ds)


def top_grade(db: Db, ds: list[dict]) -> str:
    gs = sorted((R.sev_of(db, d)["grade"] for d in ds), key=lambda g: SEV_ORD.get(g, 9))
    return gs[0] if gs else ""


def def_label(d: dict) -> str:
    fg = or_(d.get("fgName"), d.get("fgNo"))
    return f"{js_str(d.get('date'))} {or_(d.get('partName'), d.get('partNo'), ('[완성품] ' + js_str(fg)) if truthy(fg) else '')}"


# ---- RCA ----
def cz_open(c) -> bool:
    return bool(c) and c.get("Status") not in ("종결", "취소")


def cz_owns(db: Db, o: dict, kind: str) -> bool:
    """RCA 로 관리 중인 불량 · NCR (대시보드 · 진행 현황에서 중복 표시하지 않음)."""
    if not o:
        return False
    if truthy(o.get("caseId")) and cz_open(db.by_id("cases", o["caseId"])):
        return True
    if kind == "defect" and truthy(o.get("ncrId")):
        n = R._ncr_of(db, o)
        if n and truthy(n.get("caseId")) and cz_open(db.by_id("cases", n["caseId"])):
            return True
    return False


def cz_acts(db: Db, c: dict) -> list[dict]:
    """그 RCA 의 조치 (기록 순서). 조치를 RCA 별로 한 번 나눠 둠 — RCA 마다 조치 전체를 훑지 않게."""
    g = db.memo("cz_acts")
    if "__" not in g:
        g["__"] = True
        try:
            for a in db.c["actions"]:
                g.setdefault(("k", a.get("CaseId")), []).append(a)
        except TypeError:                     # 글이 아닌 CaseId — 나눠 두지 않고 하나씩 봄
            g.clear()
            g["__"] = g["__odd"] = True
    if g.get("__odd"):
        return [a for a in db.c["actions"] if a.get("CaseId") == c.get("id")]
    try:
        return list(g.get(("k", c.get("id")), ()))
    except TypeError:
        return [a for a in db.c["actions"] if a.get("CaseId") == c.get("id")]


def cz_target(db: Db, c) -> str:
    if not c:
        return ""
    if has(c.get("TargetClose")):
        return c["TargetClose"]
    if not has(c.get("Created")):
        return ""
    t = c.get("Tier")
    days = or_(num(db.settings.get(RCA_DAYS.get(t))) if t in RCA_DAYS else 0, RCA_DAYS_DEF.get(t), 30)
    return add_days(c["Created"], days)


# ---- 정기검사 ----
def _bom_part_use(db: Db) -> dict[str, set]:
    m = db.memo("bom_use")
    if not m:
        rows = db.bom["rows"]
        for r in rows:
            e = m.setdefault(mkey(r.get("partNo")), set())
            if truthy(r.get("fgNo")) and mkey(r["fgNo"]) != mkey(r.get("partNo")):
                e.add(r["fgNo"])
        m[None] = set()  # 비어 있지 않게 (다시 만들지 않음)
    return m


def _bom_fg_rows(db: Db, fg) -> list:
    """그 완제품의 BOM 줄 (원래 순서). 완제품별로 한 번 나눠 둠 — 부품마다 BOM 전체를 훑지 않게 (기준정보가 많으면 메뉴마다 몇 초 걸렸음)."""
    m = db.memo("bom_fg_rows")
    if "__" not in m:
        m["__"] = True
        try:
            for r in db.bom["rows"]:
                m.setdefault(("k", r.get("fgNo")), []).append(r)
        except TypeError:                     # 글이 아닌 완제품 번호 — 나누지 않고 하나씩
            m.clear()
            m["__"] = m["__odd"] = True
    if m.get("__odd"):
        return [r for r in db.bom["rows"] if r.get("fgNo") == fg]
    try:
        return m.get(("k", fg), [])
    except TypeError:
        return [r for r in db.bom["rows"] if r.get("fgNo") == fg]


def bom_fg_model(db: Db, fg) -> str:
    memo = db.memo("bom_fg_model")
    try:
        if fg in memo:
            return memo[fg]
    except TypeError:
        memo = None
    meta = db.bom["fg"].get(fg) if isinstance(db.bom["fg"].get(fg), dict) else {}
    rs = sorted(_bom_fg_rows(db, fg), key=lambda r: num(r.get("seq")))
    v = or_(meta.get("model"), next((r["model"] for r in rs if truthy(r.get("model"))), ""))
    if memo is not None:
        memo[fg] = v
    return v


def _natkey(v):
    """차종 같은 이름의 순서 — v6 kcmp = localeCompare(…, 'ko', {numeric, sensitivity: 'base'}) 와 같음 (qis/domain/collate.py)."""
    return kcmp_key(v)


def insp_models_of(db: Db, p: dict) -> list[str]:
    memo = db.memo("insp_models")             # 부품마다 한 번 (기록을 바꾸면 changed() 가 비움)
    hit = memo.get(id(p))
    if hit is not None and hit[0] is p:
        return list(hit[1])
    out = _insp_models_of(db, p)
    memo[id(p)] = (p, out)
    return list(out)


def _insp_models_of(db: Db, p: dict) -> list[str]:
    ms = set()
    if truthy(p.get("model")) and p["model"] != INSP_CO:
        ms.add(p["model"])
    for fg in _bom_part_use(db).get(mkey(p.get("partNo")), set()):
        m = bom_fg_model(db, fg)
        if truthy(m) and m != INSP_CO:
            ms.add(m)
    return sorted(ms, key=_natkey)


def insp_cycle_of(db: Db, p: dict):
    if num(p.get("inspCycle")) > 0:
        return num(p["inspCycle"])
    c = db.settings.get("inspCycles") if isinstance(db.settings.get("inspCycles"), dict) else {}
    vals = [num(c.get(m)) for m in insp_models_of(db, p)]
    vals = [v for v in vals if v > 0]
    return min(vals) if vals else 0


def insp_model_label(db: Db, p: dict) -> str:
    ms = insp_models_of(db, p)
    co = p.get("model") == INSP_CO or len(ms) > 1
    return ("공용 " if co else "") + (" · ".join(ms) or ("(쓰는 차종 없음)" if p.get("model") == INSP_CO else "차종 미정"))


def insp_of(db: Db, part_no) -> list[dict]:
    m = db.memo("insp_of")                    # 품번별로 한 번 나눠 둠 (부품마다 정기검사 기록 전체를 훑지 않게)
    if "__" not in m:
        m["__"] = True
        try:
            for r in db.c["inspections"]:
                m.setdefault(("k", r.get("partNo")), []).append(r)
        except TypeError:
            m.clear()
            m["__"] = m["__odd"] = True
    try:
        rs = list(m.get(("k", part_no), [])) if not m.get("__odd") else None
    except TypeError:
        rs = None
    if rs is None:
        rs = [r for r in db.c["inspections"] if r.get("partNo") == part_no]
    rs.sort(key=lambda r: s(r.get("createdAt")), reverse=True)
    rs.sort(key=lambda r: s(or_(r.get("date"), "")), reverse=True)
    return rs


def insp_targets(db: Db) -> list[dict]:
    return sorted((p for p in db.c["parts"] if insp_cycle_of(db, p) > 0), key=lambda p: s(or_(p.get("partNo"), "")))


def insp_last(db: Db, p: dict):
    rs = insp_of(db, p.get("partNo"))
    return rs[0] if rs else None


def insp_due(db: Db, p: dict) -> str:
    last = insp_last(db, p)
    return add_months(last["date"], insp_cycle_of(db, p)) if last and truthy(last.get("date")) else db.today


def insp_state(db: Db, p: dict) -> str:
    """late(예정일 지남) · ng(최근 불합격) · none(기록 없음) · soon(30일 안) · ok."""
    last, due, t = insp_last(db, p), insp_due(db, p), db.today
    if not last:
        return "none"
    if last.get("result") == "불합격":
        return "ng"
    if due < t:
        return "late"
    if diff_days(t, due) <= INSP_SOON:
        return "soon"
    return "ok"


def _insp_ncr_of(db: Db, r):
    d = db.by_id("defects", r["defectId"]) if r and truthy(r.get("defectId")) else None
    if not d:
        return None
    return R._ncr_of(db, d) or next((n for n in db.ncrs if d.get("id") in (n.get("defectIds") or [])), None)


def insp_next(db: Db, p: dict) -> dict:
    last = insp_last(db, p)
    if not last or last.get("result") != "불합격":
        return {"next": "정기검사", "nextDate": insp_due(db, p)}
    n = _insp_ncr_of(db, last)
    v = (n and R.ncr_status(n) != "종결" and or_(n.get("verifyDue"), n.get("dueDate"))) or None
    return {"next": "재검사", "nextDate": v if truthy(v) else last.get("date")}


# ---- 마지막 진행일 (기록 · 자동 기록 중 가장 늦은 날) ----
def _auto_dates(db: Db, d: dict | None, n: dict | None) -> list:
    out = []
    if d:
        iv = d.get("inv") if truthy(d.get("inv")) else {}
        ic = d.get("ica") if truthy(d.get("ica")) else {}
        if truthy(iv.get("farReq")):
            out.append(iv["farReq"])
        if truthy(iv.get("farRecv")):
            out.append(iv["farRecv"])
        if truthy(iv.get("farRounds")):                 # 재요청한 건 — 지난 회차의 날짜도
            out += [r[k] for r in rounds(iv) for k in ("req", "recv") if r.get(k)]
        if truthy(iv.get("verdict")):
            out.append(iv.get("verdictDate"))
        out += [ic.get("doneDate"), ic.get("verifyDate")]
        cl = d.get("closed")
        if truthy(cl):
            out.append(cl.get("date") if isinstance(cl, dict) else None)
        if truthy(d.get("doneDate")) and not truthy(d.get("ncrId")):
            out.append(d["doneDate"])
        out.append(d.get("date"))
        c = d.get("claim")
        if truthy(c):
            out += [c.get("reqDate"), c.get("agreeDate")]
            rv = c.get("recvs") if isinstance(c.get("recvs"), list) else []
            out += [x.get("date") for x in rv] if rv else [c.get("recvDate")]
    if n:
        out += [n.get("issueDate"), n.get("notifyDate")]
        if n.get("reqType") != "단순 통보":
            out += [n.get("requestDate"), n.get("d3Date"), n.get("replyDate")]
            out += [x.get("date") for x in (n.get("resubs") or [])]
        out += [e.get("date") for e in (n.get("evals") or []) if R.eval_done(e)]
        out += [n.get("approvedDate"), n.get("verifyDate")]
        out += [y for x in [*(n.get("forceHist") or []), n.get("forceClose") or {}] for y in (x.get("date"), x.get("cancelDate"))]
        f = n.get("far")
        if truthy(f) and truthy(f.get("reqDate")):
            out += [f["reqDate"], f.get("shipDate"), f.get("replyDate")]
    return [x for x in out if truthy(x)]


def _log_dates(o: dict) -> list:
    return [l.get("date") for l in (o.get("logs") or [])]


def case_last(db: Db, kind: str, o: dict) -> str:
    if kind == "defect":
        n = R._ncr_of(db, o)
        ds = _log_dates(o) + _auto_dates(db, o, None) + ((_auto_dates(db, None, n) + _log_dates(n)) if n else [])
    else:
        ds = _log_dates(o) + _auto_dates(db, None, o)
        for d in _defs(db, o.get("defectIds")):
            ds += _auto_dates(db, d, None) + _log_dates(d)
    a = ""
    for x in ds:
        if isinstance(x, str) and x > a:  # v6: e.date > a (글자 비교)
            a = x
    return a


def _last_manual(db: Db, kind: str, o: dict):
    """가장 최근의 직접 쓴 기록 (v6 caseLastManual) — 순서 규칙은 qis/domain/logs.py."""
    from .logs import case_last_manual   # logs 가 이 파일을 가져다 쓰므로 여기서
    return case_last_manual(db, kind, o)


# ---- 다음 기한 · 지연 ----
def prog_due0(n: dict, db: Db | None = None):
    st = R.ncr_status(n)
    if FU_RULES and db is not None and st == "보완요청":
        return {"next": "보완 회신 기한", "nextDate": R.resub_due(db, n)}
    if FU_RULES and db is not None and st == "대책서 검토":
        return {"next": "대책서 검토 기한", "nextDate": R.review_due(db, n)}
    if st in ("대책요청", "보완요청") and truthy(n.get("dueDate")):
        return {"next": "보완 회신 기한" if st == "보완요청" else "대책서 회신 기한", "nextDate": n["dueDate"]}
    if st == "승인(검증대기)" and truthy(n.get("verifyDue")):
        return {"next": "유효성 검증 기한", "nextDate": n["verifyDue"]}
    return None


def prog_due(n: dict, db: Db | None = None):
    a = prog_due0(n, db)
    f = n.get("far")
    fd = ({"next": "FAR 분석 회신 기한", "nextDate": f["due"]}
          if truthy(f) and truthy(f.get("reqDate")) and not truthy(f.get("replyDate")) and truthy(f.get("due")) else None)
    if not a:
        return fd
    if not fd:
        return a
    return fd if s(fd["nextDate"]) < s(a["nextDate"]) else a


def late_info(db: Db, kind: str, o) -> list[dict]:
    """지난 기한 목록 [{l: 무엇, d: 기한, n: 경과일}] (오래된 순). 비어 있으면 지연 아님."""
    t, L = db.today, []

    def add(lab, d):
        if truthy(d) and s(d) < t:
            L.append({"l": lab, "d": d, "n": diff_days(d, t)})

    if not o:
        return L
    if kind == "ncr":
        if R.ncr_status(o) == "종결":
            return L
        f = R.ncr_flags(db, o)
        if f["requestLate"]:
            add("협력사 통보", add_days(o.get("issueDate"), R.NOTIFY_GRACE))
        if f["d3Late"]:
            add("D3 봉쇄 회신", o.get("d3Due"))
        if f["replyLate"]:
            add("대책서 회신", o.get("dueDate"))
        if FU_RULES:
            add("보완 대책서 회신", R.resub_due(db, o))
            add("대책서 검토", R.review_due(db, o))
        if f["verifyLate"]:
            add("유효성 검증", o.get("verifyDue"))
        if f["farLate"] and truthy(o.get("far")):
            add("FAR 분석 회신", o["far"].get("due"))
    elif kind == "defect":
        iv = o.get("inv") if truthy(o.get("inv")) else {}
        ic = o.get("ica") if truthy(o.get("ica")) else {}
        if R.inv_open(db, o) and truthy(iv.get("farReq")) and not truthy(iv.get("farRecv")):
            add("FAR 회신", iv.get("farDue"))
        if R.ica_need(db, o) and not truthy(ic.get("doneDate")):
            add("사내 대책", ic.get("due"))
        if not truthy(o.get("ncrId")) and truthy(ic.get("doneDate")) and not truthy(ic.get("verifyDate")):
            add("사내 유효성 검증", ic.get("verifyDue"))
    elif kind == "rca":
        if not cz_open(o):
            return L
        add("목표 종결일", cz_target(db, o))
        for a in cz_acts(db, o):
            if a.get("ActionStatus") not in ("완료", "취소"):
                add("조치 · " + js_str(or_(a.get("Title"), a.get("Category"), "")), a.get("DueDate"))
    elif kind == "insp":
        st = insp_state(db, o)
        if st == "late":
            add("정기검사", insp_due(db, o))
        elif st == "ng":
            add("재검사 (불합격)", insp_last(db, o).get("date"))
    L.sort(key=lambda x: -x["n"])
    return L


# ---- 건 목록 ----
def prog_cases(db: Db, all_=False) -> list[dict]:
    """끝나지 않은 건. all_: False = RCA 로 관리하는 불량 · NCR 은 빼고, True = 모두, 'noRca' = 모두 + RCA 건은 빼고."""
    memo = db.memo("prog")
    key = repr(all_)
    if key in memo:
        return memo[key]
    C: list[dict] = []
    for n in db.ncrs:
        if R.ncr_status(n) == "종결" or not (truthy(all_) or not cz_owns(db, n, "ncr")) or ncr_hand_closed(db, n):
            continue
        C.append({"kind": "ncr", "obj": n, "id": n.get("id"), "title": n.get("no"),
                  "sub": js_trim(f"{or_(n.get('partNo'), '')} {or_(n.get('partName'), '')}"),
                  "sup": sup_name(db, n.get("supplierId")), "grade": top_grade(db, _defs(db, n.get("defectIds"))),
                  "status": R.ncr_status(n), "owner": or_(n.get("owner"), ""), "last": case_last(db, "ncr", n),
                  "lastM": _last_manual(db, "ncr", n),
                  "next": prog_due(n, db), "flags": R.ncr_flags(db, n)})
    ncr_ids = {n.get("id") for n in db.ncrs}
    for d in db.defects:
        if truthy(d.get("ncrId")) and d["ncrId"] in ncr_ids:
            continue
        done = R.is_done(db, d)
        iv_ = R.ica_verify(db, d)
        if done and not (iv_ and iv_["k"] in ("wait", "late", "ng")):
            continue
        if not (truthy(all_) or not cz_owns(db, d, "defect")):
            continue
        iv = d.get("inv") if truthy(d.get("inv")) else {}
        ic = d.get("ica") if truthy(d.get("ica")) else {}
        if R.inv_open(db, d) and truthy(iv.get("farReq")) and not truthy(iv.get("farRecv")) and truthy(iv.get("farDue")):
            nx = {"next": "FAR 회신 기한", "nextDate": iv["farDue"]}
        elif R.ica_need(db, d) and not truthy(ic.get("doneDate")) and truthy(ic.get("due")):
            nx = {"next": "사내 대책 기한", "nextDate": ic["due"]}
        elif truthy(ic.get("doneDate")) and truthy(ic.get("verifyDue")) and not truthy(ic.get("verifyDate")):
            nx = {"next": "사내 유효성 검증 기한", "nextDate": ic["verifyDue"]}
        else:
            nx = None
        C.append({"kind": "defect", "obj": d, "id": d.get("id"), "title": def_label(d),
                  "sub": f"{or_(d.get('type'), '')} {locale_num(num(d.get('qty')))}개", "sup": sup_name(db, d.get("supplierId")),
                  "grade": R.sev_of(db, d)["grade"],
                  "status": ("사내 대책 — " + iv_["label"]) if done else R.def_stage(db, d)["label"],
                  "owner": or_(d.get("owner"), ""), "last": case_last(db, "defect", d), "lastM": _last_manual(db, "defect", d),
                  "next": nx, "flags": {}})
    if all_ != "noRca":
        for c in db.c["cases"]:
            if c.get("Status") not in ("진행중", "보류"):
                continue
            acts = cz_acts(db, c)
            la = [c.get("Created")] + [a.get("DoneDate") for a in acts] + \
                 [s(a.get("updatedAt"))[:10] for a in (c.get("Analyses") or [])]
            la = sorted(x for x in la if truthy(x))
            od = sorted((a for a in acts if a.get("ActionStatus") not in ("완료", "취소") and has(a.get("DueDate"))),
                        key=lambda a: a["DueDate"])
            od = od[0] if od else None
            tg = cz_target(db, c)
            cand = [x for x in (
                {"next": f"재확인 — {or_(c.get('NextAction'), '다음 행동')}", "nextDate": c["RecheckDate"]} if has(c.get("RecheckDate")) else None,
                {"next": f"조치 — {js_str(or_(od.get('Title'), od.get('Category')))}", "nextDate": od["DueDate"]} if od else None,
                {"next": "목표 종결일", "nextDate": tg} if truthy(tg) else None) if x]
            cand.sort(key=lambda x: s(x["nextDate"]))
            C.append({"kind": "rca", "obj": c, "id": c.get("id"), "title": c.get("CaseNo"), "sub": or_(c.get("Title"), ""),
                      "sup": sup_name(db, c.get("SupplierId")), "grade": top_grade(db, _defs(db, c.get("DefectIds"))),
                      "status": f"{js_str(c.get('Stage'))}{' (보류)' if c.get('Status') == '보류' else ''} · 공 {or_(c.get('Ball'), '-')}",
                      "owner": or_(c.get("Owner"), ""), "last": la[-1] if la else "", "lastM": None, "next": cand[0] if cand else None,
                      "flags": {}})
    for p in insp_targets(db):
        st = insp_state(db, p)
        if st == "ok":
            continue
        last = insp_last(db, p)
        info = f"최근 {js_str(last.get('date'))} {js_str(last.get('result'))}" if last else "검사 기록 없음"
        C.append({"kind": "insp", "obj": p, "id": p.get("id"), "title": js_trim(f"{js_str(p.get('partNo'))} {or_(p.get('name'), '')}"),
                  "sub": f"{insp_model_label(db, p)} · 주기 {insp_cycle_of(db, p)}개월 · {info}",
                  "sup": sup_name(db, p.get("supplierId")), "grade": "", "status": f"정기검사 {INSP_ST[st][1]}",
                  "owner": or_(last.get("inspector"), "") if last else "", "last": or_(last.get("date"), "") if last else "", "lastM": None,
                  "next": insp_next(db, p), "flags": {}})
    for c in C:
        c["stale"] = diff_days(c["last"], db.today) if truthy(c["last"]) else 999
        c["late"] = late_info(db, c["kind"], c["obj"])
    memo[key] = C
    return C
