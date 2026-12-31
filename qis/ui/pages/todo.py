"""진행 현황 위의 '오늘 챙길 일' — 협력사 F/U 에 없는 것 (이슈 · 신속대응 · 정기검사 · RCA · 사내 대책 · 비용 · PPM).

줄은 qis/domain/dash.py today_items 가 만들고 (v6.1 대시보드의 할 일과 같은 규칙), 누르면 하는 일은 화면의 run (qis/ui/acts.py).
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout,
                               QWidget)

from ...domain import dash as D
from ...domain import followup as FU
from ..rich import HTML_ROLE, HtmlDelegate, badge
from ..theme import T

ROWS_MAX = 5          # 이보다 많으면 표 안에서 내려 봄 (아래 목록이 밀려나지 않게)


def _link(t: str, i: int) -> str:
    return f"<a href='{i}' style='color:{T['ink']};text-decoration:underline'>{escape(t)}</a>"


class TodoBox(QFrame):
    def __init__(self, host):
        """host: 화면 (ActRunner — db · ro · run)."""
        super().__init__(objectName="panel")
        self.host, self.rows = host, []
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(12, 8, 12, 8)
        # 처음에는 접어 둠 (2026-12-31 사용성 점검: 펼친 상자가 내부 탭의 표를 1~4줄로 줄였음). 제목을 누르면 펼침
        self.fold = QToolButton(checkable=True, checked=False, autoRaise=True, arrowType=Qt.RightArrow)
        self.fold.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.fold.setStyleSheet("QToolButton{font-weight:600;font-size:14px;border:0}")
        self.fold.toggled.connect(self._fold)
        head.addWidget(self.fold)
        head.addWidget(QLabel("누르면 펼칩니다 · 협력사 탭에 없는 것만 보입니다", objectName="muted"))
        head.addStretch(1)
        v.addLayout(head)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["구분", "대상", "내용", ""])
        self.table.setItemDelegateForColumn(0, HtmlDelegate(self.table))
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        v.addWidget(self.table)
        self.table.setVisible(False)

    def _fold(self, on: bool) -> None:
        self.fold.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.table.setVisible(on)

    def refresh(self) -> None:
        db = self.host.db
        rows = self.rows = D.today_items(db, self.host.ro, skip={r.id for r in FU.rows(db)})
        self.setVisible(bool(rows))
        self.fold.setText(f"오늘 챙길 일 {len(rows)}건")
        self.table.setRowCount(0)
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            it = QTableWidgetItem()
            it.setData(HTML_ROLE, badge(r.kind["t"], r.kind["cls"]) if r.kind else "")
            if r.kind and r.kind.get("title"):
                it.setToolTip(r.kind["title"])
            self.table.setItem(i, 0, it)
            if r.who:
                lab = QLabel(_link(r.who["t"], 0) if r.who["go"] else f"<b>{escape(r.who['t'])}</b>", textFormat=Qt.RichText)
                lab.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                lab.setContentsMargins(4, 0, 4, 0)
                lab.linkActivated.connect(lambda _, a=r.who["go"]: self.host.run(a))
                self.table.setCellWidget(i, 1, lab)
            txt = escape(r.text)
            for n, lk in enumerate(r.links):
                txt = txt.replace(escape(lk["t"]), _link(lk["t"], n), 1)
            tl = QLabel(txt, textFormat=Qt.RichText)
            tl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            tl.setContentsMargins(4, 0, 4, 0)
            tl.setToolTip(r.text)
            tl.linkActivated.connect(lambda h, rr=r: self.host.run(rr.links[int(h)]["go"]))
            self.table.setCellWidget(i, 2, tl)
            if r.btns:
                bw = QWidget()
                bl = QHBoxLayout(bw)
                bl.setContentsMargins(2, 0, 2, 0)
                for b in r.btns:
                    pb = QPushButton(b["t"])
                    pb.clicked.connect(lambda _=False, a=b["go"]: self.host.run(a))
                    pb.setEnabled(not self.host.ro)
                    bl.addWidget(pb)
                self.table.setCellWidget(i, 3, bw)
                bw.ensurePolished()             # 스타일을 먼저 입혀야 아래 열 너비가 단추 글자를 다 담음
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(1, min(max(self.table.columnWidth(1), 160), 320))
        self.table.resizeRowsToContents()
        n = min(len(rows), ROWS_MAX)
        self.table.setFixedHeight(self.table.horizontalHeader().height() + 2 + sum(self.table.rowHeight(i) for i in range(n)))
