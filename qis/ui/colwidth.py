"""표 열 너비를 사용자가 끌어서 바꾸고, 표마다 기억 (2026-12-17 사용자 요청).

- 열 경계를 끌면 그 너비를 기억 (QIS_UI_INI 또는 QSettings 'cols/<표 이름>'). 다음 실행 · 새로 고침에도 그 너비.
- 늘어나는 열 (Stretch) · 내용에 맞추는 열 (ResizeToContents) 도 경계를 누르면 끌 수 있게 바꿈.
- 머리글 우클릭 → '기본 너비로 되돌리기': 기억을 지우고 화면이 처음 정한 너비로.
- 끌지 않은 열은 지금 규칙 그대로 (colfit · 각 화면의 너비 맞춤). 기억이 없으면 화면은 전과 같음.
- 주 프로그램이 install(app) 로 모든 표에 붙임 (화면 코드는 고치지 않음).
"""
from __future__ import annotations

import json

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QHeaderView, QMenu, QTableView, QWidget

from .fit import _settings

GRIP = 4                     # 경계에서 이만큼 (px) 안이면 끄는 곳 — Qt 머리글과 비슷
RESET = "기본 너비로 되돌리기"


def table_key(t: QTableView) -> str:
    """표 이름: 위쪽 QIS 화면 · 창 클래스 이름 + 표 이름 (또는 같은 화면 안 순서) + 열 수."""
    parts: list[str] = []
    top: QWidget | None = None
    w = t.parentWidget()
    while w is not None:
        if type(w).__module__.startswith("qis."):
            parts.append(type(w).__name__)
            top = top or w
        w = w.parentWidget()
    parts.reverse()
    own = t.objectName() or type(t).__name__
    if top is not None and not t.objectName():
        same = [x for x in top.findChildren(QTableView) if not x.objectName()]
        own += f"{same.index(t) if t in same else 0}"
    n = t.horizontalHeader().count()
    return "/".join(parts + [own, str(n)])


class _Mem(QObject):
    def __init__(self, t: QTableView):
        super().__init__(t)
        self.t = t
        self.hh = hh = t.horizontalHeader()
        self.key = table_key(t)
        self.saved: dict[int, int] = load(self.key)
        self.orig = {c: hh.sectionResizeMode(c) for c in range(hh.count())}
        self.drag, self.touched, self.busy, self.pending = False, set(), False, False
        hh.sectionResized.connect(self._resized)
        hh.viewport().installEventFilter(self)
        if hh.contextMenuPolicy() == Qt.DefaultContextMenu:
            hh.setContextMenuPolicy(Qt.CustomContextMenu)
            hh.customContextMenuRequested.connect(lambda p: self.menu(hh.mapToGlobal(p)))
        if self.saved:
            self.apply()

    # ---- 경계 찾기 ----
    def edge(self, x: float) -> int:
        """x 가 어느 열의 오른쪽 경계 위인지 (없으면 -1). 마지막 열이 늘어나는 표의 마지막 경계는 뺌."""
        hh = self.hh
        for v in range(hh.count()):
            c = hh.logicalIndex(v)
            if hh.isSectionHidden(c):
                continue
            right = hh.sectionViewportPosition(c) + hh.sectionSize(c)
            if abs(x - right) <= GRIP:
                if hh.stretchLastSection() and v == hh.count() - 1:
                    return -1
                return c
        return -1

    def unlock(self, c: int) -> None:
        """끌 수 없는 열 (Stretch · ResizeToContents) 을 지금 너비 그대로 끌 수 있게."""
        hh = self.hh
        if hh.sectionResizeMode(c) == QHeaderView.Interactive:
            return
        w = hh.sectionSize(c)
        self.busy = True
        hh.setSectionResizeMode(c, QHeaderView.Interactive)
        hh.resizeSection(c, w)
        self.busy = False

    def eventFilter(self, obj, e) -> bool:
        et = e.type()
        if et == QEvent.MouseMove and not e.buttons():
            c = self.edge(e.position().x())
            vp = self.hh.viewport()
            if c >= 0 and self.hh.sectionResizeMode(c) != QHeaderView.Interactive:
                vp.setCursor(Qt.SplitHCursor)            # Qt 는 끌 수 있는 열에만 이 모양을 보임
            elif vp.testAttribute(Qt.WA_SetCursor):
                vp.unsetCursor()
        elif et == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
            c = self.edge(e.position().x())
            if c >= 0:
                self.unlock(c)
                self.drag, self.touched = True, set()
        elif et == QEvent.MouseButtonRelease and self.drag:
            self.drag = False
            if self.touched:
                for c in self.touched:
                    self.saved[c] = self.hh.sectionSize(c)
                save(self.key, self.saved)
        return False

    # ---- 기억한 너비 다시 입히기 ----
    def _resized(self, c: int, _old: int, _new: int) -> None:
        if self.busy:
            return
        if self.drag:
            self.touched.add(c)
        elif self.saved and not self.pending:        # 화면이 너비를 다시 맞춤 → 끝난 뒤 기억한 너비로
            self.pending = True
            QTimer.singleShot(0, self.apply)

    def apply(self) -> None:
        self.pending = False
        hh = self.hh
        self.busy = True
        try:
            last = hh.logicalIndex(hh.count() - 1) if hh.stretchLastSection() else -1
            for c, w in self.saved.items():
                if c >= hh.count() or c == last:
                    continue
                if hh.sectionResizeMode(c) != QHeaderView.Interactive:
                    hh.setSectionResizeMode(c, QHeaderView.Interactive)
                if hh.sectionSize(c) != w:
                    hh.resizeSection(c, w)
        finally:
            self.busy = False
        f = getattr(self.t, "_qis_fit", None)        # colfit: 남는 너비를 받는 열을 다시 나눔
        if f is not None and f.base:
            f.spread()

    # ---- 우클릭 ----
    def menu(self, at) -> QMenu:
        m = QMenu(self.t)
        tip = m.addAction("열 경계를 끌면 너비를 바꾸고 기억합니다")
        tip.setEnabled(False)
        a = m.addAction(RESET)
        a.setEnabled(bool(self.saved))
        a.triggered.connect(self.reset)
        if at is not None:
            m.popup(at)
        return m

    def reset(self) -> None:
        self.saved = {}
        save(self.key, {})
        hh = self.hh
        self.busy = True
        try:
            for c, mode in self.orig.items():
                if c < hh.count():
                    hh.setSectionResizeMode(c, mode)
            f = getattr(self.t, "_qis_fit", None)
            if f is not None and f.last is not None:
                f.fit(*f.last)                           # colfit 표: 처음 규칙으로 다시
            else:
                for c in range(hh.count()):
                    if hh.sectionResizeMode(c) == QHeaderView.Interactive:
                        self.t.resizeColumnToContents(c)
        finally:
            self.busy = False


def load(key: str) -> dict[int, int]:
    v = _settings().value(f"cols/{key}")
    try:
        d = json.loads(str(v)) if v else {}
        return {int(c): int(w) for c, w in d.items() if int(w) > 0}
    except (TypeError, ValueError, AttributeError):
        return {}


def save(key: str, saved: dict[int, int]) -> None:
    s = _settings()
    if saved:
        s.setValue(f"cols/{key}", json.dumps({str(c): w for c, w in sorted(saved.items())}))
    else:
        s.remove(f"cols/{key}")
    s.sync()


def attach(t: QTableView) -> _Mem:
    m = getattr(t, "_qis_cols", None)
    if m is None:
        m = t._qis_cols = _Mem(t)
    return m


def saved_cols(t: QTableView) -> dict[int, int]:
    m = getattr(t, "_qis_cols", None)
    return m.saved if m is not None else {}


class _Watch(QObject):
    """표가 처음 보일 때 붙임 — 그때는 부모 화면이 정해져 있어 표 이름이 정확함."""
    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Show and isinstance(obj, QTableView) and getattr(obj, "_qis_cols", None) is None:
            attach(obj)
        return False


def install(app: QApplication) -> None:
    if getattr(app, "_qis_colwatch", None) is None:
        app._qis_colwatch = _Watch(app)
        app.installEventFilter(app._qis_colwatch)
