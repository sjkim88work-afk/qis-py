"""NCR / 8D — 목록 (v6.1 과 같은 칸 · 거르기 · 순서 · 표시).

칸의 글 · 색 · 지연 줄 · 단계는 qis/domain/ncr_list.py 가 만든다 (v6.1 과 같은 결과 — tests/test_ncr_list_golden.py).
두 번 누르면 NCR 창 (ncr_form.py — 목록의 처음 화면: 발행 정보 · 회신 · 검증). 상태 칸을 누르면 진행 기록 창 (바로 저장).
빠른 처리 (ncr_actions.py): 통보 칸 → 통보 완료, 회신일 칸 → 회신 접수 · 재회신 접수, 줄의 오른쪽 단추 차림표 → 창 열기 · 독촉 기록 · 진행 기록.
아직 없는 것: 인쇄 — 3단계-다.
"""
from __future__ import annotations

from typing import Callable

from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView, QLabel, QLineEdit, QPushButton, QTableView, QVBoxLayout, QWidget

from ...i18n import tr
from ...domain import Db
from ...domain import ncr_actions as A
from ...domain import ncr_list as N
from ...domain.js import or_
from ..colfit import fit_columns
from ..rowfit import fit_rows
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..flow import FlowRow
from ..period import PeriodPick
from ..widgets import Combo, EmptyBox, list_panel, page, toolbar
from ..theme import T
from .defects import ID_ROLE, SORT_ROLE, SortProxy

C_NO, C_DATE, C_SUP, C_PART, C_MODEL, C_TITLE, C_ST, C_NOTIFY, C_DUE, C_REPLY, C_VERIFY, C_LINKS, C_OWNER = range(len(N.HEAD))
LATE_BG = QColor(T["red_bg"])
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
        return tr(N.HEAD[section]) if orientation == Qt.Horizontal and role == Qt.DisplayRole else None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        row, n = self.cells[r], self.rows[r]
        if role == HTML_ROLE:
            h = cell_html(row["cells"][c])
            if c == C_ST:
                h += f"<br><span style='color:{T['sub']};font-size:10px'>{mini_html(self.db, n)}</span><br>" + muted(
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
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav: Callable[[str, dict | None], object] | None = None):
        super().__init__(objectName="page")
        self.nav = nav or (lambda key, filt=None: None)
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = FlowRow()                 # 좁으면 줄바꿈 (v6 .row flex-wrap)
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
        self.offer_btn = QPushButton()               # 안내와 함께 고를 수 있는 일 (v6 offerAction — 12초 뒤 숨김)
        self.offer_btn.hide()
        self.offer_btn.clicked.connect(self._offer_go)
        self._offer_fn = None
        self._offer_timer = QTimer(self, singleShot=True, interval=12000)
        self._offer_timer.timeout.connect(self.offer_btn.hide)
        top.addWidget(self.offer_btn)
        v.addLayout(top)
        box, pv = list_panel()
        bar, bh = toolbar()
        self.status = Combo()
        for val, lab in N.STATUS_OPTS:
            self.status.addItem(lab, val)
        self.sup = Combo()
        self.sup.addItem("전체 협력사", "")
        for sp in sorted(db.c["suppliers"], key=lambda x: str(x.get("name") or "")):
            self.sup.addItem(str(or_(sp.get("name"), sp.get("id"))), sp.get("id"))
        self.typ = Combo()
        self.typ.addItem("전체 유형", "")
        for t in N.REQ_TYPES:
            self.typ.addItem(t, t)
        self.period = PeriodPick(lambda: db.today)
        self.d_from, self.d_to = self.period.d_from, self.period.d_to
        self.q = QLineEdit(placeholderText="검색 (번호 · 제목 · 부품 · 협력사 · 담당 · 차종)")
        self.q.setMinimumWidth(240)
        self.q.setMaximumWidth(420)
        for wdg in (self.status, self.sup, self.typ):
            bh.addWidget(wdg)
            wdg.currentIndexChanged.connect(lambda _: self.refresh())
        bh.addWidget(QLabel("발행일", objectName="muted"))
        bh.addWidget(self.period)
        self.period.changed.connect(self.refresh)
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
        self.table.doubleClicked.connect(lambda ix: self.open_form(ix.data(ID_ROLE)))
        self.table.clicked.connect(self._clicked)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        pv.addWidget(self.table, 1)
        self.empty = EmptyBox(self.table)
        pv.addWidget(self.empty, 1)
        v.addWidget(box, 1)
        from .ncr_actions import Actions
        self.actions = Actions(self, db, writer, self.status_msg.setText, self.refresh, open_form=lambda nid, mode: self.open_form(nid, mode),
                               offer=self.offer, on_start=self.hide_offer)
        self.refresh()

    def apply_filter(self, f: dict) -> None:
        """대시보드 숫자를 눌렀을 때 (v6 dashGo): 협력사 · 유형 · 기간 · 검색을 풀고 상태만 건 NCR 목록.
        NCR 대응 현황에서 오면 협력사(sup) · 발행일(from, to) 도 검."""
        for wdg in (self.status, self.sup, self.typ, self.q):
            wdg.blockSignals(True)
        self.status.setCurrentIndex(max(0, self.status.findData(f.get("status", ""))))
        self.sup.setCurrentIndex(max(0, self.sup.findData(f["sup"])) if f.get("sup") else 0)
        self.typ.setCurrentIndex(0)
        self.period.set_range(f.get("from", ""), f.get("to", ""))
        self.q.setText("")
        for wdg in (self.status, self.sup, self.typ, self.q):
            wdg.blockSignals(False)
        self.refresh()

    def current_filter(self) -> N.NcrFilter:
        return N.NcrFilter(status=self.status.currentData() or "", q=self.q.text(), sup=self.sup.currentData() or "",
                           type=self.typ.currentData() or "", frm=self.d_from.iso(), to=self.d_to.iso())

    def refresh(self) -> None:
        self.period.set_years(n.get("issueDate") for n in self.db.ncrs)
        rows = N.filter_ncrs(self.db, self.current_filter())
        self.model.set_rows(rows)
        fit_columns(self.table, C_TITLE, ((C_TITLE, 260), (C_SUP, 160), (C_PART, 200)))   # 남는 너비는 제목 (마감 2)
        fit_rows(self.table)
        self.count.setText(f"{len(rows)}/{len(self.db.ncrs)}건")
        self.empty.show_for(None if rows else self._empty_what())

    def _empty_what(self) -> tuple:
        """빈 목록의 안내와 다음에 할 일."""
        if self.db.ncrs:
            return "조건에 맞는 NCR이 없습니다.", "조건 모두 지우기", lambda: self.apply_filter({})
        if self.writer is None:
            return "발행한 NCR이 없습니다.", "", None
        if not self.db.c["suppliers"]:
            return "발행한 NCR이 없습니다.\nNCR을 보낼 협력사를 먼저 등록하세요.", "협력사 등록", lambda: self.nav("master", {"tab": "sup"})
        if not self.db.defects:
            return "발행한 NCR이 없습니다.\n불량을 먼저 등록하고, 불량 목록에서 ‘NCR 발행’을 누르세요.", "불량 관리 열기", lambda: self.nav("defect", None)
        return ("발행한 NCR이 없습니다.\n불량 목록에서 ‘NCR 발행’을 누르면 불량 내용이 채워집니다. 공정 감사나 PPM 초과는 여기서 바로 발행합니다.",
                "불량 관리 열기", lambda: self.nav("defect", None))

    def _clicked(self, index: QModelIndex):
        """상태 칸 → 진행 기록, 통보 칸의 '통보 완료' · 회신일 칸의 '회신 접수' · '재회신 접수' (v6 칸 안의 단추)."""
        nid = index.data(ID_ROLE)
        btns = self.buttons(nid)
        if index.column() == C_ST:
            self.open_log(nid)
        elif index.column() == C_NOTIFY and "통보 완료" in btns:
            self.actions.notify_done(nid)
        elif index.column() == C_REPLY and ("회신 접수" in btns or "재회신 접수" in btns):
            self.actions.reply(nid)

    def buttons(self, nid: str) -> list[str]:
        n = self.db.by_id("ncrs", nid)
        return N.cells(self.db, n)["buttons"] if n else []

    def menu_items(self, nid: str) -> list[tuple[str, Callable]]:
        """줄의 차림표 (오른쪽 단추): 창 열기 · 빠른 처리 · 진행 기록."""
        n = self.db.by_id("ncrs", nid)
        if not n:
            return []
        b, ok = self.buttons(nid), self.writer is not None
        out = [(f"열기 — {MODE_KO[m]}", (lambda m=m: self.open_form(nid, m))) for m in ("issue", "reply", "verify")
               if MODE_KO[m] in b]
        if ok:
            out += [(x, (lambda x=x: self.actions.notify_done(nid) if x == "통보 완료" else self.actions.reply(nid)))
                    for x in ("통보 완료", "회신 접수", "재회신 접수") if x in b]
            if A.can_nudge(self.db, nid):                 # v6 대시보드와 같이 회신 지연 건에만
                out.append(("독촉 기록", lambda: self.actions.nudge(nid)))
            if A.can_force(self.db, nid):
                out.append(("강제 종결", lambda: self.actions.force(nid)))
            elif A.can_unforce(self.db, nid):
                out.append(("강제 종결 취소", lambda: self.actions.unforce(nid)))
        out.append(("진행 기록", lambda: self.open_log(nid)))
        return out

    def _menu(self, pos) -> None:
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu
        ix = self.table.indexAt(pos)
        if not ix.isValid():
            return
        m = QMenu(self)
        for lab, fn in self.menu_items(ix.data(ID_ROLE)):
            m.addAction(lab).triggered.connect(fn)
        m.exec(QCursor.pos())

    def offer(self, label: str, fn: Callable[[], object]) -> None:
        """안내 옆에 단추 하나 (v6 offerAction) — 누르면 fn, 12초 뒤 사라짐."""
        self.offer_btn.setText(label)
        self._offer_fn = fn
        self.offer_btn.show()
        self._offer_timer.start()

    def hide_offer(self) -> None:
        self._offer_fn = None
        self.offer_btn.hide()
        self._offer_timer.stop()

    def _offer_go(self) -> None:
        fn, self._offer_fn = self._offer_fn, None
        self.offer_btn.hide()
        self._offer_timer.stop()
        if fn:
            fn()

    def open_form(self, nid: str | None, mode: str | None = None):
        """NCR 창 — nid 가 없으면 새 NCR 발행."""
        from .ncr_form import open_ncr_window
        self.hide_offer()                                # 다른 창을 열면 앞의 '지금 평가하기'는 숨김
        if nid and not self.db.by_id("ncrs", nid):
            return None
        dlg = open_ncr_window(self, self.db, self.writer, nid, mode, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        if dlg.changed:
            self.refresh()
        if dlg.follow:                                   # 종결 뒤 — 끝나지 않은 불량 열기 · 이슈 종결 (v6 ncrAfterClose 의 offerAction)
            kind, rid, label = dlg.follow
            self.offer(label, (lambda: self.open_defect(rid)) if kind == "defect" else (lambda: self.open_issue(rid)))
        return dlg

    def open_defect(self, did: str):
        from .defect_form import DefectForm
        self.hide_offer()
        if not self.db.by_id("defects", did):
            return None
        dlg = DefectForm(self.db, self.writer, did, parent=self, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        dlg.exec()
        if dlg.saved_id:
            self.refresh()
        return dlg

    def open_issue(self, iid: str):
        """이슈 상세 창 — 후속 건이 다 끝났으니 '종결'이 먼저 보임 (v6 issOpen)."""
        from .issue_form import open_issue
        self.hide_offer()
        dlg = open_issue(self, self.db, self.writer, iid, notify=self.status_msg.setText, readonly_reason=self.readonly_reason)
        if dlg is not None and dlg.changed:
            self.refresh()
        return dlg

    def open_log(self, nid: str):
        from .logbook import LogDialog
        self.hide_offer()
        if not self.db.by_id("ncrs", nid):
            return None
        dlg = LogDialog(self.db, self.writer, nid, parent=self, notify=self.status_msg.setText, readonly_reason=self.readonly_reason, kind="ncr")
        dlg.exec()
        if dlg.changed:
            self.refresh()
        return dlg
