"""귀책 조사(FAR) 화면 시험 (offscreen) — 목록 보기 · 요청 · 판정 창 → 저장(Writer) → 파일 · 메모리."""
from __future__ import annotations

import json
import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui.pages import inv as UI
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
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    yield {"data": data, "db": db, "writer": w, "boxes": boxes}
    w.close()
    store.close()


def _rec(data, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll='defects' AND id=?", (rid,)).fetchone()
    c.close()
    return json.loads(r[0])


def test_inv_view_and_request(env):
    db, w = env["db"], env["writer"]
    page = DefectsPage(db, w)
    page.v_inv.click()
    view = page.inv_view
    assert view.model.rowCount() == 1 and view.model.rows[0]["id"] == "d5" and view.model.rows[0]["next"] == "req"
    assert "조사 중 1" in view.chips["open"].text()
    dlg = page.open_inv("d5", "")
    assert dlg.f.stage == "req" and dlg.windowTitle().startswith("FAR 요청")
    dlg.w["farReq"].set_iso("2026-12-11")                       # 요청일 → 회신 기한 (5영업일)
    assert dlg.w["farDue"].iso() == "2026-12-18"
    dlg.w["item_치수 측정"].setChecked(True)
    dlg.cost.setChecked(True)
    dlg.w["sample"].setText("3EA")
    dlg._set("sample", "3EA")
    msg = []
    dlg.notify = msg.append
    assert dlg.save()
    iv = _rec(env["data"], "d5")["inv"]
    assert (iv["farReq"], iv["farDue"], iv["farItems"], iv["costNotice"], iv["sample"]) == ("2026-12-11", "2026-12-18", ["치수 측정"], True, "3EA")
    assert db.by_id("defects", "d5")["inv"]["farReq"] == "2026-12-11"
    assert msg[-1] == "귀책 조사를 저장했습니다"


def test_judge_joint_needs_share(env):
    db, w = env["db"], env["writer"]
    dlg = UI.InvDialog(db, w, "d5", stage="judge")
    c = dlg.w["verdict"]
    c.setCurrentIndex(c.findData("공동"))
    dlg._set("verdict", "공동")
    assert dlg.f.values["verdictDate"] == TODAY and dlg.w["share"].isVisibleTo(dlg)
    assert not dlg.save() and env["boxes"][-1][2] == "공동 귀책은 협력사 부담 비율을 입력하세요"
    dlg.w["share"].setText("40")
    dlg._set("share", "40")
    assert dlg.save()
    d = _rec(env["data"], "d5")
    assert d["resp"] == "공동" and d["inv"]["share"] == 40 and d["inv"]["verdict"] == "공동"


def test_judge_supplier_sets_cause_part(env):
    db, w = env["db"], env["writer"]
    dlg = UI.InvDialog(db, w, "d5", stage="judge")
    dlg.w["cause_part"].setText("QP-10299")
    dlg._set("cause_part", "QP-10299")                           # 원인 품번 → 그 부품의 협력사
    assert dlg.w["cause_sup"].currentData() == "s3"
    c = dlg.w["verdict"]
    c.setCurrentIndex(c.findData("협력사"))
    dlg._set("verdict", "협력사")
    msg = []
    dlg.notify = msg.append
    assert dlg.save()
    d = _rec(env["data"], "d5")
    assert (d["resp"], d["partNo"], d["partName"], d["supplierId"]) == ("협력사", "QP-10299", "SPRING CLIP", "s3")
    assert msg[-1].startswith("귀책 판정: 협력사 → NCR 발행 단계") and "NCR로 요구합니다" in msg[-1]


def test_act_cell_menu_has_far(env):
    from qis.domain import defect_list as L
    c = L.act_cell(env["db"], env["db"].by_id("defects", "d5"))
    assert c.todos[0].label == "FAR 요청" and c.todos[0].action == ("far", "d5")


def test_readonly(qapp, data_dir):
    s = Store(db_path(data_dir))
    db = Db.from_store(s, today=TODAY)
    dlg = UI.InvDialog(db, None, "d5", readonly_reason="시험")
    assert not dlg.save_btn.isVisible() and not dlg.w["farReq"].isEnabled() and not dlg.save()
    s.close()


def test_print_far_saves_then_pdf(env, monkeypatch, tmp_path):
    """'저장 후 FAR 요청서 출력' — 고친 값을 저장하고, 저장한 값으로 PDF."""
    from qis.ui.pages import ncr_print as NP
    out, html = tmp_path / "far.pdf", []
    monkeypatch.setattr(NP, "ask_path", lambda parent, default: str(out) if default.name.startswith("FAR요청_") and default.suffix == ".pdf" else "")
    monkeypatch.setattr(NP, "ask_open", lambda parent, path: False)
    monkeypatch.setattr(NP, "html_to_pdf", lambda h, path, *a, **k: (html.append(h) or out.write_bytes(b"%PDF") and True, ""))
    dlg = UI.InvDialog(env["db"], env["writer"], "d5", stage="req")
    assert dlg.print_btn.text() == "저장 후 FAR 요청서 출력"
    dlg.w["farReq"].set_iso("2026-12-11")
    assert dlg.print_far() == str(out) and out.exists()
    assert _rec(env["data"], "d5")["inv"]["farReq"] == "2026-12-11" and "2026-12-18" in html[0]
    ro = UI.InvDialog(env["db"], None, "d5", stage="req")          # 보기 전용: 저장 없이 출력
    assert ro.print_btn.text() == "FAR 요청서 출력" and ro.print_far() == str(out) and len(html) == 2


def test_logo_note(env):
    """로고가 없으면 FAR 요청 칸에 등록할 곳을 알리고, 있으면 숨김."""
    from def_print_cases import PNG
    assert not UI.InvDialog(env["db"], env["writer"], "d5", stage="req").logo_note.isHidden()
    env["db"].settings["logo"] = PNG
    assert UI.InvDialog(env["db"], env["writer"], "d5", stage="req").logo_note.isHidden()
