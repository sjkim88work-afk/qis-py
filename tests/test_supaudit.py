"""협력사 심사 — 판정 · 번호 · 확인 (도메인) 과 화면 (저장 · 첨부 · 삭제 · 되돌리기). 불량 NCR 과 섞이지 않는지."""
from __future__ import annotations

import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis import attach as A
from qis.db import Store
from qis.domain import Db
from qis.domain import followup as F
from qis.domain import master as M
from qis.domain import supaudit as S
from qis.domain import supaudit_print as P
from qis.paths import db_path
from qis.ui import undo
from qis.ui.pages import issue_form as UI
from qis.ui.pages import supaudit as U
from qis.write import Writer
from test_write_golden import base_db

T = "2026-12-30"


def aud(i="a1", **k):
    return {"id": i, "no": f"SA-26-{i}", "supplierId": "s1", "supplierName": "가나", "kind": "정기 심사", "scope": "공정", "planDate": "2026-12-10",
            "doneDate": "", "result": "", "reportDocs": [], "findings": [], **k}


def fnd(seq=1, **k):
    return {"id": f"f{seq}", "seq": seq, "level": "경부적합", "text": "토크 기록 없음", "docs": [], **k}


def db_of(*audits):
    recs = [{"coll": "suppliers", "id": i, "data": {"id": i, "name": n}} for i, n in (("s1", "가나"), ("s2", "다라"))]
    return Db.from_records(recs + [{"coll": "saudits", "id": a["id"], "data": a} for a in audits], today=T)


DONE = {"doneDate": "2026-12-20", "result": "적합", "reportDocs": ["r"]}


@pytest.mark.parametrize("k, text, key, late", [
    ({"planDate": "2027-01-09"}, "계획 D-10", "plan", 0),
    ({"planDate": T}, "계획 D-day", "plan", 0),
    ({}, "실시 지연 20일", "plan", 20),
    ({"doneDate": T}, "보고서 없음", "report", 0),
    ({"doneDate": "2026-12-20"}, "보고서 없음 10일", "report", 10),
    ({**DONE, "result": ""}, "결과 없음", "report", 0),
    (DONE, "완료", "done", 0),
    ({**DONE, "findings": [fnd()]}, "지적 1건 조치 중", "find", 0),
    ({**DONE, "findings": [fnd(reqDate="2026-12-20", dueDate="2026-12-27")]}, "회신 지연 3일", "find", 3),
    ({**DONE, "findings": [fnd(reqDate="2026-12-20", replyDate="2026-12-22", okDate="2026-12-23")]}, "완료", "done", 0),
])
def test_state(k, text, key, late):
    db = db_of(aud(**k))
    st = S.state(db, db.c["saudits"][0])
    assert (st.t, st.key, st.late) == (text, key, late) and S.badge_n(db) == (1 if late else 0)


@pytest.mark.parametrize("k, text", [
    ({}, "요청 전"), ({"reqDate": T}, "회신 대기"), ({"reqDate": T, "dueDate": "2027-01-04"}, "회신 대기 D-5"),
    ({"reqDate": T, "replyDate": T}, "확인 필요"), ({"okDate": T}, "종결")])
def test_finding_state(k, text):
    assert S.f_state(db_of(), fnd(**k)).t == text


def test_late_finding_behind_missing_report():
    """보고서가 없어도 회신이 늦은 지적은 지연으로 셈."""
    db = db_of(aud(doneDate=T, findings=[fnd(reqDate="2026-12-20", dueDate="2026-12-27")]))
    assert S.badge_n(db) == 1 and len(S.pick(db, S.Filter("late"))) == 1 and S.kpis(db)["find"]["s"] == "회신 지연 1건"


def test_pick_order_and_filters():
    db = db_of(aud("done", **DONE), aud("late"), aud("soon", planDate="2027-01-05", supplierId="s2"), aud("far", planDate="2027-05-05"))
    ids = lambda **k: [a["id"] for a in S.pick(db, S.Filter(**k))]  # noqa: E731
    assert ids() == ["late", "soon", "far", "done"]
    assert ids(view="soon") == ["soon"] and ids(view="done") == ["done"] and ids(sup="s2") == ["soon"] and ids(q="다라") == ["soon"]
    assert ids(frm="2027-01-01", to="2027-01-31") == ["soon"]
    assert S.kpis(db)["done"]["v"] == "1/2"


def test_number_and_checks():
    db = db_of(aud(no="SA-26-004"))
    o = {**S.blank(db, "s2"), "planDate": "2026-12-31"}
    b = S.save(db, None, o)
    assert b.record["no"] == "SA-26-005" and b.record["supplierName"] == "다라"
    assert S.save(db, None, {**o, "planDate": "2027-01-10"}).record["no"] == "SA-27-001"
    err = lambda **k: S.save(db, None, {**o, **k}).error  # noqa: E731
    assert err(supplierId="") == "협력사를 고르세요" and err(planDate="") == "계획일을 입력하세요"
    assert err(doneDate="2026-12-31") and err(result="적합") and err(findings=[fnd()])
    f = lambda **k: err(doneDate=T, findings=[fnd(**k)])  # noqa: E731
    assert f() == "" and f(text=" ") and f(dueDate=T) and f(reqDate=T, dueDate="2026-12-29") and f(replyDate="2027-01-01")
    assert f(okDate=T) and f(okDate=T, level="관찰사항") == "" and f(replyDate=T, okDate="2026-12-29")
    assert S.new_finding({"findings": [fnd(3)]})["seq"] == 4


def test_not_mixed_with_defect_ncr():
    db = db_of(aud(**DONE, findings=[fnd(reqDate="2026-12-20", dueDate="2026-12-27")]))
    assert F.rows(db) == [] and db.ncrs == [] and F.badge_n(db) == 0


def test_supplier_delete_keeps_name():
    db = db_of(aud(**DONE))
    assert "협력사 심사 1건 (협력사 이름은 남음)" in M.del_sup_ask(db, "s1")["items"]
    first, mains, *_ = M.del_sup(db, "s1")
    assert mains == [("saudits", "a1")]
    r = next(d for k, _i, d in first if k == "saudits")
    assert r["supplierId"] == "" and S.sup_name(db, r) == "가나" and not S.save(db, "a1", r).error


# ---- 화면 ----
@pytest.fixture
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    w = Writer(data, today=T, backup=False)
    assert w.sync([{"coll": "suppliers", "id": "s1", "data": {"id": "s1", "name": "가나"}}])["results"][0]["ok"]
    store = Store(db_path(data))
    db = Db.from_store(store, today=T)
    db.data_dir = data
    boxes, ans = [], {"confirm": True}
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda _p, _t, text, *a: boxes.append(text)))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    monkeypatch.setitem(UI.UI_ASK, "confirm", lambda title, body: boxes.append(title) or ans["confirm"])
    yield {"data": data, "db": db, "w": w, "boxes": boxes, "ans": ans}
    w.close()
    store.close()


def test_save_report_finding_delete_undo(env, qapp):
    db, w = env["db"], env["w"]
    d = U.AuditDialog(db, w)
    assert not d.save() and env["boxes"] == ["협력사를 고르세요"]
    d.sup.setCurrentIndex(d.sup.findData("s1"))
    d.d_plan.set_iso("2026-12-28")
    d.d_done.set_iso("2026-12-29")
    d.report.add_sources([A.Source.from_bytes("보고서.pdf", b"%PDF-1.4 x")])
    c = d.add_finding()
    c.text.setPlainText("토크 기록 없음")
    c.d["reqDate"].set_iso("2026-12-29")
    assert c.d["dueDate"].iso() == S.due_for(db, "2026-12-29") == "2027-01-05"
    assert not c.b_reply.isEnabled()                                                  # 저장하기 전에는 개선 결과를 넣을 수 없음
    assert d.save() and d.saved_any
    a = db.c["saudits"][0]
    r = U.ReplyDialog(db, w, a["id"], a["findings"][0]["id"])
    r.docs.add_sources([A.Source.from_bytes("증빙.pdf", b"%PDF-1.4 y")])
    assert r.save() and r.saved
    a = Db.from_store(Store(db_path(env["data"])), today=T).c["saudits"][0]            # 다시 열어도 그대로
    assert a["no"] == "SA-26-001" and len(a["reportDocs"]) == 1 and a["findings"][0]["docs"]
    fid = a["findings"][0]["docs"][0]
    assert (env["data"] / "files" / fid[:2] / f"{fid}.json").exists()
    con = sqlite3.connect(env["data"] / "qis.db")
    assert con.execute("SELECT label FROM audit WHERE coll='saudits'").fetchall() == [("SA-26-001 가나",)] * 2        # 심사 · 개선 결과
    con.close()

    p = U.SupAuditPage(db, w)
    assert p.table.rowCount() == 1 and p.table.item(0, 0).text() == "지적 1건 조치 중"
    p.kpis["find"].on_click()
    assert p.mode == "find" and p.table.item(0, 1).text() == "SA-26-001-1"
    p._go(0)
    d = U.AuditDialog(db, w, a["id"])
    d.cards[0].text.setPlainText("바꿈")
    env["ans"]["confirm"] = False
    d.reject()                                                                        # 쓰던 것이 있으면 물음
    assert env["boxes"][-1] == "저장하지 않고 닫을까요?"
    env["ans"]["confirm"] = True
    d.drop_finding(d.cards[0])                                                        # 지적을 지우면 그 첨부도 휴지통으로
    assert d.save() and db.c["saudits"][0]["findings"] == []
    assert not (env["data"] / "files" / fid[:2] / f"{fid}.json").exists()
    d = U.AuditDialog(db, w, a["id"])
    assert d.delete() and db.c["saudits"] == []
    assert undo.LAST[0].run()[0] and db.c["saudits"][0]["no"] == "SA-26-001"


def test_plan_window_shows_plan_only(env):
    db, w = env["db"], env["w"]
    db.put("parts", {"id": "px", "partNo": "ZX-1", "name": "브래킷", "model": "NX5", "supplierId": "s1"})
    d = U.AuditDialog(db, w)
    assert d.done_box.isHidden() and not d.more.isHidden() and d.b_done.isHidden()
    d._part("ZX-1")
    d.part_no.setText("ZX-1")
    assert (d.sup.currentData(), d.part_name.text(), d.model.currentText()) == ("s1", "브래킷", "NX5")
    assert [x["v"] for x in d.pick.source()] == ["ZX-1"] or all(db_part(db, x["v"]) == "s1" for x in d.pick.source())
    d.d_plan.set_iso("2027-03-02")
    assert d.save()
    a = db.c["saudits"][0]
    assert S.product(a) == "브래킷 · ZX-1 · NX5" and len(S.pick(db, S.Filter(q="브래킷"))) == 1
    assert "브래킷 · ZX-1 · NX5" in P.year_html(db, "2027")["html"]
    p = U.SupAuditPage(db, w)
    assert "브래킷" in p.table.item(0, 2).data(U.HTML_ROLE)
    d = U.AuditDialog(db, w, a["id"])                                                 # 아직 계획일 전 — 누르면 실적 칸이 나옴
    assert d.done_box.isHidden() and not d.b_done.isHidden()
    d.b_done.click()
    assert not d.done_box.isHidden() and d.b_done.isHidden()
    d.scope.setCurrentIndex(d.scope.findData("시스템"))
    assert d.part_no.isHidden() and d.save() and S.product(db.c["saudits"][0]) == ""
    db.put("saudits", aud("a9"))
    assert not U.AuditDialog(db, w, "a9").done_box.isHidden()                         # 계획일이 지났으면 바로


def db_part(db, no):
    return next(p.get("supplierId") for p in db.c["parts"] if p.get("partNo") == no)


def test_reply_window_is_separate(env):
    db, w = env["db"], env["w"]
    db.put("saudits", aud(**{**DONE, "reportDocs": []}, findings=[fnd(), fnd(2, reqDate="2026-12-20", dueDate="2026-12-27")]))
    d = U.AuditDialog(db, w, "a1")
    c = d.cards[1]
    c.text.setPlainText("쓰던 글")
    r = U.ReplyDialog(db, w, "a1", "f2")
    assert "토크" in r.text.text()
    r.d["okDate"].set_iso("2026-12-29")
    assert not r.save() and "회신일" in env["boxes"][-1]
    r.action.setPlainText("체크시트 추가")
    r.d["replyDate"].set_iso("2026-12-28")
    U.ReplyDialog.exec, old = lambda self: setattr(self, "saved", r.save()), U.ReplyDialog.exec
    try:
        c.open_reply()
    finally:
        U.ReplyDialog.exec = old
    f = db.by_id("saudits", "a1")["findings"]
    assert (f[1]["action"], f[1]["okDate"], f[1]["text"], f[0]["text"]) == ("체크시트 추가", "2026-12-29", "토크 기록 없음", "토크 기록 없음")
    assert d.replied and "종결 2026-12-29" in c.sum.text() and c.text.toPlainText() == "쓰던 글"
    assert d.save()                                                                   # 심사를 저장해도 개선 결과가 되돌아가지 않음
    f = db.by_id("saudits", "a1")["findings"][1]
    assert (f["text"], f["action"], f["okDate"]) == ("쓰던 글", "체크시트 추가", "2026-12-29")

    p = U.SupAuditPage(db, w)
    p.set_mode("find")
    got = []
    p.open, p.open_reply = lambda rid, fid="", **k: got.append(("심사", fid)), lambda rid, fid: got.append(("개선", fid))
    p._go(0)
    p._go(1)
    assert got == [("심사", "f1"), ("개선", "f2")]                                      # 요청 전이면 지적을 쓰는 창, 아니면 개선 결과 창
    ro = U.ReplyDialog(db, None, "a1", "f2")
    assert ro.b_save.isHidden() and not ro.action.isEnabled()


def test_readonly_and_empty(env):
    db = env["db"]
    p = U.SupAuditPage(db)
    assert p.b_new.isHidden() and "협력사 심사 기록이 없습니다" in p.empty.text() and p.open(None) is None
    db.put("saudits", aud(**DONE, findings=[fnd()]))
    d = U.AuditDialog(db, None, "a1")
    assert d.b_save.isHidden() and d.b_add.isHidden() and not d.sup.isEnabled() and not d.cards[0].text.isEnabled()


def test_new_ncr_has_no_audit_basis(env):
    from qis.ui.pages.ncr_form import NcrDialog
    db = env["db"]
    has = lambda f: f.w["basis"].findData("공정 감사") >= 0  # noqa: E731
    assert not has(NcrDialog(db, env["w"], None))
    db.put("ncrs", {"id": "n9", "no": "NCR-9", "basis": "공정 감사", "supplierId": "s1", "issueDate": T})
    assert has(NcrDialog(db, env["w"], "n9"))


def test_wheel_does_not_change_combo(env):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    d = U.AuditDialog(env["db"], env["w"])
    c = d.add_finding()
    for w in (d.kind, c.level):
        i = w.currentIndex()
        QApplication.sendEvent(w, QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier,
                                              Qt.NoScrollPhase, False))
        assert w.currentIndex() == i


# ---- 연간 계획 · 실적 ----
def test_year_rows_and_sum():
    db = db_of(aud("a1", **DONE), aud("a2", planDate="2026-11-05"), aud("a3", planDate="2026-12-31", doneDate="2027-01-04"),
               aud("a4", planDate="2027-02-01"), aud("a5", planDate="2027-01-20", planDate0="2026-10-02"))
    r = S.year_rows(db, "2026")
    assert [x.name for x in r] == ["가나"] and [x.name for x in S.year_rows(db, "2026", True)] == ["가나", "다라"]
    assert sorted(r[0].plan) == [10, 11, 12] and sorted(r[0].real) == [11, 12]
    assert [S.plan_txt(a, "2026") for a in r[0].plan[10]] == ["○ 10/2\n→ 27-01-20"]
    assert [S.real_txt(a, "2026") for m in (11, 12) for a in r[0].real[m]] == ["지연", "● 12/20", "● 27-01-04"]
    k = S.year_sum(db, "2026")
    assert (k["plan"], k["done"], k["rate"], k["intime"], k["late"], k["moved"]) == (4, 2, "50%", 1, 1, 1)
    assert S.year_sum(db, "2030")["rate"] == "-" and S.plan_years(db) == ["2027", "2026"]


def test_approved_plan_date_is_kept():
    db = db_of(aud())
    v = {"okDate": "2026-01-05", "docs": ["x"], "note": ""}
    move = lambda day: S.save(db, "a1", {**db.by_id("saudits", "a1"), "planDate": day}).record  # noqa: E731
    assert "planDate0" not in move("2027-01-10")                                       # 결재 전에는 계획을 고친 것
    assert S.save_plan(db, "2026", {**v, "okDate": "2026-12-31"})[1]
    db.settings.update(S.save_plan(db, "2026", v)[0][0][2])
    r = move("2027-01-10")
    assert r["planDate0"] == "2026-12-10" and [a["id"] for a in S.year_audits(db_of(r), "2026")] == ["a1"]
    db.put("saudits", r)
    assert move("2027-02-01")["planDate0"] == "2026-12-10" and "planDate0" not in move("2026-12-10")


def test_print_has_blank_approval_and_escapes():
    db = db_of(aud(**DONE, note="<b>x"), aud("a2", planDate="2026-11-05"))
    p, r = P.year_html(db, "2026"), P.year_html(db, "2026", True)
    assert p["fname"] == "2026년_협력사_심사_계획서.html" and p["landscape"] and "&lt;b&gt;x" in p["html"]
    assert all(x in p["html"] for x in ("작성", "검토", "승인")) and p["html"].count('<td class="s"></td>') == 3
    assert "실시율 50%" in r["html"] and "● 12/20" in r["html"] and "지연" in r["html"]
    assert "심사 계획이 없습니다" in P.year_html(db, "2030")["html"]


def test_year_screen_plan_copy_and_new_plan(env, monkeypatch):
    db, w = env["db"], env["w"]
    db.put("saudits", aud())
    p = U.SupAuditPage(db, w)
    p.kpis["done"].on_click()
    t = p.ytable
    assert p.mode == "year" and p.y() == "2026" and not t.isHidden() and p.table.isHidden()
    row = next(i for i in range(0, t.rowCount(), 2) if t.item(i, 0).text() == "가나")
    assert t.item(row, 13).text() == "○ 12/10" and t.item(row + 1, 13).text() == "지연"
    got = []
    monkeypatch.setattr(p, "open", lambda rid, **k: got.append((rid, k)))
    p._year_go(row, 13)
    p._year_go(row, 4)
    p._year_go(row + 1, 4)                                                            # 빈 실적 칸은 아무 일도 없음
    assert got == [("a1", {}), (None, {"sup": "s1", "plan": "2026-03-01"})]
    d = U.AuditDialog(db, w, sup="s1", plan="2027-03-01")
    assert d.sup.currentData() == "s1" and d.d_plan.iso() == "2027-03-01"

    d = U.PlanDialog(db, w, "2026")
    d.day.set_iso("2026-01-05")
    d.docs.add_sources([A.Source.from_bytes("결재본.pdf", b"%PDF-1.4 z")])
    assert d.save()
    rec = S.plan_rec(Db.from_store(Store(db_path(env["data"])), today=T), "2026")
    assert rec["okDate"] == "2026-01-05" and (env["data"] / "files" / rec["docs"][0][:2] / f"{rec['docs'][0]}.json").exists()
    p._fill()
    assert "결재 2026-01-05" in p.plan_msg.text()
    p.set_mode("audit")
    assert p.ytable.isHidden() and p.ybar.isHidden() and not p.table.isHidden()
