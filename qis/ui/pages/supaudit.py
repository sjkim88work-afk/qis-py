"""협력사 심사 (내가 협력사에 가서 하는 2자 심사) — 협력사별 심사 계획 · 실시 결과 · 보고서 첨부와 지적 사항 (불량 NCR 과 따로).

판정 · 번호 · 저장 전 확인은 qis/domain/supaudit.py. 보기 네 가지: 점검 대상 선정 (qis/ui/pages/supcheck.py) · 심사 (한 줄 = 심사 한 번) · 지적 사항 (한 줄 = 지적 하나) ·
연간 계획 · 실적 (협력사마다 두 줄, 열은 1~12월 — 계획서와 실적을 PDF 로 내고 결재본을 붙임).
줄을 두 번 누르면 심사 창이 열린다. 계획을 등록할 때는 계획 칸만, 심사한 뒤 (계획일이 됐거나 '심사 실적 입력') 에 결과 · 보고서 · 지적 카드가 나온다. 첨부는 창의 '저장' 때 기록과 함께 저장한다.
"""
from __future__ import annotations

import copy
from html import escape

from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtGui import QColor, QCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ... import attach as A
from ... import backup as B
from ...domain import again
from ...domain import Db
from ...domain import master as MS
from ...domain import ncr_move as NM
from ...domain import picker as PK
from ...domain import rules as R
from ...domain import supaudit as SA
from ...domain import supaudit_print as SP
from ...write.attach import FileOps
from ..attach_box import AttachBox, head
from ..colfit import fit_columns
from ..dates import DateField
from ..fit import fit_dialog
from ..flow import FlowRow
from ..period import PeriodPick
from ..picker import Picker
from ..rich import HTML_ROLE, badge, muted
from ..rowfit import fit_rows
from ..theme import T
from ..undo import Track
from ..widgets import Combo, NoteLabel, add_title, grow_text, list_panel, page, segment, toolbar
from .defect_form import save_changes
from .issue_form import _confirm
from .issues import Kpi
from .ncr_print import save_report
from .supcheck import CheckView
from .supcheck import html_table as _table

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
        self.b_move = QPushButton()
        self.b_move.clicked.connect(self.move_ncrs)
        if hasattr(writer, "client"):                           # 옮기기 전에 이 PC 에서 백업해야 하는 일
            self.b_move.setEnabled(False)
            self.b_move.setToolTip("서버를 쓰는 동안에는 옮길 수 없습니다 — 옮기기 전에 전체 백업을 만들어야 하는 일입니다")
        top.addWidget(self.b_move)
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
        for key, lab in (("pick", "점검 대상 선정"), ("audit", "심사"), ("find", "지적 사항"), ("year", "연간 계획 · 실적")):
            b = self.b_mode[key] = QPushButton(lab, checkable=True, autoExclusive=True)
            b.setChecked(key == self.mode)
            b.clicked.connect(lambda _=False, key=key: self.set_mode(key))
        segment(bh, list(self.b_mode.values()))
        self.status = Combo()
        for val, lab in SA.STATUS_OPTS:
            self.status.addItem(lab, val)
        self.status.currentIndexChanged.connect(lambda _: self.set_view(self.status.currentData()))
        bh.addWidget(self.status)
        self.sup = Combo()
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
        self.ybar = self._year_bar()
        pv.addWidget(self.ybar)
        t = self.table = _table(9)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.cellDoubleClicked.connect(lambda r, _c: self._go(r))     # 줄은 두 번 눌러 엶 (모든 목록이 같음)
        t.cellActivated.connect(lambda r, _c: self._go(r))          # Enter
        pv.addWidget(t, 1)
        y = self.ytable = _table(16)
        y.setSelectionBehavior(QTableWidget.SelectItems)
        y.setShowGrid(True)
        y.setHorizontalHeaderLabels(["협력사", "구분", *(f"{m}월" for m in range(1, 13)), "합계", "실시율"])
        y.cellClicked.connect(self._year_go)
        y.cellActivated.connect(self._year_go)
        pv.addWidget(y, 1)
        self.empty = QLabel(objectName="muted", alignment=Qt.AlignCenter, wordWrap=True)
        self.empty.setMinimumHeight(120)
        pv.addWidget(self.empty, 1)
        self.check = CheckView(db, writer, self.status_msg.setText)
        self.check.changed.connect(self.refresh)
        pv.addWidget(self.check, 1)
        v.addWidget(box, 1)
        self._opening = False
        self.refresh()

    def _year_bar(self) -> QWidget:
        bar, h = toolbar()
        self.year = Combo()
        self.year.currentIndexChanged.connect(lambda _: self._fill())
        h.addWidget(self.year)
        self.only = QCheckBox("계획이 있는 협력사만")
        self.only.toggled.connect(lambda _: self._fill())
        h.addWidget(self.only)
        self.plan_msg = QLabel(textFormat=Qt.RichText, wordWrap=True)
        h.addWidget(self.plan_msg, 1)
        self.b_doc = QPushButton("결재본 첨부")
        self.b_doc.clicked.connect(self.open_plan)
        self.b_plan, self.b_real = QPushButton("계획서 출력"), QPushButton("실적 출력")
        self.b_plan.clicked.connect(lambda: self.print_year(False))
        self.b_real.clicked.connect(lambda: self.print_year(True))
        for b in (self.b_plan, self.b_doc, self.b_real):
            h.addWidget(b)
        return bar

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
        if k == "done":                              # 올해 계획 대비 실시 — 올해의 달마다 계획과 실적
            self.year.setCurrentIndex(max(0, self.year.findData(self.db.today[:4])))
            self.set_mode("year")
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
        y = self.y()
        self.year.blockSignals(True)
        self.year.clear()
        for x in SA.plan_years(self.db):
            self.year.addItem(x + "년", x)
        self.year.setCurrentIndex(max(0, self.year.findData(y)))
        self.year.blockSignals(False)
        self._fill()

    def _fill(self) -> None:
        db = self.db
        ns = [] if self.ro else NM.targets(db)
        n = sum(1 for x in ns if not NM.why_not(db, x))
        self.b_move.setText(f"공정 감사 NCR {n}건 옮기기" if n else f"공정 감사 NCR {len(ns)}건 남음")      # 남음: 옮길 수 없는 것만 (창에 까닭)
        self.b_move.setVisible(bool(ns))
        for k, x in SA.kpis(db).items():
            self.kpis[k].set(x)
        yr, pk = self.mode == "year", self.mode == "pick"
        for w in (self.status, self.period):
            w.setVisible(not yr and not pk)
        self.sup.setVisible(not pk)
        self.ybar.setVisible(yr)
        self.check.setVisible(pk)
        if pk:
            for w in (self.table, self.ytable, self.empty):
                w.hide()
            self.check.q = self.q.text()
            self.check.refresh()
            return
        if yr:
            self.table.hide()
            self._fill_year()
            return
        self.ytable.hide()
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
            (str(a.get("no")), f"{escape(kind)}<br>" + (escape(SA.product(a)) + "<br>" if SA.product(a) else "") + muted(" · ".join(x for x in (a.get("no"), a.get("auditor")) if x))),
            *((d, escape(d)) for d in (a.get("planDate") or "", a.get("doneDate") or "")),
            (res, badge(res, RES_CLS.get(res, "mut")) if res else ""), rep, find, (st.do, escape(st.do))]

    def _find_row(self, a: dict, f: dict) -> tuple:
        st = SA.f_state(self.db, f)
        no, lv = SA.f_no(a, f), f.get("level") or ""
        return (a["id"], f.get("id")), bool(st.late), [
            (st.t, badge(st.t, st.cls)), (no, escape(no) + ("<br>" + muted(f["ncrNo"]) if f.get("ncrNo") else "")), (SA.sup_name(self.db, a), f"<b>{escape(SA.sup_name(self.db, a))}</b>"),
            (lv, badge(lv, LV_CLS.get(lv, "mut"))), (f.get("text") or "", escape(f.get("text") or "").replace("\n", "<br>")),
            *((d, escape(d)) for d in (f.get(k) or "" for k in ("reqDate", "dueDate", "replyDate", "okDate")))]

    # ---- 연간 계획 · 실적 ----
    def y(self) -> str:
        return self.year.currentData() or self.db.today[:4]

    def _fill_year(self) -> None:
        db, y = self.db, self.y()
        k, rec = SA.year_sum(db, y), SA.plan_rec(db, y)
        ok = badge(f"결재 {rec['okDate']}", "ok") if rec["okDate"] else badge("결재 전", "warn") if k["plan"] else ""
        self.plan_msg.setText(" ".join(x for x in (
            ok, badge(f"첨부 {len(rec['docs'])}개", "mut") if rec["docs"] else "",
            escape(f"계획 {k['plan']}건 · 실시 {k['done']}건 · 실시율 {k['rate']} · 지연 {k['late']}건")) if x)
            + ("" if self.ro else "<br>" + muted("계획 줄의 빈칸을 누르면 그 달의 심사 계획을 넣습니다")))
        for b in (self.b_plan, self.b_real):
            b.setEnabled(bool(k["plan"]))
        self.b_doc.setText("결재본 보기" if self.ro else "결재본 첨부")
        self.b_doc.setEnabled(not self.ro or bool(rec["docs"]))
        sup, q = self.sup.currentData() or "", self.q.text().strip().lower()
        self.yrows = [r for r in SA.year_rows(db, y, not self.only.isChecked()) if (not sup or r.sid == sup) and q in r.name.lower()]
        t = self.ytable
        t.clearSpans()
        t.setRowCount(0)
        t.setRowCount(len(self.yrows) * 2)
        for i, r in enumerate(self.yrows):
            n = len(r.items)
            plan = [[SA.plan_txt(a, y) for a in r.plan.get(m, [])] for m in range(1, 13)]
            real = [[(SA.real_txt(a, y), "ok" if a.get("doneDate") else "bad") for a in r.real.get(m, [])] for m in range(1, 13)]
            rows = ([(r.name, f"<b>{escape(r.name)}</b>"), ("계획", muted("계획")), *(("\n".join(c), escape("\n".join(c)).replace("\n", "<br>")) for c in plan),
                     (str(n), str(n)), (SA.rate(r.done, n), f"<b>{SA.rate(r.done, n)}</b>")],
                    [("", ""), ("실적", muted("실적")), *(("\n".join(x for x, _ in c), "<br>".join(badge(x, cl) for x, cl in c)) for c in real),
                     (str(r.done), str(r.done)), ("", "")])
            for j, cells in enumerate(rows):
                for c, (text, html) in enumerate(cells):
                    it = QTableWidgetItem(text)
                    it.setData(HTML_ROLE, html)
                    t.setItem(i * 2 + j, c, it)
            t.setSpan(i * 2, 0, 2, 1)
            t.setSpan(i * 2, 15, 2, 1)
        t.setVisible(bool(self.yrows))
        self.empty.setVisible(not self.yrows)
        self.empty.setText("이 해에 보일 협력사가 없습니다. 위의 거르기를 바꿔 보세요.")
        if self.yrows:
            fit_columns(t, 0, ((0, 200),), ((0, 110), *((c, 56) for c in range(2, 14))))
            fit_rows(t)

    def _year_go(self, row: int, c: int) -> None:
        """기록이 있는 칸 → 그 심사. 비어 있는 계획 칸 → 그 협력사 · 그 달의 계획 등록."""
        if not 2 <= c <= 13 or not 0 <= row // 2 < len(self.yrows):
            return
        r, m = self.yrows[row // 2], c - 1
        hit = (r.real if row % 2 else r.plan).get(m, [])
        if len(hit) > 1:
            menu = QMenu(self)
            for a in hit:
                menu.addAction(f"{a.get('no')} · {SA.base_day(a)}", lambda a=a: self.open(a["id"]))
            menu.exec(QCursor.pos())
        elif hit:
            self.open(hit[0]["id"])
        elif not row % 2 and r.sid:
            self.open(None, sup=r.sid, plan=f"{self.y()}-{m:02d}-01")

    def print_year(self, real: bool) -> str:
        return save_report(self, lambda: SP.year_html(self.db, self.y(), real), self.status_msg.setText)

    def open_plan(self) -> "PlanDialog":
        dlg = PlanDialog(self.db, self.writer, self.y(), self, self.status_msg.setText)
        dlg.exec()
        if dlg.saved:
            self._fill()
        return dlg

    def move_ncrs(self) -> "MoveDialog":
        dlg = MoveDialog(self.db, self.writer, self, self.status_msg.setText)
        dlg.exec()
        if dlg.moved:
            self.refresh()
        return dlg

    # ---- 창 ----
    def _go(self, r: int) -> None:
        it = self.table.item(r, 0)
        if it is None:
            return
        rid, fid = it.data(ID_ROLE)
        a = self.db.by_id(SA.COLL, rid) or {}
        f = next((x for x in SA.findings(a) if fid and x.get("id") == fid), None)
        if f is None or SA.f_state(self.db, f).key == "ask":
            self.open(rid, fid)                             # 개선 요청 전이면 지적을 쓰는 창
        else:
            self.open_reply(rid, fid)

    def open_reply(self, rid: str, fid: str) -> "ReplyDialog | None":
        """지적 목록에서 — 개선 결과만 넣는 창. '심사 열기' 를 누르면 그 심사로."""
        if self._opening:
            return None
        self._opening = True
        try:
            dlg = ReplyDialog(self.db, self.writer, rid, fid, self, self.status_msg.setText, link=True)
            dlg.exec()
        finally:
            self._opening = False
        if dlg.saved:
            self.refresh()
        if dlg.go_audit:
            self.open(rid, fid)
        return dlg

    def open(self, rid: str | None, fid: str = "", sup: str = "", plan: str = "") -> "AuditDialog | None":
        if self._opening or (self.ro and not rid):          # 두 번 눌러도 창은 하나
            return None
        self._opening = True
        try:
            dlg = AuditDialog(self.db, self.writer, rid, parent=self, focus=fid, notify=self.status_msg.setText,
                              readonly_reason=self.readonly_reason, sup=sup, plan=plan)
            dlg.exec()
        finally:
            self._opening = False
        if dlg.saved_any or dlg.replied:
            self.refresh()
        return dlg


class PlanDialog(QDialog):
    """그 해 계획서 — 결재일과 결재본 (또는 따로 만든 계획서 파일)."""

    def __init__(self, db: Db, writer, y: str, parent=None, notify=None):
        super().__init__(parent)
        self.db, self.writer, self.year_, self.saved = db, writer, y, False
        self.notify = notify or (lambda m: None)
        ro, rec = writer is None, SA.plan_rec(db, y)
        self.setWindowTitle(f"{y}년 협력사 심사 계획서 — 결재본")
        fit_dialog(self, 620, 420, "supaudit_plan")
        v = QVBoxLayout(self)
        v.addWidget(QLabel("계획서를 출력해 결재를 받은 뒤, 결재본을 여기에 첨부하세요. 결재일을 넣으면 그 뒤에 계획일을 바꿔도 결재받은 날짜가 계획으로 남습니다.",
                           objectName="muted", wordWrap=True))
        f = QFormLayout()
        v.addLayout(f)
        self.day = DateField(rec["okDate"])
        self.day.setMaximumDate(QDate.fromString(db.today, "yyyy-MM-dd"))
        self.note = grow_text(QPlainTextEdit(rec["note"]), 56)
        f.addRow("결재일", self.day)
        f.addRow("메모", self.note)
        for w in (self.day, self.note):
            w.setEnabled(not ro)
        self.docs = AttachBox(db, rec["docs"], editable=not ro, mode="doc", add_label="+ 결재본 첨부", notify=lambda m: QMessageBox.information(self, "첨부", m))
        v.addWidget(self.docs)
        v.addStretch(1)
        h = QHBoxLayout()
        h.addStretch(1)
        x = QPushButton("닫기" if ro else "취소")
        x.clicked.connect(self.reject)
        h.addWidget(x)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.setVisible(not ro)
        self.b_save.clicked.connect(self.save)
        h.addWidget(self.b_save)
        v.addLayout(h)
        self._first = self.value()

    def value(self) -> dict:
        return {"okDate": self.day.iso(), "note": self.note.toPlainText(), "docs": self.docs.ids()}

    def save(self) -> bool:
        changes, err = again.build(self.db, self, "save", lambda: SA.save_plan(self.db, self.year_, self.value()))
        warns: list = []
        if not err:
            ok, err, warns = save_changes(self.db, self.writer, changes, main=("doc", "settings"),
                                          files=FileOps(put=self.docs.new_recs(), drop=list(self.docs.removed)))
            err = "" if ok else err
        if err:
            QMessageBox.warning(self, "저장하지 못했습니다", err)
            return False
        self.saved = True
        self.notify(" · ".join([f"{self.year_}년 계획서 결재본을 저장했습니다", *warns]))
        self.accept()
        return True

    def reject(self) -> None:
        if self.writer is not None and self.value() != self._first and not _confirm(self, "저장하지 않고 닫을까요?", "바꾼 내용은 사라집니다.", ok="닫기"):
            return
        super().reject()


class MoveDialog(QDialog):
    """'공정 감사' NCR 을 협력사 심사로 옮기기 — 무엇이 어디로 가는지 보이고, 백업한 뒤 옮김."""

    def __init__(self, db: Db, writer, parent=None, notify=None):
        super().__init__(parent)
        self.db, self.writer, self.moved = db, writer, False
        self.notify = notify or (lambda m: None)
        self.setWindowTitle("공정 감사 NCR 을 협력사 심사 · 평가로 옮기기")
        fit_dialog(self, 860, 560, "supaudit_move")
        self.plan = p = NM.plan(db)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("NCR 하나가 지적 사항 하나가 됩니다. 원래 NCR 의 번호 · 대책서 · 진행 기록 · 첨부는 지적에서 그대로 볼 수 있습니다. "
                           "옮긴 NCR 은 NCR 목록과 NCR 건수 · 회신율에서 빠집니다. 옮기기 전에 전체 백업을 만듭니다.", objectName="muted", wordWrap=True))
        t = self.table = _table(5)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.setHorizontalHeaderLabels(["NCR 번호", "협력사", "감사일", "NCR 상태", "옮길 곳"])
        rows = [(n, badge(no, "ok"), no) for n, no in p.moved] + [(n, badge("그대로 둠", "warn") + " " + escape(why), why) for n, why in p.left]
        t.setRowCount(len(rows))
        for r, (n, html, text) in enumerate(rows):
            sup = SA.sup_name(db, n)
            for c, (tx, h) in enumerate([(str(n.get("no") or ""), f"<b>{escape(str(n.get('no') or ''))}</b>"), (sup, escape(sup)),
                                         *((x, escape(x)) for x in (n.get("auditDate") or "", R.ncr_label(n))), (text, html)]):
                it = QTableWidgetItem(tx)
                it.setData(HTML_ROLE, h)
                t.setItem(r, c, it)
        fit_columns(t, 4, ((1, 220),), ((4, 220),))
        fit_rows(t)
        v.addWidget(t, 1)
        h = QHBoxLayout()
        h.addWidget(QLabel(f"옮길 NCR {len(p.moved)}건 → 심사 {len(p.news)}건" + (f" · 그대로 둘 NCR {len(p.left)}건" if p.left else "")), 1)
        x = QPushButton("취소")
        x.clicked.connect(self.reject)
        h.addWidget(x)
        self.b_ok = QPushButton("백업하고 옮기기", objectName="primary")
        self.b_ok.setEnabled(bool(p.moved) and writer is not None)
        self.b_ok.clicked.connect(self.run)
        h.addWidget(self.b_ok)
        v.addLayout(h)

    def _fail(self, title: str, err: str) -> bool:
        QMessageBox.critical(self, title, err)
        return False

    def run(self) -> bool:
        p = self.plan
        if not p.moved or self.writer is None:
            return False
        self.b_ok.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            info = B.run(self.writer, "ncrmove")
        except Exception as e:  # noqa: BLE001 — 백업하지 못하면 까닭이 무엇이든 옮기지 않음
            self.b_ok.setEnabled(True)
            return self._fail("백업하지 못해 옮기지 않았습니다", str(e))
        finally:
            QApplication.restoreOverrideCursor()
        t = Track(self.db, self.writer)
        ok, err, warns = t.save([(SA.COLL, a["id"], a) for a in p.news], main=[(SA.COLL, a["id"]) for a in p.news])
        if ok:                                       # 심사가 모두 저장된 뒤에만 NCR 을 지움
            ids = [n["id"] for n, _ in p.moved]
            ok, err, w2 = t.save([("ncrs", i, None) for i in ids], main=[("ncrs", i) for i in ids])
            warns += w2
        if not ok:
            u = t.build("")
            back, why = u.run() if u is not None else (True, "")
            return self._fail("옮기지 못했습니다", err + ("\n모두 옮기기 전으로 되돌렸습니다." if back else
                                                  f"\n되돌리지 못한 기록이 있습니다: {why}\n옮기기 전 백업: {info['dir']} / {info['db']}"))
        msg = f"공정 감사 NCR {len(p.moved)}건을 협력사 심사 {len(p.news)}건으로 옮겼습니다"
        self.notify(" · ".join([msg, f"옮기기 전 백업: {info['db']}", *warns]))
        t.offer(msg)
        self.moved = True
        self.accept()
        return True


# ---- 지적 카드 ----
class FindingCard(QFrame):
    """지적 하나 — 등급 · 개선 요청일 · 회신 기한 · 내용. 번호는 심사 번호-순번. 개선 결과는 다른 창 (ReplyDialog) 에서 넣고 여기에는 한 줄로 보임."""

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
        self.b_old = QPushButton(f"원래 NCR 보기 ({f.get('ncrNo')})")
        self.b_old.setVisible(bool(f.get("ncr")))
        self.b_old.clicked.connect(self.open_old)
        h.addWidget(self.b_old)
        self.b_reply = QPushButton()
        self.b_reply.clicked.connect(self.open_reply)
        h.addWidget(self.b_reply)
        self.b_del = QPushButton("지적 삭제", objectName="danger")
        self.b_del.setVisible(not ro)
        self.b_del.clicked.connect(lambda: dlg.drop_finding(self))
        h.addWidget(self.b_del)
        g.addLayout(h, 0, 0, 1, 6)
        self.level = Combo()
        for x in dict.fromkeys([*SA.LEVELS, f.get("level") or SA.LEVELS[1]]):
            self.level.addItem(x, x)
        self.level.setCurrentIndex(max(0, self.level.findData(f.get("level"))))
        self.text = QPlainTextEdit(f.get("text") or "")
        self.text.setPlaceholderText("무엇이 요구 사항과 다른지 (예: 작업표준서와 실제 토크 값이 다름)")
        grow_text(self.text, 56)
        self.d = {k: DateField(f.get(k) or "") for k in ("reqDate", "dueDate")}
        self.sum = QLabel(textFormat=Qt.RichText, wordWrap=True)         # 개선 결과 한 줄
        cells = [("등급", self.level, 1, 0), ("개선 요청일", self.d["reqDate"], 1, 2), ("회신 기한", self.d["dueDate"], 1, 4),
                 ("지적 내용 *", self.text, 2, 0)]
        for lab, w, r, c in cells:
            g.addWidget(QLabel(lab, objectName="muted"), r, c)
            g.addWidget(w, r, c + 1, 1, 5 if r == 2 else 1)
            w.setEnabled(not ro)
        g.addWidget(self.sum, 3, 1, 1, 5)
        self.d["reqDate"].dateChanged.connect(lambda _: self._req())
        for d in self.d.values():
            d.dateChanged.connect(lambda _: self.head())
        self.level.currentIndexChanged.connect(lambda _: self.head())
        self._auto = self.d["dueDate"].iso() == SA.due_for(db, self.d["reqDate"].iso())      # 기한을 직접 고치지 않았는지
        self.head()

    def open_old(self) -> QDialog:
        """옮기기 전 NCR 을 보기 전용 창으로 — 대책서 · 평가 · 진행 기록 · 첨부 그대로."""
        from .ncr_form import NcrDialog
        dlg = NcrDialog(NM.old_view(self.dlg.db, self.dlg.a, self.f), None, self.f["ncr"]["id"], self,
                        readonly_reason="협력사 심사 · 평가로 옮긴 NCR 의 원래 기록입니다")
        for b in (dlg.b_hist, dlg.b_rca, dlg.b_force, dlg.b_del):
            b.hide()
        dlg.exec()
        return dlg

    def stored(self) -> dict | None:
        """저장돼 있는 이 지적 (아직 저장하지 않은 새 지적이면 None)."""
        a = self.dlg.db.by_id(SA.COLL, self.dlg.rid) if self.dlg.rid else None
        return next((x for x in SA.findings(a or {}) if x.get("id") == self.f.get("id")), None)

    def open_reply(self) -> "ReplyDialog":
        """개선 결과 창 — 그 창에서 바로 저장하고, 여기서 쓰던 지적 내용은 그대로 둠."""
        d = self.dlg
        dlg = ReplyDialog(d.db, d.writer, d.rid, self.f["id"], self, d.notify)
        dlg.exec()
        if dlg.saved:
            new = {k: self.stored().get(k) for k in SA.R_FIELDS}
            self.f.update(new)
            for x in d._first["findings"]:           # 이미 저장된 것 — '저장하지 않고 닫을까요' 를 묻지 않게
                if x.get("id") == self.f["id"]:
                    x.update(new)
            d.replied = True
            self.head()
        return dlg

    def _req(self) -> None:
        """개선 요청일을 넣으면 회신 기한을 채움 (직접 고친 기한은 그대로)."""
        if self._auto or not self.d["dueDate"].iso():
            self.d["dueDate"].set_iso(SA.due_for(self.dlg.db, self.d["reqDate"].iso()))
            self._auto = True

    def value(self) -> dict:
        return {**self.f, "level": self.level.currentData(), "text": self.text.toPlainText(), **{k: d.iso() for k, d in self.d.items()}}

    def head(self) -> None:
        self._auto = self._auto and self.d["dueDate"].iso() == SA.due_for(self.dlg.db, self.d["reqDate"].iso())
        v = self.value()
        st = SA.f_state(self.dlg.db, v)
        no = self.dlg.a.get("no")
        self.title.setText(f"<b>{escape(SA.f_no(self.dlg.a, v) if no else '지적 ' + str(v.get('seq')))}</b> {badge(st.t, st.cls)} {muted(st.do)}")
        saved, has = self.stored() is not None, any(v.get(k) for k in SA.R_FIELDS)
        self.b_reply.setText("개선 결과 보기" if self.dlg.ro or v.get("okDate") else "개선 결과 입력")
        self.b_reply.setEnabled(saved)
        self.b_reply.setToolTip("" if saved else "지적을 저장한 뒤에 넣을 수 있습니다")
        self.b_reply.setVisible(saved or not self.dlg.ro)
        n = len(v.get("docs") or [])
        self.sum.setText(muted(" · ".join(x for x in (f"회신 {v['replyDate']}" if v.get("replyDate") else "", f"종결 {v['okDate']}" if v.get("okDate") else "",
                                                      v.get("okBy") or "", f"증빙 {n}개" if n else "", " ".join((v.get("action") or "").split())[:80]) if x)))
        self.sum.setVisible(has)


# ---- 개선 결과 창 ----
class ReplyDialog(QDialog):
    """지적 하나의 개선 결과 — 협력사 회신 내용 · 증빙 · 회신일 · 종결. 지적 내용은 보기만 (고치는 곳은 심사 창)."""

    def __init__(self, db: Db, writer, rid: str, fid: str, parent=None, notify=None, link: bool = False):
        super().__init__(parent)
        self.db, self.writer, self.rid, self.fid = db, writer, rid, fid
        self.saved = self.go_audit = False
        self.notify = notify or (lambda m: None)
        ro = self.ro = writer is None
        a = self.a = db.by_id(SA.COLL, rid)
        f = self.f = next(x for x in SA.findings(a) if x.get("id") == fid)
        st = SA.f_state(db, f)
        self.setWindowTitle(f"지적 {SA.f_no(a, f)} 개선 결과")
        fit_dialog(self, 760, 560, "supaudit_reply")
        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"<b>{escape(SA.sup_name(db, a))}</b> {badge(st.t, st.cls)} {muted(f.get('level') or '')}", textFormat=Qt.RichText))
        self.text = QLabel(f.get("text") or "", textFormat=Qt.PlainText, wordWrap=True)
        v.addWidget(self.text)
        days = " · ".join(x for x in (f"개선 요청 {f['reqDate']}" if f.get("reqDate") else "개선 요청 전", f"회신 기한 {f['dueDate']}" if f.get("dueDate") else "") if x)
        v.addWidget(QLabel(days, objectName="muted"))
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        for c in (1, 3, 5):
            g.setColumnStretch(c, 1)
        self.action = QPlainTextEdit(f.get("action") or "")
        self.action.setPlaceholderText("협력사가 회신한 원인과 개선 내용, 확인한 방법")
        grow_text(self.action, 110)
        self.docs = AttachBox(db, f.get("docs") or [], editable=not ro, mode="chip", accept=A.INSP_ACCEPT,
                              notify=lambda m: QMessageBox.information(self, "첨부", m))
        self.d = {k: DateField(f.get(k) or "") for k in ("replyDate", "okDate")}
        for d in self.d.values():
            d.setMaximumDate(QDate.fromString(db.today, "yyyy-MM-dd"))
        self.ok_by = QLineEdit(f.get("okBy") or "")
        for lab, w, r, c in (("개선 결과", self.action, 0, 0), ("개선 증빙", self.docs, 1, 0), ("회신일", self.d["replyDate"], 2, 0),
                             ("종결일", self.d["okDate"], 2, 2), ("확인한 사람", self.ok_by, 2, 4)):
            g.addWidget(QLabel(lab, objectName="muted"), r, c)
            g.addWidget(w, r, c + 1, 1, 5 if r < 2 else 1)
            if w is not self.docs:
                w.setEnabled(not ro)
        v.addLayout(g)
        v.addStretch(1)
        h = QHBoxLayout()
        self.b_audit = QPushButton("심사 열기")
        self.b_audit.setVisible(link)
        self.b_audit.clicked.connect(self._audit)
        h.addWidget(self.b_audit)
        h.addStretch(1)
        x = QPushButton("닫기" if ro else "취소")
        x.clicked.connect(self.reject)
        h.addWidget(x)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.setVisible(not ro)
        self.b_save.clicked.connect(self.save)
        h.addWidget(self.b_save)
        v.addLayout(h)
        self._first = self.value()

    def value(self) -> dict:
        return {"action": self.action.toPlainText(), "docs": self.docs.ids(), "okBy": self.ok_by.text(), **{k: d.iso() for k, d in self.d.items()}}

    def save(self) -> bool:
        b = again.build(self.db, self, "save", lambda: SA.save_reply(self.db, self.rid, self.fid, self.value()))
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        keep = SA.kept_files(self.a)
        files = FileOps(put=self.docs.new_recs(), drop=[i for i in self.docs.removed if i not in keep])
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=(SA.COLL, self.rid), files=files)
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved = True
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        self.accept()
        return True

    def reject(self) -> None:
        if not self.ro and self.value() != self._first and not _confirm(self, "저장하지 않고 닫을까요?", "바꾼 내용은 사라집니다.", ok="닫기"):
            return
        super().reject()

    def _audit(self) -> None:
        self.reject()
        self.go_audit = not self.isVisible()


# ---- 심사 창 ----
class AuditDialog(QDialog):
    def __init__(self, db: Db, writer, rid: str | None = None, parent=None, focus: str = "", notify=None, readonly_reason: str = "",
                 sup: str = "", plan: str = ""):
        super().__init__(parent)
        self.db, self.writer, self.rid = db, writer, rid
        self.ro = writer is None
        self.notify = notify or (lambda m: None)
        self.a = copy.deepcopy(db.by_id(SA.COLL, rid)) if rid else SA.blank(db, sup, plan)
        a = self.a
        self.saved_any = False
        self.replied = False                         # 이 창에서 연 개선 결과 창이 저장함
        self._new_id: str | None = None              # 저장되지 못한 뒤 다시 저장할 때 같은 id 로
        self._gone: list[str] = []                   # 지운 지적에 있던 첨부
        self.setWindowTitle(f"협력사 심사 {a.get('no')}" if rid else "협력사 심사 계획 등록")
        fit_dialog(self, *((960, 760, "supaudit_form") if rid else (960, 420, "supaudit_plan")))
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
        self.sup = Combo()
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
        self.auditor = Combo(editable=True)
        self.auditor.addItems([x for x in dict.fromkeys([*(db.settings.get("owners") or []), *(x.get("auditor") for x in SA.audits(db))]) if x])
        self.auditor.setEditText(a.get("auditor") or "")
        self.note = QPlainTextEdit(a.get("note") or "")
        self.note.setPlaceholderText("심사 범위 · 심사할 라인 · 점수 등")
        grow_text(self.note, 56)
        self.part_no = QLineEdit(a.get("partNo") or "", placeholderText="품번 · 품명 · 차종으로 검색")
        self.part_name = QLineEdit(a.get("partName") or "")
        self.model = Combo(editable=True)
        self.model.addItems(MS.models(db))
        self.model.setEditText(a.get("model") or "")
        self.pick = Picker(self.part_no, lambda: PK.parts(db, self.sup.currentData() or ""))
        self.pick.picked.connect(self._part)
        self.prod: list[QWidget] = []                # 심사 대상이 공정 · 제품일 때만 보이는 칸
        for lab, w, r, c, span in (
                ("협력사 *", self.sup, 0, 0, 1), ("심사 종류", self.kind, 0, 2, 1), ("심사 대상", self.scope, 0, 4, 1),
                ("대표 품번", self.part_no, 1, 0, 1), ("대표 제품 (품명)", self.part_name, 1, 2, 1), ("차종", self.model, 1, 4, 1),
                ("계획일 *", self.d_plan, 2, 0, 1), ("심사자", self.auditor, 2, 2, 1), ("메모", self.note, 3, 0, 5)):
            lb = QLabel(lab, objectName="muted")
            g.addWidget(lb, r, c)
            g.addWidget(w, r, c + 1, 1, span)
            w.setEnabled(not self.ro)
            if r == 1:
                self.prod += [lb, w]
        self.scope.currentIndexChanged.connect(lambda _: self._scope())
        self._scope()
        if a.get("planDate0"):
            b.addWidget(QLabel(f"결재받은 계획일은 {a['planDate0']} 입니다. 계획 대비 실적은 이 날짜로 셉니다.", objectName="muted", wordWrap=True))
        more = QHBoxLayout()
        self.more = QLabel("실시일 · 결과 · 보고서 · 지적 사항은 심사한 뒤에 이 심사를 열어 넣습니다.", objectName="muted", wordWrap=True)
        more.addWidget(self.more, 1)
        self.b_done = QPushButton("심사 실적 입력")
        self.b_done.clicked.connect(lambda: self.show_done(True))
        more.addWidget(self.b_done)
        b.addLayout(more)
        self.done_box = QWidget()                    # 실적 — 심사한 뒤에 넣는 것
        plan_box, b = b, QVBoxLayout(self.done_box)
        b.setContentsMargins(0, 0, 0, 0)
        plan_box.addWidget(self.done_box)
        b.addWidget(head("심사 실적", ""))
        dg = QGridLayout()
        dg.setHorizontalSpacing(10)
        for c, (lab, w) in enumerate((("실시일", self.d_done), ("결과", self.res))):
            dg.addWidget(QLabel(lab, objectName="muted"), 0, c * 2)
            dg.addWidget(w, 0, c * 2 + 1)
            dg.setColumnStretch(c * 2 + 1, 1)
            w.setEnabled(not self.ro)
        b.addLayout(dg)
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
        plan_box.addStretch(1)
        self.show_done(bool(rid) and bool(a.get("doneDate") or a.get("reportDocs") or self.cards or (a.get("planDate") or "") <= db.today))
        bar = QHBoxLayout()
        self.b_del = QPushButton("삭제", objectName="danger")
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
        w = Combo()
        for x in dict.fromkeys([*opts, cur or opts[0]]):
            w.addItem(x or "-", x)
        w.setCurrentIndex(max(0, w.findData(cur or opts[0])))
        return w

    def info(self, m: str) -> None:
        QMessageBox.information(self, "첨부", m)

    # ---- 계획 · 실적 ----
    def _scope(self) -> None:
        for w in self.prod:
            w.setVisible(SA.has_product(self.scope.currentData()))

    def _part(self, no: str) -> None:
        """품번을 고르면 품명 · 차종을 채움. 협력사를 아직 고르지 않았으면 그 부품의 협력사도."""
        x = SA.part_fill(self.db, no)
        if x is None:
            return
        self.part_name.setText(x["partName"])
        self.model.setEditText(x["model"])
        if not self.sup.currentData():
            self.sup.setCurrentIndex(max(0, self.sup.findData(x["supplierId"])))

    def show_done(self, on: bool) -> None:
        """실적 칸 보이기 — 계획을 등록할 때는 계획만 (실적은 저장한 뒤 다시 열어서)."""
        self.done_box.setVisible(on)
        self.more.setVisible(not on)
        self.b_done.setVisible(not on and bool(self.rid) and not self.ro)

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
        old = "옮겨 온 원래 NCR 기록도 함께 삭제됩니다." if c.f.get("ncr") else ""
        docs = c.f.get("docs") or []
        if (c.text.toPlainText().strip() or docs) and not _confirm(
                self, "이 지적을 삭제할까요?", "\n".join(x for x in (c.text.toPlainText().strip(), old) if x), ok="삭제"):
            return
        self._gone += docs
        self.cards.remove(c)
        self.card_box.removeWidget(c)
        c.hide()
        c.deleteLater()

    # ---- 저장 ----
    def value(self) -> dict:
        return {"supplierId": self.sup.currentData() or "", "supplierName": self.a.get("supplierName") or "" if self.sup.currentIndex() == 0 else "",
                "kind": self.kind.currentData(), "scope": self.scope.currentData(),
                "partNo": self.part_no.text(), "partName": self.part_name.text(), "model": self.model.currentText(), "planDate": self.d_plan.iso(),
                "auditor": self.auditor.currentText(), "doneDate": self.d_done.iso(), "result": self.res.currentData(),
                "note": self.note.toPlainText(), "reportDocs": self.report.ids(), "findings": [c.value() for c in self.cards]}

    def save(self) -> bool:
        b = again.build(self.db, self, "save", lambda: SA.save(self.db, self.rid, self.value(), new_id=self._new_id), given=self._new_id)
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        keep = SA.kept_files(self.a)
        files = FileOps(put=self.report.new_recs(), drop=[i for i in [*self.report.removed, *self._gone] if i not in keep])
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
        b = again.build(self.db, self, "delete", lambda: SA.delete(self.db, self.rid))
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
