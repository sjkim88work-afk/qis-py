"""NCR / 8D — 목록 (v6.1 과 같은 칸 · 거르기 · 순서 · 표시).

칸의 글 · 색 · 지연 줄 · 단계는 qis/domain/ncr_list.py 가 만든다 (v6.1 과 같은 결과 — tests/test_ncr_list_golden.py).
두 번 누르면 NCR 창 (ncr_form.py — 목록의 처음 화면: 발행 정보 · 회신 · 검증). 상태 칸을 누르면 진행 기록 창 (바로 저장).
아직 없는 것: 목록의 빠른 단추(통보 완료 · 회신 접수 · 재회신 접수 · 독촉), 인쇄 — 다음 단계.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTableView, QVBoxLayout, QWidget

from ...domain import Db
from ...domain import ncr_list as N
from ...domain.js import or_
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..widgets import page, panel, toolbar
from .defects import ID_ROLE, SORT_ROLE, DateBox, SortProxy

C_NO, C_DATE, C_SUP, C_PART, C_MODEL, C_TITLE, C_ST, C_NOTIFY, C_DUE, C_REPLY, C_VERIFY, C_LINKS, C_OWNER = range(len(N.HEAD))
LATE_BG = QColor("#FDF3F2")
MODE_KO = {"issue": "발행 정보", "reply": "회신", "verify": "검증"}


def cell_html(lines) -> str:
    """ncr_list.cells 의 한 칸 → HTML (줄마다 조각을 빈칸으로 이음)."""
    out = []
    for ln in lines:
        bits = [(muted(t) if cls == "dim" else badge(t, cls) if cls else escape(t)) for t, cls in ln if t.strip()]
        if bits:
            out.append(" ".join(bits))
    return "<br>".join(out)


def mini_html(db: Db, n: dict) -> str:
    """단계 점 (v6 ncrMini): 지난 단계 ● · 남은 단계 ○."""
    return "".join("●" if on else "○" for on in N.mini(db, n))


class NcrModel(QAbstractTableModel):
    def __init__(self, db: Db):
        super().__init__()
        self.db = db
        self.rows: list[dict] = []
        self.cells: list[dict] = []

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.cells = [N.cells(self.db, n) for n in rows]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(N.HEAD)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        return N.HEAD[section] if orientation == Qt.Horizontal and role == Qt.DisplayRole else None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        row, n = self.cells[r], self.rows[r]
        if role == HTML_ROLE:
            h = cell_html(row["cells"][c])
            if c == C_ST:
                h += f"<br><span style='color:#5B6577;font-size:10px'>{mini_html(self.db, n)}</span><br>" + muted(
                    f"기록 {len(n.get('logs') or []) or '+'}", 11)
            return h
        if role == SORT_ROLE:
            return len(n.get("defectIds") or []) if c == C_LINKS else N.cell_text(row["cells"][c])
        if role == ID_ROLE:
            return n.get("id")
        if role == Qt.BackgroundRole and row["late"]:
            return LATE_BG
        if role == Qt.ToolTipRole:
            if c == C_ST:
                return "\n".join(f"{x['l']}: {N.step_text(self.db, x)}" for x in N.ncr_steps(self.db, n)["S"]) + "\n(누르면 진행 기록)"
            if row["late"] and c == C_NO:
                return "지연 항목이 있습니다"
        if role == Qt.TextAlignmentRole:
            return int((Qt.AlignRight if c == C_LINKS else Qt.AlignLeft) | Qt.AlignTop)
        return None


class NcrPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = ""):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = QHBoxLayout()
        self.add_btn = QPushButton("+ NCR 발행", objectName="primary")
        self.add_btn.setEnabled(writer is not None)
        self.add_btn.clicked.connect(lambda: self.open_form(None))
        top.addWidget(self.add_btn)
        self.count = QLabel(objectName="muted")
        top.addWidget(self.count)
        top.addStretch(1)
        self.status_msg = QLabel(objectName="muted")
        self.status_msg.setWordWrap(True)
        top.addWidget(self.status_msg, 2)
        v.addLayout(top)
        box, pv = panel()
        bar, bh = toolbar()
        self.status = QComboBox()
        for val, lab in N.STATUS_OPTS:
            self.status.addItem(lab, val)
        self.sup = QComboBox()
        self.sup.addItem("전체 협력사", "")
        for sp in sorted(db.c["suppliers"], key=lambda x: str(x.get("name") or "")):
            self.sup.addItem(str(or_(sp.get("name"), sp.get("id"))), sp.get("id"))
        self.typ = QComboBox()
        self.typ.addItem("전체 유형", "")
        for t in N.REQ_TYPES:
            self.typ.addItem(t, t)
        self.d_from, self.d_to = DateBox(), DateBox()
        self.q = QLineEdit(placeholderText="검색 (번호 · 제목 · 부품 · 협력사 · 담당 · 차종)")
        self.q.setMinimumWidth(240)
        for wdg in (self.status, self.sup, self.typ):
            bh.addWidget(wdg)
            wdg.currentIndexChanged.connect(lambda _: self.refresh())
        bh.addWidget(QLabel("발행일", objectName="muted"))
        bh.addWidget(self.d_from)
        bh.addWidget(QLabel("~"))
        bh.addWidget(self.d_to)
        for dbx in (self.d_from, self.d_to):
            dbx.dateChanged.connect(lambda _: self.refresh())
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(self.refresh)
        self.q.textChanged.connect(lambda _: self._deb.start())
        bh.addWidget(self.q)
        bh.addStretch(1)
        pv.addWidget(bar)
        self.model = NcrModel(db)
        self.proxy = SortProxy()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setItemDelegate(HtmlDelegate(self.table))
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSortIndicatorShown(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        self.table.setVerticalScrollMode(QTableView.ScrollPerPixel)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setStretchLastSection(True)
        self.table.doubleClicked.connect(lambda ix: self.open_form(ix.data(ID_ROLE)))
        self.table.clicked.connect(self._clicked)
        pv.addWidget(self.table, 1)
        v.addWidget(box, 1)
        self.refresh()

    def current_filter(self) -> N.NcrFilter:
        return N.NcrFilter(status=self.status.currentData() or "", q=self.q.text(), sup=self.sup.currentData() or "",
                           type=self.typ.currentData() or "", frm=self.d_from.iso(), to=self.d_to.iso())

    def refresh(self) -> None:
        rows = N.filter_ncrs(self.db, self.current_filter())
        self.proxy.sort(-1)      # 규칙의 순서(발행일 최근 순)로 되돌림
        self.model.set_rows(rows)
        self.table.resizeColumnsToContents()
        for c, wmax in ((C_TITLE, 260), (C_SUP, 160), (C_PART, 200)):
            self.table.setColumnWidth(c, min(self.table.columnWidth(c), wmax))
        self.table.resizeRowsToContents()
        self.count.setText(f"{len(rows)}/{len(self.db.ncrs)}건")

    def _clicked(self, index: QModelIndex):
        nid = index.data(ID_ROLE)
        if index.column() == C_ST:
            self.open_log(nid)

    def open_form(self, nid: str | None, mode: str | None = None):
        """NCR 창 — nid 가 없으면 새 NCR 발행."""
        from .ncr_form import NcrDialog
        if nid and not self.db.by_id("ncrs", nid):
            return None
        dlg = NcrDialog(self.db, self.writer, nid, parent=self, notify=self.status_msg.setText, readonly_reason=self.readonly_reason, mode=mode)
        dlg.exec()
        if dlg.changed:
            self.refresh()
        return dlg

    def open_log(self, nid: str):
        from .logbook import LogDialog
        if not self.db.by_id("ncrs", nid):
            return None
        dlg = LogDialog(self.db, self.writer, nid, parent=self, notify=self.status_msg.setText, readonly_reason=self.readonly_reason, kind="ncr")
        dlg.exec()
        if dlg.changed:
            self.refresh()
        return dlg
