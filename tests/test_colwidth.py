"""표 열 너비: 끌어서 바꾸고 표마다 기억 · 기본 너비로 되돌리기 (qis/ui/colwidth.py)."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from qis.ui import colwidth
from qis.ui.colfit import fit_columns


class Page(QWidget):          # qis.* 모듈 밖이라 표 이름에 들어가지 않음 → 이름은 표 objectName 으로
    pass


def _table(name="t", stretch=1):
    w = Page()
    v = QVBoxLayout(w)
    t = QTableWidget(3, 3, objectName=name)
    t.setHorizontalHeaderLabels(["가", "나", "다"])
    for r in range(3):
        for c in range(3):
            t.setItem(r, c, QTableWidgetItem(f"{r}-{c}"))
    hh = t.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.Interactive)
    hh.setSectionResizeMode(stretch, QHeaderView.Stretch)
    v.addWidget(t)
    w.resize(600, 300)
    w.show()
    QTest.qWaitForWindowExposed(w)
    return w, t


def _drag(t, col, dx):
    hh = t.horizontalHeader()
    x = hh.sectionViewportPosition(col) + hh.sectionSize(col) - 1
    y = hh.height() // 2
    vp = hh.viewport()
    QTest.mouseMove(vp, QPoint(x, y))
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
    QTest.mouseMove(vp, QPoint(x + dx, y))
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, QPoint(x + dx, y))


def test_key_uses_qis_parents_and_columns(qapp, ui_ini):
    w, t = _table("목록")
    assert colwidth.table_key(t) == "목록/3"


def test_drag_stretch_column_saves_and_restores(qapp, ui_ini):
    colwidth.install(qapp)
    w, t = _table()
    m = getattr(t, "_qis_cols", None) or colwidth.attach(t)
    hh = t.horizontalHeader()
    before = hh.sectionSize(1)
    _drag(t, 1, -60)                         # 늘어나는 열도 끌 수 있음
    assert hh.sectionResizeMode(1) == QHeaderView.Interactive
    assert abs(hh.sectionSize(1) - (before - 60)) <= 2
    assert m.saved == {1: hh.sectionSize(1)}
    assert colwidth.load("t/3") == m.saved            # ini 에 적힘
    want = hh.sectionSize(1)
    # 화면이 다시 너비를 맞춰도 (새로 고침) 기억한 너비로
    t.resizeColumnsToContents()
    hh.setSectionResizeMode(1, QHeaderView.Stretch)
    QTest.qWait(10)
    assert hh.sectionSize(1) == want
    # 다음 실행: 같은 이름의 표는 처음부터 그 너비
    w2, t2 = _table()
    colwidth.attach(t2)
    QTest.qWait(10)
    assert t2.horizontalHeader().sectionSize(1) == want


def test_reset_forgets_and_restores_modes(qapp, ui_ini):
    w, t = _table("r")
    m = colwidth.attach(t)
    _drag(t, 0, 50)
    assert m.saved
    menu = m.menu(None)
    acts = {a.text(): a for a in menu.actions()}
    assert acts[colwidth.RESET].isEnabled()
    acts[colwidth.RESET].trigger()
    assert m.saved == {} and colwidth.load("r/3") == {}
    assert t.horizontalHeader().sectionResizeMode(1) == QHeaderView.Stretch
    assert not m.menu(None).actions()[1].isEnabled()


def test_colfit_keeps_dragged_stretch_column(qapp, ui_ini):
    w, t = _table("f", stretch=0)
    fit_columns(t, 2)
    m = colwidth.attach(t)
    m.saved = {2: 90}
    colwidth.save(m.key, m.saved)
    m.apply()
    assert t.columnWidth(2) == 90
    w.resize(900, 300)                       # 창이 넓어져도 끈 열은 그대로 (남는 너비를 받지 않음)
    QTest.qWait(10)
    assert t.columnWidth(2) == 90
    fit_columns(t, 2)                        # 새로 고침 뒤에도
    QTest.qWait(10)
    assert t.columnWidth(2) == 90
    m.reset()
    assert t.columnWidth(2) > 90


def test_no_memory_changes_nothing(qapp, ui_ini):
    w, t = _table("n")
    hh = t.horizontalHeader()
    sizes = [hh.sectionSize(c) for c in range(3)]
    colwidth.attach(t)
    QTest.qWait(10)
    assert [hh.sectionSize(c) for c in range(3)] == sizes
    assert hh.sectionResizeMode(1) == QHeaderView.Stretch
