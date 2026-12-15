"""RCA 목록 · 조치 목록 — v6.1 (qis-desktop 6fe15b7) 27c-rca-views.js 의 czRender · czViewCases · czViewActions · czActRow (보이는 값),
27e-rca-dash-report.js 의 'bump' (2일 뒤 다시 보기) · czCSV (SharePoint 이전용 CSV).

RCA 건 창 (칸 고치기 · 단계 · 조치 고치기) 은 6단계-가2. 결과가 v6.1 과 같은지는 tests/test_rca_list_golden.py.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

from . import contain as K
from . import progress as P
from .dash import cz_counts
from .js import add_days, diff_days, has, js_str, js_trim, num, or_, truthy
from .model import Db
from .prog import late_badge

CZ_STAGES = ["접수", "격리", "처분", "원인분석", "대책", "효과검증", "표준화", "종결"]
STATUS = ["미종결", "진행중", "보류", "종결", "취소"]
TIERS = ["TIER 3", "TIER 2", "TIER 1", "TIER 0"]
BALL = ["나", "협력사", "고객", "타부서", "보류"]
ACT_FILTS = [("open", "미완료"), ("late", "기한 초과"), ("mine", "내 조치"), ("all", "전체")]
TIER_CLS = {"TIER 3": "t3", "TIER 2": "t2", "TIER 1": "t1", "TIER 0": "t0"}
ST_CLS = {"진행중": "st-ing", "보류": "st-hold", "종결": "st-done", "취소": "st-cancel"}
HEAD = ["RCA 번호", "제목", "부품", "협력사", "연결", "TIER", "단계", "상태", "공", "다음 행동", "재확인일", "목표 종결", "경과일"]
ACT_HEAD = ["RCA", "조치 내용", "구분", "담당자", "외부 담당", "기한", "완료일", "상태", ""]
EMPTY = "조건에 맞는 RCA가 없습니다."
ACT_EMPTY = "해당하는 조치가 없습니다."
SUB = "사내 원인분석(RCA)과 내부 8D 목록입니다. 불량·NCR과 연결해 두면 비용·협력사 대책서 진행이 함께 보입니다."
ACT_SUB = "모든 RCA의 조치를 기한 순으로 봅니다. 여기서 바로 수정할 수 있습니다."
BUMP_TIP = "재확인일을 오늘부터 2일 뒤로 옮깁니다. 목표 종결일은 그대로입니다"
CSV_LISTS = ["cases", "actions", "parts", "suppliers"]
ACT_CAT = ["봉쇄", "재작업·재검사", "발생대책", "유출대책", "시스템대책", "효과검증", "문서개정", "수평전개", "교육", "불합격조치", "기타"]
ACT_STATUS = ["대기", "진행", "완료", "취소"]


def opt_shown(opts: list[str], v: str) -> str:
    """v6 czOptHTML 고르기 상자에 보이는 값 — 값이 없으면 첫 칸, 목록에 없는 값은 그대로 덧붙여 보임."""
    return v if has(v) else opts[0]


@dataclass
class RcaFilter:
    """v6 czUi.filt (기본: 미종결)."""
    q: str = ""
    stage: str = ""
    tier: str = ""
    status: str = "미종결"
    ball: str = ""
    late: str = ""
    todo: str = ""


def _s(v) -> str:
    return "" if v is None else js_str(v)


def cz_part(db: Db, c: dict):
    return next((p for p in db.c["parts"] if p.get("id") == c.get("PartId")), None) if c and truthy(c.get("PartId")) else None


def cz_me(db: Db) -> str:
    o = db.settings.get("owners") or []
    return o[0] if o and truthy(o[0]) else ""


def _closed(c) -> bool:
    return c.get("Status") in ("종결", "취소")


def _due(db: Db, c) -> bool:
    """재확인일이 된 진행 중 RCA."""
    return c.get("Status") in ("진행중", "보류") and has(c.get("RecheckDate")) and js_str(c["RecheckDate"]) <= db.today


def date_cell(db: Db, d, closed: bool = False) -> dict:
    """v6 czDate: {t, cls} — cls: late · today · '' · mut (없음)."""
    if not has(d):
        return {"t": "-", "cls": "muted"}
    d = js_str(d)
    if closed:
        return {"t": d, "cls": ""}
    t = db.today
    return {"t": d, "cls": "late" if d < t else "today" if d == t else ""}


class _Rev:
    __slots__ = ("v",)

    def __init__(self, v):
        self.v = v

    def __lt__(self, o):
        return self.v > o.v

    def __eq__(self, o):                     # 묶음 (튜플) 비교에서 같은 값이면 다음 칸으로
        return self.v == o.v


def case_rows(db: Db, f: RcaFilter) -> list[dict]:
    t = db.today
    rows = list(db.c["cases"])
    if f.status:
        rows = [c for c in rows if (not _closed(c) if f.status == "미종결" else c.get("Status") == f.status)]
    if f.late:
        rows = [c for c in rows if P.late_info(db, "rca", c)]
    if f.stage:
        rows = [c for c in rows if c.get("Stage") == f.stage]
    if f.tier:
        rows = [c for c in rows if c.get("Tier") == f.tier]
    if f.ball:
        rows = [c for c in rows if c.get("Ball") == f.ball]
    if f.todo == "mine":
        rows = [c for c in rows if _due(db, c) and c.get("Ball") == "나"]
    if f.todo == "chase":
        rows = [c for c in rows if _due(db, c) and c.get("Ball") != "나"]
    if f.q:
        q = f.q.lower()

        def hit(c):
            p = cz_part(db, c)
            vals = [c.get("CaseNo"), c.get("Title"), c.get("LegacyNo"), c.get("Description"), p.get("partNo") if p else None,
                    p.get("name") if p else None, P.sup_name(db, c.get("SupplierId"))]
            return any(q in (js_str(v) if truthy(v) else "").lower() for v in vals)
        rows = [c for c in rows if hit(c)]
    rows.sort(key=lambda c: (_Rev(_s(or_(c.get("Created"), ""))), _Rev(_s(or_(c.get("CaseNo"), "")))))
    out = []
    for c in rows:
        closed = _closed(c)
        n = next((x for x in db.ncrs if x.get("id") == c["NcrId"]), None) if truthy(c.get("NcrId")) else None
        lt = P.late_info(db, "rca", c)
        p = cz_part(db, c)
        out.append({
            "id": c.get("id"), "no": _s(c.get("CaseNo")), "title": _s(c.get("Title")),
            "part": (_s(p.get("partNo")), _s(p.get("name"))) if p else None,
            "sup": P.sup_name(db, c.get("SupplierId")),
            "ncr": _s(n.get("no")) if n else "", "nd": len(c.get("DefectIds") or []),
            "tier": js_str(or_(c.get("Tier"), "-")), "tier_cls": TIER_CLS.get(c.get("Tier"), "t0"),
            "stage": _s(c.get("Stage")), "status": _s(c.get("Status")), "st_cls": ST_CLS.get(c.get("Status"), "st-ing"),
            "ball": js_str(or_(c.get("Ball"), "-")), "ball_me": c.get("Ball") == "나",
            "next": _s(c.get("NextAction")),
            "recheck": date_cell(db, c.get("RecheckDate"), closed), "bump": _due(db, c),
            "target": {"t": _s(or_(c.get("CloseDate"), "")), "cls": "muted"} if closed else date_cell(db, P.cz_target(db, c)),
            "late": late_badge(lt),
            "days": str(diff_days(c["Created"], c["CloseDate"] if closed and has(c.get("CloseDate")) else t)) if has(c.get("Created")) else "",
            "is_late": bool(lt),
        })
    return out


def seg(db: Db) -> list[tuple[str, str, int]]:
    k = cz_counts(db)
    return [("cases", "RCA 목록", k["mine"] + k["chase"]), ("actions", "조치", k["lateActs"])]


def act_rows(db: Db, filt: str) -> list[dict]:
    t, me = db.today, cz_me(db)
    rows = [a for a in db.c["actions"] if db.by_id("cases", a.get("CaseId"))]
    open_ = lambda a: a.get("ActionStatus") not in ("완료", "취소")  # noqa: E731
    if filt == "open":
        rows = [a for a in rows if open_(a)]
    if filt == "late":
        rows = [a for a in rows if open_(a) and has(a.get("DueDate")) and js_str(a["DueDate"]) < t]
    if filt == "mine":
        rows = [a for a in rows if open_(a) and me and me in js_str(or_(a.get("Assignee"), ""))]
    rows.sort(key=lambda a: js_str(or_(a.get("DueDate"), "9")))
    out = []
    for a in rows:
        c = db.by_id("cases", a.get("CaseId"))
        out.append({"id": a.get("id"), "case_id": a.get("CaseId"), "case": _s(c.get("CaseNo")) if c else "-",
                    **{k: _s(a.get(k)) for k in ("Title", "Category", "Assignee", "ExternalOwner", "DueDate", "DoneDate", "ActionStatus")},
                    "late": open_(a) and has(a.get("DueDate")) and js_str(a["DueDate"]) < t})
    return out


def act_note(db: Db, filt: str) -> str:
    me = cz_me(db)
    if filt != "mine":
        return ""
    return f"담당자 ‘{me}’ 기준" if me else "설정 › 일반의 담당자 목록 첫 줄이 ‘나’로 쓰입니다."


# ---- 2일 뒤 다시 보기 (v6 'bump') ----
def bump(db: Db, cid: str, now: str) -> tuple[dict, str]:
    """재확인일을 오늘 + 2일로 고친 사본 · 안내."""
    c = copy.deepcopy(db.by_id("cases", cid))
    c["RecheckDate"] = add_days(db.today, 2)
    c["updatedAt"] = now
    if not truthy(c.get("createdAt")):
        c["createdAt"] = now
    return c, f"재확인일을 {c['RecheckDate']}로 옮겼습니다. 목표 종결일은 그대로입니다."


# ---- SharePoint 이전용 CSV (v6 czCSV) ----
CASE_COLS = ["CaseNo", "Title", "Origin", "RequestType", "Part", "Supplier", "Customer", "CustomerClaimNo", "DefectType", "DefectQty", "Description",
             "ParentCase", "LegacyNo", "LinkedNCR", "LinkedDefects", "Stage", "Status", "Ball", "NextAction", "RecheckDate", "TargetClose", "Owner",
             "Priority", "Created", "SevS", "ImpI", "Score", "TierAuto", "Tier", "TierReason", "Response", "QtyStock", "QtyWIP", "QtyTransit",
             "QtyCustomer", "ContainTotal", "ContainDate", "ContainMethod", "ContainScope", "Disposition", "DeviationNo", "DeviationScope",
             "CustApprover", "CustApproveDate", "DispositionDate", "CustNotify", "CustNotifyDate", "CustNotifyReason", "RcaScope", "AnalysisTools",
             "CauseOccur", "CauseEscape", "CauseSystem", "FARIssueDate", "D3Reply", "D3Score", "D7Reply", "D7Score", "D14Reply", "D14Score",
             "FARTotal", "PokaYoke", "PokaYokeType", "PokaYokeReason", "FMEAUpdate", "FMEARev", "CPUpdate", "CPRev", "WSUpdate", "WSRev",
             "InspUpdate", "InspRev", "DocNAReason", "Yokoten", "VerifyStart", "VerifyEnd", "RateBefore", "RateAfter", "Recurred", "VerifyResult",
             "CloseDate", "CloseApprover", "Retention"]
QTY_OLD = [("QtyStock", "사내 재고"), ("QtyWIP", "재공"), ("QtyTransit", "이송 중"), ("QtyCustomer", "고객처")]


def tier_auto(c: dict) -> str:
    if not has(c.get("SevS")) or not has(c.get("ImpI")):
        return ""
    s = num(c["SevS"]) * num(c["ImpI"])
    return "TIER 3" if s >= 20 else "TIER 2" if s >= 10 else "TIER 1" if s >= 5 else "TIER 0"


def _cell_str(v) -> str:
    """String(x ?? '') — 배열은 v6 처럼 ';' 로 (그 안의 값은 Array.join 규칙)."""
    if v is None:
        return ""
    if isinstance(v, list):
        return ";".join(_join_item(x) for x in v)
    return _jstr(v)


def _join_item(x) -> str:
    if x is None:
        return ""
    if isinstance(x, list):
        return ",".join(_join_item(y) for y in x)
    return _jstr(x)


def _jstr(v) -> str:
    if isinstance(v, dict):
        return "[object Object]"
    if isinstance(v, list):
        return ",".join(_join_item(y) for y in v)
    return js_str(v)


def _csv_cell(v: str) -> str:
    return '"' + v.replace('"', '""') + '"' if any(ch in v for ch in '",\n\r') else v


def _primary(s: dict):
    """v6 primaryOf (ensureContacts — 예전 형식은 담당자 · 전화 · 메일 칸에서 한 사람)."""
    cs = s.get("contacts")
    if not isinstance(cs, list):
        tr = lambda k: js_trim(js_str(s[k])) if truthy(s.get(k)) else ""  # noqa: E731
        if not (tr("contact") or tr("phone") or tr("email")):
            return None
        return {"name": tr("contact") or "(이름 미입력)", "email": or_(s.get("email"), "")}
    a = [c for c in cs if isinstance(c, dict) and c.get("active") is not False]
    return next((c for c in a if truthy(c.get("primary"))), None) or (a[0] if a else None)


def csv_text(db: Db, which: str) -> tuple[str, str]:
    """돌려줌: (파일 이름, 글 — BOM 이 붙은 CSV, 줄끝 CRLF)."""
    p_no = lambda i: js_str(or_(next((p for p in db.c["parts"] if p.get("id") == i), {}).get("partNo"), ""))  # noqa: E731
    c_no = lambda i: js_str(or_((db.by_id("cases", i) or {}).get("CaseNo"), ""))  # noqa: E731
    cols: list[str] = []
    rows: list[dict] = []
    if which == "cases":
        cols = CASE_COLS
        for c in db.c["cases"]:
            ct = K.cz_ct_all(db, c)
            r = dict(c)
            r.update({
                "Part": p_no(c.get("PartId")), "Supplier": P.sup_name(db, c.get("SupplierId")), "ParentCase": c_no(c.get("ParentCaseId")),
                "LinkedNCR": js_str(or_(next((n for n in db.ncrs if n.get("id") == c.get("NcrId")), {}).get("no"), "")),
                "LinkedDefects": "; ".join(f"{_tpl(d, 'date')} {_tpl(d, 'partNo')} {_tpl(d, 'qty')}"
                                           for d in (db.by_id("defects", i) for i in (c.get("DefectIds") or [])) if d),
                "TargetClose": P.cz_target(db, c),
                "Score": num(c["SevS"]) * num(c["ImpI"]) if has(c.get("SevS")) and has(c.get("ImpI")) else "",
                "TierAuto": tier_auto(c),
                "FARTotal": num(c.get("D3Score")) + num(c.get("D7Score")) + num(c.get("D14Score")) if c.get("Response") == "FAR" else "",
                "AnalysisTools": ";".join(_join_item(x) for x in (c.get("AnalysisTools") or [])),
            })
            for k, lab in QTY_OLD:
                rr = [x for x in ct if x.get("loc") == lab]
                r[k] = K.ct_tot(rr)["T"] if rr else (c[k] if has(c.get(k)) and not isinstance(c.get("Contain"), list) else "")
            r["ContainTotal"] = K.ct_sum_text(ct)
            rows.append(r)
    elif which == "actions":
        cols = ["Title", "Case", "Category", "Assignee", "ExternalOwner", "DueDate", "DoneDate", "ActionStatus"]
        rows = [{**a, "Case": c_no(a.get("CaseId"))} for a in db.c["actions"]]
    elif which == "parts":
        cols = ["Title", "PartName", "Supplier", "VehicleCodes", "SafetyChar", "UnitPrice"]
        rows = [{"Title": p.get("partNo"), "PartName": p.get("name"), "Supplier": P.sup_name(db, p.get("supplierId")), "VehicleCodes": p.get("model"),
                 "SafetyChar": or_(p.get("safety"), "해당없음"), "UnitPrice": p.get("price")} for p in db.c["parts"]]
    elif which == "suppliers":
        cols = ["Title", "SupplierCode", "ContactName", "ContactEmail", "Items"]
        for s in db.c["suppliers"]:
            pc = _primary(s)
            rows.append({"Title": s.get("name"), "SupplierCode": s.get("code"), "ContactName": pc.get("name") if pc else "",
                         "ContactEmail": pc.get("email") if pc else "", "Items": s.get("items")})
    lines = [cols] + [[_cell_str(r.get(k)) for k in cols] for r in rows]
    text = "﻿" + "\r\n".join(",".join(_csv_cell(v if isinstance(v, str) else _cell_str(v)) for v in ln) for ln in lines)
    return f"QMS_{which}_{db.today.replace('-', '')}.csv", text


def _tpl(o: dict, k: str) -> str:
    if k not in o:
        return "undefined"
    return "null" if o[k] is None else js_str(o[k])
