"""점검 대상 선정 — '협력사 심사 · 평가' 화면의 첫 보기. 해마다 협력사를 점수와 조건으로 판정해 방문 · 자체점검 · 보류를 정한다.

판정 · 근거 · 저장 전 확인은 qis/domain/supcheck.py. 줄을 두 번 누르면 선정 창, 자체점검 줄의 '진행' 칸을 누르면 자체점검 기록 창 (단계가 다른 입력은 창을 나눔).
방문은 '심사 계획 만들기' 로 협력사 심사의 연간 계획에 들어간다.
"""
from __future__ import annotations

import copy
from html import escape

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtGui import QColor, QIntValidator
from PySide6.QtWidgets import (QCheckBox, QDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ... import attach as A
from ...domain import again
from ...domain import Db
from ...domain import supcheck as K
from ...domain.js import add_days
from ...write.attach import FileOps
from ..attach_box import AttachBox, head
from ..colfit import fit_columns
from ..dates import DateField
from ..fit import fit_dialog
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..rowfit import fit_rows
from ..theme import T
from ..undo import Track
from ..widgets import Combo, grow_text, toolbar
from .defect_form import built_or_wait, save_changes
from .issue_form import _confirm

T_WAIT = ("앞서 만든 심사 계획이 저장됐는지 아직 확인하지 못했습니다 — 두 번 만들지 않도록 이번에는 만들지 않았습니다.\n"
          "열린 창을 모두 닫고 목록이 새로 고쳐지면, 만들어졌는지 확인한 뒤 다시 하세요.")
HEAD = ["순위", "협력사", "판정", "점수", "사유", "점검할 달", "진행", "지금 할 일"]
C_STATE = 6
ID_ROLE = Qt.UserRole + 50
EMPTY = "{}년 점검 대상이 없습니다. '+ 협력사 추가' 를 눌러 협력사를 고르고 점수를 넣으세요."


def html_table(cols: int) -> QTableWidget:
    t = QTableWidget(0, cols)
    t.verticalHeader().hide()
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSelectionMode(QTableWidget.SingleSelection)
    t.setShowGrid(False)
    t.setWordWrap(True)
    t.setItemDelegate(HtmlDelegate(t))
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    return t


def _fill_table(t: QTableWidget, rows: list[list[tuple[str, str]]]) -> None:
    t.setRowCount(0)
    t.setRowCount(len(rows))
    for r, cells in enumerate(rows):
        for c, (text, html) in enumerate(cells):
            it = QTableWidgetItem(text)
            it.setData(HTML_ROLE, html)
            t.setItem(r, c, it)


class CheckView(QWidget):
    changed = Signal()                               # 저장함 — 심사 화면을 새로 그림

    def __init__(self, db: Db, writer=None, notify=None):
        super().__init__()
        self.db, self.writer, self.ro = db, writer, writer is None
        self.notify = notify or (lambda m: None)
        self.q = ""
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        bar, h = toolbar()
        self.year = Combo()
        self.year.currentIndexChanged.connect(lambda _: self.fill())
        h.addWidget(self.year)
        self.msg = QLabel(textFormat=Qt.RichText, wordWrap=True)
        h.addWidget(self.msg, 1)
        self.b_cfg, self.b_plan, self.b_add = QPushButton("판정기준"), QPushButton("심사 계획 만들기"), QPushButton("+ 협력사 추가", objectName="primary")
        for b, fn in ((self.b_cfg, self.open_cfg), (self.b_plan, self.make_plans), (self.b_add, lambda: self.open(None))):
            b.clicked.connect(lambda _=False, fn=fn: fn())
            h.addWidget(b)
        self.b_plan.setVisible(not self.ro)
        self.b_add.setVisible(not self.ro)
        v.addWidget(bar)
        t = self.table = html_table(len(HEAD))
        t.setObjectName("supcheck")
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.setHorizontalHeaderLabels(HEAD)
        t.cellClicked.connect(lambda r, c: self._go(r, c) if c == C_STATE else None)     # 상태 칸의 '자체점검' 은 한 번
        t.cellDoubleClicked.connect(lambda r, c: self._go(r, -1))                          # 줄은 두 번 눌러 엶 (모든 목록이 같음)
        t.cellActivated.connect(self._go)
        v.addWidget(t, 1)
        self.empty = QLabel(objectName="muted", alignment=Qt.AlignCenter, wordWrap=True)
        self.empty.setMinimumHeight(120)
        v.addWidget(self.empty, 1)
        self._opening = False

    def y(self) -> str:
        return self.year.currentData() or K.first_year(self.db)

    def refresh(self) -> None:
        y = self.y()
        self.year.blockSignals(True)
        self.year.clear()
        for x in K.years(self.db):
            self.year.addItem(x + "년", x)
        self.year.setCurrentIndex(max(0, self.year.findData(y)))
        self.year.blockSignals(False)
        self.fill()

    def fill(self) -> None:
        db, y = self.db, self.y()
        k, q = K.summary(db, y), self.q.strip().lower()
        parts = [f"방문 {k['visit']}곳 (필수 {k['must']} · 권장 {k['rec']})", f"자체점검 {k['self']}곳", f"보류 {k['hold']}곳",
                 f"심사 계획 {k['planned']}/{k['visit']}", f"자체점검 완료 {k['self_done']}/{k['self_n']}회"]
        warn = [f"빈칸이 있는 협력사 {k['blank']}곳" + (f" — 채우면 판정이 바뀔 수 있는 곳 {k['worst']}곳" if k["worst"] else "")] if k["blank"] else []
        warn += K.trip_warn(db, y)
        n = len(K.picks(db, y))
        self.msg.setText("<br>".join([escape(" · ".join(parts)), *(badge("확인", "warn") + " " + escape(x) for x in warn)]) if n else "")
        self.b_plan.setEnabled(k["visit"] > k["planned"])
        rows, self.ids = [], []
        for i, (p, j) in enumerate(K.ranked(db, y), 1):
            name, st = K.sup_name(db, p), K.state(db, p, j)
            if q and q not in " ".join([name, *(str(p.get(x) or "") for x in ("trip", "hold", *(t for t, _l in K.TEXTS)))]).lower():
                continue
            self.ids.append((p["id"], j.key, bool(st.late)))
            m, worst = p.get("month") or 0, K.VERDICT[j.worst][0] if j.worst else ""
            rows.append([
                (str(i), str(i)), (name, f"<b>{escape(name)}</b>"),
                (j.t, badge(j.t, j.cls) + (f"<br>{muted(f'빈칸을 채우면 {worst} 가능')}" if worst else "")),
                (j.score_t, escape(j.score_t) + (f"<br>{muted(f'빈칸 {j.blanks}')}" if j.blanks and j.key != "hold" else "")),
                (p.get("reason") or j.why, (escape(p["reason"]) + "<br>" if p.get("reason") else "") + muted(j.why)),
                (f"{m}월" if m else "", (f"{m}월" if m else "") + (f"<br>{muted(p['trip'])}" if p.get("trip") else "")),
                (st.t, badge(st.t, st.cls) if st.t else ""), (st.do or p.get("todo") or "", escape(st.do) + ("<br>" if st.do and p.get("todo") else "") + muted(p.get("todo") or ""))])
        t = self.table
        _fill_table(t, rows)
        for r, (_i, _k, late) in enumerate(self.ids):
            for c in range(len(HEAD)):
                if late:
                    t.item(r, c).setBackground(QColor(T["red_bg"]))
        t.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.empty.setText("조건에 맞는 기록이 없습니다. 위의 거르기를 바꿔 보세요." if n else EMPTY.format(y))
        if rows:
            fit_columns(t, 4, ((1, 200), (7, 240)), ((4, 240),))
            fit_rows(t)

    # ---- 창 ----
    def _go(self, r: int, c: int) -> None:
        if not 0 <= r < len(self.ids):
            return
        rid, key, _late = self.ids[r]
        p = self.db.by_id(K.COLL, rid)
        if c == C_STATE and K.slots(K.cfg(self.db, self.y()), p, key):
            self.open_self(rid)
        else:
            self.open(rid)

    def _run(self, make) -> QDialog | None:
        if self._opening:                            # 두 번 눌러도 창은 하나
            return None
        self._opening = True
        try:
            dlg = make()
            dlg.exec()
        finally:
            self._opening = False
        if dlg.saved:
            self.changed.emit()
        return dlg

    def open(self, rid: str | None) -> "PickDialog | None":
        if self.ro and not rid:
            return None
        return self._run(lambda: PickDialog(self.db, self.writer, self.y(), rid, self, self.notify))

    def open_self(self, rid: str) -> "SelfDialog | None":
        return self._run(lambda: SelfDialog(self.db, self.writer, rid, self, self.notify))

    def open_cfg(self) -> "CfgDialog | None":
        return self._run(lambda: CfgDialog(self.db, self.writer, self.y(), self, self.notify))

    def make_plans(self) -> bool:
        db, y = self.db, self.y()
        ok, no = K.to_plan(db, y)
        left = [f"만들지 않음 — {K.sup_name(db, p)}: {why}" for p, why in no]
        if not ok:
            QMessageBox.information(self, "심사 계획 만들기", "\n".join(["새로 만들 심사 계획이 없습니다", *left]))
            return False
        body = [*(f"{K.sup_name(db, p)} · {day}" for p, day in ok), "", "계획일은 그 달의 마지막 평일로 넣습니다. 날짜가 정해지면 심사 창에서 고치세요.", *left]
        if not _confirm(self, f"{y}년 심사 계획 {len(ok)}건을 만들까요?", "\n".join(body), ok="만들기"):
            return False
        b = built_or_wait(self, db, "plans", lambda: K.make_plans(db, y), T_WAIT)
        if b is None:
            return False
        t = Track(db, self.writer)
        done, err, warns = t.save(b.changes, main=[(c, i) for c, i, _d in b.changes]) if not b.error else (False, b.error, [])
        if not done:
            u = t.build("")                          # 일부만 저장됐으면 되돌림
            back, why = u.run() if u is not None else (True, "")
            QMessageBox.critical(self, "저장하지 못했습니다", err + ("" if back else f"\n되돌리지 못한 기록이 있습니다: {why}"))
            self.changed.emit()
            return False
        self.notify(" · ".join([b.message, *warns]))
        t.offer(b.message)
        self.changed.emit()
        return True


class _Form(QDialog):
    """저장 · 취소가 있는 창 — 쓰던 것이 있으면 묻고 닫음."""

    def __init__(self, db: Db, writer, parent, notify, title: str, size: tuple):
        super().__init__(parent)
        self.db, self.writer, self.ro, self.saved = db, writer, writer is None, False
        self.notify = notify or (lambda m: None)
        self.setWindowTitle(title)
        fit_dialog(self, *size)
        self.v = QVBoxLayout(self)

    def _bar(self, *left: QPushButton) -> None:
        h = QHBoxLayout()
        for b in left:
            h.addWidget(b)
        h.addStretch(1)
        x = QPushButton("닫기" if self.ro else "취소")
        x.clicked.connect(self.reject)
        h.addWidget(x)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.setVisible(not self.ro)
        self.b_save.clicked.connect(self.save)
        h.addWidget(self.b_save)
        self.v.addLayout(h)
        self._first = self.value()

    def _store(self, changes: list, main, message: str, files=None) -> bool:
        ok, err, warns = save_changes(self.db, self.writer, changes, main=main, files=files)
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved = True
        self.notify(" · ".join([message, *warns]))
        self.accept()
        return True

    def reject(self) -> None:
        if not self.ro and self.value() != self._first and not _confirm(self, "저장하지 않고 닫을까요?", "바꾼 내용은 사라집니다.", ok="닫기"):
            return
        super().reject()


# ---- 선정 창 ----
class PickDialog(_Form):
    def __init__(self, db: Db, writer, y: str, rid: str | None = None, parent=None, notify=None):
        p = self.p = copy.deepcopy(db.by_id(K.COLL, rid)) if rid else K.blank(y)
        self.y, self.rid = str(p.get("year") or y), rid
        self._new_id: str | None = None
        super().__init__(db, writer, parent, notify, f"{self.y}년 점검 대상 — {K.sup_name(db, p)}" if rid else f"{self.y}년 점검 대상 추가", (980, 800, "supcheck_pick"))
        self.cfg, self.ev = K.cfg(db, self.y), K.Evidence()
        ro = self.ro
        top = QHBoxLayout()
        self.sup = Combo()
        if rid:
            self.sup.addItem(K.sup_name(db, p), p.get("supplierId") or "")
        else:
            self.sup.addItem("협력사를 고르세요", "")
            for sp in K.free_sups(db, self.y):
                self.sup.addItem(str(sp.get("name") or ""), sp.get("id"))
        self.sup.setEnabled(not rid and not ro)
        self.sup.setMinimumWidth(260)
        top.addWidget(self.sup)
        self.verdict = QLabel(textFormat=Qt.RichText, wordWrap=True)
        top.addWidget(self.verdict, 1)
        self.v.addLayout(top)
        sc = QScrollArea(widgetResizable=True)
        sc.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        b = QVBoxLayout(body)
        b.setContentsMargins(0, 0, 8, 0)
        sc.setWidget(body)
        self.v.addWidget(sc, 1)

        b.addWidget(head("QIS 에서 찾은 근거", "최근 6개월의 불량과 1년 안의 NCR · 심사. 저장하면 이 근거도 함께 남습니다"))
        self.facts = QLabel(textFormat=Qt.RichText, wordWrap=True)
        b.addWidget(self.facts)

        hr = QHBoxLayout()
        hr.addWidget(head("점수", "0점이 가장 좋고 3점이 가장 나쁩니다. 빈칸은 0점으로 계산합니다"), 1)
        self.b_fill = QPushButton("빈칸에 제안값 넣기")
        self.b_fill.clicked.connect(self.fill_blanks)
        self.b_fill.setVisible(not ro)
        hr.addWidget(self.b_fill)
        b.addLayout(hr)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setColumnStretch(1, 3)
        g.setColumnStretch(2, 2)
        self.pts, self.hint = {}, {}
        pts = K._pts(p)
        for r, (k, t, _w, lv) in enumerate(K.ITEMS):
            c = self.pts[k] = Combo()
            c.addItem("빈칸", None)
            for n, x in enumerate(lv):
                c.addItem(f"{n}점 — {x}", n)
            c.setCurrentIndex(pts[k] + 1 if k in pts else 0)
            self.hint[k] = QLabel(objectName="muted", wordWrap=True)
            for col, w in enumerate((QLabel(f"{t} · 배점 {self.cfg['w'][k]}", objectName="muted"), c, self.hint[k])):
                g.addWidget(w, r, col)
        self.safe = Combo()
        for val, lab in K.SAFE:
            self.safe.addItem(lab, val)
        self.safe.setCurrentIndex(max(0, self.safe.findData(p.get("safe") or "")))
        self.hint["safe"] = QLabel(objectName="muted", wordWrap=True)
        for col, w in enumerate((QLabel(f"제품안전 · 법규 · 가산점 {self.cfg['safe']}", objectName="muted"), self.safe, self.hint["safe"])):
            g.addWidget(w, len(K.ITEMS), col)
        b.addLayout(g)

        self.chk: dict[str, dict[str, QCheckBox]] = {"must": {}, "site": {}}
        for key, title, hint, opts in (("must", "필수 조건", "하나라도 해당하면 점수와 관계없이 필수 방문", K.MUST),
                                       ("site", "현장 확인 필요", f"{self.cfg['site']}개 이상이어야 방문", K.SITE)):
            b.addWidget(head(title, hint))
            cg = QGridLayout()
            cg.setColumnStretch(1, 1)
            for r, (k, t, d) in enumerate(opts):
                x = self.chk[key][k] = QCheckBox(t)
                x.setChecked(k in (p.get(key) or []))
                x.setEnabled(not ro)
                x.toggled.connect(lambda _: self.show_judge())
                lab = self.hint[f"{key}.{k}"] = QLabel(d, objectName="muted", wordWrap=True, textFormat=Qt.RichText)
                cg.addWidget(x, r, 0)
                cg.addWidget(lab, r, 1)
            b.addLayout(cg)

        b.addWidget(head("시기", "같이 갈 협력사는 출장 묶음 이름을 같게 쓰세요"))
        tg = QGridLayout()
        tg.setHorizontalSpacing(10)
        tg.setColumnStretch(3, 1)
        tg.setColumnStretch(5, 2)
        self.month = Combo()
        self.month.addItem("정하기 전", 0)
        for m in range(1, 13):
            self.month.addItem(f"{m}월", m)
        self.month.setCurrentIndex(p.get("month") or 0)
        self.trip = Combo(editable=True)
        self.trips = K.trips(db, self.y)
        self.trip.addItems(["", *sorted(self.trips)])
        self.trip.setEditText(p.get("trip") or "")
        self.trip.activated.connect(lambda _: self._trip())
        self.hold = QLineEdit(p.get("hold") or "", placeholderText="적으면 판정이 보류가 됩니다")
        for c, (lab, w) in enumerate((("점검할 달", self.month), ("출장 묶음", self.trip), ("보류 사유", self.hold))):
            tg.addWidget(QLabel(lab, objectName="muted"), 0, c * 2)
            tg.addWidget(w, 0, c * 2 + 1)
        b.addLayout(tg)

        b.addWidget(head("사유", ""))
        xg = QGridLayout()
        xg.setHorizontalSpacing(10)
        xg.setColumnStretch(1, 1)
        self.text = {}
        for r, (k, t) in enumerate(K.TEXTS):
            e = self.text[k] = grow_text(QPlainTextEdit(p.get(k) or ""), 36 if k in ("reason", "todo", "effect") else 56)
            e.setTabChangesFocus(True)
            xg.addWidget(QLabel(t, objectName="muted", wordWrap=True), r, 0, Qt.AlignTop)
            xg.addWidget(e, r, 1)
        xg.setColumnMinimumWidth(0, 190)
        b.addLayout(xg)
        b.addStretch(1)
        for w in (*self.pts.values(), self.safe, self.month, self.trip, self.hold, *self.text.values()):
            w.setEnabled(not ro)
        for w in (*self.pts.values(), self.safe):
            w.currentIndexChanged.connect(lambda _: self.show_judge())
        self.hold.textChanged.connect(lambda _: self.show_judge())
        self.sup.currentIndexChanged.connect(lambda _: self.show_evidence())
        self.b_del = QPushButton("대상에서 빼기", objectName="danger")
        self.b_del.setVisible(bool(rid) and not ro)
        self.b_del.clicked.connect(self.delete)
        self._bar(self.b_del)
        self.show_evidence()

    def show_evidence(self) -> None:
        e = self.ev = K.evidence(self.db, self.sup.currentData() or "")
        self.facts.setText("<br>".join(f"{escape(x['date'])} &nbsp; {escape(x['text'])}" for x in e.facts)
                           or muted("협력사를 고르면 근거가 나옵니다" if not self.sup.currentData() else "QIS 에 이 기간의 기록이 없습니다"))
        for k in self.pts:
            note = e.note.get(k, "QIS 기록으로는 알 수 없습니다")
            self.hint[k].setText(f"제안 {e.pts[k]}점 — {note}" if k in e.pts else note)
        self.hint["safe"].setText(e.safe or "안전특성으로 등록한 부품이 없습니다")
        for key, opts, got in (("must", K.MUST, e.must), ("site", K.SITE, e.site)):
            for k, _t, d in opts:
                self.hint[f"{key}.{k}"].setText(escape(d) + (" " + badge(f"QIS: {got[k]}", "warn") if k in got else ""))
        self.b_fill.setEnabled(bool(e.pts or e.safe))
        self.show_judge()

    def show_judge(self) -> None:
        j = K.judge(self.cfg, {**self.p, **self.value()})
        worst = f"빈칸 {j.blanks}개를 채우면 바뀔 수 있는 판정: {K.VERDICT[j.worst][0]}" if j.worst else ""
        self.verdict.setText(f"{badge(j.t, j.cls)} <b>{escape(j.score_t)}</b> {muted(j.why)}" + (f"<br>{badge('확인', 'warn')} {escape(worst)}" if worst else ""))

    def fill_blanks(self) -> None:
        """비어 있는 점수와 제품안전만. 필수 조건 · 현장 확인은 사용자가 판단."""
        for k, n in self.ev.pts.items():
            if self.pts[k].currentData() is None:
                self.pts[k].setCurrentIndex(n + 1)
        if self.ev.safe and not self.safe.currentData():
            self.safe.setCurrentIndex(self.safe.findData("Y"))

    def _trip(self) -> None:
        """있던 묶음을 고르면 그 묶음의 달로 (달을 정하기 전일 때만)."""
        m = self.trips.get(self.trip.currentText().strip())
        if m and not self.month.currentData():
            self.month.setCurrentIndex(m)

    def value(self) -> dict:
        return {"year": self.y, "supplierId": self.sup.currentData() or "", "pts": {k: c.currentData() for k, c in self.pts.items() if c.currentData() is not None},
                "safe": self.safe.currentData(), **{key: [k for k, x in xs.items() if x.isChecked()] for key, xs in self.chk.items()},
                "month": self.month.currentData(), "trip": self.trip.currentText().strip(), "hold": self.hold.text(),
                **{k: e.toPlainText() for k, e in self.text.items()}}

    def save(self) -> bool:
        b = again.build(self.db, self, "save", lambda: K.save(self.db, self.rid, self.value(), new_id=self._new_id), given=self._new_id)
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        if not self.rid:
            self._new_id = b.record["id"]            # 저장되지 못한 뒤 다시 저장할 때 같은 id 로
        return self._store(b.changes, (K.COLL, b.record["id"]), b.message)

    def delete(self) -> bool:
        if self.ro or not self.rid or not _confirm(self, *K.delete_ask(self.db, self.rid), ok="빼기"):
            return False
        b = again.build(self.db, self, "delete", lambda: K.delete(self.db, self.rid))
        t = Track(self.db, self.writer)
        ok, err, warns = t.save(b.changes, main=(K.COLL, self.rid)) if not b.error else (False, b.error, [])
        if not ok:
            QMessageBox.critical(self, "삭제하지 못했습니다", err)
            return False
        self.notify(" · ".join([b.message, *warns]))
        t.offer(b.message)
        self.saved = True
        self.accept()
        return True


# ---- 자체점검 기록 ----
class SelfDialog(_Form):
    """협력사가 점검하고 우리가 자료를 검토 — 달마다 요청 · 받음 · 결과. 2자 심사 건수에는 넣지 않음."""

    def __init__(self, db: Db, writer, rid: str, parent=None, notify=None):
        p = self.p = db.by_id(K.COLL, rid)
        self.rid = rid
        super().__init__(db, writer, parent, notify, f"{p.get('year')}년 자체점검 — {K.sup_name(db, p)}", (720, 560, "supcheck_self"))
        c = K.cfg(db, str(p.get("year")))
        self.months = K.slots(c, p, K.judge(c, p).key)
        top = QHBoxLayout()
        self.pick = Combo()
        for m in self.months:
            self.pick.addItem(K.self_state(db, p, m).t, m)
        cur = next((m for m in self.months if K.self_state(db, p, m).key != "done"), self.months[-1])
        self.pick.setCurrentIndex(self.months.index(cur))
        self.pick.activated.connect(lambda _: self._switch())
        top.addWidget(self.pick)
        top.addWidget(QLabel("2자 심사로 세지 않습니다. 자료가 오지 않거나 같은 불량이 다시 나오면 결과를 '방문 필요' 로 고르세요.", objectName="muted", wordWrap=True), 1)
        self.v.addLayout(top)
        if p.get("check"):
            self.v.addWidget(QLabel(f"받을 자료: {p['check']}", textFormat=Qt.PlainText, wordWrap=True))
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        self.d = {k: DateField("") for k in ("reqDate", "dueDate", "recvDate")}
        for k in ("reqDate", "recvDate"):
            self.d[k].setMaximumDate(QDate.fromString(db.today, "yyyy-MM-dd"))
        self.d["reqDate"].dateChanged.connect(lambda _: self._due())
        self.res = Combo()
        for x in K.SELF_RES:
            self.res.addItem(x or "-", x)
        self.note = grow_text(QPlainTextEdit(), 90)
        self.note.setPlaceholderText("받은 자료에서 확인한 내용")
        for i, (lab, w) in enumerate((("자료 요청일", self.d["reqDate"]), ("제출 기한", self.d["dueDate"]), ("받은 날", self.d["recvDate"]), ("결과", self.res))):
            g.addWidget(QLabel(lab, objectName="muted"), i // 2, i % 2 * 2)
            g.addWidget(w, i // 2, i % 2 * 2 + 1)
            w.setEnabled(not self.ro)
        g.addWidget(QLabel("검토 내용", objectName="muted"), 2, 0, Qt.AlignTop)
        g.addWidget(self.note, 2, 1, 1, 3)
        self.note.setEnabled(not self.ro)
        self.v.addLayout(g)
        self.docs_at = QVBoxLayout()
        self.v.addLayout(self.docs_at)
        self.v.addStretch(1)
        self.docs: AttachBox | None = None
        self._load(cur)
        self._bar()

    def _load(self, m: int) -> None:
        self.m, x = m, K.self_rec(self.p, m)
        for k in ("recvDate", "reqDate", "dueDate"):                 # 기한은 요청일 뒤에 (요청일을 넣으면 저절로 채워지므로)
            self.d[k].set_iso(x.get(k) or "")
        self.res.setCurrentIndex(max(0, self.res.findData(x.get("result") or "")))
        self.note.setPlainText(x.get("note") or "")
        if self.docs is not None:
            self.docs_at.removeWidget(self.docs)
            self.docs.hide()
            self.docs.deleteLater()
        self.docs = AttachBox(self.db, x.get("docs") or [], editable=not self.ro, mode="chip", accept=A.INSP_ACCEPT, add_label="+ 받은 자료 첨부",
                              notify=lambda t: QMessageBox.information(self, "첨부", t))
        self.docs_at.addWidget(self.docs)

    def _switch(self) -> None:
        m = self.pick.currentData()
        if m == self.m:
            return
        if not self.ro and self.value() != self._first and not _confirm(self, "저장하지 않고 다른 달을 열까요?", "바꾼 내용은 사라집니다.", ok="열기"):
            self.pick.setCurrentIndex(self.months.index(self.m))
            return
        self._load(m)
        self._first = self.value()

    def _due(self) -> None:
        if self.d["reqDate"].iso() and not self.d["dueDate"].iso():
            self.d["dueDate"].set_iso(add_days(self.d["reqDate"].iso(), K.SELF_DUE))

    def value(self) -> dict:
        return {**{k: d.iso() for k, d in self.d.items()}, "result": self.res.currentData(), "note": self.note.toPlainText(), "docs": self.docs.ids()}

    def save(self) -> bool:
        b = again.build(self.db, self, "save", lambda: K.save_self(self.db, self.rid, self.m, self.value()))
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        return self._store(b.changes, (K.COLL, self.rid), b.message, FileOps(put=self.docs.new_recs(), drop=list(self.docs.removed)))


# ---- 판정기준 ----
class CfgDialog(_Form):
    def __init__(self, db: Db, writer, y: str, parent=None, notify=None):
        self.y = y
        super().__init__(db, writer, parent, notify, f"{y}년 판정기준", (620, 560, "supcheck_cfg"))
        c = K.cfg(db, y)
        self.v.addWidget(QLabel(f"{y}년부터 씁니다. 그 앞 해의 판정은 바뀌지 않습니다. 저장하면 {y}년의 모든 점수와 판정을 다시 계산합니다.", objectName="muted", wordWrap=True))
        f = QFormLayout()
        self.w, self.n = {}, {}
        for box, k, t, val in (*((self.w, k, f"배점 — {t}", c["w"][k]) for k, t, _n, _l in K.ITEMS), *((self.n, k, t, c[k]) for k, t, _n in K.CFG_NUM)):
            e = box[k] = QLineEdit(str(val))
            e.setValidator(QIntValidator(0, 100, e))
            e.setMaximumWidth(90)
            e.setEnabled(not self.ro)
            f.addRow(t, e)
        self.v.addLayout(f)
        self.sum = QLabel(objectName="muted")
        self.v.addWidget(self.sum)
        for e in self.w.values():
            e.textChanged.connect(lambda _: self._sum())
        self._sum()
        self.v.addStretch(1)
        self._bar()

    def _sum(self) -> None:
        self.sum.setText(f"배점 합계 {sum(int(e.text() or 0) for e in self.w.values())} (100이어야 합니다)")

    def value(self) -> dict:
        num = lambda e: int(e.text()) if e.text().isdecimal() else None  # noqa: E731
        return {"w": {k: num(e) for k, e in self.w.items()}, **{k: num(e) for k, e in self.n.items()}}

    def save(self) -> bool:
        changes, err = again.build(self.db, self, "save", lambda: K.save_cfg(self.db, self.y, self.value()))
        if err:
            QMessageBox.warning(self, "저장 전 확인", err)
            return False
        return self._store(changes, ("doc", "settings"), f"{self.y}년 판정기준을 저장했습니다")
