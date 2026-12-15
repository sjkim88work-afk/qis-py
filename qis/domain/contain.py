"""봉쇄 · 재고 처리 표와 표준화 문서 표 — v6.1 records/03c-contain-docs.js · rca/27b 에서 옮김 (화면 HTML 은 빼고 판정 · 글만).

불량 창 · NCR 창 · RCA 가 같은 표를 쓴다.
  봉쇄 줄: {loc 위치, target 대상, sorted 선별, ng 불량, act 처리, done 완료일}
  표준화 문서: {fmea, cp, ws, insp} 마다 {st 갱신, rev 개정번호, date 개정일}
"""
from __future__ import annotations

import re

from .js import has, js_trim, locale_num, number, or_, truthy
from .model import Db
from .progress import def_label
from . import rules as R

# ---- 1. 봉쇄 · 재고 처리 ----
CT_ACT = ["", "선별 중", "선별", "재작업", "폐기", "반품", "특채"]
CT_DEF_IN = ["당사 재고", "생산 라인", "협력사 재고"]
CT_DEF_CASE = ["사내 재고", "재공", "이송 중", "고객처"]
CZ_QTY_OLD = [("QtyStock", "사내 재고"), ("QtyWIP", "재공"), ("QtyTransit", "이송 중"), ("QtyCustomer", "고객처")]
_NUMC = re.compile(r"[,\s개EAea]")


def _nn(v, alt=""):
    """JavaScript `v ?? alt`."""
    return alt if v is None else v


def _jstr(v) -> str:
    """String(v) — 칸이 비었는지 볼 때만 씀."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


def num_c(v):
    """쉼표 · 'EA' · '개' 가 붙은 수량도 숫자로 (v6 numC)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    x = number(_NUMC.sub("", _jstr(_nn(v))))
    return x if x else 0


def ct_row(r: dict) -> dict:
    return {"loc": or_(r.get("loc"), ""), "target": _nn(r.get("target")), "sorted": _nn(r.get("sorted")),
            "ng": _nn(r.get("ng")), "act": or_(r.get("act"), ""), "done": or_(r.get("done"), "")}


def ct_used(r: dict) -> bool:
    return (_jstr(_nn(r.get("target"))) != "" or _jstr(_nn(r.get("sorted"))) != "" or _jstr(_nn(r.get("ng"))) != ""
            or truthy(r.get("done")) or truthy(r.get("act")))


def ct_clean(rows) -> list[dict]:
    """저장 · 계산에 쓰는 줄 (빈 줄은 뺌)."""
    return [x for x in (ct_row(r) for r in (rows if isinstance(rows, list) else []) if isinstance(r, dict)) if ct_used(x)]


def ct_tot(rows) -> dict:
    def t(k):
        a = 0
        for r in rows or []:
            a = a + num_c(r.get(k))
        return a
    T, S = t("target"), t("sorted")
    return {"T": T, "S": S, "N": t("ng"), "left": max(0, T - S)}


def ct_sum_text(rows) -> str:
    r = ct_clean(rows)
    if not r:
        return ""
    o = ct_tot(r)
    return (f"대상 {locale_num(o['T'])} · 선별 {locale_num(o['S'])} · 불량 {locale_num(o['N'])} · "
            f"남음 {locale_num(o['left'])} EA")


def def_contain(db: Db, d: dict | None) -> dict:
    """불량의 봉쇄 표 — NCR 이 있으면 NCR 의 표(비었으면 불량의 표)를 읽기 전용으로."""
    n = R._ncr_of(db, d) if d else None
    if n:
        nr = ct_clean(n.get("contain"))
        return {"ncr": n, "ro": True, "rows": nr if nr else ct_clean(d.get("contain")), "fromNcr": bool(nr)}
    return {"ncr": None, "ro": False, "rows": ct_clean(d.get("contain") if d else None), "fromNcr": False}


def def_contain_text(db: Db, d: dict | None) -> str:
    """불량의 임시조치를 글로 (목록 · 출력용): 표 요약 + 메모."""
    if not d:
        return ""
    return "\n".join(x for x in (ct_sum_text(def_contain(db, d)["rows"]), d.get("containment")) if truthy(x))


def cz_ct_own(c: dict) -> list[dict]:
    if isinstance(c.get("Contain"), list):
        return [ct_row(r) for r in c["Contain"] if isinstance(r, dict)]
    old = [ct_row({"loc": lab, "target": _jstr(c[k])}) for k, lab in CZ_QTY_OLD if has(c.get(k))]
    return old or [ct_row({"loc": lab}) for lab in CT_DEF_CASE]


def cz_ct_linked(db: Db, c: dict) -> list[dict]:
    """RCA 에 연결된 불량 · NCR 의 표 (같은 NCR 은 한 번만)."""
    out, seen = [], set()
    for i in c.get("DefectIds") or []:
        d = db.by_id("defects", i)
        if not d:
            continue
        o = def_contain(db, d)
        key = ("n", o["ncr"]["id"]) if o["fromNcr"] else ("d", d["id"])
        if key in seen or not o["rows"]:
            continue
        seen.add(key)
        title = f"NCR {or_(o['ncr'].get('no'), '')}" if o["fromNcr"] else f"불량 {def_label(d)}"
        out.append({"title": title, "rows": o["rows"]})
    n = db.by_id("ncrs", c["NcrId"]) if truthy(c.get("NcrId")) else None
    if n and ("n", n.get("id")) not in seen and ct_clean(n.get("contain")):
        out.append({"title": f"NCR {or_(n.get('no'), '')}", "rows": ct_clean(n.get("contain"))})
    return out


def cz_ct_all(db: Db, c: dict) -> list[dict]:
    """판정 · 보고서에 쓰는 RCA 의 봉쇄 줄: RCA 의 표가 있으면 그것, 없으면 연결된 표."""
    own = ct_clean(cz_ct_own(c))
    return own or [r for x in cz_ct_linked(db, c) for r in x["rows"]]


# ---- 2. 표준화 문서 ----
SD_DOCS = [("fmea", "공정 FMEA"), ("cp", "관리계획서 (CP)"), ("ws", "작업표준"), ("insp", "검사기준")]
SD_ST = [("", "미정"), ("필요", "필요"), ("완료", "완료"), ("해당없음", "해당 없음")]
SD_CASE = {"fmea": ("FMEAUpdate", "FMEARev", "FMEADate"), "cp": ("CPUpdate", "CPRev", "CPDate"),
           "ws": ("WSUpdate", "WSRev", "WSDate"), "insp": ("InspUpdate", "InspRev", "InspDate")}


def sd_done(st) -> bool:
    return st in ("완료", "해당없음")


def sd_of(c) -> dict:
    """사내 대책(ica)의 문서 표. 예전 체크(std)는 '완료'로 읽음."""
    o = {}
    for k, _ in SD_DOCS:
        docs = c.get("docs") if c and truthy(c.get("docs")) else None
        x = docs.get(k) if isinstance(docs, dict) else None
        if truthy(x):
            o[k] = {"st": or_(x.get("st"), ""), "rev": or_(x.get("rev"), ""), "date": or_(x.get("date"), "")}
        else:
            std = c.get("std") if c and truthy(c.get("std")) else None
            o[k] = {"st": "완료" if isinstance(std, dict) and truthy(std.get(k)) else "", "rev": "", "date": ""}
    return o


def sd_of_case(c: dict) -> dict:
    """RCA 의 문서 표 (칸 이름이 다름)."""
    return {k: {"st": or_(c.get(a), ""), "rev": or_(c.get(b), ""), "date": or_(c.get(d), "")} for k, (a, b, d) in SD_CASE.items()}


def sd_open(docs: dict) -> list[str]:
    return [lab for k, lab in SD_DOCS if not sd_done(docs[k]["st"])]


def sd_has_na(docs: dict) -> bool:
    return any(docs[k]["st"] == "해당없음" for k, _ in SD_DOCS)


def sd_any(docs: dict) -> bool:
    return any(truthy(docs[k]["st"]) or truthy(docs[k]["rev"]) or truthy(docs[k]["date"]) for k, _ in SD_DOCS)


def sd_valid_msg(docs: dict, na_reason) -> str:
    """끝낼 수 있는지 — 안 되면 이유, 되면 ''."""
    op = sd_open(docs)
    if op:
        return f"표준화 문서의 갱신 판정이 남았습니다: {' · '.join(op)} (완료 또는 해당 없음)"
    if sd_has_na(docs) and not js_trim(str(or_(na_reason, ""))):
        return "표준화 문서가 ‘해당 없음’ 이면 사유를 적으세요"
    return ""


def sd_text(docs: dict, na_reason) -> str:
    """글 한 줄 (출력용)."""
    parts = []
    for k, lab in SD_DOCS:
        x = docs[k]
        st = next((b for a, b in SD_ST if a == x["st"]), "미정")
        extra = ", ".join(str(v) for v in (x["rev"], x["date"]) if truthy(v))
        parts.append(f"{lab}: {st}" + (f" ({extra})" if truthy(x["rev"]) or truthy(x["date"]) else ""))
    return " · ".join(parts) + (f" — 해당 없음 사유: {na_reason}" if truthy(na_reason) else "")
