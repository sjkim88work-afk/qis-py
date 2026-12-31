"""불량 관리 — 목록 (v6.1 과 같은 칸 · 거르기 · 판정).

판정(심각도 · 단계 · 진행 · 다음 할 일 · 비용 · 구상)은 모두 qis/domain 의 규칙을 쓴다 (v6.1 과 같은 결과 — 골든 시험).
등록 · 수정 창은 defect_form.py (2단계-다). FAR · 사내 대책 · 비용 · 기록 창은 다음 단계에서 만든다.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTableView,
                               QVBoxLayout, QWidget)

from ...i18n import tr
from ...domain import Db, rules as R
from ...domain import contain as K
from ...domain import defect_list as L
from ...domain.js import locale_num, num, or_, truthy
from ...domain.progress import sup_name
from ..colfit import fit_columns
from ..rowfit import fit_rows
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..flow import FlowRow
from ..period import PeriodPick
from ..widgets import Combo, EmptyBox, list_panel, page, segment, toolbar
from ..theme import T

COLS = ["발생일", "발생처", "심각도", "부품", "차종", "협력사", "유형", "수량", "처리", "귀책", "비용(원)", "진행 · 다음 할 일", "담당", "상태"]
C_DATE, C_SRC, C_SEV, C_PART, C_MODEL, C_SUP, C_TYPE, C_QTY, C_DISP, C_RESP, C_COST, C_ACT, C_OWNER, C_STAGE = range(len(COLS))
SORT_ROLE = Qt.UserRole + 1
ID_ROLE = Qt.UserRole + 2
SEV_ORD = {"A": 0, "B": 1, "C": 2}


def sev_html(db: Db, d: dict) -> tuple[str, str]:
    """심각도 배지 (v6 sevBadge) — (HTML, 풍선 도움말)."""
    v = R.sev_of(db, d)
    tip = f"{v['score']}점" + (" · 강제 A: " + ", ".join(v["forced"]) if v["forced"] else "")
    if v["overridden"]:
        tip += f" · 수동 조정({v['auto']}→{v['grade']}): {v['reason']}"
    if v["locked"]:
        tip += " · 완료/NCR 발행 시점 등급 고정"
    return badge(f"{v['grade']} {v['score']}{'*' if v['overridden'] else ''}", "sv" + v["grade"]), tip


def part_html(db: Db, d: dict) -> str:
    if truthy(d.get("partNo")) or truthy(d.get("partName")):
        sub = " · ".join(str(x) for x in (d.get("partName"), d.get("model")) if truthy(x))      # 품명 · 차종
        h = f"<b>{escape(str(or_(d.get('partNo'), '')))}</b><br>{muted(sub)}"
    elif truthy(d.get("partTbd")) or R.inv_open(db, d):
        h = badge("원인 부품 조사 중", "warn")
    else:
        h = muted("원인 부품 없음")
    if truthy(d.get("model")) and not (truthy(d.get("partNo")) or truthy(d.get("partName"))):
        h += "<br>" + muted(str(d.get("model")))
    fg = or_(d.get("fgNo"), d.get("fgName"))
    if truthy(fg):
        q = f" ({locale_num(num(d['fgQty']))})" if truthy(d.get("fgQty")) else ""
        h += "<br>" + muted(f"▸ 발견: {fg}{q}", 11)
    return h


def resp_html(db: Db, d: dict) -> str:
    r = d.get("resp")
    h = badge("미정", "warn") if r == "미정" and not R.is_done(db, d) else escape(str(or_(r, "")))
    iv = d.get("inv") if isinstance(d.get("inv"), dict) else {}
    if r == "공동" and truthy(d.get("inv")) and iv.get("share") not in ("", None):
        h += "<br>" + muted(f"협력사 {locale_num(num(iv['share']))}%", 11)
    return h


def cost_html(db: Db, d: dict) -> str:
    t = L.cost_total(d)
    h = escape(L.won(t)) if truthy(t) else (badge("입력", "warn") if L.need_cost(db, d) else muted("0"))
    cs = L.claim_status(d)
    if cs:
        h += "<br>" + badge(cs, L.CLAIM_CLS[cs])
    return h


def act_html(db: Db, d: dict) -> tuple[str, str]:
    c = L.act_cell(db, d)
    rows = [f"<span style='color:{T['sub']};font-size:11px'>{escape(x.key)}</span>&nbsp;"
            + (badge(x.text, "link") if x.cls == "inf" and x.key in ("NCR", "RCA", "이슈") else badge(x.text, x.cls)) for x in c.lines]
    tip = ""
    if c.todos:
        more = f" <span style='color:{T['sub']}'>+{len(c.todos) - 1}</span>" if len(c.todos) > 1 else ""
        rows.append(f"<span style='color:{T['pri']};font-weight:600'>▶ {escape(c.todos[0].label)}</span>{more}")
        tip = "\n".join(f"{t.label} — {t.title}" for t in c.todos)
    else:
        rows.append(badge(c.note, "mut"))
    return "<br>".join(rows), tip


def stage_html(db: Db, d: dict) -> str:
    st, v, vd = L.stage_badges(db, d)
    log_n = len(d.get("logs") or [])
    # 누르면 진행 기록 창 (v6 의 기록 칩). 상태와 같은 줄에 — 따로 한 줄을 쓰면 모든 줄이 한 줄씩 높아짐
    return badge(st["label"], st["cls"]) + "&nbsp;" + muted(f"기록 {log_n or '+'}", 11) + (("<br>" + badge(v["label"], v["cls"])) if v else "")


class DefectModel(QAbstractTableModel):
    def __init__(self, db: Db):
        super().__init__()
        self.db = db
        self.rows: list[dict] = []
        self._cache: dict[tuple[int, int], tuple] = {}

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self.rows = rows
        self._cache.clear()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr(COLS[section])
        return None

    def _cell(self, r: int, c: int) -> tuple:
        """(글 또는 None, HTML 또는 None, 정렬 값, 풍선 도움말)."""
        key = (r, c)
        if key in self._cache:
            return self._cache[key]
        db, d = self.db, self.rows[r]
        txt = lambda k: str(or_(d.get(k), ""))  # noqa: E731
        if c == C_DATE:
            v = (txt("date"), None, txt("date"), "")
        elif c == C_SRC:
            v = (txt("source"), None, txt("source"), "")
        elif c == C_SEV:
            h, tip = sev_html(db, d)
            sv = R.sev_of(db, d)
            v = (None, h, (SEV_ORD.get(sv["grade"], 9), -num(sv["score"])), tip)
        elif c == C_PART:
            v = (None, part_html(db, d), str(or_(d.get("partNo"), d.get("partName"), "")), "")
        elif c == C_MODEL:
            v = (txt("model"), None, txt("model"), "")
        elif c == C_SUP:
            n = sup_name(db, d.get("supplierId"))
            v = (n, None, n, "")
        elif c == C_TYPE:
            v = (txt("type"), None, txt("type"), "")
        elif c == C_QTY:
            q = num(d.get("qty"))
            v = (locale_num(q), None, q, "")
        elif c == C_DISP:
            v = (txt("disposition"), None, txt("disposition"), "")
        elif c == C_RESP:
            v = (None, resp_html(db, d), txt("resp"), "")
        elif c == C_COST:
            v = (None, cost_html(db, d), L.cost_total(d), "")
        elif c == C_ACT:
            h, tip = act_html(db, d)
            c_ = L.act_cell(db, d)
            v = (None, h, (0 if c_.todos else 1, c_.todos[0].label if c_.todos else c_.note), tip)     # 정렬: 할 일이 있는 줄 먼저
        elif c == C_OWNER:
            v = (txt("owner"), None, txt("owner"), "")
        else:
            st = R.def_stage(db, d)
            v = (None, stage_html(db, d), (1 if st.get("done") else 0, st["label"]), "")
        self._cache[key] = v
        return v

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        text, html, sort, tip = self._cell(r, c)
        if role == Qt.DisplayRole:
            return text
        if role == HTML_ROLE:
            return html
        if role == SORT_ROLE:
            return sort
        if role == ID_ROLE:
            return self.rows[r].get("id")
        if role == Qt.ToolTipRole and tip:
            return tip
        if role == Qt.TextAlignmentRole:
            return int((Qt.AlignRight if c in (C_QTY, C_COST) else Qt.AlignLeft) | Qt.AlignTop)
        return None


class SortProxy(QSortFilterProxyModel):
    """표 머리를 누르면 정렬 (값의 종류에 맞게 — 수량은 숫자, 심각도는 A→C)."""

    def __init__(self):
        super().__init__()
        self.setSortRole(SORT_ROLE)

    def lessThan(self, a, b):
        x, y = a.data(SORT_ROLE), b.data(SORT_ROLE)
        try:
            return x < y
        except TypeError:
            return str(x) < str(y)


class DefectsPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = ""):
        super().__init__(objectName="page")
        self.db = db
        self.writer = writer
        self.readonly_reason = readonly_reason
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        S = db.settings

        # 보기 줄: 전체 · 귀책 조사 중 (v6 의 FAR 메뉴)
        views = FlowRow()               # 좁으면 줄바꿈 (v6 .row flex-wrap)
        self.add_btn = QPushButton("+ 불량 등록", objectName="primary")
        self.add_btn.setEnabled(writer is not None)
        self.add_btn.setToolTip("" if writer is not None else "보기 전용 — " + (readonly_reason or "저장할 수 없습니다"))
        self.add_btn.clicked.connect(lambda: self.open_form(None))
        views.addWidget(self.add_btn)
        # 탭: 할 일 (처음) · 진행 중 · 끝난 건 · 전체 · 귀책 조사 중 — 열면 지금 할 불량이 급한 순으로 (2026-12-31 사용성 점검)
        self.work = "todo"
        self.v_work = {k: QPushButton(checkable=True, autoExclusive=True) for k, _ in L.WORK}
        self.v_all = self.v_work[""]
        self.v_inv = QPushButton(checkable=True, autoExclusive=True)
        self.v_work["todo"].setChecked(True)
        for k, b in self.v_work.items():
            b.clicked.connect(lambda _=False, k=k: self.set_work(k))
        self.v_inv.clicked.connect(self._view_changed)
        segment(views, [*self.v_work.values(), self.v_inv])
        views.addStretch(1)
        self.status_msg = QLabel(objectName="muted")
        self.status_msg.setWordWrap(True)
        views.addWidget(self.status_msg, 2)
        v.addLayout(views)

        box, pv = list_panel()
        bar, bh = toolbar()
        bh.addWidget(QLabel("기간", objectName="muted"))
        self.period = PeriodPick(lambda: db.today)
        self.d_from, self.d_to = self.period.d_from, self.period.d_to
        bh.addWidget(self.period)
        self.sup = Combo()
        self.sup.addItem("전체 협력사", "")
        for sp in sorted(db.c["suppliers"], key=lambda x: str(x.get("name") or "")):
            self.sup.addItem(str(or_(sp.get("name"), sp.get("id"))), sp.get("id"))
        self.typ = Combo()
        self.typ.addItem("전체 유형", "")
        for t in S.get("defectTypes") or []:
            self.typ.addItem(t, t)
        self.sev = Combo()
        self.sev.addItem("전체 심각도", "")
        for g in ("A", "B", "C"):
            self.sev.addItem(f"{g} ({R.RESP[g]})", g)
        self.status = Combo()
        for val, lab in L.STATUS_OPTS:
            self.status.addItem(lab, val)
        self.q = QLineEdit(placeholderText="검색 (부품 · 납품일 · 내용 · 담당)")
        self.q.setMinimumWidth(220)
        self.q.setMaximumWidth(420)
        for wdg in (self.sup, self.typ, self.sev, self.status):
            bh.addWidget(wdg)
            wdg.currentIndexChanged.connect(lambda _: self.refresh())
        self.period.changed.connect(self.refresh)
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(self.refresh)
        self.q.textChanged.connect(lambda _: self._deb.start())
        bh.addWidget(self.q)
        self.clear_btn = QPushButton("거르기 풀기", toolTip="고른 거르기와 검색을 모두 지웁니다")
        self.clear_btn.clicked.connect(self.clear_filters)
        bh.addWidget(self.clear_btn)
        bh.addStretch(1)
        pv.addWidget(bar)

        self.sumbar = QLabel(objectName="sumbar")
        self.sumbar.setTextFormat(Qt.RichText)
        self.filt_note = QLabel(objectName="muted")                 # 거르는 중 — 모두 N건 중 M건
        sr = QHBoxLayout()
        sr.setContentsMargins(0, 0, 0, 0)
        sr.addWidget(self.sumbar)
        sr.addWidget(self.filt_note)
        sr.addStretch(1)
        sr.addWidget(QLabel("줄을 두 번 누르면 상세 · 파란 글과 상태 · 비용 칸은 한 번 누름", objectName="muted"))
        pv.addLayout(sr)
        self.model = DefectModel(db)
        self.proxy = SortProxy()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setItemDelegate(HtmlDelegate(self.table))
        self.table.setSortingEnabled(True)
        hh0 = self.table.horizontalHeader()
        hh0.setSortIndicatorShown(True)                 # 어느 열로 정렬했는지 보임
        hh0.setSortIndicatorClearable(True)             # 세 번째 누르면 처음 순서 (급한 순 · 발생일 순) 로
        hh0.setSortIndicator(-1, Qt.AscendingOrder)
        hh0.moveSection(C_STAGE, C_SEV + 1)             # '상태' 와 '진행 · 다음 할 일' 을 앞쪽 (심각도 옆) 에 — 창이 좁아도 화면 밖으로 나가지 않게
        hh0.moveSection(hh0.visualIndex(C_ACT), C_SEV + 2)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        self.table.setVerticalScrollMode(QTableView.ScrollPerPixel)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setStretchLastSection(False)
        self.table.doubleClicked.connect(self._open)
        self.table.clicked.connect(self._clicked)
        pv.addWidget(self.table, 1)
        self.empty = EmptyBox(self.table)
        pv.addWidget(self.empty, 1)
        from PySide6.QtWidgets import QStackedWidget
        from .inv import InvView
        self.stack = QStackedWidget()
        self.stack.addWidget(box)
        self.inv_view = InvView(db, self.open_inv, self.open_form)
        self.stack.addWidget(self.inv_view)
        v.addWidget(self.stack, 1)
        self.refresh()

    # ---- 거르기 ----
    def current_filter(self) -> L.DefectFilter:
        return L.DefectFilter(frm=self.d_from.iso(), to=self.d_to.iso(), sup=self.sup.currentData() or "",
                              status=self.status.currentData() or "", type=self.typ.currentData() or "",
                              sev=self.sev.currentData() or "", q=self.q.text())

    def apply_filter(self, f: dict) -> None:
        """대시보드 숫자를 눌렀을 때 (v6 dashGo): 거르기를 모두 풀고 받은 것만 건 채로 불량 목록 (보기: 전체).
        keep: 받은 칸만 바꾸고 다른 거르기 · 보기는 그대로 — 입고 내역의 '불량 N' (v6 state.df={...state.df, q, from:'', to:''}),
        COPQ '귀책 미정 비용' 의 '목록' (v6 state.df={...state.df, status:'inv', from:''})."""
        if f.get("keep"):
            ws = (self.q, self.status)
            for wdg in ws:
                wdg.blockSignals(True)
            self.period.set_range(f.get("from"), f.get("to"))
            if "q" in f:
                self.q.setText(f["q"])
            if "status" in f:
                self.status.setCurrentIndex(max(0, self.status.findData(f["status"])))
            for wdg in ws:
                wdg.blockSignals(False)
            self.refresh()
            return
        for wdg in (self.sup, self.typ, self.sev, self.status, self.q):
            wdg.blockSignals(True)
        self.period.set_range(f.get("from", ""), f.get("to", ""))
        for wdg, k in ((self.sup, "sup"), (self.typ, "type"), (self.sev, "sev"), (self.status, "status")):
            wdg.setCurrentIndex(max(0, wdg.findData(f.get(k, ""))))
        self.q.setText("")
        for wdg in (self.sup, self.typ, self.sev, self.status, self.q):
            wdg.blockSignals(False)
        self.work = ""
        self.v_all.setChecked(True)
        self._view_changed()

    def set_work(self, work: str) -> None:
        """할 일 · 진행 중 · 끝난 건 · 전체 탭."""
        self.work = work if work in self.v_work else ""
        self.v_work[self.work].setChecked(True)
        self._view_changed()

    def filtered(self) -> bool:
        f = self.current_filter()
        return bool(f.frm or f.to or f.sup or f.status or f.type or f.sev or f.q.strip())

    def clear_filters(self) -> None:
        """거르기 · 검색을 모두 지움 (탭은 그대로)."""
        work, inv = self.work, self.v_inv.isChecked()
        self.apply_filter({})
        if inv:
            self.v_inv.setChecked(True)
            self._view_changed()
        else:
            self.set_work(work)

    def select_id(self, did: str | None) -> bool:
        """그 불량의 줄을 고르고 보이게 함 (저장한 뒤)."""
        for r, d in enumerate(self.model.rows):
            if d.get("id") == did:
                ix = self.proxy.mapFromSource(self.model.index(r, 0))
                self.table.selectRow(ix.row())
                self.table.scrollTo(ix)
                return True
        return False

    def _view_changed(self):
        """보기: 전체(불량 목록) · 귀책 조사 중(v6 의 FAR 목록)."""
        self.stack.setCurrentIndex(1 if self.v_inv.isChecked() else 0)
        self.refresh()

    def refresh(self) -> None:
        db = self.db
        self.period.set_years(d.get("date") for d in db.defects)
        base = L.filter_defects(db, self.current_filter())
        rows = L.work_rows(db, base, self.work)             # 탭 — 할 일 · 진행 중은 급한 순, 나머지는 발생일 최근 순
        self.model.set_rows(rows)                           # 표 머리로 고른 정렬은 그대로 둠
        self.table.setColumnHidden(C_OWNER, len({str(d.get("owner") or "") for d in db.defects}) <= 1)     # 담당이 한 사람뿐이면 열을 숨김
        self.table.setColumnHidden(C_MODEL, True)           # 차종은 부품 칸의 둘째 줄에 (열을 줄임)
        fit_columns(self.table, C_ACT, ((C_PART, 230), (C_ACT, 260), (C_STAGE, 240), (C_SUP, 160), (C_TYPE, 140)))   # 남는 너비는 '진행 · 다음 할 일' (마감 2)
        fit_rows(self.table)
        self.empty.show_for(None if rows else self._empty_what())
        gc = {"A": 0, "B": 0, "C": 0}
        for d in rows:
            gc[R.sev_of(db, d)["grade"]] += 1
        qty = cost = 0
        for d in rows:
            qty = qty + num(d.get("qty"))
            cost = cost + L.cost_total(d)
        self.sumbar.setText(
            f"심각도 {badge('A ' + str(gc['A']), 'svA')} &nbsp;{badge('B ' + str(gc['B']), 'svB')} &nbsp;{badge('C ' + str(gc['C']), 'svC')}"
            f" &nbsp;·&nbsp; <b>{len(rows):,}</b>건 · 수량 <b>{locale_num(qty)}</b> · 비용 <b>{L.won(cost)}</b>원")
        self.filt_note.setText(tr("거르는 중 — 모두 {}건 중 {}건").format(f"{len(db.defects):,}", f"{len(base):,}") if self.filtered() else "")
        self.clear_btn.setVisible(self.filtered())
        inv_open = sum(1 for d in db.defects if R.inv_open(db, d))
        late = L.inv_late_n(db)
        n = L.work_counts(db, base)                         # 거르기를 건 뒤의 건수 — 표와 맞음
        for k, lab in L.WORK:
            self.v_work[k].setText(f"{tr(lab)} {n[k]:,}")
        self.v_inv.setText(f"귀책 조사 중 {inv_open:,}" + (f" · 지연 {late}" if late else ""))
        if self.stack.currentIndex() == 1:
            self.inv_view.refresh()

    def _empty_what(self) -> tuple:
        """빈 목록의 안내와 다음에 할 일."""
        if self.db.defects and self.work and not self.filtered():
            what = {"todo": "지금 할 일이 있는 불량이 없습니다.", "wait": "진행 중인 (회신 · 검증을 기다리는) 불량이 없습니다.", "done": "끝난 불량이 없습니다."}
            return what[self.work], "전체 보기", lambda: self.set_work("")
        if self.db.defects:
            return "조건에 맞는 불량이 없습니다.", "조건 모두 지우기", self.clear_filters
        if self.writer is None:
            return "등록한 불량이 없습니다.", "", None
        return ("등록한 불량이 없습니다.\n불량을 등록하면 여기에서 귀책 판정, NCR 발행, 비용을 이어서 처리합니다.",
                "+ 불량 등록", lambda: self.open_form(None))

    # ---- 등록 · 수정 창 ----
    def _open(self, index: QModelIndex):
        did = index.data(ID_ROLE)
        if self.db.by_id("defects", did):
            self.open_form(did)

    def _clicked(self, index: QModelIndex):
        """'진행 · 다음 할 일' 칸을 누르면 그 칸의 링크 · 할 일 차림표 (v6 의 칸 안 링크 · 단추)."""
        if index.column() == C_COST:          # 비용 칸 → 비용 · 구상 창 (v6 의 칸 링크)
            self.open_cost(index.data(ID_ROLE))
            return
        if index.column() == C_STAGE:         # 상태 칸의 '기록' → 진행 기록 창
            self.open_log(index.data(ID_ROLE))
            return
        if index.column() != C_ACT:
            return
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu
        did = index.data(ID_ROLE)
        d = self.db.by_id("defects", did)
        if not d:
            return
        c = L.act_cell(self.db, d)
        m = QMenu(self)
        for x in c.lines:
            a = m.addAction(f"{x.key} · {x.text}")
            self._bind(a, x.target)
        for i, t_ in enumerate(c.todos):
            a = m.addAction(("▶ " if i == 0 else "   ") + t_.label + (f" — {t_.title}" if t_.title else ""))
            self._bind(a, t_.action)
        m.addSeparator()
        self._bind(m.addAction("비용 · 구상"), ("cost", did))
        self._bind(m.addAction("진행 기록"), ("log", did))
        m.addAction("불량 상세").triggered.connect(lambda: self.open_form(did))
        m.exec(QCursor.pos())

    def _bind(self, act, target):
        kind, rid = target
        if kind == "far":
            act.triggered.connect(lambda: self.open_inv(rid, ""))
        elif kind == "ica":
            act.triggered.connect(lambda: self.open_ica(rid))
        elif kind == "cost":
            act.triggered.connect(lambda: self.open_cost(rid))
        elif kind == "log":
            act.triggered.connect(lambda: self.open_log(rid))
        elif kind == "ncr":
            act.triggered.connect(lambda: self.open_ncr(rid))
        elif kind == "ncr_new":
            act.triggered.connect(lambda: self.new_ncr(rid))
        elif kind == "rca":
            act.triggered.connect(lambda: self.open_case(rid))
        elif kind == "rca_new":
            act.triggered.connect(lambda: self.new_case(rid))
        else:
            act.setEnabled(False)
            act.setText(act.text() + "  (이 버전에 없음)")

    def open_inv(self, did: str, stage: str = ""):
        from .inv import InvDialog
        dlg = InvDialog(self.db, self.writer, did, stage=stage, parent=self, notify=self.status_msg.setText,
                        readonly_reason=self.readonly_reason)
        if dlg.exec():
            self.refresh()
            self.inv_view.refresh()
        return dlg

    def open_ica(self, did: str):
        from .ica import IcaDialog
        while True:                       # 재대책 뒤에는 v6 처럼 창을 다시 엶
            dlg = IcaDialog(self.db, self.writer, did, parent=self, notify=self.status_msg.setText,
                            readonly_reason=self.readonly_reason)
            ok = dlg.exec()
            if ok:
                self.refresh()
                self.inv_view.refresh()
            if not (ok and dlg.reopen):
                return dlg

    def open_cost(self, did: str):
        from .cost import CostDialog
        dlg = CostDialog(self.db, self.writer, did, parent=self, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        if dlg.exec():
            self.refresh()
        return dlg

    def open_log(self, did: str):
        from .logbook import LogDialog
        dlg = LogDialog(self.db, self.writer, did, parent=self, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        dlg.exec()
        if dlg.changed:
            self.refresh()
            self.inv_view.refresh()
        return dlg

    def open_ncr(self, nid: str):
        from .ncr_form import open_ncr_window
        dlg = open_ncr_window(self, self.db, self.writer, nid, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        if dlg.changed:
            self.refresh()
        return dlg

    def new_ncr(self, did: str):
        """불량에서 NCR 발행 (v6 ncrFromDefect)."""
        from .ncr_form import issue_from_defect
        dlg = issue_from_defect(self, self.db, self.writer, did, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        if dlg is not None and dlg.changed:
            self.refresh()
        return dlg

    def open_case(self, cid: str):
        from .rca_case import open_case_window
        dlg = open_case_window(self, self.db, self.writer, cid, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        if dlg is not None and dlg.changed:
            self.refresh()
        return dlg

    def new_case(self, did: str) -> bool:
        """불량에서 RCA 요청 (v6 czFromDefect)."""
        from .rca_new import from_defect
        ch = from_defect(self, self.db, self.writer, did, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        if ch:
            self.refresh()
            self.inv_view.refresh()
        return ch

    def open_form(self, rid: str | None):
        from .defect_form import DefectForm
        dlg = DefectForm(self.db, self.writer, rid, self, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        if dlg.exec():
            self.refresh()
            sid = dlg.saved_id or rid
            if sid and not self.select_id(sid) and self.stack.currentIndex() == 0 and self.db.by_id("defects", sid):
                self.set_work("")                       # 지금 탭에 없으면 (예: 저장해서 끝난 건이 됨) 전체 탭에서 고름
                self.select_id(sid)
        return dlg
