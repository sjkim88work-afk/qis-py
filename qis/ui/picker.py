"""검색형 선택 목록 (v6 core/25-picker.js) — 글 칸 아래에 뜨는 목록.

- 줄마다 두 줄: 굵은 품번 / 회색 품명 · 차종 · 협력사. 넣은 글의 첫 낱말을 노랗게 (v6 <mark>).
- 품번뿐 아니라 품명 · 차종 · 협력사로도 찾음 (낱말이 모두 들어 있는 것). 300개까지.
- 아래 줄: 'n개 중 m개 · ↑↓ 이동 · Enter 선택 · Esc 닫기'.
- 글 칸에 들어가거나 글을 바꾸면 열림. ↑↓ 로 옮기고 Enter 로 고름 (글 칸에 넣고 picked 알림). Esc · 칸을 떠나면 닫힘.
  목록은 글 칸의 포커스를 뺏지 않음 (계속 칠 수 있음).
항목 · 거르기는 qis/domain/picker.py (v6 COMBO_SRC · cbOpen 과 같음).
"""
from __future__ import annotations

from collections.abc import Callable
from html import escape

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from ..domain import picker as P
from .rich import HTML_ROLE, HtmlDelegate
from .theme import T


def _hi(t: str, q: str) -> str:
    """v6 hiTxt 의 <mark> 를 노란 바탕으로."""
    return P.hi_txt(t, q).replace("<mark>", f"<span style='background:{T['mark']}'>").replace("</mark>", "</span>")


class Picker(QObject):
    """글 칸 하나에 붙는 검색 목록. source() 는 항목 목록 (P.parts · P.fgs · P.dparts …) 을 돌려줌 — 열 때마다 부름."""

    picked = Signal(str)

    def __init__(self, edit: QLineEdit, source: Callable[[], list[dict]]):
        super().__init__(edit)
        self.edit, self.source = edit, source
        self.box = QFrame(edit.window(), objectName="pickBox")
        self.box.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint)
        self.box.setAttribute(Qt.WA_ShowWithoutActivating, True)
        v = QVBoxLayout(self.box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.list = QListWidget(focusPolicy=Qt.NoFocus)
        self.list.setItemDelegate(HtmlDelegate(self.list))
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.itemClicked.connect(lambda it: self.choose(self.list.row(it)))
        v.addWidget(self.list, 1)
        self.foot = QLabel(objectName="pickFoot")
        v.addWidget(self.foot)
        self.res: dict = {"items": []}
        self._suppress = False
        edit.installEventFilter(self)
        edit.textEdited.connect(lambda _t: self.open())

    # ---- 열기 · 닫기 ----
    def open(self) -> None:
        if self._suppress:
            return
        self.res = P.pick(self.source(), self.edit.text())
        self.list.clear()
        for x in self.res["items"]:
            it = QListWidgetItem()
            it.setData(HTML_ROLE, f"<b>{_hi(x['t'], self.res['mark'])}</b><br><span style='color:{T['sub']};font-size:12px'>"
                                  f"{_hi(x['s'], self.res['mark']) or '&nbsp;'}</span>")
            self.list.addItem(it)
        if not self.res["items"]:
            it = QListWidgetItem()
            it.setData(HTML_ROLE, f"<span style='color:{T['sub']}'>{escape(self.res['empty'])}</span>")
            it.setFlags(Qt.NoItemFlags)
            self.list.addItem(it)
        self.list.setCurrentRow(self.res["idx"])
        self.foot.setText(self.res["foot"])
        self.foot.setVisible(bool(self.res["foot"]))
        self._place()
        self.box.show()
        if self.res["idx"] >= 0:
            self.list.scrollToItem(self.list.item(self.res["idx"]))

    def _place(self) -> None:
        e = self.edit
        w = max(e.width(), 320)                      # v6 cbPos: 칸 너비, 최소 320
        rows = min(max(len(self.res["items"]), 1), 8)
        h = rows * 40 + (24 if self.res["foot"] else 0) + 4
        below = e.mapToGlobal(QPoint(0, e.height() + 2))
        scr = e.screen().availableGeometry() if e.screen() else None
        if scr is not None and below.y() + h > scr.bottom() and e.mapToGlobal(QPoint(0, 0)).y() - h > scr.top():
            below = e.mapToGlobal(QPoint(0, -h - 2))      # 아래 자리가 모자라면 위로 (v6 cbPos)
        self.box.setGeometry(below.x(), below.y(), w, h)

    def close(self) -> None:
        self.box.hide()

    def is_open(self) -> bool:
        return self.box.isVisible()

    def choose(self, i: int) -> bool:
        """i 번째 줄을 고름 — 글 칸에 값을 넣고 닫음 (v6 cbPick)."""
        items = self.res.get("items") or []
        if not (0 <= i < len(items)):
            return False
        v = items[i]["v"]
        self._suppress = True
        self.edit.setText(v)
        self._suppress = False
        self.close()
        self.picked.emit(v)
        return True

    # ---- 키 (v6 cbKey) ----
    def eventFilter(self, obj, e) -> bool:
        if obj is not self.edit:
            return False
        t = e.type()
        if t == QEvent.FocusIn:
            QTimer.singleShot(0, self.open)
        elif t == QEvent.FocusOut:
            QTimer.singleShot(150, self.close)       # 목록을 누르는 사이에는 닫지 않음
        elif t == QEvent.KeyPress:
            k = e.key()
            if not self.is_open():
                if k == Qt.Key_Down:                     # 닫혀 있으면 ↓ 로 엶
                    self.open()
                    return True
                return False
            n = len(self.res.get("items") or [])
            if k in (Qt.Key_Down, Qt.Key_Up):
                if n:
                    i = (self.list.currentRow() + (1 if k == Qt.Key_Down else -1) + n) % n    # v6 (idx ± 1 + n) % n
                    self.list.setCurrentRow(i)
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                if self.list.currentRow() >= 0:
                    return self.choose(self.list.currentRow())
                self.close()
                return False
            if k == Qt.Key_Escape:
                self.close()
                return True
            if k == Qt.Key_Tab:
                self.close()
        return False


def part_picker(edit: QLineEdit, db, kind: str = "parts", fg: Callable[[], str] | None = None) -> Picker:
    """품번 칸에 검색 목록을 붙임. kind: parts (부품) · fg (완성품 — BOM 이 있으면 BOM 완성품) · dparts (불량 부품 — 완성품 구성품 먼저)."""
    if kind == "fg":
        src = lambda: P.fgs(db)
    elif kind == "dparts":
        src = lambda: P.dparts(db, fg() if fg else "")
    else:
        src = lambda: P.parts(db)
    return Picker(edit, src)
