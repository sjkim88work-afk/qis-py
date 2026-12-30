"""협력사 품질 (6단계-다1) — 협력사별 품질 현황 (기간 · 등급 · 정렬), 월별 입고수량 현황, 협력사 품질 이력 카드, 연락처 카드
(v6.1 supplier/18-supplier.js supStats · renderSup · rcvOverview · supDetail · contactTable · contactCard, master/20-master-data.js msSort · SQ_G,
core/01-util.js ensureContacts · costRange · recvRange).

모두 읽기만 함 (기록을 바꾸지 않음). 결과가 v6.1 과 같은지는 tests/test_sup_golden.py.
입고 내역 · 월별 입고수량 가져오기 · 직접 입력 · 엑셀 내보내기는 6단계-다2 (qis/domain/rcv.py). '+ 협력사' · '협력사 정보 수정' · 연락처 '수정' 은 기준정보 창 (6단계-마1, qis/domain/master.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cmp_to_key

from . import progress as P
from . import rules as R
from .cost import outstanding
from .collate import kcmp, ko_key
from .defect_list import won
from .js import diff_days, js_round, js_str, js_trim, locale_num, num, number, or_, s, truthy
from .model import Db
from .ncr_form import latest_eval
from .ncr_list import ST_CLS
from .ppm import last_months, ppm_counts, ppm_qty, rcv_sum, rcv_sum_range

GRADE_CLS = {"A": "ok", "B": "inf", "C": "warn", "D": "bad", "-": "mut"}
EMPTY = "협력사를 먼저 등록하세요 (기준정보 탭)."
RCV_EMPTY = "협력사가 없습니다."
# 표 머리 (열쇠, 글, 숫자 칸, 풍선 도움말) — v6 sth('supq', …)
HEAD = [("name", "협력사", False, ""), ("items", "주요 품목", False, ""), ("cnt", "불량건수", True, ""), ("nA", "A등급", True, ""),
        ("qty", "불량수량", True, ""), ("rcv", "입고수량", True, ""), ("ppm", "PPM", True, ""), ("grade", "등급", False, ""),
        ("ncr", "NCR", True, ""), ("open", "미종결", True, ""), ("late", "회신지연", True, ""), ("avgReply", "평균 회신(일)", True, ""),
        ("avgEval", "대책서 평균", True, "기간 내 NCR의 최종 대책서 평가 평균"), ("firstPass", "1차 승인율", True, "1차 제출에서 바로 승인된 비율"),
        ("escN", "에스컬레이션", True, "보완요청·반려·검증 무효가 기준 횟수 이상인 NCR 수"),
        ("pen", "감점", True, "기간 내 NCR의 협력사 평가 감점 합계"), ("cost", "COPQ(원)", True, ""), ("rec", "회수(원)", True, ""),
        ("os", "미회수(원)", True, "현재 기준 미회수 잔액")]
C_HEAD = ["역할", "이름", "부서/직급", "전화", "휴대폰", "이메일", "비고"]


# ---- 글자 순서: v6 localeCompare(…, 'ko') · kcmp — qis/domain/collate.py ----


def ms_sort(lst: list, k: str, d: int, getters: dict) -> list:
    """v6 msSort — 빈 값 ('' · null) 은 방향과 상관없이 끝, 숫자끼리는 크기, 아니면 kcmp. 같으면 원래 순서."""
    g = getters.get(k) or (lambda x: "")

    def cmp(x, y):
        a, b = g(x), g(y)
        ea, eb = a == "" or a is None, b == "" or b is None
        if ea or eb:
            return 0 if ea and eb else 1 if ea else -1
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
            r = (a > b) - (a < b)
        else:
            r = kcmp(a, b)
        return r * d
    return sorted(lst, key=cmp_to_key(cmp))


def default_dir(k: str) -> int:
    """v6 msClick — 처음 누르면 숫자 칸은 큰 것부터 (협력사 · 품목 · 등급은 작은 것부터)."""
    return 1 if k in ("name", "items", "grade") else -1


# ---- 협력사별 품질 현황 (v6 supStats) ----
def _cmp_set(x: float, S: dict, k: str, op) -> bool:
    """JS 의 `x <= S.k` — 글자는 숫자로, 숫자가 아니면 거짓, null 은 0 (설정은 읽을 때 기본값이 채워져 없는 칸은 없음)."""
    n = number(S.get(k))
    return n is not None and op(x, n)


def _le(x, S, k):
    return _cmp_set(x, S, k, lambda a, b: a <= b)


def _ge(x, S, k):
    return _cmp_set(x, S, k, lambda a, b: a >= b)


def _in(v, f: str, t: str) -> bool:
    return isinstance(v, str) and f <= v <= t


def cost_range(d: dict, f: str, t: str):
    a = 0
    for c in d.get("costs") or []:
        x = s(or_(c.get("date"), d.get("date"), ""))
        if f <= x <= t:
            a = a + num(c.get("amt"))
    return a


def recv_range(d: dict, f: str, t: str):
    c = d.get("claim") if isinstance(d.get("claim"), dict) else {}
    x = s(or_(c.get("recvDate"), c.get("agreeDate"), c.get("reqDate"), d.get("date"), ""))
    return num(c.get("recvAmt")) if f <= x <= t else 0


def sup_stats(db: Db, frm: str, to: str) -> list[dict]:
    S = db.settings
    ds = [d for d in db.defects if _in(d.get("date"), frm, to)]
    mf, mt = frm[:7], to[:7]
    esc_n = num(S.get("escCount")) or 2
    out = []
    for sp in db.c["suppliers"]:
        sid = sp.get("id")
        sq = [d for d in ds if d.get("supplierId") == sid and ppm_counts(d)]
        qty = 0
        for d in sq:
            qty = qty + ppm_qty(db, d)
        rcv = rcv_sum_range(db, sid, mf, mt)
        ppm = (qty / rcv) * 1e6 if truthy(rcv) else None
        ns = [n for n in db.ncrs if n.get("supplierId") == sid and _in(n.get("issueDate"), frm, to)]
        replied = [n for n in ns if truthy(n.get("requestDate")) and truthy(n.get("replyDate"))]
        tot = 0
        for n in replied:
            tot = tot + diff_days(n["requestDate"], n["replyDate"])
        avg_reply = tot / len(replied) if replied else None
        late = sum(1 for n in ns if R.ncr_flags(db, n)["replyLate"] or (R.ncr_forced(n) and R.ncr_no_reply(db, n)) or (truthy(n.get("replyDate")) and truthy(n.get("dueDate"))
                                                                         and s(n["replyDate"]) > s(n["dueDate"])))
        grade = "-" if ppm is None else "A" if _le(ppm, S, "gradeA") else "B" if _le(ppm, S, "gradeB") else \
            "C" if _le(ppm, S, "gradeC") else "D"
        evs = [e for e in (latest_eval(db, n) for n in ns) if e]
        first = [e for e in (next((x for x in (n.get("evals") or []) if isinstance(x, dict) and R.eval_done(x)), None) for n in ns) if e]
        a = 0
        for e in evs:
            a = a + R.eval_score(e)
        avg_eval = a / len(evs) if evs else None
        first_pass = sum(1 for e in first if R.eval_verdict(db, e) == "승인") / len(first) if first else None
        pen = 0
        for n in ns:
            if R.ncr_status(n) == "종결":
                pen = pen + num(n.get("penalty"))
        mine = [d for d in db.defects if d.get("supplierId") == sid]
        cost = rec = os_ = 0
        for d in mine:
            cost = cost + cost_range(d, frm, to)
            rec = rec + recv_range(d, frm, to)
            os_ = os_ + outstanding(d)
        out.append({"s": sp, "nA": sum(1 for d in sq if R.sev_of(db, d)["grade"] == "A"), "pen": pen,
                    "escN": sum(1 for n in ns if R.ncr_rejects(db, n) >= esc_n), "avgEval": avg_eval, "firstPass": first_pass, "nEval": len(evs),
                    "cnt": len(sq), "qty": qty, "rcv": rcv, "ppm": ppm, "ncr": len(ns), "open": sum(1 for n in ns if R.ncr_status(n) != "종결"),
                    "late": late, "avgReply": avg_reply, "cost": cost, "rec": rec, "os": os_, "grade": grade})
    out.sort(key=lambda x: ko_key(x["s"].get("name")))
    out.sort(key=lambda x: (-x["qty"], -x["cnt"]))
    return out


def _opt(v):
    return "" if v is None else v


SQ_G = {"name": lambda x: or_(x["s"].get("name"), ""), "items": lambda x: or_(x["s"].get("items"), ""), "cnt": lambda x: x["cnt"],
        "nA": lambda x: x["nA"], "qty": lambda x: x["qty"], "rcv": lambda x: x["rcv"] or "", "ppm": lambda x: _opt(x["ppm"]),
        "grade": lambda x: "" if x["grade"] == "-" else x["grade"], "ncr": lambda x: x["ncr"], "open": lambda x: x["open"],
        "late": lambda x: x["late"], "avgReply": lambda x: _opt(x["avgReply"]), "avgEval": lambda x: _opt(x["avgEval"]),
        "firstPass": lambda x: _opt(x["firstPass"]), "escN": lambda x: x["escN"], "pen": lambda x: x["pen"], "cost": lambda x: x["cost"],
        "rec": lambda x: x["rec"], "os": lambda x: x["os"]}


@dataclass
class SupFilter:
    frm: str = ""
    to: str = ""
    k: str = ""          # 정렬 열쇠 (v6 msState.supq)
    d: int = 1


def default_filter(db: Db) -> SupFilter:
    """v6 state.supFrom · supTo — 올해 1월 1일 ~ 오늘."""
    return SupFilter(frm=db.today[:4] + "-01-01", to=db.today)


def rows(db: Db, f: SupFilter) -> list[dict]:
    st = sup_stats(db, f.frm, f.to)
    return ms_sort(st, f.k, f.d, SQ_G) if f.k else st


def _fixed1(v: float) -> str:
    from decimal import ROUND_HALF_UP, Decimal
    d = Decimal(abs(v)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return ("-" if v < 0 and d != 0 else "") + f"{d:f}"


def cells(db: Db, x: dict) -> list[dict]:
    """한 줄의 칸 — {t: 글, cls: 배지 (없으면 ''), sub: 이름 옆 작은 글}."""
    S = db.settings
    sp = x["s"]

    def c(t, cls=""):
        return {"t": t, "cls": cls}
    ev = x["avgEval"]
    ev_cls = "" if ev is None else "ok" if _ge(ev, S, "evalPass") else "warn" if _ge(ev, S, "evalCond") else "bad"
    return [{"t": "" if sp.get("name") is None else js_str(sp.get("name")), "cls": "", "sub": "" if sp.get("code") is None else js_str(sp.get("code"))},
            c("" if sp.get("items") is None else js_str(sp.get("items"))), c(js_str(x["cnt"])),
            c(js_str(x["nA"]), "bad") if x["nA"] else c(""), c(locale_num(x["qty"])),
            c(locale_num(x["rcv"]) if truthy(x["rcv"]) else "-"), c("-" if x["ppm"] is None else locale_num(js_round(x["ppm"]))),
            c(x["grade"], GRADE_CLS[x["grade"]]), c(js_str(x["ncr"])), c(js_str(x["open"]) if x["open"] else ""),
            c(js_str(x["late"]), "bad") if x["late"] else c(""), c("-" if x["avgReply"] is None else _fixed1(x["avgReply"])),
            c("-") if ev is None else c(f"{js_round(ev)}점", ev_cls),
            c("-" if x["firstPass"] is None else f"{js_round(x['firstPass'] * 100)}%"),
            c(js_str(x["escN"]), "bad") if x["escN"] else c(""), c(js_str(x["pen"]), "warn") if x["pen"] else c(""),
            c(won(x["cost"])), c(won(x["rec"])), c(won(x["os"]), "bad") if x["os"] else c("")]


def help_text(db: Db) -> str:
    S = db.settings
    return ("불량건수·A등급·PPM은 협력사 귀책·공동 귀책분만 집계합니다 (사내·고객 귀책과 귀책 조사 중·원인 불명 건은 제외). "
            f"PPM = 불량수량 ÷ 기간 입고수량 × 1,000,000. 등급: A ≤ {js_str(S.get('gradeA'))} / B ≤ {js_str(S.get('gradeB'))} / "
            f"C ≤ {js_str(S.get('gradeC'))} / D 초과 (설정에서 변경). 입고수량이 없으면 PPM·등급은 '-'로 표시됩니다.")


def summary(n: int) -> str:
    return f"협력사별 품질 현황 — {n}개사 · 협력사 이름을 누르면 상세 · 제목 줄을 누르면 정렬"


# ---- 월별 입고수량 현황 (v6 rcvOverview) ----
def rcv_years(db: Db) -> list[str]:
    ys = [db.today[:4]] + [s(or_(r.get("month"), ""))[:4] for r in db.c["receipts"]]
    return sorted({y for y in ys if y}, reverse=True)


def rcv_overview(db: Db, year: str = "", k: str = "", d: int = 1) -> dict:
    y = year or db.today[:4]
    ms = [f"{y}-{i:02d}" for i in range(1, 13)]
    sups = sorted(db.c["suppliers"], key=lambda sp: ko_key(sp.get("name")))
    rs = []
    for sp in sups:
        row = [rcv_sum(db, sp.get("id"), m) for m in ms]
        t = 0
        for q in row:
            t = t + q
        rs.append({"s": sp, "row": row, "tot": t})
    if k:
        g = {"name": lambda x: or_(x["s"].get("name"), ""), "tot": lambda x: x["tot"],
             **{f"m{i + 1}": (lambda x, i=i: x["row"][i] or "") for i in range(12)}}
        rs = ms_sort(rs, k, d, g)
    col = []
    for i in range(12):
        a = 0
        for x in rs:
            a = a + x["row"][i]
        col.append(a)
    gt = 0
    for q in col:
        gt = gt + q
    return {"y": y, "months": ms, "rows": rs, "col": col, "total": gt}


def rcv_head() -> list[tuple[str, str]]:
    return [("name", "협력사")] + [(f"m{i}", f"{i}월") for i in range(1, 13)] + [("tot", "합계")]


# ---- 연락처 (v6 ensureContacts · contactTable · contactCard) ----
def contacts_of(sp: dict) -> list[dict]:
    """v6 ensureContacts — contacts 가 없으면 옛 칸 (contact · phone · email) 으로 한 명 (기록은 바꾸지 않음)."""
    if isinstance(sp.get("contacts"), list):
        return [c for c in sp["contacts"] if isinstance(c, dict)]
    nm, ph, em = (js_trim(js_str(sp.get(k))) if truthy(sp.get(k)) else "" for k in ("contact", "phone", "email"))
    if nm or ph or em:
        return [{"role": "품질 담당", "name": nm or "(이름 미입력)", "dept": "", "phone": or_(sp.get("phone"), ""), "mobile": "",
                 "email": or_(sp.get("email"), ""), "primary": True, "active": True, "since": "", "until": "", "note": ""}]
    return []


def _jsnum(v):
    if v is None:
        return None
    return number(v)


def contact_rows(sp: dict, with_inactive: bool) -> list[dict]:
    L = [c for c in contacts_of(sp) if with_inactive or c.get("active") is not False]

    def cmp(a, b):
        p = (_jsnum(b.get("primary")), _jsnum(a.get("primary")))
        r = p[0] - p[1] if None not in p else 0
        if r:
            return 1 if r > 0 else -1
        return (a.get("active") is False) - (b.get("active") is False)
    L = sorted(L, key=cmp_to_key(cmp))
    t = lambda c, k: "" if c.get(k) is None else js_str(c.get(k))  # noqa: E731
    return [{"role": ("★ " if truthy(c.get("primary")) else "") + t(c, "role"), "name": t(c, "name"),
             "ended": f"{t(c, 'until')} 종료" if c.get("active") is False else "", "dept": t(c, "dept"), "phone": _txt(c.get("phone")),
             "mobile": _txt(c.get("mobile")), "email": _txt(c.get("email")), "note": t(c, "note"),
             "tel": tel_href(c.get("phone")), "tel2": tel_href(c.get("mobile")), "mail": f"mailto:{js_str(c['email'])}" if truthy(c.get("email")) else ""}
            for c in L]


def _txt(v) -> str:
    return js_str(v) if truthy(v) else ""


def tel_href(v) -> str:
    return "tel:" + re.sub(r"[^0-9+]", "", js_str(v)) if truthy(v) else ""


def contact_card(db: Db, sid) -> dict | None:
    sp = db.by_id("suppliers", sid)
    if not sp:
        return None
    log = [x for x in (sp.get("contactLog") if isinstance(sp.get("contactLog"), list) else []) if isinstance(x, dict)]
    log = sorted(log, key=lambda x: s(or_(x.get("ts"), x.get("at"), "")), reverse=True)[:30]
    t = lambda x, k: "" if x.get(k) is None else js_str(x.get(k))  # noqa: E731
    return {"title": f"{js_str(sp.get('name'))} 연락처", "contacts": contact_rows(sp, True),
            "log": [{"at": t(x, "at"), "text": t(x, "text"), "reason": _txt(x.get("reason"))} for x in log]}


# ---- 협력사 품질 이력 카드 (v6 supDetail) ----
def detail(db: Db, sid, frm: str, to: str) -> dict | None:
    sp = db.by_id("suppliers", sid)
    if not sp:
        return None
    ds = [d for d in db.defects if d.get("supplierId") == sid and _in(d.get("date"), frm, to)]
    ds.sort(key=lambda d: s(d.get("date")), reverse=True)
    tm: dict = {}
    for d in ds:
        k = js_str(d.get("type")) if truthy(d.get("type")) else "(미지정)"
        tm[k] = tm.get(k, 0) + num(d.get("qty"))
    ms = last_months(to[:7], 12) if re.match(r"^\d{4}-\d{2}", to) else []
    vals = []
    for m in ms:
        a = 0
        for d in db.defects:
            if d.get("supplierId") == sid and s(or_(d.get("date"), "")).startswith(m):
                a = a + num(d.get("qty"))
        vals.append(a)
    ns = sorted((n for n in db.ncrs if n.get("supplierId") == sid), key=lambda n: s(or_(n.get("issueDate"), "")), reverse=True)
    e = lambda v: "" if v is None else js_str(v)  # noqa: E731

    def ncr_no(d):
        n = next((x for x in db.ncrs if x.get("id") == d.get("ncrId")), None)
        return e(n.get("no")) if n and n.get("no") is not None else ""
    return {"title": f"{js_str(sp.get('name'))} 품질 이력", "help": f"{e(sp.get('code'))} · {e(sp.get('items'))}",
            "contacts": contact_rows(sp, False), "types": tm, "labels": [m[2:].replace("-", ".", 1) for m in ms], "values": vals,
            "def_sec": f"불량 이력 ({frm} ~ {to}, {len(ds)}건)", "ncr_sec": f"NCR 이력 (전체 {len(ns)}건)",
            "defects": [{"id": d.get("id"), "cells": [e(d.get("date")), f"{e(d.get('partNo'))} {e(d.get('partName'))}", e(d.get("type")),
                                                       js_str(num(d.get("qty"))), e(d.get("disposition")), ncr_no(d)]} for d in ds],
            "ncrs": [{"id": n.get("id"), "cells": [e(n.get("no")), e(n.get("issueDate")), e(n.get("title"))], "st": R.ncr_label(n),
                      "cls": ST_CLS.get(R.ncr_label(n), "mut")} for n in ns]}


def detail_more(db: Db, sid) -> dict:
    """품질 이력 카드의 협력사 심사 · 정기검사 (v6.1 에는 없음). 기간과 관계없이 전체, 최근 먼저. 정기검사는 이 협력사 부품의 것."""
    from . import supaudit as SA
    e = lambda v: js_str(v) if v not in (None, "") else ""  # noqa: E731
    au = sorted((a for a in SA.audits(db) if a.get("supplierId") == sid), key=SA.day_of, reverse=True)
    audits = []
    for a in au:
        st, fs, op = SA.state(db, a), SA.findings(a), SA.open_findings(a)
        audits.append({"id": a.get("id"), "st": st.t, "cls": st.cls, "cells": [
            e(a.get("no")), SA.day_of(a), " · ".join(x for x in (e(a.get("kind")), e(a.get("scope"))) if x), e(a.get("result")),
            "" if not fs else f"{len(fs)}건 · 미종결 {len(op)}건" if op else f"{len(fs)}건"]})
    insps = []
    for p in db.c["parts"]:
        if p.get("supplierId") != sid or not truthy(p.get("partNo")):
            continue
        for r in P.insp_of(db, p.get("partNo")):
            d = db.by_id("defects", r["defectId"]) if truthy(r.get("defectId")) else None
            ng = r.get("result") == "불합격"
            insps.append({"id": r.get("id"), "part": p.get("partNo"), "ng": ng, "st": e(r.get("result")), "cls": "bad" if ng else "ok",
                          "cells": [e(r.get("date")), f"{e(p.get('partNo'))} {e(p.get('name'))}".strip(), e(r.get("inspector")),
                                    " ".join(e(r.get("note")).split()), P.def_label(d) if d else ""]})
    insps.sort(key=lambda x: x["cells"][0], reverse=True)
    ng = sum(1 for x in insps if x["ng"])
    return {"audits": audits, "insps": insps, "aud_sec": f"협력사 심사 (전체 {len(audits)}건)",
            "insp_sec": f"정기검사 (전체 {len(insps)}건 · 불합격 {ng}건)"}
