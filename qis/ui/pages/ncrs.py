"""NCR / 8D — 목록 (v6.1 과 같은 칸 · 거르기 · 순서 · 표시).

칸의 글 · 색 · 지연 줄 · 단계는 qis/domain/ncr_list.py 가 만든다 (v6.1 과 같은 결과 — tests/test_ncr_list_golden.py).
두 번 누르면 보기 전용 상세(단계 막대 · 발행 정보 · 연결 불량). 상태 칸을 누르면 진행 기록 창 (바로 저장).
아직 없는 것: NCR 발행 · 수정 창, 목록의 빠른 단추(통보 완료 · 회신 접수 · 재회신 접수 · 독촉), 인쇄 — 다음 단계.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QTableView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ...domain import Db, rules as R
from ...domain import ncr_list as N
from ...domain.js import locale_num, num, or_
from ...domain.progress import sup_name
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


class NcrDetail(QDialog):
    """NCR 상세 (보기 전용) — 단계 막대 · 발행 정보 · 회신 · 검증 · 연결 불량. 수정 창은 다음 단계에서 만든다."""

    FIELDS = [("NCR 번호", "no"), ("발행일", "issueDate"), ("담당자", "owner"), ("품번", "partNo"), ("품명", "partName"), ("제목", "title"),
              ("발행 근거", "basis"), ("재발 — 이전 NCR", "repeatOf"), ("요구 회신 유형", "reqType"), ("현장 감사", "siteAudit"),
              ("통보일", "notifyDate"), ("통보 방법", "notifyMethod"), ("대책 요청일", "requestDate"), ("회신 기한", "dueDate"),
              ("봉쇄 회신 기한", "d3Due"), ("봉쇄 회신일", "d3Date"), ("클린 포인트", "cleanPoint"), ("대책서 회신일", "replyDate"),
              ("대책 타당성", "validity"), ("대책 승인일", "approvedDate"), ("유효성 기한", "verifyDue"), ("유효성 검증일", "verifyDate"),
              ("검증 결과", "verifyResult")]

    def __init__(self, db: Db, nid: str, parent=None, open_log=None):
        super().__init__(parent)
        self.db, self.nid = db, nid
        n = db.by_id("ncrs", nid) or {}
        self.setWindowTitle(f"NCR 상세 (보기 전용) — {n.get('no') or ''}")
        self.resize(900, 720)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("보기 전용 — NCR 발행 · 수정은 아직 v6.1 에서 합니다 (다음 단계에서 만듭니다).", objectName="muted"))
        st = R.ncr_status(n)
        self.head = QLabel(f"<b>{escape(str(n.get('no') or ''))}</b> &nbsp;{badge(st, N.ST_CLS.get(st, 'mut'))} &nbsp;"
                           f"{escape(sup_name(db, n.get('supplierId')) or '-')}")
        v.addWidget(self.head)
        # 단계 막대 (v6 ncrTrack)
        r = N.ncr_steps(db, n)
        self.steps = r["S"]
        track = QGridLayout()
        self.step_labels: list[QLabel] = []
        for i, x in enumerate(self.steps):
            color = "#B42318" if x["late"] else "#007A78" if x["state"] == "cur" else "#1F2733" if x["state"] == "past" else "#8A93A3"
            weight = "600" if x["state"] == "cur" or x["late"] else "400"
            lab = QLabel(f"<div style='color:{color};font-weight:{weight}'>{'✓ ' if x['state'] == 'past' else ''}{escape(x['l'])}<br>"
                         f"<span style='font-size:12px'>{escape(N.step_text(db, x))}</span></div>")
            lab.setAlignment(Qt.AlignCenter)
            lab.setStyleSheet("border:1px solid #D9DEE7;padding:6px;" + ("background:#F4F6F9;" if x.get("skip") else ""))
            track.addWidget(lab, 0, i)
            self.step_labels.append(lab)
        v.addLayout(track)
        form = QFormLayout()
        self.values: dict[str, str] = {}
        for lab, key in self.FIELDS:
            val = n.get(key)
            if val in (None, ""):
                continue
            self.values[key] = str(val)
            w = QLabel(escape(str(val)))
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
            w.setWordWrap(True)
            form.addRow(lab, w)
        cd = R.ncr_close_date(n)
        if cd:
            form.addRow("종결일", QLabel(cd))
        v.addLayout(form)
        ds = [d for d in (db.by_id("defects", i) for i in n.get("defectIds") or []) if d]
        v.addWidget(QLabel(f"연결 불량 {len(ds)}건", objectName="muted"))
        self.links = QTableWidget(len(ds), 6)
        self.links.setHorizontalHeaderLabels(["발생일", "부품", "차종", "유형", "수량", "심각도"])
        self.links.verticalHeader().hide()
        self.links.setEditTriggers(QTableWidget.NoEditTriggers)
        for i, d in enumerate(ds):
            sv = R.sev_of(db, d)
            for c, val in enumerate([d.get("date"), or_(d.get("partNo"), d.get("partName"), ""), d.get("model"), d.get("type"),
                                     locale_num(num(d.get("qty"))), f"{sv['grade']} {sv['score']}"]):
                self.links.setItem(i, c, QTableWidgetItem(str(or_(val, ""))))
        self.links.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.links.setMaximumHeight(170)
        v.addWidget(self.links)
        v.addStretch(1)
        row = QHBoxLayout()
        self.log_btn = QPushButton(f"진행 기록 {len(n.get('logs') or []) or ''}".strip())
        self.log_btn.setVisible(open_log is not None)
        if open_log is not None:
            self.log_btn.clicked.connect(lambda: open_log(nid))
        row.addWidget(self.log_btn)
        row.addStretch(1)
        close = QPushButton("닫기")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        v.addLayout(row)


class NcrPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = ""):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = QHBoxLayout()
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
        self.table.doubleClicked.connect(lambda ix: self.open_detail(ix.data(ID_ROLE)))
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

    def open_detail(self, nid: str):
        if not self.db.by_id("ncrs", nid):
            return None
        dlg = NcrDetail(self.db, nid, self, open_log=self.open_log)
        dlg.exec()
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
