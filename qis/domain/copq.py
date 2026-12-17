"""COPQ (품질 실패비용) — v6.1 modules/copq-kpi/19-copq.js renderCopq · markNoCost · exportCopqCSV · exportClaimCSV 에서 옮김
(HTML 은 빼고 내용만).

- 연도 · 집계 기준 (비용 발생월 = 회계 기준 / 불량 발생월).
- 윗줄 일곱 칸: 실패비용 합계 · 내부실패 · 외부실패 · 구상 회수 · 순손실 · 구상 미회수 잔액 (전체) · 귀책 미정 비용 (조사 중).
- 비용 미입력 · 구상 미청구 (100건까지) · 구상 미회수 · 이의 관리 (협력사별 미회수 위 5곳).
- 월별 실패비용 (막대) · 월별 상세 (항목별 · 합계 줄) · 협력사별 · 불량유형별 파레토.
- '비용 없음' (markNoCost) 만 qis.db 에 씀 (불량 기록의 noCost · updatedAt).
- 엑셀: 비용 내역 (그 해) · 구상 관리 (청구 기록이 있는 불량 전부).
더하는 순서 (불량 순 · 줄 순) 와 반올림은 v6 과 같게 — 소수 금액도 같은 결과가 나오도록.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import xlsx as X
from .collate import root_key
from .cost import COST_CATS, outstanding
from .dash import fmt_short
from .dash_report import js_entries
from .defect_form import Built, _after_save, _changed, _work_copy, now_iso
from .defect_list import CLAIM_CLS, claim_status, cost_total, need_claim, need_cost, won
from .js import diff_days, js_round, num, or_, s, truthy
from .model import Db
from .progress import def_label, sup_name
from .rules import inv_open, stage_of

BASES = [("cost", "비용 발생월 (회계 기준)"), ("defect", "불량 발생월")]
HELP = {"cost": "비용은 비용 발생일, 회수는 회수일이 속한 달에 집계합니다. 9월 불량의 클레임 비용이 11월에 확정되면 11월 비용입니다.",
        "defect": "불량 발생일이 속한 달에 그 불량의 모든 비용·회수를 묶어서 봅니다(불량 건별 손실 파악용)."}
HELP_TAIL = " 내부실패 = 수입검사·공정·출하 발생 비용 / 외부실패 = 고객 발생 불량의 비용 + ‘고객클레임’ 항목 비용."
INV_TIP = "귀책 판정 전까지 쌓아 둔 비용 — 판정 후 협력사·공동이면 구상, 사내·원인 불명이면 사내 부담"
NC_NOTE = "처리 완료됐는데 비용이 없는 불량"
NCL_NOTE = "협력사 귀책인데 청구 기록이 없는 비용"
OC_HEAD = ["협력사", "불량", "청구일", "경과", "청구액", "합의액", "회수액", "미회수", "상태", ""]
OC_EMPTY = "미회수 건이 없습니다."
DETAIL_HEAD = ["월"] + COST_CATS + ["내부실패", "외부실패", "합계", "회수", "순손실"]
NO_COST_MSG = "비용 없음으로 표시했습니다 (불량 비용 칸에서 다시 입력 가능)"
LIST_MAX = 100           # 비용 미입력 · 구상 미청구 표는 100건까지 (v6 slice(0, 100))
SERIES = [("내부실패", "int", "#007A78"), ("외부실패", "ext", "#c0392b"), ("회수", "rec", "#1a8f5a")]
COPQ_HEAD = ["비용발생일", "구분", "항목", "수량", "단가", "금액", "산출근거", "메모", "불량발생일", "발생처", "협력사", "품번", "품명", "불량유형", "수량", "귀책"]
CLAIM_HEAD = ["협력사", "불량발생일", "품번", "품명", "불량유형", "비용합계", "청구일", "청구액", "합의일", "합의액", "회수일", "회수액", "회수방법", "미회수",
              "상태", "이의사유", "포기사유", "메모"]


def _sum(xs):
    a = 0
    for x in xs:
        a = a + x
    return a


def _st(v) -> str:
    """(v || '') — 날짜 칸을 글자로 (startsWith 용)."""
    return s(or_(v, ""))


def _u16(t: str) -> bytes:
    return t.encode("utf-16-be", "surrogatepass")


# ---- core/01-util.js 의 비용 · 회수 도움 ----
def is_ext(d: dict) -> bool:
    return stage_of(d.get("source")) == 4


def _costs(d: dict) -> list:
    return d.get("costs") or []


def costs_in(d: dict, pre: str) -> list:
    return [c for c in _costs(d) if _st(or_(c.get("date"), d.get("date"))).startswith(pre)]


def cost_sum_in(d: dict, pre: str):
    return _sum(num(c.get("amt")) for c in costs_in(d, pre))


def cost_cat_in(d: dict, pre: str, cat: str):
    return _sum(num(c.get("amt")) for c in costs_in(d, pre) if c.get("cat") == cat)


def recv_rows(d: dict) -> list:
    c = d.get("claim")
    r = c.get("recvs") if isinstance(c, dict) else None
    return r if isinstance(r, list) else []


def recv_of(d: dict):
    c = d.get("claim")
    return num(c.get("recvAmt")) if isinstance(c, dict) else 0


def recv_date_of(d: dict) -> str:
    c = d.get("claim") if isinstance(d.get("claim"), dict) else {}
    return _st(or_(c.get("recvDate"), c.get("agreeDate"), c.get("reqDate"), d.get("date")))


def recv_in(d: dict, pre: str):
    rows = recv_rows(d)
    if rows:
        return _sum(num(x.get("amt")) for x in rows if _st(x.get("date")).startswith(pre))
    return recv_of(d) if recv_date_of(d).startswith(pre) else 0


# ---- 연도 ----
def years(db: Db) -> list[str]:
    ys = {db.today[:4]}
    for d in db.defects:
        if truthy(d.get("date")):
            ys.add(s(d["date"])[:4])
        for c in _costs(d):
            if truthy(c.get("date")):
                ys.add(s(c["date"])[:4])
        cl = d.get("claim")
        if isinstance(cl, dict) and truthy(cl.get("recvDate")):
            ys.add(s(cl["recvDate"])[:4])
        for x in recv_rows(d):
            if truthy(x.get("date")):
                ys.add(s(x["date"])[:4])
    return sorted(ys, key=_u16, reverse=True)


# ---- 화면 내용 (v6 renderCopq) ----
@dataclass
class Copq:
    y: str
    basis: str
    months: list          # ['2026-01', …]
    rows: list            # 달마다 {m, 항목…, int, ext, tot, rec, net}
    T: dict               # 합계
    by_sup: dict
    by_type: dict
    nc: list              # 비용 미입력 불량
    ncl: list             # 구상 미청구 불량
    oc: list              # 미회수 · 이의 불량
    os_sup: list          # [(협력사, 미회수)] 큰 순 위 5곳
    os_tot: float
    inv_n: int
    inv_tot: float


def compute(db: Db, y: str, basis: str = "cost") -> Copq:
    basis = basis or "cost"
    ms = [f"{y}-{i + 1:02d}" for i in range(12)]
    cost = basis == "cost"

    def d_in(d, m):
        return _st(d.get("date")).startswith(m)

    def cat_in(d, m, cat):
        if cost:
            return cost_cat_in(d, m, cat)
        return _sum(num(c.get("amt")) for c in _costs(d) if c.get("cat") == cat) if d_in(d, m) else 0

    def tot_in(d, m):
        return cost_sum_in(d, m) if cost else (cost_total(d) if d_in(d, m) else 0)

    def rec_in(d, m):
        return recv_in(d, m) if cost else (recv_of(d) if d_in(d, m) else 0)

    def lines_in(d, m):
        return costs_in(d, m) if cost else (_costs(d) if d_in(d, m) else [])

    # 달마다 그 달에 닿는 불량만 (기록 순서 그대로). 닿지 않는 불량은 그 달 합에 0 만 더하므로 결과는 모든 불량을 도는 것과 같음
    # — 불량 × 12달 × 항목을 모두 돌면 큰 DB 에서 몇 초 걸림
    month_of = {m: [] for m in ms}
    for d in db.defects:
        hit = {_st(d.get("date"))[:7]}
        if cost:
            hit.update(_st(or_(c.get("date"), d.get("date")))[:7] for c in _costs(d))
            hit.update(_st(x.get("date"))[:7] for x in recv_rows(d))
            hit.add(recv_date_of(d)[:7])
        for m in hit:
            if m in month_of:
                month_of[m].append(d)
    rows = []
    for m in ms:
        ds = month_of[m]
        r = {"m": m}
        for c in COST_CATS:
            r[c] = _sum(cat_in(d, m, c) for d in ds)
        r["int"] = r["ext"] = 0
        for d in ds:
            for c in lines_in(d, m):
                if is_ext(d) or c.get("cat") == "고객클레임":
                    r["ext"] = r["ext"] + num(c.get("amt"))
                else:
                    r["int"] = r["int"] + num(c.get("amt"))
        r["tot"] = r["int"] + r["ext"]
        r["rec"] = _sum(rec_in(d, m) for d in ds)
        r["net"] = r["tot"] - r["rec"]
        rows.append(r)
    T = {k: _sum(r[k] for r in rows) for k in ["int", "ext", "tot", "rec", "net", *COST_CATS]}
    by_sup, by_type = {}, {}
    for d in db.defects:
        v = tot_in(d, y)
        if not truthy(v):
            continue
        sn = or_(sup_name(db, d.get("supplierId")), "(미지정)")
        by_sup[sn] = by_sup.get(sn, 0) + v
        t = or_(d.get("type"), "(미지정)")
        by_type[t] = by_type.get(t, 0) + v
    nc = sorted((d for d in db.defects if need_cost(db, d)), key=lambda d: root_key(_st(d.get("date"))), reverse=True)
    ncl = sorted((d for d in db.defects if need_claim(d)), key=lambda d: root_key(_st(d.get("date"))), reverse=True)
    oc = sorted((d for d in db.defects if outstanding(d) > 0 or claim_status(d) == "이의"),
                key=lambda d: root_key(_st(d["claim"].get("reqDate"))))
    os_m = {}
    for d in oc:
        k = or_(sup_name(db, d.get("supplierId")), "(미지정)")
        os_m[k] = os_m.get(k, 0) + outstanding(d)
    os_sup = sorted(js_entries(os_m), key=lambda kv: -kv[1])[:5]
    iv = [d for d in db.defects if inv_open(db, d)]
    return Copq(y=y, basis=basis, months=ms, rows=rows, T=T, by_sup=by_sup, by_type=by_type, nc=nc, ncl=ncl, oc=oc, os_sup=os_sup,
                os_tot=_sum(outstanding(d) for d in oc), inv_n=len(iv), inv_tot=_sum(cost_total(d) for d in iv))


def help_text(basis: str) -> str:
    return HELP["cost" if (basis or "cost") == "cost" else "defect"] + HELP_TAIL


def _pct(a, t) -> int:
    return js_round((a / t) * 100) if truthy(t) else 0


def kpis(o: Copq) -> list[dict]:
    """윗줄 일곱 칸 [{l, v, s, cls, tip?, link?}] — link: 귀책 미정 칸의 '목록' (불량 목록 · 귀책 조사 중)."""
    T = o.T
    return [{"l": f"{o.y} 실패비용 합계", "v": fmt_short(T["tot"]), "s": f"{won(T['tot'])}원", "cls": ""},
            {"l": "내부실패", "v": fmt_short(T["int"]), "s": f"{_pct(T['int'], T['tot'])}%", "cls": ""},
            {"l": "외부실패", "v": fmt_short(T["ext"]), "s": f"{_pct(T['ext'], T['tot'])}%", "cls": "bad" if truthy(T["ext"]) else ""},
            {"l": "구상 회수", "v": fmt_short(T["rec"]), "s": f"회수율 {_pct(T['rec'], T['tot'])}%", "cls": "ok"},
            {"l": "순손실", "v": fmt_short(T["net"]), "s": f"{won(T['net'])}원", "cls": ""},
            {"l": "구상 미회수 잔액 (전체)", "v": fmt_short(o.os_tot), "s": f"{len(o.oc)}건", "cls": "bad" if truthy(o.os_tot) else "ok"},
            {"l": "귀책 미정 비용 (조사 중)", "v": fmt_short(o.inv_tot), "s": f"{o.inv_n}건 · ", "link": "목록",
             "cls": "warn" if truthy(o.inv_tot) else "", "tip": INV_TIP}]


def nc_rows(db: Db, o: Copq) -> list[dict]:
    """비용 미입력 — [{id, cells: [불량, 협력사, 처리, 수량]}] (100건까지)."""
    return [{"id": d.get("id"), "cells": [def_label(d), sup_name(db, d.get("supplierId")), _esc_s(d.get("disposition")),
                                          f"{_n(num(d.get('qty')))}개"]} for d in o.nc[:LIST_MAX]]


def ncl_rows(db: Db, o: Copq) -> list[dict]:
    """구상 미청구 — [{id, cells: [불량, 협력사, 비용합계]}] (100건까지)."""
    return [{"id": d.get("id"), "cells": [def_label(d), sup_name(db, d.get("supplierId")), f"{won(cost_total(d))}원"]} for d in o.ncl[:LIST_MAX]]


def _n(v) -> str:
    return X.js_num(v)


def _esc_s(v) -> str:
    """${esc(v)} — 없으면 빈 칸."""
    return "" if v is None else X.js_s(v)


def elapsed(db: Db, d: dict):
    """청구일부터 오늘까지 날 수 (청구일이 없으면 None) · 배지 색 (60일 넘으면 bad, 30일 넘으면 warn)."""
    rq = d["claim"].get("reqDate")
    if not truthy(rq):
        return None, ""
    try:
        el = diff_days(rq, db.today)
    except (TypeError, ValueError):       # 날짜가 아니면 v6 은 NaN일 (회색)
        return "NaN", "mut"
    return el, "bad" if el > 60 else "warn" if el > 30 else "mut"


def oc_rows(db: Db, o: Copq) -> list[dict]:
    """미회수 · 이의 — [{id, sup, label, req, el, el_cls, reqAmt, agree, recv, os, st, st_cls, reason}]."""
    out = []
    for d in o.oc:
        c = d["claim"]
        el, cls = elapsed(db, d)
        st = claim_status(d)
        out.append({"id": d.get("id"), "sup": sup_name(db, d.get("supplierId")), "label": def_label(d), "req": _esc_s(c.get("reqDate")),
                    "el": el, "el_cls": cls, "reqAmt": won(c.get("reqAmt")), "agree": won(c["agreeAmt"]) if truthy(c.get("agreeAmt")) else "",
                    "recv": won(c["recvAmt"]) if truthy(c.get("recvAmt")) else "", "os": won(outstanding(d)), "st": st, "st_cls": CLAIM_CLS.get(st, ""),
                    "reason": _esc_s(c.get("disputeReason")) if truthy(c.get("dispute")) and truthy(c.get("disputeReason")) else ""})
    return out


def detail_rows(o: Copq) -> list[list[str]]:
    """월별 상세 — 달마다 [월, 항목…(0 이면 빈 칸), 내부실패, 외부실패, 합계, 회수, 순손실] + 합계 줄."""
    out = [[r["m"]] + [won(r[c]) if truthy(r[c]) else "" for c in COST_CATS] + [won(r[k]) for k in ("int", "ext", "tot", "rec", "net")] for r in o.rows]
    out.append(["합계"] + [won(o.T[c]) for c in COST_CATS] + [won(o.T[k]) for k in ("int", "ext", "tot", "rec", "net")])
    return out


def bar_card(o: Copq) -> dict:
    """월별 실패비용 막대 (v6 barChart, fmt: won)."""
    return {"kind": "bar", "labels": [m[5:] + "월" for m in o.months], "fmt": won,
            "series": [{"name": n, "values": [r[k] for r in o.rows], "color": col} for n, k, col in SERIES]}


# ---- '비용 없음' (v6 markNoCost) ----
def mark_no_cost(db: Db, did: str, now: str | None = None) -> Built:
    now = now or now_iso()
    if not db.by_id("defects", did):
        return Built()
    colls = _work_copy(db)
    d = next(x for x in colls["defects"] if x.get("id") == did)
    d["noCost"] = True
    d["updatedAt"] = now
    if not truthy(d.get("createdAt")):
        d["createdAt"] = now
    _after_save(db, colls, db.today, now)
    return Built(changes=_changed(db, colls), record=d, message=NO_COST_MSG)


# ---- 엑셀 (v6 exportCopqCSV · exportClaimCSV — downloadCSV 는 xlsx 로 받음) ----
def export_copq(db: Db, y: str) -> tuple[str, bytes]:
    rows = []
    for d in db.defects:
        for c in _costs(d):
            if _st(or_(c.get("date"), d.get("date"))).startswith(y):
                rows.append([or_(c.get("date"), d.get("date")), "외부실패" if is_ext(d) or c.get("cat") == "고객클레임" else "내부실패", c.get("cat"),
                             "" if c.get("qty") is None else c.get("qty"), "" if c.get("price") is None else c.get("price"), num(c.get("amt")),
                             or_(c.get("basis"), ""), or_(c.get("memo"), ""), d.get("date"), d.get("source"), sup_name(db, d.get("supplierId")),
                             d.get("partNo"), d.get("partName"), d.get("type"), d.get("qty"), d.get("resp")])
    rows.sort(key=lambda r: root_key("undefined" if r[0] is None else X.js_s(r[0])))
    return X.download_xlsx(f"COPQ_비용내역_{y}.csv", [list(COPQ_HEAD)] + rows)


def export_claim(db: Db) -> tuple[str, bytes]:
    L = sorted((d for d in db.defects if claim_status(d)), key=lambda d: root_key(_st(d["claim"].get("reqDate"))))
    rows = [list(CLAIM_HEAD)]
    for d in L:
        c = d["claim"]
        rows.append([sup_name(db, d.get("supplierId")), d.get("date"), d.get("partNo"), d.get("partName"), d.get("type"), cost_total(d),
                     c.get("reqDate"), c.get("reqAmt"), c.get("agreeDate"), c.get("agreeAmt"), c.get("recvDate"), c.get("recvAmt"), c.get("method"),
                     outstanding(d), claim_status(d), c.get("disputeReason"), c.get("waiveReason"), c.get("memo")])
    return X.download_xlsx(f"구상관리_{db.today}.csv", rows)
