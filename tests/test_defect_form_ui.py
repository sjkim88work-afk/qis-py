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
from qis.domain import defect_form as F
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
    f._set("type", "치수")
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
    for k, v in (("partNo", "QP-10299"), ("type", "치수"), ("qty", "5"), ("date", "2026-12-20")):
        f._set(k, v)
    assert not f.save()
    assert env["boxes"][-1] == ("warning", "저장 전 확인", "발생일이 오늘보다 뒤입니다 — 날짜를 확인하세요")


def test_empty_defect_is_blocked(env):
    """필수 칸 (부품 · 유형 · 수량) 이 비면 저장하지 않고 빠진 칸을 한 번에 알림."""
    db, w = env["db"], env["writer"]
    n0 = len(db.defects)
    f = UF.DefectForm(db, w, None)
    assert f.form.values["type"] == "" and f.w["type"].currentText() == "— 고르세요 —"      # 미리 골라 두지 않음
    assert not f.save()
    msg = env["boxes"][-1][2]
    assert msg.count("·  ") == 0 and [x in msg for x in ("부품 —", "불량유형", "불량수량", "발생일")] == [True, True, True, False]
    f._set("type", "치수")
    f._set("qty", "0")                                    # 0개도 빈 것과 같음
    f._set("partName", "SPRING")
    assert not f.save() and env["boxes"][-1][2].endswith("· 불량수량 (1 이상)")
    assert len(db.defects) == n0


def test_part_under_investigation_can_be_saved(env):
    """부품을 모르면 '부품 조사 중' 으로 저장. 나중에 부품을 넣으면 표시가 빠짐."""
    from qis.ui.pages.defects import part_html
    db, w = env["db"], env["writer"]
    f = UF.DefectForm(db, w, None)
    f._set("type", "치수")
    f._set("qty", "2")
    f._set("resp", "고객")
    assert not f.save()
    f.w["partTbd"].click()
    assert f.save()
    d, _, _ = _rec(env["data"], f.saved_id)
    assert d["partTbd"] is True and "원인 부품 조사 중" in part_html(db, d)
    g = UF.DefectForm(db, w, f.saved_id)
    assert g.w["partTbd"].isChecked()
    g._set("partNo", "QP-10299")
    assert g.save()
    assert "partTbd" not in _rec(env["data"], f.saved_id)[0]


def test_old_empty_record_can_still_be_edited(env):
    """예전에 부품 · 수량 없이 저장된 기록은 다른 칸을 고칠 수 있음. 있던 값을 새로 비우면 막음."""
    db, w = env["db"], env["writer"]
    old = {"id": "old1", "date": "2026-12-01", "source": "공정", "type": "치수", "qty": 0, "resp": "사내"}
    assert w.save("defects", "old1", old)["ok"]
    db.put("defects", old)
    f = UF.DefectForm(db, w, "old1")
    f.w["desc"].setPlainText("고침")
    assert f.save()
    g = UF.DefectForm(db, w, "d1")
    g._set("qty", "")
    assert not g.save() and env["boxes"][-1][2].endswith("· 불량수량 (1 이상)")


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


class _SideReject:
    """고친 기록만 저장하고, 함께 보낸 다른 기록은 거부하는 저장기."""

    def __init__(self, real, main):
        self.real, self.main, self.sent = real, main, []

    def sync(self, changes):
        self.sent = [(c["coll"], c["id"]) for c in changes]
        out = []
        for c in changes:
            if (c["coll"], c["id"]) == self.main:
                out += self.real.sync([c])["results"]
            else:
                out.append({"ok": False, "message": "규칙에 맞지 않습니다"})
        return {"results": out, "warnings": []}


def test_side_rejection_does_not_fail_the_edit(env):
    """고친 기록이 저장됐으면 성공. 함께 보낸 다른 기록의 거부는 알림으로만 (그 기록은 다음 저장 때 다시 보냄)."""
    db = env["db"]
    w = _SideReject(env["writer"], ("defects", "d1"))
    f = UF.DefectForm(db, w, "d1")
    f._set("qty", "11")
    assert f.save()
    assert len(w.sent) > 1                                # 읽을 때 고쳐진 다른 기록도 함께 보냄
    assert _rec(env["data"], "d1")[0]["qty"] == 11
    kind, title, text = env["boxes"][-1]
    assert (kind, title) == ("information", "저장 알림") and "함께 맞추려던 다른 기록은 저장하지 못했습니다" in text
    left = [(c, i) for c, i, _ in F.changed(db)]
    assert left and ("defects", "d1") not in left         # 거부된 기록은 그대로 남아 다음 저장 때 다시 감


def test_nothing_left_to_save_after_success(env):
    db, w = env["db"], env["writer"]
    assert F.changed(db)                                   # 읽을 때 고쳐진 기록이 있음 (등급 고정 등)
    f = UF.DefectForm(db, w, "d1")
    f._set("qty", "11")
    assert f.save()
    assert F.changed(db) == []                             # 저장 뒤에는 저장된 내용과 메모리가 같음
    f = UF.DefectForm(db, w, "d2")
    f._set("qty", "3")
    assert f.save()
    c = sqlite3.connect(str(env["data"] / "qis.db"))
    n = c.execute("SELECT COUNT(*) FROM audit WHERE rec_id IN ('d3','d4') AND action='update'").fetchone()[0]
    c.close()
    assert n == 2                                          # d3 · d4 는 첫 저장 때 한 번씩만 저장됨 (다시 보내지 않음)


def test_readonly_open_does_not_lock_grades(qapp, data_dir):
    """보기 전용으로 열면 v6 읽기 전용처럼 등급 고정(lockSev)을 하지 않음. 저장할 수 있으면 v6 처럼 열 때 고정."""
    s = Store(db_path(data_dir))
    ro = Db.from_store(s, today=TODAY, lock=False)
    rw = Db.from_store(s, today=TODAY)
    s.close()
    assert "sevLock" not in ro.by_id("defects", "d3") and "sevLock" in rw.by_id("defects", "d3")


def test_empty_only_difference_is_not_sent_or_reordered(env):
    """빈 값끼리의 차이(없음 ↔ '')는 저장도 하지 않으므로 보내지 않음. 직접 보내도 순서는 그대로이고 저장된 내용만 맞춤."""
    db, w = env["db"], env["writer"]
    f = UF.DefectForm(db, w, "d1")
    f._set("qty", "11")
    assert f.save() and F.changed(db) == []
    d = db.by_id("defects", "d2")
    d["memoX"] = ""                                        # 빈 값만 다름
    assert F.changed(db) == []
    order = [x["id"] for x in db.defects]
    ok, err, notes = UF.save_changes(db, w, [("defects", "d2", dict(d))], main=("defects", "d2"))
    assert ok and not notes and [x["id"] for x in db.defects] == order
    assert db.stored["defects"]["d2"].get("memoX") == ""


def test_tabs_and_photo_place(env):
    """탭 3개: 등록 (사진은 내용 바로 아래) · 봉쇄 · 처리 · 귀책 · 심각도. 빠진 칸이 있으면 그 칸의 탭을 엶."""
    f = UF.DefectForm(env["db"], env["writer"])
    assert [f.tabs.tabText(i) for i in range(f.tabs.count())] == ["등록", "봉쇄 · 처리 · 귀책", "심각도"]
    t0, t1, t2 = (f.tabs.widget(i) for i in range(3))
    assert t0.isAncestorOf(f.photos) and t0.isAncestorOf(f.w["desc"]) and t0.isAncestorOf(f.w["type"])
    lay = t0.widget().layout()
    boxes = [lay.itemAt(i).widget() for i in range(lay.count()) if lay.itemAt(i).widget() is not None]
    at = lambda w: next(i for i, b in enumerate(boxes) if b.isAncestorOf(w))   # noqa: E731
    assert at(f.photos) == at(f.w["desc"]) + 1                           # 사진 묶음은 내용 묶음 바로 다음
    assert t1.isAncestorOf(f.contain) and t1.isAncestorOf(f.w["resp"]) and t1.isAncestorOf(f.w["disposition"])
    assert t2.isAncestorOf(f.sev_box)
    f.tabs.setCurrentIndex(2)
    f.show_widget(f.w["type"])
    assert f.tabs.currentIndex() == 0
