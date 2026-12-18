"""표 칸 안의 단추 묶음을 보이는 줄만 만들기 (2026-12-18 사용자 PC 속도 기록: 기준정보 · 정기검사 처음 열기 1.6~1.8초).

줄마다 단추 위젯을 만들면 부품 수천 개에서 몇 초 걸림 (위젯마다 만들기 · 모양 입히기).
LAZY_MIN 줄까지는 전처럼 바로 만들고, 더 많으면 화면에 보이는 줄 (+ 아래 MORE 줄) 만 만들고 굴리거나 창이 커질 때 더 만듦.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QTableWidget, QWidget

LAZY_MIN = 100
MORE = 20


class _Lazy(QObject):
    def __init__(self, t: QTableWidget):
        super().__init__(t)
        self.t = t
        self.todo: dict[tuple[int, int], Callable[[], QWidget]] = {}
        self.pending = False
        t.verticalScrollBar().valueChanged.connect(self.later)
        t.viewport().installEventFilter(self)

    def later(self, *_a) -> None:
        if self.todo and not self.pending:
            self.pending = True
            QTimer.singleShot(0, self.visible)

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Resize:
            self.later()
        return False

    def visible(self) -> None:
        self.pending = False
        t = self.t
        if not self.todo:
            return
        vh = t.verticalHeader()
        h = t.viewport().height()
        r = max(vh.logicalIndexAt(0), 0)
        extra = 0
        n = t.rowCount()
        while r < n:
            for key in [k for k in self.todo if k[0] == r]:
                t.setCellWidget(r, key[1], self.todo.pop(key)())
            if vh.sectionViewportPosition(r) > h:
                extra += 1
                if extra > MORE:
                    break
            r += 1


def start(t: QTableWidget, rows: int) -> None:
    """표를 새로 채우기 전에 부름 — 앞의 할 일을 비움. rows: 이번에 채울 줄 수."""
    lz = getattr(t, "_qis_cells", None)
    if lz is None:
        lz = t._qis_cells = _Lazy(t)
    lz.todo.clear()
    lz.big = rows > LAZY_MIN


def put(t: QTableWidget, r: int, c: int, make: Callable[[], QWidget]) -> None:
    """칸 (r, c) 의 위젯. 큰 표면 보일 때 만듦."""
    lz = getattr(t, "_qis_cells", None)
    if lz is None or not getattr(lz, "big", False):
        t.setCellWidget(r, c, make())
        return
    t.removeCellWidget(r, c)
    lz.todo[(r, c)] = make


def done(t: QTableWidget) -> None:
    """다 채운 뒤 부름 — 보이는 줄을 만듦."""
    lz = getattr(t, "_qis_cells", None)
    if lz is not None and lz.todo:
        lz.visible()
        lz.later()
