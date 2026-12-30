"""줄을 더하고 지우며 고치는 작은 표 — 봉쇄 · 재고 처리 표, 검증 LOT 표가 같이 쓴다 (v6 ctEditHTML · renderVLots).

rows 는 창의 상태(목록)를 그대로 가리킨다: 칸을 고치면 그 목록의 줄(dict)이 바로 바뀐다 (v6 의 curContain · curVLots 와 같음).
setter 를 주면 칸을 고칠 때 그 함수가 값을 넣는다 (다른 칸도 함께 바뀌는 표 — 비용 줄의 수량 × 단가 → 금액).
칸 종류: text · num (숫자 모양이 아니면 빈 값 — HTML 숫자 칸과 같음) · date (YYYY-MM-DD, 없는 날짜는 빈 값 — HTML 날짜 칸과 같음) · choice (목록) · view (계산해서 보이기만).
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QAbstractItemView,
    
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..write.checks import is_date
from .widgets import Combo
from .dates import DateField


class _CellDelegate(QStyledItemDelegate):
    """칸 종류에 맞는 입력 상자 — 날짜는 달력 날짜 칸, 숫자는 숫자만 받는 칸 (v6 표 칸의 type=date · inputmode=numeric).

    칸에 들어갔다 나오기만 하면 아무것도 쓰지 않음 (v6 처럼 고치지 않은 값은 그대로) — 연 때의 값과 같으면 넣지 않음.
    저장된 날짜가 달력으로 나타낼 수 없는 값 (YYYY-MM-DD 가 아님 · 2000-01-01 이전 — 달력 칸의 '없음' 자리) 이면
    그 값을 잃지 않게 글 칸으로 엶 (고쳐 쓰면 다른 날짜 칸처럼 정리)."""

    def __init__(self, table: RowTable):
        super().__init__(table.table)
        self.rt = table

    @staticmethod
    def calendar_ok(v: str) -> bool:
        return v == "" or (is_date(v) and v > "2000-01-01")

    def displayText(self, value, locale):
        return tr(value) if isinstance(value, str) else super().displayText(value, locale)

    def createEditor(self, parent, option, index):
        kind = self.rt.cols[index.column()][2] if index.column() < len(self.rt.cols) else ""
        if kind == "date" and self.calendar_ok(index.data() or ""):
            e = DateField("")
            e.setParent(parent)
            e.setFrame(False)
            return e
        e = QLineEdit(parent)
        e.setFrame(False)
        if kind == "num":
            e.setValidator(QRegularExpressionValidator(QRegularExpression(r"^-?(\d+(\.\d*)?|\.\d+)?$"), e))
        return e

    def setEditorData(self, editor, index):
        v = index.data() or ""
        editor.setProperty("orig", v)                 # 연 때의 값 — 바꾸지 않았으면 나올 때 쓰지 않음
        if isinstance(editor, DateField):
            editor.set_iso(v)
        else:
            editor.setText(v)

    def setModelData(self, editor, model, index):
        new = editor.iso() if isinstance(editor, DateField) else editor.text()
        if new == (editor.property("orig") or ""):
            return
        model.setData(index, new)


class RowTable(QWidget):
    def __init__(self, rows: list, cols: list[tuple], new_row: Callable[[], dict], add_label: str = "+ 행",
                 on_change: Callable[[], None] | None = None, note: Callable[[], str] | None = None, readonly: bool = False,
                 setter: Callable[[int, str, object], None] | None = None, confirm_del: Callable[[int], bool] | None = None, height: int = 150):
        """cols: (key, 머리글, 종류, 추가값) — choice 의 추가값은 [(값, 보이는 글)], view 의 추가값은 줄 → 글 함수."""
        super().__init__()
        self.rows, self.cols, self.new_row, self.on_change, self.note_fn, self.ro = rows, cols, new_row, on_change, note, readonly
        self.setter, self.confirm_del = setter, confirm_del
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, len(cols) + 1)
        self.table.setHorizontalHeaderLabels([c[1] for c in cols] + [""])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(len(cols), QHeaderView.ResizeToContents)
        self.max_h = max(height, 480)          # 줄 수만큼 자람 (안쪽 스크롤 없이) — 아주 많을 때만 이 높이에서 스크롤
        self.table.setEditTriggers(QAbstractItemView.AllEditTriggers)      # 한 번 누르면 바로 씀 (v6 표 칸은 늘 입력 상자)
        self.table.setItemDelegate(_CellDelegate(self))
        self.table.itemChanged.connect(self._item_changed)
        v.addWidget(self.table)
        bar = QHBoxLayout()
        self.add_btn = QPushButton(add_label)
        self.add_btn.setVisible(not readonly)
        self.add_btn.clicked.connect(self.add_row)
        bar.addWidget(self.add_btn)
        self.note = QLabel("", objectName="muted")
        bar.addWidget(self.note, 1)
        v.addLayout(bar)
        self._fill = False
        self.render()

    @staticmethod
    def _txt(v) -> str:
        if v is None:
            return ""
        if isinstance(v, float) and v == int(v):
            return str(int(v))
        return str(v)

    def render(self) -> None:
        self._fill = True
        t = self.table
        t.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            for j, (key, _, kind, *extra) in enumerate(self.cols):
                if kind == "choice":
                    cb = Combo()
                    for val, lab in extra[0]:
                        cb.addItem(lab, val)
                    cb.setCurrentIndex(max(0, cb.findData(r.get(key) or "")))
                    cb.setEnabled(not self.ro)
                    cb.activated.connect(lambda _, i=i, key=key, cb=cb: self.set_cell(i, key, cb.currentData()))
                    t.setCellWidget(i, j, cb)
                else:
                    it = QTableWidgetItem(extra[0](r) if kind == "view" else self._txt(r.get(key)))
                    if kind == "view" or self.ro:
                        it.setFlags(it.flags() & ~_EDITABLE)
                    t.setItem(i, j, it)
            b = QPushButton("✕")
            b.setToolTip("이 줄 지우기")
            b.setEnabled(not self.ro)
            b.clicked.connect(lambda _=False, i=i: self.del_row(i))
            t.setCellWidget(i, len(self.cols), b)
        self._fill = False
        self._fit_height()
        self._after()

    def _fit_height(self) -> None:
        t = self.table
        t.resizeRowsToContents()
        h = t.horizontalHeader().sizeHint().height() + sum(t.rowHeight(i) for i in range(t.rowCount())) + 2 * t.frameWidth() + 2
        t.setFixedHeight(max(60, min(self.max_h, h)))

    def _after(self) -> None:
        self._fill = True
        for j, (key, _, kind, *extra) in enumerate(self.cols):
            if kind == "view":
                for i, r in enumerate(self.rows):
                    it = self.table.item(i, j)
                    if it:
                        it.setText(extra[0](r))
        self._fill = False
        if self.note_fn:
            self.note.setText(self.note_fn())
        if self.on_change:
            self.on_change()

    def _item_changed(self, it: QTableWidgetItem) -> None:
        if self._fill:
            return
        key, _, kind, *_ = self.cols[it.column()]
        val = self._clean(kind, it.text())
        if val != it.text():
            self._fill = True
            it.setText(val)
            self._fill = False
        if self.setter:
            self.setter(it.row(), key, val)
            self.render()
            return
        self.rows[it.row()][key] = val
        self._after()

    @staticmethod
    def _clean(kind: str, val):
        if kind == "date" and not is_date(val):
            return ""
        if kind == "num" and not _NUM.match(str(val)):
            return ""
        return val

    # ---- 시험 · 단추에서 쓰는 조작 ----
    def set_cell(self, i: int, key: str, val) -> None:
        kind = next(c[2] for c in self.cols if c[0] == key)
        val = self._clean(kind, val)
        if self.setter:
            self.setter(i, key, val)
        else:
            self.rows[i][key] = val
        self.render()

    def add_row(self) -> None:
        self.rows.append(self.new_row())
        self.render()

    def del_row(self, i: int) -> None:
        if self.confirm_del and not self.confirm_del(i):
            return
        self.rows.pop(i)
        self.render()


import re

from PySide6.QtCore import Qt

_EDITABLE = Qt.ItemIsEditable
_NUM = re.compile(r"^-?(\d+(\.\d+)?|\.\d+)([eE][+-]?\d+)?$")
