"""기준월 고르기 칸 (yyyy-MM) — 보고서 · KPI 가 같이 씀."""
from __future__ import annotations

from PySide6.QtCore import QDate, Signal
from PySide6.QtWidgets import QDateEdit


class MonthEdit(QDateEdit):
    """칸에서 숫자를 치는 동안 (예: 연도 2 → 20 → 202 → 2025) 은 알리지 않고, 다 고친 뒤 (Enter · 다른 곳 누름) 한 번만 알림 (PR #22 검토).
    달력에서 고른 것 · 프로그램에서 바꾼 것은 바로 (PR #23 검토). 같은 달로 다시 알릴 수 있으므로 받는 쪽이 달라졌는지 봄."""

    picked = Signal()

    def __init__(self, today: str):
        super().__init__(calendarPopup=True)
        self.setDisplayFormat("yyyy-MM")
        self.setDate(QDate.fromString(today, "yyyy-MM-dd"))
        self.dateChanged.connect(lambda _: None if self.hasFocus() else self.picked.emit())
        self.editingFinished.connect(self.picked)
        cal = self.calendarWidget()
        cal.clicked.connect(lambda _: self.picked.emit())
        cal.activated.connect(lambda _: self.picked.emit())

    def m(self) -> str:
        return self.date().toString("yyyy-MM")

    def wheelEvent(self, e) -> None:
        """화면을 내리다 마우스 바퀴로 달이 바뀌지 않게."""
        e.ignore()
