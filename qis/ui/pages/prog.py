"""진행 현황 — v6.1 renderProg · progHistHTML (qis-desktop 6fe15b7 13-progress.js).

목록: 끝나지 않은 건 (RCA · NCR · 불량 · 정기검사) 한 줄씩 — 진행 중 · 지연 · 정체 · 끝난 건, 종류 · 협력사 · 담당 · 검색으로 거름 (300건까지).
이력 창: 줄을 누르면 (또는 두 번 누름 · Enter) 고른 건의 전체 이력이 새 창으로 — 이슈 · 불량 · FAR · NCR · RCA 단계와 기록을 날짜 순으로.
출처를 누르면 그 창이 열림 (기록은 거기서 씀). v6.1 은 목록 오른쪽 칸 — 목록이 좁아져서 새 창으로 바꿈 (사용자 요청 2026-12-17).
목록 · 이력의 글은 qis/domain/prog.py 가 만든다 (v6.1 과 같은 결과 — tests/test_prog_golden.py). 누르면 하는 일은 qis/ui/acts.py.
보기: 목록 (v6.1) · 보드 · 타임라인 (v6.1 에 없음 — 같은 건을 다르게 그림, 규칙은 qis/domain/prog_view.py, 그림은 prog_views.py).
'A3 보고서' (건이 종결된 뒤) · '이력 출력' 은 v6 과 같은 HTML 을 PDF 로 저장 (qis/domain/a3.py).
"""
from __future__ import annotations

from dataclasses import replace
from html import escape
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import a3 as A
from ...domain import prog as PG
from ...domain import prog_view as PV
from ...domain.terms import ball_text
from ...remote import RemoteError
from ..acts import ActRunner
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..theme import T
from ..flow import FlowRow
from ..fit import fit_dialog
from ..widgets import add_title, Combo, page, panel, segment, toolbar, NoteLabel
from ..gone import gone
from .prog_views import BoardView, TimelineView
from .todo import TodoBox

DONE_COL = {True: T["sub"], False: T["pri"]}


def _due_html(due: dict) -> str:
    if due.get("cls"):
        return badge(due["t"], due["cls"])
    return muted(due["t"]) if due["t"] == "-" else f"<span style='font-family:monospace'>{escape(due['t'])}</span>"


def _cells(db: Db, c: dict) -> dict:
    x = PG.row_cells(db, c)
    return {**x, "st": ball_text(x["st"])}


class HistWindow(QDialog):
    """고른 건의 전체 이력 창 (모달 아님 — 목록을 누르면 이 창의 내용이 바뀜). 닫으면 고른 건을 풂."""
    def __init__(self, page: "ProgPage"):
        super().__init__(page)
        self.page = page
        self.setWindowTitle("진행 이력")
        fit_dialog(self, 1000, 760, "prog_hist")
        self.finished.connect(lambda _r: page._hist_closed())


def _table(cols: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().hide()
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setWordWrap(True)
    return t


class ProgPage(ActRunner, QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav: Callable[[str, dict | None], object] | None = None):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.ro = writer is None
        self._a3 = None                  # 열린 A3 미리보기 창
        self.nav = nav or (lambda key, filt=None: None)
        self.f = PG.ProgFilter()
        self.lst: PG.ProgList | None = None
        self.hs: PG.Hist | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = FlowRow()                 # 좁으면 줄바꿈 (v6 .row flex-wrap)
        add_title(top, "진행 현황")
        top.addWidget(QLabel("끝나지 않은 건 한 줄씩 — 누르면 이슈부터 RCA 까지 전체 이력", objectName="muted"))
        top.addStretch(1)
        self.status_msg = NoteLabel(spacer=True)
        top.addWidget(self.status_msg, 1)
        v.addLayout(top)
        self.todo = TodoBox(self)       # 이슈 · 신속대응 · 정기검사 등 — v6.1 대시보드의 할 일 (2026-12-30 옮김)
        v.addWidget(self.todo)

        tb, th = toolbar()
        self.views: list[QPushButton] = []
        for i, lab in enumerate(("목록", "보드", "타임라인")):
            b = QPushButton(lab, checkable=True, autoExclusive=True, checked=i == 0)
            b.clicked.connect(lambda _=False, i=i: self.set_view(i))
            self.views.append(b)
        segment(th, self.views)
        self.chips: list[QPushButton] = []
        for i in range(4):
            b = QPushButton(checkable=True)
            b.clicked.connect(lambda _=False, i=i: self.chip(i))
            th.addWidget(b)
            self.chips.append(b)
        self.kind = Combo()
        for val, lab in PG.KINDS:
            self.kind.addItem(lab, val)
        self.kind.currentIndexChanged.connect(lambda _: self._set(kind=self.kind.currentData()))
        th.addWidget(self.kind)
        self.sup = Combo()
        self.sup.currentIndexChanged.connect(lambda _: self._set(sup=self.sup.currentData()))
        th.addWidget(self.sup)
        self.owner = Combo()
        self.owner.currentIndexChanged.connect(lambda _: self._set(owner=self.owner.currentData()))
        th.addWidget(self.owner)
        self.q = QLineEdit(placeholderText="검색 (부품 · 번호 · 협력사)")
        self.q.setMinimumWidth(220)
        self.q.setMaximumWidth(420)
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(lambda: self._set(q=self.q.text()))
        self.q.textChanged.connect(lambda _: self._deb.start())
        th.addWidget(self.q)
        self.zoom = Combo(toolTip="타임라인 간격")
        for lab, px in (("월 간격", 4), ("주 간격", 10), ("넓게", 22)):
            self.zoom.addItem(lab, px)
        self.zoom.setCurrentIndex(1)
        self.zoom.currentIndexChanged.connect(lambda _: self.tline.set_zoom(self.zoom.currentData()))
        self.zoom.hide()
        th.addWidget(self.zoom)
        th.addStretch(1)
        v.addWidget(tb)

        lbox, lv = panel()
        self.table = _table(["건", "협력사", "지금 단계", "기한"])
        self.table.setItemDelegateForColumn(3, HtmlDelegate(self.table))
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.cellClicked.connect(self._row_clicked)
        self.table.cellDoubleClicked.connect(lambda r, _c: self._row_open(r))
        self.table.activated.connect(lambda ix: self._row_open(ix.row()))          # Enter
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.board = BoardView()
        self.board.opened.connect(self._row_open)
        self.tline = TimelineView()
        self.tline.opened.connect(self._row_open)
        self.stack = QStackedWidget()
        for x in (self.table, self.board, self.tline):
            self.stack.addWidget(x)
        lv.addWidget(self.stack, 1)
        self.help = QLabel(objectName="muted", wordWrap=True)
        self.help.setContentsMargins(12, 8, 12, 8)
        lv.addWidget(self.help)
        v.addWidget(lbox, 1)
        self.win = HistWindow(self)                 # 이력 창 (한 번 만들고 글만 바꿈)
        wv = QVBoxLayout(self.win)
        wv.setContentsMargins(0, 0, 0, 0)
        rbox, self.rv = panel()
        self.rbox = rbox
        wv.addWidget(rbox)
        self._build_hist()
        self.refresh()

    # ---- 이력 창 (한 번 만들고 글만 바꿈) ----
    def _build_hist(self) -> None:
        self.hbody = QWidget()
        hv = QVBoxLayout(self.hbody)
        hv.setContentsMargins(12, 10, 12, 8)
        hd = QHBoxLayout()
        self.h_title = QLabel(textFormat=Qt.PlainText)
        self.h_title.setStyleSheet("font-weight:600;font-size:15px")
        hd.addWidget(self.h_title)
        self.h_sub = QLabel(objectName="muted")
        hd.addWidget(self.h_sub)
        hd.addStretch(1)
        self.h_a3 = QPushButton("A3 보고서")
        self.h_a3.clicked.connect(self.a3_report)
        hd.addWidget(self.h_a3)
        self.h_a3_why = QLabel(objectName="muted")
        self.h_a3_why.setStyleSheet("font-size:12px")
        hd.addWidget(self.h_a3_why)
        self.h_print = QPushButton("이력 출력", toolTip="이 건의 전체 이력만 PDF 로 저장 (목록 · 조건 줄은 빼고)")
        self.h_print.clicked.connect(self.print_hist)
        hd.addWidget(self.h_print)
        self.h_open = QPushButton()
        self.h_open.clicked.connect(lambda: self.run(self.hs.open_) if self.hs else None)
        hd.addWidget(self.h_open)
        self.h_close = QPushButton("닫기")
        self.h_close.clicked.connect(self.win.close)
        hd.addWidget(self.h_close)
        hv.addLayout(hd)
        self.flow = QHBoxLayout()
        self.flow.setSpacing(6)
        hv.addLayout(self.flow)
        kb = QHBoxLayout()
        kb.addWidget(QLabel("보기", objectName="muted"))
        self.kbtns = QHBoxLayout()
        kb.addLayout(self.kbtns)
        kb.addStretch(1)
        self.hauto = QCheckBox("자동 기록 포함", checked=True)
        self.hauto.toggled.connect(lambda on: self._set(hauto=on))
        kb.addWidget(self.hauto)
        hv.addLayout(kb)
        self.ev = _table(["일자", "구분", "내용", "출처", "기록자"])
        self.ev.setSelectionMode(QTableWidget.NoSelection)
        self.ev.setFocusPolicy(Qt.NoFocus)
        self.ev.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        hv.addWidget(self.ev, 1)
        hv.addWidget(QLabel(PG.HIST_HELP, objectName="muted", wordWrap=True))
        self.rv.addWidget(self.hbody, 1)

    # ---- 보기 (목록 · 보드 · 타임라인) ----
    def set_view(self, i: int) -> None:
        self.views[i].setChecked(True)
        self.stack.setCurrentIndex(i)
        self.zoom.setVisible(i == 2)
        self._draw_view()

    def _draw_view(self) -> None:
        """지금 보이는 보기만 그림 (목록은 refresh 가 그림). 거르기 · 순서 · 고른 건은 목록과 같음."""
        i, L, db = self.stack.currentIndex(), self.lst, self.db
        if L is None:
            return
        more = L.help[:-len(PG.HELP)]                       # '최근 300건만 보입니다 …' (있을 때만)
        self.help.setText((L.help, more + PV.HELP_BOARD, more + PV.HELP_TIME)[i])
        if i == 0:
            return
        cells = [_cells(db, c) for c in L.rows]
        if i == 1:
            self.board.draw(PV.board(db, L.rows, self.f.kind, self.f.done), cells, L.rows, [_due_html(x["due"]) for x in cells], L.sel, L.empty)
        else:
            tl = PV.timeline(db, L.rows)
            sel = next((n for n, c in enumerate(L.rows) if L.sel and c["id"] == L.sel["id"]), -1)
            self.tline.draw(tl, cells, sel, db.today, PV.span(db, tl), L.empty)

    # ---- 거르기 ----
    def _set(self, **kw) -> None:
        self.f = replace(self.f, **kw)
        self._list()

    def chip(self, i: int) -> None:
        """진행 중 · 지연 · 정체 · 끝난 건 (v6 chip onclick)."""
        f = self.f
        if i == 0:
            self.f = replace(f, late="", stale="", done=False)
        elif i == 1:
            self.f = replace(f, late="" if f.late else "1", stale="", done=False)
        elif i == 2:
            self.f = replace(f, stale="" if f.stale else "14", late="", done=False)
        else:
            self.f = replace(f, done=not f.done, late="", stale="", sel=None)
        self._list()

    def apply_filter(self, filt: dict) -> None:
        """다른 화면에서 (v6 dashGo('late')) — 지연 건만."""
        if filt.get("late"):
            self.f = PG.late_filter(self.f)
        self.refresh()

    def open_case(self, kind: str, rid) -> None:
        """다른 곳에서 이 건의 전체 이력 열기 (v6 progOpen) — 거르기를 풀고 그 건을 고름."""
        self.f = PG.prog_open(self.db, self.f, kind, rid)
        self.refresh()

    def select(self, kind: str, rid) -> None:
        """줄 누름 (v6 progSel) — 같은 건을 다시 누르면 닫음. 보기는 '전체' 로."""
        same = self.f.sel is not None and self.f.sel[1] == rid
        self._set(sel=None if same else (kind, rid), hk="")

    def close_hist(self) -> None:
        self.win.close()

    def _hist_closed(self) -> None:
        """이력 창을 닫음 (닫기 · ✕ · Esc) — 고른 건을 풂."""
        if self.f.sel is not None:
            self._set(sel=None, hk="")

    def _row_clicked(self, r: int, _c: int) -> None:
        if self.lst and r < len(self.lst.rows):
            c = self.lst.rows[r]
            self.select(c["kind"], c["id"])
            if self.f.sel is not None:
                self._show_win()

    def _row_open(self, r: int) -> None:
        """두 번 누름 · Enter — 이력 창을 엶 (이미 그 건이면 앞으로)."""
        if self.lst and r < len(self.lst.rows):
            c = self.lst.rows[r]
            if self.f.sel is not None and self.f.sel[1] == c["id"]:
                self._show_win()
            else:
                self._set(sel=(c["kind"], c["id"]), hk="")

    @staticmethod
    def _fill_combo(cb: QComboBox, items: list[tuple[str, str]], cur: str) -> None:
        cb.blockSignals(True)
        cb.clear()
        for val, lab in items:
            cb.addItem(lab, val)
        cb.setCurrentIndex(max(0, cb.findData(cur)))
        cb.blockSignals(False)

    # ---- 그리기 ----
    def refresh(self) -> None:
        self.todo.refresh()
        self._list()

    def _list(self) -> None:
        db, f = self.db, self.f
        L = self.lst = PG.prog_list(db, f)
        for b, (t, n, on) in zip(self.chips, L.chips):
            b.setText(f"{t} {n}".rstrip())
            b.setChecked(on)
        self.kind.blockSignals(True)
        self.kind.setCurrentIndex(max(0, self.kind.findData(f.kind)))
        self.kind.blockSignals(False)
        self._fill_combo(self.sup, [("", "전체 협력사")] + PG.sup_options(db), f.sup)
        self._fill_combo(self.owner, [("", "전체 담당")] + [(o, o) for o in L.owners], f.owner)
        if self.q.text() != f.q:
            self.q.blockSignals(True)
            self.q.setText(f.q)
            self.q.blockSignals(False)
        self.table.setHorizontalHeaderItem(3, QTableWidgetItem("끝난 날" if f.done else "기한"))
        t = self.table
        t.clearSpans()
        t.setRowCount(0)
        if not L.rows:
            t.setRowCount(1)
            it = QTableWidgetItem(L.empty)
            it.setTextAlignment(Qt.AlignCenter)
            it.setFlags(Qt.ItemIsEnabled)
            t.setItem(0, 0, it)
            t.setSpan(0, 0, 1, 4)
        else:
            t.setRowCount(len(L.rows))
        selc = L.sel
        for i, c in enumerate(L.rows):
            x = _cells(db, c)
            for col, txt in enumerate((x["name"], x["sup"], x["st"])):
                it = QTableWidgetItem(txt)
                it.setToolTip(x["title"])
                if col == 0:
                    fn = it.font()
                    fn.setBold(True)
                    it.setFont(fn)
                t.setItem(i, col, it)
            it = QTableWidgetItem()
            it.setData(HTML_ROLE, _due_html(x["due"]))
            it.setToolTip(x["due"].get("title") or x["due_title"] or x["title"])
            t.setItem(i, 3, it)
            if selc and selc["id"] == c["id"]:
                t.selectRow(i)
        if not (selc and any(selc["id"] == c["id"] for c in L.rows)):
            t.clearSelection()
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._draw_view()
        self._hist(selc)

    def _show_win(self) -> None:
        if not self.win.isVisible():
            self.win.show()
        self.win.raise_()
        self.win.activateWindow()

    def _hist(self, c: dict | None) -> None:
        self.hs = None
        if c is None:
            if self.win.isVisible():
                self.win.hide()
            return
        h = self.hs = PG.hist(self.db, c, self.f)
        self.win.setWindowTitle(f"진행 이력 — {h.h}")
        if not self.win.isVisible():               # 처음 열 때만 앞으로 (거르기 · 검색 중에 창이 입력을 빼앗지 않게)
            self._show_win()
        self.h_title.setText(h.h)
        self.h_sub.setText(h.sub)
        self.h_open.setText(h.open_t)
        why = A.a3_ready(self.db, PG.prog_bundle(self.db, c["kind"], c["id"]))     # A3 는 건이 종결된 뒤에만 (v6 a3Ready)
        self.h_a3.setEnabled(not why)
        self.h_a3.setToolTip(why or "경영진 보고용 한 장 (A3 가로)")
        self.h_a3_why.setText(why)
        self.h_a3_why.setVisible(bool(why))
        for lay in (self.flow, self.kbtns):
            while lay.count():
                it = lay.takeAt(0)
                wd = it.widget()
                if wd:
                    wd.setParent(None)         # 바로 떼어 냄 (다시 그릴 때 옛 단추가 남지 않게)
                    gone(wd)
        for k, done, t in h.flow:
            lab = QLabel(f"<b>{escape(k)}</b> <span style='color:{DONE_COL[done]}'>{'끝남' if done else '진행 중'}</span><br>"
                         f"<small>{escape(t)}</small>", textFormat=Qt.RichText)
            lab.setToolTip(t)
            lab.setFrameShape(QFrame.StyledPanel)
            lab.setContentsMargins(8, 4, 8, 4)
            self.flow.addWidget(lab)
        self.flow.addStretch(1)
        for k in h.kinds:
            b = QPushButton(k or "전체", checkable=True)
            b.setChecked(self.f.hk == k)
            b.clicked.connect(lambda _=False, k=k: self._set(hk=k))
            self.kbtns.addWidget(b)
        self.hauto.blockSignals(True)
        self.hauto.setChecked(self.f.hauto)
        self.hauto.blockSignals(False)
        ev = self.ev
        ev.clearSpans()
        ev.setRowCount(0)
        if not h.events:
            ev.setRowCount(1)
            it = QTableWidgetItem("조건에 맞는 기록이 없습니다.")
            it.setTextAlignment(Qt.AlignCenter)
            ev.setItem(0, 0, it)
            ev.setSpan(0, 0, 1, 5)
        else:
            ev.setRowCount(len(h.events))
        for i, e in enumerate(h.events):
            x = PG.event_cells(e, self.db.today)
            ev.setItem(i, 0, QTableWidgetItem(x["date"]))
            it = QTableWidgetItem(x["kind"])
            fn = it.font()
            fn.setBold(True)
            it.setFont(fn)
            ev.setItem(i, 1, it)
            ev.setItem(i, 2, QTableWidgetItem(x["text"] + (f"  (첨부 {x['att']})" if x["att"] else "")))
            lab = QLabel(f"<a href='#' style='color:{T['pri']}'>{escape(x['src'])}</a>", textFormat=Qt.RichText)
            lab.setToolTip("누르면 열림")
            lab.setContentsMargins(4, 0, 4, 0)
            lab.linkActivated.connect(lambda _, a=e["open"]: self.run(a))
            ev.setCellWidget(i, 3, lab)
            ev.setItem(i, 4, QTableWidgetItem(x["by"]))
        ev.resizeColumnsToContents()
        ev.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        ev.resizeRowsToContents()

    # ---- 출력 (PDF) ----
    def a3_report(self):
        """A3 보고서 (v6 a3Report) — 미리보기 창을 엶: 글을 고치고 넣을 사진을 고른 뒤 A3 가로 PDF 로 저장 (qis/ui/pages/a3_prev.py).
        돌려줌: 연 창 (None = 종결 전 · 만들 것 없음)."""
        c = self.lst.sel if self.lst else None
        if not c or A.a3_ready(self.db, PG.prog_bundle(self.db, c["kind"], c["id"])):
            return None
        from .a3_prev import A3Preview
        from .ncr_print import _write
        rd = self.db.files.get_many
        k = A.a3_kind(c["kind"])
        try:
            r = A.a3_html(self.db, k, c["id"], rd)
            photos = A.a3_photos(self.db, k, c["id"], rd) if r["html"] else []
        except RemoteError as e:
            self.note(f"첨부를 불러오지 못해 보고서를 만들지 않았습니다 — {e}")
            return None
        if not r["html"]:
            self.note(r["toast"])
            return None
        if self._a3 is not None:
            self._a3.close()
        self._a3 = A3Preview(self, r, photos, lambda parent, rr: _write(parent, rr, self.note))
        self._a3.finished.connect(lambda _r, d=self._a3: self._a3_closed(d))
        self._a3.show()
        self._a3.raise_()
        return self._a3

    def _a3_closed(self, d) -> None:
        if self._a3 is d:
            self._a3 = None

    def print_hist(self) -> str:
        """이력 출력 (v6 progPrint) — 오른쪽 전체 이력만 (지금 보기 · 자동 기록 설정 그대로) PDF 로."""
        c = self.lst.sel if self.lst else None
        if not c:
            return ""
        from .ncr_print import save_report
        return save_report(self, lambda: A.hist_print_html(self.db, c, self.f), self.note)

    def note(self, t: str) -> None:
        self.status_msg.setText(t)
