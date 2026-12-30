"""협력사 품질 (6단계-다1) — v6.1 renderSup · rcvOverview · supDetail · contactCard.

- 기간 (처음은 올해 1월 1일 ~ 오늘, 화면을 옮겨도 유지 — v6 state.supFrom · supTo) · 등급 기준 도움말.
- 협력사별 품질 현황 (접고 펼침 · 제목 줄을 누르면 정렬, 다시 누르면 반대 — v6 msClick) · 협력사 이름을 누르면 품질 이력 카드.
- 월별 입고수량 현황 (처음은 접힘 · 연도 · 정렬). 칸을 누르면 그 달 직접 입력 · 수정 (6단계-다2).
- 입고 내역 (거래명세서 · 수입검사) — 기간 · 협력사 · 판정 · 검색, 500줄까지, '불량 N' 은 그 품번으로 불량 목록, '엑셀' (6단계-다2).
  줄마다 '불량 등록' — 그 입고 건으로 채운 불량 등록 창 (v6 rcvDefect, 6단계-자).
- 윗줄 단추 (6단계-다2): 입고 내역 가져오기 · 월별 입고수량 가져오기 · 직접 입력·수정 · 엑셀 내보내기 (창은 qis/ui/pages/rcv.py).
- 품질 이력 카드: 연락처 (종료된 사람 빼고) · 불량 유형 파레토 · 최근 12개월 불량수량 · 불량 이력 · NCR 이력.
  '연락처 · 변경 이력' 단추 → 연락처 카드 (종료된 사람 포함 · 최근 변경 이력 30건).
글 · 숫자 · 순서는 qis/domain/sup.py · rcv.py 가 만든다 (v6.1 과 같음 — tests/test_sup_golden.py · test_rcv_golden.py).
가져오기 · 직접 입력 · '불량 등록' 창만 qis.db 에 씀 (입고 · 협력사 기록은 미리보기 뒤 한 묶음).
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QStackedWidget, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QScrollArea, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import ncr_resp as NR
from ...domain import rcv as RC
from ...domain import sup as SU
from ...domain.js import js_str, locale_num
from .. import lazycells
from ..fit import fit_dialog
from ..flow import FlowRow
from ..period import PeriodPick
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..widgets import list_panel, page, segment, toolbar
from ..theme import T
from .chart import Chart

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


def _head(text: str) -> QLabel:
    """세부 화면의 제목 줄 (예전 접는 묶음의 제목 — 요약 숫자를 담음)."""
    lab = QLabel(text, wordWrap=True)
    lab.setTextFormat(Qt.PlainText)
    f = lab.font()
    f.setBold(True)
    lab.setFont(f)
    return lab


def cell_html(c: dict) -> str:
    """sup.cells 의 한 칸 → HTML (배지 · 이름 옆 코드)."""
    h = badge(c["t"], c["cls"]) if c["cls"] else escape(c["t"])
    return h + (" " + muted(c["sub"]) if c.get("sub") else "")


def fill_contacts(t: QTableWidget, rows: list[dict]) -> None:
    """연락처 표 (v6 contactTable) — 종료된 사람은 흐리게 · '… 종료' 표시."""
    t.setRowCount(len(rows))
    for r, c in enumerate(rows):
        dim = (lambda h: f"<span style='color:{T['mute']}'>{h}</span>") if c["ended"] else (lambda h: h)
        name = f"<b>{escape(c['name'])}</b>" + (" " + badge(c["ended"], "mut") if c["ended"] else "")
        tel = (lambda v, h: f"<a href='{escape(h)}'>{escape(v)}</a>" if v else "")
        vals = [escape(c["role"]), name, escape(c["dept"]), tel(c["phone"], c["tel"]), tel(c["mobile"], c["tel2"]),
                tel(c["email"], c["mail"]), escape(c["note"])]
        for k, v in enumerate(vals):
            t.setItem(r, k, _item(dim(v)))
    _fit(t)


def _edit_sup(dlg: QDialog) -> None:
    """카드의 '수정' · '협력사 정보 수정' (v6 editSup(id)) — 협력사 창을 열고, 저장하면 카드를 닫음 (v6 은 카드 자리에 창을 엶)."""
    from .master import SupDialog, _show
    ed = _show(SupDialog(dlg.db, dlg.writer, dlg.sid, parent=dlg, notify=dlg.notify, readonly_reason=dlg.readonly_reason), "sup")
    if ed.saved:
        dlg.saved = True
        dlg.accept()


class ContactDialog(QDialog):
    """연락처 카드 (v6 contactCard) — 모든 연락처 (종료 포함) · 최근 변경 이력 30건 · '수정' (협력사 창)."""

    def __init__(self, db: Db, sid, parent=None, writer=None, readonly_reason: str = "", notify=None):
        super().__init__(parent)
        self.db, self.sid, self.writer, self.readonly_reason = db, sid, writer, readonly_reason
        self.notify = notify or (lambda m: None)
        self.saved = False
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
        self.edit_btn = QPushButton("수정")
        self.edit_btn.clicked.connect(lambda _=False: self.edit_sup())
        bar.addWidget(self.edit_btn)
        c = QPushButton("닫기", objectName="primary")
        c.clicked.connect(self.accept)
        bar.addWidget(c)
        v.addLayout(bar)

    def edit_sup(self) -> None:
        _edit_sup(self)


class DetailDialog(QDialog):
    """협력사 품질 이력 카드 (v6 supDetail)."""

    def __init__(self, db: Db, sid, frm: str, to: str, parent=None, writer=None, readonly_reason: str = "", notify=None):
        super().__init__(parent)
        self.db, self.sid, self.writer, self.readonly_reason = db, sid, writer, readonly_reason
        self.notify = notify or (lambda m: None)
        self.saved = False
        self.frm, self.to = frm, to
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
                                      "series": [{"name": "불량수량", "values": o["values"], "color": T["pri"]}]}))
        for c in self.charts:
            ch.addWidget(c, 1)
        v.addLayout(ch)
        # 이력 — 하나를 골라 봄 (심사 · 정기검사까지 위아래로 두면 길어짐)
        sub = FlowRow()
        self.tab_btns = [QPushButton(checkable=True, autoExclusive=True) for _ in range(4)]
        segment(sub, self.tab_btns)
        sub.addStretch(1)
        v.addLayout(sub)
        self.sec = QLabel(objectName="muted")
        v.addWidget(self.sec)
        self.views = QStackedWidget()
        self.views.setMinimumHeight(280)
        v.addWidget(self.views, 1)
        self.defects, self.ncrs, self.audits, self.insps = _table(6), _table(4), _table(6), _table(6)
        for t, nm, fn in ((self.defects, "supDefects", self.open_defect), (self.ncrs, "supNcrs", self.open_ncr),
                          (self.audits, "supAudits", self.open_audit), (self.insps, "supInsps", self.open_insp)):
            t.setObjectName(nm)
            t.setToolTip("두 번 누르면 열립니다")
            t.cellDoubleClicked.connect(lambda r, _c, t=t, fn=fn: t.item(r, 0) and fn(t.item(r, 0).data(ID_ROLE)))
            self.views.addWidget(t)
        self.defects.setHorizontalHeaderLabels(["발생일", "부품", "유형", "수량", "처리", "NCR"])
        self.ncrs.horizontalHeader().hide()
        self.audits.setHorizontalHeaderLabels(["번호", "심사일 (계획일)", "심사", "결과", "지적", "상태"])
        self.insps.setHorizontalHeaderLabels(["검사일", "부품", "결과", "검사자", "비고", "불량"])
        for n, b in enumerate(self.tab_btns):
            b.clicked.connect(lambda _=False, n=n: self.show_tab(n))
        self.fill()
        self.show_tab(0)
        bar = QHBoxLayout()
        self.contact_btn = QPushButton("연락처 · 변경 이력")
        self.contact_btn.clicked.connect(self.open_contacts)
        bar.addWidget(self.contact_btn)
        bar.addStretch(1)
        self.edit_btn = QPushButton("협력사 정보 수정")
        self.edit_btn.clicked.connect(lambda _=False: self.edit_sup())
        bar.addWidget(self.edit_btn)
        c = QPushButton("닫기", objectName="primary")
        c.clicked.connect(self.accept)
        bar.addWidget(c)
        outer.addLayout(bar)

    # ---- 이력 표 ----
    def fill(self) -> None:
        o, m = SU.detail(self.db, self.sid, self.frm, self.to), SU.detail_more(self.db, self.sid)
        if o is None:
            return
        self.card, self.more = o, m
        self.defects.setRowCount(len(o["defects"]))
        for r, d in enumerate(o["defects"]):
            for k, val in enumerate(d["cells"]):
                self.defects.setItem(r, k, _item(escape(val), right=k == 3, rid=d["id"]))
        self.ncrs.setRowCount(len(o["ncrs"]))
        for r, n in enumerate(o["ncrs"]):
            for k, val in enumerate(n["cells"]):
                self.ncrs.setItem(r, k, _item(escape(val), rid=n["id"]))
            self.ncrs.setItem(r, 3, _item(badge(n["st"], n["cls"]), rid=n["id"]))
        self.audits.setRowCount(len(m["audits"]))
        for r, a in enumerate(m["audits"]):
            for k, val in enumerate(a["cells"]):
                self.audits.setItem(r, k, _item(escape(val), rid=a["id"]))
            self.audits.setItem(r, 5, _item(badge(a["st"], a["cls"]), rid=a["id"]))
        self.insps.setRowCount(len(m["insps"]))
        for r, x in enumerate(m["insps"]):
            c = x["cells"]
            for k, h in enumerate((escape(c[0]), escape(c[1]), badge(x["st"], x["cls"]), escape(c[2]), escape(c[3]), escape(c[4]))):
                self.insps.setItem(r, k, _item(h, rid=x["part"]))
        for t, w in ((self.defects, 260), (self.ncrs, 420), (self.audits, 260), (self.insps, 260)):
            _fit(t, w)
        self.secs = [o["def_sec"], o["ncr_sec"], m["aud_sec"], m["insp_sec"]]
        for b, lab, n in zip(self.tab_btns, ("불량", "NCR", "협력사 심사", "정기검사"),
                             (len(o["defects"]), len(o["ncrs"]), len(m["audits"]), len(m["insps"]))):
            b.setText(f"{lab} {n}")
        self.sec.setText(self.secs[self.views.currentIndex()])

    def show_tab(self, n: int) -> None:
        self.tab_btns[n].setChecked(True)
        self.views.setCurrentIndex(n)
        self.sec.setText(self.secs[n])

    def _after(self, changed) -> None:
        if changed:
            self.saved = True
            self.fill()

    def open_defect(self, did):
        from .defect_form import DefectForm
        if not self.db.by_id("defects", did):
            return None
        dlg = DefectForm(self.db, self.writer, did, parent=self, notify=self.notify, readonly_reason=self.readonly_reason)
        dlg.exec()
        self._after(dlg.saved_any or dlg.saved_id)
        return dlg

    def open_ncr(self, nid):
        from .ncr_form import open_ncr_window
        if not self.db.by_id("ncrs", nid):
            return None
        dlg = open_ncr_window(self, self.db, self.writer, nid, notify=self.notify, readonly_reason=self.readonly_reason)
        self._after(dlg.changed)
        return dlg

    def open_audit(self, aid):
        from .supaudit import AuditDialog
        if not self.db.by_id("saudits", aid):
            return None
        dlg = AuditDialog(self.db, self.writer, aid, parent=self, notify=self.notify, readonly_reason=self.readonly_reason)
        dlg.exec()
        self._after(dlg.saved_any)
        return dlg

    def open_insp(self, part_no):
        from .insp import open_history
        dlg = open_history(self, self.db, self.writer, part_no, notify=self.notify, readonly_reason=self.readonly_reason)
        self._after(dlg is not None and dlg.changed)
        return dlg

    def open_contacts(self) -> ContactDialog:
        dlg = ContactDialog(self.db, self.sid, parent=self, writer=self.writer, readonly_reason=self.readonly_reason, notify=self.notify)
        dlg.exec()
        if dlg.saved:            # 연락처 카드에서 고쳐 저장 → 이 카드도 닫음 (다시 열면 바뀐 내용)
            self.saved = True
            self.accept()
        return dlg

    def edit_sup(self) -> None:
        _edit_sup(self)


class SupPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav=None):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason, self.nav = db, writer, readonly_reason, nav
        self.f = SU.default_filter(db)
        self.lf = RC.RlFilter()                         # 입고 내역 거르기 (v6 state.rl)
        self.nk, self.nd = "", 1                        # NCR 대응 현황 정렬
        self.rk, self.rd, self.year = "", 1, ""        # 입고 현황 정렬 · 연도 (v6 msState.rcvq · state.rcvYear)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        box, pv = list_panel()
        bar, bh = toolbar()
        bh.addWidget(QLabel("기간", objectName="muted"))
        self.period = PeriodPick(lambda: db.today, until_today=True)
        self.d_from, self.d_to = self.period.d_from, self.period.d_to
        self.period.set_range(self.f.frm, self.f.to)
        bh.addWidget(self.period)
        self.period.changed.connect(self.refresh)
        ro = readonly_reason or ("" if writer is not None else "이 DB 에는 저장할 수 없습니다")
        self.btn_rl = QPushButton("입고 내역 가져오기 (MES 거래명세서)", objectName="primary")
        self.btn_ri = QPushButton("월별 입고수량 가져오기")
        self.btn_ed = QPushButton("직접 입력·수정")
        self.btn_sa = QPushButton("+ 협력사")
        for b, fn in ((self.btn_rl, self.import_lines), (self.btn_ri, self.import_months), (self.btn_ed, lambda: self.edit_receipts("")),
                      (self.btn_sa, self.add_sup)):
            b.clicked.connect(lambda _=False, fn=fn: fn())
            b.setEnabled(not ro)
            if ro:
                b.setToolTip("보기 전용 — " + ro)
            bh.addWidget(b)
        bh.addStretch(1)
        self.btn_x = QPushButton("엑셀 내보내기")
        self.btn_x.clicked.connect(self.export_sup)
        bh.addWidget(self.btn_x)
        pv.addWidget(bar)
        self.status_msg = QLabel(objectName="muted", wordWrap=True)
        self.status_msg.setVisible(False)              # 알림이 없을 때 빈 자리를 남기지 않음
        pv.addWidget(self.status_msg)
        v.addWidget(box)
        # 세부 메뉴 — 하나를 골라 화면 전체 높이로 봄 (v6.1 은 접는 묶음 셋을 위아래로 — 표가 낮아져 줄이 잘림, 사용자 요청 2026-12-17)
        sub = FlowRow()
        self.sq_tog = QPushButton("협력사별 품질 현황", checkable=True, autoExclusive=True)
        self.nr_tog = QPushButton("NCR 대응 현황", checkable=True, autoExclusive=True)
        self.rcv_tog = QPushButton("월별 입고수량 현황", checkable=True, autoExclusive=True)
        self.rl_tog = QPushButton("입고 내역", checkable=True, autoExclusive=True)
        self.tabs = {"sq": self.sq_tog, "nr": self.nr_tog, "rcv": self.rcv_tog, "rl": self.rl_tog}
        segment(sub, list(self.tabs.values()))
        sub.addStretch(1)
        v.addLayout(sub)
        self.views = QStackedWidget()
        v.addWidget(self.views, 1)
        # 협력사별 품질 현황
        self.sq_body = QWidget()
        sv = QVBoxLayout(self.sq_body)
        sv.setContentsMargins(0, 0, 0, 0)
        self.sq_head = _head("")
        sv.addWidget(self.sq_head)
        self.help = QLabel(wordWrap=True, objectName="muted")
        sv.addWidget(self.help)
        self.table = _table(len(SU.HEAD))
        self.table.horizontalHeader().sectionClicked.connect(self.sort_by)
        self.table.cellClicked.connect(self._clicked)
        sv.addWidget(self.table, 1)
        self.views.addWidget(self.sq_body)
        # NCR 대응 현황 (v6.1 에 없음 — 미회신 · 강제 종결 집계, 2026-12-27)
        self.nr_body = QWidget()
        nv = QVBoxLayout(self.nr_body)
        nv.setContentsMargins(0, 0, 0, 0)
        self.nr_head = _head("")
        nv.addWidget(self.nr_head)
        nv.addWidget(QLabel("발행일이 기간 안인 NCR 을 셉니다. 파란 글자를 누르면 그 NCR 목록을 엽니다.", wordWrap=True, objectName="muted"))
        self.nr = _table(len(NR.HEAD))
        self.nr.setObjectName("supNcrResp")
        self.nr.horizontalHeader().setStretchLastSection(False)
        self.nr.horizontalHeader().sectionClicked.connect(self.nr_sort_by)
        self.nr.cellClicked.connect(self._nr_clicked)
        nv.addWidget(self.nr, 1)
        self.views.addWidget(self.nr_body)
        # 월별 입고수량 현황
        self.rcv_body = QWidget()
        rv = QVBoxLayout(self.rcv_body)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(_head("월별 입고수량 현황 — 가져오기 결과 확인용"))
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
        self.rcv.cellClicked.connect(self._rcv_clicked)
        rv.addWidget(self.rcv, 1)
        self.views.addWidget(self.rcv_body)
        # 입고 내역
        self.rl_body = QWidget()
        lv = QVBoxLayout(self.rl_body)
        lv.setContentsMargins(0, 0, 0, 0)
        self.rl_head = _head("")
        lv.addWidget(self.rl_head)
        self.rl_empty = QLabel(wordWrap=True, objectName="muted")
        lv.addWidget(self.rl_empty)
        fr = FlowRow()
        self.rl_m, self.rl_sup, self.rl_v = QComboBox(), QComboBox(), QComboBox()
        for x, lab in (("", "전체 판정"), ("합격", "합격"), ("불합격", "불합격"), ("특채", "특채")):
            self.rl_v.addItem(lab, x)
        self.rl_q = QLineEdit(placeholderText=RC.RL_SEARCH)
        self.rl_q.setMinimumWidth(200)
        self.rl_x = QPushButton("엑셀")
        self.rl_x.clicked.connect(self.export_lines)
        for wdg in (self.rl_m, self.rl_sup, self.rl_v, self.rl_q, self.rl_x):
            fr.addWidget(wdg)
        self.rl_filters = QWidget()
        self.rl_filters.setLayout(fr)
        lv.addWidget(self.rl_filters)
        for cb in (self.rl_m, self.rl_sup, self.rl_v):
            cb.currentIndexChanged.connect(lambda _i: self._rl_filter())
        self.rl_q.textChanged.connect(lambda _t: self._rl_filter())
        self.lines = _table(len(RC.RL_HEAD) + 1)
        self.lines.setHorizontalHeaderLabels(RC.RL_HEAD + [""])
        self.lines.cellClicked.connect(self._line_clicked)
        lv.addWidget(self.lines, 1)
        self.rl_more = QLabel(objectName="muted")
        lv.addWidget(self.rl_more)
        self.views.addWidget(self.rl_body)
        for k, b in self.tabs.items():
            b.clicked.connect(lambda _=False, k=k: self.show_view(k))
        self.sq_tog.setChecked(True)
        self.refresh()

    # ---- 거르기 ----
    def apply_filter(self, f: dict) -> None:
        """대시보드 '협력사 품질' 단추 (v6 state.supFrom · supTo 를 그 달로 두고 go('sup'))."""
        self.period.set_range(f.get("from"), f.get("to"))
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

    def nr_sort_by(self, col: int) -> None:
        k = NR.KEYS[col]
        self.nk, self.nd = (k, -self.nd) if self.nk == k else (k, SU.default_dir(k))
        self.fill_nr()

    def _year(self, _i) -> None:
        y = self.year_box.currentData()
        if y and y != self.year:
            self.year = y
            self.fill_rcv()

    def view(self) -> str:
        """지금 보는 세부 메뉴: sq (협력사별 품질 현황) · nr (NCR 대응 현황) · rcv (월별 입고수량 현황) · rl (입고 내역)."""
        return ("sq", "nr", "rcv", "rl")[self.views.currentIndex()]

    def show_view(self, k: str) -> None:
        self.tabs[k].setChecked(True)
        self.views.setCurrentIndex(("sq", "nr", "rcv", "rl").index(k))
        if k == "rcv":
            self.fill_rcv()
        elif k == "nr":
            self.fill_nr()

    # ---- 그리기 ----
    def refresh(self) -> None:
        db = self.db
        self.period.set_years([*(d.get("date") for d in db.defects), *(n.get("issueDate") for n in db.ncrs), *SU.rcv_years(db)])
        self.period.renew()
        self.f.frm, self.f.to = self.period.bounds()
        self.help.setText(SU.help_text(self.db))
        self.fill_list()
        if self.view() == "rcv":
            self.fill_rcv()
        elif self.view() == "nr":
            self.fill_nr()
        self.fill_lines()

    def fill_list(self) -> None:
        f = self.f
        self.xs = SU.rows(self.db, f)
        t = self.table
        t.setHorizontalHeaderLabels([f"{lab} {_arrow(f.k == k, f.d)}" for k, lab, _, _ in SU.HEAD])
        for c, (k, _lab, _n, tip) in enumerate(SU.HEAD):
            t.horizontalHeaderItem(c).setToolTip((f"{tip} · " if tip else "") + "클릭해서 정렬")
        self.sq_head.setText(SU.summary(len(self.xs)))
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

    def fill_nr(self) -> None:
        """NCR 대응 현황 — 끝 줄은 합계."""
        xs = self.nr_rows = NR.rows(self.db, self.f.frm, self.f.to, self.nk, self.nd)
        t = self.nr
        t.setHorizontalHeaderLabels([f"{h[1]} {_arrow(self.nk == h[0], self.nd)}" for h in NR.HEAD])
        for c, h in enumerate(NR.HEAD):
            t.horizontalHeaderItem(c).setToolTip((f"{h[3]} · " if h[3] else "") + "클릭해서 정렬")
        self.nr_head.setText(NR.summary(xs))
        t.clearSpans()
        t.setRowCount(len(xs) + 1)
        if not xs:
            t.setSpan(0, 0, 1, len(NR.HEAD))
            t.setItem(0, 0, _item(muted(NR.EMPTY)))
        for r, x in enumerate([*xs, NR.total(xs)] if xs else []):
            for c, (h, v) in enumerate(zip(NR.HEAD, NR.cells(x))):
                txt = f"<b>{escape(v)}</b>" if r == len(xs) or c == 0 else escape(v)
                if v and r < len(xs) and h[4] is not None and x["sid"]:
                    txt = f"<a href='#'>{txt}</a>"
                t.setItem(r, c, _item(txt if v else "", right=h[2], rid=x["sid"]))
        _fit(t)

    def _nr_clicked(self, r: int, c: int) -> None:
        """협력사 · 대책 요청 · 미회신 · 강제 종결 → 그 협력사의 같은 기간 NCR 목록."""
        st = NR.HEAD[c][4]
        if self.nav and st is not None and 0 <= r < len(self.nr_rows) and self.nr_rows[r]["sid"] and (c == 0 or self.nr_rows[r][NR.KEYS[c]]):
            self.nav("ncr", {"status": st, "sup": self.nr_rows[r]["sid"], "from": self.d_from.iso(), "to": self.d_to.iso()})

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
        grey = f"<span style='color:{T['mute3']}'>-</span>"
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

    def _rl_filter(self) -> None:
        if getattr(self, "_rl_filling", False):
            return
        self.lf.m = self.rl_m.currentData() or ""
        self.lf.sup = self.rl_sup.currentData() or ""
        self.lf.v = self.rl_v.currentData() or ""
        self.lf.q = self.rl_q.text()
        self.fill_lines()

    def fill_lines(self) -> None:
        """입고 내역 표 (v6 rcvLinesCard)."""
        o = RC.lines_card(self.db, self.lf)
        self.rl_empty.setVisible(o is None)
        self.rl_filters.setVisible(o is not None)
        self.lines.setVisible(o is not None)
        self.rl_more.setVisible(o is not None)
        if o is None:
            self.rl_head.setText("입고 내역 (거래명세서 · 수입검사)")
            self.rl_empty.setText(RC.RL_CARD_EMPTY)
            return
        self.rl_head.setText("입고 내역 (거래명세서 · 수입검사) " + o["summary"])
        self._rl_filling = True
        self.rl_m.clear()
        self.rl_m.addItem("전체 기간", "all")
        for m in o["months"]:
            self.rl_m.addItem(js_str(m) if m is not None else "", m)
        self.rl_m.setCurrentIndex(max(0, self.rl_m.findData(o["m"])))
        self.rl_sup.clear()
        self.rl_sup.addItem("전체 협력사", "")
        for sid, n in o["sups"]:
            self.rl_sup.addItem(js_str(n), sid)
        self.rl_sup.setCurrentIndex(max(0, self.rl_sup.findData(self.lf.sup)))
        self.rl_v.setCurrentIndex(max(0, self.rl_v.findData(self.lf.v)))
        self._rl_filling = False
        t = self.lines
        t.clearSpans()
        self.line_rows = o["rows"]
        t.setRowCount(max(1, len(o["rows"])))
        lazycells.start(t, len(o["rows"]))       # 줄 단추 (불량 등록) 는 보이는 줄만 만듦 — 최대 500줄
        if not o["rows"]:
            t.setSpan(0, 0, 1, len(RC.RL_HEAD) + 1)
            t.setItem(0, 0, _item(muted(RC.RL_NONE)))
        for r, x in enumerate(o["rows"]):
            c = x["cells"]
            vals = [escape(c[0]), escape(c[1]), escape(c[2]), escape(c[3]), escape(c[4]), f"<b>{escape(c[5])}</b>", escape(c[6]), c[7],
                    badge(c[8], x["vcls"]), escape(c[9]), badge(f"불량 {x['dcnt']}", "warn") if x["dcnt"] else ""]
            for k, h in enumerate(vals):
                if x["ng"]:
                    h = f"<span style='background:{T['hot_bg']}'>{h}</span>" if h else h
                t.setItem(r, k, _item(h if k < len(RC.RL_HEAD) else "", right=k == 7))
            lazycells.put(t, r, len(RC.RL_HEAD), lambda r=r, dbadge=vals[-1], x=x: self._line_acts(r, dbadge, x))
        lazycells.done(t)
        _fit(t)
        self.rl_more.setText(o["more"])

    def _line_acts(self, r: int, dbadge: str, x: dict) -> QWidget:
        """마지막 칸: '불량 N' (불량 목록) · '불량 등록' 단추 (v6 rcvLinesCard 의 noprint 칸). 불합격 줄은 단추를 눈에 띄게."""
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(2, 0, 2, 0)
        if dbadge:
            lb = QLabel(f"<a href='d' style='text-decoration:none'>{dbadge}</a>", cursor=Qt.PointingHandCursor)
            lb.linkActivated.connect(lambda _l, r=r: self._line_clicked(r, len(RC.RL_HEAD)))
            h.addWidget(lb)
        b = QPushButton("불량 등록", objectName="primary" if x["ng"] else "")
        b.clicked.connect(lambda _=False, rid=x["id"]: self.rcv_defect(rid))
        b.setEnabled(self.writer is not None and not self.readonly_reason)
        h.addWidget(b)
        return box

    def rcv_defect(self, rid) -> bool:
        """입고 건 → 불량 등록 창 (v6 rcvDefect). 저장하면 화면을 다시 그림."""
        from .defect_form import DefectForm
        if self.writer is None or self.readonly_reason or not self.db.by_id("receipts", rid):
            return False
        dlg = DefectForm(self.db, self.writer, None, parent=self, notify=self.note, rcv_id=rid)
        dlg.exec()
        ch = bool(dlg.saved_any or dlg.saved_id)
        if ch:
            self.refresh()
        return ch

    def _line_clicked(self, r: int, c: int) -> None:
        """'불량 N' → 그 품번으로 불량 목록 (v6 state.df={...state.df, q: 품번, from:'', to:''} · go('defect'))."""
        rows = getattr(self, "line_rows", [])
        if c == len(RC.RL_HEAD) and 0 <= r < len(rows) and rows[r]["dcnt"] and self.nav:
            self.nav("defect", {"q": js_str(rows[r]["partNo"]) if rows[r]["partNo"] is not None else "", "from": "", "to": "", "keep": True})

    # ---- 가져오기 · 입력 · 내보내기 (6단계-다2) ----
    def note(self, m: str) -> None:
        self.status_msg.setText(m)
        self.status_msg.setVisible(bool(m))

    def _after(self, saved: bool) -> None:
        if saved:
            self.refresh()

    def import_lines(self):
        from .rcv import RlImportDialog, run
        dlg = RlImportDialog(self.db, self.writer, parent=self, notify=self.note, readonly_reason=self.readonly_reason)
        if run(dlg):
            self.show_view("rl")
            self._after(True)
        return dlg

    def import_months(self):
        from .rcv import RiImportDialog, run
        dlg = RiImportDialog(self.db, self.writer, parent=self, notify=self.note, readonly_reason=self.readonly_reason)
        if run(dlg):
            self.show_view("rcv")
            self._after(True)
        return dlg

    def edit_receipts(self, month: str = ""):
        from .rcv import ReceiptsDialog, run
        dlg = ReceiptsDialog(self.db, self.writer, month, parent=self, notify=self.note, readonly_reason=self.readonly_reason)
        self._after(run(dlg))
        return dlg

    def _rcv_clicked(self, r: int, c: int) -> None:
        """월 칸을 누르면 그 달 직접 수정 (v6 editReceipts(ms[i]))."""
        if 1 <= c <= 12 and r < self.rcv.rowCount() - 1 and getattr(self, "year", "") and (self.writer is not None and not self.readonly_reason):
            if SU.rcv_overview(self.db, self.year, self.rk, self.rd)["rows"]:
                self.edit_receipts(f"{self.year}-{c:02d}")

    def export_sup(self) -> bool:
        from .rcv import save_file
        return save_file(self, *RC.export_sup(self.db, self.f.frm, self.f.to), notify=self.note)

    def export_lines(self) -> bool:
        from .rcv import save_file
        return save_file(self, *RC.export_lines(self.db), notify=self.note)

    # ---- 누르기 ----
    def _clicked(self, r: int, c: int) -> None:
        if c == 0 and self.xs:
            self.open_detail(self.table.item(r, 0).data(ID_ROLE))

    def open_detail(self, sid) -> DetailDialog | None:
        if not self.db.by_id("suppliers", sid):
            return None
        dlg = DetailDialog(self.db, sid, self.f.frm, self.f.to, parent=self, writer=self.writer, readonly_reason=self.readonly_reason,
                           notify=self.note)
        dlg.exec()
        self._after(dlg.saved)
        return dlg

    def add_sup(self):
        """'+ 협력사' (v6 editSup())."""
        from .master import SupDialog, _show
        dlg = _show(SupDialog(self.db, self.writer, None, parent=self, notify=self.note, readonly_reason=self.readonly_reason), "sup")
        self._after(dlg.saved)
        return dlg
