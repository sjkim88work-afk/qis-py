"""SQLite 파일 (QIS.sqlite) 만들기 (6단계-사2b) — v6.1 core/24-sqlite-export.js buildSqlite · exportSqlite.

지금 데이터 (메모리의 기록 — v6 의 db) 를 SQLite DB 파일 하나로: DB Browser · Excel/Power BI(ODBC) 에서 SQL 로 조회하는 읽기용 사본.
표 · 열 · 값 · 조회 (VIEW) 는 v6 과 같게 만든다 (tests/golden/sqlite_v61.json — v6 이 만든 파일을 그대로 비교):
  · 표마다 원래 항목 + 앱이 계산한 값 (x_ 로 시작). 열 = 모든 기록의 항목 합집합 (_ 로 시작하는 것은 뺌), 숫자뿐이면 REAL
  · 값: 빈 값 → NULL, 참 · 거짓 → 1 · 0, 배열 · 객체 → JSON 글자 (JSON.stringify 와 같음)
v6 은 sql.js (브라우저 안의 SQLite) 로 만들고 내려받기, 여기는 파이썬 sqlite3 로 임시 파일에 만든 뒤 os.replace 로 고른 자리에 둠.
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
from decimal import Decimal
from pathlib import Path

from .bom import bom_fg, bom_ix, bom_lv
from .cost import part_krw
from .js import num, truthy
from .master import bom_part_use, cur_of, primary_of
from .model import Db
from .ppm import ppm_counts, ppm_qty, rcv_sum
from .rules import def_stage, ncr_status, sev_of

NOTE = "QIS 데이터의 읽기용 사본. x_ 로 시작하는 열은 앱이 계산한 값. 수정해도 앱에는 반영되지 않음"
_INDEX = re.compile(r"0|[1-9][0-9]*")
_ID_OK = re.compile(r"[A-Za-z0-9_가-힣]")


# ---- JavaScript 값 → 글자 · SQL 값 ----
def _key_order(keys) -> list:
    """Object.keys 순서 — 배열 번호 같은 이름 (작은 수부터) 먼저, 나머지는 넣은 순서."""
    ks = list(keys)
    idx = sorted((k for k in ks if isinstance(k, str) and _INDEX.fullmatch(k) and int(k) < 2 ** 32 - 1), key=int)
    return idx + [k for k in ks if k not in idx]


def js_num(x) -> str:
    """Number.prototype.toString (가장 짧은 10진 표기, 지수는 1e21 이상 · 1e-7 이하에서만)."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x) if abs(x) < 10 ** 21 else js_num(float(x))
    if not math.isfinite(x):
        return "NaN" if math.isnan(x) else ("Infinity" if x > 0 else "-Infinity")
    if x == 0:
        return "0"
    sign, digits, exp = Decimal(repr(x)).as_tuple()
    ds = "".join(map(str, digits)).rstrip("0") or "0"
    k = len(ds)
    n = exp + len(digits)                      # 소수점 자리 (ECMAScript Number::toString 의 n)
    neg = "-" if sign else ""
    if k <= n <= 21:
        return neg + ds + "0" * (n - k)
    if 0 < n <= 21:
        return neg + ds[:n] + "." + ds[n:]
    if -6 < n <= 0:
        return neg + "0." + "0" * (-n) + ds
    e = n - 1
    es = ("+" if e >= 0 else "-") + str(abs(e))
    return neg + (ds if k == 1 else ds[0] + "." + ds[1:]) + "e" + es


def js_json(v) -> str:
    """JSON.stringify (객체의 칸 순서 · 숫자 표기 · NaN → null 이 JavaScript 와 같음)."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return js_num(v) if (isinstance(v, int) or math.isfinite(v)) else "null"
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, (list, tuple)):
        return "[" + ",".join("null" if x is None else js_json(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ",".join(json.dumps(str(k), ensure_ascii=False) + ":" + js_json(v[k]) for k in _key_order(v.keys())) + "}"
    return "null"


def sql_id(k) -> str:
    """v6 sqlId — 영문 · 숫자 · _ · 한글 음절 밖의 글자는 _ (UTF-16 단위마다 — 이모지 같은 글자는 __)."""
    out = []
    for ch in str(k):
        if _ID_OK.fullmatch(ch):
            out.append(ch)
        else:
            out.append("__" if ord(ch) > 0xFFFF else "_")
    return '"' + "".join(out) + '"'


def sql_val(v):
    """v6 sqlVal + sql.js 가 값을 넣는 방식 (32비트 정수는 INTEGER, 다른 숫자는 REAL)."""
    if v is None or v == "" and isinstance(v, str):
        return None
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        if isinstance(v, float) and not math.isfinite(v):
            return None
        if v == int(v) and -2 ** 31 <= v < 2 ** 31:
            return int(v)
        return float(v)
    if isinstance(v, (dict, list, tuple)):
        return js_json(v)
    return str(v)


def _same_key(v):
    """Set 안에서 같은 값 (1 과 '1' 은 다름, 객체는 저마다 다름)."""
    if isinstance(v, (dict, list)):
        return ("obj", id(v))
    if isinstance(v, bool):
        return ("bool", v)
    if isinstance(v, (int, float)):
        return ("num", "nan" if isinstance(v, float) and math.isnan(v) else float(v))
    return (type(v).__name__, v)


def sql_table(c: sqlite3.Connection, name: str, rows: list[dict], first: list[str] | None = None) -> int:
    """v6 sqlTable — 기록 목록 → 표."""
    cols = list(dict.fromkeys([*(first or []), *(k for r in rows for k in _key_order(r.keys()))]))
    cols = [k for k in cols if not k.startswith("_")]
    if not cols:
        cols.append("id")

    def typ(k):
        n = o = 0
        for r in rows:
            v = r.get(k)
            if v is None or v == "" and isinstance(v, str):
                continue
            if isinstance(v, (bool, int, float)):
                n += 1
            else:
                o += 1
        return "REAL" if n and not o else "TEXT"
    pk = all(truthy(r.get("id")) for r in rows) and len({_same_key(r.get("id")) for r in rows}) == len(rows)
    c.execute(f"CREATE TABLE {sql_id(name)} ("
              + ", ".join(f"{sql_id(k)} {typ(k)}{' PRIMARY KEY' if k == 'id' and pk else ''}" for k in cols) + ")")
    if not rows:
        return 0
    c.executemany(f"INSERT INTO {sql_id(name)} ({','.join(map(sql_id, cols))}) VALUES ({','.join('?' for _ in cols)})",
                  ([sql_val(r.get(k)) for k in cols] for r in rows))
    return len(rows)


# ---- 계산한 값 ----
def _omit(o: dict, ks) -> dict:
    return {k: v for k, v in o.items() if k not in ks}


def _spread(v) -> dict:
    """{...v} — 객체는 칸 그대로, 글자는 글자마다 번호 칸, 다른 값은 빈 객체."""
    if isinstance(v, dict):
        return dict(v)
    if isinstance(v, str):
        return {str(i): ch for i, ch in enumerate(v)}
    return {}


def _arr(v) -> list:
    """(v || []) — 목록이 아니면 빈 목록 (v6 기록은 읽을 때 목록으로 정리됨)."""
    return v if isinstance(v, list) else []


def _length(v):
    """(v || []).length."""
    if not truthy(v):
        return 0
    if isinstance(v, (list, str)):
        return len(v.encode("utf-16-le")) // 2 if isinstance(v, str) else len(v)
    return None


def _s(v) -> str:
    """(v || '') 를 글자로."""
    return v if isinstance(v, str) else ""


def _js_text(v) -> str:
    """String(v) — 글자는 그대로, 숫자는 JavaScript 표기."""
    return v if isinstance(v, str) else js_num(v) if isinstance(v, (int, float)) else str(v)


def _sup(db: Db, sid):
    return next((s for s in db.c.get("suppliers", []) if s.get("id") == sid), None)


def _attr(o, k, dflt=""):
    """o?.k || dflt."""
    v = o.get(k) if isinstance(o, dict) else None
    return v if truthy(v) else dflt


def build(db: Db, path: Path, app_version: str, now: str) -> dict:
    """path 에 SQLite 파일을 만듦 (이미 있으면 안 됨). 돌려줌: 표마다 넣은 줄 수 (v6 의 n)."""
    con = sqlite3.connect(str(path), isolation_level=None)
    try:
        return _build(con, db, app_version, now)
    finally:
        con.close()


def _build(c: sqlite3.Connection, db: Db, app_version: str, now: str) -> dict:
    n: dict = {}
    C = db.c
    sups, parts, defects, ncrs, receipts = (C.get(k, []) for k in ("suppliers", "parts", "defects", "ncrs", "receipts"))

    def cost_sum(d):
        a = 0
        for x in _arr(d.get("costs")):
            a = a + num(x.get("amt") if isinstance(x, dict) else None)
        return a
    c.execute("BEGIN")
    rows = []
    for s in sups:
        p = primary_of(s)
        rows.append({**_omit(s, ("contacts", "contactLog")),
                     "x_contact": p.get("name") if p else "",
                     "x_phone": (p.get("mobile") if truthy(p.get("mobile")) else p.get("phone")) if p else "",
                     "x_email": p.get("email") if p else "",
                     "x_parts": sum(1 for q in parts if q.get("supplierId") == s.get("id"))})
    n["suppliers"] = sql_table(c, "suppliers", rows, ["id", "code", "name"])
    n["supplier_contacts"] = sql_table(c, "supplier_contacts", [
        {"supplier_id": s.get("id"), "x_supplier": s.get("name"), **_spread(x)} for s in sups for x in _arr(s.get("contacts"))],
        ["supplier_id", "x_supplier"])
    n["supplier_contact_log"] = sql_table(c, "supplier_contact_log", [
        {"supplier_id": s.get("id"), "x_supplier": s.get("name"), **_spread(x)} for s in sups for x in _arr(s.get("contactLog"))],
        ["supplier_id", "x_supplier"])
    rows = []
    for p in parts:
        sp = _sup(db, p.get("supplierId"))
        fgs, fg = bom_part_use(db, p)
        rows.append({**p, "x_supplier": _attr(sp, "name"), "x_supplier_code": _attr(sp, "code"), "x_currency": cur_of(p),
                     "x_price_krw": None if p.get("price") in ("", None) else part_krw(db, p),
                     "x_bom_products": len(fgs), "x_is_bom_product": 1 if fg else 0})
    n["parts"] = sql_table(c, "parts", rows, ["id", "partNo", "name", "model"])
    rows = []
    for d in defects:
        v, st = sev_of(db, d), def_stage(db, d)
        nc = db.by_id("ncrs", d.get("ncrId")) if truthy(d.get("ncrId")) else None
        sp = _sup(db, d.get("supplierId"))
        iq = num(d.get("inspQty"))
        rows.append({**_omit(d, ("costs", "photos", "sevLock")),
                     "x_month": _s(d.get("date"))[:7], "x_supplier": _attr(sp, "name"), "x_supplier_code": _attr(sp, "code"),
                     "x_grade": v.get("grade"), "x_score": v.get("score"), "x_stage": st.get("label"), "x_done": 1 if truthy(st.get("done")) else 0,
                     "x_ncr_no": nc.get("no") if nc else "", "x_ncr_status": ncr_status(nc) if nc else "",
                     "x_cost_total": cost_sum(d), "x_photos": _length(d.get("photos")),
                     "x_ppm_lot": num(d.get("qty")) / iq * 1e6 if truthy(iq) else None})
    n["defects"] = sql_table(c, "defects", rows, ["id", "date", "source", "partNo", "partName", "qty", "inspQty"])
    n["defect_costs"] = sql_table(c, "defect_costs", [
        {"defect_id": d.get("id"), "seq": i + 1, **_spread(x)} for d in defects for i, x in enumerate(_arr(d.get("costs")))],
        ["defect_id", "seq"])
    n["defect_photos"] = sql_table(c, "defect_photos", [
        {"defect_id": d.get("id"), "seq": i + 1,
         "photo_id": x if isinstance(x, str) else (_attr(x, "id") if isinstance(x, dict) else "")}
        for d in defects for i, x in enumerate(_arr(d.get("photos")))], ["defect_id", "seq", "photo_id"])
    rows = []
    for x in ncrs:
        sp = _sup(db, x.get("supplierId"))
        rows.append({**x, "x_status": ncr_status(x), "x_supplier": _attr(sp, "name"), "x_supplier_code": _attr(sp, "code"),
                     "x_month": _s(x.get("issueDate"))[:7], "x_defects": _length(x.get("defectIds")),
                     "x_eval_score": x.get("evalScore")})
    n["ncrs"] = sql_table(c, "ncrs", rows, ["id", "no", "issueDate", "reqType"])
    rows = []
    for r in receipts:
        sp = _sup(db, r.get("supplierId"))
        rows.append({**r, "x_supplier": _attr(sp, "name"), "x_supplier_code": _attr(sp, "code")})
    n["receipts"] = sql_table(c, "receipts", rows, ["id", "kind", "month", "date", "supplierId", "partNo", "qty"])
    n["rca_cases"] = sql_table(c, "rca_cases", list(C.get("cases") or []), ["id", "CaseNo", "Title", "Stage"])
    n["rca_actions"] = sql_table(c, "rca_actions", list(C.get("actions") or []), ["id", "CaseId", "Title", "ActionStatus"])
    n["reviews"] = sql_table(c, "reviews", list(C.get("reviews") or []))
    ix = bom_ix(db)
    n["bom_products"] = sql_table(c, "bom_products", [{"fgNo": f, **bom_fg(db, f), "x_rows": len(ix.rows_of(f))} for f in ix.fg_keys()],
                                  ["fgNo", "name", "model"])
    n["bom_rows"] = sql_table(c, "bom_rows", [{**r, "x_total_qty": ix.tot(r), "x_level": bom_lv(r)} for r in db.bom["rows"]],
                              ["fgNo", "seq", "level", "partNo", "partName", "parentNo", "qty"])
    # 협력사 × 월: 불량수량 (협력사 · 공동 귀책) · 입고수량 · PPM — 협력사 품질 화면과 같은 규칙
    sm = []
    for s in sups:
        sid = s.get("id")
        my = [d for d in defects if d.get("supplierId") == sid and ppm_counts(d)]
        ms = [_s(d.get("date"))[:7] for d in my] + [r.get("month") for r in receipts if r.get("supplierId") == sid]
        seen: dict = {}
        for m in ms:
            if truthy(m):
                seen.setdefault(_same_key(m), m)
        for m in sorted(seen.values(), key=lambda m: _js_text(m).encode("utf-16-be")):      # Array.sort() — 글자로 바꿔 UTF-16 순서
            ms_ = _js_text(m)
            dq = [d for d in my if _s(d.get("date")).startswith(ms_)]
            q = 0
            for d in dq:
                q = q + ppm_qty(db, d)
            rc = rcv_sum(db, sid, m)
            sm.append({"supplier_id": sid, "supplier": s.get("name"), "supplier_code": _attr(s, "code"), "month": m,
                       "defect_count": len(dq), "defect_qty": q, "receipt_qty": rc, "ppm": q / rc * 1e6 if truthy(rc) else None,
                       "ncr_count": sum(1 for x in ncrs if x.get("supplierId") == sid and _s(x.get("issueDate")).startswith(ms_))})
    n["supplier_month"] = sql_table(c, "supplier_month", sm)
    c.execute('CREATE TABLE "settings" ("key" TEXT PRIMARY KEY, "value" TEXT)')
    c.executemany("INSERT INTO settings VALUES (?,?)",
                  [(k, sql_val(db.settings[k])) for k in _key_order(db.settings.keys()) if k not in ("logo", "signs")])
    c.execute('CREATE TABLE "about" ("key" TEXT PRIMARY KEY, "value" TEXT)')
    for r in (("app", "QIS"), ("app_version", app_version), ("exported_at", now), ("note", NOTE)):
        c.execute("INSERT INTO about VALUES (?,?)", r)

    # 자주 쓰는 조회 — 데이터에 있는 열만 써서 만듦 (없는 항목은 빈 값)
    def cols_of(t):
        return {r[1] for r in c.execute(f"PRAGMA table_info({sql_id(t)})")}

    def mk_view(name, t, F, tail=""):
        have = cols_of(t)
        sel = ", ".join(f"{(f[2] if len(f) > 2 and f[2] else sql_id(f[0])) if f[0] in have else 'NULL'} AS {sql_id(f[1] if len(f) > 1 and f[1] else f[0])}"
                        for f in F)
        c.execute(f"CREATE VIEW {name} AS SELECT {sel} FROM {sql_id(t)} {tail}")
    mk_view("v_defects", "defects", [
        ("date",), ("x_month", "month"), ("source",), ("partNo",), ("partName",), ("model",), ("x_supplier", "supplier"), ("type",),
        ("qty",), ("inspQty", "lot_qty"), ("x_grade", "grade"), ("resp",), ("disposition",), ("x_stage", "stage"), ("x_ncr_no", "ncr_no"),
        ("x_ncr_status", "ncr_status"), ("x_cost_total", "cost"), ("spec",), ("actual",), ("desc",)])
    mk_view("v_ncr_open", "ncrs", [
        ("no",), ("issueDate",), ("x_supplier", "supplier"), ("partNo",), ("partName",), ("reqType",), ("x_status", "status"), ("dueDate",),
        ("replyDate",), ("verifyDue",)],
        "WHERE " + ('"x_status"' if "x_status" in cols_of("ncrs") else "''") + " <> '종결'")
    dc = cols_of("defects")
    if "x_month" in dc:
        c.execute("CREATE VIEW v_monthly AS SELECT x_month AS month, COUNT(*) AS defects, "
                  f"{'SUM(qty)' if 'qty' in dc else '0'} AS qty, SUM(x_cost_total) AS cost, SUM(x_grade='A') AS grade_a FROM defects GROUP BY x_month")
    c.execute("COMMIT")
    return n


def export(db: Db, dest: Path, app_version: str, now: str) -> dict:
    """dest 에 QIS.sqlite 를 만듦 — 같은 폴더의 임시 파일에 다 만든 뒤 os.replace (실패하면 dest 는 그대로).
    돌려줌: {n: 표마다 줄 수, size: 바이트}."""
    dest = Path(dest)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    try:
        tmp.unlink(missing_ok=True)
        n = build(db, tmp, app_version, now)
        with open(tmp, "rb+") as fh:
            os.fsync(fh.fileno())
        size = tmp.stat().st_size
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return {"n": n, "size": size}


def done_text(name: str, r: dict) -> str:
    """v6 토스트 '내려받기한 QIS.sqlite — 불량 … (xMB)' 의 파이썬판."""
    n = r["n"]
    return (f"저장했습니다: {name} — 불량 {n['defects']} · NCR {n['ncrs']} · 부품 {n['parts']} · 입고 {n['receipts']} "
            f"({r['size'] / 1048576:.1f}MB)")
