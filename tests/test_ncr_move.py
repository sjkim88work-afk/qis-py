"""'공정 감사' NCR 을 협력사 심사로 옮기기 — 잃는 것이 없는지, 실패하면 옮기기 전 그대로인지."""
from __future__ import annotations

import copy
import sqlite3

import pytest

from qis.db import Store
from qis.domain import Db
from qis.domain import ncr_form as NF
from qis.domain import ncr_move as M
from qis.domain import supaudit as S
from qis.paths import db_path
from qis.ui import undo
from qis.ui.pages import supaudit as U
from qis.write.attach import FileOps
from test_supaudit import T, db_of, env  # noqa: F401 — env 는 fixture


def ncr(i, **k):
    return {"id": i, "no": f"NCR-2610-{i[1:].zfill(3)}", "basis": "공정 감사", "supplierId": "s1", "issueDate": "2026-10-05", "auditDate": "2026-10-02",
            "auditType": "제품 감사", "auditRef": "PA-7", "title": "토크", "partNo": "P-1", "partName": "커버", "finding": "기록 없음", "reqType": "8D 보고서", "owner": "김담당",
            "requestDate": "2026-10-05", "notifyDate": "2026-10-05", "dueDate": "2026-10-12", "defectIds": [],
            "logs": [{"id": "l1", "date": "2026-10-06", "kind": "연락", "text": "독촉 전화"}], **k}


CLOSED = {"replyDate": "2026-10-11", "validity": "적정", "approvedDate": "2026-10-12", "verifyDate": "2026-11-20", "verifyResult": "유효", "d4": "교육 누락"}


def with_ncrs(*ns):
    db = db_of()
    for n in ns:
        db.put("ncrs", n)
    return db


def test_groups_and_fields():
    db = with_ncrs(ncr("n1", **CLOSED), ncr("n2"), ncr("n3", auditDate="", auditRef=""), ncr("n4", basis="불량"))
    p = M.plan(db)
    assert [len(a["findings"]) for a in p.news] == [2, 1] and [a["no"] for a in p.news] == ["SA-26-001", "SA-26-002"] and not p.left
    a, (f1, f2) = p.news[0], p.news[0]["findings"]
    assert (a["kind"], a["scope"], a["doneDate"], a["planDate"], a["result"]) == ("정기 심사", "제품", "2026-10-02", "", "")
    assert S.product(a) == "커버 · P-1"
    assert f1["text"] == "토크\n기록 없음" and "교육 누락" in f1["action"] and (f1["replyDate"], f1["okDate"]) == ("2026-10-11", "2026-11-20")
    assert S.f_state(db, f1).key == "done" and S.f_state(db, f2).t == "회신 지연 79일" and f1["level"] == "미정"
    assert f1["ncr"] == db.by_id("ncrs", "n1") and f1["ncrNo"] == "NCR-2610-001"
    for x in p.news:                                                                  # 옮긴 심사는 계획일이 없어도 다시 저장됨
        db.put("saudits", x)
        b = S.save(db, x["id"], copy.deepcopy(x))
        assert not b.error and b.record["fromNcr"] and b.record["findings"][0]["ncr"]
    assert S.year_audits(db, "2026") == [] and len(S.pick(db, S.Filter(q="ncr-2610-002"))) == 1


@pytest.mark.parametrize("k, req, reply, key", [
    ({"notifyDate": "", "requestDate": ""}, "", "", "ask"),
    ({"replyDate": "2026-10-11", "validity": "보완요청"}, "2026-10-05", "", "wait"),
    ({"replyDate": "2026-10-11"}, "2026-10-05", "2026-10-11", "check"),
    ({"reqType": "단순 통보", "dueDate": ""}, "2026-10-05", "", "done"),
    ({"forceClose": {"date": "2026-11-01", "reason": "거래 종료"}}, "2026-10-05", "", "done"),
])
def test_states(k, req, reply, key):
    db = with_ncrs(ncr("n1", **k))
    a = M.plan(db).news[0]
    f = a["findings"][0]
    assert (f["reqDate"], f["replyDate"], S.f_state(db, f).key) == (req, reply, key)
    db.put("saudits", a)
    assert not S.save(db, a["id"], copy.deepcopy(a)).error


def test_linked_ncrs_stay():
    db = with_ncrs(ncr("n1", defectIds=["d1"]), ncr("n2", caseId="c1"), ncr("n3", supplierId=""))
    db.put("defects", {"id": "d1", "date": T, "ncrId": "n1"})
    db.put("cases", {"id": "c1", "CaseNo": "R-1"})
    p = M.plan(db)
    assert not p.news and sorted(w for _, w in p.left) == ["RCA 와 연결됨", "불량 1건과 연결됨", "협력사가 비어 있음"]


def test_number_is_not_used_again():
    db = with_ncrs(ncr("n9"))
    a = M.plan(db).news[0]
    db.put("saudits", a)
    db.put("ncrs", None, "n9")
    assert NF.gen_ncr_no(db, "2026-10-20") == "NCR-2610-010"


# ---- 화면 ----
def ours(db):
    return M.targets(db)


def seed(env, *ns):  # noqa: F811
    db, w = env["db"], env["w"]
    fid = "ab" + "0" * 14
    rec = {"id": fid, "name": "대책서.pdf", "type": "application/pdf", "size": 3, "date": T, "data": "data:application/pdf;base64,JVBERg=="}
    ns = [ncr(x, replyDocs=[fid] if x == ns[0] else []) for x in ns]
    from qis.ui.pages.defect_form import save_changes
    ok, err, _ = save_changes(db, w, [("ncrs", n["id"], n) for n in ns], main=[("ncrs", n["id"]) for n in ns], files=FileOps(put=[rec]))
    assert ok, err
    return db, w, env["data"] / "files" / fid[:2] / f"{fid}.json", fid


def test_move_backup_view_undo(env):  # noqa: F811
    db, w, path, fid = seed(env, "n71", "n72")
    before = copy.deepcopy(db.by_id("ncrs", "n71"))
    p = U.SupAuditPage(db, w)
    assert not p.b_move.isHidden() and "2건" in p.b_move.text()
    d = U.MoveDialog(db, w)
    assert d.run() and d.moved
    snap = next((w.backup_root / "db").glob("*ncrmove*.sqlite"))
    con = sqlite3.connect(snap)
    assert con.execute("SELECT COUNT(*) FROM records WHERE coll='ncrs' AND deleted=0 AND id LIKE 'n7%'").fetchone()[0] == 2      # 백업에는 옮기기 전 그대로
    con.close()
    again = Db.from_store(Store(db_path(env["data"])), today=T)
    assert ours(again) == [] and len(again.c["saudits"]) == 1
    a = again.c["saudits"][0]
    assert a["findings"][0]["ncr"]["logs"] == before["logs"] and path.exists()
    p.refresh()
    assert p.b_move.isHidden()
    db.put("ncrs", ncr("n79", supplierId=""))
    p.refresh()
    assert p.b_move.text() == "공정 감사 NCR 1건 남음"                                    # 옮길 수 없는 것만 남음
    left = U.MoveDialog(db, w)
    assert not left.b_ok.isEnabled() and not left.run() and left.table.item(0, 4).text() == "협력사가 비어 있음"
    db.put("ncrs", None, "n79")

    dlg = U.AuditDialog(db, w, a["id"])
    old = dlg.cards[0].open_old()
    assert old.ro and old.w["no"].text() == "NCR-2610-071" and old.docbox["replyDocs"].ids() == [fid] and old.b_save.isHidden()
    assert ours(db) == []                                                              # 보기만 — 기록은 그대로
    dlg.drop_finding(dlg.cards[0])
    assert dlg.save() and path.exists()                                               # 지적을 지워도 원래 NCR 의 첨부 파일은 남김

    undo.LAST.clear()


def test_undo_brings_ncrs_back(env):  # noqa: F811
    db, w, _path, _fid = seed(env, "n71")
    assert U.MoveDialog(db, w).run()
    assert undo.LAST[0].run()[0]
    assert [n["no"] for n in ours(db)] == ["NCR-2610-071"] and db.c["saudits"] == []


def test_failures_change_nothing(env, monkeypatch):  # noqa: F811
    db, w, _path, _fid = seed(env, "n71", "n72")
    with monkeypatch.context() as m:
        m.setattr(U.B, "run", lambda *a: (_ for _ in ()).throw(OSError("디스크 가득")))
        assert not U.MoveDialog(db, w).run()
    assert len(ours(db)) == 2 and db.c["saudits"] == [] and "디스크 가득" in env["boxes"][-1]
    real = w.sync

    def bad(changes, **k):                                                            # NCR 삭제만 거부
        if any(c["coll"] == "ncrs" and c["data"] is None for c in changes):
            return {"seq": 0, "warnings": [], "results": [{"coll": c["coll"], "id": c["id"], "ok": False, "error": "invalid", "message": "거부"} for c in changes]}
        return real(changes, **k)
    monkeypatch.setattr(w, "sync", bad)
    assert not U.MoveDialog(db, w).run()
    monkeypatch.undo()
    again = Db.from_store(Store(db_path(env["data"])), today=T)
    assert len(ours(again)) == 2 and again.c["saudits"] == [] and "되돌렸습니다" in env["boxes"][-1]
