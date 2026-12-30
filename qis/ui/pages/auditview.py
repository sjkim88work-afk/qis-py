"""심사 현황 — 2자 · 3자 심사 요구 사항마다 기록이 갖춰졌는지. 세는 것은 qis/domain/auditview.py (기록에서 자동으로).

줄을 누르면 센 기록의 목록이 열리고, 거기서 기록을 누르면 그 창이 열린다. 제목 · 근거 · 메모는 '요구 사항 수정' 에서 고친다.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import auditview as AV
from ..acts import ActRunner
from ..colfit import fit_columns
from ..fit import fit_dialog
from ..flow import FlowRow
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..rowfit import fit_rows
from ..theme import T
from ..undo import Track
from ..widgets import NoteLabel, add_title, grow_text, list_panel, page, segment, toolbar
from .issue_form import _confirm
from .issues import Kpi

ST = {"gap": ("보완 필요", "bad"), "wait": ("진행 중", "warn"), "ok": ("갖춤", "ok")}
KEY_ROLE = Qt.UserRole + 60


def _table(cols: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().hide()
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setSelectionMode(QTableWidget.SingleSelection)
    t.setShowGrid(False)
    t.setWordWrap(True)
    t.setItemDelegate(HtmlDelegate(t))
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    return t


def _put(t: QTableWidget, r: int, cells: list[tuple[str, str]], key=None) -> None:
    for c, (text, html) in enumerate(cells):
        it = QTableWidgetItem(text)
        it.setData(HTML_ROLE, html)
        it.setData(KEY_ROLE, key)
        t.setItem(r, c, it)


class AuditViewPage(ActRunner, QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav=None):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.ro = writer is None
        self.nav = nav or (lambda key, filt=None: None)
        self.tab, self.view, self.rs = AV.TABS[0][0], "", []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = FlowRow()
        add_title(top, "심사 현황")
        top.addWidget(QLabel("숫자는 QIS 기록에서 자동으로 셉니다. 근거 조항은 ISO 9001:2015 · IATF 16949:2016 기준입니다.", objectName="muted", wordWrap=True), 1)
        self.b_new = QPushButton("+ 요구 사항 추가", objectName="primary")
        self.b_new.clicked.connect(lambda: self.edit(None))
        self.b_new.setVisible(not self.ro)
        top.addWidget(self.b_new)
        v.addLayout(top)
        self.status_msg = NoteLabel()
        v.addWidget(self.status_msg)
        kr = QHBoxLayout()
        self.kpis = {k: Kpi(lambda k=k: self.set_view("" if self.view == k else k), compact=True) for k in AV.VIEWS}
        for k in self.kpis.values():
            kr.addWidget(k, 1)
        v.addLayout(kr)
        box, pv = list_panel()
        bar, bh = toolbar()
        self.b_tab = {}
        for k, lab, _ in AV.TABS:
            b = self.b_tab[k] = QPushButton(lab, checkable=True, checked=k == self.tab)
            b.clicked.connect(lambda _=False, k=k: self.set_tab(k))
        segment(bh, list(self.b_tab.values()))
        bh.addWidget(QLabel("<b>연도</b>"))
        self.year = QComboBox()
        self.year.currentIndexChanged.connect(lambda _: self._fill())
        bh.addWidget(self.year)
        self.status = QComboBox()
        for val, lab in (("", "전체 상태"), ("gap", "보완 필요"), ("wait", "진행 중"), ("none", "기록 없음 · 확인 전"), ("ok", "기록 갖춤")):
            self.status.addItem(lab, val)
        self.status.currentIndexChanged.connect(lambda _: self.set_view(self.status.currentData()))
        bh.addWidget(self.status)
        self.hidden = QCheckBox("숨긴 요구 사항도 보기")
        self.hidden.toggled.connect(lambda _: self._fill())
        bh.addWidget(self.hidden)
        bh.addStretch(1)
        pv.addWidget(bar)
        t = self.table = _table(["상태", "요구 사항", "근거 조항", "QIS 기록", "갖춤 / 전체", "먼저 볼 것"])
        t.cellClicked.connect(lambda r, _c: self._go(r))
        t.cellActivated.connect(lambda r, _c: self._go(r))          # Enter
        pv.addWidget(t, 1)
        self.empty = QLabel("이 탭에 보일 요구 사항이 없습니다. '+ 요구 사항 추가' 로 고객사 요구를 더할 수 있습니다.", objectName="muted", alignment=Qt.AlignCenter)
        pv.addWidget(self.empty, 1)
        v.addWidget(box, 1)
        self.refresh()

    def note(self, m: str) -> None:
        self.status_msg.setText(m)

    def y(self) -> str:
        return self.year.currentData() or self.db.today[:4]

    def set_tab(self, tab: str) -> None:
        self.tab = tab
        for k, b in self.b_tab.items():
            b.setChecked(k == tab)
        self.set_view("")

    def set_view(self, view: str) -> None:
        self.view = view or ""
        self.status.blockSignals(True)
        self.status.setCurrentIndex(max(0, self.status.findData(self.view)))
        self.status.blockSignals(False)
        self._fill()

    def refresh(self) -> None:
        cur = self.year.currentData()
        self.year.blockSignals(True)
        self.year.clear()
        for y in AV.years(self.db):
            self.year.addItem(y + "년", y)
        self.year.setCurrentIndex(max(0, self.year.findData(cur or self.db.today[:4])))
        self.year.blockSignals(False)
        self._fill()

    def _fill(self) -> None:
        groups = next(g for k, _, g in AV.TABS if k == self.tab)
        self.rs = [r for r in AV.reqs(self.db, self.y(), self.hidden.isChecked()) if r.group in groups]
        for k, x in AV.kpis([r for r in self.rs if not r.hide]).items():
            self.kpis[k].set(x)
        t = self.table
        t.clearSpans()
        t.setRowCount(0)
        for g, lab in AV.GROUPS:
            rs = [r for r in self.rs if r.group == g and (not self.view or r.state == self.view)]
            if not rs:
                continue
            i = t.rowCount()
            head = len(groups) > 1                  # 묶음이 둘인 탭만 제목 줄
            t.setRowCount(i + head + len(rs))
            if head:
                _put(t, i, [(lab, f"<b>{escape(lab)}</b>")])
                t.item(i, 0).setBackground(QColor(T["bg"]))
                t.item(i, 0).setFlags(Qt.ItemIsEnabled)
                t.setSpan(i, 0, 1, t.columnCount())
            for n, r in enumerate(rs, i + head):
                _put(t, n, self._cells(r), r.key)
        t.setVisible(t.rowCount() > 0)
        self.empty.setVisible(t.rowCount() == 0)
        fit_columns(t, 5, ((1, 260), (2, 220), (3, 260)), ((5, 240),))
        fit_rows(t)

    def _cells(self, r: AV.Req) -> list[tuple[str, str]]:
        txt, cls = r.badge
        gap = [x for x in r.items if x.st == "gap"]
        first = "" if not gap else " · ".join(x for x in (gap[0].who, gap[0].sup, gap[0].why) if x) + (f" 외 {len(gap) - 1}건" if len(gap) > 1 else "")
        cnt = "" if r.manual is not None or not r.items else f"{r.n('ok')} / {len(r.items)}"
        title = f"<b>{escape(r.title)}</b>" + (" " + badge("숨김", "mut") if r.hide else "")
        return [(txt, badge(txt, cls)), (r.title, title), (r.src, muted(r.src)), (r.how, escape(r.how)), (cnt, escape(cnt)),
                (first or r.note, escape(first) if first else muted(r.note))]

    def _go(self, i: int) -> None:
        it = self.table.item(i, 0)
        key = it.data(KEY_ROLE) if it is not None else None
        if key:
            self.open(key)

    def open(self, key: str) -> "ReqWindow | ReqDialog | None":
        """자동으로 세는 요구 사항은 기록 목록, 직접 확인하는 것은 바로 수정 창."""
        r = next((x for x in self.rs if x.key == key), None)
        if r is None:
            return None
        if r.manual is not None:
            return self.edit(key)
        dlg = ReqWindow(self, r)
        dlg.exec()
        return dlg

    def edit(self, key: str | None) -> "ReqDialog | None":
        if self.ro:
            return None
        dlg = ReqDialog(self, key)
        dlg.exec()
        if dlg.saved:
            self.refresh()
            if key is None:
                self.set_tab("etc")                # 더한 요구 사항이 있는 탭
        return dlg


class ReqWindow(QDialog):
    """요구 사항 하나에 센 기록 — 보완할 것부터. 누르면 그 기록의 창 (화면으로 옮겨 가는 것이면 이 창을 닫음)."""

    def __init__(self, host: AuditViewPage, r: AV.Req):
        super().__init__(host)
        self.host, self.key = host, r.key
        self.setWindowTitle(f"심사 현황 — {r.title}")
        fit_dialog(self, 860, 640, "audit_req")
        v = QVBoxLayout(self)
        self.head = QLabel(textFormat=Qt.RichText, wordWrap=True)
        v.addWidget(self.head)
        self.table = _table(["상태", "번호 · 이름", "협력사", "내용"])
        self.table.cellClicked.connect(lambda i, _c: self._go(i))
        self.table.cellActivated.connect(lambda i, _c: self._go(i))
        v.addWidget(self.table, 1)
        self.empty = QLabel("이 해에 해당하는 기록이 없습니다.", objectName="muted", alignment=Qt.AlignCenter)
        v.addWidget(self.empty, 1)
        h = QHBoxLayout()
        self.b_edit = QPushButton("요구 사항 수정")
        self.b_edit.setVisible(not host.ro)
        self.b_edit.clicked.connect(lambda: (host.edit(self.key), self.draw()))
        h.addWidget(self.b_edit)
        h.addStretch(1)
        b = QPushButton("닫기")
        b.clicked.connect(self.accept)
        h.addWidget(b)
        v.addLayout(h)
        self.draw()

    def draw(self) -> None:
        r = next((x for x in self.host.rs if x.key == self.key), None)
        if r is None:                       # 숨김 — 목록에서 빠짐
            self.accept()
            return
        self.head.setText(f"<b>{escape(r.title)}</b> {badge(*r.badge)}<br>{muted(' · '.join(x for x in (r.src, r.how) if x))}"
                          + (f"<br>{escape(r.note)}" if r.note else ""))
        self.items = sorted(r.items, key=lambda x: list(ST).index(x.st))
        t = self.table
        t.setRowCount(0)
        t.setRowCount(len(self.items))
        for i, x in enumerate(self.items):
            _put(t, i, [(ST[x.st][0], badge(*ST[x.st])), (x.who, f"<b>{escape(x.who)}</b>"), (x.sup, escape(x.sup)), (x.why, escape(x.why))])
        t.setVisible(bool(self.items))
        self.empty.setVisible(not self.items)
        fit_columns(t, 3, ((1, 300), (2, 180)), ((3, 220),))
        fit_rows(t)

    def _go(self, i: int) -> None:
        if not 0 <= i < len(self.items) or not self.items[i].go:
            return
        go = self.items[i].go
        if go[0] == "go":
            self.accept()
        self.host.run(go)
        if go[0] != "go":
            self.draw()


class ReqDialog(QDialog):
    """요구 사항 추가 · 수정 — 제목 · 근거 · 메모 · 숨김, 직접 확인하는 것은 그 해의 상태."""

    def __init__(self, host: AuditViewPage, key: str | None):
        super().__init__(host)
        self.host, self.key, self.saved = host, key, False
        r = next((x for x in AV.reqs(host.db, host.y(), True) if x.key == key), None)
        self.manual = r is None or r.manual is not None
        self.setWindowTitle("요구 사항 수정" if key else "요구 사항 추가")
        fit_dialog(self, 560, 420, "audit_req_form")
        v = QVBoxLayout(self)
        f = QFormLayout()
        v.addLayout(f)
        self.title = QLineEdit(r.title if r else "")
        self.title.setPlaceholderText("예) 협력사 변경점 사전 승인")
        self.src = QLineEdit(r.src if r else "")
        self.src.setPlaceholderText("예) 고객사 품질 매뉴얼 5.2")
        self.note = grow_text(QPlainTextEdit(r.note if r else ""), 90)
        self.note.setPlaceholderText("보여 줄 자료의 위치나 확인한 내용")
        f.addRow("요구 사항 *", self.title)
        f.addRow("근거", self.src)
        self.status = QComboBox()
        for val, lab in AV.MANUAL:
            self.status.addItem(lab, val)
        if self.manual:
            self.status.setCurrentIndex(max(0, self.status.findData(r.manual if r else "")))
            f.addRow(f"{host.y()}년 상태", self.status)
        f.addRow("메모", self.note)
        self.hide_ = QCheckBox("이 요구 사항 숨기기")
        self.hide_.setChecked(bool(r and r.hide))
        self.hide_.setVisible(bool(key))
        v.addWidget(self.hide_)
        v.addStretch(1)
        bb = QDialogButtonBox()
        if key and key.startswith("c_"):
            self.b_del = bb.addButton("삭제", QDialogButtonBox.DestructiveRole)
            self.b_del.clicked.connect(self.remove)
        ok = bb.addButton("저장", QDialogButtonBox.AcceptRole)
        ok.setObjectName("primary")
        bb.addButton("취소", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def save(self) -> bool:
        v = {"title": self.title.text(), "src": self.src.text(), "note": self.note.toPlainText(), "hide": self.hide_.isChecked()}
        if self.manual:
            v["status"] = self.status.currentData()
        changes, err, _key = AV.save(self.host.db, self.key, v, self.host.y())
        return self._send(changes, err, "요구 사항을 저장했습니다")

    def remove(self) -> bool:
        if not _confirm(self, "요구 사항을 삭제할까요?", f"'{self.title.text()}' 과 확인한 상태를 모두 지웁니다.", ok="삭제"):
            return False
        return self._send(AV.delete(self.host.db, self.key), "", "요구 사항을 삭제했습니다", undo=True)

    def _send(self, changes: list, err: str, msg: str, undo: bool = False) -> bool:
        warns: list = []
        tr = Track(self.host.db, self.host.writer)
        if not err:
            ok, err, warns = tr.save(changes, main=("doc", "settings"))
            err = "" if ok else err
        if err:
            QMessageBox.warning(self, "저장하지 못했습니다", err)
            return False
        self.saved = True
        if undo:
            tr.offer(msg)
        self.host.note(" · ".join([msg, *warns]))
        self.accept()
        return True
