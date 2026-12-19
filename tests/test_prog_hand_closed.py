"""NCR 에 묶인 불량을 모두 '수동 종결 (예외)' 로 닫으면 진행 현황의 끝나지 않은 건에서 빠지고 끝난 건에 나오는지 (v6.1 에 없는 규칙)."""
from __future__ import annotations

from qis.domain import Db
from qis.domain import prog as PG
from qis.domain import progress as P

TODAY = "2026-12-19"


def _db(closed_a, closed_b, ids=("d1", "d2")):
    def d(i, cl):
        x = {"date": "2026-11-01", "partNo": "P-1", "partName": "SPINDLE NUT", "type": "기능불량", "qty": 1, "resp": "협력사", "ncrId": "n1"}
        if cl:
            x["closed"] = {"date": "2026-12-01", "reason": "고객 특채 확정"}
        x["id"] = i
        return {"coll": "defects", "id": i, "data": x}
    n = {"no": "NCR-26-001", "partNo": "P-1", "partName": "SPINDLE NUT", "issueDate": "2026-11-02", "notifyDate": "2026-11-02",
         "requestDate": "2026-11-02", "dueDate": "2026-11-10", "defectIds": list(ids)}
    n["id"] = "n1"
    recs = [d("d1", closed_a), d("d2", closed_b), {"coll": "ncrs", "id": "n1", "data": n}]
    return Db.from_records(recs, today=TODAY, now=TODAY + "T00:00:00.000Z")


def _open_ncr(db):
    return [c for c in P.prog_cases(db) if c["kind"] == "ncr"]


def test_all_defects_closed_leaves_progress():
    db = _db(True, True)
    assert _open_ncr(db) == []
    done = [c for c in PG.prog_done_cases(db) if c["kind"] == "ncr"]
    assert [(c["id"], c["status"]) for c in done] == [("n1", "수동 종결")]


def test_one_defect_still_open_keeps_ncr():
    db = _db(True, False)
    assert [c["id"] for c in _open_ncr(db)] == ["n1"]
    assert not [c for c in PG.prog_done_cases(db) if c["kind"] == "ncr"]


def test_ncr_without_defects_stays():
    db = _db(True, True, ids=())
    assert [c["id"] for c in _open_ncr(db)] == ["n1"]
