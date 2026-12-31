"""날짜 칸의 달력 (마감 2) — 한국어 · 일요일부터 · 지우기 · 오늘 · 빈 칸은 오늘이 있는 달 · Delete 로 비우기."""
from __future__ import annotations

from PySide6.QtCore import QDate, QEvent, QLocale, QPoint, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCalendarWidget

from qis.ui.pages.defect_form import DateField


def test_calendar_korean_and_buttons(qapp):
    f = DateField("2026-11-03")
    cal = f.calendarWidget()
    assert cal.locale().language() == QLocale.Korean and cal.firstDayOfWeek() == Qt.Sunday
    assert cal.verticalHeaderFormat() == QCalendarWidget.NoVerticalHeader
    assert cal.weekdayTextFormat(Qt.Sunday).foreground().color() == cal.weekdayTextFormat(Qt.Monday).foreground().color()
    assert cal.locale().monthName(11) == "11월"
    cal.clear_btn.click()
    assert f.iso() == ""
    cal.today_btn.click()
    assert f.iso() == QDate.currentDate().toString("yyyy-MM-dd")


def test_empty_opens_on_today_and_delete_clears(qapp):
    f = DateField("")
    cal = f.calendarWidget()
    cal.window().show()                                              # 달력 창이 뜸 (칸의 ▼ 와 같음)
    t = QDate.currentDate()
    assert (cal.yearShown(), cal.monthShown()) == (t.year(), t.month()) and f.iso() == ""
    cal.window().hide()
    f.set_iso("2026-01-05")
    f.lineEdit().selectAll()
    QApplication.sendEvent(f.lineEdit(), QKeyEvent(QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier))
    assert f.iso() == ""
    b = DateField(special="—")
    b.set_iso("2026-02-03")
    b.calendarWidget().clear_btn.click()
    assert b.iso() == ""


def _show(w):
    w.resize(240, 37)
    w.show()
    QApplication.processEvents()
    return w


def test_click_on_edge_does_not_change_year(qapp, request):
    """▼ 와 글 사이 · 테두리 안쪽을 눌러도 값이 그대로 (전에는 연도가 1 올라가고, 빈 칸은 2001-01-01 이 됨)."""
    from qis.ui import theme
    from qis.ui.month import MonthEdit
    request.addfinalizer(lambda was=theme.CURRENT[0]: theme.use(was))        # 실패해도 되돌림 — 같은 프로세스의 다음 시험에 새지 않게
    for iso in ("", "2026-05-05"):
        w = DateField(iso)
        w.setStyleSheet(theme.use("new"))
        _show(w)
        for x in range(2, 208, 12):
            for y in (2, 18, 34):
                c = w.childAt(x, y) or w
                QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, c.mapFrom(w, QPoint(x, y)))
                assert w.iso() == iso, (x, y)
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, QPoint(230, 18))                # ▼ 는 그대로 달력을 엶
        assert w.calendarWidget().isVisible()
        w.calendarWidget().window().close()
        w.close()
    m = _show(MonthEdit("2026-05-05"))
    QTest.mouseClick(m, Qt.LeftButton, Qt.NoModifier, QPoint(2, 2))
    assert m.m() == "2026-05"
    m.close()


def test_typing_and_arrows_in_empty_field(qapp):
    today = QDate.currentDate().toString("yyyy-MM-dd")
    for s in ("2026-12-30", "20261230", "2026.12.30"):
        for start in ("", "2025-03-07"):
            w = _show(DateField(start))
            if start:
                w.setSelectedSection(DateField.YearSection)
            QTest.keyClicks(w, s)
            assert w.iso() == "2026-12-30", (s, start)
            w.close()
    w = _show(DateField())
    QTest.keyClick(w, Qt.Key_Up)
    assert w.iso() == today
    w.close()
