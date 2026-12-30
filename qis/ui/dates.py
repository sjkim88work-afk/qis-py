"""날짜 칸의 달력 (v6.1 = 한국어 크롬의 날짜 칸).

- 한국어 (11월 · 일 월 화 …), 일요일부터, 주 번호 없음, 주말도 같은 글 색 (크롬 한국어 달력과 같음). 머리는 흰 바탕.
- 달력 아래 '지우기' · '오늘' 단추 (크롬 날짜 칸의 '삭제' · '오늘').
- 빈 칸에서 달력을 열면 오늘이 있는 달 (전에는 2000년 1월).
- 빈 칸에서 숫자를 치거나 ↑↓ 를 누르면 오늘부터 (전에는 숫자가 들어가지 않고, ↑ 는 2001-01-01 이 됨).
- 칸 글을 모두 고른 채 Delete · Backspace 를 누르면 빈 날짜.
빈 날짜는 각 칸이 정한 '가장 이른 날짜' (EMPTY) 로 나타냄 — 값을 읽는 쪽 (iso()) 은 그대로.
"""
from __future__ import annotations

from PySide6.QtCore import QDate, QEvent, QLocale, QObject, Qt
from PySide6.QtGui import QTextCharFormat
from PySide6.QtWidgets import (
    QCalendarWidget,
    QDateEdit,
    QHBoxLayout,
    QPushButton,
    QStyle,
    QStyleOptionComboBox,
    QWidget,
)

from .. import i18n

KO = QLocale(QLocale.Korean, QLocale.SouthKorea)
EN = QLocale(QLocale.English, QLocale.UnitedStates)


def _locale() -> QLocale:
    return EN if i18n.on() else KO


class KoCalendar(QCalendarWidget):
    """한국어 달력 (일요일 시작 · 지우기 · 오늘). 모양은 theme.py 의 QCalendarWidget 규칙."""
    def __init__(self, edit: QDateEdit, empty: QDate):
        super().__init__()
        self.edit, self.empty = edit, empty
        self.setLocale(_locale())
        self.setFirstDayOfWeek(Qt.Sunday)
        self.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.setGridVisible(False)
        plain = QTextCharFormat()
        plain.setForeground(self.palette().text())
        for d in (Qt.Saturday, Qt.Sunday):
            self.setWeekdayTextFormat(d, plain)
        bar = self.bar = QWidget()
        h = QHBoxLayout(bar)
        h.setContentsMargins(6, 4, 6, 6)
        self.clear_btn = QPushButton("지우기")
        self.today_btn = QPushButton("오늘")
        self.clear_btn.clicked.connect(lambda _=False: self._done(self.empty))
        self.today_btn.clicked.connect(lambda _=False: self._done(QDate.currentDate()))
        h.addWidget(self.clear_btn)
        h.addStretch(1)
        h.addWidget(self.today_btn)
        self.layout().addWidget(bar)

    def _done(self, d: QDate) -> None:
        self.edit.setDate(d)
        w = self.window()
        if w is not self.edit.window():
            w.hide()                                  # 달력 창 닫기

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Show:
            if self.edit.date() == self.empty:        # 달력 창이 뜰 때 빈 칸이면 오늘이 있는 달
                t = QDate.currentDate()
                self.setCurrentPage(t.year(), t.month())
            h = self.sizeHint().height() + self.bar.sizeHint().height()      # 아래 단추 줄 몫까지 (6주 달도 다 보이게)
            if obj.height() < h:
                obj.resize(max(obj.width(), self.sizeHint().width()), h)
        return False


class _ClearKeys(QObject):
    def __init__(self, edit: QDateEdit, empty: QDate):
        super().__init__(edit)
        self.edit, self.empty = edit, empty

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            le = self.edit.lineEdit()
            if le is not None and (le.selectedText() == le.text() or self.edit.date() == self.empty):
                self.edit.setDate(self.empty)
                return True
        elif e.type() == QEvent.KeyPress and e.text() in ("-", ".", "/") and self._moved():
            return True                              # 연도 4자를 치면 저절로 월로 넘어감 — 그 뒤의 '-' 가 월을 건너뛰지 않게
        elif e.type() == QEvent.KeyPress and self.edit.date() == self.empty and not self.edit.isReadOnly():
            if e.key() in (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown) and not e.modifiers() & Qt.AltModifier:
                self.edit.setDate(QDate.currentDate())
                return True
            if len(e.text()) == 1 and e.text() in "0123456789":      # 오늘을 넣고 연도를 고름 — 친 숫자가 연도부터 들어감
                self.edit.setDate(QDate.currentDate())
                self.edit.setSelectedSection(QDateEdit.YearSection)
        return False


    def _moved(self) -> bool:
        """월 · 일 칸에 막 들어온 채 (글이 통째로 골라져 있음)."""
        sec, le = self.edit.currentSection(), self.edit.lineEdit()
        return sec != QDateEdit.YearSection and le is not None and bool(le.selectedText()) and le.selectedText() == self.edit.sectionText(sec)


def ko_dates(edit: QDateEdit, empty: QDate | None = None) -> QDateEdit:
    """날짜 칸에 한국어 달력 · 지우기 · 오늘을 붙임. empty: 빈 날짜로 쓰는 값 (없으면 지우기 단추를 숨김)."""
    edit.setLocale(_locale())
    cal = KoCalendar(edit, empty if empty is not None else edit.minimumDate())
    cal.clear_btn.setVisible(empty is not None)
    edit.setCalendarWidget(cal)
    cal.window().installEventFilter(cal)          # 달력을 담은 창 (QDateEdit 이 만듦)
    if empty is not None:
        f = _ClearKeys(edit, empty)
        edit.installEventFilter(f)
        if edit.lineEdit() is not None:
            edit.lineEdit().installEventFilter(f)
    return edit


class NoWheelDate(QDateEdit):
    """바퀴 · 가장자리 누름으로 값이 바뀌지 않는 날짜 칸.

    바퀴: 창을 내리다 연도가 바뀌면 모르고 저장하게 됨 (3칸 = 3년). 바퀴는 바깥 창이 받음.
    누름: 달력 칸인데도 Qt 는 ▼ 와 글 사이 · 테두리 안쪽을 '늘리기 단추' 로 보고 연도를 1 올림 (빈 칸은 2001-01-01 이 됨)."""

    def wheelEvent(self, e) -> None:
        e.ignore()

    def mousePressEvent(self, e) -> None:
        opt = QStyleOptionComboBox()
        opt.initFrom(self)
        opt.editable = True
        opt.subControls = QStyle.SC_All
        hit = self.style().hitTestComplexControl(QStyle.CC_ComboBox, opt, e.position().toPoint(), self)
        if hit == QStyle.SC_ComboBoxArrow:
            super().mousePressEvent(e)                # 달력 열기
        else:
            self.setFocus(Qt.MouseFocusReason)
            e.accept()


class DateField(NoWheelDate):
    """빈 값을 가질 수 있는 날짜 칸 (가장 이른 날짜 2000-01-01 을 '없음' 으로) — 한국어 달력 · 지우기 · 오늘."""

    EMPTY = QDate(2000, 1, 1)

    def __init__(self, iso: str = "", special: str = " "):
        super().__init__(calendarPopup=True)
        self.setDisplayFormat("yyyy-MM-dd")
        self.setMinimumDate(self.EMPTY)
        self.setSpecialValueText(special)
        ko_dates(self, self.EMPTY)
        self.set_iso(iso)

    def set_iso(self, iso: str) -> None:
        d = QDate.fromString(iso, "yyyy-MM-dd") if iso else QDate()
        self.setDate(d if d.isValid() else self.EMPTY)

    def iso(self) -> str:
        return "" if self.date() == self.EMPTY else self.date().toString("yyyy-MM-dd")

