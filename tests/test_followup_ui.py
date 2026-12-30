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
    click(p, 0, U.C_DO)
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
