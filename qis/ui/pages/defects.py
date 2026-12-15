"""불량 관리 — 0단계: 목록 (읽기 전용).

표 모델(QAbstractTableModel)이라 수천 건도 빠르게 그린다. 정렬은 표 머리를 누름.
거르기: 협력사 + 검색어(모든 칸). 등록 · 수정 · FAR 은 2단계에서 만든다.
"""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QComboBox, QHeaderView, QLabel, QLineEdit, QTableView, QVBoxLayout, QWidget

from ...db import Store
from ..theme import T
from ..widgets import page, panel, toolbar

COLS = [("date", "발생일"), ("source", "발견"), ("partNo", "품번"), ("partName", "품명"), ("sup", "협력사"),
        ("type", "불량 유형"), ("qty", "수량"), ("resp", "귀책"), ("owner", "담당")]
SORT_ROLE = Qt.UserRole + 1


class DefectModel(QAbstractTableModel):
    def __init__(self, defects: list[dict], sup_names: dict[str, str]):
        super().__init__()
        self.rows = [{**d, "sup": sup_names.get(d.get("supplierId") or "", "")} for d in defects]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLS)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        key = COLS[index.column()][0]
        v = self.rows[index.row()].get(key)
        if role == Qt.DisplayRole:
            if key == "qty":
                try:
                    return f"{int(float(v or 0)):,}"
                except (TypeError, ValueError):
                    return str(v or "")
            return "" if v is None else str(v)
        if role == SORT_ROLE:
            if key == "qty":
                try:
                    return float(v or 0)
                except (TypeError, ValueError):
                    return 0.0
            return "" if v is None else str(v)
        if role == Qt.TextAlignmentRole and key == "qty":
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ForegroundRole and key == "resp" and v == "미정":
            return QColor(T["warn"])
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLS[section][1]
        return None


class DefectFilter(QSortFilterProxyModel):
    """협력사 + 검색어 (대소문자 무시, 모든 칸)."""

    def __init__(self):
        super().__init__()
        self.sup = ""
        self.q = ""
        self.setSortRole(SORT_ROLE)

    def _apply(self, **kw):
        # Qt 6.10 부터는 begin/endFilterChange, 그 전 판은 invalidateFilter
        new_api = hasattr(self, "beginFilterChange")
        if new_api:
            self.beginFilterChange()
        for k, v in kw.items():
            setattr(self, k, v)
        if new_api:
            self.endFilterChange()
        else:
            self.invalidateFilter()

    def set_sup(self, name: str):
        self._apply(sup=name)

    def set_q(self, q: str):
        self._apply(q=q.strip().lower())

    def filterAcceptsRow(self, row, parent):
        r = self.sourceModel().rows[row]
        if self.sup and r.get("sup") != self.sup:
            return False
        if self.q:
            hay = " ".join(str(r.get(k) or "") for k, _ in COLS).lower()
            return self.q in hay
        return True


class DefectsPage(QWidget):
    def __init__(self, store: Store):
        super().__init__(objectName="page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        sups = {s.get("id"): s.get("name", "") for s in store.records("suppliers")}
        self.model = DefectModel(store.records("defects"), sups)
        self.proxy = DefectFilter()
        self.proxy.setSourceModel(self.model)

        box, pv = panel()
        bar, bh = toolbar()
        self.sup_box = QComboBox()
        self.sup_box.addItem("전체 협력사", "")
        for name in sorted({n for n in sups.values() if n}):
            self.sup_box.addItem(name, name)
        self.sup_box.currentIndexChanged.connect(lambda _: self._refilter())
        self.q = QLineEdit(placeholderText="검색 (품번 · 품명 · 협력사 · 유형 · 담당)")
        self.q.setMinimumWidth(280)
        self.q.textChanged.connect(lambda _: self._refilter())
        bh.addWidget(self.sup_box)
        bh.addWidget(self.q)
        bh.addStretch(1)
        pv.addWidget(bar)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.DescendingOrder)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setStretchLastSection(True)
        pv.addWidget(self.table, 1)
        self.sumbar = QLabel(objectName="sumbar")
        pv.addWidget(self.sumbar)
        v.addWidget(box, 1)
        self._refilter()

    def _refilter(self):
        self.proxy.set_sup(self.sup_box.currentData() or "")
        self.proxy.set_q(self.q.text())
        n, total = self.proxy.rowCount(), self.model.rowCount()
        self.sumbar.setText(f"{n}건" + (f" / 전체 {total}건" if n != total else "") + " · 표 머리를 누르면 정렬 · 0단계는 보기만 (등록 · 수정은 2단계)")
