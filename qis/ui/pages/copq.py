"""COPQ (6단계-라) — v6.1 renderCopq.

- 연도 (처음은 올해, 대시보드 'COPQ' 숫자를 누르면 그 달의 연도 — v6 state.copqYear) · 집계 기준 (비용 발생월 / 불량 발생월) ·
  '비용 내역 엑셀' · '구상 엑셀'.
- 윗줄 일곱 칸. '귀책 미정 비용' 칸을 누르면 불량 목록 (귀책 조사 중, 시작일만 비움 — 다른 거르기는 그대로).
- 비용 미입력 ('입력' → 비용 · 구상 창, '비용 없음' → 바로 표시 · 저장) · 구상 미청구 ('청구 입력') — 둘 다 없으면 칸째 숨김.
- 구상 미회수 · 이의 관리 ('관리' → 비용 · 구상 창). 불량 글을 눌러도 비용 · 구상 창.
- 월별 실패비용 (막대) · 월별 상세 (원) · 협력사별 · 불량유형별 파레토.
글 · 숫자 · 순서는 qis/domain/copq.py 가 만든다 (v6.1 과 같음 — tests/test_copq_golden.py).
'비용 없음' 만 이 화면에서 qis.db 에 씀 (불량 한 건의 noCost). 비용 · 구상 창의 저장은 그 창 (qis/ui/pages/cost.py) 이 함.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QTableWidget,
                               QVBoxLayout, QWidget)

from ...domain import again
from ...domain import Db
from ...domain import copq as CQ
from ..flow import FlowRow
from ..rich import badge, muted
from ..theme import T
from ..widgets import Combo, list_panel, NoteLabel, page, toolbar
from .chart import Chart
from .defect_form import save_changes
from .issues import Kpi
from .sup import ID_ROLE, _fit, _item, _table
from ..gone import gone

KPI_COLS = {"bad": T["red"], "warn": T["warn"], "ok": T["ok2"]}


class CopqKpi(Kpi):
    def set(self, k: dict) -> None:
        self.l.setText(escape(k["l"]))
        self.v.setText(f"<b style='font-size:{T['kpi_num']}px;color:{KPI_COLS.get(k['cls'], T['ink'])}'>{escape(k['v'])}</b>")
        self.s.setText(escape(k["s"]) + (f"<a href='#'>{escape(k['link'])}</a>" if k.get("link") else ""))
        self.setToolTip(k.get("tip", ""))
        self.setCursor(Qt.PointingHandCursor if k.get("link") else Qt.ArrowCursor)


def _btn(text: str, fn, primary: bool = False) -> QPushButton:
    b = QPushButton(text, objectName="primary" if primary else "")
    b.clicked.connect(lambda _=False: fn())
    return b


def _box(title: QLabel, body: QWidget) -> QFrame:
    f = QFrame(objectName="panel")
    v = QVBoxLayout(f)
    v.setContentsMargins(12, 10, 12, 10)
    v.addWidget(title)
    v.addWidget(body, 1)
    return f


class CopqPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav=None):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.nav = nav or (lambda key, filt=None: None)
        self.ro = readonly_reason or ("" if writer is not None else "이 DB 에는 저장할 수 없습니다")
        self.year, self.basis = db.today[:4], "cost"
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        sc = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)     # v6 처럼 화면 전체가 내려감
        sc.setWidget(w)
        outer.addWidget(sc)
        box, pv = list_panel()
        bar, bh = toolbar()
        bh.addWidget(QLabel("<b>연도</b>"))
        self.year_box = Combo()
        self.year_box.currentIndexChanged.connect(self._year)
        bh.addWidget(self.year_box)
        bh.addSpacing(10)
        bh.addWidget(QLabel("<b>집계 기준</b>"))
        self.basis_box = Combo()
        for k, t in CQ.BASES:
            self.basis_box.addItem(t, k)
        self.basis_box.currentIndexChanged.connect(self._basis)
        bh.addWidget(self.basis_box)
        bh.addStretch(1)
        self.btn_copq = _btn("비용 내역 엑셀 내보내기", self.export_copq)
        self.btn_claim = _btn("구상 엑셀 내보내기", self.export_claim)
        bh.addWidget(self.btn_copq)
        bh.addWidget(self.btn_claim)
        pv.addWidget(bar)
        self.help = QLabel(wordWrap=True, objectName="muted")
        self.help.setContentsMargins(12, 6, 12, 8)
        pv.addWidget(self.help)
        self.status_msg = NoteLabel()
        self.status_msg.setContentsMargins(12, 0, 12, 6)
        pv.addWidget(self.status_msg)
        v.addWidget(box)
        # 윗줄
        kr = FlowRow()
        self.kpis = [CopqKpi(lambda i=i: self._kpi_clicked(i)) for i in range(7)]
        for k in self.kpis:
            k.setMinimumWidth(150)
            kr.addWidget(k, 1)
        self.kpis[6].s.linkActivated.connect(lambda _h: self.open_inv())
        v.addLayout(kr)
        # 비용 미입력 · 구상 미청구
        self.lists = QWidget()
        g = QGridLayout(self.lists)
        g.setContentsMargins(0, 0, 0, 0)
        self.nc_title, self.ncl_title = QLabel(), QLabel()
        self.nc = _table(5)
        self.ncl = _table(4)
        for t in (self.nc, self.ncl):
            t.horizontalHeader().hide()
            t.setMaximumHeight(300)
            t.cellClicked.connect(lambda r, c, t=t: self._list_clicked(t, r, c))
        self.nc_none, self.ncl_none = QLabel("없음", objectName="muted"), QLabel("없음", objectName="muted")
        for col, (title, t, none) in enumerate(((self.nc_title, self.nc, self.nc_none), (self.ncl_title, self.ncl, self.ncl_none))):
            body = QWidget()
            bv = QVBoxLayout(body)
            bv.setContentsMargins(0, 0, 0, 0)
            bv.addWidget(t)
            bv.addWidget(none)
            g.addWidget(_box(title, body), 0, col)
        v.addWidget(self.lists)
        # 미회수 · 이의
        self.oc_title = QLabel(wordWrap=True)
        ob = QWidget()
        obv = QVBoxLayout(ob)
        obv.setContentsMargins(0, 0, 0, 0)
        self.oc = _table(len(CQ.OC_HEAD))
        self.oc.setHorizontalHeaderLabels(CQ.OC_HEAD)
        self.oc.setMaximumHeight(360)
        self.oc.cellClicked.connect(lambda r, c: self._list_clicked(self.oc, r, c))
        self.oc_none = QLabel(CQ.OC_EMPTY, objectName="muted")
        obv.addWidget(self.oc)
        obv.addWidget(self.oc_none)
        v.addWidget(_box(self.oc_title, ob))
        # 그림표 · 월별 상세
        self.bar_holder = QVBoxLayout()
        bw = QWidget()
        bw.setLayout(self.bar_holder)
        v.addWidget(_box(QLabel("<b>월별 실패비용</b>"), bw))
        self.detail = _table(len(CQ.DETAIL_HEAD))
        self.detail.setHorizontalHeaderLabels(CQ.DETAIL_HEAD)
        self.detail.setMinimumHeight(440)
        v.addWidget(_box(QLabel("<b>월별 상세 (원)</b>"), self.detail))
        pr = QHBoxLayout()
        self.par_sup, self.par_type = QVBoxLayout(), QVBoxLayout()
        for h, lay in (("협력사별 실패비용 (파레토)", self.par_sup), ("불량유형별 실패비용 (파레토)", self.par_type)):
            pw = QWidget()
            pw.setLayout(lay)
            pr.addWidget(_box(QLabel(f"<b>{h}</b>"), pw), 1)
        v.addLayout(pr)
        v.addStretch(1)
        self.charts: list[Chart] = []
        self.refresh()

    # ---- 거르기 ----
    def apply_filter(self, f: dict) -> None:
        """대시보드 'COPQ' 숫자 (v6 dashGo: state.copqYear = 기준월의 연도)."""
        if f.get("year"):
            self.year = f["year"]
        self.refresh()

    def _year(self, _i) -> None:
        y = self.year_box.currentData()
        if y and y != self.year:
            self.year = y
            self.refresh()

    def _basis(self, _i) -> None:
        b = self.basis_box.currentData()
        if b and b != self.basis:
            self.basis = b
            self.refresh()

    def note(self, m: str) -> None:
        self.status_msg.setText(m)

    # ---- 그리기 ----
    def refresh(self) -> None:
        db = self.db
        ys = CQ.years(db)
        if self.year not in ys:          # v6 은 목록에 없는 연도면 첫 항목이 골라진 것처럼 보임 — 여기서는 그 연도를 넣어 보임
            ys = sorted(set(ys) | {self.year}, reverse=True)
        self.year_box.blockSignals(True)
        self.year_box.clear()
        for y in ys:
            self.year_box.addItem(y, y)
        self.year_box.setCurrentIndex(ys.index(self.year))
        self.year_box.blockSignals(False)
        self.basis_box.blockSignals(True)
        self.basis_box.setCurrentIndex(max(0, self.basis_box.findData(self.basis)))
        self.basis_box.blockSignals(False)
        self.help.setText(CQ.help_text(self.basis))
        o = self.o = CQ.compute(db, self.year, self.basis)
        for w, k in zip(self.kpis, CQ.kpis(o)):
            w.set(k)
        self._fill_lists(o)
        self._fill_oc(o)
        self._fill_charts(o)
        self._fill_detail(o)

    def _fill_lists(self, o) -> None:
        db = self.db
        self.lists.setVisible(bool(o.nc or o.ncl))
        self.nc_title.setText(f"<b>비용 미입력</b> {badge(str(len(o.nc)), 'warn')} {muted(CQ.NC_NOTE)}")
        self.ncl_title.setText(f"<b>구상 미청구</b> {badge(str(len(o.ncl)), 'warn')} {muted(CQ.NCL_NOTE)}")
        for t, none, rows, btns in ((self.nc, self.nc_none, CQ.nc_rows(db, o), [("입력", "cost", True), ("비용 없음", "nocost", False)]),
                                    (self.ncl, self.ncl_none, CQ.ncl_rows(db, o), [("청구 입력", "cost", True)])):
            t.setVisible(bool(rows))
            none.setVisible(not rows)
            t.setRowCount(len(rows))
            nb = len(rows[0]["cells"]) if rows else 0
            for r, x in enumerate(rows):
                for c, val in enumerate(x["cells"]):
                    h = f"<a href='#'>{escape(val)}</a>" if c == 0 else escape(val)
                    t.setItem(r, c, _item(h, right=c == nb - 1, rid=x["id"]))
                cell = QWidget()
                hl = QHBoxLayout(cell)
                hl.setContentsMargins(2, 0, 2, 0)
                for text, kind, prim in btns:
                    b = QPushButton(text, objectName="primary" if prim else "")
                    b.setProperty("kind", kind)
                    if kind == "nocost":
                        b.setToolTip("비용이 발생하지 않은 건")
                        b.setEnabled(not self.ro)
                    b.clicked.connect(lambda _=False, k=kind, i=x["id"]: self.open_cost(i) if k == "cost" else self.mark_no_cost(i))
                    hl.addWidget(b)
                t.setCellWidget(r, nb, cell)
            _fit(t)

    def _fill_oc(self, o) -> None:
        db = self.db
        tops = " ".join(badge(f"{k} {CQ.won(v)}", "inf") for k, v in o.os_sup)
        self.oc_title.setText(f"<b>구상 미회수 · 이의 관리</b> {badge(CQ.won(o.os_tot) + '원', 'bad' if o.os_tot else 'mut')} {tops}")
        rows = CQ.oc_rows(db, o)
        t = self.oc
        t.setVisible(bool(rows))
        self.oc_none.setVisible(not rows)
        t.setRowCount(len(rows))
        for r, x in enumerate(rows):
            el = "-" if x["el"] is None else badge(f"{x['el']}일", x["el_cls"])
            st = badge(x["st"], x["st_cls"]) + (f"<br>{muted(x['reason'], 11)}" if x["reason"] else "")
            vals = [(escape(x["sup"]), False), (f"<a href='#'>{escape(x['label'])}</a>", False), (escape(x["req"]), False), (el, True),
                    (escape(x["reqAmt"]), True), (escape(x["agree"]), True), (escape(x["recv"]), True), (f"<b>{escape(x['os'])}</b>", True), (st, False)]
            for c, (h, right) in enumerate(vals):
                t.setItem(r, c, _item(h, right=right, rid=x["id"]))
            b = QPushButton("관리")
            b.clicked.connect(lambda _=False, i=x["id"]: self.open_cost(i))
            t.setCellWidget(r, 9, b)
        _fit(t)

    def _fill_charts(self, o) -> None:
        for c in self.charts:
            c.setParent(None)
            gone(c)
        self.charts = [Chart(CQ.bar_card(o)), Chart({"kind": "pareto", "map": o.by_sup, "unit": "원"}),
                       Chart({"kind": "pareto", "map": o.by_type, "unit": "원"})]
        for c, lay in zip(self.charts, (self.bar_holder, self.par_sup, self.par_type)):
            lay.addWidget(c)

    def _fill_detail(self, o) -> None:
        rows = CQ.detail_rows(o)
        t = self.detail
        t.setRowCount(len(rows))
        last = len(rows) - 1
        for r, cells in enumerate(rows):
            for c, val in enumerate(cells):
                h = escape(val)
                if r == last or c == 9:
                    h = f"<b>{h}</b>"
                t.setItem(r, c, _item(h, right=c > 0))
        _fit(t)

    # ---- 누르기 ----
    def _kpi_clicked(self, i: int) -> None:
        if i == 6:
            self.open_inv()

    def open_inv(self) -> None:
        """'귀책 미정 비용' 의 '목록' (v6 state.df = {...state.df, status: 'inv', from: ''}; go('defect'))."""
        self.nav("defect", {"keep": True, "status": "inv", "from": ""})

    def _list_clicked(self, t: QTableWidget, r: int, c: int) -> None:
        col = 1 if t is self.oc else 0
        it = t.item(r, col)
        if c == col and it is not None:
            self.open_cost(it.data(ID_ROLE))

    def open_cost(self, did: str):
        """비용 · 구상 창 (v6 openCost)."""
        if not self.db.by_id("defects", did):
            return None
        from .cost import CostDialog
        dlg = CostDialog(self.db, self.writer, did, parent=self, notify=self.note, readonly_reason=self.readonly_reason)
        if dlg.exec():
            self.refresh()
        return dlg

    def mark_no_cost(self, did: str) -> bool:
        """'비용 없음' (v6 markNoCost — 묻지 않고 바로 표시 · 저장)."""
        if self.ro:
            QMessageBox.information(self, "보기 전용", self.ro)
            return False
        b = again.build(self.db, self, ("no_cost", did), lambda: CQ.mark_no_cost(self.db, did))
        if not b.changes:
            return False
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("defects", did))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            self.refresh()            # 함께 보낸 다른 기록은 저장됐을 수 있음 — 메모리 (db) 에 반영된 대로 다시 그림
            return False
        self.note(" · ".join(x for x in (b.message, *warns) if x))
        self.refresh()
        return True

    # ---- 엑셀 ----
    def export_copq(self) -> bool:
        from .rcv import save_file
        return save_file(self, *CQ.export_copq(self.db, self.year), notify=self.note)

    def export_claim(self) -> bool:
        from .rcv import save_file
        return save_file(self, *CQ.export_claim(self.db), notify=self.note)
