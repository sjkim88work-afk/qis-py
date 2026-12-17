"""목록 표의 열 너비 (마감 2, v6.1 표 규칙).

- 내용 너비로 맞춘 뒤 몇 열은 상한 (caps).
- 남는 너비는 글이 긴 열 하나 (stretch — 부품 · 진행 · 제목 · 내용) 가 가짐. 마지막 열이 남는 너비를 다 갖지 않음
  (예전에는 넓은 화면에서 '상태' 열만 1000px 가까이 늘어남).
- 모자라면 가로 스크롤 (v6 표 상자 안 가로 스크롤과 같음). 창 너비가 바뀌면 다시 나눔.
- 사용자가 끌어서 바꾼 너비는 colwidth 가 기억하고 이 규칙보다 앞섬 (남는 너비 열을 끌었으면 그 열도 늘리지 않음).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QHeaderView, QTableView


class _Fit(QObject):
    def __init__(self, t: QTableView, stretch: int):
        super().__init__(t)
        self.t, self.stretch, self.base = t, stretch, 0
        self.last: tuple | None = None            # 마지막 fit 인자 — '기본 너비로 되돌리기' 가 다시 씀
        t.horizontalHeader().setStretchLastSection(False)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        t.viewport().installEventFilter(self)

    def fit(self, caps: tuple[tuple[int, int], ...], mins: tuple[tuple[int, int], ...]) -> None:
        t = self.t
        self.last = (caps, mins)
        from .rowfit import precision
        precision(t)                              # 큰 표: 앞 몇백 줄만 보고 내용 너비를 잼
        t.resizeColumnsToContents()
        for c, wmax in caps:
            t.setColumnWidth(c, min(t.columnWidth(c), wmax))
        for c, wmin in mins:
            t.setColumnWidth(c, max(t.columnWidth(c), wmin))
        self.base = t.columnWidth(self.stretch)
        self.spread()

    def spread(self) -> None:
        from .colwidth import saved_cols
        t, hh = self.t, self.t.horizontalHeader()
        if self.stretch in saved_cols(t):
            return
        others = sum(hh.sectionSize(c) for c in range(hh.count()) if c != self.stretch and not hh.isSectionHidden(c))
        t.setColumnWidth(self.stretch, max(self.base, t.viewport().width() - others))

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Resize and self.base:
            self.spread()
        return False


def fit_columns(t: QTableView, stretch: int, caps: tuple[tuple[int, int], ...] = (), mins: tuple[tuple[int, int], ...] = ()) -> None:
    """내용 너비 → 상한 (caps) → 하한 (mins) → 남는 너비는 stretch 열. 목록을 새로 그릴 때마다 부름."""
    f = getattr(t, "_qis_fit", None)
    if f is None or f.stretch != stretch:
        f = t._qis_fit = _Fit(t, stretch)
    f.fit(caps, mins)
