"""협력사 심사 (내가 협력사에 가서 하는 2자 심사) — 협력사별 심사 계획 · 실시 결과 · 보고서 첨부와 지적 사항 (불량 NCR 과 따로).

판정 · 번호 · 저장 전 확인은 qis/domain/supaudit.py. 목록은 두 가지 보기: 심사 (한 줄 = 심사 한 번) · 지적 사항 (한 줄 = 지적 하나).
줄을 누르면 심사 창 (계획 · 결과 · 보고서 · 지적 카드) 이 열린다. 첨부는 창의 '저장' 때 기록과 함께 저장한다.
"""
from __future__ import annotations

import copy
from html import escape

from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ... import attach as A
from ...domain import Db
from ...domain import supaudit as SA
from ...write.attach import FileOps
from ..attach_box import AttachBox, head
from ..colfit import fit_columns
from ..dates import DateField
from ..fit import fit_dialog
from ..flow import FlowRow
from ..period import PeriodPick
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..rowfit import fit_rows
from ..theme import T
from ..undo import Track
from ..widgets import NoteLabel, add_title, grow_text, list_panel, page, segment, toolbar
from .defect_form import save_changes
from .issue_form import _confirm
from .issues import Kpi
from .rca_case import _Wheel

HEAD = {"audit": ["상태", "협력사", "심사", "계획일", "실시일", "결과", "보고서", "지적", "지금 할 일"],
        "find": ["상태", "지적 번호", "협력사", "등급", "지적 내용", "개선 요청일", "회신 기한", "회신일", "종결일"]}
WIDE = {"audit": 8, "find": 4}
ID_ROLE = Qt.UserRole + 50
RES_CLS = {"적합": "ok", "조건부 적합": "warn", "부적합": "bad"}
LV_CLS = {"중부적합": "bad", "경부적합": "warn", "관찰사항": "mut"}
EMPTY = "협력사 심사 기록이 없습니다. '+ 심사 계획 등록' 을 눌러 협력사와 계획일을 넣으세요."


class SupAuditPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = ""):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.ro = writer is None
        self.view, self.mode = "", "audit"
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = FlowRow()
        add_title(top, "협력사 심사 · 평가")
        top.addWidget(QLabel("협력사 심사 계획 · 보고서 · 지적 사항 — 지적은 불량 NCR 과 따로 관리합니다", objectName="muted", wordWrap=True), 1)
        self.b_new = QPushButton("+ 심사 계획 등록", objectName="primary")
        self.b_new.clicked.connect(lambda: self.open(None))
        self.b_new.setVisible(not self.ro)
        top.addWidget(self.b_new)
        v.addLayout(top)
        self.status_msg = NoteLabel()
        v.addWidget(self.status_msg)
        kr = QHBoxLayout()
        self.kpis = {k: Kpi(lambda k=k: self.kpi_go(k), compact=True) for k in SA.VIEWS}
        for k in self.kpis.values():
            kr.addWidget(k, 1)
        v.addLayout(kr)
        box, pv = list_panel()
        bar, bh = toolbar()
        self.b_mode = {}
        for key, lab in (("audit", "심사"), ("find", "지적 사항")):
            b = self.b_mode[key] = QPushButton(lab, checkable=True, autoExclusive=True)
            b.setChecked(key == self.mode)
            b.clicked.connect(lambda _=False, key=key: self.set_mode(key))
        segment(bh, list(self.b_mode.values()))
        self.status = QComboBox()
        for val, lab in SA.STATUS_OPTS:
            self.status.addItem(lab, val)
        self.status.currentIndexChanged.connect(lambda _: self.set_view(self.status.currentData()))
        bh.addWidget(self.status)
        self.sup = QComboBox()
        self.sup.currentIndexChanged.connect(lambda _: self._fill())
        bh.addWidget(self.sup)
        self.period = PeriodPick(lambda: self.db.today)
        self.period.changed.connect(self._fill)
        bh.addWidget(self.period)
        self.q = QLineEdit(placeholderText="검색 (협력사 · 번호 · 심사자 · 지적 내용)")
        self.q.setMinimumWidth(220)
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(self._fill)
        self.q.textChanged.connect(lambda _: self._deb.start())
        bh.addWidget(self.q, 1)
        pv.addWidget(bar)
        t = self.table = QTableWidget(0, 9)
        t.verticalHeader().hide()
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.setSelectionMode(QTableWidget.SingleSelection)
        t.setShowGrid(False)
        t.setWordWrap(True)
        t.setItemDelegate(HtmlDelegate(t))
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        t.cellClicked.connect(lambda r, _c: self._go(r))
        t.cellActivated.connect(lambda r, _c: self._go(r))          # Enter
        pv.addWidget(t, 1)
        self.empty = QLabel(objectName="muted", alignment=Qt.AlignCenter, wordWrap=True)
        self.empty.setMinimumHeight(120)
        pv.addWidget(self.empty, 1)
        v.addWidget(box, 1)
        self._opening = False
        self.refresh()

    # ---- 거르기 ----
    def set_view(self, view: str) -> None:
        self.view = view or ""
        self.status.blockSignals(True)
        self.status.setCurrentIndex(max(0, self.status.findData(self.view)))
        self.status.blockSignals(False)
        self._fill()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.b_mode[mode].setChecked(True)
        self._fill()

    def kpi_go(self, k: str) -> None:
        if k == "done":                              # 올해 계획 대비 실시 — 올해 심사 전부
            self.mode, self.view = "audit", ""
            self.b_mode["audit"].setChecked(True)
            self.period.set_range(f"{self.db.today[:4]}-01-01", f"{self.db.today[:4]}-12-31")
            self.set_view("")
            return
        self.mode = "find" if k == "find" else "audit"
        self.b_mode[self.mode].setChecked(True)
        self.set_view(k)

    def apply_filter(self, f: dict) -> None:
        self.mode = f.get("mode") or "audit"
        self.b_mode[self.mode].setChecked(True)
        self.set_view(f.get("view", ""))

    def refresh(self) -> None:
        cur = self.sup.currentData()
        have = sorted({(SA.sup_name(self.db, a), a.get("supplierId")) for a in SA.audits(self.db) if a.get("supplierId")})
        self.sup.blockSignals(True)
        self.sup.clear()
        self.sup.addItem("전체 협력사", "")
        for name, sid in have:
            self.sup.addItem(name, sid)
        self.sup.setCurrentIndex(max(0, self.sup.findData(cur)))
        self.sup.blockSignals(False)
        self.period.set_years(SA.day_of(a) for a in SA.audits(self.db))
        self._fill()

    def _fill(self) -> None:
        db = self.db
        for k, x in SA.kpis(db).items():
            self.kpis[k].set(x)
        frm, to = self.period.bounds()
        f = SA.Filter(self.view, self.sup.currentData() or "", self.q.text(), frm, to)
        rows = ([self._audit_row(a) for a in SA.pick(db, f)] if self.mode == "audit"
                else [self._find_row(a, x) for a, x in SA.pick_findings(db, f)])
        t = self.table
        t.setRowCount(0)
        t.setHorizontalHeaderLabels(HEAD[self.mode])
        t.setRowCount(len(rows))
        for i, (ids, late, cells) in enumerate(rows):
            for c, (text, html) in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setData(HTML_ROLE, html)
                it.setData(ID_ROLE, ids)
                if late:
                    it.setBackground(QColor(T["red_bg"]))
                t.setItem(i, c, it)
        t.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.empty.setText(EMPTY if not SA.audits(db) else "조건에 맞는 기록이 없습니다. 위의 거르기를 바꿔 보세요.")
        if rows:
            w = WIDE[self.mode]
            fit_columns(t, w, ((1, 220), (2, 240)), ((w, 260),))
            fit_rows(t)

    def _audit_row(self, a: dict) -> tuple:
        st = SA.state(self.db, a)
        fs, op, n = SA.findings(a), SA.open_findings(a), len(a.get("reportDocs") or [])
        rep = ("", "") if not a.get("doneDate") and not n else (f"첨부 {n}개", badge(f"첨부 {n}개", "ok")) if n else ("없음", badge("없음", "bad"))
        find = (f"{len(op)}/{len(fs)}", badge(f"{len(op)}건 남음 / {len(fs)}건", "warn") if op else badge(f"{len(fs)}건 종결", "ok")) if fs else ("", "")
        kind = " · ".join(x for x in (a.get("kind"), a.get("scope")) if x)
        res = a.get("result") or ""
        return (a["id"], ""), SA._late(self.db, a), [
            (st.t, badge(st.t, st.cls)), (SA.sup_name(self.db, a), f"<b>{escape(SA.sup_name(self.db, a))}</b>"),
            (str(a.get("no")), f"{escape(kind)}<br>" + muted(" · ".join(x for x in (a.get("no"), a.get("auditor")) if x))),
            *((d, escape(d)) for d in (a.get("planDate") or "", a.get("doneDate") or "")),
            (res, badge(res, RES_CLS.get(res, "mut")) if res else ""), rep, find, (st.do, escape(st.do))]

    def _find_row(self, a: dict, f: dict) -> tuple:
        st = SA.f_state(self.db, f)
        no, lv = SA.f_no(a, f), f.get("level") or ""
        return (a["id"], f.get("id")), bool(st.late), [
            (st.t, badge(st.t, st.cls)), (no, escape(no)), (SA.sup_name(self.db, a), f"<b>{escape(SA.sup_name(self.db, a))}</b>"),
            (lv, badge(lv, LV_CLS.get(lv, "mut"))), (f.get("text") or "", escape(f.get("text") or "").replace("\n", "<br>")),
            *((d, escape(d)) for d in (f.get(k) or "" for k in ("reqDate", "dueDate", "replyDate", "okDate")))]

    # ---- 창 ----
    def _go(self, r: int) -> None:
        it = self.table.item(r, 0)
        if it is not None:
            self.open(*it.data(ID_ROLE))

    def open(self, rid: str | None, fid: str = "") -> "AuditDialog | None":
        if self._opening or (self.ro and not rid):          # 두 번 눌러도 창은 하나
            return None
        self._opening = True
        try:
            dlg = AuditDialog(self.db, self.writer, rid, parent=self, focus=fid, notify=self.status_msg.setText,
                              readonly_reason=self.readonly_reason)
            dlg.exec()
        finally:
            self._opening = False
        if dlg.saved_any:
            self.refresh()
        return dlg


# ---- 지적 카드 ----
class FindingCard(QFrame):
    """지적 하나 — 내용 · 개선 요청 · 회신 · 종결. 번호는 심사 번호-순번."""

    def __init__(self, dlg: "AuditDialog", f: dict):
        super().__init__(objectName="attachDoc")
        self.dlg, self.f = dlg, f
        db, ro = dlg.db, dlg.ro
        g = QGridLayout(self)
        g.setContentsMargins(14, 10, 14, 12)
        g.setHorizontalSpacing(10)
        for c in (1, 3, 5):
            g.setColumnStretch(c, 1)
        h = QHBoxLayout()
        self.title = QLabel(textFormat=Qt.RichText)
        h.addWidget(self.title)
        h.addStretch(1)
        self.b_del = QPushButton("지적 삭제", objectName="danger")
        self.b_del.setVisible(not ro)
        self.b_del.clicked.connect(lambda: dlg.drop_finding(self))
        h.addWidget(self.b_del)
        g.addLayout(h, 0, 0, 1, 6)
        self.level = QComboBox()
        for x in dict.fromkeys([*SA.LEVELS, f.get("level") or SA.LEVELS[1]]):
            self.level.addItem(x, x)
        self.level.setCurrentIndex(max(0, self.level.findData(f.get("level"))))
        dlg._no_wheel(self.level)
        self.text = QPlainTextEdit(f.get("text") or "")
        self.text.setPlaceholderText("무엇이 요구 사항과 다른지 (예: 작업표준서와 실제 토크 값이 다름)")
        self.action = QPlainTextEdit(f.get("action") or "")
        self.action.setPlaceholderText("협력사가 회신한 원인과 개선 내용, 확인한 방법")
        for e in (self.text, self.action):
            grow_text(e, 56)
        self.d = {k: DateField(f.get(k) or "") for k in ("reqDate", "dueDate", "replyDate", "okDate")}
        for k in ("replyDate", "okDate"):
            self.d[k].setMaximumDate(QDate.fromString(db.today, "yyyy-MM-dd"))
        self.ok_by = QLineEdit(f.get("okBy") or "")
        self.docs = AttachBox(db, f.get("docs") or [], editable=not ro, mode="chip", accept=A.INSP_ACCEPT, notify=dlg.info)
        cells = [("등급", self.level, 1, 0), ("개선 요청일", self.d["reqDate"], 1, 2), ("회신 기한", self.d["dueDate"], 1, 4),
                 ("지적 내용 *", self.text, 2, 0), ("개선 결과", self.action, 3, 0), ("개선 증빙", self.docs, 4, 0),
                 ("회신일", self.d["replyDate"], 5, 0), ("종결일", self.d["okDate"], 5, 2), ("확인한 사람", self.ok_by, 5, 4)]
        for lab, w, r, c in cells:
            g.addWidget(QLabel(lab, objectName="muted"), r, c)
            g.addWidget(w, r, c + 1, 1, 5 if r in (2, 3, 4) else 1)
            if w is not self.docs:
                w.setEnabled(not ro)
        self.d["reqDate"].dateChanged.connect(lambda _: self._req())
        for d in self.d.values():
            d.dateChanged.connect(lambda _: self.head())
        self.level.currentIndexChanged.connect(lambda _: self.head())
        self._auto = self.d["dueDate"].iso() == SA.due_for(db, self.d["reqDate"].iso())      # 기한을 직접 고치지 않았는지
        self.head()

    def _req(self) -> None:
        """개선 요청일을 넣으면 회신 기한을 채움 (직접 고친 기한은 그대로)."""
        if self._auto or not self.d["dueDate"].iso():
            self.d["dueDate"].set_iso(SA.due_for(self.dlg.db, self.d["reqDate"].iso()))
            self._auto = True

    def value(self) -> dict:
        return {**self.f, "level": self.level.currentData(), "text": self.text.toPlainText(), "action": self.action.toPlainText(),
                "okBy": self.ok_by.text(), "docs": self.docs.ids(), **{k: d.iso() for k, d in self.d.items()}}

    def head(self) -> None:
        self._auto = self._auto and self.d["dueDate"].iso() == SA.due_for(self.dlg.db, self.d["reqDate"].iso())
        v = self.value()
        st = SA.f_state(self.dlg.db, v)
        no = self.dlg.a.get("no")
        self.title.setText(f"<b>{escape(SA.f_no(self.dlg.a, v) if no else '지적 ' + str(v.get('seq')))}</b> {badge(st.t, st.cls)} {muted(st.do)}")


# ---- 심사 창 ----
class AuditDialog(QDialog):
    def __init__(self, db: Db, writer, rid: str | None = None, parent=None, focus: str = "", notify=None, readonly_reason: str = ""):
        super().__init__(parent)
        self.db, self.writer, self.rid = db, writer, rid
        self.ro = writer is None
        self.notify = notify or (lambda m: None)
        self.wheel = _Wheel(self)                    # 창을 내리다 고르기 상자의 값이 바뀌지 않게
        self.a = copy.deepcopy(db.by_id(SA.COLL, rid)) if rid else SA.blank(db)
        a = self.a
        self.saved_any = False
        self._new_id: str | None = None              # 저장되지 못한 뒤 다시 저장할 때 같은 id 로
        self._gone: list[str] = []                   # 지운 지적에 있던 첨부
        self.setWindowTitle(f"협력사 심사 {a.get('no')}" if rid else "협력사 심사 계획 등록")
        fit_dialog(self, 960, 760, "supaudit_form")
        v = QVBoxLayout(self)
        if self.ro:
            v.addWidget(QLabel("보기 전용 — " + (readonly_reason or "이 DB 에는 저장할 수 없습니다"), objectName="muted", wordWrap=True))
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        b = QVBoxLayout(body)
        b.setContentsMargins(0, 0, 8, 0)
        self.scroll.setWidget(body)
        v.addWidget(self.scroll, 1)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        for c in (1, 3, 5):
            g.setColumnStretch(c, 1)
        b.addLayout(g)
        self.sup = QComboBox()
        sups = sorted(db.c["suppliers"], key=lambda x: str(x.get("name") or ""))
        self.sup.addItem(f"{a.get('supplierName')} (기준정보에 없음)" if a.get("supplierName") and not db.by_id("suppliers", a.get("supplierId"))
                         else "협력사를 고르세요", a.get("supplierId") if not db.by_id("suppliers", a.get("supplierId")) else "")
        for sp in sups:
            self.sup.addItem(str(sp.get("name") or ""), sp.get("id"))
        self.sup.setCurrentIndex(max(0, self.sup.findData(a.get("supplierId") or "")))
        self.kind, self.scope, self.res = (self._combo(o, a.get(k)) for k, o in
                                              (("kind", SA.KINDS), ("scope", SA.SCOPES), ("result", SA.RESULTS)))
        self.d_plan, self.d_done = DateField(a.get("planDate") or ""), DateField(a.get("doneDate") or "")
        self.d_done.setMaximumDate(QDate.fromString(db.today, "yyyy-MM-dd"))
        self.auditor = QComboBox(editable=True)
        self.auditor.addItems([x for x in dict.fromkeys([*(db.settings.get("owners") or []), *(x.get("auditor") for x in SA.audits(db))]) if x])
        self.auditor.setEditText(a.get("auditor") or "")
        self.note = QPlainTextEdit(a.get("note") or "")
        self.note.setPlaceholderText("심사 범위 · 심사한 라인과 제품 · 점수 등")
        grow_text(self.note, 56)
        for i, (lab, w) in enumerate((("협력사 *", self.sup), ("심사 종류", self.kind), ("심사 대상", self.scope), ("계획일 *", self.d_plan),
                                      ("실시일", self.d_done), ("결과", self.res), ("심사자", self.auditor), ("메모", self.note))):
            g.addWidget(QLabel(lab, objectName="muted"), i // 3, i % 3 * 2)
            g.addWidget(w, i // 3, i % 3 * 2 + 1, 1, 3 if w is self.note else 1)
            w.setEnabled(not self.ro)
        for w in (self.sup, self.kind, self.scope, self.res, self.auditor):
            self._no_wheel(w)
        b.addWidget(head("심사 보고서", "PDF · 엑셀 · 워드 · 한글 · 그림 파일. 끌어다 놓아도 됩니다"))
        self.report = AttachBox(db, a.get("reportDocs") or [], editable=not self.ro, mode="doc", add_label="+ 보고서 첨부", notify=self.info)
        b.addWidget(self.report)
        fr = QHBoxLayout()
        fr.addWidget(head("지적 사항", "불량 NCR 과 따로 관리합니다. NCR 건수 · 회신율 · PPM 에 들어가지 않습니다"), 1)
        self.b_add = QPushButton("+ 지적 추가")
        self.b_add.setVisible(not self.ro)
        self.b_add.clicked.connect(lambda: self.add_finding())
        fr.addWidget(self.b_add)
        b.addLayout(fr)
        self.cards: list[FindingCard] = []
        self.card_box = QVBoxLayout()
        b.addLayout(self.card_box)
        for f in SA.findings(a):
            self._card(f)
        b.addStretch(1)
        bar = QHBoxLayout()
        self.b_del = QPushButton("심사 삭제", objectName="danger")
        self.b_del.setVisible(bool(rid) and not self.ro)
        self.b_del.clicked.connect(self.delete)
        bar.addWidget(self.b_del)
        bar.addStretch(1)
        x = QPushButton("닫기" if self.ro else "취소")
        x.clicked.connect(self.reject)
        bar.addWidget(x)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.setVisible(not self.ro)
        self.b_save.clicked.connect(self.save)
        bar.addWidget(self.b_save)
        v.addLayout(bar)
        self._first = self.value()
        hit = next((c for c in self.cards if focus and c.f.get("id") == focus), None)
        if hit is not None:
            QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(hit))

    @staticmethod
    def _combo(opts: list, cur) -> QComboBox:
        w = QComboBox()
        for x in dict.fromkeys([*opts, cur or opts[0]]):
            w.addItem(x or "-", x)
        w.setCurrentIndex(max(0, w.findData(cur or opts[0])))
        return w

    def _no_wheel(self, w: QComboBox) -> None:
        w.setFocusPolicy(Qt.StrongFocus)
        w.installEventFilter(self.wheel)

    def info(self, m: str) -> None:
        QMessageBox.information(self, "첨부", m)

    # ---- 지적 ----
    def _card(self, f: dict) -> FindingCard:
        c = FindingCard(self, f)
        self.cards.append(c)
        self.card_box.addWidget(c)
        return c

    def add_finding(self) -> FindingCard:
        c = self._card(SA.new_finding({"findings": [x.f for x in self.cards]}))
        c.text.setFocus()
        QTimer.singleShot(0, c, lambda: self.scroll.ensureWidgetVisible(c))
        return c

    def drop_finding(self, c: FindingCard) -> None:
        if (c.text.toPlainText().strip() or c.docs.ids()) and not _confirm(self, "이 지적을 삭제할까요?", c.text.toPlainText().strip(), ok="삭제"):
            return
        self._gone += [i for i in [*c.docs.ids(), *c.docs.removed] if i not in {r["id"] for r in c.docs.new_recs()}]
        self.cards.remove(c)
        self.card_box.removeWidget(c)
        c.hide()
        c.deleteLater()

    # ---- 저장 ----
    def value(self) -> dict:
        return {"supplierId": self.sup.currentData() or "", "supplierName": self.a.get("supplierName") or "" if self.sup.currentIndex() == 0 else "",
                "kind": self.kind.currentData(), "scope": self.scope.currentData(), "planDate": self.d_plan.iso(),
                "auditor": self.auditor.currentText(), "doneDate": self.d_done.iso(), "result": self.res.currentData(),
                "note": self.note.toPlainText(), "reportDocs": self.report.ids(), "findings": [c.value() for c in self.cards]}

    def save(self) -> bool:
        b = SA.save(self.db, self.rid, self.value(), new_id=self._new_id)
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        boxes = [self.report, *(c.docs for c in self.cards)]
        files = FileOps(put=[r for x in boxes for r in x.new_recs()], drop=[*(i for x in boxes for i in x.removed), *self._gone])
        rid = b.record["id"]
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=(SA.COLL, rid), files=files)
        if not ok:
            if not self.rid:
                self._new_id = rid
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved_any = True
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        if warns:
            QMessageBox.information(self, "저장 알림", "\n".join(warns))
        self.accept()
        return True

    def reject(self) -> None:
        """쓰던 것이 있으면 묻고 닫음."""
        if not self.ro and self.value() != self._first and not _confirm(self, "저장하지 않고 닫을까요?", "바꾼 내용은 사라집니다.", ok="닫기"):
            return
        super().reject()

    def delete(self) -> bool:
        if self.ro or not self.rid or not _confirm(self, *SA.delete_ask(self.db, self.rid), ok="삭제"):
            return False
        b = SA.delete(self.db, self.rid)
        t = Track(self.db, self.writer)
        ok, err, warns = t.save(b.changes, main=(SA.COLL, self.rid)) if not b.error else (False, b.error, [])
        if not ok:
            QMessageBox.critical(self, "삭제하지 못했습니다", err)
            return False
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        t.offer(b.message)                           # 10초 안에 되돌리기
        self.saved_any = True
        super().accept()
        return True
