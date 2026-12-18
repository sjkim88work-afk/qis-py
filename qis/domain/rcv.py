"""입고 가져오기 · 입력 · 내보내기 — v6.1 modules/supplier/18-supplier.js 에서 옮김.

- 입고 내역 가져오기 (MES 거래명세서현황, rlSet · rlData · rlRender · rlApply): 줄마다 입고일자 · 품번 · 입고량 · 판정을 저장.
  같은 검사번호 (없으면 거래명세서번호 + 순번) 는 다시 올려도 한 줄 (있으면 갱신).
- 월별 입고수량 가져오기 (riSet · riBuild · riPreview · riCommit): 입고 상세 · 월 합계 · 가로형 (1월~12월 열) 을 협력사 · 월로 합산.
- 직접 입력 · 수정 (editReceipts), 입고 내역 표 (rcvLinesCard), 엑셀 내보내기 (exportSupCSV · exportRcvLinesCSV · 양식).
- 읽기 도움 (core/16-excel-import.js parseDateAny · normH · numC, 20-master-data.js supSplit · supFind).

가져오기는 미리보기 → 한 번에 저장. 파일을 읽지 못하거나 열이 맞지 않으면 아무것도 쓰지 않음.
"""
from __future__ import annotations

import copy
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import cmp_to_key

from . import xlsx as X
from .collate import ko_key, root_key
from .defect_form import (
    Built,
    _after_save,
    _changed,
    _html_num,
    _work_copy,
    now_iso,
    uid,
)
from .js import _JS_WS, js_round, js_trim, locale_num, num, number, or_, truthy
from .model import Db
from .ppm import is_line, last_months, rcv_sum
from .progress import sup_name

_S = "[" + _JS_WS + "]"            # JavaScript 의 \s
_N = "[0-9]"                        # JavaScript 의 \d (파이썬 \d 는 다른 나라 숫자도 맞음)


# ---- 읽기 도움 ----
def js_s(v) -> str:
    """String(v) — 없는 값 (undefined) 은 'undefined'."""
    return "undefined" if v is None else X.js_s(v)


def _pad(n) -> str:
    return X.js_s(n).rjust(2, "0")


def _clean(x):
    """숫자를 저장할 모양으로 (1000.0 → 1000)."""
    if isinstance(x, float) and math.isfinite(x) and x == int(x) and abs(x) < 2 ** 53:
        return int(x)
    return x


def num_c(v):
    """v6 numC — 숫자는 그대로, 글자는 쉼표 · 공백 · '개' · EA 를 빼고 숫자로 (아니면 0)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    t = re.sub("[," + _JS_WS + "개EAea]", "", "" if v is None else X.js_s(v))
    x = number(t)
    return _clean(x) if x is not None and not math.isnan(x) and x != 0 else 0


_NORM_H = re.compile(r"[" + _JS_WS + r"()\[\]._\-:#*]")


def norm_h(h) -> str:
    """v6 normH — 제목 비교용: 소문자 · 공백 · 괄호 · 점 · 밑줄 · 하이픈 · 콜론 · # · * 뺌."""
    return _NORM_H.sub("", ("" if h is None else X.js_s(h)).lower())


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def parse_date_raw(v, today: str):
    """v6 parseDateRaw — 'YYYY-MM-DD' · None (못 읽음) · '' (빈 값). 엑셀 날짜 번호 (20000~80000) 도 읽음."""
    if v is None or v == "":
        return ""
    if _is_num(v) or re.match(f"^{_N}{{5}}(\\.{_N}+)?\\Z", js_trim(X.js_s(v))):
        n = v if _is_num(v) else number(js_trim(X.js_s(v)))
        if n is not None and 20000 < n < 80000:
            ms = math.floor((n - 25569) * 864e5 + 0.5)
            d = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=ms)
            return f"{d.year}-{d.month:02d}-{d.day:02d}"
    s = js_trim(X.js_s(v))
    m = re.match(f"^({_N}{{4}})[.\\-/년{_JS_WS}]+({_N}{{1,2}})[.\\-/월{_JS_WS}]+({_N}{{1,2}})", s)
    if m:
        return f"{m[1]}-{_pad(int(m[2]))}-{_pad(int(m[3]))}"
    m = re.match(f"^({_N}{{2}})[.\\-/]({_N}{{1,2}})[.\\-/]({_N}{{1,2}})\\Z", s)
    if m:
        return f"20{m[1]}-{_pad(int(m[2]))}-{_pad(int(m[3]))}"
    m = re.match(f"^({_N}{{4}})({_N}{{2}})({_N}{{2}})\\Z", s)
    if m:
        return f"{m[1]}-{m[2]}-{m[3]}"
    m = re.match(f"^({_N}{{1,2}})[.\\-/]({_N}{{1,2}})\\Z", s)
    if m:
        return f"{today[:4]}-{_pad(int(m[1]))}-{_pad(int(m[2]))}"
    return None


def parse_date_any(v, today: str):
    """v6 parseDateAny — parseDateRaw 결과가 없는 날짜 (2-30 · 13월 · 0099년 등) 면 None."""
    r = parse_date_raw(v, today)
    if not r:
        return r
    y, m, d = (int(x) for x in r.split("-"))
    if y < 100:                                  # new Date(50, …) 는 1950 년 → v6 은 없는 날짜로 봄
        return None
    try:
        date(y, m, d)
    except ValueError:
        return None
    return r


def parse_month_any(v, year, today: str) -> str:
    """v6 parseMonthAny — 'YYYY-MM' 또는 ''. 숫자 (엑셀 날짜 · 202609 · 1~12) · 'YYYY.M' · 'YY년 M월' · 'M월' · 날짜."""
    if v is None or v == "":
        return ""
    if _is_num(v):
        if 20000 < v < 80000:
            d = parse_date_any(v, today)
            return d[:7] if d else ""
        if 200001 <= v <= 209912:
            t = X.js_s(v)
            return f"{t[:4]}-{t[4:]}"
        if 1 <= v <= 12 and truthy(year):
            return f"{year}-{_pad(v)}"
        return ""
    s = js_trim(X.js_s(v))
    m = re.match(f"^({_N}{{4}}){_S}*[.\\-/년]{_S}*({_N}{{1,2}}){_S}*월?\\Z", s)
    if m:
        return f"{m[1]}-{_pad(int(m[2]))}"
    m = re.match(f"^({_N}{{4}})({_N}{{2}})\\Z", s)
    if m and 1 <= int(m[2]) <= 12:
        return f"{m[1]}-{m[2]}"
    m = re.match(f"^({_N}{{2}}){_S}*[.\\-/년]{_S}*({_N}{{1,2}}){_S}*월?\\Z", s)
    if m:
        return f"20{m[1]}-{_pad(int(m[2]))}"
    m = re.match(f"^({_N}{{1,2}}){_S}*월\\Z", s)
    if m and truthy(year) and int(m[1]) <= 12:
        return f"{year}-{_pad(int(m[1]))}"
    d = parse_date_any(s, today)
    return d[:7] if d else ""


def _low(v) -> str:
    return X.js_s(v).lower()


def sup_norm(x) -> str:
    return re.sub(f"{_S}|\\(주\\)|㈜|주식회사|\\(유\\)|유한회사", "", X.js_s(x) if truthy(x) else "").lower()


def find_supplier(db: Db, name, code):
    """v6 findSupplier — 코드 (대소문자 무시) → 이름 그대로 → 이름에서 (주) · 공백 등을 뺀 것."""
    S = db.c["suppliers"]
    if truthy(code):
        c = js_trim(X.js_s(code)).lower()
        sp = next((x for x in S if truthy(x.get("code")) and js_trim(X.js_s(x["code"])).lower() == c), None)
        if sp:
            return sp
    if truthy(name):
        n, t = sup_norm(name), js_trim(X.js_s(name))
        return next((x for x in S if x.get("name") == t), None) or next((x for x in S if sup_norm(x.get("name")) == n), None)
    return None


def sup_split(v):
    m = re.match(r"^\[?([A-Za-z0-9-]{2,})\]?" + _S + r"*[:：\-]" + _S + r"*(.+)\Z", js_trim(X.js_s(v) if truthy(v) else ""), re.DOTALL)
    return {"code": m[1], "name": js_trim(m[2])} if m else None


def sup_find(db: Db, v):
    """v6 supFind — 'CODE: 이름' · 코드 · 이름 · 약어 (대소문자 무시)."""
    v = js_trim(X.js_s(v) if truthy(v) else "")
    if not v:
        return None
    S = db.c["suppliers"]
    sp = sup_split(v)
    if sp:
        x = next((s for s in S if truthy(s.get("code")) and X.js_s(s["code"]) == sp["code"]), None)
        if x:
            return x
        v = sp["name"]
    lo = v.lower()
    return (next((s for s in S if truthy(s.get("code")) and _low(s["code"]) == lo), None)
            or next((s for s in S if _low(or_(s.get("name"), "")) == lo), None)
            or next((s for s in S if truthy(s.get("short")) and _low(s["short"]) == lo), None))


def sup_by_id(db: Db, sid):
    return next((x for x in db.c["suppliers"] if x.get("id") == sid), None)


def part_by_no(db: Db, no):
    return next((p for p in db.c["parts"] if p.get("partNo") == no), None)


def has_lines(db: Db, sid, m) -> bool:
    return any(is_line(r) and r.get("supplierId") == sid and r.get("month") == m for r in db.c["receipts"])


def _touch(r: dict, now: str) -> dict:
    r["updatedAt"] = now
    if not truthy(r.get("createdAt")):
        r["createdAt"] = now
    return r


def _new_sup(sid: str, name: str, note: str, now: str) -> dict:
    return _touch({"id": sid, "code": "", "name": name, "items": "", "contact": "", "phone": "", "email": "", "note": note,
                   "contacts": [], "contactLog": []}, now)


def _ids(ids):
    return ids if ids is not None else uid


# ---- 입고 내역 (MES 거래명세서현황) ----
RCV_HEAD = "선택\t사업장\t협력사\t거래명세서번호\t순번\t입고일자\t검사번호\t차종\t품번\t품명\t입고량\t단위\t판정\t검사자\t비고\t관리자확인\t확인일자"
RL_F = [("sup", "협력사", True), ("supCode", "협력사 코드", False), ("plant", "사업장", False), ("docNo", "거래명세서번호", False),
        ("seq", "순번", False), ("date", "입고일자", True), ("inspNo", "검사번호", False), ("model", "차종", False),
        ("partNo", "품번", True), ("partName", "품명", False), ("qty", "입고량", True), ("unit", "단위", False),
        ("verdict", "판정", False), ("inspector", "검사자", False), ("note", "비고", False), ("mgrOk", "관리자확인", False),
        ("mgrDate", "확인일자", False)]
RL_T = [(k, re.compile(p)) for k, p in [
    ("supCode", r"(협력사|업체|거래처|공급사|vendor).*(코드|code)"),
    ("docNo", r"거래명세|명세서|전표|invoice|납품서|송장"),
    ("inspNo", r"검사번호|검사no|inspno|lot"),
    ("inspector", r"검사자|검사원|inspector"),
    ("verdict", r"판정|결과|result|judg"),
    ("mgrDate", r"확인일"),
    ("mgrOk", r"관리자확인|^확인\Z"),
    ("date", r"입고일|납품일|입고일자|^일자\Z|date"),
    ("seq", r"^순번\Z|^no\.?\Z|^seq|항번"),
    ("plant", r"사업장|공장|plant"),
    ("sup", r"협력사|업체|거래처|공급사|vendor|supplier"),
    ("model", r"차종|model|vehicle"),
    ("partNo", r"^품번\Z|부품번호|품목코드|자재코드|partno|^part\Z"),
    ("partName", r"품명|부품명|품목명|description"),
    ("qty", r"입고량|입고수량|수량|qty|quantity"),
    ("unit", r"단위|unit|uom"),
    ("note", r"비고|remark|note|메모"),
]]
RL_HELP = ("MES 거래명세서현황을 엑셀(.xlsx) · CSV로 올리거나, 화면의 표를 복사해 아래 제목행 다음 줄에 붙여넣으세요 (Ctrl+V).\n"
           "줄마다 입고일자 · 품번 · 입고량 · 판정을 저장하고, 협력사 · 월별 입고수량(PPM 분모)은 이 내역 합계로 자동 계산합니다. "
           "같은 검사번호(없으면 거래명세서번호 + 순번)는 다시 올려도 한 번만 들어갑니다.")
RL_EMPTY = "제목행 아래에 데이터를 붙여넣으세요."


def rcv_key(r: dict) -> str:
    if truthy(r.get("inspNo")):
        return "I:" + js_s(r["inspNo"])
    return "D:" + js_s(or_(r.get("docNo"), "")) + "#" + js_s(or_(r.get("seq"), ""))


def rl_code(v) -> str:
    """'G: 합격' → '합격', 'EA: 개별' → '개별'."""
    return js_trim(re.sub(f"^{_S}*[A-Za-z0-9]+{_S}*:{_S}*", "", X.js_s(v) if truthy(v) else "", count=1))


def rl_unit(v) -> str:
    t = X.js_s(v) if truthy(v) else ""
    m = re.match(f"^{_S}*([A-Za-z]+){_S}*:", t)
    return m[1].upper() if m else js_trim(t)


_NG = re.compile(r"불합격|reject|^N\b|^B\b|ng", re.IGNORECASE | re.ASCII)
_CON = re.compile(r"특채|조건부|concession", re.IGNORECASE | re.ASCII)
_OK = re.compile(r"합격|pass|^G\b|ok", re.IGNORECASE | re.ASCII)


def rl_verdict(v) -> str:
    t = js_trim(X.js_s(v) if truthy(v) else "")
    if not t:
        return ""
    if _NG.search(t):
        return "불합격"
    if _CON.search(t):
        return "특채"
    if _OK.search(t):
        return "합격"
    return rl_code(t)


def rl_auto_map(h: list) -> dict:
    m, used = {}, set()
    cells = [re.sub(f"{_S}+", "", X.js_s(c) if truthy(c) else "").lower() for c in h]
    for k, t in RL_T:
        for i, c in enumerate(cells):
            if i in used:
                continue
            if t.search(c):
                m[k] = i
                used.add(i)
                break
    return m


@dataclass
class RlState:
    rows: list = field(default_factory=list)
    hdr: int = 0
    map: dict = field(default_factory=dict)
    name: str = ""
    add_sup: bool = False


def rl_set(st: RlState, rows: list, name: str) -> bool:
    """v6 rlSet — 칸을 글자로 (앞뒤 공백 빼고), 처음 15줄 중 열을 가장 많이 알아본 줄을 제목행으로.
    데이터가 2줄 미만이면 False (v6 은 전의 내용을 남기지만 여기서는 비움 — 안내와 다른 내용이 등록되지 않게)."""
    rows = [[js_trim(X.js_s(c)) for c in (r or [])] for r in (rows or [])]
    if sum(1 for r in rows if any(r)) < 2:
        st.rows, st.hdr, st.map, st.name = [], 0, {}, ""
        return False
    best, bh = -1, 0
    for i, r in enumerate(rows[:15]):
        c = len(rl_auto_map(r))
        if c > best:
            best, bh = c, i
    st.rows, st.hdr, st.map, st.name = rows, bh, rl_auto_map(rows[bh]), name
    return True


def rl_data(db: Db, st: RlState) -> tuple[list[dict], dict]:
    """v6 rlData — 등록할 줄 (같은 열쇠는 뒤의 줄) 과 건너뛴 수."""
    m = st.map

    def g(r, k):
        i = m.get(k)
        return js_trim(X.js_s(r[i])) if i is not None and i >= 0 and i < len(r) else ""

    out: dict[str, dict] = {}
    skip = {"nodate": 0, "noqty": 0, "nosup": 0}
    for r in st.rows[st.hdr + 1:]:
        if not any(r):
            continue
        pn = g(r, "partNo")
        if not pn:
            continue
        d = parse_date_any(g(r, "date"), db.today)
        if not d:
            skip["nodate"] += 1
            continue
        qty = num_c(g(r, "qty"))
        if not qty > 0:
            skip["noqty"] += 1
            continue
        sup_t, code_t = g(r, "sup"), g(r, "supCode")
        sp = (code_t and sup_find(db, code_t)) or (sup_t and (sup_find(db, sup_t) or find_supplier(db, rl_code(sup_t) or sup_t, ""))) or None
        if not sp:
            pt = part_by_no(db, pn)
            if pt and truthy(pt.get("supplierId")):
                sp = sup_by_id(db, pt["supplierId"])
        o = {"kind": "line", "supplierId": sp["id"] if sp else "", "_sup": "" if sp else (rl_code(sup_t) or sup_t or code_t),
             "month": d[:7], "date": d, "docNo": g(r, "docNo"), "seq": g(r, "seq"), "inspNo": g(r, "inspNo"),
             "plant": rl_code(g(r, "plant")) or g(r, "plant"), "model": g(r, "model"), "partNo": pn, "partName": g(r, "partName"),
             "qty": qty, "unit": rl_unit(g(r, "unit")), "verdict": rl_verdict(g(r, "verdict")), "inspector": g(r, "inspector"),
             "note": g(r, "note"), "mgrOk": g(r, "mgrOk"), "mgrDate": parse_date_any(g(r, "mgrDate"), db.today) or ""}
        if not sp and not o["_sup"]:
            skip["nosup"] += 1
            continue
        out[rcv_key(o)] = o
    L = list(out.values())
    for o in L:
        k = rcv_key(o)
        ex = next((x for x in db.c["receipts"] if is_line(x) and rcv_key(x) == k), None)
        o["_st"] = "갱신" if ex else "신규"
        o["_ex"] = ex
    return L, skip


def _uniq(xs):
    return list(dict.fromkeys(xs))


def rl_view(db: Db, st: RlState) -> dict:
    """v6 rlRender — 열 연결 · 안내 · 미리보기 (12줄)."""
    h = st.rows[st.hdr] if st.rows else []
    L, skip = rl_data(db, st)
    need = [f for f in RL_F if f[2] and st.map.get(f[0]) is None and not (f[0] == "sup" and st.map.get("supCode") is not None)]
    no_sup = _uniq(o["_sup"] for o in L if not o["supplierId"])
    n_new = sum(1 for o in L if o["_st"] == "신규")
    months = sorted(_uniq(o["month"] for o in L))
    ng = sum(1 for o in L if o["verdict"] == "불합격")
    cols = [f for f in RL_F if st.map.get(f[0]) is not None and f[0] not in ("mgrOk", "mgrDate", "plant", "supCode")]
    if need:
        lines = [" · ".join(f[1] for f in need) + " 열을 고르세요."]
    elif L:
        l1 = f"{len(L)}줄 — 신규 {n_new} · 갱신 {len(L) - n_new} · 대상 월 {', '.join(months)}"
        if ng:
            l1 += f" · 불합격 {ng}줄"
        if skip["nodate"] or skip["noqty"]:
            l1 += f" · 날짜 · 수량 없는 {skip['nodate'] + skip['noqty']}줄 건너뜀"
        lines = [l1]
        if no_sup:
            lines.append(f"⚠ 기준정보에서 찾지 못한 협력사 {len(no_sup)}곳: {', '.join(no_sup[:6])}{' …' if len(no_sup) > 6 else ''} — "
                         + ("새로 추가해서 등록합니다." if st.add_sup
                            else "이 줄들은 건너뜁니다 (위의 ‘새로 추가’를 체크하거나, 협력사 기준정보에 약어 · 코드를 넣으세요)."))
        lines.append("등록하면 이 협력사 · 월의 입고수량은 입고 내역 합계로 바뀝니다 (직접 입력한 월 합계 대신).")
    else:
        lines = ["읽은 줄이 없습니다. 열 연결을 확인하세요."]
    rows = []
    for o in L[:12]:
        cells = []
        for f, _, _ in cols:
            if f == "sup":
                cells.append((sup_name(db, o["supplierId"]), "") if o["supplierId"] else (f"{o['_sup']} ?", "bad"))
            elif f == "qty":
                cells.append((locale_num(o["qty"]), ""))
            elif f == "verdict":
                cells.append((o["verdict"] or "-", "bad" if o["verdict"] == "불합격" else "ok" if o["verdict"] == "합격" else "mut"))
            else:
                cells.append((o[f], ""))
        rows.append({"st": o["_st"], "cls": "ok" if o["_st"] == "신규" else "inf", "cells": cells})
    return {"name": st.name, "hdr": st.hdr, "head": [X.js_s(c) or f"열 {i + 1}" for i, c in enumerate(h)],
            "ok": not need and bool(L), "lines": lines, "cols": [f[1] for f in cols], "rows": rows,
            "more": f"{len(L)}줄 중 12줄 미리보기" if len(L) > 12 else "", "n": len(L)}


def rl_apply(db: Db, st: RlState, now: str | None = None, ids: Callable[[], str] | None = None) -> Built:
    """v6 rlApply — 새 줄은 추가, 같은 열쇠의 줄은 갱신. '새로 추가' 면 없는 협력사를 만듦 (이름이 같으면 한 곳)."""
    now, ids = now or now_iso(), _ids(ids)
    L, _ = rl_data(db, st)
    if not L:
        return Built(error="등록할 내역이 없습니다")
    colls = _work_copy(db)
    sups = colls["suppliers"] = copy.deepcopy(db.c["suppliers"])
    recs = colls["receipts"] = copy.deepcopy(db.c["receipts"])
    pos = {id(x): i for i, x in enumerate(db.c["receipts"])}
    a = u = ns = sk = 0
    for o in L:
        sid = o["supplierId"]
        if not sid:
            if not st.add_sup:
                sk += 1
                continue
            sp = next((x for x in sups if x.get("name") == o["_sup"]), None)
            if not sp:
                sp = _new_sup(ids(), o["_sup"], "입고 내역 가져오기 때 자동 추가", now)
                sups.append(sp)
                ns += 1
            sid = sp["id"]
        rec = {k: v for k, v in o.items() if k not in ("_st", "_ex", "_sup")}
        rec["supplierId"] = sid
        if o["_ex"] is not None:
            x = recs[pos[id(o["_ex"])]]
            x.update(rec)
            _touch(x, now)
            u += 1
        else:
            recs.append(_touch({"id": ids(), **rec, "src": st.name}, now))
            a += 1
    _after_save(db, colls, db.today, now)
    msg = f"입고 내역 신규 {a} · 갱신 {u}" + (f" · 협력사 {ns}곳 추가" if ns else "") + (f" · 협력사 미확인 {sk}줄 제외" if sk else "")
    return Built(changes=_changed(db, colls), message=msg, offer=f"입고 내역 가져오기: 신규 {a} · 갱신 {u}")


# ---- 월별 입고수량 가져오기 ----
RCV_FIELDS = [
    ("sup", "협력사명", ["협력사", "협력사명", "업체", "업체명", "거래처", "거래처명", "공급사", "공급업체", "vendor", "supplier"]),
    ("code", "협력사코드", ["협력사코드", "업체코드", "거래처코드", "공급사코드", "vendorcode"]),
    ("part", "품번", ["품번", "부품번호", "품목코드", "자재코드", "자재번호", "partno", "material"]),
    ("date", "입고일자", ["입고일", "입고일자", "일자", "날짜", "전기일", "입고일시", "date"]),
    ("month", "월", ["월", "년월", "입고월", "기준월", "연월", "month"]),
    ("qty", "입고수량", ["입고수량", "수량", "입고량", "입고qty", "합격수량", "qty", "quantity"]),
]
RI_HELP = ("ERP에서 받은 입고 실적 엑셀(.xlsx)·CSV를 올리거나 범위를 복사해 붙여넣으세요. 다음 형식을 자동 인식합니다.\n"
           "① 입고 상세 (입고일자 · 협력사 또는 품번 · 수량) → 협력사·월별로 자동 합산   ② 월 합계 (협력사 · 월 · 수량)   "
           "③ 가로형 (협력사 행 × 1월~12월 열)\n협력사명이 없고 품번만 있으면 부품 기준정보의 협력사로 연결합니다.")
RI_FEW = "제목행과 데이터가 있는 범위를 넣으세요"
TEMPLATE = ("입고수량_가져오기_양식.csv", [["협력사", "월", "입고수량"], ["대성정밀", "2026-09", "12000"], ["한일스프링", "2026-09", "8000"]])


def rcv_auto_map(h: list, year, today: str) -> list[str]:
    """v6 rcvAutoMap — 열마다 '' · 'sup' · 'code' · 'part' · 'date' · 'month' · 'qty' · 'm:YYYY-MM' (가로형 월 열)."""
    mp, used = [""] * len(h), set()
    for i, x in enumerate(h):
        n = norm_h(x)
        if not n:
            continue
        f = next((k for k, _, al in RCV_FIELDS if k not in used and any(norm_h(a) == n for a in al)), None)
        if f:
            mp[i] = f
            used.add(f)
    for i, x in enumerate(h):
        if mp[i]:
            continue
        n = norm_h(x)
        if not n or parse_month_any(x, "", today):
            continue
        f = next((k for k, _, al in RCV_FIELDS if k not in used and any(len(norm_h(a)) > 1 and norm_h(a) in n for a in al)), None)
        if f:
            mp[i] = f
            used.add(f)
    if "qty" not in used and "month" not in used:
        for i, x in enumerate(h):
            if not mp[i]:
                m = parse_month_any(x, year, today)
                if m:
                    mp[i] = "m:" + m
    return mp


@dataclass
class RiState:
    rows: list = field(default_factory=list)
    hdr: int = 0
    map: list = field(default_factory=list)
    year: str = ""
    name: str = ""
    def_month: str = ""
    mode: str = "replace"
    add_sup: bool = False
    built: dict | None = None
    btn: str = "반영"               # 반영 단추 글 (v6: 안내만 뜰 때는 전의 글이 남음)


def ri_open(db: Db) -> RiState:
    """v6 openRcvImport 의 처음 값 — 연도는 올해, 월이 없을 때의 월은 지난달."""
    return RiState(year=db.today[:4], def_month=last_months(db.today[:7], 2)[0])


def ri_years(db: Db) -> list[str]:
    return _uniq([db.today[:4], str(int(db.today[:4]) - 1)])


def _blank(c) -> bool:
    return js_trim(X.js_s(c)) == ""


def ri_set(db: Db, st: RiState, rows: list, name: str) -> bool:
    """v6 riSet — 칸 값은 그대로 (숫자는 숫자). 데이터가 2줄 미만이면 False (안내만 — 전의 내용은 그대로)."""
    rows = [list(r or []) for r in (rows or [])]
    if sum(1 for r in rows if any(not _blank(c) for c in r)) < 2:
        return False
    best, bi = 0, 0
    for i, r in enumerate(rows[:15]):
        c = sum(1 for k in rcv_auto_map(r, st.year, db.today) if k)
        if c > best:
            best, bi = c, i
    st.rows, st.hdr, st.name = rows, bi, name
    st.map = rcv_auto_map(rows[bi], st.year, db.today)
    st.built = None
    return True


def ri_data_rows(st: RiState) -> int:
    return sum(1 for r in st.rows[st.hdr + 1:] if any(not _blank(c) for c in r))


def ri_columns(st: RiState) -> list[dict]:
    """v6 riRenderMap — 열마다 제목 · 고른 값 (제목이 비고 고르지 않은 열은 뺌)."""
    h = st.rows[st.hdr] if st.rows else []
    out = []
    for i, c in enumerate(h):
        if _blank(c) and not st.map[i]:
            continue
        out.append({"i": i, "head": X.js_s(c) or "(빈 제목)", "value": st.map[i],
                    "extra": (st.map[i], st.map[i][2:] + " 수량") if st.map[i].startswith("m:") else None})
    return out


def ri_wide(st: RiState) -> bool:
    return any(k.startswith("m:") for k in st.map)


def _idx(lst, k):
    return lst.index(k) if k in lst else -1


def ri_build(db: Db, st: RiState) -> dict:
    """v6 riBuild — 협력사 · 월로 합산. 협력사가 없고 품번만 있으면 부품의 협력사."""
    mp, agg, bad, used = st.map, {}, [], 0
    has_part, wide = "part" in mp, ri_wide(st)
    for ix, r in enumerate(st.rows[st.hdr + 1:]):
        if not any(not _blank(c) for c in r):
            continue

        def g(k, r=r):
            i = _idx(mp, k)
            return None if i < 0 or i >= len(r) else r[i]

        sp = find_supplier(db, g("sup"), g("code"))
        label = js_trim(X.js_s(or_(g("sup"), g("code"), "")))
        if not sp and not label and has_part:
            pt = part_by_no(db, js_trim(js_s(g("part"))))
            if pt and truthy(pt.get("supplierId")):
                sp = sup_by_id(db, pt["supplierId"])
            label = sp["name"] if sp else f"품번 {js_s(g('part'))}"
        if not label and not sp:
            continue

        def add(m, q, sp=sp, label=label):
            nonlocal used
            if not m or not (q > 0):
                return
            key = (sp["id"] if sp else "?" + label) + "|" + m
            o = agg.get(key) or {"sp": sp, "label": sp["name"] if sp else label, "m": m, "qty": 0, "rows": 0}
            o["qty"] = _clean(o["qty"] + q)
            o["rows"] += 1
            agg[key] = o
            used += 1

        if wide:
            for i, k in enumerate(mp):
                if k.startswith("m:"):
                    add(k[2:], num_c(r[i] if i < len(r) else None))
        else:
            q = num_c(g("qty"))
            if "month" in mp:
                m = parse_month_any(g("month"), st.year, db.today)
            elif "date" in mp:
                m = (parse_date_any(g("date"), db.today) or "")[:7]
            else:
                m = st.def_month
            if not m:
                bad.append(ix + st.hdr + 2)
                continue
            add(m, q)

    def cmp(a, b):
        ka, kb = kcmp_key_ko(a["label"]), kcmp_key_ko(b["label"])
        if ka != kb:
            return -1 if ka < kb else 1
        ma, mb = kcmp_key_ko(a["m"]), kcmp_key_ko(b["m"])
        return -1 if ma < mb else 1 if ma > mb else 0

    lst = sorted(agg.values(), key=cmp_to_key(cmp))
    return {"list": lst, "bad": bad, "used": used, "hasSup": "sup" in mp or "code" in mp, "hasPart": has_part}


def kcmp_key_ko(v):
    """localeCompare(…, 'ko')."""
    return ko_key(v)


def ri_preview(db: Db, st: RiState) -> dict:
    """v6 riPreview — 상태 (신규 · 변경 · 동일 · 협력사 추가 · 미등록 — 제외 · 입고 내역 있음 — 제외), 단추 글."""
    if not st.rows:
        return {"msg": "", "rows": [], "badges": [], "n": 0, "button": st.btn}
    mp = st.map
    if not ri_wide(st) and "qty" not in mp:
        st.built = None
        return {"msg": "입고수량 열을 지정하세요.", "rows": [], "badges": [], "n": 0, "button": st.btn}
    if not ("sup" in mp or "code" in mp or "part" in mp):
        st.built = None
        return {"msg": "협력사명·협력사코드·품번 중 하나의 열을 지정하세요.", "rows": [], "badges": [], "n": 0, "button": st.btn}
    B = ri_build(db, st)
    st.built = B
    n_new = n_chg = n_same = n_skip = n_line = 0
    rows = []
    for o in B["list"]:
        if not o["sp"]:
            if st.add_sup:
                s_, cls, after = "협력사 추가", "inf", o["qty"]
                n_new += 1
            else:
                s_, cls, after = "미등록 — 제외", "bad", ""
                n_skip += 1
        elif has_lines(db, o["sp"]["id"], o["m"]):
            s_, cls, after = "입고 내역 있음 — 제외", "mut", rcv_sum(db, o["sp"]["id"], o["m"])
            n_line += 1
        else:
            c = rcv_sum(db, o["sp"]["id"], o["m"])
            after = _clean(c + o["qty"]) if st.mode == "add" else o["qty"]
            if not truthy(c):
                s_, cls = "신규", "ok"
                n_new += 1
            elif after == c:
                s_, cls = "동일", "mut"
                n_same += 1
            else:
                s_, cls = "변경", "warn"
                n_chg += 1
        o["after"], o["st"] = after, s_
        rows.append({"label": o["label"], "m": o["m"], "qty": locale_num(o["qty"]), "rows": o["rows"],
                     "cur": locale_num(rcv_sum(db, o["sp"]["id"], o["m"])) if o["sp"] else "-",
                     "after": "-" if after == "" else locale_num(after), "st": s_, "cls": cls, "dim": "제외" in s_})
    badges = [("ok", f"신규 {n_new}"), ("warn", f"변경 {n_chg}"), ("mut", f"동일 {n_same}")]
    if n_line:
        badges.append(("mut", f"입고 내역 있는 달 {n_line}건 제외"))
    if n_skip:
        badges.append(("bad", f"미등록 협력사 {n_skip}건 제외"))
    if B["bad"]:
        bb = B["bad"]
        badges.append(("bad", f"월 인식 실패 {len(bb)}행 ({', '.join(str(x) for x in bb[:5])}{'…' if len(bb) > 5 else ''}행)"))
    n = n_new + n_chg
    st.btn = f"{n}건 반영" if n else "반영"
    return {"msg": "", "rows": rows, "badges": badges, "src": f"원본 {B['used']}건 → 협력사·월 {len(B['list'])}개", "n": n,
            "button": st.btn}


def _todo(st: RiState) -> list[dict]:
    B = st.built
    return [o for o in B["list"] if (o["sp"] or st.add_sup) and o["st"] != "동일" and "제외" not in o["st"]] if B else []


def ri_confirm(db: Db, st: RiState) -> dict | None:
    """덮어쓰기면 바뀌는 달을 묻는 창 (v6 askConfirm) — 없으면 None."""
    if st.mode != "replace":
        return None
    chg = [o for o in _todo(st) if o["st"] == "변경"]
    if not chg:
        return None
    items = []
    for o in chg[:8]:
        cur = 0
        for r in db.c["receipts"]:
            if r.get("supplierId") == o["sp"]["id"] and r.get("month") == o["m"]:
                cur = cur + num(r.get("qty"))
        items.append(f"{o['label']} {o['m']}: {locale_num(cur)} → {locale_num(o['after'])}")
    if len(chg) > 8:
        items.append(f"외 {len(chg) - 8}건")
    return {"title": f"{len(chg)}개 월 값을 덮어쓸까요?", "items": items, "ok": "덮어쓰기"}


def ri_commit(db: Db, st: RiState, now: str | None = None, ids: Callable[[], str] | None = None) -> Built:
    """v6 riCommit — 협력사 · 월마다 월 합계 한 줄 (같은 달의 다른 월 합계 줄은 지움). 입고 내역이 있는 달은 건드리지 않음."""
    now, ids = now or now_iso(), _ids(ids)
    if not st.built:
        return Built(error="반영할 데이터가 없습니다")
    todo = _todo(st)
    colls = _work_copy(db)
    sups = colls["suppliers"] = copy.deepcopy(db.c["suppliers"])
    recs = colls["receipts"] = copy.deepcopy(db.c["receipts"])
    gone: list[str] = []
    n_sup = 0
    for o in todo:
        sp = o["sp"]
        if not sp:
            sp = next((x for x in sups if x.get("name") == o["label"]), None)
            if not sp:
                sp = _new_sup(ids(), o["label"], "입고수량 가져오기 시 자동 추가", now)
                sups.append(sp)
                n_sup += 1
        sid = sp["id"]
        if any(is_line(r) and r.get("supplierId") == sid and r.get("month") == o["m"] for r in recs):
            continue
        ex = [r for r in recs if not is_line(r) and r.get("supplierId") == sid and r.get("month") == o["m"]]
        base = 0
        if st.mode == "add":
            for r in ex:
                base = base + num(r.get("qty"))
        for r in ex[1:]:
            recs.remove(r)
            gone.append(r["id"])
        r = ex[0] if ex else None
        if r is None:
            r = {"id": ids(), "supplierId": sid, "month": o["m"]}
            recs.append(r)
        r["qty"] = _clean(base + o["qty"])
        r["src"] = st.name
        _touch(r, now)
    _after_save(db, colls, db.today, now)
    ch = _changed(db, colls) + [("receipts", i, None) for i in gone]
    return Built(changes=ch, message="", offer=f"입고수량 {len(todo)}건 반영" + (f" · 협력사 {n_sup}곳 추가" if n_sup else ""))


# ---- 직접 입력 · 수정 ----
def _sorted_sups(db: Db) -> list[dict]:
    return sorted(db.c["suppliers"], key=lambda x: kcmp_key_ko(x.get("name")))


def _month_rec(recs, sid, m):
    return next((r for r in recs if not is_line(r) and r.get("supplierId") == sid and r.get("month") == m), None)


def receipts_form(db: Db, month: str = "") -> dict:
    """v6 editReceipts — 협력사마다 입고수량 칸 (입고 내역이 있는 달은 내역 합계를 보여 주고 고칠 수 없음)."""
    month = month or last_months(db.today[:7], 2)[0]
    rows = []
    for sp in _sorted_sups(db):
        if has_lines(db, sp["id"], month):
            rows.append({"id": sp["id"], "name": or_(sp.get("name"), ""), "items": or_(sp.get("items"), ""), "lines": True,
                         "value": locale_num(rcv_sum(db, sp["id"], month))})
        else:
            r = _month_rec(db.c["receipts"], sp["id"], month)
            rows.append({"id": sp["id"], "name": or_(sp.get("name"), ""), "items": or_(sp.get("items"), ""), "lines": False,
                         "value": _html_num(r.get("qty")) if r else ""})
    return {"month": month, "rows": rows}


def _val(vals: dict, sid):
    """칸 글 — 숫자 칸 (type=number) 처럼 숫자 모양이 아니면 빈 칸."""
    v = vals.get(sid)
    return None if v is None else _html_num(js_trim(str(v)))


def receipts_confirm(db: Db, month: str, vals: dict) -> dict | None:
    """칸을 비운 협력사가 있으면 묻는 창 (v6 askConfirm '입고수량을 삭제할까요?')."""
    cl = [sp for sp in _sorted_sups(db) if not has_lines(db, sp["id"], month) and not _val(vals, sp["id"])
          and _month_rec(db.c["receipts"], sp["id"], month)]
    if not cl:
        return None
    items = []
    for sp in cl:
        r = next(x for x in db.c["receipts"] if x.get("supplierId") == sp["id"] and x.get("month") == month)
        items.append(f"{or_(sp.get('name'), '')} — 기존 {locale_num(num(r.get('qty')))}개")
    return {"title": "입고수량을 삭제할까요?", "msg": f"{month} 입고수량 칸을 비운 협력사가 있습니다.", "items": items,
            "note": "삭제하면 해당 월 PPM 계산에서 빠집니다.", "ok": "삭제"}


def save_receipts(db: Db, month: str, vals: dict, now: str | None = None, ids: Callable[[], str] | None = None) -> Built:
    """v6 editReceipts 저장 — vals = {협력사 id: 칸 글}. 빈 칸은 그 달 월 합계를 지움."""
    now, ids = now or now_iso(), _ids(ids)
    if not month:
        return Built(error="대상월을 선택하세요")
    colls = _work_copy(db)
    recs = colls["receipts"] = copy.deepcopy(db.c["receipts"])
    gone = []
    for sp in _sorted_sups(db):
        if has_lines(db, sp["id"], month):
            continue
        v = _val(vals, sp["id"])
        r = _month_rec(recs, sp["id"], month)
        if not v:
            if r:
                recs.remove(r)
                gone.append(r["id"])
            continue
        if not r:
            r = {"id": ids(), "supplierId": sp["id"], "month": month}
            recs.append(r)
        r["qty"] = num(v)
        _touch(r, now)
    _after_save(db, colls, db.today, now)
    return Built(changes=_changed(db, colls) + [("receipts", i, None) for i in gone], message=f"{month} 입고수량 저장됨")


# ---- 입고 내역 표 ----
@dataclass
class RlFilter:
    m: str = ""
    sup: str = ""
    v: str = ""
    q: str = ""


RL_CARD_EMPTY = ("아직 입고 내역이 없습니다. 위의 입고 내역 가져오기 (MES 거래명세서)로 거래명세서현황을 올리면 줄마다 입고 · 판정이 저장되고, "
                 "월별 입고수량과 PPM이 자동으로 계산됩니다. 불량 등록 때 입고 건(검사번호)을 골라 연결할 수도 있습니다.")
RL_SEARCH = "검색 (품번 · 품명 · 거래명세서 · 검사번호 · 차종)"
RL_HEAD = ["입고일자", "협력사", "거래명세서-순번", "검사번호", "차종", "품번", "품명", "입고량", "판정", "검사자"]
RL_NONE = "조건에 맞는 입고 내역이 없습니다."


def _j(v) -> str:
    """Array.join 의 칸 — null · undefined 는 빈 글."""
    return "" if v is None else X.js_s(v)


def _seq_n(v):
    x = number(v) if not isinstance(v, (int, float)) or isinstance(v, bool) else v
    return 0 if x is None or math.isnan(x) or x == 0 else x


def lines_card(db: Db, f: RlFilter) -> dict | None:
    """v6 rcvLinesCard — 입고 내역이 없으면 None. f.m 이 비었거나 없는 달이면 가장 최근 달로 고침."""
    al = [r for r in db.c["receipts"] if is_line(r)]
    if not al:
        return None
    ms = _uniq(r.get("month") for r in al)
    months = ([None] if None in ms else []) + sorted((m for m in ms if m is not None), key=X.js_s, reverse=True)   # sort().reverse()
    if not f.m or (f.m != "all" and f.m not in months):
        f.m = months[0]
    w = [x for x in re.split(f"{_S}+", X.js_s(f.q or "").lower()) if x]
    L = []
    for r in al:
        if f.m != "all" and r.get("month") != f.m:
            continue
        if f.sup and r.get("supplierId") != f.sup:
            continue
        if f.v and r.get("verdict") != f.v:
            continue
        if w:
            hay = " ".join(_j(x) for x in (r.get("partNo"), r.get("partName"), r.get("docNo"), r.get("inspNo"), r.get("model"),
                                           sup_name(db, r.get("supplierId")))).lower()
            if not all(x in hay for x in w):
                continue
        L.append(r)

    K = {id(r): (root_key(or_(r.get("date"), "")), root_key(js_s(r.get("docNo"))), _seq_n(r.get("seq"))) for r in L}   # 줄마다 한 번만 계산

    def cmp(a, b):
        ka_, kb_ = K[id(a)], K[id(b)]
        da, dbb = kb_[0], ka_[0]
        if da != dbb:
            return -1 if da < dbb else 1
        ka, kb = ka_[1], kb_[1]
        if ka != kb:
            return -1 if ka < kb else 1
        x = ka_[2] - kb_[2]
        return -1 if x < 0 else 1 if x > 0 else 0

    L.sort(key=cmp_to_key(cmp))
    sups = [s for s in (sup_by_id(db, i) for i in _uniq(r.get("supplierId") for r in al)) if s]
    sups.sort(key=lambda s: kcmp_key_ko(s.get("name")))
    dcnt: dict = {}
    for d in db.defects:
        if truthy(d.get("rcvId")):
            dcnt[d["rcvId"]] = dcnt.get(d["rcvId"], 0) + 1
    tq = 0
    for r in L:
        tq = tq + num(r.get("qty"))
    ng = sum(1 for r in L if r.get("verdict") == "불합격")
    rows = []
    for r in L[:500]:
        vd = r.get("verdict")
        rows.append({"id": r.get("id"), "ng": vd == "불합격",
                     "cells": [_e(r.get("date")), sup_name(db, r.get("supplierId")),
                               _e(r.get("docNo")) + (f"-{_e(r.get('seq'))}" if truthy(r.get("seq")) else ""),
                               _e(r.get("inspNo")), _e(r.get("model")), _e(r.get("partNo")), _e(r.get("partName")),
                               locale_num(num(r.get("qty"))), _e(vd) if truthy(vd) else "-", _e(r.get("inspector"))],
                     "vcls": "bad" if vd == "불합격" else "ok" if vd == "합격" else "mut",
                     "dcnt": dcnt.get(r.get("id"), 0), "partNo": r.get("partNo")})
    return {"m": f.m, "months": months, "sups": [(s["id"], or_(s.get("name"), "")) for s in sups],
            "summary": f"— {locale_num(len(L))}줄 · 입고량 {locale_num(tq)}" + (f" · 불합격 {ng}" if ng else ""),
            "rows": rows, "n": len(L), "more": f"{len(L)}줄 중 500줄 표시 — 기간 · 협력사로 좁히세요." if len(L) > 500 else ""}


def _e(v) -> str:
    """esc(v) 가 보이는 글 — null · undefined 는 빈 글."""
    return "" if v is None else X.js_s(v)


# ---- 엑셀 내보내기 ----
LINES_HEAD = ["입고일자", "협력사 코드", "협력사", "사업장", "거래명세서번호", "순번", "검사번호", "차종", "품번", "품명", "입고량", "단위",
              "판정", "검사자", "비고", "관리자확인", "확인일자"]
SUP_HEAD = ["협력사", "코드", "품목", "불량건수", "불량수량", "입고수량", "PPM", "등급", "NCR", "미종결", "회신지연", "평균회신일", "에스컬레이션",
            "감점", "COPQ", "회수"]


def _cell(v):
    return None if v is None else v


def export_lines(db: Db) -> tuple[str, bytes]:
    """v6 exportRcvLinesCSV — 입고 내역 전부 (입고일자 순)."""
    L = [r for r in db.c["receipts"] if is_line(r)]
    L = sorted(L, key=lambda r: root_key(or_(r.get("date"), "")))
    rows = [list(LINES_HEAD)]
    for r in L:
        sp = sup_by_id(db, r.get("supplierId"))
        rows.append([_cell(r.get(k)) if k else None for k in ("date",)] +
                    [or_(sp.get("code"), "") if sp else "", sup_name(db, r.get("supplierId"))] +
                    [_cell(r.get(k)) for k in ("plant", "docNo", "seq", "inspNo", "model", "partNo", "partName", "qty", "unit", "verdict",
                                                "inspector", "note", "mgrOk", "mgrDate")])
    return X.download_xlsx(f"입고내역_{db.today}.csv", rows)


def export_sup(db: Db, frm: str, to: str) -> tuple[str, bytes]:
    """v6 exportSupCSV — 협력사 품질 표 (기간)."""
    from .sup import _fixed1 as fixed1
    from .sup import sup_stats
    rows = [list(SUP_HEAD)]
    for x in sup_stats(db, frm, to):
        s = x["s"]
        rows.append([s.get("name"), s.get("code"), s.get("items"), x["cnt"], _clean(x["qty"]), _clean(x["rcv"]),
                     "" if x["ppm"] is None else js_round(x["ppm"]), x["grade"], x["ncr"], x["open"], x["late"],
                     "" if x["avgReply"] is None else fixed1(x["avgReply"]), x["escN"], _clean(x["pen"]), js_round(x["cost"]), _clean(x["rec"])])
    return X.download_xlsx(f"협력사품질_{frm}_{to}.csv", rows)


def export_template() -> tuple[str, bytes]:
    """v6 '양식 내려받기' — 입고수량_가져오기_양식.xlsx."""
    return X.download_xlsx(*TEMPLATE)
