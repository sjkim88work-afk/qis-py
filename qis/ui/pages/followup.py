"""협력사 F/U — 첫 화면. 끝나지 않은 건을 한 줄에 한 건씩: 단계 · 일정 · 지금 할 일 · 빠진 것 · 단추.

탭: 협력사 (협력사 부적합) · 내부 (RCA · 정기검사 · 사내 불량 — 예전 진행 현황) · 끝난 건. 줄의 '이력' 단추 = 전체 이력 창 (A3 보고서도 거기서).

판정과 글은 qis/domain/followup.py. 단추를 누르면 바로 그 일 (독촉 · 통보 완료 · 평가 …), 줄을 두 번 누르면 그 단계의 창이 열림.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QStyle, QStyledItemDelegate,
                               QStyleOptionViewItem, QTableView, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import followup as F
from ...domain.js import or_
from ...i18n import tr
from ..acts import ActRunner
from ..colfit import fit_columns
from ..flow import FlowRow
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..rowfit import fit_rows
from ..start_card import StartCard
from ..theme import T
from ..widgets import add_title, Combo, list_panel, NoteLabel, page, segment, toolbar
from .issues import Kpi
from .todo import TodoBox

HEAD = ["협력사 · 부적합", "어디까지 진행되었나", "일정", "지금 할 일", "빠진 것", "", "", ""]
C_CASE, C_STEPS, C_DUE, C_DO, C_MISS, C_BTN, C_HIST, C_MORE = range(len(HEAD))
HEAD_TAB = {"in": {C_CASE: "건"}, "done": {C_CASE: "건", C_DUE: "끝난 날", C_DO: "결과"}}
HIST = "이력"
MORE = "⋯"             # 그 줄의 다른 일 (회신 접수 · 진행 기록 …) — 오른쪽 단추 차림표와 같음
MORE_TIP = "다른 일 — 회신 접수 · 통보 완료 · 진행 기록 · 전체 이력 (줄에서 오른쪽 단추를 눌러도 같음)"
SHOW = {"sup": (("", "전체"), ("sup", "협력사에 요청할 것"), ("me", "내가 처리할 것"), ("late", "기한 지난 것"), ("soon", "7일 안에 기한"),
                ("miss", "빠진 정보 · 자료")),
        "in": (("", "전체"), ("late", "기한 지난 것"), ("soon", "7일 안에 기한")), "done": (("", "전체"),)}
EMPTY = {"sup": "끝나지 않은 협력사 부적합이 없습니다.", "in": "끝나지 않은 내부 건이 없습니다.", "done": "끝난 건이 없습니다."}
ROW_ROLE = Qt.UserRole + 40
STEP_W = 58            # 단계 한 칸의 너비
STEP_MIN = 44          # 창이 좁아 표가 넘치면 여기까지 줄임 (단추 · 이력이 잘리지 않게 — 2026-12-31 사용성 점검)
MISS_MAX = 3
NEED_WRITER = ("ncrQuickNotify", "ncrNudge", "ncrFromDefect")


class FuModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.rows: list[F.Row] = []
        self.can_write = True
        self.tab = "sup"

    def set_rows(self, rows: list[F.Row]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEAD)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation != Qt.Horizontal or role != Qt.DisplayRole:
            return None
        return tr(HEAD_TAB.get(self.tab, {}).get(section, HEAD[section]))

    def button(self, r: F.Row) -> tuple[str, tuple]:
        """단추 (글, 할 일). 보기 전용이면 저장하는 단추 대신 열기."""
        return (F.OPEN, r.go) if not self.can_write and r.act and r.act[0] in NEED_WRITER else (r.btn, r.act)

    def html(self, r: F.Row, c: int) -> str | None:
        if c == C_CASE:
            tag = f" {badge(r.tag, 'warn' if self.tab == 'sup' else 'mut')}" if r.tag else ""
            return f"<b>{escape(r.sup)}</b> {muted(r.no)}{tag}<br>{escape(' · '.join(x for x in (r.part, r.what) if x))}"
        if c == C_DUE:
            return badge(*F.due_badge(r)) + (f"<br>{badge(r.nudged, 'ok')}" if r.nudged else "")     # 독촉한 건은 한눈에
        if c == C_DO:
            do = escape(r.do) if r.who == "wait" else f"<b>{escape(r.do)}</b>"
            return do + (f"<br>{muted(r.detail)}" if r.detail else "")
        if c == C_MISS:
            if not r.missing:
                return badge("없음", "ok")
            more = len(r.missing) - MISS_MAX
            return "<br>".join(badge(x, "warn") for x in r.missing[:MISS_MAX]) + (f" {muted(f'외 {more}개')}" if more > 0 else "")
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r, c = self.rows[index.row()], index.column()
        if role == ROW_ROLE:
            return r
        if role == HTML_ROLE:
            return self.html(r, c)
        if role == Qt.ToolTipRole:
            if c == C_STEPS:
                return "\n".join(f"{x['l']}: {x['t']}" for x in r.steps)
            if c == C_MISS and r.missing:
                return "\n".join(r.missing)
            if c == C_MORE:
                return tr(MORE_TIP)
        if role == Qt.AccessibleTextRole:             # 그림으로 그리는 칸도 읽어 주게
            if c == C_STEPS:
                return ", ".join(f"{x['l']} {x['t']}" for x in r.steps)
            if c == C_BTN:
                return self.button(r)[0]
            if c == C_HIST:
                return HIST
            if c == C_MORE:
                return tr(MORE_TIP)
        return None


def _back(dg: QStyledItemDelegate, p: QPainter, option, index) -> None:
    """칸 바탕 · 줄 사이 선 · 고른 줄 (다른 칸과 같은 스타일로)."""
    opt = QStyleOptionViewItem(option)
    dg.initStyleOption(opt, index)
    opt.text = ""
    style = opt.widget.style() if opt.widget else QApplication.style()
    style.drawControl(QStyle.CE_ItemViewItem, opt, p, opt.widget)


class StepsDelegate(QStyledItemDelegate):
    """단계 칸 — 동그라미 (끝남 ✓ · 지남 ! · 지금 ● · 남음 ○) 와 이름 · 날짜."""

    def sizeHint(self, option, index):
        r = index.data(ROW_ROLE)
        return QSize(STEP_W * (len(r.steps) if r is not None else len(F.STEPS)) + 12, 64)

    def paint(self, p: QPainter, option, index):
        r = index.data(ROW_ROLE)
        _back(self, p, option, index)
        if r is None:
            return
        col = {"done": T["ok"], "late": T["red"], "cur": T["pri"], "todo": T["mute3"], "skip": T["mute3"]}
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        rect = option.rect
        w = min(STEP_W, (rect.width() - 8) / len(r.steps))
        y = rect.center().y() - 19
        xs = [rect.left() + 4 + w * (i + 0.5) for i in range(len(r.steps))]
        for i in range(1, len(xs)):
            on = r.steps[i]["st"] == "done" and r.steps[i - 1]["st"] in ("done", "skip")
            p.setPen(QPen(QColor(T["ok"] if on else T["line2"]), 2))
            p.drawLine(QPointF(xs[i - 1] + 8, y), QPointF(xs[i] - 8, y))
        small = QFont(option.font)
        small.setPixelSize(11)
        bold = QFont(small)
        bold.setBold(True)
        wide: list[tuple] = []
        for x, st in zip(xs, r.steps):
            c = QColor(col[st["st"]])
            full = st["st"] in ("done", "late", "cur")
            p.setPen(QPen(c, 1.6))
            p.setBrush(c if full else QColor(T["card"]))
            p.drawEllipse(QPointF(x, y), 7, 7)
            p.setPen(QPen(QColor(T["on_pri"]), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if st["st"] == "done":
                p.drawPolyline([QPointF(x - 3, y), QPointF(x - 1, y + 2.4), QPointF(x + 3.2, y - 2.6)])
            elif st["st"] == "late":
                p.drawLine(QPointF(x, y - 3.4), QPointF(x, y + 0.6))
                p.drawPoint(QPointF(x, y + 3.4))
            hot = st["st"] in ("late", "cur")
            p.setFont(bold if hot else small)
            p.setPen(c if hot else QColor(T["ink"] if st["st"] == "done" else T["sub"]))
            fm = p.fontMetrics()
            for k, t in enumerate((st["l"], st["t"])):
                over = 10 if hot and k else 0          # '재회신 D+13' 은 옆 칸 ('–') 으로 조금 넘어가도 됨
                box = QRectF(x - w / 2 - over, y + 11 + k * 16, w + 2 * over, 16)
                txt = fm.elidedText(tr(t), Qt.ElideRight, int(w) + 2 * over)
                if over:
                    wide.append((box, txt, QFont(p.font()), QColor(p.pen().color())))      # 옆 칸 글 위에 겹치지 않게 맨 나중에
                else:
                    p.drawText(box, Qt.AlignCenter, txt)
        sel = bool(option.state & QStyle.State_Selected)
        for box, txt, f, c in wide:
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(txt)
            if not sel and tw > w:                     # 칸보다 긴 글만 — 옆 칸의 날짜를 가리고 씀
                p.fillRect(QRectF(box.center().x() - tw / 2 - 2, box.top(), tw + 4, box.height()), QColor(T["card"]))
            p.setPen(c)
            p.drawText(box, Qt.AlignCenter, txt)
        p.restore()


class ButtonDelegate(QStyledItemDelegate):
    """단추 칸 — 협력사에 요청할 것 (독촉) 은 채운 단추, 나머지는 옅은 단추."""

    def _font(self, option) -> QFont:
        f = QFont(option.font)
        f.setBold(True)
        return f

    def sizeHint(self, option, index):
        from PySide6.QtGui import QFontMetrics
        r = index.data(ROW_ROLE)
        t = self.label(index, r) if r is not None else ""
        return QSize(QFontMetrics(self._font(option)).horizontalAdvance(tr(t)) + 36, 40)

    def label(self, index, r: F.Row) -> str:
        return HIST if index.column() == C_HIST else MORE if index.column() == C_MORE else index.model().button(r)[0]

    def paint(self, p: QPainter, option, index):
        r = index.data(ROW_ROLE)
        _back(self, p, option, index)
        if r is None:
            return
        lab = self.label(index, r)
        strong = r.who == "sup" and lab not in (F.OPEN, HIST, MORE) and not r.nudged_today      # 오늘 독촉한 건은 옅게
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self._font(option))
        w = p.fontMetrics().horizontalAdvance(tr(lab)) + 28
        box = QRectF(option.rect.left() + 4, option.rect.center().y() - 14, w, 28)
        p.setPen(QPen(QColor(T["pri"] if strong else T["ctl"]), 1))
        p.setBrush(QColor(T["pri"] if strong else (T["btn2"] or T["card"])))
        rad = min(14, max(T["r_btn"], 3))
        p.drawRoundedRect(box, rad, rad)
        p.setPen(QColor(T["on_pri"] if strong else T["ink"]))
        p.drawText(box, Qt.AlignCenter, tr(lab))
        p.restore()


class FuTable(QTableView):
    """Enter 로도 그 줄의 단추를 누름 (마우스 없이). 너비가 바뀌면 resized (열을 다시 나눔)."""
    resized = Signal()

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        if e.size().width() != e.oldSize().width():
            self.resized.emit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.currentIndex().isValid():
            self.clicked.emit(self.currentIndex())
            return
        super().keyPressEvent(e)

    def viewportEvent(self, e):
        if e.type() == QEvent.MouseMove:
            self.viewport().setCursor(Qt.PointingHandCursor if self.indexAt(e.position().toPoint()).isValid() else Qt.ArrowCursor)
        return super().viewportEvent(e)


class FollowupPage(QWidget, ActRunner):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav=None, admin: bool = True):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.nav = nav or (lambda key, filt=None: None)
        self.view, self.tab, self.ro = "", "sup", writer is None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = FlowRow()
        add_title(top, "협력사 F/U")
        self.count = QLabel(objectName="muted")
        top.addWidget(self.count)
        top.addStretch(1)
        self.add_btn = QPushButton("+ 불량 등록", objectName="primary")
        self.add_btn.setEnabled(writer is not None)
        self.add_btn.clicked.connect(lambda: self.run(("editDefect",)))
        top.addWidget(self.add_btn)
        v.addLayout(top)
        self.status_msg = NoteLabel()
        v.addWidget(self.status_msg)
        self.start = StartCard(db, self.nav, lambda: self.run(("editDefect",)), ro=writer is None, admin=admin)
        v.addWidget(self.start)
        tr_ = QHBoxLayout()                 # 협력사 / 내부 / 끝난 건 (2026-12-31 — 진행 현황 메뉴를 이 화면으로 합침)
        self.tabs = {k: QPushButton(lab, checkable=True, autoExclusive=True) for k, lab in F.TABS}
        for k, b in self.tabs.items():
            b.clicked.connect(lambda _=False, k=k: self.set_tab(k))
        self.tabs["sup"].setChecked(True)
        segment(tr_, list(self.tabs.values()))
        tr_.addStretch(1)
        v.addLayout(tr_)
        self.todo = TodoBox(self)           # 이슈 · 신속대응 · 정기검사 등 오늘 챙길 일 — 내부 탭에서만
        v.addWidget(self.todo)
        kr = QHBoxLayout()
        self.kpis = {k: Kpi(lambda k=k: self.set_view("" if self.view == k else k), compact=True) for k in F.VIEWS}
        for k in self.kpis.values():
            kr.addWidget(k, 1)
        self.kpi_row = QWidget()
        kr.setContentsMargins(0, 0, 0, 0)
        self.kpi_row.setLayout(kr)
        v.addWidget(self.kpi_row)
        box, pv = list_panel()
        bar, bh = toolbar()
        self.show_ = Combo()
        for val, lab in SHOW["sup"]:
            self.show_.addItem(lab, val)
        self.show_.currentIndexChanged.connect(lambda _: self.set_view(self.show_.currentData()))
        self.sup, self.owner = Combo(), Combo()
        self.q = QLineEdit(placeholderText="검색 (협력사 · 번호 · 부품 · 할 일)")
        self.q.setMinimumWidth(220)
        self.q.setMaximumWidth(420)
        bh.addWidget(self.show_)
        for wdg in (self.sup, self.owner):
            bh.addWidget(wdg)
            wdg.currentIndexChanged.connect(lambda _: self._fill())
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(self._fill)
        self.q.textChanged.connect(lambda _: self._deb.start())
        bh.addWidget(self.q)
        self.clear_btn = QPushButton("거르기 풀기", toolTip="고른 거르기와 검색을 모두 지웁니다")
        self.clear_btn.clicked.connect(self.clear_filters)
        bh.addWidget(self.clear_btn)
        bh.addStretch(1)
        bh.addWidget(QLabel("급한 순 · 줄을 두 번 누르면 그 단계의 창이 열립니다", objectName="muted"))
        pv.addWidget(bar)
        self.model = FuModel()
        self.model.can_write = writer is not None
        t = self.table = FuTable()
        t.setModel(self.model)
        t.setItemDelegate(HtmlDelegate(t))
        t.setItemDelegateForColumn(C_STEPS, StepsDelegate(t))
        t.setItemDelegateForColumn(C_BTN, ButtonDelegate(t))
        t.setItemDelegateForColumn(C_HIST, ButtonDelegate(t))
        t.setItemDelegateForColumn(C_MORE, ButtonDelegate(t))
        self._refit = QTimer(self, singleShot=True, interval=0)
        self._refit.timeout.connect(self._fit_cols)
        t.resized.connect(self._refit.start)
        t.setMouseTracking(True)
        t.setShowGrid(False)
        t.setWordWrap(False)
        t.verticalHeader().hide()
        t.setSelectionBehavior(QTableView.SelectRows)
        t.setSelectionMode(QTableView.SingleSelection)
        t.setEditTriggers(QTableView.NoEditTriggers)
        t.setVerticalScrollMode(QTableView.ScrollPerPixel)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        t.clicked.connect(self._clicked)
        t.doubleClicked.connect(self._opened)           # 줄은 두 번 눌러 엶 — 모든 목록이 같음 (2026-12-31 사용자 결정)
        t.setContextMenuPolicy(Qt.CustomContextMenu)
        t.customContextMenuRequested.connect(self._menu)
        pv.addWidget(t, 1)
        self.empty = QLabel(objectName="muted", alignment=Qt.AlignCenter, wordWrap=True)
        self.empty.setMinimumHeight(120)
        pv.addWidget(self.empty, 1)
        v.addWidget(box, 1)
        self.refresh()

    # ---- ActRunner ----
    def note(self, t: str) -> None:
        self.status_msg.setText(t)

    # ---- 거르기 ----
    def set_view(self, view: str) -> None:
        self.view = view
        self.show_.blockSignals(True)
        self.show_.setCurrentIndex(max(0, self.show_.findData(view)))
        self.show_.blockSignals(False)
        self._fill()

    def set_tab(self, tab: str, view: str = "") -> None:
        """협력사 / 내부 / 끝난 건. 탭을 바꾸면 보기 거르기는 풀림 (탭마다 고를 것이 다름)."""
        self.tab = self.model.tab = tab if tab in self.tabs else "sup"
        self.tabs[self.tab].setChecked(True)
        self.show_.blockSignals(True)
        self.show_.clear()
        for val, lab in SHOW[self.tab]:
            self.show_.addItem(lab, val)
        self.show_.blockSignals(False)
        self.show_.setVisible(self.tab != "done")
        self.kpi_row.setVisible(self.tab == "sup")
        self.table.setColumnHidden(C_MISS, self.tab != "sup")
        self.table.setColumnHidden(C_BTN, self.tab == "done")
        self.table.setColumnHidden(C_MORE, self.tab != "sup")       # 다른 일 (회신 접수 등) 은 협력사 건에만 있음
        self.table.setColumnHidden(C_STEPS, self.tab == "done")     # 끝난 건은 단계가 없음 — 끝난 날과 결과만
        self.model.headerDataChanged.emit(Qt.Horizontal, 0, len(HEAD) - 1)
        self.refresh_opts()
        self._todo_show()
        self.set_view(view)

    def _todo_show(self) -> None:
        self.todo.setVisible(self.tab == "in" and bool(self.todo.rows))

    def filtered(self) -> bool:
        return bool(self.view or self.sup.currentData() or self.owner.currentData() or self.q.text().strip())

    def clear_filters(self) -> None:
        """거르기 · 검색을 모두 지움 (탭은 그대로)."""
        for wdg in (self.sup, self.owner, self.q):
            wdg.blockSignals(True)
        self.sup.setCurrentIndex(0)
        self.owner.setCurrentIndex(0)
        self.q.setText("")
        for wdg in (self.sup, self.owner, self.q):
            wdg.blockSignals(False)
        self.set_view("")

    def apply_filter(self, f: dict) -> None:
        late = bool(f.get("late"))        # 예전 진행 현황의 '지연만' — 협력사 탭에 지난 건이 있으면 거기, 없으면 내부 탭
        tab = f.get("tab") or ("in" if late and not any(r.late for r in F.rows(self.db)) else "sup")
        if tab != self.tab:
            self.set_tab(tab)
        for wdg in (self.sup, self.owner, self.q):
            wdg.blockSignals(True)
        self.refresh_opts()
        self.sup.setCurrentIndex(max(0, self.sup.findData(f.get("sup") or "")))
        self.owner.setCurrentIndex(0)
        self.q.setText("")
        for wdg in (self.sup, self.owner, self.q):
            wdg.blockSignals(False)
        self.set_view("late" if late else f.get("view", ""))

    def refresh_opts(self) -> None:
        """협력사 · 담당 고르기 — 지금 목록에 있는 것만. 고른 것은 그대로."""
        rs = F.rows(self.db) if self.tab == "sup" else F.in_rows(self.db) if self.tab == "in" else []    # 끝난 건은 검색으로
        for cb, first, items in ((self.sup, "전체 협력사", sorted({(r.sup, r.sup_id) for r in rs if r.sup_id})),
                                 (self.owner, "전체 담당", sorted({(r.owner, r.owner) for r in rs if r.owner}))):
            cur = cb.currentData()
            cb.blockSignals(True)
            cb.clear()
            cb.addItem(first, "")
            for lab, val in items:
                cb.addItem(str(or_(lab, val)), val)
            cb.setCurrentIndex(max(0, cb.findData(cur)))
            cb.blockSignals(False)

    def refresh(self) -> None:
        self.start.refresh()
        self.todo.refresh()
        self._todo_show()
        self.refresh_opts()
        self._fill()

    def _fill(self) -> None:
        every = F.tab_rows(self.db, self.tab)
        base = F.pick(self.db, "", self.sup.currentData() or "", self.owner.currentData() or "", self.q.text(), self.tab)
        n = F.tab_counts(self.db)
        for k, lab in F.TABS:
            self.tabs[k].setText(f"{tr(lab)} {n[k]}" if k in n else tr(lab))
        for k, x in (F.kpis(base).items() if self.tab == "sup" else ()):
            self.kpis[k].set(x)
            on = self.view == k                       # 고른 칸 표시
            if bool(self.kpis[k].property("on")) != on:
                self.kpis[k].setProperty("on", on)
                self.kpis[k].style().unpolish(self.kpis[k])
                self.kpis[k].style().polish(self.kpis[k])
        rs = [r for r in base if F.in_view(r, self.view)]
        self.model.set_rows(rs)
        more = f" 중 {len(rs)}건 보임" if len(rs) != len(every) else ""
        day, n = self.db.today, len(every)
        self.count.setText(f"{day} · 끝나지 않은 협력사 부적합 {n}건{more}" if self.tab == "sup"
                           else f"{day} · 끝나지 않은 내부 건 {n}건{more}" if self.tab == "in" else f"{day} · 끝난 건 {n}건{more}")
        self.table.setVisible(bool(rs))
        self.empty.setVisible(not rs)
        self.empty.setText(EMPTY[self.tab] if not every else "조건에 맞는 건이 없습니다. '거르기 풀기' 를 누르거나 거르기를 바꿔 보세요.")
        self.clear_btn.setVisible(self.filtered())
        if rs:
            self._fit_cols()
            fit_rows(self.table)

    def _fit_cols(self) -> None:
        """열 너비. 표가 창보다 넓으면 단계 열을 줄여 (한 칸 STEP_MIN 까지) 단추 · 이력이 잘리지 않게 함.
        사용자가 단계 열을 끌어서 정했으면 그대로 둠."""
        from ..colwidth import saved_cols
        t = self.table
        if not self.model.rows or not t.isVisible():
            return
        fit_columns(t, C_DO, ((C_CASE, 300), (C_MISS, 190), (C_DO, 214)), ((C_CASE, 200), (C_DO, 210)))      # 할 일 열: 좁을 때 214, 남으면 늘어남
        if C_STEPS in saved_cols(t) or t.isColumnHidden(C_STEPS):
            return
        hh = t.horizontalHeader()
        over = sum(hh.sectionSize(c) for c in range(hh.count()) if not hh.isSectionHidden(c)) - t.viewport().width()
        if over > 0:
            n = max((len(r.steps) for r in self.model.rows), default=len(F.STEPS))
            t.setColumnWidth(C_STEPS, max(STEP_MIN * n + 12, t.columnWidth(C_STEPS) - over))

    # ---- 누르기 ----
    def _clicked(self, ix: QModelIndex) -> object:
        r = ix.data(ROW_ROLE)
        if r is None:
            return None
        if ix.column() == C_HIST:
            return self._history(r)
        if ix.column() == C_MORE:
            return self._menu_for(r)
        return self.run(self.model.button(r)[1]) if ix.column() == C_BTN else None      # 다른 칸은 고르기만 — 여는 것은 두 번 (_opened)

    def _opened(self, ix: QModelIndex) -> object:
        """줄을 두 번 누름 → 그 건을 엶. 단추 칸 (할 일 · 이력 · ⋯) 은 한 번 누르기가 이미 처리함."""
        r = ix.data(ROW_ROLE)
        if r is None or ix.column() in (C_BTN, C_HIST, C_MORE):
            return None
        return self.run(r.go)

    def menu_items(self, r: F.Row) -> list[tuple[str, object]]:
        """오른쪽 단추 차림표."""
        if r.kind != "ncr":
            return ([("열기", lambda: self.run(r.go))] + ([("진행 기록", lambda: self.run(("openLog", r.id)))] if r.kind == "defect" else [])
                    + [("전체 이력 · A3 보고서", lambda: self._history(r))])
        from ...domain import ncr_list as N
        n = self.db.by_id("ncrs", r.id)
        out = [("열기", lambda: self.run(r.go))]
        if self.writer is not None and n:
            b = N.cells(self.db, n)["buttons"]
            if "통보 완료" in b:
                out.append(("통보 완료", lambda: self.run(("ncrQuickNotify", r.id))))
            for x in ("회신 접수", "재회신 접수"):
                if x in b:
                    out.append((x, lambda: self.run(("ncrQuickReply", r.id))))
            if r.ask:
                out.append(("독촉 기록", lambda: self.run(("ncrNudge", r.id))))
        out.append(("전체 이력 · A3 보고서", lambda: self._history(r)))
        return out

    def _history(self, r: F.Row) -> bool:
        """전체 이력 창 (이슈부터 RCA 까지 한 줄로 · A3 보고서) — 주 창이 엶 (qis/ui/nav.py)."""
        from .. import nav as prog_nav
        return bool(r.hist) and prog_nav.prog_open(*r.hist)

    def _menu(self, pos) -> None:
        self._menu_for(self.table.indexAt(pos).data(ROW_ROLE))

    def _menu_for(self, r) -> None:
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu
        if r is None:
            return
        m = QMenu(self)
        for lab, fn in self.menu_items(r):
            m.addAction(lab).triggered.connect(lambda _=False, fn=fn: fn())
        m.exec(QCursor.pos())
