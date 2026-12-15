"""불량 등록 · 수정 창 화면 시험 (offscreen) — 창의 칸 → 저장(Writer) → 메모리 · 파일 · 목록.

저장할 수 있는 DB 는 v6.1 이 만든 기준 DB(golden/write_base.sql)의 사본.
"""
from __future__ import annotations

import json
import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui.pages import defect_form as UF
from qis.ui.pages.defects import DefectsPage
from qis.write import Writer
from test_write_golden import base_db

TODAY = "2026-12-15"


@pytest.fixture()
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    w = Writer(data, today=TODAY)
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())   # 창을 띄우지 않음 (시험에서 직접 누름)
    yield {"data": data, "store": store, "db": db, "writer": w, "boxes": boxes}
    w.close()
    store.close()


def _rec(data, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data, deleted, rev FROM records WHERE coll='defects' AND id=?", (rid,)).fetchone()
    c.close()
    return (json.loads(r[0]), r[1], r[2]) if r else None


def test_new_defect_saved(env):
    db, w = env["db"], env["writer"]
    page = DefectsPage(db, w)
    n0 = page.proxy.rowCount()
    f = UF.DefectForm(db, w, None, page, notify=page.status_msg.setText)
    f.w["date"].set_iso("2026-12-01")
    f._set("date", "2026-12-01")
    f._set("source", "공정")
    f.w["partNo"].setText("QP-10299")
    f._set("partNo", "QP-10299")                       # 자동 채움: 품명 · 차종 · 협력사
    assert f.w["partName"].text() == "SPRING CLIP" and f.w["supplierId"].currentData() == "s3"
    f.w["qty"].setText("5")
    f._set("qty", "5")
    f.w["desc"].setPlainText("치수 OUT")
    assert f.form.values["resp"] == "미정"            # 공정 → 귀책 미정 (직접 고치기 전)
    assert f.save()
    rid = f.saved_id
    d, deleted, rev = _rec(env["data"], rid)
    assert deleted == 0 and rev == 1 and d["partName"] == "SPRING CLIP" and d["qty"] == 5 and d["desc"] == "치수 OUT"
    assert d["sev"] == {"special": False} and d["ncrId"] == "" and d["photos"] == [] and d["contain"] == []
    assert db.by_id("defects", rid)["qty"] == 5
    page.refresh()
    assert page.proxy.rowCount() == n0 + 1
    assert "심각도" in page.status_msg.text()


def test_edit_keeps_unknown_keys_and_severity(env):
    db, w = env["db"], env["writer"]
    f = UF.DefectForm(db, w, "d4")
    f.w["qty"].setText("20")
    f._set("qty", "20")
    f.w["sev_scope_3"].click()                          # 범위 직접 3
    f.override.setCurrentIndex(f.override.findData("A"))
    f._sev("override", "A")
    assert not f.save() and env["boxes"][-1][2] == "심각도를 수동 조정한 사유를 입력하세요"
    f.reason.setText("고객 요청")
    f._sev("reason", "고객 요청")
    assert f.save()
    d, _, rev = _rec(env["data"], "d4")
    assert rev == 2 and d["qty"] == 20 and d["sev"] == {"special": False, "scope": 3, "override": "A", "reason": "고객 요청"}
    assert d["claim"]["reqAmt"] == 610000 and d["costs"][0]["amt"] == 610000 and d["ncrId"] == "n2"   # 창에 없는 칸은 그대로


def test_unchanged_save_keeps_order(env):
    db, w = env["db"], env["writer"]
    assert UF.DefectForm(db, w, "d2").save()            # 첫 저장: v6 과 같이 sev · contain 같은 칸이 붙어 바뀜
    _, _, rev = _rec(env["data"], "d2")
    order = [d["id"] for d in db.defects]
    assert UF.DefectForm(db, w, "d2").save()            # 다시 저장: 바뀐 것 없음
    assert [d["id"] for d in db.defects] == order       # 저장하지 않고 메모리 순서도 그대로
    assert _rec(env["data"], "d2")[2] == rev


def test_saved_order_matches_reopen(env):
    db, w = env["db"], env["writer"]
    f = UF.DefectForm(db, w, "d1")
    f.w["qty"].setText("11")
    f._set("qty", "11")
    assert f.save()
    s2 = Store(db_path(env["data"]))
    again = Db.from_store(s2, today=TODAY)
    s2.close()
    assert [d["id"] for d in db.defects] == [d["id"] for d in again.defects]


def test_check_messages_block_save(env):
    db, w = env["db"], env["writer"]
    f = UF.DefectForm(db, w, None)
    f._set("date", "2026-12-20")
    assert not f.save()
    assert env["boxes"][-1] == ("warning", "저장 전 확인", "발생일이 오늘보다 뒤입니다 — 날짜를 확인하세요")


class _FakeWriter:
    def __init__(self, ok=True, warnings=()):
        self.ok, self.warnings = ok, list(warnings)

    def sync(self, changes):
        return {"results": [{"ok": self.ok, "message": "규칙에 맞지 않습니다"} for _ in changes], "warnings": self.warnings}


def test_rejected_save_changes_nothing(env):
    db = env["db"]
    before = json.dumps(db.by_id("defects", "d1"), ensure_ascii=False, sort_keys=True)
    f = UF.DefectForm(db, _FakeWriter(ok=False), "d1")
    f._set("qty", "9")
    assert not f.save()
    assert env["boxes"][-1][0] == "critical" and "규칙에 맞지 않습니다" in env["boxes"][-1][2]
    assert json.dumps(db.by_id("defects", "d1"), ensure_ascii=False, sort_keys=True) == before


def test_rule_warnings_shown(env):
    db = env["db"]
    seen = []
    f = UF.DefectForm(db, _FakeWriter(ok=True, warnings=["불량 d1: 확인하세요 — 저장은 했습니다. 확인하세요"]), "d1", notify=seen.append)
    f._set("qty", "9")
    assert f.save()
    assert env["boxes"][-1][0] == "information" and "저장은 했습니다" in env["boxes"][-1][2]
    assert "저장은 했습니다" in seen[-1]


def test_delete_with_confirm(env):
    db, w = env["db"], env["writer"]
    f = UF.DefectForm(db, w, "d3")
    orig = UF.DeleteDialog.exec
    UF.DeleteDialog.exec = lambda self: (self.chk.setChecked(True), QDialog.Accepted)[1]
    try:
        assert f.delete()
    finally:
        UF.DeleteDialog.exec = orig
    _, deleted, _ = _rec(env["data"], "d3")
    assert deleted == 1 and db.by_id("defects", "d3") is None
    assert db.by_id("ncrs", "n1")["defectIds"] == []     # NCR 은 남기고 연결만 해제 (기본)


def test_delete_cancelled(env):
    db, w = env["db"], env["writer"]
    f = UF.DefectForm(db, w, "d1")
    orig = UF.DeleteDialog.exec
    UF.DeleteDialog.exec = lambda self: QDialog.Rejected
    try:
        assert not f.delete()
    finally:
        UF.DeleteDialog.exec = orig
    assert _rec(env["data"], "d1")[1] == 0


def test_readonly_without_writer(qapp, data_dir):
    s = Store(db_path(data_dir))
    db = Db.from_store(s, today=TODAY)
    page = DefectsPage(db, None, "v6 관계형 표가 없는 DB 입니다")
    assert not page.add_btn.isEnabled()
    f = UF.DefectForm(db, None, "d1", readonly_reason="v6 관계형 표가 없는 DB 입니다")
    assert not f.save_btn.isVisible() and not f.w["qty"].isEnabled() and not f.save()
    s.close()
