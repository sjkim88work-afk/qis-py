"""NCR 강제 종결 · NCR 대응 현황 (v6.1 에 없는 규칙, 2026-12-27) — 판정 · 불량 · 진행 현황 · KPI · RCA · 집계 · 화면 저장."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QDialog

from qis.domain import Db
from qis.domain import kpi as KP
from qis.domain import logs as G
from qis.domain import ncr_actions as A
from qis.domain import ncr_list as N
from qis.domain import ncr_resp as NR
from qis.domain import prog as PG
from qis.domain import progress as P
from qis.domain import rca_case as RC
from qis.domain import rules as R
from qis.domain import sup as SU
from qis.ui.pages import ncr_actions as UA
from qis.ui.pages import ncrs as UN
from qis.ui.pages import sup as US
from qis.ui.pages.ncr_form import NcrDialog
from test_ncr_ui import _ids, _rec, env  # noqa: F401  (env = 픽스처)

TODAY = "2026-12-19"


def _ncr(i, **kw):
    return {"id": i, "no": f"NCR-{i}", "supplierId": "s1", "partNo": "P-1", "reqType": "8D 보고서", "issueDate": "2026-11-02",
            "notifyDate": "2026-11-02", "requestDate": "2026-11-02", "dueDate": "2026-11-10", "verifyDue": "2026-12-10", "defectIds": [], **kw}


def _db(*ncrs, cases=(), resp="협력사"):
    d = {"id": "d1", "date": "2026-11-01", "partNo": "P-1", "partName": "NUT", "type": "기능불량", "qty": 1, "resp": resp, "supplierId": "s1",
         "ncrId": "n1", "source": "수입검사"}
    recs = [{"coll": "suppliers", "id": x, "data": {"id": x, "name": nm}} for x, nm in (("s1", "가나"), ("s2", "다라"))]
    recs += [{"coll": "defects", "id": "d1", "data": d}] + [{"coll": "ncrs", "id": n["id"], "data": n} for n in ncrs]
    recs += [{"coll": "cases", "id": c["id"], "data": c} for c in cases]
    return Db.from_records(recs, today=TODAY, now=TODAY + "T00:00:00.000Z")


def _apply(db, b):
    assert not b.error, b.error
    new = {(k, i): r for k, i, r in b.changes}
    recs = [{"coll": k, "id": x["id"], "data": new.get((k, x["id"]), x)} for k in ("suppliers", "defects", "ncrs", "cases") for x in db.c[k]]
    return Db.from_records(recs, today=TODAY, now=TODAY + "T00:00:00.000Z")


def test_force_close_and_cancel():
    db = _db(_ncr("n1", defectIds=["d1"]))
    before = R.ncr_status(db.ncrs[0])
    assert before == "대책요청" and A.can_force(db, "n1") and not A.can_unforce(db, "n1")
    db2 = _apply(db, A.force_close(db, "n1", "협력사 미회신", "3회 독촉"))
    n = db2.ncrs[0]
    assert (R.ncr_status(n), R.ncr_label(n), R.ncr_close_date(n)) == ("종결", "강제 종결", TODAY)
    assert not n.get("replyDate") and not n.get("verifyDate") and n["forceClose"]["from"] == before
    assert not any(R.ncr_flags(db2, n).values()) and P.late_info(db2, "ncr", n) == []
    assert R.def_stage(db2, db2.defects[0])["label"] == "완료(강제 종결)"
    assert not [c for c in P.prog_cases(db2) if c["kind"] == "ncr"]
    assert [(c["status"], c["end"]) for c in PG.prog_done_cases(db2) if c["kind"] == "ncr"] == [("강제 종결", TODAY)]
    assert not A.can_force(db2, "n1") and not A.can_nudge(db2, "n1")
    assert N.mini(db2, n) == [True, False, False, False, False, True]          # 하지 않은 단계는 지난 것으로 보이지 않음
    db3 = _apply(db2, A.unforce(db2, "n1"))
    n = db3.ncrs[0]
    assert R.ncr_label(n) == before and "forceClose" not in n and n["forceHist"][0]["reason"] == "협력사 미회신"
    assert any("강제 종결 취소" in str(e) for e in G.auto_events(db3, None, n))


def test_refused():
    db = _db(_ncr("n1", notifyDate="", requestDate=""), _ncr("n2", reqType="단순 통보"))
    assert A.force_close(db, "n1", "협력사 미회신").error and A.force_close(db, "n2", "협력사 미회신").error
    db = _db(_ncr("n1"))
    assert A.force_close(db, "n1", "").error and "내용" in A.force_close(db, "n1", "기타", " ").error


def test_verified_later_is_normal_close():
    n = _ncr("n1", replyDate="2026-12-01", validity="적정", verifyDate="2026-12-15", verifyResult="유효", forceClose={"date": TODAY, "reason": "기타"})
    assert not R.ncr_forced(n) and R.ncr_label(n) == "종결" and R.ncr_close_date(n) == "2026-12-15"


def test_not_counted_as_success():
    fc = {"date": "2026-12-05", "reason": "협력사 미회신"}                      # 검증 기한 (12-10) 전에 강제 종결
    db = _db(_ncr("n1", forceClose=fc, caseId="c1"), cases=[{"id": "c1", "NcrId": "n1", "Status": "진행중", "Stage": "대책", "DefectIds": []}])
    assert KP._ncr8d(db, "2026-12") == (0, 1)
    c = db.c["cases"][0]
    assert not RC.ncr_ok(db, c) and not RC.ncr_done(db, c)
    ng = _db(_ncr("n1", forceClose=fc, verifyDate="2026-12-04", verifyResult="무효(재발)"), cases=[c])
    assert not RC.ncr_done(ng, c) and not A.can_rework(ng, "n1")


def test_response_tally():
    fc = {"date": TODAY, "reason": "협력사 미회신"}
    db = _db(_ncr("n1"), _ncr("n2", forceClose=fc), _ncr("n3", replyDate="2026-11-20", forceClose=fc), _ncr("n4", replyDate="2026-11-09"),
             _ncr("n5", replyDate="2026-11-20"), _ncr("n6", reqType="단순 통보"), _ncr("n7", issueDate="2026-01-02"),
             _ncr("n8", supplierId="s2", dueDate="2026-12-30", logs=[{"nudge": True, "date": "2026-12-01"}]))
    xs = NR.rows(db, "2026-11-01", TODAY)
    assert [x["name"] for x in xs] == ["가나", "다라"]                       # 미대응 많은 것부터
    a, b = xs
    assert (a["req"], a["noReply"], a["lateReply"], a["force"], a["bad"]) == (5, 2, 2, 2, 3) and a["rate"] == 0.6
    assert (b["req"], b["noReply"], b["nudge"], b["bad"]) == (1, 0, 1, 0)
    t = NR.total(xs)
    assert (t["req"], t["bad"], t["rate"]) == (6, 3, 0.5) and "미대응률 50%" in NR.summary(xs)
    assert [x["name"] for x in NR.rows(db, "2026-11-01", TODAY, "nudge", -1)] == ["다라", "가나"]
    assert NR.rows(db, "2025-01-01", "2025-12-31") == [] and NR.total([])["rate"] == 0
    # 강제 종결해도 협력사별 품질 현황의 회신지연에서 빠지지 않음
    late = lambda d: next(x["late"] for x in SU.sup_stats(d, "2026-11-01", TODAY) if x["s"]["id"] == "s1")  # noqa: E731
    assert late(_db(_ncr("n1"))) == late(_db(_ncr("n1", forceClose=fc))) == 1
    f = lambda st: {n["id"] for n in N.filter_ncrs(db, N.NcrFilter(status=st))}  # noqa: E731
    assert f("force") == {"n2", "n3"} and f("noReply") == {"n1", "n2", "n7"} and not f("open") & {"n2", "n3"}


def test_list_menu_saves_and_undo(env, monkeypatch):  # noqa: F811
    from qis.ui import undo
    db = env["db"]
    page = UN.NcrPage(db, env["writer"])
    items = dict(page.menu_items("z1"))
    assert "강제 종결" in items and "강제 종결" not in dict(page.menu_items("z2")) and "강제 종결" not in dict(page.menu_items("z3"))
    monkeypatch.setattr(UA.ForceDialog, "exec", lambda self: (self.text.setPlainText("회신 없음"), 1)[1])
    undo.LAST.clear()
    items["강제 종결"]()
    assert _rec(env["data"], "z1")["forceClose"]["reason"] == "협력사 미회신" and _rec(env["data"], "z1")["forceClose"]["text"] == "회신 없음"
    assert "z1" not in _ids(page) and undo.LAST
    assert undo.LAST[-1].run()[0] and "forceClose" not in _rec(env["data"], "z1")


def test_form_button_and_normal_save_keeps_it(env, monkeypatch):  # noqa: F811
    db = env["db"]
    monkeypatch.setattr(UA.ForceDialog, "exec", lambda self: 1)
    d = NcrDialog(db, env["writer"], "z1")
    assert d.b_force.text() == "강제 종결" and not d.b_force.isHidden()
    assert d.force() and d.changed
    d = NcrDialog(db, env["writer"], "z1")
    assert d.b_force.text() == "강제 종결 취소" and "협력사 미회신" in d.banner.text()
    assert d.save() and _rec(env["data"], "z1")["forceClose"]                   # 다른 칸을 저장해도 남음
    d = NcrDialog(db, env["writer"], "z1")
    d.actions.ask = lambda *a, **k: True
    assert d.force() and "forceClose" not in _rec(env["data"], "z1") and len(_rec(env["data"], "z1")["forceHist"]) == 1
    assert NcrDialog(db, None, "z1").b_force.isHidden()                          # 보기 전용


def test_dialog_asks_text_for_other(env):  # noqa: F811
    dlg = UA.ForceDialog(None, env["db"], "z1")
    dlg.reason.setCurrentText("기타")
    dlg._ok()
    assert dlg.err.text() and dlg.result() != QDialog.Accepted
    dlg.text.setPlainText("고객 합의")
    dlg._ok()
    assert dlg.result() == QDialog.Accepted


def test_sup_page_tab_and_go(env):  # noqa: F811
    db, went = env["db"], []
    A_ = UA.Actions(None, db, env["writer"], lambda m: None, lambda: None)
    assert A_.force("z1", {"reason": "협력사 미회신"})
    page = US.SupPage(db, env["writer"], nav=lambda k, f=None: went.append((k, f)))
    page.show_view("nr")
    assert page.view() == "nr" and page.nr.rowCount() == len(page.nr_rows) + 1
    r = next(i for i, x in enumerate(page.nr_rows) if x["sid"] == "s3")
    page._nr_clicked(r, NR.KEYS.index("force"))
    assert went[-1][0] == "ncr"
    lst = UN.NcrPage(db, env["writer"])
    lst.apply_filter(went[-1][1])
    assert _ids(lst) == ["z1"] and lst.sup.currentData() == "s3" and lst.d_from.iso() == page.f.frm
    n = len(went)
    page._nr_clicked(len(page.nr_rows), 0)                                        # 합계 줄 · 숫자만 있는 칸은 누를 수 없음
    page._nr_clicked(r, NR.KEYS.index("rate"))
    assert len(went) == n
