"""기간 고르기 (연도 · 월) — 거르기 줄에 넣는 칸.

[전체 기간 | 2026년 | 2025년 | … | 직접 지정]  [1년 전체 | 1월 | … | 12월]
- 연도만 고르면 그 해, 월까지 고르면 그 달. 전체 기간에서 월을 고르면 올해의 그 달.
- 직접 지정: 월 칸 대신 날짜 두 칸 (시작 ~ 끝) 이 보임. 고르고 있던 기간에서 시작.
- until_today (협력사 품질): 올해는 오늘까지, 끝이 비면 오늘까지 — 상세의 최근 12달 그림이 끝나는 달을 쓰고, 끝이 비면 집계가 모두 0 이 되므로.
- 기간의 값은 늘 날짜 두 칸 (d_from · d_to) 에 있음. 연도 · 월은 그 두 칸을 채울 뿐이라, 거르는 쪽은 두 칸 (또는 bounds()) 만 읽으면 됨.
"""
from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable, Iterable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from .dates import DateField
from .widgets import Combo

ALL, CUSTOM = "", "custom"


def span(year: int, month: int = 0) -> tuple[str, str]:
    """그 해 (month 0) 또는 그 달의 첫날 · 끝날."""
    a, b = (month, month) if month else (1, 12)
    return f"{year}-{a:02d}-01", f"{year}-{b:02d}-{monthrange(year, b)[1]:02d}"


def match(frm: str, to: str, today: str = "") -> tuple[int, int] | None:
    """두 날짜가 꼭 한 해 · 한 달이면 (연도, 월 또는 0), 아니면 None. 올해 1월 1일 ~ 오늘도 올해로 봄."""
    if len(frm) != 10 or frm[:4] != to[:4]:
        return None
    y, m = int(frm[:4]), int(frm[5:7])
    hit = next(((y, k) for k in (0, m) if span(y, k) == (frm, to)), None)
    return hit or ((y, 0) if to == today and frm == span(y)[0] else None)


class PeriodPick(QWidget):
    changed = Signal()

    def __init__(self, today: Callable[[], str], until_today: bool = False):
        super().__init__()
        self.today = today                          # 부를 때마다 — 켜 둔 채 해가 바뀔 수 있음
        self.until_today = until_today
        self.year, self.month = Combo(), Combo()
        self.month.addItem("1년 전체", 0)
        for m in range(1, 13):
            self.month.addItem(f"{m}월", m)
        self.month.setMaxVisibleItems(13)
        self.d_from, self.d_to = DateField(special="—"), DateField(special="—")
        self.tilde = QLabel("~")
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        for w in (self.year, self.month, self.d_from, self.tilde, self.d_to):
            h.addWidget(w)
        self._years: list[int] = []
        self.set_years(())
        self._show()
        self.year.currentIndexChanged.connect(lambda _: self._picked())
        self.month.currentIndexChanged.connect(lambda _: self._month_picked())
        for d in (self.d_from, self.d_to):
            d.dateChanged.connect(lambda _: self._typed())

    def set_years(self, dates: Iterable) -> None:
        """고를 수 있는 연도 — 기록이 있는 해 + 올해 + 지금 고른 해 (최근 해가 위). 고른 것은 그대로."""
        cur = self.year.currentData()
        ys = {int(d[:4]) for d in dates if isinstance(d, str) and d[:4].isdecimal() and int(d[:4]) > DateField.EMPTY.year()}
        ys.add(int(self.today()[:4]))
        if isinstance(cur, int):
            ys.add(cur)
        years = sorted(ys, reverse=True)
        if years == self._years:
            return
        self._years = years
        self.year.blockSignals(True)
        self.year.clear()
        self.year.addItem("전체 기간", ALL)
        for y in years:
            self.year.addItem(f"{y}년", y)
        self.year.addItem("직접 지정", CUSTOM)
        self.year.setCurrentIndex(max(0, self.year.findData(cur)))
        self.year.blockSignals(False)

    def set_range(self, frm: str | None = None, to: str | None = None) -> None:
        """다른 화면에서 기간을 받아 넣음 (None 은 그대로 둠). 한 해 · 한 달이면 연도 · 월로 보임. changed 는 보내지 않음."""
        self._put(self.d_from.iso() if frm is None else frm, self.d_to.iso() if to is None else to)
        frm, to = self.d_from.iso(), self.d_to.iso()
        ym = match(frm, to, self.today())
        self._pick(ym[0] if ym else (CUSTOM if frm or to else ALL), ym[1] if ym else 0)
        self.renew()

    def bounds(self) -> tuple[str, str]:
        """집계에 쓰는 (시작, 끝) — until_today 이면 빈 끝은 오늘."""
        to = self.d_to.iso()
        return self.d_from.iso(), to or (self.today() if self.until_today else "")

    def renew(self) -> None:
        """고른 연도 · 월로 날짜 두 칸을 다시 채움 (켜 둔 채 날이 바뀌면 '오늘까지' 의 끝도 바뀜)."""
        y = self.year.currentData()
        if isinstance(y, int):
            self._put(*self._span(y, self.month.currentData()))

    # ---- 안쪽 ----
    def _span(self, y: int, m: int) -> tuple[str, str]:
        frm, to = span(y, m)
        t = self.today()
        return frm, t if self.until_today and not m and y == int(t[:4]) else to

    def _put(self, frm: str, to: str) -> None:
        for w, v in ((self.d_from, frm), (self.d_to, to)):
            w.blockSignals(True)
            w.set_iso(v)
            w.blockSignals(False)

    def _pick(self, year, month: int) -> None:
        if isinstance(year, int) and year not in self._years:
            self.set_years([f"{y}" for y in (*self._years, year)])
        for w, v in ((self.year, year), (self.month, month)):
            w.blockSignals(True)
            w.setCurrentIndex(w.findData(v))
            w.blockSignals(False)
        self._show()

    def _show(self) -> None:
        custom = self.year.currentData() == CUSTOM
        self.month.setVisible(not custom)
        for w in (self.d_from, self.tilde, self.d_to):
            w.setVisible(custom)

    def _picked(self) -> None:
        y = self.year.currentData()
        if y == ALL:
            self._put("", "")
            self._pick(ALL, 0)
        self.renew()
        self._show()
        self.changed.emit()

    def _month_picked(self) -> None:
        if self.year.currentData() == ALL:          # 월만 고르면 올해
            self._pick(int(self.today()[:4]), self.month.currentData())
        self._picked()

    def _typed(self) -> None:
        self._pick(CUSTOM, 0)
        self.changed.emit()
