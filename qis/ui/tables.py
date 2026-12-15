"""줄을 더하고 지우며 고치는 작은 표 — 봉쇄 · 재고 처리 표, 검증 LOT 표가 같이 쓴다 (v6 ctEditHTML · renderVLots).

rows 는 창의 상태(목록)를 그대로 가리킨다: 칸을 고치면 그 목록의 줄(dict)이 바로 바뀐다 (v6 의 curContain · curVLots 와 같음).
칸 종류: text · date (YYYY-MM-DD, 없는 날짜는 빈 값 — HTML 날짜 칸과 같음) · choice (목록) · view (계산해서 보이기만).
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QComboBox, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from ..write.checks import is_date


class RowTable(QWidget):
    def __init__(self, rows: list, cols: list[tuple], new_row: Callable[[], dict], add_label: str = "+ 행",
                 on_change: Callable[[], None] | None = None, note: Callable[[], str] | None = None, readonly: bool = False):
        """cols: (key, 머리글, 종류, 추가값) — choice 의 추가값은 [(값, 보이는 글)], view 의 추가값은 줄 → 글 함수."""
        super().__init__()
        self.rows, self.cols, self.new_row, self.on_change, self.note_fn, self.ro = rows, cols, new_row, on_change, note, readonly
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, len(cols) + 1)
        self.table.setHorizontalHeaderLabels([c[1] for c in cols] + [""])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(len(cols), QHeaderView.ResizeToContents)
        self.table.setFixedHeight(150)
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
                    cb = QComboBox()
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
        self._after()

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
        val = it.text()
        if kind == "date" and not is_date(val):
            val = ""
            self._fill = True
            it.setText("")
            self._fill = False
        self.rows[it.row()][key] = val
        self._after()

    # ---- 시험 · 단추에서 쓰는 조작 ----
    def set_cell(self, i: int, key: str, val) -> None:
        kind = next(c[2] for c in self.cols if c[0] == key)
        if kind == "date" and not is_date(val):
            val = ""
        self.rows[i][key] = val
        self.render()

    def add_row(self) -> None:
        self.rows.append(self.new_row())
        self.render()

    def del_row(self, i: int) -> None:
        self.rows.pop(i)
        self.render()


from PySide6.QtCore import Qt  # noqa: E402

_EDITABLE = Qt.ItemIsEditable
