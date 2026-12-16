"""협력사 품질 (6단계-다1) — v6.1 renderSup · rcvOverview · supDetail · contactCard.

- 기간 (처음은 올해 1월 1일 ~ 오늘, 화면을 옮겨도 유지 — v6 state.supFrom · supTo) · 등급 기준 도움말.
- 협력사별 품질 현황 (접고 펼침 · 제목 줄을 누르면 정렬, 다시 누르면 반대 — v6 msClick) · 협력사 이름을 누르면 품질 이력 카드.
- 월별 입고수량 현황 (처음은 접힘 · 연도 · 정렬). 칸을 눌러 고치는 것은 6단계-다2.
- 품질 이력 카드: 연락처 (종료된 사람 빼고) · 불량 유형 파레토 · 최근 12개월 불량수량 · 불량 이력 · NCR 이력.
  '연락처 · 변경 이력' 단추 → 연락처 카드 (종료된 사람 포함 · 최근 변경 이력 30건).
글 · 숫자 · 순서는 qis/domain/sup.py 가 만든다 (v6.1 과 같음 — tests/test_sup_golden.py). 읽기만 함 (qis.db 에 쓰지 않음).
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QScrollArea, QTableWidget,
                               QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import sup as SU
from ...domain.js import js_str, locale_num
from ..fit import fit_dialog
from ..flow import FlowRow
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..widgets import page, panel, toolbar
from .dashboard import Chart
from .defects import DateBox

ID_ROLE = Qt.UserRole + 2


def _arrow(on: bool, d: int) -> str:
    return ("▲" if d > 0 else "▼") if on else "↕"


def _table(cols: int) -> QTableWidget:
    t = QTableWidget(0, cols)
    t.setItemDelegate(HtmlDelegate(t))
    t.setShowGrid(False)
    t.setWordWrap(False)
    t.verticalHeader().hide()
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setVerticalScrollMode(QTableWidget.ScrollPerPixel)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    t.horizontalHeader().setStretchLastSection(True)
    t.horizontalHeader().setHighlightSections(False)
    return t


def _item(html: str, right: bool = False, rid=None) -> QTableWidgetItem:
    it = QTableWidgetItem()
    it.setData(HTML_ROLE, f"<p align='right' style='margin:0'>{html}</p>" if right and html else html)   # 숫자 칸은 오른쪽 맞춤
    it.setData(Qt.DisplayRole, "")
    if rid is not None:
        it.setData(ID_ROLE, rid)
    it.setTextAlignment((Qt.AlignRight if right else Qt.AlignLeft) | Qt.AlignVCenter)
    return it


def _fit(t: QTableWidget, wmax: int = 260) -> None:
    t.resizeColumnsToContents()
    for c in range(t.columnCount()):
        t.setColumnWidth(c, min(t.columnWidth(c), wmax))
    t.resizeRowsToContents()


def _fold(text: str, on: bool) -> QToolButton:
    b = QToolButton(checkable=True, autoRaise=True)
    b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    b.setStyleSheet("QToolButton{font-weight:600;font-size:13px;border:0}")
    b.setText(text)
    b.setChecked(on)
    b.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
    return b


def cell_html(c: dict) -> str:
    """sup.cells 의 한 칸 → HTML (배지 · 이름 옆 코드)."""
    h = badge(c["t"], c["cls"]) if c["cls"] else escape(c["t"])
    return h + (" " + muted(c["sub"]) if c.get("sub") else "")


def fill_contacts(t: QTableWidget, rows: list[dict]) -> None:
    """연락처 표 (v6 contactTable) — 종료된 사람은 흐리게 · '… 종료' 표시."""
    t.setRowCount(len(rows))
    for r, c in enumerate(rows):
        dim = (lambda h: f"<span style='color:#9AA3AF'>{h}</span>") if c["ended"] else (lambda h: h)
        name = f"<b>{escape(c['name'])}</b>" + (" " + badge(c["ended"], "mut") if c["ended"] else "")
        tel = (lambda v, h: f"<a href='{escape(h)}'>{escape(v)}</a>" if v else "")
        vals = [escape(c["role"]), name, escape(c["dept"]), tel(c["phone"], c["tel"]), tel(c["mobile"], c["tel2"]),
                tel(c["email"], c["mail"]), escape(c["note"])]
        for k, v in enumerate(vals):
            t.setItem(r, k, _item(dim(v)))
    _fit(t)


class ContactDialog(QDialog):
    """연락처 카드 (v6 contactCard) — 모든 연락처 (종료 포함) · 최근 변경 이력 30건. '수정' 은 기준정보 (6단계-마)."""

    def __init__(self, db: Db, sid, parent=None):
        super().__init__(parent)
        o = SU.contact_card(db, sid)
        self.card = o
        self.setWindowTitle(o["title"])
        fit_dialog(self, 820, 520, "sup_contact")
        v = QVBoxLayout(self)
        if o["contacts"]:
            self.table = _table(len(SU.C_HEAD))
            self.table.setHorizontalHeaderLabels(SU.C_HEAD)
            fill_contacts(self.table, o["contacts"])
            v.addWidget(self.table, 1)
        else:
            self.table = None
            v.addWidget(QLabel("등록된 연락처 없음", objectName="muted"))
        v.addWidget(QLabel("<b>최근 변경 이력</b>"))
        if o["log"]:
            html = "".join(f"<li>{muted(x['at'])} {escape(x['text'])}" + (f" {muted('— ' + x['reason'])}" if x["reason"] else "") + "</li>"
                           for x in o["log"])
            self.log = QLabel(f"<ul style='margin:0'>{html}</ul>", wordWrap=True)
        else:
            self.log = QLabel("이력 없음", objectName="muted")
        sc = QScrollArea(widgetResizable=True)
        sc.setWidget(self.log)
        v.addWidget(sc, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        c = QPushButton("닫기", objectName="primary")
        c.clicked.connect(self.accept)
        bar.addWidget(c)
        v.addLayout(bar)


class DetailDialog(QDialog):
    """협력사 품질 이력 카드 (v6 supDetail)."""

    def __init__(self, db: Db, sid, frm: str, to: str, parent=None):
        super().__init__(parent)
        self.db, self.sid = db, sid
        o = SU.detail(db, sid, frm, to)
        self.card = o
        self.setWindowTitle(o["title"])
        fit_dialog(self, 1000, 860, "sup_detail")
        outer = QVBoxLayout(self)
        sc = QScrollArea(widgetResizable=True)
        body = QWidget()
        v = QVBoxLayout(body)
        sc.setWidget(body)
        outer.addWidget(sc, 1)
        v.addWidget(QLabel(escape(o["help"]), objectName="muted"))
        if o["contacts"]:
            self.contacts = _table(len(SU.C_HEAD))
            self.contacts.setHorizontalHeaderLabels(SU.C_HEAD)
            fill_contacts(self.contacts, o["contacts"])
            self.contacts.setFixedHeight(min(200, 34 + 30 * len(o["contacts"])))
            v.addWidget(self.contacts)
        else:
            self.contacts = None
            v.addWidget(QLabel("등록된 연락처 없음", objectName="muted"))
        ch = QHBoxLayout()
        self.charts = [Chart({"kind": "pareto", "map": o["types"], "unit": "개"})]
        if o["labels"]:              # 기간 끝을 비우면 v6 은 'NaN' 달이 나옴 — 여기서는 그리지 않음
            self.charts.append(Chart({"kind": "bar", "labels": o["labels"],
                                      "series": [{"name": "불량수량", "values": o["values"], "color": "#007A78"}]}))
        for c in self.charts:
            ch.addWidget(c, 1)
        v.addLayout(ch)
        v.addWidget(QLabel(f"<b>{escape(o['def_sec'])}</b>"))
        self.defects = _table(6)
        self.defects.setHorizontalHeaderLabels(["발생일", "부품", "유형", "수량", "처리", "NCR"])
        self.defects.setRowCount(len(o["defects"]))
        for r, d in enumerate(o["defects"]):
            for k, val in enumerate(d["cells"]):
                self.defects.setItem(r, k, _item(escape(val), right=k == 3, rid=d["id"]))
        _fit(self.defects)
        self.defects.setMinimumHeight(240)
        v.addWidget(self.defects)
        v.addWidget(QLabel(f"<b>{escape(o['ncr_sec'])}</b>"))
        self.ncrs = _table(4)
        self.ncrs.horizontalHeader().hide()
        self.ncrs.setRowCount(len(o["ncrs"]))
        for r, n in enumerate(o["ncrs"]):
            for k, val in enumerate(n["cells"]):
                self.ncrs.setItem(r, k, _item(escape(val), rid=n["id"]))
            self.ncrs.setItem(r, 3, _item(badge(n["st"], n["cls"]), rid=n["id"]))
        _fit(self.ncrs, 420)
        self.ncrs.setMinimumHeight(200)
        v.addWidget(self.ncrs)
        bar = QHBoxLayout()
        self.contact_btn = QPushButton("연락처 · 변경 이력")
        self.contact_btn.clicked.connect(self.open_contacts)
        bar.addWidget(self.contact_btn)
        bar.addStretch(1)
        c = QPushButton("닫기", objectName="primary")
        c.clicked.connect(self.accept)
        bar.addWidget(c)
        outer.addLayout(bar)

    def open_contacts(self) -> ContactDialog:
        dlg = ContactDialog(self.db, self.sid, parent=self)
        dlg.exec()
        return dlg


class SupPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = ""):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.f = SU.default_filter(db)
        self.rk, self.rd, self.year = "", 1, ""        # 입고 현황 정렬 · 연도 (v6 msState.rcvq · state.rcvYear)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        box, pv = panel()
        bar, bh = toolbar()
        bh.addWidget(QLabel("기간", objectName="muted"))
        self.d_from, self.d_to = DateBox(), DateBox()
        self.d_from.set_iso(self.f.frm)
        self.d_to.set_iso(self.f.to)
        bh.addWidget(self.d_from)
        bh.addWidget(QLabel("~"))
        bh.addWidget(self.d_to)
        for dbx in (self.d_from, self.d_to):
            dbx.dateChanged.connect(lambda _: self._dates())
        bh.addStretch(1)
        pv.addWidget(bar)
        self.help = QLabel(wordWrap=True, objectName="muted")
        self.help.setContentsMargins(12, 6, 12, 8)
        pv.addWidget(self.help)
        v.addWidget(box)
        # 협력사별 품질 현황
        self.sq_tog = _fold("", True)
        self.sq_tog.toggled.connect(self._sq_toggled)
        v.addWidget(self.sq_tog)
        self.table = _table(len(SU.HEAD))
        self.table.horizontalHeader().sectionClicked.connect(self.sort_by)
        self.table.cellClicked.connect(self._clicked)
        v.addWidget(self.table, 3)
        # 월별 입고수량 현황
        self.rcv_tog = _fold("월별 입고수량 현황 — 가져오기 결과 확인용", False)
        self.rcv_tog.toggled.connect(self._rcv_toggled)
        v.addWidget(self.rcv_tog)
        self.rcv_body = QWidget()
        rv = QVBoxLayout(self.rcv_body)
        rv.setContentsMargins(0, 0, 0, 0)
        yr = FlowRow()
        yr.addWidget(QLabel("<b>연도</b>"))
        self.year_box = QComboBox()
        self.year_box.currentIndexChanged.connect(self._year)
        yr.addWidget(self.year_box)
        yr.addStretch(1)
        rv.addLayout(yr)
        self.rcv = _table(14)
        self.rcv.horizontalHeader().setStretchLastSection(False)
        self.rcv.horizontalHeader().sectionClicked.connect(self.rcv_sort_by)
        rv.addWidget(self.rcv, 1)
        self.rcv_body.setVisible(False)
        v.addWidget(self.rcv_body, 2)
        v.addStretch(0)
        self.refresh()

    # ---- 거르기 ----
    def apply_filter(self, f: dict) -> None:
        """대시보드 '협력사 품질' 단추 (v6 state.supFrom · supTo 를 그 달로 두고 go('sup'))."""
        self.f.frm, self.f.to = f.get("from", self.f.frm), f.get("to", self.f.to)
        for dbx, val in ((self.d_from, self.f.frm), (self.d_to, self.f.to)):
            dbx.blockSignals(True)
            dbx.set_iso(val)
            dbx.blockSignals(False)
        self.refresh()

    def _dates(self) -> None:
        self.f.frm, self.f.to = self.d_from.iso(), self.d_to.iso()
        self.refresh()

    def sort_by(self, col: int) -> None:
        """제목 줄 누르기 (v6 msClick): 같은 칸이면 반대로, 아니면 처음 방향 (숫자 칸은 큰 것부터)."""
        k = SU.HEAD[col][0]
        if self.f.k == k:
            self.f.d = -self.f.d
        else:
            self.f.k, self.f.d = k, SU.default_dir(k)
        self.fill_list()

    def rcv_sort_by(self, col: int) -> None:
        k = SU.rcv_head()[col][0]
        if self.rk == k:
            self.rd = -self.rd
        else:
            self.rk, self.rd = k, SU.default_dir(k)
        self.fill_rcv()

    def _year(self, _i) -> None:
        y = self.year_box.currentData()
        if y and y != self.year:
            self.year = y
            self.fill_rcv()

    def _sq_toggled(self, on: bool) -> None:
        self.sq_tog.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.table.setVisible(on)

    def _rcv_toggled(self, on: bool) -> None:
        self.rcv_tog.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.rcv_body.setVisible(on)
        if on:
            self.fill_rcv()

    # ---- 그리기 ----
    def refresh(self) -> None:
        self.help.setText(SU.help_text(self.db))
        self.fill_list()
        if self.rcv_body.isVisibleTo(self):
            self.fill_rcv()

    def fill_list(self) -> None:
        f = self.f
        self.xs = SU.rows(self.db, f)
        t = self.table
        t.setHorizontalHeaderLabels([f"{lab} {_arrow(f.k == k, f.d)}" for k, lab, _, _ in SU.HEAD])
        for c, (k, _lab, _n, tip) in enumerate(SU.HEAD):
            t.horizontalHeaderItem(c).setToolTip((f"{tip} · " if tip else "") + "클릭해서 정렬")
        self.sq_tog.setText(SU.summary(len(self.xs)))
        if not self.xs:
            t.setRowCount(1)
            t.setSpan(0, 0, 1, len(SU.HEAD))
            t.setItem(0, 0, _item(muted(SU.EMPTY)))
            _fit(t)
            return
        t.clearSpans()
        t.setRowCount(len(self.xs))
        for r, x in enumerate(self.xs):
            for c, cell in enumerate(SU.cells(self.db, x)):
                h = cell_html(cell)
                if c == 0:
                    h = f"<a href='#'><b>{escape(cell['t'])}</b></a>" + (" " + muted(cell["sub"]) if cell.get("sub") else "")
                t.setItem(r, c, _item(h, right=SU.HEAD[c][2], rid=x["s"].get("id")))
        _fit(t)

    def fill_rcv(self) -> None:
        ys = SU.rcv_years(self.db)
        if self.year not in ys:
            self.year = ys[0] if ys else ""
        self.year_box.blockSignals(True)
        self.year_box.clear()
        for y in ys:
            self.year_box.addItem(y, y)
        self.year_box.setCurrentIndex(max(0, ys.index(self.year)) if self.year in ys else 0)
        self.year_box.blockSignals(False)
        o = SU.rcv_overview(self.db, self.year, self.rk, self.rd)
        t = self.rcv
        t.setHorizontalHeaderLabels([f"{lab} {_arrow(self.rk == k, self.rd)}" for k, lab in SU.rcv_head()])
        t.clearSpans()
        n = len(o["rows"])
        t.setRowCount(max(n, 1) + 1)
        grey = "<span style='color:#c4cad4'>-</span>"
        if not n:
            t.setSpan(0, 0, 1, 14)
            t.setItem(0, 0, _item(muted(SU.RCV_EMPTY)))
        for r, x in enumerate(o["rows"]):
            t.setItem(r, 0, _item(escape(js_str(x["s"].get("name")) if x["s"].get("name") is not None else ""), rid=x["s"].get("id")))
            for i, q in enumerate(x["row"]):
                t.setItem(r, i + 1, _item(locale_num(q) if q else grey, right=True))
            t.setItem(r, 13, _item(f"<b>{locale_num(x['tot'])}</b>", right=True))
        last = max(n, 1)
        t.setItem(last, 0, _item("<b>합계</b>"))
        for i, q in enumerate(o["col"]):
            t.setItem(last, i + 1, _item(f"<b>{locale_num(q)}</b>" if q else "", right=True))
        t.setItem(last, 13, _item(f"<b>{locale_num(o['total'])}</b>", right=True))
        _fit(t)

    # ---- 누르기 ----
    def _clicked(self, r: int, c: int) -> None:
        if c == 0 and self.xs:
            self.open_detail(self.table.item(r, 0).data(ID_ROLE))

    def open_detail(self, sid) -> DetailDialog | None:
        if not self.db.by_id("suppliers", sid):
            return None
        dlg = DetailDialog(self.db, sid, self.f.frm, self.f.to, parent=self)
        dlg.exec()
        return dlg
