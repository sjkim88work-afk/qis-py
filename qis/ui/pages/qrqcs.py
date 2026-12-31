"""신속대응 — 목록 (v6.1 renderQrqc 와 같은 칸 · 거르기 · 순서 · 윗줄 숫자, 회의록 복사).

칸의 글 · 상태 · 늦은 줄은 qis/domain/qrqc.py 가 만든다 (v6.1 과 같은 결과 — tests/test_qrqc_golden.py).
윗줄 네 칸을 누르면 v6 과 같이 거르기가 바뀐다. 줄을 두 번 누르면 상세 창, Exit Criteria 칸을 두 번 누르면 그 항목을 연 상세 창.
'+ 신속대응 등록' 과 상세 창은 qis/ui/pages/qrqc_form.py.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTableView, QVBoxLayout, QWidget

from ...i18n import tr
from ...domain import Db
from ...domain import qrqc as Q
from ..colfit import fit_columns
from ..rowfit import fit_rows
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..flow import FlowRow
from ..widgets import add_title, Combo, list_panel, NoteLabel, page, toolbar
from ..theme import T
from .defects import ID_ROLE, SORT_ROLE, SortProxy
from .issues import Kpi

C_OV, C_NO, C_DATE, C_PART, C_LINE, C_ISSUE = range(6)
C_CRIT0 = 6
C_OWNER, C_ACTION, C_FC = C_CRIT0 + len(Q.QQ_CRIT), C_CRIT0 + len(Q.QQ_CRIT) + 1, C_CRIT0 + len(Q.QQ_CRIT) + 2
LATE_BG = QColor(T["red_bg"])
_RED = T["red"]


def _nl(t: str) -> str:
    return "<br>".join(escape(x) for x in str(t or "").split("\n"))


def cell_html(row: dict, c: int) -> str:
    if c == C_OV:
        return badge(Q.qq_sn(row["ov"]), Q.QQ_SCLS[row["ov"]])
    if c == C_NO:
        return f"<b>{escape(row['no'])}</b>" + ("<br>" + badge("재발", "bad") if row["recur"] else "") + (
            "<br>" + muted(row["rca"]) if row["rca"] else "")
    if c == C_DATE:
        return escape(row["date"])
    if c == C_PART:
        return f"<b>{escape(row['part'])}</b>" + (("<br>" + muted(row["sub"])) if row["sub"] else "")
    if c == C_LINE:
        return escape(row["line"])
    if c == C_ISSUE:
        return _nl(row["issue"])
    if C_CRIT0 <= c < C_OWNER:
        x = row["cells"][c - C_CRIT0]
        d = escape(x["date"])
        return badge(Q.qq_sn(x["s"]), Q.QQ_SCLS[x["s"]]) + "<br>" + (f"<span style='color:{_RED};font-size:12px'>{d}</span>" if x["late"] else muted(x["date"]))
    if c == C_OWNER:
        return escape(row["owner"]) + (("<br>" + muted(row["dept"])) if row["dept"] else "")
    if c == C_ACTION:
        return _nl(row["action"]) + ((("<br>" if row["action"] else "") + muted(f"기록 {row['logs']}건")) if row["logs"] else "")
    return escape(row["fc"])


class QrqcModel(QAbstractTableModel):
    def __init__(self, db: Db):
        super().__init__()
        self.db = db
        self.rows: list[dict] = []
        self.cells: list[dict] = []

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.cells = [Q.row(self.db, r) for r in rows]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(Q.HEAD)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr(Q.HEAD[section])
        if orientation == Qt.Horizontal and role == Qt.ToolTipRole and C_CRIT0 <= section < C_OWNER:
            c = Q.QQ_CRIT[section - C_CRIT0]
            return tr(c["g"]) + " " + tr(c["l"])
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        row, rec = self.cells[r], self.rows[r]
        if role == HTML_ROLE:
            return cell_html(row, c)
        if role == SORT_ROLE:
            if c == C_OV:
                return {"R": 0, "Y": 1, "G": 2}[row["ov"]]
            if C_CRIT0 <= c < C_OWNER:
                return "RYGN".index(row["cells"][c - C_CRIT0]["s"][0])
            if c == C_ACTION:
                return row["logs"]
            return str(rec.get({C_NO: "no", C_DATE: "date", C_PART: "part", C_LINE: "line", C_ISSUE: "issue", C_OWNER: "owner",
                                C_FC: "fc"}.get(c, "")) or "")
        if role == ID_ROLE:
            return rec.get("id")
        if role == Qt.BackgroundRole and row["late"]:
            return LATE_BG
        if role == Qt.ToolTipRole:
            if c == C_OV:
                return row["ov_tip"]
            if C_CRIT0 <= c < C_OWNER:
                return row["cells"][c - C_CRIT0]["tip"]
        if role == Qt.TextAlignmentRole:
            return int((Qt.AlignHCenter if C_CRIT0 <= c < C_OWNER or c == C_OV else Qt.AlignLeft) | Qt.AlignTop)
        return None


class QrqcPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = ""):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = FlowRow()                 # 좁으면 줄바꿈 (v6 .row flex-wrap)
        add_title(top, "신속대응")
        top.addWidget(QLabel("공정품질 신속대응회의(QRQC) 추적표 — Exit Criteria 9개 항목을 24시간부터 14일까지 추적", objectName="muted"))
        top.addStretch(1)
        self.count = QLabel(objectName="muted")
        top.addWidget(self.count)
        self.min_btn = QPushButton("회의록 복사")
        self.min_btn.clicked.connect(self.copy_minutes)
        top.addWidget(self.min_btn)
        self.add_btn = QPushButton("+ 신속대응 등록", objectName="primary")
        self.add_btn.setEnabled(writer is not None)
        self.add_btn.clicked.connect(self.new_qrqc)
        top.addWidget(self.add_btn)
        v.addLayout(top)
        self.status_msg = NoteLabel()
        v.addWidget(self.status_msg)
        kr = QHBoxLayout()
        self.kpis = [Kpi(lambda n=n: self.kpi_go(n), compact=True) for n in range(4)]
        for k in self.kpis:
            kr.addWidget(k, 1)
        v.addLayout(kr)
        box, pv = list_panel()
        bar, bh = toolbar()
        self.status = Combo()
        for val, lab in Q.STATUS_OPTS:
            self.status.addItem(lab, val)
        self.ov = Combo()
        for val, lab in Q.OV_OPTS:
            self.ov.addItem(lab, val)
        for wdg in (self.status, self.ov):
            bh.addWidget(wdg)
            wdg.currentIndexChanged.connect(lambda _: self.refresh())
        bh.addWidget(QLabel(" &nbsp; ".join(f"{badge(Q.qq_sn(s), Q.QQ_SCLS[s])} {Q.QQ_SL[s]}" for s in Q.QQ_ST) + " · 계획일을 넘긴 미완료 항목은 R",
                            objectName="muted"))
        bh.addStretch(1)
        self.q = QLineEdit(placeholderText="번호 · 품명 · 품번 · 담당 · 기록 내용")
        self.q.setMinimumWidth(240)
        self.q.setMaximumWidth(420)
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(self.refresh)
        self.q.textChanged.connect(lambda _: self._deb.start())
        bh.addWidget(self.q)
        pv.addWidget(bar)
        self.model = QrqcModel(db)
        self.proxy = SortProxy()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setItemDelegate(HtmlDelegate(self.table))
        self.table.setSortingEnabled(True)
        hh0 = self.table.horizontalHeader()
        hh0.setSortIndicatorShown(True)                 # 어느 열로 정렬했는지 보임 (2026-12-31 사용성 점검)
        hh0.setSortIndicatorClearable(True)             # 세 번째 누르면 처음 순서로
        hh0.setSortIndicator(-1, Qt.AscendingOrder)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        self.table.setVerticalScrollMode(QTableView.ScrollPerPixel)
        self.table.doubleClicked.connect(self._dbl)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setStretchLastSection(True)
        pv.addWidget(self.table, 1)
        self.empty = QLabel(objectName="muted", alignment=Qt.AlignCenter)
        pv.addWidget(self.empty)
        v.addWidget(box, 1)
        self.refresh()

    def current_filter(self) -> Q.QqFilter:
        return Q.QqFilter(status=self.status.currentData() or "", ov=self.ov.currentData() or "", q=self.q.text())

    def set_filter(self, status: str, ov: str) -> None:
        for wdg in (self.status, self.ov):
            wdg.blockSignals(True)
        self.status.setCurrentIndex(max(0, self.status.findData(status)))
        self.ov.setCurrentIndex(max(0, self.ov.findData(ov)))
        for wdg in (self.status, self.ov):
            wdg.blockSignals(False)
        self.refresh()

    def kpi_go(self, n: int) -> None:
        go = Q.kpis(self.db)[n]["go"]
        self.set_filter(go["status"], go["ov"])

    def order(self) -> list[str]:
        """보이는 순서 (상세 창의 ▲ 이전 · ▼ 다음)."""
        return [self.proxy.index(r, 0).data(ID_ROLE) for r in range(self.proxy.rowCount())]

    def refresh(self) -> None:
        for k, w in zip(Q.kpis(self.db), self.kpis):
            w.set(k)
        rows = Q.filter_qrqcs(self.db, self.current_filter())
        self.model.set_rows(rows)
        fit_columns(self.table, C_ISSUE, ((C_ISSUE, 260), (C_ACTION, 220)), ((C_ISSUE, 160), (C_ACTION, 160)))   # 남는 너비는 문제내용 (마감 2)
        fit_rows(self.table)
        self.empty.setText(Q.empty_text(self.db, self.writer is None))
        self.empty.setVisible(not rows)
        self.count.setText(f"{len(rows)}/{len(self.db.c['qrqcs'])}건")

    def copy_minutes(self) -> str:
        """회의록 — 진행 현황 · 신규 · R 항목 · 오늘 남긴 기록 (v6 qqMinutes)."""
        t = Q.minutes(self.db)
        QGuiApplication.clipboard().setText(t)
        self.status_msg.setText("회의록을 복사했습니다 — 메일이나 메신저에 붙여 넣으세요")
        return t

    def _dbl(self, ix) -> None:
        c = ix.column()
        self.open_qrqc(ix.data(ID_ROLE), Q.QQ_CRIT[c - C_CRIT0]["k"] if C_CRIT0 <= c < C_OWNER else "")

    def new_qrqc(self):
        """신속대응 등록 (v6 editQrqc()) — 저장하면 상세 창 (v6 qqOpen)."""
        from .qrqc_form import QrqcFormDialog
        if self.writer is None:
            return None
        dlg = QrqcFormDialog(self.db, self.writer, None, parent=self, notify=self.status_msg.setText)
        dlg.exec()
        if dlg.saved_any:
            self.refresh()
        if dlg.saved_id:
            self.open_qrqc(dlg.saved_id)
        return dlg

    def open_qrqc(self, rid: str | None, k: str = ""):
        from .qrqc_form import open_qrqc
        if not rid:
            return None
        dlg = open_qrqc(self, self.db, self.writer, rid, notify=self.status_msg.setText, readonly_reason=self.readonly_reason, crit=k,
                        order=self.order)
        if dlg is not None and dlg.changed:
            self.refresh()
        return dlg
