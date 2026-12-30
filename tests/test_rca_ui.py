"""RCA 화면 시험 (offscreen) — 목록 · 조치가 qis/domain/rca_list.py 의 결과를 그대로 그리는지 (골든 묶음),
단추 · 거르기 · 줄을 누르면 v6 처럼 바뀌는지, '2일 뒤 다시 보기' 가 실제 qis.db 에 저장되는지, CSV 가 v6 과 같은 글로 파일에 쓰이는지.
글 · 순서가 v6.1 과 같은지는 tests/test_rca_list_golden.py.
"""
from __future__ import annotations

import json
import os
import sqlite3
import stat

import pytest
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QComboBox, QLineEdit, QPushButton
from test_dash_ui import boxes  # noqa: F401  (시험 준비를 같이 씀)
from test_rca_list_golden import GOLD, SETS, W, cells
from test_write_golden import base_db

from qis.db import Store
from qis.domain.terms import ball_text
from qis.domain import Db
from qis.domain import rca_list as RL
from qis.paths import db_path
from qis.ui.main_window import MainWindow
from qis.ui.pages import rca as UR
from qis.write import Writer

TODAY = GOLD["today"]


def _gold(name):
    s = SETS[name]
    return Db.from_records(s["records"], today=TODAY, now=GOLD["now"]), s["out"]


def _filt(g):
    return RL.RcaFilter(**{**RL.RcaFilter().__dict__, **g["f"]})


def _texts(t, i):
    """칸 글 — 칸에 단추가 있으면 그 글도 (v6 textContent 처럼)."""
    out = []
    for c in range(t.columnCount()):
        cw = t.cellWidget(i, c)
        b = cw.findChild(QPushButton) if cw else None
        out.append(W(t.item(i, c).text() + (" " + b.text() if b else "")))
    return out


def _act_vals(t, i):
    """조치 표 한 줄의 입력 칸 값 (v6 input.value · select.value) — RCA 번호는 글자."""
    from qis.ui.pages.defect_form import DateField
    out = []
    for c in range(t.columnCount() - 1):
        w = t.cellWidget(i, c)
        if isinstance(w, DateField):
            out.append(w.iso())
        elif isinstance(w, QComboBox):
            out.append(w.currentData())
        elif isinstance(w, QLineEdit):
            out.append(w.text())
        else:
            d = QTextDocument()
            d.setHtml(w.text())
            out.append(W(d.toPlainText()))
    return out


@pytest.fixture
def env(tmp_path, boxes):  # noqa: F811
    """골든 '손' 묶음의 기록만 든 v6.1 (스키마 4) qis.db — 실제 파일에 저장."""
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))
    for t in ("records", "record_versions", "defects", "ncrs", "ncr_defects", "parts", "receipts", "suppliers", "files"):
        c.execute(f"DELETE FROM {t}")
    c.commit()
    c.close()
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in SETS["손"]["records"]])
    assert all(x.get("ok") for x in r["results"])
    w0.close()
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    yield {"data": data, "db": db, "writer": w, "boxes": boxes, "store": store}
    w.close()
    store.close()


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid)).fetchone()
    c.close()
    return json.loads(r[0]) if r else None


@pytest.mark.parametrize("name", list(SETS))
def test_cases_draw_golden(qapp, name):
    db, out = _gold(name)
    p = UR.RcaPage(db, object())             # 저장할 수 있는 화면 ('2일 뒤 다시 보기' 단추가 보임) — 이 시험에서는 저장하지 않음
    for g in out["cases"]:
        p.f = _filt(g)
        p.refresh()
        assert [(W(b.text()), b.isChecked()) for b in p.seg.values()] == [(s["t"], s["on"]) for s in g["seg"]]
        assert [{"t": W(b.text()), "on": b.isChecked()} for b in p.todo.values()] == g["todo"]
        assert [[[cb.itemData(i), cb.itemText(i)] for i in range(cb.count())] for cb in p.sel.values()] == \
            [[[v, "처리할 쪽 전체" if t == "공 전체" else t] for v, t in s["opts"]] for s in g["sel"]]          # v6.1 의 '공' 은 '지금 처리할 쪽' 으로 보임
        assert [cb.currentData() for cb in p.sel.values()] == [s["v"] for s in g["sel"]] and p.q.text() == g["q"]
        assert [p.table.horizontalHeaderItem(i).text() for i in range(13)] == [ball_text(x) for x in g["head"]]
        assert p.start.isVisibleTo(p) == g["start"]
        if "empty" in g["rows"][0]:
            assert p.table.rowCount() == 1 and p.table.item(0, 0).text() == g["rows"][0]["empty"]
            continue
        rows = RL.case_rows(db, p.f)
        assert p.table.rowCount() == len(g["rows"])
        for i, (r, x) in enumerate(zip(rows, g["rows"])):
            got = _texts(p.table, i)
            want = cells(r)
            want[11] = W(r["target"]["t"] + (" " + r["late"]["t"] if r["late"] else ""))      # 화면은 날짜와 지연 배지를 줄을 바꿔 보임
            assert got == want and want[:11] + want[12:] == x["cells"][:11] + x["cells"][12:], (name, g["f"], x["id"])
            has_bump = p.table.cellWidget(i, 10) is not None
            assert has_bump == bool(x["bump"]), (name, x["id"])
            assert (p.table.item(i, 0).background().color().name() == "#fef3f2") == x["late"]


@pytest.mark.parametrize("name", list(SETS))
def test_actions_draw_golden(qapp, name):
    db, out = _gold(name)
    owners = db.settings.get("owners")
    p = UR.RcaPage(db)
    p.show_view("actions")
    assert p.stack.currentIndex() == 1 and p.seg["actions"].isChecked() and not p.seg["cases"].isChecked()
    for g in out["acts"]:
        db.settings["owners"] = [] if g["owners"] == 0 else owners
        p.act_filter(g["v"])
        assert [(b.text(), b.isChecked()) for b in p.act_tabs.values()] == [(x["t"], x["on"]) for x in g["tabs"]]
        assert p.act_note.text() == g["note"]
        if "empty" in g["rows"][0]:
            assert p.atable.rowCount() == 1 and p.atable.cellWidget(0, 0).text() == g["rows"][0]["empty"]
            continue
        assert [_act_vals(p.atable, i) for i in range(p.atable.rowCount())] == [
            [W(x["case"]), x["Title"], x["Category"], x["Assignee"], x["ExternalOwner"], x["DueDate"], x["DoneDate"], x["ActionStatus"]]
            for x in g["rows"]], (name, g["v"])
        assert [bool(p.atable.cellWidget(i, 5).styleSheet()) for i in range(p.atable.rowCount())] == [x["lateStyle"] for x in g["rows"]]
    db.settings["owners"] = owners


def test_filters_click(qapp):
    db, _ = _gold("기본")
    p = UR.RcaPage(db)
    assert p.f == RL.RcaFilter()                      # 기본: 미종결
    p.todo["mine"].click()
    assert p.f.todo == "mine" and p.todo["mine"].isChecked()
    p.todo["chase"].click()
    assert p.f.todo == "chase" and not p.todo["mine"].isChecked()
    p.todo["chase"].click()
    assert p.f.todo == ""
    p.sel["status"].setCurrentIndex(p.sel["status"].findData("종결"))
    p.sel["tier"].setCurrentIndex(p.sel["tier"].findData("TIER 2"))
    p.sel["late"].setCurrentIndex(1)
    p.sel["stage"].setCurrentIndex(p.sel["stage"].findData("대책"))
    p.sel["ball"].setCurrentIndex(p.sel["ball"].findData("나"))
    assert (p.f.status, p.f.tier, p.f.late, p.f.stage, p.f.ball) == ("종결", "TIER 2", "1", "대책", "나")
    p.sel["status"].setCurrentIndex(0)
    p.sel["tier"].setCurrentIndex(0)
    p.sel["late"].setCurrentIndex(0)
    p.sel["stage"].setCurrentIndex(0)
    p.sel["ball"].setCurrentIndex(0)
    p.q.setText("RCA-02")
    p._deb.timeout.emit()
    assert p.f == RL.RcaFilter(status="", q="RCA-02")
    assert [r["id"] for r in p.rows] == [r["id"] for r in RL.case_rows(db, p.f)] and p.rows
    p.apply_filter({"view": "actions", "act": "late"})
    assert p.view == "actions" and p.act_f == "late" and p.act_tabs["late"].isChecked() and p.f.q == "RCA-02"
    p.apply_filter({"view": "cases", "status": "보류"})
    assert p.view == "cases" and p.f == RL.RcaFilter(status="보류")
    p.seg["actions"].click()
    p.act_tabs["all"].click()
    assert p.act_f == "all" and p.atable.rowCount() == len(RL.act_rows(db, "all"))
    p.seg["cases"].click()
    assert p.stack.currentIndex() == 0


def test_row_click_opens_case(boxes, monkeypatch):  # noqa: F811
    """목록 줄 → RCA 건 창 (v6 czOpenCase), 조치 목록의 RCA 번호 → 그 RCA 의 조치 탭. 조치 칸을 눌러도 창은 열리지 않음."""
    from qis.ui.pages import rca_case as UC
    opened = []
    monkeypatch.setattr(UC.CaseDialog, "exec", lambda self: opened.append((self.cid, self.tab)) or 0)
    db = _gold("기본")[0]
    p = UR.RcaPage(db, None, "시험")
    p.f = RL.RcaFilter(status="")
    p.refresh()
    assert p.rows
    p.table.cellClicked.emit(0, 1)
    assert opened == [(p.rows[0]["id"], "basic")] and not boxes
    p.show_view("actions")
    p.act_filter("all")
    opened.clear()
    p.atable.cellWidget(0, 1).setFocus()
    assert not opened
    p.atable.cellWidget(0, 0).linkActivated.emit("#")
    assert opened == [(p.acts[0]["case_id"], "actions")]
    from qis.ui.pages import rca_new as UN
    made = []
    monkeypatch.setattr(UN.NewCaseDialog, "exec", lambda self: made.append(self) or 0)
    p.new_btn.click()                                # '+ 새 RCA' → 새 RCA 창 (6단계-가4)
    assert len(made) == 1 and made[0].windowTitle() == "새 RCA"


def test_bump_saves_to_file(env):
    db, data = env["db"], env["data"]
    p = UR.RcaPage(db, env["writer"])
    p.f = RL.RcaFilter(status="")
    p.refresh()
    i = next(i for i, r in enumerate(p.rows) if r["bump"])
    cid = p.rows[i]["id"]
    old = _rec(data, "cases", cid)
    assert old["RecheckDate"] <= TODAY
    btn = p.table.cellWidget(i, 10).findChild(QPushButton)
    assert btn.text() == "2일 뒤 다시 보기" and btn.toolTip() == RL.BUMP_TIP
    btn.click()
    new = _rec(data, "cases", cid)
    assert new["RecheckDate"] == "2026-12-17" and new["updatedAt"] != old.get("updatedAt")
    keep = ("RecheckDate", "updatedAt", "createdAt")
    assert {k: v for k, v in new.items() if k not in keep} == {k: v for k, v in old.items() if k not in keep}
    assert new["createdAt"] == old.get("createdAt", new["updatedAt"])          # v6 touch — 없으면 처음 저장한 때
    assert db.by_id("cases", cid)["RecheckDate"] == "2026-12-17"
    assert p.status_msg.text() == "재확인일을 2026-12-17로 옮겼습니다. 목표 종결일은 그대로입니다."
    assert all(r["id"] != cid or not r["bump"] for r in p.rows)            # 다시 그림 — 이제 단추 없음
    assert not p.bump("없는 건")


def test_bump_refused_keeps_db(env, monkeypatch):
    db, data = env["db"], env["data"]
    p = UR.RcaPage(db, env["writer"])
    cid = next(r["id"] for r in RL.case_rows(db, RL.RcaFilter(status="")) if r["bump"])
    before = _rec(data, "cases", cid)
    monkeypatch.setattr(env["writer"], "sync", lambda payload: {"results": [{"ok": False, "message": "다른 사람이 먼저 고쳤습니다"} for _ in payload]})
    assert not p.bump(cid)
    assert env["boxes"][-1][:2] == ("warning", "저장하지 못했습니다") and "먼저 고쳤습니다" in env["boxes"][-1][2]
    assert _rec(data, "cases", cid) == before and db.by_id("cases", cid)["RecheckDate"] == before["RecheckDate"]


def test_readonly_hides_writes(env):
    p = UR.RcaPage(env["db"], None, "시험")
    p.f = RL.RcaFilter(status="")
    p.refresh()
    assert any(r["bump"] for r in p.rows)
    assert all(p.table.cellWidget(i, 10) is None for i in range(p.table.rowCount()))
    assert not p.new_btn.isVisibleTo(p) and not p.bump(p.rows[0]["id"])
    assert all(b.isEnabled() for b in p.csv_btns.values())             # CSV 는 읽기만 하므로 보기 전용에서도


@pytest.mark.parametrize("which", RL.CSV_LISTS)
def test_csv_writes_v6_text(env, tmp_path, monkeypatch, which):
    db = env["db"]
    p = UR.RcaPage(db, env["writer"])
    asked = []
    out = tmp_path / "out"
    out.mkdir()
    fn, text = RL.csv_text(db, which)
    monkeypatch.setattr(UR, "ask_csv", lambda parent, default: asked.append(default) or str(out / "x"))
    p.csv_btns[which].click()
    assert asked[0].name == fn and fn.endswith(".csv")
    got = (out / "x.csv").read_bytes()
    assert got == text.encode("utf-8") and got.startswith(b"\xef\xbb\xbf") and b"\n" not in got.replace(b"\r\n", b"")
    assert p.status_msg.text() == f"CSV 로 저장했습니다: {out / 'x.csv'}"
    assert not [x for x in out.iterdir() if x.name.startswith(".qis-csv-")]          # 임시 파일이 남지 않음
    asked.clear()
    p.save_csv(which)                       # 다음에는 마지막에 저장한 폴더를 먼저 보임
    assert asked[0].parent == out


def test_csv_cancel_and_failure(env, tmp_path, monkeypatch):
    p = UR.RcaPage(env["db"], env["writer"])
    monkeypatch.setattr(UR, "ask_csv", lambda parent, default: "")
    assert p.save_csv("cases") == "" and p.status_msg.text() == ""
    old = tmp_path / "old.csv"
    old.write_bytes(b"keep")
    monkeypatch.setattr(UR, "ask_csv", lambda parent, default: str(old))

    def boom(*a, **k):
        raise OSError("디스크가 가득 찼습니다")
    monkeypatch.setattr(UR.os, "replace", boom)
    assert p.save_csv("actions") == ""
    assert old.read_bytes() == b"keep"                     # 쓰다 실패해도 있던 파일은 그대로
    assert env["boxes"][-1][:2] == ("critical", "CSV 를 저장하지 못했습니다") and "가득" in env["boxes"][-1][2]
    assert [x.name for x in tmp_path.iterdir() if x.name.startswith(".qis-csv-")] == []
    monkeypatch.undo()
    monkeypatch.setattr(UR, "ask_csv", lambda parent, default: str(old))
    p.show_view("actions")
    p.act_csv.click()
    assert old.read_bytes() == RL.csv_text(env["db"], "actions")[1].encode("utf-8")


def test_main_window_menu_opens_rca(env):
    w = MainWindow(env["store"], env["writer"])
    try:
        w.buttons["case"].click()
        assert w.current == "case" and isinstance(w.stack.currentWidget(), UR.RcaPage)
        pg = w.stack.currentWidget()
        assert pg.db is w.db and pg.writer is env["writer"]
        w.go("dash")
        w.page("dash").run(("go", "case"))        # 대시보드 'RCA' · '진행 중 RCA' → RCA 목록
        assert w.current == "case"
    finally:
        w.close()


@pytest.mark.skipif(os.name == "nt", reason="윈도우는 파일 권한 비트가 없음")
def test_csv_keeps_file_mode(tmp_path):
    """임시 파일 (mkstemp, 600) 로 바꿔 넣어도 권한은 있던 파일 그대로, 새 파일이면 보통 파일처럼 (umask)."""
    old = tmp_path / "old.csv"
    old.write_text("x")
    os.chmod(old, 0o640)
    UR.write_csv(str(old), "a,b\r\n")
    assert old.read_bytes() == b"a,b\r\n" and stat.S_IMODE(os.stat(old).st_mode) == 0o640
    um = os.umask(0o022)
    try:
        UR.write_csv(str(tmp_path / "new.csv"), "a")
        assert stat.S_IMODE(os.stat(tmp_path / "new.csv").st_mode) == 0o644
    finally:
        os.umask(um)


def test_actions_edit_from_list(env):
    """조치 목록에서 바로 고치기 (v6 czActRow(a, true)) — RCA 창의 조치 탭과 같은 저장 (qis/domain/rca_case.act_set · del_act)."""
    from qis.ui.pages import issue_form as IF
    db, data, w = env["db"], env["data"], env["writer"]
    a = {"id": "ha1", "CaseId": "hc1", "Title": "치구 보완", "Category": "발생대책", "ActionStatus": "진행", "DueDate": "2026-12-01"}
    assert w.save("actions", "ha1", a)["ok"]
    db.put("actions", a)
    p = UR.RcaPage(db, w)
    p.show_view("actions")
    p.act_filter("all")
    t = p.atable
    assert _act_vals(t, 0) == ["RCA-H1", "치구 보완", "발생대책", "", "", "2026-12-01", "", "진행"] and t.cellWidget(0, 5).styleSheet()
    e = t.cellWidget(0, 1)
    e.setText("치구 보완 (2차)")
    e.setModified(True)
    e.editingFinished.emit()
    assert _rec(data, "actions", "ha1")["Title"] == "치구 보완 (2차)" and db.by_id("actions", "ha1")["Title"] == "치구 보완 (2차)"
    cb = p.atable.cellWidget(0, 7)
    cb.setCurrentIndex(cb.findData("완료"))
    cb.activated.emit(cb.currentIndex())
    r = _rec(data, "actions", "ha1")
    assert (r["ActionStatus"], r["DoneDate"]) == ("완료", TODAY) and _rec(data, "cases", "hc1")["Log"][-1]["type"] == "조치 완료"
    asked = []
    IF.UI_ASK["confirm"] = lambda title, body: asked.append((title, body)) or False
    try:
        p.atable.cellWidget(0, 8).click()
        assert asked == [("이 조치를 삭제할까요?", "치구 보완 (2차)")] and _rec(data, "actions", "ha1")
        IF.UI_ASK["confirm"] = lambda title, body: True
        p.atable.cellWidget(0, 8).click()
    finally:
        IF.UI_ASK.clear()
    assert _rec(data, "actions", "ha1") is None and db.by_id("actions", "ha1") is None
    assert p.atable.cellWidget(0, 0).text() == RL.ACT_EMPTY
    ro = UR.RcaPage(db, None, "시험")
    assert not ro.act_set("ha1", "Title", "x") and not ro.del_act("ha1")


def test_list_action_click_next_cell_keeps_focus(env):
    """검토 (PR #26): 조치 목록에서 조치 내용을 쓰고 담당자 칸을 누르면 저장되고, 다시 그린 뒤에도 담당자 칸에 포커스 · 쓰던 글이 남음."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    db, data, w = env["db"], env["data"], env["writer"]
    a = {"id": "ha1", "CaseId": "hc1", "Title": "치구", "Category": "발생대책", "ActionStatus": "진행", "DueDate": "2026-12-20"}
    assert w.save("actions", "ha1", a)["ok"]
    db.put("actions", a)
    p = UR.RcaPage(db, w)
    p.show_view("actions")
    p.act_filter("all")
    p.show()
    p.activateWindow()
    QTest.qWaitForWindowActive(p, 2000)
    calls, real = [], w.sync
    w.sync = lambda payload: calls.append(payload) or real(payload)
    cell = lambda f: next(x for x in p.atable.findChildren(QLineEdit) if x.property("fkey") == f"act:ha1:{f}")
    QTest.mouseClick(cell("Title"), Qt.LeftButton)
    QTest.keyClicks(cell("Title"), "X")
    QTest.mouseClick(cell("Assignee"), Qt.LeftButton)
    QTest.keyClicks(QApplication.focusWidget(), "Kim")
    for _ in range(3):
        QApplication.processEvents()
    assert len(calls) == 1 and _rec(data, "actions", "ha1")["Title"] == "치구X"
    assert QApplication.focusWidget() is cell("Assignee") and cell("Assignee").text() == "Kim"
    QTest.mouseClick(cell("ExternalOwner"), Qt.LeftButton)
    for _ in range(3):
        QApplication.processEvents()
    assert len(calls) == 2 and _rec(data, "actions", "ha1")["Assignee"] == "Kim" and QApplication.focusWidget() is cell("ExternalOwner")
    p.close()


def test_list_action_redraw_waits_and_old_cells_are_quiet(env):
    """조치 목록 — 누르고 있는 동안은 다시 그리지 않고, 다시 그린 뒤 옛 표의 칸은 저장하지 않음."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    db, data, w = env["db"], env["data"], env["writer"]
    a = {"id": "ha1", "CaseId": "hc1", "Title": "치구", "Category": "발생대책", "ActionStatus": "진행", "DueDate": "2026-12-20"}
    assert w.save("actions", "ha1", a)["ok"]
    db.put("actions", a)
    p = UR.RcaPage(db, w)
    p.show_view("actions")
    p.act_filter("all")
    p.show()
    p.activateWindow()
    QTest.qWaitForWindowActive(p, 2000)
    calls, real = [], w.sync
    w.sync = lambda payload: calls.append(payload) or real(payload)
    cell = lambda f: next(x for x in p.atable.findChildren(QLineEdit) if x.property("fkey") == f"act:ha1:{f}")
    t0 = p.atable
    QTest.mouseClick(cell("Title"), Qt.LeftButton)
    QTest.keyClicks(cell("Title"), "X")
    old = cell("Assignee")
    QTest.mousePress(old, Qt.LeftButton, pos=old.rect().center())
    for _ in range(3):
        QApplication.processEvents()
    assert len(calls) == 1 and p.atable is t0                  # 저장은 바로, 표는 그대로
    QTest.mouseRelease(old, Qt.LeftButton, pos=old.rect().center())
    QApplication.processEvents()
    assert p.atable is not t0
    old.setText("zz")
    old.setModified(True)
    old.editingFinished.emit()                                 # 옛 칸 — 저장하지 않음
    assert len(calls) == 1 and _rec(data, "actions", "ha1").get("Assignee") in (None, "")
    p.close()
