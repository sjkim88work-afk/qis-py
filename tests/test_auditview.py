"""심사 현황 (qis/domain/auditview.py · qis/ui/pages/auditview.py) — 기록에서 자동으로 세는 규칙, 요구 사항 고치기 · 더하기, 화면."""
from __future__ import annotations

import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.domain import auditview as AV
from qis.paths import db_path
from qis.ui.main_window import MainWindow
from qis.ui.pages import auditview as UV
from qis.ui.pages.ncr_form import NcrDialog
from qis.ui.pages.supaudit import AuditDialog
from qis.write import Writer
from test_write_golden import base_db

DAY = "2026-12-30"


def _ncr(i, **k):
    return ("ncrs", i, {"id": i, "no": "NCR-" + i, "supplierId": "s1", "reqType": "8D", "issueDate": "2026-11-01", "notifyDate": "2026-11-01",
                        "requestDate": "2026-11-01", "dueDate": "2027-01-10", "defectIds": [], "evals": [], **k})


def _def(i, **k):
    return ("defects", i, {"id": i, "date": "2026-11-01", "source": "수입검사", "supplierId": "s1", "resp": "협력사", "type": "치수", "qty": 5,
                           "partName": "부품", "disposition": "반품", **k})


RECS = [
    ("suppliers", "s1", {"id": "s1", "name": "A사"}), ("suppliers", "s2", {"id": "s2", "name": "B사"}),
    _ncr("late", dueDate="2026-11-08", d3Due="2026-11-03"),                              # 회신 · 봉쇄 지연
    _ncr("wait"),                                                                         # 기한 전
    _ncr("nofile", replyDate="2026-11-05"),                                               # 파일 없음
    _ncr("done", d3Due="2026-11-03", d3Date="2026-11-02", replyDate="2026-11-05", replyDocs=["f1"], validity="적정", approvedDate="2026-11-06",
         verifyDate="2026-12-01", verifyResult="유효"),
    _ncr("vlate", replyDate="2026-11-05", replyDocs=["f1"], validity="적정", approvedDate="2026-11-06", verifyDue="2026-12-01"),
    _ncr("audit", basis="공정 감사", dueDate="2026-11-08"),                              # 2자 심사 지적 — 불량 NCR 에 세지 않음
    _ncr("old", issueDate="2025-03-01", dueDate="2025-03-08"),
    _def("d1"), _def("d2", disposition="", closed=True), _def("d3", resp="사내"), _def("d4", source="고객", type=""),
    ("saudits", "a1", {"id": "a1", "no": "SA-26-001", "supplierId": "s1", "planDate": "2026-10-01", "doneDate": "2026-10-02", "reportDocs": ["r"],
                       "findings": [{"id": "f1", "seq": 1, "text": "x", "level": "경부적합", "reqDate": "2026-10-03", "dueDate": "2026-10-10"},
                                    {"id": "f2", "seq": 2, "text": "y", "level": "경부적합", "okDate": "2026-10-20"}]}),
    ("saudits", "a2", {"id": "a2", "no": "SA-26-002", "supplierId": "s2", "planDate": "2026-12-01", "findings": []}),
    ("saudits", "a3", {"id": "a3", "no": "SA-26-003", "supplierId": "s2", "planDate": "2026-12-31", "findings": []}),
]


def _db(recs=RECS, settings=None):
    rs = [{"coll": c, "id": i, "data": d} for c, i, d in recs]
    if settings:
        rs.append({"coll": "doc", "id": "settings", "data": settings})
    return Db.from_records(rs, today=DAY)


def _st(items):
    return {x.who: x.st for x in items}


def test_ncr_counts():
    db = _db()
    assert _st(AV.cause(db, "2026")) == {"NCR-late": "gap", "NCR-wait": "wait", "NCR-nofile": "gap", "NCR-done": "ok", "NCR-vlate": "ok"}
    assert _st(AV.contain(db, "2026")) == {"NCR-late": "gap", "NCR-done": "ok"}
    assert _st(AV.effect(db, "2026")) == {"NCR-done": "ok", "NCR-vlate": "gap"}
    assert _st(AV.cause(db, "2025")) == {"NCR-old": "gap"}


def test_unnotified_ncr_is_counted():
    db = _db([RECS[0], _ncr("n", notifyDate="", requestDate="", dueDate=""), _ncr("m", notifyDate="", requestDate="", dueDate="", issueDate=DAY)])
    assert _st(AV.cause(db, "2026")) == {"NCR-n": "gap", "NCR-m": "wait"} and AV.contain(db, "2026") == []


def test_defect_and_claim_counts():
    db = _db()
    d = {x.go[1]: x for x in AV.disp(db, "2026")}
    assert {k: x.st for k, x in d.items()} == {"d1": "ok", "d2": "gap", "d4": "wait"} and d["d2"].why == "없음: 처리 방법"      # 사내 귀책은 뺌
    assert [x.go for x in AV.claim(db, "2026")] == [("openLog", "d4")]


def test_concession_and_prevention_counts():
    ev = lambda v: [{"type": "8D 보고서", "sc": {**{f"d{i}": 1 for i in range(1, 9)}, "d7": v}}]      # noqa: E731
    db = _db([RECS[0], _ncr("c1", concession="특채 승인", concDocs=["f"], defectIds=["x1"]), _ncr("c2", concession="특채 승인"),
              _ncr("c3", concession="특채 진행"), _ncr("c4", concession="없음"),
              _def("x1", disposition="특채"), _def("x2", disposition="특채"), _def("x3", disposition="특채", closed=True),
              _ncr("p1", approvedDate="2026-11-06", evals=ev(1)), _ncr("p2", approvedDate="2026-11-06", evals=ev(0.5)), _ncr("p3", evals=ev(1)),
              _ncr("p4", approvedDate="2026-11-06", evals=[{"type": "간이 대책서", "sc": {f"s{i}": 1 for i in range(1, 5)}}])])
    assert [(x.go[1], x.st) for x in AV.conc(db, "2026")] == [("c1", "ok"), ("c2", "gap"), ("c3", "wait"), ("x2", "wait"), ("x3", "gap")]
    assert _st(AV.prevent(db, "2026")) == {"NCR-p1": "ok", "NCR-p2": "gap"}           # 간이 대책서에는 D7 이 없어 세지 않음


def test_second_party_audit_counts():
    db = _db()
    assert _st(AV.plan(db, "2026")) == {"SA-26-001": "ok", "SA-26-002": "gap", "SA-26-003": "wait"}
    assert _st(AV.report(db, "2026")) == {"SA-26-001": "ok"}
    f = AV.finding(db, "2026")
    assert _st(f) == {"SA-26-001-1": "gap", "SA-26-001-2": "ok"} and f[0].go == ("saOpen", "a1", "f1")


def test_grade_needs_receipts():
    g = {x.who: x.st for x in AV.grade(_db(), "2026")}
    assert g == {"A사": "gap"}                      # 입고수량이 없어 등급이 없음. 거래가 없는 B사는 세지 않음
    assert AV.ppm(_db(), "2026") == []


def test_reqs_state_and_kpis():
    db = _db()
    rs = {r.key: r for r in AV.reqs(db, "2026")}
    assert rs["cause"].state == "gap" and rs["cause"].badge == ("보완 필요 2건", "bad")
    assert rs["report"].state == "ok" and rs["ppm"].state == "none" and rs["deliv"].badge == ("확인 전", "mut")
    k = AV.kpis(list(rs.values()))
    assert sum(k[v]["v"] for v in AV.VIEWS) == len(rs) == len(AV.AUTO)
    assert [r.group for r in AV.reqs(db, "2026")] == sorted((r.group for r in rs.values()), key=[g for g, _ in AV.GROUPS].index)
    empty = AV.reqs(_db([]), "2026")
    assert {r.state for r in empty} == {"none"} and all(r.src for r in empty)
    assert AV.years(db) == ["2026", "2025"]


def test_save_override_custom_delete():
    db = _db()
    before = {k: v for k, v in db.settings.items()}
    ch, err, key = AV.save(db, "cause", {"title": "원인 분석과 시정조치", "src": "고객사 3.1", "note": "메모"}, "2026")
    assert not err and key == "cause" and ch[0][:2] == ("doc", "settings")
    st = ch[0][2]
    assert st[AV.KEY]["cause"] == {"src": "고객사 3.1", "note": "메모", "hide": False}        # 고치지 않은 제목은 두지 않음
    assert {k: v for k, v in st.items() if k != AV.KEY} == {k: v for k, v in before.items() if k != AV.KEY}
    db = _db(settings=st)
    assert next(r for r in AV.reqs(db, "2026") if r.key == "cause").src == "고객사 3.1"
    assert AV.save(db, None, {"title": "  "}, "2026")[1]
    ch, _, key = AV.save(db, None, {"title": "변경점 승인", "src": "", "note": "", "status": "ok"}, "2026", new_id="1")
    db = _db(settings=ch[0][2])
    r = next(r for r in AV.reqs(db, "2026") if r.key == key)
    assert key == "c_1" and r.group == "etc" and r.state == "ok"
    assert next(r for r in AV.reqs(db, "2025") if r.key == key).state == "none"                # 확인한 상태는 해마다
    assert key not in {r.key for r in AV.reqs(_db(settings=AV.delete(db, key)[0][2]), "2026")}
    ch, _, _ = AV.save(db, "deliv", {"title": "납기", "hide": True}, "2026")
    db = _db(settings=ch[0][2])
    assert "deliv" not in {r.key for r in AV.reqs(db, "2026")} and "deliv" in {r.key for r in AV.reqs(db, "2026", hidden=True)}


@pytest.mark.parametrize("bad", ["x", [], {"cause": 3, "c_1": {"title": None, "status": "ok"}, "deliv": {"status": {"2026": "?"}}}])
def test_broken_setting_does_not_stop(bad):
    rs = AV.reqs(_db(settings={AV.KEY: bad}), "2026")
    assert len(rs) >= len(AV.AUTO) and next(r for r in rs if r.key == "deliv").state == "none"


# ---- 화면 ----
@pytest.fixture
def env(tmp_path, qapp, monkeypatch):
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))
    for t in ("records", "record_versions", "defects", "ncrs", "ncr_defects", "parts", "receipts", "suppliers", "files"):
        c.execute(f"DELETE FROM {t}")
    c.commit()
    c.close()
    w = Writer(data, rules_mode="off", today=DAY, backup=False)
    r = w.sync([{"coll": k, "id": i, "data": d} for k, i, d in RECS])
    assert all(x.get("ok") for x in r["results"]), r
    store = Store(db_path(data))
    yield {"db": Db.from_store(store, today=DAY, lock=True), "w": w, "store": store}
    w.close()
    store.close()


def _row(p, key):
    return next(i for i in range(p.table.rowCount()) if p.table.item(i, 0).data(UV.KEY_ROLE) == key)


def test_page_draws_filters_and_opens(env):
    navs = []
    p = UV.AuditViewPage(env["db"], env["w"], nav=lambda k, f=None: navs.append(k))
    heads = [p.table.item(i, 0).text() for i in range(p.table.rowCount()) if not p.table.item(i, 0).data(UV.KEY_ROLE)]
    assert p.tab == "sa" and heads == [] and {r.group for r in p.rs} == {"sa"}       # 처음은 2자 심사만 — 불량 NCR 과 섞지 않음
    f = p.open("finding").items[0].go
    p.b_tab["ncr"].click()
    heads = [p.table.item(i, 0).text() for i in range(p.table.rowCount()) if not p.table.item(i, 0).data(UV.KEY_ROLE)]
    assert heads == ["불량 NCR", "협력사 평가"] and {r.group for r in p.rs} == {"ncr", "sup"}
    i = _row(p, "cause")
    assert p.table.item(i, 0).text() == "보완 필요 2건" and p.table.item(i, 4).text() == "2 / 5" and "NCR-" in p.table.item(i, 5).text()
    p.set_view("ok")
    assert {p.table.item(i, 0).data(UV.KEY_ROLE) for i in range(p.table.rowCount())} - {None} == {r.key for r in p.rs if r.state == "ok"}
    p.set_view("")
    dlg = p.open("cause")
    assert dlg.items[0].st == "gap" and dlg.items[-1].st == "ok" and dlg.table.rowCount() == 5
    assert isinstance(p.run(dlg.items[0].go), NcrDialog)
    a = p.run(f)
    assert isinstance(a, AuditDialog) and a.rid == "a1"
    assert p.run(("saOpen", "없음")) is None
    g = p.open("grade")
    g._go(0)
    assert navs == ["sup"]


def test_page_add_edit_delete(env, monkeypatch):
    p = UV.AuditViewPage(env["db"], env["w"])
    p.set_tab("etc")
    assert p.rs == [] and not p.empty.isHidden()
    d = UV.ReqDialog(p, None)
    assert not d.save()                                        # 제목 없음
    d.title.setText("변경점 승인")
    d.status.setCurrentIndex(d.status.findData("gap"))
    assert d.save()
    p.set_tab("etc")
    assert p.empty.isHidden()
    key = p.rs[-1].key
    assert p.table.item(_row(p, key), 0).text() == "보완 필요"
    assert Db.from_store(env["store"], today=DAY).settings[AV.KEY][key]["title"] == "변경점 승인"      # 파일에 저장됨
    monkeypatch.setattr(UV, "_confirm", lambda *a, **k: True)
    assert UV.ReqDialog(p, key).remove()
    p.refresh()
    assert key not in {r.key for r in p.rs}
    p.set_tab("sa")
    d = UV.ReqDialog(p, "report")
    assert not d.manual
    d.hide_.setChecked(True)
    assert d.save()
    p.refresh()
    assert "report" not in {r.key for r in p.rs}
    p.hidden.setChecked(True)
    assert "report" in {r.key for r in p.rs}


def test_readonly_and_menu(env):
    p = UV.AuditViewPage(env["db"], None, "보기 전용")
    assert not p.b_new.isVisibleTo(p) and p.edit("cause") is None and p.open("crit") is None
    w = MainWindow(env["store"], env["w"])
    w.go("aview")
    assert w.current == "aview" and isinstance(w.stack.currentWidget(), UV.AuditViewPage)
    w.close()
