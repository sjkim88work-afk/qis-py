"""RCA 만들기 · 삭제 · 보고서 — v6.1 27d czCreateCase · czSuggest · czBuildFrom · czAttach · czFromDefect · czFromNcr (새 RCA) ·
czNewCaseModal ('등록'), 11-issue issRoute(…, 'rca'), 27c czDelCase, 27e czReport, 27b anaReport, 03-judgement genDocNo ('rca' · 'i8d')
(qis-desktop 6fe15b7).

모두 고친 사본으로 v6 save() 가 저장 전에 하는 일 (lockSev · czSyncAll) 까지 한 뒤 저장할 묶음 (Done.changes) 만 낸다. db 는 바꾸지 않는다.
물음 (ask_*) 은 v6 askConfirm 의 제목 · 글 · 줄 · 단추 글. 같은 결과인지는 tests/test_rca_new_golden.py (골든 rca_new_v61.json).
"""
from __future__ import annotations

import copy
import re
from collections.abc import Callable

from . import contain as K
from . import rules as R
from .defect_form import _after_save, _changed, _part_by_no, _work_copy, now_iso, uid
from .defect_list import cost_total, won
from .issue import iss_at
from .issue_form import iss_log
from .js import add_days, has, js_str, js_trim, locale_num, num, or_, truthy
from .model import Db
from .ncr_form import _doc_per, _doc_regex, _fmt_no, lot_of
from .ncr_print import esc, logo_head, report_frame
from .progress import sup_name
from .qrqc_rca import case_of, qrqcs_of, release
from .rca_ana import tool_of
from .rca_case import OPT, Done, me, tier_auto
from .rca_list import cz_part

CASE_DOCNO = {"rca": ("rcaFormat", "rcaReset", "RCA-{YYYY}{MM}{DD}-{SEQ4}"), "i8d": ("i8dFormat", "i8dReset", "I8D-{YYYY}{MM}{DD}-{SEQ4}")}
CZ_TR = {"TIER 0": 0, "TIER 1": 1, "TIER 2": 2, "TIER 3": 3}
CZ_FLOOR = {"A": "TIER 2", "B": "TIER 1", "C": "TIER 0"}
NEED_TITLE = "제목을 입력하세요."
NO_DEFECT = "연결된 불량이 없는 NCR입니다. NCR에 불량을 먼저 연결하거나 RCA를 직접 등록하세요."
UNKNOWN_PART = {"title": "기준정보에 없는 품번입니다", "msg": "부품 없이 등록할까요? 나중에 기본 탭에서 부품을 고를 수 있습니다.", "items": [], "note": "",
                "ok": "부품 없이 등록"}
NEW_HELP = ("TIER는 S×I로 자동 판정되며 상세 화면에서 바꿀 수 있습니다. 대응방향에 따라 번호 접두어(NCR/FAR/8D)가 정해집니다.\n"
            "불량 관리에 이미 등록된 건이면 그 불량의 ‘진행 보기’에서 RCA 요청를 쓰는 편이 빠릅니다.")


def _tp(v) -> str:
    """글자 틀 `${v}` — 없는 값은 'undefined'."""
    return js_str(v)


def _f(c: dict, k: str) -> str:
    """`${c.k}` — 칸이 없으면 'undefined', null 이면 'null'."""
    if k not in c:
        return "undefined"
    return "null" if c[k] is None else js_str(c[k])


def _o(v) -> str:
    """`${v || ''}`."""
    return js_str(v) if truthy(v) else ""


def _sum_qty(ds: list[dict]):
    t = 0
    for d in ds:
        t += num(d.get("qty"))
    return t


def _touch(x: dict, now: str) -> None:
    x["updatedAt"] = now
    if not truthy(x.get("createdAt")):
        x["createdAt"] = now


# ---- 번호 (v6 genDocNo 'rca' · 'i8d') ----
def case_no(db: Db, k: str, date: str, cases: list[dict], seq0=0) -> tuple[str, int]:
    """같은 기간의 가장 큰 일련번호 + 1. 초기화가 없으면 (RCA 기본) 이 세션에서 지운 번호도 다시 쓰지 않음 (seq0 = v6 db.meta.caseSeq)."""
    key, rk, dflt = CASE_DOCNO[k]
    f = js_trim(js_str(or_(db.settings.get(key), dflt)))
    if not re.search(r"\{SEQ\d\}", f):
        f += "-{SEQ3}"
    r = or_(db.settings.get(rk), "none")
    if r == "auto":
        r = "day" if "{DD}" in f else "month" if "{MM}" in f else "year" if re.search(r"\{Y{2,4}\}", f) else "none"
    rx, pk = _doc_regex(f), _doc_per(date, r)
    w = int(re.search(r"\{SEQ(\d)\}", f).group(1))
    mx = 0
    for c in cases:
        no = c.get("CaseNo")
        m = rx.match(js_str(no) if truthy(no) else "")
        if m and _doc_per(js_str(c.get("Created")) if truthy(c.get("Created")) else "", r) == pk:
            mx = max(mx, int(m.group(1)) or 0)
    if r == "none":
        mx = max(mx, num(seq0))
    used = {c.get("CaseNo") for c in cases}
    while True:
        mx += 1
        no = re.sub(r"\{SEQ\d\}", str(int(mx)).zfill(w), _fmt_no(f, date))
        if no not in used:
            return no, int(mx)


# ---- 만들기 (v6 czCreateCase) ----
def _create(db: Db, colls: dict, d: dict, now: str, new_id: Callable[[], str], seq0) -> tuple[dict, int]:
    c = {"Title": "", "Origin": "수입검사", "RequestType": "품질문제", "PartId": "", "SupplierId": "", "Customer": "", "CustomerClaimNo": "",
         "DefectType": "", "DefectQty": "", "Description": "", "Priority": "보통", "Owner": me(db), "SevS": "", "ImpI": "", "Tier": "",
         "TierReason": "", "Response": "", "ParentCaseId": "", "LegacyNo": "", "Stage": "접수", "Status": "진행중", "Ball": "나",
         "NextAction": "임시조치 확인 · 격리", "RecheckDate": add_days(db.today, 2), "Disposition": "미정", "VerifyResult": "미검증",
         "Retention": "5년", "AnalysisTools": [], "Analyses": [], "DefectIds": [], "NcrId": "", "Created": db.today}
    c.update(d)
    c["id"] = new_id()
    if has(c.get("PartId")) and not has(c.get("SupplierId")):
        p = next((x for x in db.c["parts"] if x.get("id") == c["PartId"]), None)
        if p:
            c["SupplierId"] = or_(p.get("supplierId"), "")
    if not has(c.get("Tier")):
        c["Tier"] = tier_auto(c)
    no, seq = case_no(db, "i8d" if c.get("Response") == "8D" else "rca", or_(c.get("Created"), db.today), colls["cases"], seq0)
    c["CaseNo"] = no
    seq = max(num(seq0), seq)
    c.setdefault("Log", [])
    if not isinstance(c["Log"], list):
        c["Log"] = []
    c["Log"].append({"at": now, "date": db.today, "by": me(db), "type": "생성",
                     "text": f"{no} 등록" + (" — " + js_str(c["Origin"]) if truthy(c.get("Origin")) else ""), "to": "접수"})
    _touch(c, now)
    colls["cases"].append(c)
    return c, seq


def _attach(colls: dict, c: dict, ds: list[dict], n: dict | None, now: str) -> None:
    """v6 czAttach — 불량 · NCR 에 RCA 를 잇는다 (맞춤은 저장 전의 czSyncAll 이 함)."""
    for d in ds:
        d["caseId"] = c["id"]
        _touch(d, now)
    if n:
        n["caseId"] = c["id"]
        _touch(n, now)


def _done(db: Db, colls: dict, now: str, toast: str, cid: str | None, seq) -> Done:
    _after_save(db, colls, db.today, now)
    return Done(changes=_changed(db, colls), toast=toast, ret=cid, seq=seq)


# ---- 심각도 제안 · 불량 정보 (v6 czSuggest · czBuildFrom) ----
def suggest(db: Db, ds: list[dict]) -> dict:
    vs = [R.sev_of(db, d) for d in ds]
    g = sorted(v["grade"] for v in vs)[0] if vs else "C"
    g = g or "C"
    stage = max(v["f"]["stage"] for v in vs)
    impact = max(v["f"]["impact"] for v in vs)
    qty = _sum_qty(ds)
    sev_s = str(4 if stage == 4 else 3 if impact == 4 else 1 if impact == 1 else 2)
    imp_i = str(5 if qty >= 1000 else 3 if qty >= 100 else 1)
    auto = tier_auto({"SevS": sev_s, "ImpI": imp_i})
    tier, reason = auto, ""
    if CZ_TR.get(CZ_FLOOR.get(g), -1) > CZ_TR.get(auto, -1):
        tier = CZ_FLOOR[g]
        v = next(x for x in vs if x["grade"] == g)
        reason = f"불량 심각도 {g}등급({js_str(v['score'])}점{' · ' + ', '.join(v['forced']) if v['forced'] else ''}) 반영 — 자동 판정 {auto} 대신 {tier} 적용"
    return {"g": g, "SevS": sev_s, "ImpI": imp_i, "Tier": tier, "TierReason": reason, "Response": {"A": "8D", "B": "간이 대책서", "C": "현장조치"}.get(g)}


def _resp_of_ncr(n: dict) -> str:
    return "간이 대책서" if n.get("reqType") == "간이 대책서" else "현장조치" if n.get("reqType") == "단순 통보" else "8D"


def _origin(src) -> str:
    s = R.stage_of(src)
    return "고객사" if s == 4 else "최종검사" if s == 3 else "공정" if s == 2 else "수입검사"


def _esc_rca(d: dict) -> bool:
    return R.esc_ask(d) and d.get("escJudge") != "샘플링 한계"


def build_from(db: Db, ds: list[dict], n: dict | None) -> tuple[dict, str]:
    d = ds[0] if ds else {}
    sg = suggest(db, ds if ds else [d])
    p = _part_by_no(db, d["partNo"]) if truthy(d.get("partNo")) else None
    qty = _sum_qty(ds)
    first = (or_(n.get("defectDesc"), n.get("d2")) if n else None)
    if not truthy(first):
        first = "\n".join(f"[{_tp(x.get('date'))} {_o(x.get('source'))}] {_o(x.get('desc'))}" for x in ds)
    desc = "\n".join(js_str(x) for x in [first, *(f"[임시조치] {_tp(x.get('containment'))}" for x in ds if truthy(x.get("containment")))] if truthy(x))
    lots = []
    for x in ds:
        lt = lot_of(x)
        if truthy(lt) and lt not in lots:
            lots.append(lt)
    o = {
        "Title": (n.get("title") if n and truthy(n.get("title")) else f"{_o(d.get('type'))} — {_o(or_(d.get('partName'), d.get('partNo'), ''))}"),
        "Origin": _origin(d.get("source")),
        "PartId": p.get("id") if p else "",
        "SupplierId": or_(n.get("supplierId") if n else None, d.get("supplierId"), ""),
        "DefectType": or_(d.get("type"), ""),
        "DefectQty": js_str(qty) if truthy(qty) else "",
        "Description": desc,
        "Owner": or_(n.get("owner") if n else None, d.get("owner"), me(db)),
        "SevS": sg["SevS"], "ImpI": sg["ImpI"], "Tier": sg["Tier"], "TierReason": sg["TierReason"],
        "Response": _resp_of_ncr(n) if n else sg["Response"],
        "ContainScope": ("LOT/납품일 " + ", ".join(js_str(x) for x in lots)) if lots else "",
        "Disposition": d.get("disposition") if d.get("disposition") in OPT["Disposition"] else "미정",
        "DefectIds": [x.get("id") for x in ds],
        "NcrId": n.get("id") if n else "",
    }
    if o["Origin"] == "고객사":
        o["CustNotify"] = "필요"
    rs = []
    for x in ds:
        r = or_(x.get("resp"), "미정")
        if r not in rs:
            rs.append(r)
    st = max(R.stage_of(x.get("source")) for x in (ds if ds else [d]))
    r = next((v for v in (or_((x.get("ica") or {}).get("d4") if truthy(x.get("ica")) else x.get("ica"),
                              (x.get("inv") or {}).get("rca") if truthy(x.get("inv")) else x.get("inv")) for x in ds) if truthy(v)), None)
    if truthy(r):
        o["CauseOccur"] = "[불량 기록] " + js_str(r)
    if "미정" in rs or "공동" in rs or len(rs) > 1:
        o["RcaScope"] = "발생+유출"
    elif rs and rs[0] == "사내":
        o["RcaScope"] = "발생+유출" if st >= 4 else "발생"
    elif rs and rs[0] == "협력사":
        o["RcaScope"] = "유출" if st >= 2 and any(_esc_rca(x) for x in (ds if ds else [d])) else "없음"
    else:
        o["RcaScope"] = ""
    return o, sg["g"]


def _case(db: Db, cid) -> dict | None:
    return next((c for c in db.c["cases"] if c.get("id") == cid), None) if truthy(cid) else None


# ---- 불량에서 (v6 czFromDefect) ----
def defect_plan(db: Db, did: str) -> dict:
    """할 일: '' (없는 불량) · open (이미 RCA 가 있음) · attach (NCR 의 RCA 에 이 불량을 붙임) · new (묻고 새 RCA)."""
    d = db.by_id("defects", did)
    if not d:
        return {"kind": ""}
    if truthy(d.get("caseId")) and _case(db, d["caseId"]):
        return {"kind": "open", "case": _case(db, d["caseId"])}
    n = db.by_id("ncrs", d["ncrId"]) if truthy(d.get("ncrId")) else None
    if n and truthy(n.get("caseId")) and _case(db, n["caseId"]):
        return {"kind": "attach", "case": _case(db, n["caseId"])}
    q = case_of(db, db.by_id("qrqcs", d["qrqcId"])) if truthy(d.get("qrqcId")) else None      # 신속대응을 넘긴 RCA (v6 에 없음)
    if q:
        return {"kind": "attach", "case": q}
    ds = [x for x in (db.by_id("defects", i) for i in (n.get("defectIds") or [])) if x and not truthy(x.get("caseId"))] if n else [d]
    o, g = build_from(db, ds or [d], n)
    items = [f"불량 {len(ds) or 1}건" + (f" · {_tp(n.get('no'))} 함께 연결" if n else ""),
             f"심각도 {g}등급 → S {o['SevS']} × I {o['ImpI']} · {o['Tier']} · 대응 {_tp(o['Response'])}"] + ([o["TierReason"]] if o["TierReason"] else [])
    return {"kind": "new", "ask": {"title": "RCA를 요청할까요?", "msg": "불량 정보로 새 RCA를 만들고 연결합니다. 심각도는 아래처럼 제안했고, 상세 화면에서 바꿀 수 있습니다.",
                                   "items": items, "note": "", "ok": "RCA 요청"}}


def from_defect(db: Db, did: str, now: str | None = None, new_id: Callable[[], str] | None = None, seq0=0) -> Done:
    """attach · new 의 저장 묶음 (new 는 물은 뒤에 부름). ret = 열 RCA."""
    now, new_id = now or now_iso(), new_id or uid
    plan = defect_plan(db, did)
    if plan["kind"] not in ("attach", "new"):
        return Done(ret=plan["case"]["id"] if plan["kind"] == "open" else None)
    colls = _work_copy(db)
    d = next(x for x in colls["defects"] if x.get("id") == did)
    if plan["kind"] == "attach":
        c = next(x for x in colls["cases"] if x.get("id") == plan["case"]["id"])
        ids = list(c.get("DefectIds") or [])
        if d["id"] not in ids:
            ids.append(d["id"])
        c["DefectIds"] = ids
        _attach(colls, c, [d], None, now)
        _touch(c, now)
        return _done(db, colls, now, "", c["id"], seq0)
    n = next((x for x in colls["ncrs"] if x.get("id") == d.get("ncrId")), None) if truthy(d.get("ncrId")) else None
    by = {x.get("id"): x for x in colls["defects"]}
    ds = [x for x in (by.get(i) for i in (n.get("defectIds") or [])) if x and not truthy(x.get("caseId"))] if n else [d]
    o, _ = build_from(db, ds or [d], n)
    c, seq = _create(db, colls, o, now, new_id, seq0)
    _attach(colls, c, ds or [d], n, now)
    return _done(db, colls, now, f"{c['CaseNo']} RCA를 요청했습니다.", c["id"], seq)


# ---- NCR 에서 (v6 czFromNcr 의 새 RCA — 열기 · 연결은 ncr_actions.rca_target · rca_link) ----
def ncr_ask(db: Db, nid: str) -> dict:
    n = db.by_id("ncrs", nid) or {}
    ds = [x for x in (db.by_id("defects", i) for i in (n.get("defectIds") or [])) if x]
    o, g = build_from(db, ds, n)
    items = [f"불량 {len(ds)}건 · {locale_num(_sum_qty(ds))}개",
             f"심각도 {g}등급 → S {o['SevS']} × I {o['ImpI']} · {o['Tier']} · 대응 {_tp(o['Response'])} (요구 회신: {_tp(or_(n.get('reqType'), '8D 보고서'))})"]
    return {"title": f"{_tp(n.get('no'))}을(를) RCA를 요청할까요?", "msg": "NCR과 연결 불량으로 새 RCA를 만듭니다.",
            "items": items + ([o["TierReason"]] if o["TierReason"] else []), "note": "", "ok": "RCA 요청"}


def from_ncr(db: Db, nid: str, now: str | None = None, new_id: Callable[[], str] | None = None, seq0=0) -> Done:
    now, new_id = now or now_iso(), new_id or uid
    colls = _work_copy(db)
    n = next((x for x in colls["ncrs"] if x.get("id") == nid), None)
    if not n:
        return Done()
    by = {x.get("id"): x for x in colls["defects"]}
    ds = [x for x in (by.get(i) for i in (n.get("defectIds") or [])) if x]
    if not ds:
        return Done(toast=NO_DEFECT)
    o, _ = build_from(db, [db.by_id("defects", x["id"]) for x in ds], db.by_id("ncrs", nid))
    c, seq = _create(db, colls, o, now, new_id, seq0)
    _attach(colls, c, ds, n, now)
    return _done(db, colls, now, f"{c['CaseNo']} RCA를 요청했습니다.", c["id"], seq)


# ---- 이슈에서 (v6 issRoute(…, 'rca')) ----
def issue_ask(db: Db, iid: str) -> dict | None:
    i = db.by_id("issues", iid)
    if not i:
        return None
    return {"title": "이 이슈로 RCA를 만들까요?", "msg": "",
            "items": [js_str(i.get("title")) if i.get("title") is not None else "", f"발견 {_o(i.get('source'))} · {iss_at(i.get('at'), i.get('band'))}",
                      "심각도 S · 영향도 I와 TIER는 RCA 기본 탭에서 정합니다"], "note": "", "ok": "RCA 만들기"}


def from_issue(db: Db, iid: str, now: str | None = None, now_min: str | None = None, new_id: Callable[[], str] | None = None, seq0=0) -> Done:
    now, new_id = now or now_iso(), new_id or uid
    now_min = now_min or db.now_min()
    colls = _work_copy(db)
    colls["issues"] = copy.deepcopy(db.c.get("issues", []))
    i = next((x for x in colls["issues"] if x.get("id") == iid), None)
    if not i:
        return Done()
    p = _part_by_no(db, js_trim(_o(i.get("partNo"))))
    date = _o(i.get("at"))[:10] or db.today
    urg = i.get("urg")
    o = {"Title": i.get("title"), "Origin": _origin(i.get("source")), "PartId": p.get("id") if p else "",
         "SupplierId": or_(p.get("supplierId"), "") if p else "",
         "DefectQty": js_str(i["qty"]) if i.get("qty") not in ("", None) else "",
         "Description": "\n".join(js_str(x) for x in [or_(i.get("desc"), i.get("title")),
                                                     f"[즉시 조치] {js_str(i['containText'])}" if truthy(i.get("containText")) else ""] if truthy(x)),
         "Owner": or_(i.get("owner"), me(db)), "Priority": "긴급" if urg == "긴급" else "높음" if urg == "높음" else "보통",
         "ContainDate": date if truthy(i.get("contain")) else "", "ContainScope": or_(i.get("containText"), ""), "IssueId": i.get("id"),
         "Created": db.today}
    c, seq = _create(db, colls, o, now, new_id, seq0)
    if "title" not in i:
        c.pop("Title", None)                      # Object.assign 은 undefined 로도 덮어씀 — 이슈에 제목이 없으면 RCA 에도 칸이 없음
    ids = list(i.get("caseIds") or [])
    if c["id"] not in ids:
        ids.append(c["id"])
    i["caseIds"] = ids
    iss_log(i, "분류", f"RCA 요청 — {c['CaseNo']}", me(db), now, now_min, new_id())
    c["Log"].append({"at": now, "date": db.today, "by": me(db), "type": "연결", "text": f"이슈 {_tp(i.get('no'))}에서 생성"})
    _touch(i, now)
    return _done(db, colls, now, f"{c['CaseNo']} RCA를 만들었습니다", c["id"], seq)


# ---- 새 RCA 창 (v6 czNewCaseModal '등록') ----
NEW_FIELDS = ("Title", "Origin", "part", "DefectType", "DefectQty", "Description", "SevS", "ImpI", "Response")
NEW_DEFAULT = {"Origin": "수입검사"}                 # 창을 열 때의 값 (발생원천만 고른 채로 열림)


def _form(form: dict) -> dict:
    """v6 gather — 값의 앞뒤 공백을 뺌."""
    return {k: js_trim(js_str(form.get(k, NEW_DEFAULT.get(k, "")))) for k in NEW_FIELDS}


def new_check(db: Db, form: dict) -> dict:
    """'등록' 전: error (제목 없음) · ask (기준정보에 없는 품번) · 둘 다 없으면 {}."""
    o = _form(form)
    if not o["Title"]:
        return {"error": NEED_TITLE}
    if o["part"] and not _part_by_no(db, o["part"]):
        return {"ask": dict(UNKNOWN_PART)}
    return {}


def new_case(db: Db, form: dict, now: str | None = None, new_id: Callable[[], str] | None = None, seq0=0) -> Done:
    """물음을 지난 뒤의 등록 (품번이 기준정보에 없으면 부품 없이)."""
    now, new_id = now or now_iso(), new_id or uid
    o = _form(form)
    if not o["Title"]:
        return Done(toast=NEED_TITLE)
    p = _part_by_no(db, o["part"]) if o["part"] else None
    colls = _work_copy(db)
    c, seq = _create(db, colls, {"Title": o["Title"], "Origin": o["Origin"], "PartId": p.get("id") if p else "", "DefectType": o["DefectType"],
                                 "DefectQty": o["DefectQty"], "Description": o["Description"], "SevS": o["SevS"], "ImpI": o["ImpI"],
                                 "Response": o["Response"]}, now, new_id, seq0)
    if c.get("Origin") in ("고객사", "필드"):
        c["CustNotify"] = "필요"
    return _done(db, colls, now, f"{c['CaseNo']} 등록했습니다." + ("" if truthy(c.get("Response")) else " 대응방향을 정하세요."), c["id"], seq)


# ---- 삭제 (v6 czDelCase) ----
DEL_NOTE = "기록을 남기려면 상태를 ‘취소’로 바꾸는 편이 낫습니다. 삭제 후 10초 안에 되돌릴 수 있습니다."


def del_ask(db: Db, cid: str) -> dict | None:
    c = _case(db, cid)
    if not c:
        return None
    n_acts = sum(1 for a in db.c["actions"] if a.get("CaseId") == cid)
    return {"title": f"{_tp(c.get('CaseNo'))} RCA를 삭제할까요?",
            "items": [js_str(c["Title"]) if c.get("Title") is not None else "", f"조치 {n_acts}건 함께 삭제",
                      f"연결된 불량 {len(c.get('DefectIds') or [])}건 · NCR은 유지 (연결만 해제)",
                      *[f"신속대응 {_tp(r.get('no'))}은(는) 유지 — RCA로 넘긴 항목을 다시 신속대응에서 적습니다" for r in qrqcs_of(db, cid)]],
            "msg": "", "note": DEL_NOTE, "ok": ""}


def delete_case(db: Db, cid: str, now: str | None = None) -> Done:
    """불량 · NCR 의 RCA 연결을 풀고, 이 RCA 의 조치와 RCA 를 지움 (v6 과 같음 — 이슈의 후속 건 목록 · 다른 RCA 의 상위 건은 그대로)."""
    now = now or now_iso()
    c = _case(db, cid)
    if not c:
        return Done()
    colls = _work_copy(db)
    for d in colls["defects"]:
        if d.get("caseId") == cid:
            d["caseId"] = ""
            _touch(d, now)
    for n in colls["ncrs"]:
        if n.get("caseId") == cid:
            n["caseId"] = ""
            _touch(n, now)
    release(colls, cid, lambda r: _touch(r, now))
    gone = [("actions", a.get("id")) for a in colls["actions"] if a.get("CaseId") == cid] + [("cases", cid)]
    colls["actions"] = [a for a in colls["actions"] if a.get("CaseId") != cid]
    colls["cases"] = [x for x in colls["cases"] if x.get("id") != cid]
    _after_save(db, colls, db.today, now)
    return Done(changes=_changed(db, colls) + [(k, i, None) for k, i in gone], toast=f"{_tp(c.get('CaseNo'))} RCA를 삭제했습니다")


# ---- 보고서 (v6 czReport · anaReport) ----
def ana_report(c: dict) -> str:
    L = c.get("Analyses") or []
    if not L:
        return ""
    out = []
    for a in L:
        if a.get("tool") == "5why":
            occ = " → ".join(js_str(x) for x in (a.get("occ") or []) if has(x))
            es = " → ".join(js_str(x) for x in (a.get("esc") or []) if has(x))
            v = f"문제: {_o(a.get('problem'))}\n발생: {occ}\n유출: {es}"
        else:
            v = a.get("concl") if truthy(a.get("concl")) else "(결론 미작성)"
        out.append(f'<tr><th>{esc(tool_of(a.get("tool"))["name"])}</th><td class="pre">{esc(v)}</td></tr>')
    return "<table>" + "".join(out) + "</table>"


def _row(k: str, v) -> str:
    return f'<tr><th>{esc(k)}</th><td class="pre">{esc(v if truthy(v) else "")}</td></tr>'


REPORT_CSS = """
  body{font-family:'Malgun Gothic','맑은 고딕',sans-serif;font-size:12px;color:#111;margin:24px}h1{font-size:18px;margin:0 0 4px}
  h3{font-size:13px;margin:16px 0 6px;padding:4px 8px;background:#eef2f7;border-radius:4px;break-after:avoid}
  table{width:100%;border-collapse:collapse;font-size:12px;margin-bottom:6px}td,th{border:1px solid #bbb;padding:5px 7px;text-align:left;vertical-align:top}th{background:#f5f7f9;width:22%;font-weight:600}
  .pre{white-space:pre-wrap}.muted{color:#777}"""


def report_html(db: Db, cid: str) -> dict | None:
    """돌려줌: {html, fname, toast, margin_mm} — v6 czReport 가 reportShow 에 넘기는 것과 같음. 없는 RCA 면 None."""
    from .ncr_print import REPORT_MARGIN_MM
    c = _case(db, cid)
    if not c:
        return None
    p = cz_part(db, c)
    A = [a for a in db.c["actions"] if a.get("CaseId") == cid]
    ds = [d for d in (db.by_id("defects", i) for i in (c.get("DefectIds") or [])) if d]
    n = db.by_id("ncrs", c["NcrId"]) if truthy(c.get("NcrId")) else None

    def act_table(cats):
        L = [a for a in A if a.get("Category") in cats]
        if not L:
            return '<p class="muted">등록된 조치 없음</p>'
        return ('<table><tr><th style="width:auto">조치</th><th style="width:14%">구분</th><th style="width:14%">담당</th>\n'
                '        <th style="width:13%">기한</th><th style="width:13%">완료일</th><th style="width:10%">상태</th></tr>'
                + "".join(f'<tr><td>{esc(a.get("Title"))}</td><td>{esc(a.get("Category"))}</td>'
                          f'<td>{esc(a.get("Assignee") if truthy(a.get("Assignee")) else a.get("ExternalOwner"))}</td>\n'
                          f'                <td>{esc(a.get("DueDate"))}</td><td>{esc(a.get("DoneDate"))}</td><td>{esc(a.get("ActionStatus"))}</td></tr>'
                          for a in L) + "</table>")

    ct = K.cz_ct_all(db, c)
    ct_lines = [K.ct_sum_text(ct) or "-"] + [
        f"{_o(x.get('loc')) or '-'}: 대상 {_tp(or_(x.get('target'), 0))} · 선별 {_tp(or_(x.get('sorted'), 0))} · 불량 {_tp(or_(x.get('ng'), 0))}"
        + (" · " + js_str(x["act"]) if truthy(x.get("act")) else "") + (" · " + js_str(x["done"]) if truthy(x.get("done")) else "") for x in ct]
    dis = _f(c, "Disposition") + (" · 특채번호 " + js_str(c["DeviationNo"]) if truthy(c.get("DeviationNo")) else "") + (
        " · 고객승인 " + js_str(c["CustApprover"]) + " " + _o(c.get("CustApproveDate")) if truthy(c.get("CustApprover")) else "")
    tools = ", ".join("" if x is None else js_str(x) for x in (c.get("AnalysisTools") or []))
    sd = K.sd_of_case(c)
    sd_rows = "".join(_row(lab, f"{_tp(sd[k]['st'])} {_tp(sd[k]['rev'])} {_tp(sd[k]['date'])}".strip()) for k, lab in K.SD_DOCS)
    dtab = ""
    if ds:
        dtab = ('<table><tr><th style="width:auto">발생일</th><th style="width:auto">발생처</th><th style="width:auto">부품</th>\n'
                '        <th style="width:auto">유형</th><th style="width:auto">수량</th><th style="width:auto">심각도</th><th style="width:auto">비용(원)</th></tr>'
                + "".join(f'<tr><td>{esc(d.get("date"))}</td><td>{esc(d.get("source"))}</td><td>{esc(d.get("partNo"))} {esc(d.get("partName"))}</td>'
                          f'<td>{esc(d.get("type"))}</td>\n'
                          f'                <td>{locale_num(num(d.get("qty")))}</td><td>{_tp(R.sev_of(db, d)["grade"])}</td>'
                          f'<td>{won(cost_total(d)) if truthy(cost_total(d)) else ""}</td></tr>' for d in ds) + "</table>")
    g = c.get
    part = f"{_tp(p.get('partNo'))} {_tp(p.get('name'))}" if p else ""
    sup = f"{sup_name(db, g('SupplierId')) or '-'} / {_o(g('Customer')) or '-'}"
    tier = f"{_f(c, 'Tier')} (S{_f(c, 'SevS')} × I{_f(c, 'ImpI')}) / {_f(c, 'Response')}"
    ncr = f"{_tp(n.get('no'))} ({R.ncr_label(n)})" if n else ""
    body = (
        f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{esc(g("CaseNo"))} 문제해결 보고서</title><style>{REPORT_CSS}</style></head><body>'
        f'{logo_head(db)}\n'
        f'  <h1>문제해결 보고서 (8D) — {esc(g("CaseNo"))}</h1><div class="muted">출력일 {db.today} · 상태 {esc(g("Status"))} · 단계 {esc(g("Stage"))}</div>\n'
        f'  <h3>D0 · D1 개요와 팀</h3><table>{_row("제목", g("Title"))}{_row("부품", part)}{_row("협력사 / 고객사", sup)}\n'
        f'    {_row("발생원천 / 등록일", _f(c, "Origin") + " / " + _f(c, "Created"))}{_row("TIER / 대응방향", tier)}'
        f'{_row("TIER 조정사유", g("TierReason")) if truthy(g("TierReason")) else ""}'
        f'{_row("담당자", g("Owner"))}{_row("연결 NCR", ncr)}{_row("기존 문서번호", g("LegacyNo"))}</table>\n'
        f'  <h3>D2 문제 정의</h3><table>{_row("불량유형 / 수량", _f(c, "DefectType") + " / " + _f(c, "DefectQty") + " EA")}'
        f'{_row("불량내용", g("Description"))}</table>\n'
        f'  {dtab}\n'
        f'  <h3>D3 임시 봉쇄 · 처분</h3><table>{_row("격리 수량", chr(10).join(ct_lines))}\n'
        f'    {_row("격리 완료일 / 식별", _o(g("ContainDate")) + " / " + _o(g("ContainMethod")))}{_row("소급 범위", g("ContainScope"))}\n'
        f'    {_row("처분", dis)}{_row("고객통보", " ".join([_o(g("CustNotify")), _o(g("CustNotifyDate")), _o(g("CustNotifyReason"))]))}</table>'
        f'{act_table(["봉쇄", "재작업·재검사"])}\n'
        f'  <h3>D4 근본 원인</h3><table>{_row("분석도구", tools)}{_row("발생 원인", g("CauseOccur"))}{_row("유출 원인", g("CauseEscape"))}'
        f'{_row("시스템 원인", g("CauseSystem"))}</table>{ana_report(c)}\n'
        f'  <h3>D5 영구 대책</h3>{act_table(["발생대책", "유출대책", "시스템대책"])}<table>'
        f'{_row("실수방지", " ".join([_o(g("PokaYoke")), _o(g("PokaYokeType")), _o(g("PokaYokeReason"))]))}</table>\n'
        f'  <h3>D6 효과 검증</h3><table>{_row("검증 기간", _o(g("VerifyStart")) + " ~ " + _o(g("VerifyEnd")))}'
        f'{_row("불량률", "개선 전 " + _o(g("RateBefore")) + " → 개선 후 " + _o(g("RateAfter")))}'
        f'{_row("재발 / 판정", _o(g("Recurred")) + " / " + _o(g("VerifyResult")))}</table>\n'
        f'  <h3>D7 재발 방지 · 표준화</h3><table>{sd_rows}{_row("해당없음 사유", g("DocNAReason"))}{_row("수평전개", g("Yokoten"))}</table>'
        f'{act_table(["문서개정", "수평전개", "교육"])}\n'
        f'  <h3>D8 종결</h3><table>{_row("종결일", g("CloseDate"))}{_row("종결 승인자", g("CloseApprover"))}{_row("보관기간", g("Retention"))}</table>\n'
        "  </body></html>")
    return {"html": report_frame(body), "fname": f"8D_{_f(c, 'CaseNo')}.html", "toast": "", "margin_mm": REPORT_MARGIN_MM}
