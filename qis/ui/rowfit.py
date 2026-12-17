"""목록 표의 줄 높이 — 큰 목록은 보이는 줄만 맞춤 (2026-12-17 사용자: '버벅임' · 읽기 속도).

- 줄이 LAZY_MIN 개 이하인 표: 전과 같이 모든 줄을 내용 높이로 (resizeRowsToContents).
- 더 많은 표: 지금 보이는 줄 (+ 아래 MORE 줄) 만 맞추고, 굴리거나 창이 커지면 새로 보이는 줄을 맞춤.
  3000 줄 불량 목록에서 모든 줄을 재면 7초쯤 걸림 → 0.1초 안팎.
- 열 너비 (내용 너비) 도 큰 표에서는 앞 PRECISION 줄 (+ 보이는 줄) 만 봄 (Qt resizeContentsPrecision).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QTableView

LAZY_MIN = 100               # 이 줄 수까지는 모든 줄을 맞춤 (2026-12-17: 300 → 100, 불량 수백 건 목록도 빨리 열리게)
MORE = 20                    # 보이는 곳 아래로 미리 맞춰 둘 줄 수
PRECISION = 100              # 큰 표: 열 너비를 잴 때 보는 줄 수 (+ 보이는 줄. Qt 기본 1000)


class _Lazy(QObject):
    def __init__(self, t: QTableView):
        super().__init__(t)
        self.t = t
        self.done: set[int] = set()
        self.pending = False
        t.verticalScrollBar().valueChanged.connect(self.later)
        t.viewport().installEventFilter(self)
        self.model = None
        self.watch()

    def watch(self) -> None:
        m = self.t.model()
        if m is self.model or m is None:
            return
        self.model = m
        for sig in (m.modelReset, m.layoutChanged, m.rowsInserted, m.rowsRemoved):
            sig.connect(self.reset)

    def reset(self, *_a) -> None:
        self.done.clear()
        self.later()

    def later(self, *_a) -> None:
        if not self.pending:
            self.pending = True
            QTimer.singleShot(0, self.visible)

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Resize:
            self.later()
        return False

    def visible(self) -> None:
        """보이는 줄 (+ MORE) 중 아직 맞추지 않은 줄을 내용 높이로."""
        self.pending = False
        t = self.t
        m = t.model()
        n = m.rowCount() if m is not None else 0
        if n <= LAZY_MIN:                      # 거른 뒤 줄어든 목록: 다 맞춤
            if n and len(self.done) < n:
                t.resizeRowsToContents()
                self.done = set(range(n))
            return
        vh = t.verticalHeader()
        h = t.viewport().height()
        r = max(vh.logicalIndexAt(0), 0)
        extra = 0
        while r < n:
            if r not in self.done:
                t.resizeRowToContents(r)
                self.done.add(r)
            if vh.sectionViewportPosition(r) > h:
                extra += 1
                if extra > MORE:
                    break
            r += 1


def _rows(t: QTableView) -> int:
    m = t.model()
    return m.rowCount() if m is not None else 0


def precision(t: QTableView) -> None:
    """열 너비를 내용에 맞추기 전에 부름: 큰 표는 앞 PRECISION 줄만 봄."""
    t.horizontalHeader().setResizeContentsPrecision(PRECISION if _rows(t) > LAZY_MIN else 1000)


def fit_rows(t: QTableView) -> None:
    """목록을 새로 채운 뒤 부름 — resizeRowsToContents 대신."""
    n = _rows(t)
    precision(t)
    if n <= LAZY_MIN:
        t.resizeRowsToContents()
        lz = getattr(t, "_qis_rows", None)
        if lz is not None:
            lz.done = set(range(n))
        return
    lz = getattr(t, "_qis_rows", None)
    if lz is None:
        lz = t._qis_rows = _Lazy(t)
    lz.watch()
    lz.done.clear()
    lz.visible()
