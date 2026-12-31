"""협력사 F/U 화면 (첫 화면) — 줄 · 거르기 · 단추 · 보기 전용."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPixmap

from qis.domain import followup as F
from qis.ui.pages import followup as U
from test_followup import EV, REPLY, db_of, ncr


@pytest.fixture()
def db():
    return db_of(ncr("late"), ncr("wait", dueDate="2027-01-04"), ncr("rev", **REPLY), ncr("re", **REPLY, evals=[EV], validity="보완요청"))


def click(p, row, col):
    p.table.clicked.emit(p.model.index(row, col))


def test_page(qapp, db, monkeypatch):
    p = U.FollowupPage(db, writer=object())
    did = []
    monkeypatch.setattr(p, "run", lambda a: did.append(a))
    p.resize(1200, 700)
    p.show()
    assert [r.id for r in p.model.rows] == [r.id for r in F.rows(db)] == ["late", "rev", "re", "wait"]
    assert "끝나지 않은 협력사 부적합 4건" in p.count.text()
    click(p, 0, U.C_BTN)
    click(p, 0, U.C_DO)                                              # 한 번 누르기는 고르기만
    assert did == [("ncrNudge", "late")]
    p.table.doubleClicked.emit(p.model.index(0, U.C_DO))             # 줄은 두 번 눌러 엶
    click(p, 1, U.C_BTN)
    assert did == [("ncrNudge", "late"), ("editNcr", "late", None, "reply"), ("editNcr", "rev", None, "reply")]
    p.table.setCurrentIndex(p.model.index(0, U.C_BTN))
    from PySide6.QtTest import QTest
    QTest.keyClick(p.table, Qt.Key_Return)
    assert did[-1] == ("ncrNudge", "late")
    p.kpis["sup"].on_click()                                          # 윗줄 숫자를 누르면 거름, 다시 누르면 풂
    assert [r.id for r in p.model.rows] == ["late", "re"] and p.show_.currentData() == "sup" and p.kpis["sup"].property("on")
    p.kpis["sup"].on_click()
    assert len(p.model.rows) == 4 and not p.kpis["sup"].property("on")
    p.q.setText("없는 글")
    p._fill()
    assert p.table.isHidden() and "조건에 맞는 건이 없습니다" in p.empty.text()
    p.apply_filter({"view": "me"})
    assert [r.id for r in p.model.rows] == ["rev"] and p.q.text() == ""
    pm = QPixmap(p.size())
    p.render(pm, QPoint())                                            # 그리기가 오류 없이 됨
    assert [x for x, _ in p.menu_items(F.pick(db, q="ncr-late")[0])] == ["열기", "회신 접수", "독촉 기록", "전체 이력 · A3 보고서"]
    p.close()


def test_readonly_opens_only(qapp, db):
    p = U.FollowupPage(db)
    r = p.model.rows[0]
    assert p.model.button(r) == ("열기", r.go) and not p.add_btn.isEnabled()
    assert [x for x, _ in p.menu_items(r)] == ["열기", "전체 이력 · A3 보고서"]


def test_empty(qapp):
    p = U.FollowupPage(db_of())
    assert p.table.isHidden() and p.empty.text() == "끝나지 않은 협력사 부적합이 없습니다."


def test_fits_width_and_shows_more_button(qapp, db):
    """보통 창 너비에서 표가 넘치지 않음 (단추 · 이력이 잘리지 않게 단계 열을 줄임). '⋯' 는 오른쪽 단추 차림표를 왼쪽 단추로."""
    p = U.FollowupPage(db, writer=object())
    seen = []
    p._menu_for = lambda r: seen.append(r.id)
    for w in (1246, 1206):                                            # 표 너비 1190 · 1150 = 1280 · 1440 창에서 표가 갖는 너비
        p.resize(w, 700)
        p.show()
        qapp.processEvents()
        p._fit_cols()
        hh = p.table.horizontalHeader()
        assert sum(hh.sectionSize(c) for c in range(hh.count()) if not hh.isSectionHidden(c)) <= p.table.viewport().width(), w
        assert p.table.columnWidth(U.C_STEPS) >= U.STEP_MIN * len(F.STEPS)
    click(p, 0, U.C_MORE)
    assert seen == ["late"] and not p.table.isColumnHidden(U.C_MORE)
    p.set_tab("in")
    assert p.table.isColumnHidden(U.C_MORE)                           # 다른 일은 협력사 건에만
    p.close()


def test_clear_filters_button(qapp, db):
    p = U.FollowupPage(db, writer=object())
    p.show()
    assert p.clear_btn.isHidden()
    p.q.setText("late")
    p._fill()
    p.set_view("sup")
    assert not p.clear_btn.isHidden() and len(p.model.rows) == 1
    p.clear_btn.click()
    assert p.clear_btn.isHidden() and len(p.model.rows) == 4 and p.q.text() == "" and p.view == ""
    p.close()


def test_nudged_row_is_marked(qapp):
    """독촉한 건은 일정 칸에 '독촉 N회 · 날짜' 가 따로 보이고, 오늘 독촉했으면 단추가 옅어짐."""
    from qis.domain import ncr_actions as A
    d0 = db_of(ncr("n1"))
    r0 = F.rows(d0)[0]
    assert r0.ask and r0.nudged == "" and not r0.nudged_today
    d = A.nudge_defaults(d0, "n1")
    b = A.nudge(d0, "n1", d["method"], d["party"], d["text"])
    rec = next(x for c, i, x in b.changes if (c, i) == ("ncrs", "n1"))
    d1 = db_of(rec)
    r = F.rows(d1)[0]
    assert r.nudged == "독촉 1회 · 12-30" and r.nudged_today
    p = U.FollowupPage(d1, writer=object())
    assert "독촉 1회 · 12-30" in p.model.html(r, U.C_DUE) and "독촉" not in p.model.html(r0, U.C_DUE)
    p.close()
