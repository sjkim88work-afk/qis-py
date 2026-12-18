"""입고 · PPM — v6.1 records/03-judgement.js · core/01-util.js · core/02-server-mode.js 에서 옮김.

입고(receipts)는 두 종류: 월 합계(직접 입력 · 월별 가져오기)와 입고 내역 줄(kind:'line', MES 거래명세서현황).
같은 협력사 · 같은 달에 내역 줄이 있으면 그 합계를 쓰고 월 합계 값은 무시한다 (이중 집계 방지).
PPM = 협력사 · 공동 귀책 불량 수량 ÷ 그 달 입고 수량 × 1,000,000 (협력사 품질 표와 같은 기준).
"""
from __future__ import annotations

from .js import js_round, locale_num, num, or_, s, truthy
from .model import Db


def is_line(r) -> bool:
    return bool(r) and r.get("kind") == "line"


def _rcv_index(db: Db):
    """(협력사, 달) → 입고 기록 (원래 순서), 협력사 → 문자열 달 (처음 나온 순서). 기록을 바꾸면 db.changed() 로 비워짐.
    협력사 · 달 값이 해시가 안 되는 기록이 있으면 None (그때는 예전처럼 전체를 훑음)."""
    mm = db.memo("rcv_idx")
    if "idx" in mm:
        return mm["idx"]
    by: dict = {}
    months: dict = {}
    idx = (by, months)
    try:
        for r in db.c["receipts"]:
            sid, m = r.get("supplierId"), r.get("month")
            by.setdefault((sid, m), []).append(r)
            if isinstance(m, str):
                ms = months.setdefault(sid, {})
                ms.setdefault(m, None)
    except TypeError:
        idx = None
    mm["idx"] = idx
    return idx


def _rcv_of(db: Db, sid, m) -> list:
    idx = _rcv_index(db)
    if idx is not None:
        try:
            return idx[0].get((sid, m), [])
        except TypeError:
            pass
    return [r for r in db.c["receipts"] if r.get("supplierId") == sid and r.get("month") == m]


def rcv_sum(db: Db, sid, m) -> float:
    L = _rcv_of(db, sid, m)
    lines = any(is_line(r) for r in L)
    a = 0
    for r in L:
        if is_line(r) == lines:
            a = a + num(r.get("qty"))
    return a


def _rcv_months(db: Db, sid) -> list:
    """sid 의 문자열 달 (입고 기록에 처음 나온 순서)."""
    idx = _rcv_index(db)
    if idx is not None:
        try:
            return list(idx[1].get(sid, {}))
        except TypeError:
            pass
    ms = []
    for r in db.c["receipts"]:
        m = r.get("month")
        if r.get("supplierId") == sid and isinstance(m, str) and m not in ms:
            ms.append(m)
    return ms


def rcv_sum_range(db: Db, sid, mf, mt) -> float:
    ms = [m for m in _rcv_months(db, sid) if mf <= m <= mt]
    t = 0
    for m in ms:
        t += rcv_sum(db, sid, m)
    return t


def ppm_counts(d: dict) -> bool:
    """PPM 에 넣는 불량: 협력사 · 공동 귀책 (귀책을 안 넣은 것 포함). 귀책 미정은 판정 전까지 빠짐."""
    return not truthy(d.get("resp")) or d.get("resp") in ("협력사", "공동")


def share_of(d: dict) -> float:
    if d.get("resp") != "공동":
        return 1
    inv = d.get("inv") if isinstance(d.get("inv"), dict) else {}
    return max(0, min(100, num(inv.get("share")))) / 100


def ppm_qty(db: Db, d: dict) -> float:
    """공동 귀책은 협력사 분담 비율만큼 (설정 ppmJoint = 0 이면 전량 · 분담 비율이 비어 있으면 전량)."""
    pj = db.settings.get("ppmJoint")
    inv = d.get("inv")
    joint = (d.get("resp") == "공동" and truthy(num(1 if pj is None else pj)) and truthy(inv)
             and inv.get("share") != "" and inv.get("share") is not None)
    return num(d.get("qty")) * (share_of(d) if joint else 1)


def sup_month_ppm(db: Db, sid, m) -> dict:
    rcv = rcv_sum(db, sid, m)
    q = 0
    for d in db.defects:
        if d.get("supplierId") == sid and s(or_(d.get("date"), "")).startswith(m) and ppm_counts(d):
            q = q + ppm_qty(db, d)
    return {"m": m, "rcv": rcv, "q": q, "ppm": (q / rcv) * 1e6 if truthy(rcv) else None}


def next_month(m: str) -> str:
    y, mo = (int(x) for x in m.split("-")[:2])
    return f"{y + mo // 12:04d}-{mo % 12 + 1:02d}"


def last_months(m: str, n: int) -> list[str]:
    """m 을 끝으로 n 개월 (오래된 달부터)."""
    y, mo = (int(x) for x in m.split("-")[:2])
    out = []
    for i in range(n - 1, -1, -1):
        k = y * 12 + (mo - 1) - i
        out.append(f"{k // 12:04d}-{k % 12 + 1:02d}")
    return out


def ppm_range(db: Db, sid, frm, to) -> dict | None:
    if not truthy(sid) or not truthy(frm) or not truthy(to) or frm > to:
        return None
    ms, m = [], frm
    for _ in range(36):
        if m > to:
            break
        ms.append(m)
        m = next_month(m)
    rows = [sup_month_ppm(db, sid, x) for x in ms]
    rcv = q = 0
    for r in rows:
        rcv = rcv + r["rcv"]
    for r in rows:
        q = q + r["q"]
    return {"rows": rows, "rcv": rcv, "q": q, "ppm": (q / rcv) * 1e6 if truthy(rcv) else None}


def ppm_txt(v) -> str:
    return "-" if v is None else locale_num(js_round(v))


def ppm_scar_recs(db: Db) -> list[dict]:
    """최근 완료된 N 개월 연속으로 기준 PPM 을 넘은 협력사 (그 기간 뒤 PPM 근거 NCR 이 이미 있으면 뺌)."""
    S = db.settings
    lim = num(S.get("ppmScar"))
    N = max(1, or_(num(S.get("ppmScarMonths")), 3))
    if not truthy(lim):
        return []
    prev = last_months(db.today[:7], 2)[0]
    ms = last_months(prev, N)
    out = []
    for sp in db.c["suppliers"]:
        rows = [sup_month_ppm(db, sp.get("id"), m) for m in ms]
        if not all(r["ppm"] is not None and r["ppm"] > lim for r in rows):
            continue
        if any(n.get("supplierId") == sp.get("id") and n.get("basis") == "PPM 초과" and s(or_(n.get("issueDate"), "")) >= ms[0] + "-01"
               for n in db.ncrs):
            continue
        out.append({"s": sp, "rows": rows, "from": ms[0], "to": ms[-1]})
    return out


def ppm_scar_preset(db: Db, sid) -> dict | None:
    """PPM 초과 NCR 을 발행할 때 미리 채우는 값."""
    r = next((x for x in ppm_scar_recs(db) if x["s"].get("id") == sid), None)
    if not r:
        return None
    lim = num(db.settings.get("ppmScar"))
    tot = ppm_range(db, sid, r["from"], r["to"])
    return {
        "supplierId": sid, "basis": "PPM 초과", "reqType": "8D 보고서", "ppmFrom": r["from"], "ppmTo": r["to"],
        "ppmVal": js_round(tot["ppm"]) if tot and tot["ppm"] is not None else "",
        "ppmTarget": lim,
        "ppmDetail": "\n".join(f"{x['m']}: {ppm_txt(x['ppm'])} PPM (불량 {locale_num(x['q'])} / 입고 {locale_num(x['rcv'])})"
                               for x in r["rows"]),
        "title": f"PPM 목표 초과 ({r['from']}~{r['to']}, 기준 {locale_num(lim)} PPM)",
    }
