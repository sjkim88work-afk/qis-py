"""(v6.1 qis/relational.py 와 같은 내용 — 점검(check)은 v6 에만 둠. 바꾸면 양쪽을 같이 바꾼다.)

관계형 표 갱신 — records(JSON 원본)를 저장할 때 같은 묶음 안에서 정리된 표도 함께 고친다.

표 · 열 · 보기(view)의 정의는 qis/db/schema2.py.
  apply(c, coll, rid, data, rev, deleted, at)   기록 한 건 반영 (Store 가 저장 직후 호출)
  rebuild(c)                                    표를 비우고 records 에서 전부 다시 만듦
  ensure()                                      시작할 때: 표가 아직 안 만들어졌거나 열 구성(REL_VERSION)이 바뀌었으면 rebuild
  check()                                       원본과 표가 같은지 · 연결이 끊긴 곳이 있는지 (python -m qis check)

연결(*_id)은 저장 순서와 상관없이 맞춰진다: 불량이 먼저 오고 협력사가 나중에 오면, 협력사가 올 때 그 불량의 supplier_id 가 채워진다.
"""
from __future__ import annotations

import json

from .checks import is_date

REL_VERSION = "1"          # 열 구성이나 값 만드는 방식을 바꾸면 올린다 → 다음에 켤 때 표를 다시 만듦
TABLES = ("suppliers", "parts", "ncrs", "defects", "receipts")     # 만드는 순서 (가리키는 대상이 먼저)
COLLS = set(TABLES)


def _t(v):
    """글자 항목 — 앞뒤 공백을 뺀 문자열, 비었으면 None."""
    if v is None or isinstance(v, (dict, list, bool)):
        return None
    s = str(v).strip()
    return s or None


def _d(v):
    return v if is_date(v) else None


def _n(v):
    """수량 — 화면의 num()(Number(v)) 과 같게: 숫자와 숫자 모양 문자열만. 그 밖은 None."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if v == v and abs(v) != float("inf") else None
    if isinstance(v, str) and v.strip():
        try:
            f = float(v.strip())
        except ValueError:
            return None
        return f if f == f and abs(f) != float("inf") else None
    return None


def _share(d: dict):
    inv = d.get("inv")
    if not isinstance(inv, dict) or inv.get("share") in ("", None):
        return None
    return _n(inv.get("share")) or 0.0


def _month(v):
    v = _t(v)
    return v if v and len(v) == 7 and is_date(v + "-01") else None


# coll → 기록(dict)에서 열 값을 만드는 함수. 연결 열(*_id)은 여기 없음 — _link 가 채움
ROW = {
    "suppliers": lambda d: {"code": _t(d.get("code")), "name": _t(d.get("name")), "items": _t(d.get("items"))},
    "parts": lambda d: {"part_no": _t(d.get("partNo")), "name": _t(d.get("name")), "model": _t(d.get("model")),
                        "supplier_ref": _t(d.get("supplierId"))},
    "ncrs": lambda d: {"no": _t(d.get("no")), "title": _t(d.get("title")), "basis": _t(d.get("basis")) or "불량",
                       "req_type": _t(d.get("reqType")), "owner": _t(d.get("owner")),
                       "supplier_ref": _t(d.get("supplierId")), "part_no": _t(d.get("partNo")), "part_name": _t(d.get("partName")),
                       "issue_date": _d(d.get("issueDate")), "notify_date": _d(d.get("notifyDate")),
                       "request_date": _d(d.get("requestDate")), "due_date": _d(d.get("dueDate")), "d3_due": _d(d.get("d3Due")),
                       "d3_date": _d(d.get("d3Date")), "reply_date": _d(d.get("replyDate")), "verify_due": _d(d.get("verifyDue")),
                       "verify_date": _d(d.get("verifyDate")), "validity": _t(d.get("validity")),
                       "verify_result": _t(d.get("verifyResult")), "concession": _t(d.get("concession")),
                       "repeat_of": _t(d.get("repeatOf"))},
    "defects": lambda d: {"date": _d(d.get("date")), "source": _t(d.get("source")), "type": _t(d.get("type")),
                          "model": _t(d.get("model")), "lot": _t(d.get("lot")), "part_no": _t(d.get("partNo")),
                          "part_name": _t(d.get("partName")), "supplier_ref": _t(d.get("supplierId")),
                          "qty": _n(d.get("qty")), "insp_qty": _n(d.get("inspQty")), "fg_qty": _n(d.get("fgQty")),
                          "disposition": _t(d.get("disposition")), "resp": _t(d.get("resp")), "share": _share(d),
                          "owner": _t(d.get("owner")), "ncr_ref": _t(d.get("ncrId"))},
    "receipts": lambda d: {"kind": _t(d.get("kind")), "month": _month(d.get("month")), "date": _d(d.get("date")),
                           "qty": _n(d.get("qty")), "src": _t(d.get("src")), "supplier_ref": _t(d.get("supplierId")),
                           "part_no": _t(d.get("partNo"))},
}
SUP_LINKED = ("parts", "ncrs", "defects", "receipts")     # supplier_ref → supplier_id 가 있는 표
PART_LINKED = ("ncrs", "defects", "receipts")             # part_no → part_id 가 있는 표
PART_PICK = "(SELECT p.id FROM parts p WHERE p.part_no={0}.part_no AND p.deleted=0 ORDER BY p.id LIMIT 1)"


class Relational:
    def __init__(self, db):
        self.db = db

    # ---- 한 건 반영 ----
    def apply(self, c, coll: str, rid: str, data: dict | None, rev: int, deleted: bool, at: str | None) -> None:
        if coll not in COLLS:
            return
        if data is None:      # 내용 없이 지워진 기록 (아주 예전 자료) — 표에 있으면 지움 표시만
            c.execute(f"UPDATE {coll} SET deleted=1, rev=?, updated_at=? WHERE id=?", (rev, at, rid))
            return
        row = ROW[coll](data)
        cols = ["id", *row, "deleted", "rev", "updated_at"]
        vals = [rid, *row.values(), 1 if deleted else 0, rev, at]
        c.execute(f"INSERT INTO {coll}({','.join(cols)}) VALUES({','.join('?' * len(cols))}) "
                  f"ON CONFLICT(id) DO UPDATE SET {','.join(f'{k}=excluded.{k}' for k in cols[1:])}", vals)
        self._link(c, coll, rid, data)

    def _link(self, c, coll: str, rid: str, data: dict) -> None:
        """이 줄이 가리키는 곳(*_id)과, 이 줄을 가리키던 다른 줄들의 연결을 맞춤."""
        if coll in SUP_LINKED:
            c.execute(f"UPDATE {coll} SET supplier_id=(SELECT s.id FROM suppliers s WHERE s.id={coll}.supplier_ref) WHERE id=?", (rid,))
        if coll in PART_LINKED:
            c.execute(f"UPDATE {coll} SET part_id={PART_PICK.format(coll)} WHERE id=?", (rid,))
        if coll == "suppliers":           # 이 협력사를 적어 둔 줄들
            for t in SUP_LINKED:
                c.execute(f"UPDATE {t} SET supplier_id=? WHERE supplier_ref=? AND supplier_id IS NULL", (rid, rid))
        elif coll == "parts":             # 품번으로 연결 — 품번을 바꿨거나 지웠을 수 있으므로 관련 줄을 다시 고름
            pno = c.execute("SELECT part_no FROM parts WHERE id=?", (rid,)).fetchone()["part_no"]
            for t in PART_LINKED:
                c.execute(f"UPDATE {t} SET part_id={PART_PICK.format(t)} WHERE part_id=?", (rid,))
                if pno is not None:
                    c.execute(f"UPDATE {t} SET part_id={PART_PICK.format(t)} WHERE part_no=?", (pno,))
        elif coll == "ncrs":
            ids = data.get("defectIds")
            refs = list(dict.fromkeys(x for x in ids if isinstance(x, str) and x)) if isinstance(ids, list) else []
            c.execute("DELETE FROM ncr_defects WHERE ncr_id=?", (rid,))
            for ref in refs:
                c.execute("INSERT INTO ncr_defects(ncr_id,defect_ref,defect_id) VALUES(?,?,(SELECT d.id FROM defects d WHERE d.id=?))",
                          (rid, ref, ref))
            c.execute("UPDATE defects SET ncr_id=? WHERE ncr_ref=? AND ncr_id IS NULL", (rid, rid))
        elif coll == "defects":
            c.execute("UPDATE defects SET ncr_id=(SELECT n.id FROM ncrs n WHERE n.id=defects.ncr_ref) WHERE id=?", (rid,))
            c.execute("UPDATE ncr_defects SET defect_id=? WHERE defect_ref=? AND defect_id IS NULL", (rid, rid))

    # ---- 전부 다시 만들기 ----
    def rebuild(self, c) -> dict:
        c.execute("UPDATE defects SET ncr_id=NULL")
        for t in ("ncr_defects", "receipts", "defects", "ncrs", "parts", "suppliers"):
            c.execute(f"DELETE FROM {t}")
        cnt = {}
        for coll in TABLES:
            rows = c.execute("SELECT id,rev,data,deleted,updated_at FROM records WHERE coll=? ORDER BY id", (coll,)).fetchall()
            for r in rows:
                if r["data"]:
                    self.apply(c, coll, r["id"], json.loads(r["data"]), r["rev"], bool(r["deleted"]), r["updated_at"])
            cnt[coll] = len(rows)
        c.execute("INSERT INTO meta(k,v) VALUES('rel',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (REL_VERSION,))
        return cnt

    def ensure(self) -> bool:
        """표가 최신이 아니면 다시 만든다. 다시 만들었으면 True."""
        if self.db.get_meta("rel") == REL_VERSION:
            return False
        with self.db.tx() as c:
            self.rebuild(c)
        return True
