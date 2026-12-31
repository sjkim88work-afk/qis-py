"""협력사 인증 현황 (qis/domain/cert.py · qis/ui/pages/cert.py) — 상태 판정, 저장, 심사 현황 집계, 화면."""
from __future__ import annotations

import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis import attach as A
from qis.db import Store
from qis.domain import Db
from qis.domain import auditview as AV
from qis.domain import cert as C
from qis.paths import db_path
from qis.ui.pages.master import MasterPage
from qis.ui.pages.cert import CertDialog
from qis.write import Writer
from test_write_golden import base_db

DAY = "2026-12-30"


def _c(kind, exp, **k):
    return {"id": kind + exp, "kind": kind, "no": "N", "org": "", "exp": exp, "note": "", **k}


RECS = [
    ("suppliers", "ok", {"id": "ok", "name": "가유효", "certs": [_c("IATF 16949", "2028-01-01")], "certDocs": ["f1"]}),
    ("suppliers", "soon", {"id": "soon", "name": "나곧", "certs": [_c("ISO 9001", "2027-02-01")], "certDocs": ["f2"]}),
    ("suppliers", "late", {"id": "late", "name": "다지남", "certs": [_c("ISO 9001", "2026-12-01")]}),
    ("suppliers", "renew", {"id": "renew", "name": "라갱신", "certs": [_c("ISO 9001", "2026-01-01"), _c("ISO 9001", "2029-01-01")], "certDocs": ["f3"]}),
    ("suppliers", "env", {"id": "env", "name": "마환경", "certs": [_c("ISO 14001", "2029-01-01")]}),
    ("suppliers", "nodate", {"id": "nodate", "name": "바날짜", "certs": [_c("ISO 9001", "")]}),
    ("suppliers", "na", {"id": "na", "name": "사제외", "certNA": "고객 지정"}),
    ("suppliers", "none", {"id": "none", "name": "아없음"}),
    ("defects", "d1", {"id": "d1", "date": "2026-11-01", "source": "수입검사", "supplierId": "none", "resp": "협력사", "type": "치수", "qty": 5,
                       "partName": "부품", "disposition": "반품"}),
]


def _db(recs=RECS):
    return Db.from_records([{"coll": c, "id": i, "data": d} for c, i, d in recs], today=DAY)


def test_state_per_supplier():
    db = _db()
    st = {sp["id"]: C.state(db, sp) for sp in db.c["suppliers"]}
    assert {k: v.key for k, v in st.items()} == {"ok": "ok", "soon": "soon", "late": "late", "renew": "ok", "env": "none", "nodate": "nodate",
                                                 "na": "na", "none": "none"}
    assert st["soon"].t == "만료 D-33" and st["late"].t == "만료 지남 29일" and st["renew"].exp == "2029-01-01"
    assert [v.gap for v in st.values()] == [False, False, True, False, True, True, False, True]


def test_no_copy_is_a_gap():
    """인증이 유효해도 인증서 사본이 없으면 보완 필요 (2026-12-31 사용자 요청). 만료 · 만료일 없음 · 기록 없음 · 대상 아님은 그대로."""
    recs = [(c, i, {k: v for k, v in d.items() if k != "certDocs"}) for c, i, d in RECS]
    db = _db(recs)
    st = {sp["id"]: C.state(db, sp) for sp in db.c["suppliers"]}
    assert {k: v.key for k, v in st.items()} == {"ok": "nodoc", "soon": "nodoc", "late": "late", "renew": "nodoc", "env": "none", "nodate": "nodate",
                                                 "na": "na", "none": "none"}
    assert st["ok"].gap and st["ok"].t == "사본 없음" and st["soon"].exp == "2027-02-01" and st["soon"].days == 33
    assert [sp["id"] for sp, _ in C.rows(db, view="gap")] == ["late", "nodate", "env", "none", "soon", "ok", "renew"]
    assert C.kpis(db) == {"all": 8, "gap": 7, "soon": 0, "ok": 0, "na": 1}
    q = {x.who: (x.st, x.why) for x in AV.qms(db, "2026")}
    assert q["가유효"] == ("gap", "IATF 16949 · 사본 없음 · 만료일 2028-01-01")
    b = C.save(db, "ok", C.open_rows(db.by_id("suppliers", "ok")), files=["f9"])         # 사본을 붙이면 유효
    assert C.state(db, b.record).key == "ok"


def test_rows_gap_first_and_filters():
    db = _db()
    assert [sp["id"] for sp, _ in C.rows(db)] == ["late", "nodate", "env", "none", "soon", "ok", "renew", "na"]
    assert [sp["id"] for sp, _ in C.rows(db, view="gap")] == ["late", "nodate", "env", "none"]
    assert [sp["id"] for sp, _ in C.rows(db, q="14001")] == ["env"]
    assert C.kpis(db) == {"all": 8, "gap": 4, "soon": 1, "ok": 2, "na": 1}


def test_save_drops_blank_rows_and_checks():
    db = _db()
    b = C.save(db, "none", [{"id": None, "kind": "ISO 9001", "no": " Q-1 ", "org": "DNV", "exp": "2028-05-31", "note": ""}, {"id": None, **C.blank()}],
               ids=lambda: "new")
    assert not b.error and b.record["certs"] == [{"id": "new", "kind": "ISO 9001", "no": "Q-1", "org": "DNV", "exp": "2028-05-31", "note": ""}]
    assert [(c, i) for c, i, _d in b.changes] == [("suppliers", "none")] and b.record["certNA"] == ""
    assert C.save(db, "none", [{"kind": "", "no": "1"}]).error and C.save(db, "none", [{"kind": "ISO 9001", "exp": "2028-13-01"}]).error
    assert C.save(db, "gone", []).error
    assert db.by_id("suppliers", "none").get("certs") is None            # 저장 전에는 메모리를 바꾸지 않음


def test_audit_view_counts_qms():
    db = _db()
    q = {x.who: x.st for x in AV.qms(db, "2026")}
    assert q == {"가유효": "ok", "나곧": "wait", "다지남": "gap", "라갱신": "ok", "마환경": "gap", "바날짜": "gap", "사제외": "ok", "아없음": "gap"}
    r = next(x for x in AV.reqs(db, "2026") if x.key == "qms")
    assert r.manual is None and r.badge == ("보완 필요 4건", "bad") and r.items[0].go[0] == "supCert"
    only = _db([r for r in RECS if r[1] in ("none",)])                   # 거래도 인증 기록도 없는 협력사는 세지 않음
    assert AV.qms(only, "2026") == []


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
    db = Db.from_store(store, today=DAY, lock=True)
    db.data_dir = data
    yield {"db": db, "w": w}
    w.close()
    store.close()


def test_panel_and_dialog_save(env):
    db, w = env["db"], env["w"]
    p = MasterPage(db, w)
    p.show_view("cert")
    pn = p.cert_panel
    assert p.view() == "cert" and pn.table.rowCount() == 8 and pn.table.item(0, 0).text() == "다지남" and pn.table.item(0, 1).text() == "만료 지남 29일"
    pn.status.setCurrentIndex(pn.status.findData("gap"))
    assert pn.table.rowCount() == 4
    dlg = CertDialog(db, w, "none", parent=pn, notify=p.note)
    assert dlg.table.rowCount() == 0 and "인증 기록 없음" in dlg.state.text()
    i = dlg.add()
    dlg.table.cellWidget(i, 1).setText("Q-77")
    dlg._set(i, "no", "Q-77")
    dlg.table.cellWidget(i, 3).set_iso("2028-06-30")
    assert dlg.rs[i]["exp"] == "2028-06-30" and "사본 없음" in dlg.state.text()        # 사본을 붙이기 전
    dlg.docs.add_sources([A.Source.from_bytes("ISO9001.pdf", b"%PDF-1.4 a")])
    assert "유효" in dlg.state.text()
    assert dlg.save() and dlg.result() == QDialog.Accepted
    assert db.by_id("suppliers", "none")["certs"][0]["no"] == "Q-77" and db.stored["suppliers"]["none"]["certs"][0]["exp"] == "2028-06-30"
    p.refresh()
    assert pn.table.rowCount() == 3                                       # 보완 필요에서 빠짐


def test_dialog_na_needs_reason(env):
    db, w = env["db"], env["w"]
    dlg = CertDialog(db, w, "late", notify=lambda m: None)
    dlg.na.setChecked(True)
    assert not dlg.save()
    dlg.na_why.setText("유통 업체")
    assert dlg.save() and C.state(db, db.by_id("suppliers", "late")).key == "na"
    assert len(db.by_id("suppliers", "late")["certs"]) == 1          # 적어 둔 인증은 그대로


def test_cert_copy_attach_and_remove(env):
    """인증서 사본: 붙이고 저장하면 협력사 기록에 남고, 목록 · 심사 현황에 보임. 빼고 저장하면 사라짐."""
    db, w = env["db"], env["w"]
    dlg = CertDialog(db, w, "env", notify=lambda m: None)
    assert dlg.docs.ids() == [] and C.docs_txt(db.by_id("suppliers", "env")) == "사본 없음"
    dlg = CertDialog(db, w, "ok", notify=lambda m: None)
    dlg.docs.removed.extend(x["id"] for x in dlg.docs.items)        # 시험 자료의 사본 (파일 없음) 은 빼고 시작
    dlg.docs.items.clear()
    dlg.docs.add_sources([A.Source.from_bytes("IATF_인증서.pdf", b"%PDF-1.4 c")])
    assert dlg.save()
    sp = db.by_id("suppliers", "ok")
    assert len(C.docs(sp)) == 1 and db.stored["suppliers"]["ok"]["certDocs"] == C.docs(sp) and sp["certs"][0]["exp"] == "2028-01-01"
    assert "사본 1개" in next(x.why for x in AV.qms(db, "2026") if x.who == "가유효")
    p = MasterPage(db, w)
    r = next(i for i in range(p.cert_panel.table.rowCount()) if p.cert_panel.table.item(i, 0).text() == "가유효")
    assert p.cert_panel.table.item(r, 5).text() == "1"
    dlg = CertDialog(db, w, "ok", notify=lambda m: None)
    assert len(dlg.docs.items) == 1
    dlg.docs.removed.append(dlg.docs.items.pop(0)["id"])
    assert dlg.save() and C.docs(db.by_id("suppliers", "ok")) == []
