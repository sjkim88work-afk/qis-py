"""날짜 칸의 달력 (마감 2) — 한국어 · 일요일부터 · 지우기 · 오늘 · 빈 칸은 오늘이 있는 달 · Delete 로 비우기."""
from __future__ import annotations

from PySide6.QtCore import QDate, QEvent, QLocale, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QCalendarWidget

from qis.ui.pages.defect_form import DateField
from qis.ui.pages.defects import DateBox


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
    b = DateBox()
    b.set_iso("2026-02-03")
    b.calendarWidget().clear_btn.click()
    assert b.iso() == ""
