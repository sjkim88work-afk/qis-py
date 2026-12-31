"""이슈 — 목록 (v6.1 renderIssue 와 같은 칸 · 거르기 · 순서 · 윗줄 숫자).

칸의 글 · 색 · 늦은 줄 · 상태는 qis/domain/issue.py 가 만든다 (v6.1 과 같은 결과 — tests/test_issue_list_golden.py).
윗줄 네 칸을 누르면 v6 과 같이 거르기가 바뀐다 (열린 이슈 · 분류 대기 · 긴급 · 특별특성 켜고 끄기 · 이번 달 종결).
'+ 이슈 등록' · 줄을 두 번 누르면 상세 창 (기록 · 처리 방향 · 종결 · 다시 열기 · 삭제) — qis/ui/pages/issue_form.py.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTableView,
                               QVBoxLayout, QWidget)

from ...i18n import on, tr
from ...domain import Db
from ...domain import issue as I
from ..colfit import fit_columns
from ..rowfit import fit_rows
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..theme import T
from ..flow import FlowRow
from .. import theme
from ..widgets import add_title, Combo, list_panel, NoteLabel, page, toolbar
from .defects import ID_ROLE, SORT_ROLE, SortProxy

C_NO, C_TITLE, C_AT, C_URG, C_ST, C_LOGS, C_FOL, C_OWNER, C_AGE = range(len(I.HEAD))
LATE_BG = QColor(T["red_bg"])
KPI_COL = {"bad": T["red"], "warn": T["warn"]}


def cell_html(lines, bold_first: bool = False) -> str:
    out = []
    for k, ln in enumerate(lines):
        bits = [(muted(t) if cls == "dim" else badge(t, cls) if cls else (f"<b>{escape(t)}</b>" if bold_first and k == 0 else escape(t)))
                for t, cls in ln if t.strip()]
        if bits:
            out.append(" ".join(bits))
    return "<br>".join(out)


class IssueModel(QAbstractTableModel):
    def __init__(self, db: Db):
        super().__init__()
        self.db = db
        self.rows: list[dict] = []
        self.cells: list[dict] = []

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.cells = [I.cells(self.db, i) for i in rows]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(I.HEAD)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        return tr(I.HEAD[section]) if orientation == Qt.Horizontal and role == Qt.DisplayRole else None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        row, i = self.cells[r], self.rows[r]
        if role == HTML_ROLE:
            return cell_html(row["cells"][c], bold_first=c in (C_NO, C_TITLE))
        if role == SORT_ROLE:
            if c == C_LOGS:
                return len(I.logs_live(i))
            if c == C_AT:
                return str(i.get("at") or "")
            return I.cell_text(row["cells"][c])
        if role == ID_ROLE:
            return i.get("id")
        if role == Qt.BackgroundRole and row["late"]:
            return LATE_BG
        if role == Qt.ToolTipRole:
            if c == C_FOL:
                of = I.open_follow(self.db, i)
                return "\n".join(["진행 중인 후속 건"] + of) if of else None
            if row["late"] and c == C_NO:
                return "2일 넘게 처리 방향 미정"
        if role == Qt.TextAlignmentRole:
            return int((Qt.AlignRight if c == C_LOGS else Qt.AlignLeft) | Qt.AlignTop)
        return None


class Kpi(QFrame):
    """윗줄 한 칸 (누르면 거르기). compact: 새 스타일에서 숫자를 왼쪽, 이름 · 설명을 오른쪽 두 줄로 놓아 낮게 (목록 화면 — 표가 보일 높이를 남김)."""

    def __init__(self, on_click, compact: bool = False):
        super().__init__(objectName="kpi")
        self.setCursor(Qt.PointingHandCursor)
        self.l, self.v, self.s = QLabel(objectName="muted"), QLabel(), QLabel(objectName="muted")
        self.s.setWordWrap(True)
        self.l.setWordWrap(on())
        v = QVBoxLayout()
        v.setSpacing(2)
        if compact and theme.CURRENT[0] == "new":
            h = QHBoxLayout(self)
            h.setContentsMargins(14, 8, 12, 8)
            h.setSpacing(12)
            h.addWidget(self.v, 0, Qt.AlignVCenter)
            h.addLayout(v, 1)
            words = (self.l, self.s)
        else:
            self.setLayout(v)
            v.setContentsMargins(12, 8, 12, 8)
            words = (self.l, self.v, self.s)
        for w in words:
            v.addWidget(w)
        self.on_click = on_click

    def set(self, k: dict) -> None:
        self.l.setText(k["l"])
        self.v.setText(f"<b style='font-size:{T['kpi_num']}px;color:{KPI_COL.get(k['cls'], T['ink'])}'>{k['v']}</b>")
        self.s.setText(k["s"])

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.on_click()


class IssuePage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = ""):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = FlowRow()                 # 좁으면 줄바꿈 (v6 .row flex-wrap)
        add_title(top, "이슈")
        top.addWidget(QLabel("원인 · 처리 방향이 아직 정해지지 않은 이상 건. 일상 불량은 불량 관리에서 바로 등록합니다.", objectName="muted"))
        top.addStretch(1)
        self.count = QLabel(objectName="muted")
        top.addWidget(self.count)
        self.add_btn = QPushButton("+ 이슈 등록", objectName="primary")
        self.add_btn.setEnabled(writer is not None)
        self.add_btn.clicked.connect(self.new_issue)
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
        for val, lab in I.STATUS_OPTS:
            self.status.addItem(lab, val)
        self.src = Combo()
        self.src.addItem("발견 위치 전체", "")
        for x in db.settings.get("sources") or []:
            self.src.addItem(str(x), x)
        self.hot = QCheckBox("긴급 · 특별특성만")
        self.q = QLineEdit(placeholderText="번호 · 제목 · 품목 · 기록 내용")
        self.q.setMinimumWidth(240)
        self.q.setMaximumWidth(420)
        for wdg in (self.status, self.src):
            bh.addWidget(wdg)
            wdg.currentIndexChanged.connect(lambda _: self.refresh())
        bh.addWidget(self.hot)
        self.hot.toggled.connect(lambda _: self.refresh())
        bh.addStretch(1)
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(self.refresh)
        self.q.textChanged.connect(lambda _: self._deb.start())
        bh.addWidget(self.q)
        pv.addWidget(bar)
        self.model = IssueModel(db)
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
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setStretchLastSection(True)
        self.table.doubleClicked.connect(lambda ix: self.open_issue(ix.data(ID_ROLE)))
        pv.addWidget(self.table, 1)
        self.empty = QLabel(I.EMPTY, objectName="muted", alignment=Qt.AlignCenter)
        pv.addWidget(self.empty)
        v.addWidget(box, 1)
        self.refresh()

    def current_filter(self) -> I.IssueFilter:
        return I.IssueFilter(status=self.status.currentData() or "", src=self.src.currentData() or "", hot=self.hot.isChecked(), q=self.q.text())

    def set_filter(self, status: str | None = None, hot: bool | None = None) -> None:
        for wdg in (self.status, self.hot):
            wdg.blockSignals(True)
        if status is not None:
            self.status.setCurrentIndex(max(0, self.status.findData(status)))
        if hot is not None:
            self.hot.setChecked(hot)
        for wdg in (self.status, self.hot):
            wdg.blockSignals(False)
        self.refresh()

    def kpi_go(self, n: int) -> None:
        """v6 윗줄 칸의 onclick 과 같음."""
        go = I.kpis(self.db)[n]["go"]
        self.set_filter(status=go["status"], hot=(not self.hot.isChecked()) if go.get("hot") == "toggle" else None)

    def refresh(self) -> None:
        for k, w in zip(I.kpis(self.db), self.kpis):
            w.set(k)
        rows = I.filter_issues(self.db, self.current_filter())
        self.model.set_rows(rows)
        fit_columns(self.table, C_TITLE, ((C_TITLE, 360),), ((C_TITLE, 220),))   # 제목 220 ~ 360, 남는 너비도 제목 (마감 2)
        fit_rows(self.table)
        self.empty.setVisible(not rows)
        self.count.setText(f"{len(rows)}/{len(self.db.c['issues'])}건")

    # ---- 창 ----
    def new_issue(self):
        """이슈 등록 (v6 editIssue()) — '저장하고 기록 · 분류로'면 저장 뒤 상세 창을 엶."""
        from .issue_form import IssueFormDialog
        if self.writer is None:
            return None
        dlg = IssueFormDialog(self.db, self.writer, None, parent=self, notify=self.status_msg.setText)
        dlg.exec()
        if dlg.saved_id:
            self.refresh()
            if dlg.open_after:
                self.open_issue(dlg.saved_id)
        return dlg

    def open_issue(self, iid: str | None):
        from .issue_form import open_issue
        if not iid:
            return None
        dlg = open_issue(self, self.db, self.writer, iid, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        if dlg is not None and dlg.changed:
            self.refresh()
        return dlg
