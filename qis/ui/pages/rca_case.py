"""RCA 건 창 — v6.1 czShow · czCaseHTML (qis-desktop 6fe15b7 27c-rca-views.js · 27d · 27e).

머리: 번호 · TIER · 상태 · 목표 종결 배지, 제목, 상태 고르기, '전체 이력 · A3' · '8D 보고서' · 단계 되돌림 · 다음 단계 (또는 다시 열기),
연결 요약 (NCR · 불량 · 심각도 · 비용 · 사내 분석), 단계 줄 (다음 단계를 누르면 남은 조건), 공 · 다음 행동 · 재확인일 · '2일 뒤 다시 보기'.
탭: 기본 · 격리·처분 (봉쇄 표) · 원인분석 · FAR 회신 · 대책·검증 · 조치 · 표준화·종결 (표준화 문서 표).
칸은 v6 처럼 칸을 벗어나면 (고르기는 고르면) 바로 저장한다. 보이는 값 · 하는 일은 qis/domain/rca_case.py (v6.1 과 같은 결과 — 골든).
기본 탭 위에 연결 불량 · NCR (연결 · 해제 · NCR 발행), 원인분석 탭에 귀책 판정, 이력 탭 — qis/domain/rca_link.py (6단계-가2b).
원인분석 탭의 분석 도구 (워크시트) — qis/domain/rca_ana.py (6단계-가3). 8D 보고서 · 삭제 — qis/domain/rca_new.py (6단계-가4).
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDoubleValidator
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QCompleter, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ...domain import again
from ...domain import Db
from ...domain import contain as K
from ...domain import qrqc_rca as QR
from ...domain import rca_case as C
from ...domain import rca_ana as AN
from ...domain import rca_link as L
from ...domain import rca_new as N
from ...domain.defect_list import stage_badges
from ...domain.js import locale_num
from ...domain.terms import BALL, ball_text
from ..acts import ActRunner
from ..help import TermHint
from ..rich import badge
from ..tables import RowTable
from ..theme import T
from .defect_form import DateField, save_changes
from .issue_form import _confirm, _reason
from ..fit import fit_dialog
from ..grid import FULL, AutoGrid
from ..widgets import Combo, grow_text
from ...i18n import josa_ro
from ..picker import part_picker
from .rca_new import ask_text
from ..gone import gone

RED = T["red"]
CHIP = {"bad": f"color:{RED};font-weight:600", "warn": f"color:{T['warn']};font-weight:600", "mut": f"color:{T['sub']}", "inf": f"color:{T['ink']}",
        "svA": f"color:{RED};font-weight:600", "svB": f"color:{T['ink']};font-weight:600", "svC": f"color:{T['sub']}"}
STG = {"done": T["sub"], "cur": T["pri"], "skip": T["skip"], "": T["ink"]}
UNDO_MS = 10000                     # 워크시트 삭제 뒤 '되돌리기' 를 보이는 시간 (v6 offerUndo)
LATE_NOTES = ("사내 분석 대상이 ‘없음’", "아직 작성한 워크시트가 없습니다")


class _Area(QPlainTextEdit):
    """여러 줄 칸 — 칸을 벗어날 때 저장 (v6 change)."""
    left = Signal()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.left.emit()


def _chip(x: dict) -> QLabel:
    cls = x["cls"].split()[-1]
    if x["cls"].startswith("badge"):
        sty = {"t3": f"color:{RED};font-weight:700", "t2": f"color:{T['warn']};font-weight:700", "t1": f"color:{T['ink']};font-weight:600",
               "t0": f"color:{T['sub']}", "st-ing": f"color:{T['pri']};font-weight:600", "st-hold": f"color:{T['warn']}", "st-done": f"color:{T['sub']}",
               "st-cancel": f"color:{T['sub']}"}.get(cls, "")
    elif x["cls"] == "mono":
        sty = "font-family:monospace;font-weight:600"
    else:
        sty = CHIP.get(cls, "")
    lab = QLabel(f"<span style=\"{sty}\">{escape(x['t'])}</span>", textFormat=Qt.RichText)
    lab.setToolTip(x.get("title", ""))
    return lab


def _combo(L: list, cur: str, on: Callable[[str], None], ro: bool) -> QComboBox:
    cb = Combo()
    for v, t in L:
        cb.addItem(t, v)
    cb.setCurrentIndex(max(0, cb.findData(cur)))
    cb.setEnabled(not ro)
    cb.activated.connect(lambda _=0, cb=cb: on(cb.currentData()))
    return cb


def _line(val: str, on: Callable[[str], None], ro: bool) -> QLineEdit:
    e = QLineEdit(val)
    e.setReadOnly(ro)
    e.editingFinished.connect(lambda e=e, v0=val: on(e.text()) if e.text() != v0 and e.isModified() else None)
    return e


def _date(val: str, on: Callable[[str], None], ro: bool) -> DateField:
    d = DateField(val)
    d.setEnabled(not ro)
    d.last = val

    def fire(*_):                        # 달력을 누르고 칸을 떠나도 한 번만 (v6 change 처럼 값이 바뀔 때만)
        if d.iso() != d.last:
            d.last = d.iso()
            on(d.last)
    d.editingFinished.connect(fire)
    d.calendarWidget().clicked.connect(fire)
    return d


HIST_BADGE = {"t0": "mut", "t1": "inf", "t2": "warn", "t3": "bad", "st-done": "ok"}


def _ask_body(q: dict) -> str:
    """물음 글 (v6 askConfirm 의 msg · items · note)."""
    return "\n".join(x for x in (q.get("msg", ""), "\n".join("· " + i for i in q.get("items", [])), q.get("note", "")) if x)


class Later(QObject):
    """다시 그리기를 미룸 (v6 czSoft) — 마우스를 누르고 있으면 뗄 때까지, 고르기 목록 · 달력이 열려 있으면 닫힐 때까지,
    아니면 지금 처리 중인 일 (포커스 옮기기 등) 이 끝난 뒤. 열린 목록을 다시 그리면 목록이 닫히고 포커스가 없어짐."""

    def __init__(self, fn: Callable[[], None], parent: QObject):
        super().__init__(parent)
        self.fn, self.pending, self.waiting = fn, False, None

    @staticmethod
    def busy() -> bool:
        return QApplication.mouseButtons() != Qt.NoButton or QApplication.activePopupWidget() is not None

    def request(self) -> None:
        self.pending = True
        if self.waiting is not None:
            return
        pop = QApplication.activePopupWidget()
        if pop is not None:                       # 목록 · 달력이 닫힐 때
            self.waiting = pop
            pop.installEventFilter(self)
            pop.destroyed.connect(self._resume)
        elif QApplication.mouseButtons() != Qt.NoButton:
            self.waiting = QApplication.instance()
            self.waiting.installEventFilter(self)
        else:
            QTimer.singleShot(0, self, self.run)

    def eventFilter(self, o, e):
        w = self.waiting
        if w is QApplication.instance():
            done = e.type() == QEvent.MouseButtonRelease
        else:
            done = o is w and e.type() == QEvent.Hide
        if done:
            self._resume()
        return False

    def _resume(self, *_) -> None:
        if self.waiting is not None:
            try:
                self.waiting.removeEventFilter(self)
            except RuntimeError:                  # 목록이 이미 지워짐
                pass
            self.waiting = None
        QTimer.singleShot(0, self, self.run)

    def run(self) -> None:
        if not self.pending:
            return
        if self.busy():                           # 손을 뗐더니 목록이 열림 (고르기 상자를 누름) — 다시 기다림
            self.request()
            return
        self.pending = False
        self.fn()


def retire(old: QWidget, later: list | None = None) -> None:
    """다시 그려서 바뀐 옛 칸 묶음 — 신호를 끊음 (포커스를 잃어도 저장하지 않음. 쓰던 글은 focus_restore 가 새 칸으로 옮김).
    later 가 있으면 숨기기는 새 칸에 포커스를 준 뒤에 (먼저 숨기면 포커스가 엉뚱한 칸으로 갔다가 돌아오며 그 칸이 저장됨)."""
    for o in old.findChildren(QObject):
        o.blockSignals(True)
    old.blockSignals(True)
    if later is None:
        old.hide()
    else:
        later.append(old)


def _fkey(w: QWidget | None, root: QWidget):
    while w is not None and w is not root:
        k = w.property("fkey")
        if k:
            return w, k
        w = w.parentWidget()
    return None, None


def focus_state(root: QWidget) -> dict | None:
    """지금 포커스가 있는 칸 (fkey) 과 쓰던 글 · 커서 (v6 czFkey)."""
    fw = QApplication.focusWidget()
    w, k = _fkey(fw, root)                 # 고르기 목록 · 달력이 열려 있으면 포커스는 그 (다른 창의) 목록에 있음 — 부모를 따라 칸을 찾음
    if not k or not root.isAncestorOf(w):
        return None
    st = {"k": k}
    if isinstance(w, QLineEdit):
        st.update(text=w.text(), mod=w.isModified(), cur=w.cursorPosition())
    elif isinstance(w, QPlainTextEdit):
        st.update(text=w.toPlainText(), mod=w.document().isModified(), cur=w.textCursor().position())
    return st


def focus_restore(roots: list, st: dict) -> QWidget | None:
    """다시 그린 뒤 같은 칸에 포커스 — 저장 전에 쓰던 글이 있으면 그대로 옮김 (칸을 벗어날 때 저장)."""
    for r in roots:
        if r is None:
            continue
        for w in r.findChildren(QWidget):
            if w.property("fkey") != st["k"]:
                continue
            if isinstance(w, QLineEdit) and "text" in st:
                if st["mod"] and w.text() != st["text"]:
                    w.setText(st["text"])
                    w.setModified(True)
                w.setCursorPosition(min(st["cur"], len(w.text())))
            elif isinstance(w, QPlainTextEdit) and "text" in st:
                if st["mod"] and w.toPlainText() != st["text"]:
                    w.setPlainText(st["text"])
                    w.document().setModified(True)
                cur = w.textCursor()
                cur.setPosition(min(st["cur"], len(w.toPlainText())))
                w.setTextCursor(cur)
            w.setFocus()
            return w
    return None


class _CtTable(RowTable):
    """봉쇄 표 (v6 ctEditHTML 'case') — 칸 · 줄 추가 · 줄 지우기마다 그 한 가지만 바로 저장 (다른 줄의 값은 손대지 않음)."""
    COLS = [("loc", "위치", "text"), ("target", "대상 (EA)", "text"), ("sorted", "선별 (EA)", "text"), ("ng", "불량 (EA)", "text"),
            ("act", "처리", "choice", [(a, a or "-") for a in K.CT_ACT]), ("done", "완료일", "date")]

    def __init__(self, dlg: "CaseDialog", ct: list, ro: bool):
        self.dlg = dlg
        rows = [dict(zip([c[0] for c in self.COLS], r)) for r in ct]
        super().__init__(rows, self.COLS, new_row=lambda: K.ct_row({}), add_label="+ 위치 추가", readonly=ro,
                         setter=lambda i, k, v: dlg.ct(C.ct_set(i, k, v), soft=True), note=lambda: _ct_foot(self.rows))

    def render(self) -> None:
        if not getattr(self, "_gone", False):
            super().render()

    def set_cell(self, i: int, key: str, val) -> None:
        self._gone = True                   # 저장하면 창이 새 표를 그림 — 이 표는 다시 그리지 않음
        super().set_cell(i, key, val)

    def _item_changed(self, it) -> None:
        if not self._fill:
            self._gone = True
        super()._item_changed(it)

    def add_row(self) -> None:
        self._gone = True
        self.dlg.ct(C.ct_add)

    def del_row(self, i: int) -> None:
        self._gone = True
        self.dlg.ct(C.ct_del(i))


def _ct_foot(rows: list) -> str:
    """합계 줄 (v6 ctFootHTML)."""
    o = K.ct_tot(rows)
    return f"합계 {locale_num(o['T'])} · {locale_num(o['S'])} · {locale_num(o['N'])}" + (f"   남음 {locale_num(o['left'])} EA" if o["T"] else "")


class CaseDialog(ActRunner, QDialog):
    def __init__(self, db: Db, writer, cid: str, parent=None, notify: Callable[[str], None] | None = None, readonly_reason: str = "",
                 tab: str = "basic"):
        super().__init__(parent)
        self.db, self.writer, self.cid = db, writer, cid
        self.ro = writer is None
        self.readonly_reason = readonly_reason
        self.notify = notify or (lambda m: None)
        self.tab = tab if tab in C.TAB_IDS else "basic"
        self.show_gate = False
        self.changed = False
        self.deleted = False
        self.w: dict[str, QWidget] = {}         # 칸 이름 → 칸 (시험 · 포커스 되돌리기)
        self._busy = False
        self._drawing = False
        self._old: list[QWidget] = []
        self.later = Later(self.refresh, self)
        self.v_checks: dict[str, QCheckBox] = {}     # 귀책 판정 상자 (원인분석 탭)
        self.v_share: QLineEdit | None = None
        fit_dialog(self, 1320, None, "rca_case")      # v6: 너비 min(1320, 화면), 높이 = 화면 − 48
        v = self.outer = QVBoxLayout(self)
        self.headbox = QWidget()
        v.addWidget(self.headbox)
        self.tabbox = QWidget()
        v.addWidget(self.tabbox)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        self.scroll = sc
        holder = QWidget()                   # 탭 내용은 이 안에서 바꿈 (스크롤 영역의 setWidget 은 옛것을 바로 지우고 포커스를 옮김)
        self.hl = QVBoxLayout(holder)
        self.hl.setContentsMargins(0, 0, 0, 0)
        self.body_box = QWidget()
        self.hl.addWidget(self.body_box)
        sc.setWidget(holder)
        v.addWidget(sc, 1)
        foot = QHBoxLayout()
        self.msg = QLabel(objectName="muted", wordWrap=True)
        foot.addWidget(self.msg, 1)
        self.b_undo = QPushButton("되돌리기")
        self.b_undo.clicked.connect(self.ana_undo)
        self.b_undo.hide()
        self._undo = None
        self.undo_timer = QTimer(self, singleShot=True, interval=UNDO_MS)     # 하나만 — 다시 지우면 처음부터 다시 셈 (검토 PR #28)
        self.undo_timer.timeout.connect(self._undo_off)
        foot.addWidget(self.b_undo)
        self.b_del = QPushButton("삭제", objectName="danger")
        self.b_del.clicked.connect(self.delete_case)
        if self.ro:
            self.b_del.hide()           # 레이아웃에 넣기 전에 setVisible(True) 하면 따로 창으로 뜸
        foot.addWidget(self.b_del)
        self.b_close = QPushButton("닫기")
        self.b_close.clicked.connect(self.close_flush)
        foot.addWidget(self.b_close)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.clicked.connect(self.save_close)
        if self.ro:
            self.b_save.hide()          # 레이아웃에 넣기 전에 setVisible(True) 하면 따로 창으로 뜸
        foot.addWidget(self.b_save)
        v.addLayout(foot)
        self.refresh()

    @property
    def c(self) -> dict | None:
        return self.db.by_id("cases", self.cid)

    # ---- 저장 ----
    def _built(self, key: tuple, make: Callable[[], C.Done]) -> C.Done:
        """key: 하는 일과 그 대상 — 답을 모르는 채 다른 일을 하면 앞의 번호를 물려받지 않음."""
        return again.build(self.db, self, key, make)

    def apply(self, d: C.Done, soft: bool = False, also: tuple = ()) -> bool:
        """하는 일의 결과를 저장하고 다시 그림. 저장할 것이 없으면 탭 · 게이트 · 안내만.
        soft: 칸을 벗어나며 저장한 경우 — 저장은 바로, 다시 그리기는 미룸 (v6 czSoft: 지금 누른 칸이 사라지지 않게)."""
        if self.ro:
            return False
        # also: 이 RCA 와 함께 고치는 기록 [(coll, id)] — 남이 먼저 고쳤으면 말없이 빠지지 않고 거부됨 (함께 쓰기)
        main = [("cases", self.cid), *(also if self.db.revs is not None else ())]
        redraw = self.later.request if soft else self.refresh
        if d.toast:
            self.note(d.toast)
        if d.show_gate is not None:
            self.show_gate = d.show_gate
        if d.tab:
            self.tab = d.tab
        if d.changes:
            ok, err, side = save_changes(self.db, self.writer, d.changes, main=main)
            if not ok:
                QMessageBox.warning(self, "저장하지 못했습니다", err)
                redraw()
                return False
            self.changed = True
            if side:
                self.note("\n".join(side))
        redraw()
        return True

    def set(self, k: str, v) -> bool:
        """칸 하나 (v6 czSetField). 종결된 건의 상태를 바꾸면 사유를 묻고 다시 엶."""
        if self._busy or self.ro or self._drawing:
            return False
        self._busy = True
        try:
            d = self._built(("set", k), lambda: C.set_field(self.db, self.cid, k, v))
            if d.reopen:
                return self.reopen(d.reopen)
            return self.apply(d, soft=True)
        finally:
            self._busy = False

    def note(self, t: str) -> None:
        self.msg.setText(t)
        self.notify(t)

    # ---- 단계 ----
    def stage_next(self) -> bool:
        return self.apply(self._built(("stage_next", (self.c or {}).get("Stage")), lambda: C.stage_next(self.db, self.cid)))

    def stage_prev(self) -> bool:
        ps = C.prev_stage(self.c)
        if not ps:
            return False
        r = _reason(self, f"{ps} 단계로 되돌릴까요?", "되돌린 사유가 이력에 남습니다.", "되돌리는 사유", "예: 원인 재분석 필요 · 대책 효과 미흡")
        if not r:
            return False
        return self.apply(self._built(("stage_prev", ps), lambda: C.stage_prev(self.db, self.cid, r)))

    def reopen(self, to_status: str = "") -> bool:
        c = self.c
        ps = C.prev_stage(c) or c.get("Stage")
        r = _reason(self, f"{c.get('CaseNo')} 종결을 취소하고 다시 열까요?", f"단계는 {ps}(으)로 돌아가고 종결일이 지워집니다. 사유와 함께 이력에 남습니다.",
                    "다시 여는 사유", "예: 동일 불량 재발 · 고객 추가 요청 · 종결 판단 오류")
        if not r:
            self.refresh()
            return False
        return self.apply(self._built(("reopen", to_status), lambda: C.reopen(self.db, self.cid, r, to_status)))

    def bump(self) -> bool:
        return self.apply(self._built(("bump",), lambda: C.bump(self.db, self.cid)))

    def show_gate_now(self) -> None:
        self.show_gate = True
        self.refresh()

    def goto(self, tab: str, f: str = "") -> None:
        """게이트의 조건을 누름 — 그 탭으로 가서 칸에 포커스."""
        if tab != "head":
            self.tab = tab
        self.refresh()
        w = self.w.get(f)
        if w is not None:
            w.setFocus()

    def go_tab(self, tab: str) -> None:
        self.tab = tab
        self.refresh()

    # ---- 조치 ----
    def act_set(self, aid: str, f: str, v) -> bool:
        if self._drawing:
            return False
        return self.apply(self._built(("act_set", aid, f), lambda: C.act_set(self.db, aid, f, v)), soft=True, also=(("actions", aid),))

    def add_act(self) -> bool:
        return self.apply(self._built(("add_act",), lambda: C.add_act(self.db, self.cid)))

    def del_act(self, aid: str) -> bool:
        a = self.db.by_id("actions", aid)
        if not a:
            return False
        if a.get("Title") and not _confirm(self, "이 조치를 삭제할까요?", a.get("Title") or "", "삭제"):
            return False
        return self.apply(self._built(("del_act", aid), lambda: C.del_act(self.db, aid)), also=(("actions", aid),))

    def ghost(self, cat: str, title: str, due: str) -> bool:
        if not title.strip() or self._drawing:
            return False
        return self.apply(self._built(("ghost", cat, title.strip()), lambda: C.ghost_add(self.db, self.cid, cat, title, due)), soft=True)

    def esc_acts(self) -> bool:
        return self.apply(self._built(("esc_acts",), lambda: C.esc_acts(self.db, self.cid)))

    def ct(self, fn, soft: bool = False) -> bool:
        """봉쇄 표를 고침 (v6 czCtSet · czCtAdd · czCtDel — 바꾸면 바로 저장). 칸 고치기는 soft (다시 그리기를 미룸)."""
        if self._drawing:
            return False
        return self.apply(self._built(("ct",), lambda: C.ct_edit(self.db, self.cid, fn)), soft=soft)

    # ---- 닫기 ----
    def _flush(self) -> None:
        f = self.focusWidget()
        if f is not None and f is not self.b_close and f is not self.b_save:
            f.clearFocus()                # 쓰던 칸을 벗어나며 저장 (v6 czFlush)

    def close_flush(self) -> None:
        self._flush()
        self.accept() if self.changed else self.reject()

    # ---- 삭제 · 보고서 (6단계-가4) ----
    def delete_case(self) -> bool:
        """RCA 삭제 (v6 czDelCase) — 묻고, 불량 · NCR 의 연결을 풀고 조치와 함께 지움. 저장이 거부되면 아무것도 바뀌지 않음."""
        if self.ro or self._drawing:
            return False
        self._flush()
        q = N.del_ask(self.db, self.cid)
        if not q or not _confirm(self, q["title"], ask_text(q), "삭제"):
            return False
        d = self._built(("delete",), lambda: N.delete_case(self.db, self.cid))
        from ..undo import Track
        t = Track(self.db, self.writer)
        ok, err, side = t.save(d.changes, main=[("cases", self.cid), *((c, i) for c, i, x in d.changes if x is None and c == "actions" and self.db.revs is not None)])
        if not ok:
            QMessageBox.warning(self, "삭제하지 못했습니다", err)
            return False
        self.changed = self.deleted = True
        self.notify(" · ".join(x for x in (d.toast, *side) if x))
        t.offer(d.toast)                         # 10초 안에 되돌리기 (v6 offerUndo)
        self.accept()
        return True

    def report(self) -> str:
        """8D 보고서 (v6 czReport) — v6 과 같은 HTML 을 PDF 로 저장 (NCR 8D 출력과 같은 방법). 돌려줌: 저장한 경로."""
        from . import ncr_print
        self._flush()
        if not self.c:
            return ""
        return ncr_print.save_report(self, lambda: N.report_html(self.db, self.cid), self.note)

    def save_close(self) -> None:
        self._flush()
        self.notify("저장했습니다")
        self.accept()

    # ---- 연결 불량 · NCR · 귀책 판정 (6단계-가2b) ----
    def _done(self, changed: bool) -> None:
        """다른 창 (NCR · 불량 진행 · NCR 발행) 을 닫은 뒤 — 저장했으면 이 창도 다시 그림 (부른 화면도 다시 그리게 changed)."""
        if changed:
            self.changed = True
            self.refresh()

    def link_def(self, did: str) -> bool:
        return bool(did) and self.apply(self._built(("link_def", did), lambda: L.link_def(self.db, self.cid, did)), also=(("defects", did),))

    def unlink_def(self, did: str) -> bool:
        return self.apply(self._built(("unlink_def", did), lambda: L.unlink_def(self.db, self.cid, did)), also=(("defects", did),))

    def link_ncr(self, nid: str) -> bool:
        return bool(nid) and self.apply(self._built(("link_ncr", nid), lambda: L.link_ncr(self.db, self.cid, nid)), also=(("ncrs", nid),))

    def unlink_ncr(self) -> bool:
        nid = (self.c or {}).get("NcrId")
        if not nid:
            return False
        return self.apply(self._built(("unlink_ncr",), lambda: L.unlink_ncr(self.db, self.cid)), also=(("ncrs", nid),))

    def issue_ncr(self):
        """'연결 불량으로 NCR 발행' — NCR 이 없는 첫 연결 불량으로 불량에서 NCR 발행 (v6 ncrFromDefect)."""
        if self.ro:
            return None
        d = L.issue_target(self.db, self.cid)
        if not d.ret:
            if d.toast:
                self.note(d.toast)
            return None
        return self.run(("ncrFromDefect", d.ret))

    def verdict(self, v: str, ids: list[str] | None = None, share: str | None = None) -> bool:
        """귀책 판정 (v6 czApplyVerdict) — 고른 불량 · 공동이면 협력사 부담 %, 묻고 저장, 협력사 · 공동이면 이어서 NCR 발행을 물음."""
        if self.ro:
            return False
        if ids is None:
            ids = [k for k, cb in self.v_checks.items() if cb.isChecked()]
        if share is None:
            share = self.v_share.text() if getattr(self, "v_share", None) is not None else ""
        q = L.verdict_ask(self.db, self.cid, ids, v, share)
        if "error" in q:
            if q["error"]:
                self.note(q["error"])
            return False
        if not _confirm(self, q["title"], _ask_body(q), q["ok"]):
            return False
        d = self._built(("verdict", v, tuple(ids), share), lambda: L.apply_verdict(self.db, self.cid, ids, v, share))
        if not self.apply(d, also=tuple(("defects", i) for i in ids)):
            return False
        off = L.ncr_offer(self.db, *d.ret)
        if off and _confirm(self, off["title"], _ask_body(off), off["ok"]):
            from .ncr_form import issue_from_defect
            dlg = issue_from_defect(self, self.db, self.writer, off["first"], off["extra"], notify=self.notify, readonly_reason=self.readonly_reason)
            self._done(dlg is not None and dlg.changed)
        return True

    # ---- 분석 도구 (6단계-가3) ----
    def ana_add(self, tool: str) -> bool:
        """워크시트 추가 (v6 addAna) — 추가한 워크시트가 보이게 내림."""
        if self.ro or self._drawing:
            return False
        d = self._built(("ana_add", tool), lambda: AN.add(self.db, self.cid, tool))
        if not self.apply(d):
            return False
        box = getattr(self, "ws_boxes", {}).get(d.ret)
        if box is not None:
            self.scroll.ensureWidgetVisible(box, 0, 0)
        return True

    def ana_toggle(self, aid: str, k: str) -> bool:
        return not self.ro and not self._drawing and self.apply(self._built(("ana_toggle", aid, k), lambda: AN.toggle(self.db, self.cid, aid, k)))

    def ana_del(self, aid: str) -> bool:
        """워크시트 삭제 — 묻고, 지운 뒤 10초 동안 '되돌리기' (v6 offerUndo)."""
        if self.ro or self._drawing:
            return False
        q = AN.del_ask(self.db, self.cid, aid)
        if not q or not _confirm(self, q["title"], q["note"], "삭제"):
            return False
        d = self._built(("ana_del", aid), lambda: AN.delete(self.db, self.cid, aid))
        if not self.apply(d) or not d.ret:
            return False
        self._undo = d.ret
        self.b_undo.show()
        self.undo_timer.start()                 # 앞 삭제의 시간은 버림 — 앞 워크시트의 시간이 이번 '되돌리기' 를 일찍 숨기지 않게
        return True

    def ana_undo(self) -> bool:
        if not getattr(self, "_undo", None) or self.ro:
            return False
        a, at = self._undo
        self._undo_off()
        return self.apply(self._built(("ana_undo", a.get("id")), lambda: AN.restore(self.db, self.cid, a, at)))

    def _undo_off(self) -> None:
        self.undo_timer.stop()
        self._undo = None
        self.b_undo.hide()

    def ana_add_item(self, aid: str, kind: str, parent: str = "", cat: str = "") -> bool:
        return not self.ro and not self._drawing and self.apply(self._built(("ana_add_item", aid, kind, parent, cat), lambda: AN.add_item(self.db, self.cid, aid, kind, parent, cat)))

    def ana_del_item(self, aid: str, lst: str, i: int) -> bool:
        return not self.ro and not self._drawing and self.apply(self._built(("ana_del_item", aid, lst, i), lambda: AN.del_item(self.db, self.cid, aid, lst, i)))

    def ana_apply(self, aid: str, src: str, to: str) -> bool:
        return not self.ro and not self._drawing and self.apply(self._built(("ana_apply", aid, src, to), lambda: AN.apply(self.db, self.cid, aid, src, to)))

    def ana_set(self, aid: str, path: str, v) -> bool:
        """워크시트 칸 (v6 'ana' 칸 바꾸기 → czSoft) — 저장은 바로, 다시 그리기는 미룸."""
        if self.ro or self._drawing:
            return False
        return self.apply(self._built(("ana_set", aid, path), lambda: AN.set_path(self.db, self.cid, aid, path, v)), soft=True)

    def open_prog(self) -> bool:
        from .. import nav
        return nav.leave_and_open(self, "rca", self.cid, False, self.close_flush)

    # ---- 그리기 ----
    def refresh(self) -> None:
        c = self.c
        if not c:
            self.reject()
            return
        self.later.pending = False
        st = focus_state(self)
        y = self.scroll.verticalScrollBar().value()
        self._drawing = True                  # 옛 칸이 사라지며 포커스를 잃어도 저장하지 않음 (쓰던 글은 새 칸으로 옮김)
        try:
            self.w = {}
            self.setWindowTitle(f"{c.get('CaseNo') or ''} RCA")
            h = C.head(self.db, c, self.show_gate, self.tab)
            self.tab = h["tab"]
            self._head(h)
            self._tabs(h)
            self._body()
            for k, w in self.w.items():
                if w is not None and not w.property("fkey"):
                    w.setProperty("fkey", k)
            self.scroll.verticalScrollBar().setValue(y)
            if st:
                focus_restore([self.headbox, self.tabbox, self.body_box], st)
            for o in self._old:                # 새 칸에 포커스를 준 뒤에 옛 칸을 숨기고 나중에 지움
                o.hide()
                gone(o)
            self._old.clear()
        finally:
            self._drawing = False

    def _swap(self, old: QWidget, new: QWidget) -> QWidget:
        """옛 칸 묶음을 새것으로 바꿈 — 옛것은 나중에 지움 (지금 신호를 보내고 있는 칸일 수 있으므로)."""
        self.outer.replaceWidget(old, new)
        new.show()                           # 레이아웃은 나중에 보이게 하므로 — 포커스를 주기 전에 보이게
        retire(old, self._old)
        return new

    def _head(self, h: dict) -> None:
        nb = QWidget()                        # 다 채운 뒤에 바꿔 넣음 (보이는 묶음에 나중에 넣은 칸은 늦게 보여서 포커스를 줄 수 없음)
        v = QVBoxLayout(nb)
        v.setContentsMargins(0, 0, 0, 0)
        r1 = QHBoxLayout()
        for x in h["chips"]:
            r1.addWidget(_chip(x))
        t = QLabel(h["h2"], textFormat=Qt.PlainText)
        t.setStyleSheet("font-size:17px;font-weight:600")
        r1.addWidget(t, 1)
        st = _combo(h["status_opts"], h["status"], lambda val: self.set("Status", val), self.ro)
        self.w["Status"] = st
        r1.addWidget(st)
        self.btns: dict[str, QPushButton] = {}
        for b in h["btns"]:
            q = QPushButton(josa_ro(b["t"]), objectName="primary" if b["act"] == "stageNext" else "")
            fn = {"prog": self.open_prog, "report": self.report, "stagePrev": self.stage_prev,
                  "reopen": lambda: self.reopen(""), "stageNext": self.stage_next}[b["act"]]
            q.clicked.connect(lambda _=False, fn=fn: fn())
            if b["act"] == "prog":
                q.setToolTip("이 건의 전체 이력 창을 엽니다. A3 보고서는 건이 종결된 뒤에 거기서 출력합니다")
                from .. import nav
                if not (nav.available()):
                    q.hide()          # 레이아웃에 넣기 전에 setVisible(True) 하면 따로 창으로 뜸
            if b["act"] in ("stagePrev", "reopen", "stageNext"):
                if self.ro:
                    q.hide()          # 레이아웃에 넣기 전에 setVisible(True) 하면 따로 창으로 뜸
            r1.addWidget(q)
            self.btns[b["act"]] = q
        v.addLayout(r1)
        self.qq_btns = []
        qs = QR.qrqcs_of(self.db, self.cid)              # 이 RCA 로 넘긴 신속대응 (v6 에 없음)
        if h["lnk"] or qs:
            r2 = QHBoxLayout()
            for x in h["lnk"]:
                r2.addWidget(_chip(x))
            for q in qs:
                b = QPushButton(f"신속대응 {q.get('no') or ''} 열기")
                b.clicked.connect(lambda _=False, rid=q.get("id"): self.run(("qqOpen", rid)))
                r2.addWidget(b)
                self.qq_btns.append(b)
            r2.addStretch(1)
            v.addLayout(r2)
        sr = QHBoxLayout()
        sr.setSpacing(4)
        self.stage_btns = []
        for s in h["stages"]:
            k = s["cls"].split()
            kind = next((x for x in ("done", "cur", "skip") if x in k), "")
            sub = f"<br><small>{escape(s['sub'])}</small>" if s["sub"] else ""
            gc = f" <b style='color:{RED}'>{escape(s['gc'])}</b>" if s["gc"] else ""
            col = T["warn"] if s["gate"] else STG[kind]
            lab = QLabel(f"<span style='color:{col};{'font-weight:700' if kind == 'cur' or s['gate'] else ''}'>{escape(s['t'])}{gc}{sub}</span>",
                         textFormat=Qt.RichText, alignment=Qt.AlignCenter)
            lab.setFrameShape(QFrame.StyledPanel)
            lab.setToolTip(s["title"])
            if s["gate"]:
                lab.setCursor(Qt.PointingHandCursor)
                lab.mousePressEvent = lambda e: self.show_gate_now()
            sr.addWidget(lab, 1)
            self.stage_btns.append(lab)
        v.addLayout(sr)
        fl = QHBoxLayout()
        fl.addWidget(QLabel(BALL))
        fl.addWidget(TermHint(BALL, "재확인일"))
        ball = _combo(h["ball_opts"], h["ball"], lambda val: self.set("Ball", val), self.ro)
        if h["ballMiss"]:
            ball.setStyleSheet(f"border:1px solid {RED}")
        self.w["Ball"] = ball
        fl.addWidget(ball)
        fl.addWidget(QLabel("다음 행동"))
        na = _line(h["next"], lambda val: self.set("NextAction", val), self.ro)
        self.w["NextAction"] = na
        fl.addWidget(na, 1)
        rl = QLabel("재확인일")
        rl.setToolTip("이 날이 되면 협력사 F/U 내부 탭의 ‘오늘 챙길 일’과 RCA 목록의 ‘내가 볼 것 · 독촉’ 에 다시 나옵니다")
        fl.addWidget(rl)
        rd = _date(h["recheck"], lambda val: self.set("RecheckDate", val), self.ro)
        self.w["RecheckDate"] = rd
        fl.addWidget(rd)
        bp = QPushButton("2일 뒤 다시 보기", toolTip="재확인일을 오늘부터 2일 뒤로 옮깁니다. 목표 종결일은 그대로입니다")
        bp.clicked.connect(self.bump)
        if self.ro:
            bp.hide()          # 레이아웃에 넣기 전에 setVisible(True) 하면 따로 창으로 뜸
        self.b_bump = bp
        fl.addWidget(bp)
        v.addLayout(fl)
        self.gate_box = None
        if h["gate"]:
            g = QFrame()
            g.setStyleSheet(f"QFrame{{border:1px solid {RED};border-radius:4px}}")
            gv = QVBoxLayout(g)
            gv.addWidget(QLabel(f"<b>{escape(h['gate']['b'])}</b>", textFormat=Qt.RichText))
            for it in h["gate"]["items"]:
                a = QLabel(f"<a href='#'>{escape(ball_text(it['t']))}</a>", textFormat=Qt.RichText)
                a.linkActivated.connect(lambda _=None, it=it: self.goto(it["tab"], it["f"]))
                gv.addWidget(a)
            v.addWidget(g)
            self.gate_box = g
        self.headbox = self._swap(self.headbox, nb)

    def _tabs(self, h: dict) -> None:
        nb = QWidget()
        self.tabbar = QHBoxLayout(nb)
        self.tabbar.setContentsMargins(0, 0, 0, 0)
        self.tab_btns: dict[str, QPushButton] = {}
        for t in h["tabs"]:
            b = QPushButton(t["t"] + (" ●" if t["dot"] else ""), checkable=True)
            b.setChecked(t["on"])
            if t["dot"]:
                b.setStyleSheet(f"color:{RED}")
            b.clicked.connect(lambda _=False, k=t["id"]: self.go_tab(k))
            self.tabbar.addWidget(b)
            self.tab_btns[t["id"]] = b
        self.tabbar.addStretch(1)
        self.tabbox = self._swap(self.tabbox, nb)

    def _body(self) -> None:
        c = self.c
        box = QWidget()
        v = QVBoxLayout(box)
        if self.tab == "hist":
            self._hist(v)
            self._put_body(box, v)
            return
        b = C.body(self.db, c, self.tab, self.show_gate)
        if self.tab == "basic":
            self._link(v)
        late = [n for n in b["notes"] if self.tab == "cause" and n.startswith(LATE_NOTES)]      # 원인분석 탭: 도구 고르기 아래에 보임 (v6 causeHTML)
        for n in b["notes"]:
            if n in late:
                continue
            lab = QLabel(n, wordWrap=True)
            lab.setStyleSheet(f"background:{T['bg']};padding:6px;color:{T['ink']}")
            v.addWidget(lab)
        if b["vf"]:
            v.addWidget(QLabel(f"<span style='color:{T['sub']}'>{escape(b['vf'])}</span>", textFormat=Qt.RichText, wordWrap=True))
        if self.tab == "actions":
            self._acts(v, b)
        else:
            if self.tab == "cause":
                self._verdict(v)
                self._cause(v, b["fields"], late)
            else:
                self._grid(v, b["fields"])
        self._put_body(box, v)

    def _cause(self, v: QVBoxLayout, fields: list[dict], late: list[str]) -> None:
        """원인분석 탭 (v6 causeHTML) — 분석 대상 (+ 유출 대책 단추), 도구 고르기 · 워크시트 (분석 대상이 '없음' 이면 안내), 원인 결론 칸."""
        from . import rca_ana as UA
        k = 1 + sum(1 for f in fields[1:2] if f.get("type") == "button")
        self._grid(v, fields[:k])
        t = AN.cause_tools(self.db, self.c)
        if t is None:
            for n in late:
                lab = QLabel(n, wordWrap=True)
                lab.setStyleSheet(f"background:{T['bg']};padding:6px;color:{T['ink']}")
                v.addWidget(lab)
        else:
            UA.draw(self, v, t, late[0] if late else "")
        self._grid(v, fields[k:])

    def _put_body(self, box: QWidget, v: QVBoxLayout) -> None:
        v.addStretch(1)
        old, self.body_box = self.body_box, box
        self.hl.replaceWidget(old, box)
        box.show()
        retire(old, self._old)

    def _grid(self, v: QVBoxLayout, fields: list[dict]) -> None:
        g = AutoGrid(cols=4, narrow=(900, 2), hgap=14, vgap=8)       # v6 `.cz .grid` 4열, 화면 900 이하 2열 · w4 는 한 줄 전체
        v.addLayout(g)
        for f in fields:
            g.add(self._field(f), span={1: 1, 2: 2, 4: FULL}[f["w"]])

    def _field(self, f: dict) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(2)
        lab = QLabel(f["label"].replace(" + 위치 추가", ""), objectName="muted")
        if f["miss"]:
            lab.setStyleSheet(f"color:{RED};font-weight:600")
        t, key, ro = f.get("type"), f.get("key"), self.ro
        if key == "Tier":
            lr = QHBoxLayout()
            lr.addWidget(lab)
            lr.addWidget(TermHint("TIER"))
            lr.addStretch(1)
            lay.addLayout(lr)
        else:
            lay.addWidget(lab)
        inp: QWidget | None = None
        if t == "cttable":
            tb = _CtTable(self, f["ct"], ro)
            lay.addWidget(tb)
            for x in f["linked"]:
                lay.addWidget(QLabel(f"연결된 표 — {x['title']} (보기만)", objectName="muted"))
                lay.addWidget(QLabel("<br>".join(escape(" · ".join(r)) for r in x["rows"]) or "입력한 줄이 없습니다", textFormat=Qt.RichText))
            self.w["Contain"] = tb
        elif t == "sdtable":
            gw = QWidget()
            gg = QGridLayout(gw)
            for j, hd in enumerate(("문서", "갱신", "개정번호", "개정일")):
                gg.addWidget(QLabel(hd, objectName="muted"), 0, j)
            for i, ((k, lab_), cells) in enumerate(zip(K.SD_DOCS, f["sd"]), start=1):
                gg.addWidget(QLabel(lab_), i, 0)
                (fs, vs), (fr, vr), (fd, vd) = cells
                cb = _combo([[a, b] for a, b in K.SD_ST], vs, lambda val, fs=fs: self.set(fs, val), ro)
                gg.addWidget(cb, i, 1)
                le = _line(vr, lambda val, fr=fr: self.set(fr, val), ro)
                gg.addWidget(le, i, 2)
                de = _date(vd, lambda val, fd=fd: self.set(fd, val), ro)
                gg.addWidget(de, i, 3)
                self.w[fs], self.w[fr], self.w[fd] = cb, le, de
            inp = gw
        elif t == "select":
            inp = _combo(f["opts"], f["value"], lambda val, key=key: self.set(key, val), ro)
        elif t in ("text", "number"):
            inp = _line(f["value"], lambda val, key=key: self.set(key, val), ro)
            if f.get("combo") == "parts":
                inp.setPlaceholderText("번호·품명·협력사로 검색")
                pk = part_picker(inp, self.db)
                pk.picked.connect(lambda t, key=key: self.set(key, t))
            if f.get("list") == "dlOwners":
                inp.setCompleter(QCompleter(list(self.db.settings.get("owners") or []), inp))
        elif t == "date":
            inp = _date(f["value"], lambda val, key=key: self.set(key, val), ro)
        elif t == "textarea":
            inp = _Area(f["value"])
            grow_text(inp, 64)          # 글에 맞춰 자람 (마감 2)
            inp.setReadOnly(ro)
            inp.left.connect(lambda e=inp, key=key, v0=f["value"]: self.set(key, e.toPlainText()) if e.toPlainText() != v0 else None)
        elif t == "button":
            inp = QPushButton("＋ 수입검사기준 개정 · 검사 강화 조치 등록")
            inp.clicked.connect(self.esc_acts)
            if ro:
                inp.hide()          # 레이아웃에 넣기 전에 setVisible(True) 하면 따로 창으로 뜸
        else:
            txt = escape(f.get("calc") or "")
            if f.get("badge"):
                txt = badge(f["calc"].split(" S×I")[0], "bad" if f["badge"].endswith("t3") else "warn" if f["badge"].endswith("t2") else "inf") + \
                    escape(" S×I" + f["calc"].split(" S×I", 1)[1]) if " S×I" in (f.get("calc") or "") else txt
            if f.get("span"):
                txt = f"<span style='{f['span'].replace('var(--grn)', T['pri']).replace('var(--amb)', T['warn']).replace('var(--red)', RED)}'>{txt}</span>"
            inp = QLabel(txt, textFormat=Qt.RichText, wordWrap=True)
        if inp is not None:
            lay.addWidget(inp)
        if key and t not in ("cttable",):
            self.w.setdefault(key, inp)
        if f.get("for"):
            self.w.setdefault(f["for"], inp)
        if f.get("hint"):
            lay.addWidget(QLabel(f["hint"], objectName="muted", wordWrap=True))
        return w

    def _link(self, v: QVBoxLayout) -> None:
        """연결된 불량 · NCR (v6 czLinkHTML)."""
        c, ro = self.c, self.ro
        o = L.link_box(self.db, c)
        box = QFrame(objectName="lkbox")
        box.setStyleSheet(f"QFrame#lkbox{{border:1px solid {T['box']};border-radius:{T['r_group']}px}}")
        lv = QVBoxLayout(box)
        lv.addWidget(QLabel(f"<b>연결된 불량 · NCR</b> <span style='color:{T['sub']}'>비용·구상은 불량 기록에서, 대책서 회신·평가는 NCR에서 관리합니다</span>",
                            textFormat=Qt.RichText, wordWrap=True))
        r = QHBoxLayout()
        r.addWidget(QLabel("<b>NCR</b>", textFormat=Qt.RichText))
        self.l_ncr = self.l_ncr_sel = self.l_issue = self.l_def_sel = None
        n = o.get("ncr")
        if n:
            a = QLabel(f"<a href='#'>{escape(n['no'])}</a>", textFormat=Qt.RichText)
            a.linkActivated.connect(lambda _=None, nid=n["id"]: self.run(("editNcr", nid)))
            self.l_ncr = a
            r.addWidget(a)
            r.addWidget(QLabel(badge(n["st"], n["stCls"].split()[-1]), textFormat=Qt.RichText))
            r.addWidget(QLabel(n["info"], objectName="muted", wordWrap=True), 1)
            if n["far"]:
                r.addWidget(QLabel(badge(n["far"], n["farCls"].split()[-1]), textFormat=Qt.RichText))
            if n["farVerdict"]:
                r.addWidget(QLabel(n["farVerdict"], objectName="muted"))
            b = QPushButton("연결 해제")
            b.clicked.connect(self.unlink_ncr)
            if ro:
                b.hide()          # 레이아웃에 넣기 전에 setVisible(True) 하면 따로 창으로 뜸
            self.b_unlink_ncr = b
            r.addWidget(b)
        else:
            r.addWidget(QLabel("없음", objectName="muted"))
            if o["candN"] and not ro:
                cb = Combo()
                cb.addItem("— 기존 NCR 연결 —", "")
                for val, t in o["candN"]:
                    cb.addItem(t, val)
                self.l_ncr_sel = cb
                r.addWidget(cb, 1)
                b = QPushButton("연결")
                b.clicked.connect(lambda _=False, cb=cb: self.link_ncr(cb.currentData()))
                r.addWidget(b)
            if o["issue"] and not ro:
                b = QPushButton("연결 불량으로 NCR 발행", objectName="primary")
                b.clicked.connect(self.issue_ncr)
                self.l_issue = b
                r.addWidget(b)
            r.addStretch(1)
        lv.addLayout(r)
        if o["defs"]:
            t = QTableWidget(len(o["defs"]), 8)
            t.horizontalHeader().hide()
            t.verticalHeader().hide()
            t.setEditTriggers(QTableWidget.NoEditTriggers)
            t.setSelectionMode(QTableWidget.NoSelection)
            for i, x in enumerate(o["defs"]):
                for j, txt in enumerate(x["cells"]):
                    if j in (4, 5):
                        if j == 4:
                            parts = [(txt, x["sevCls"])]
                        else:                      # 단계 · (완료 뒤) 유효성 검증 배지
                            st, vv, _ = stage_badges(self.db, self.db.by_id("defects", x["id"]))
                            parts = [(st["label"], x["stCls"][0])] + ([(vv["label"], x["stCls"][1])] if vv else [])
                        t.setCellWidget(i, j, QLabel(" ".join(badge(p, k.split()[-1]) for p, k in parts), textFormat=Qt.RichText))
                    else:
                        it = QTableWidgetItem(txt)
                        if j in (3, 6):
                            it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                        t.setItem(i, j, it)
                w = QWidget()
                h = QHBoxLayout(w)
                h.setContentsMargins(2, 0, 2, 0)
                b1 = QPushButton("진행 보기")
                b1.clicked.connect(lambda _=False, did=x["id"]: self.run(("openLog", did)))
                h.addWidget(b1)
                b2 = QPushButton("해제")
                b2.clicked.connect(lambda _=False, did=x["id"]: self.unlink_def(did))
                if ro:
                    b2.hide()
                h.addWidget(b2)
                t.setCellWidget(i, 7, w)
            t.resizeColumnsToContents()
            t.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
            t.resizeRowsToContents()
            t.setFixedHeight(min(260, 8 + sum(t.rowHeight(i) for i in range(t.rowCount()))))
            self.l_defs = t
            lv.addWidget(t)
            sm = escape(o["sum"])
            if o["sumRed"]:
                k = sm.index(" · 구상 미회수")
                sm = sm[:k] + f" · <span style='color:{RED}'>{sm[k + 3:]}</span>"
            lv.addWidget(QLabel(f"<span style='color:{T['sub']}'>{sm}</span>", textFormat=Qt.RichText, wordWrap=True))
        else:
            self.l_defs = None
            lv.addWidget(QLabel(o["none"], objectName="muted"))
        if o["candD"] and not ro:
            r2 = QHBoxLayout()
            cb = Combo()
            for val, t_ in o["candD"]:
                cb.addItem(t_, val)
            self.l_def_sel = cb
            r2.addWidget(cb, 1)
            b = QPushButton("추가")
            b.clicked.connect(lambda _=False, cb=cb: self.link_def(cb.currentData()))
            r2.addWidget(b)
            lv.addLayout(r2)
        v.addWidget(box)

    def _verdict(self, v: QVBoxLayout) -> None:
        """귀책 판정 반영 (v6 czVerdictBox) — 판정이 끝났으면 접어 둠 (누르면 펼침)."""
        self.v_checks: dict[str, QCheckBox] = {}
        self.v_share = None
        self.v_box = None
        o = L.verdict_box(self.db, self.c)
        if not o:
            return
        box = QFrame(objectName="vbox")
        box.setStyleSheet(f"QFrame#vbox{{border:1px solid {T['warn']};border-radius:4px}}")
        bv = QVBoxLayout(box)
        head = QPushButton(("▾ " if o["open"] else "▸ ") + o["summary"], flat=True, checkable=True, checked=o["open"])
        head.setStyleSheet("text-align:left;font-weight:600")
        bv.addWidget(head)
        inner = QWidget()
        iv = QVBoxLayout(inner)
        iv.setContentsMargins(8, 0, 0, 0)
        for r in o["rows"]:
            row = QHBoxLayout()
            cb = QCheckBox(f"{r['label']}  ", checked=r["on"])
            cb.setEnabled(not self.ro)
            self.v_checks[r["id"]] = cb
            row.addWidget(cb)
            row.addWidget(QLabel(r["sup"], objectName="muted"))
            row.addWidget(QLabel(badge(r["badge"], "ok" if r["cls"].endswith("st-done") else "warn"), textFormat=Qt.RichText))
            row.addStretch(1)
            iv.addLayout(row)
        sm = QLabel(o["sum"], wordWrap=True)
        if not self.c.get("CauseOccur") or o["noCause"]:
            sm.setStyleSheet(f"color:{T['warn']}")
        iv.addWidget(sm)
        bt = QHBoxLayout()
        self.v_btns: dict[str, QPushButton] = {}
        for k in ("사내", "협력사", "공동"):
            b = QPushButton(f"{k} 귀책")
            b.setEnabled(not o["noCause"])
            b.clicked.connect(lambda _=False, k=k: self.verdict(k))
            bt.addWidget(b)
            self.v_btns[k] = b
            if k == "공동":
                bt.addWidget(QLabel("협력사 부담"))
                sh = QLineEdit(placeholderText="%")
                sh.setFixedWidth(70)
                sh.setValidator(QDoubleValidator(0, 100000, 4, sh))
                self.v_share = sh
                bt.addWidget(sh)
                bt.addWidget(QLabel("%"))
        b = QPushButton("원인 불명")
        b.clicked.connect(lambda: self.verdict("원인 불명"))
        bt.addWidget(b)
        self.v_btns["원인 불명"] = b
        bt.addStretch(1)
        if self.ro:
            for b in self.v_btns.values():
                b.hide()
        iv.addLayout(bt)
        if not o["open"]:
            inner.hide()
        head.toggled.connect(lambda on: (inner.setVisible(on), head.setText(("▾ " if on else "▸ ") + o["summary"])))
        bv.addWidget(inner)
        self.v_box, self.v_head, self.v_inner = box, head, inner
        v.addWidget(box)

    def _hist(self, v: QVBoxLayout) -> None:
        """이력 탭 (v6 czHistHTML) — RCA 에 남긴 기록 · 날짜로 추정한 줄. 고칠 수 없음."""
        bar = QHBoxLayout()
        bar.addWidget(QLabel(L.HIST_BAR, objectName="muted", wordWrap=True), 1)
        b = QPushButton("전체 이력 보기", toolTip="이슈 · 불량 · FAR · NCR 기록까지 한 줄로 봅니다 (전체 이력 창)")
        b.clicked.connect(self.open_prog)
        from .. import nav
        if not nav.available():
            b.hide()
        bar.addWidget(b)
        v.addLayout(bar)
        rows = L.hist_rows(self.db, self.c)
        t = QTableWidget(max(1, len(rows)), 4)
        t.setHorizontalHeaderLabels(["일자", "구분", "내용", "출처 · 기록자"])
        t.verticalHeader().hide()
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionMode(QTableWidget.NoSelection)
        if not rows:
            t.setSpan(0, 0, 1, 4)
            t.setItem(0, 0, QTableWidgetItem(L.HIST_EMPTY))
        for i, x in enumerate(rows):
            it = QTableWidgetItem(x["date"] + (f"\n{x['time']}" if x["time"] else ""))
            t.setItem(i, 0, it)
            cls = x["cls"].split()[-1]
            t.setCellWidget(i, 1, QLabel(badge(x["type"], HIST_BADGE.get(cls, "mut")), textFormat=Qt.RichText))
            t.setItem(i, 2, QTableWidgetItem(x["text"]))
            t.setItem(i, 3, QTableWidgetItem(x["src"]))
            if x["est"]:
                for j in (0, 2, 3):
                    t.item(i, j).setForeground(QColor(T["sub"]))
        t.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        t.resizeRowsToContents()
        t.setMinimumHeight(min(560, 40 + 30 * max(1, len(rows))))
        self.htable = t
        v.addWidget(t)

    def _acts(self, v: QVBoxLayout, b: dict) -> None:
        bar = QHBoxLayout()
        bar.addWidget(QLabel(b["intro"], objectName="muted", wordWrap=True), 1)
        add = QPushButton("+ 조치 추가", objectName="primary")
        add.clicked.connect(self.add_act)
        if self.ro:
            add.hide()          # 레이아웃에 넣기 전에 setVisible(True) 하면 따로 창으로 뜸
        self.b_add = add
        bar.addWidget(add)
        v.addLayout(bar)
        self.atable = act_table(self, b["rows"], False, self.ro, self.act_set, self.del_act, self.ghost, lambda cid: None)
        v.addWidget(self.atable)


ACT_F = ["Title", "Category", "Assignee", "ExternalOwner", "DueDate", "DoneDate", "ActionStatus"]
ACT_COLS = ["조치 내용", "구분", "담당자", "외부 담당", "기한", "완료일", "상태", ""]


def act_table(parent, rows: list[dict], show_case: bool, ro: bool, on_set, on_del, on_ghost, on_case) -> QTableWidget:
    """조치 표 (v6 czActRow · czGhostRows) — RCA 창과 RCA 화면의 조치 목록이 같이 씀. 칸을 고치면 바로 저장."""
    cols = (["RCA"] if show_case else []) + ACT_COLS
    t = QTableWidget(len(rows), len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().hide()
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSelectionMode(QTableWidget.NoSelection)
    o = 1 if show_case else 0
    for i, r in enumerate(rows):
        if "empty" in r:
            lab = QLabel(r["empty"], objectName="muted", alignment=Qt.AlignCenter)
            t.setCellWidget(i, 0, lab)
            t.setSpan(i, 0, 1, len(cols))
            continue
        if "ghost" in r:
            e = QLineEdit(placeholderText=r["ph"])
            e.setReadOnly(ro)
            due = DateField(r["due"])
            due.setEnabled(not ro)
            e.editingFinished.connect(lambda e=e, cat=r["ghost"], due=due: on_ghost(cat, e.text(), due.iso()) if e.text().strip() else None)
            e.setProperty("fkey", f"ghost:{r['ghost']}")
            due.setProperty("fkey", f"ghostdue:{r['ghost']}")
            t.setCellWidget(i, o, e)
            t.setCellWidget(i, o + 1, QLabel(badge(r["ghost"], "inf"), textFormat=Qt.RichText))
            t.setCellWidget(i, o + 2, QLabel(r["me"], objectName="muted"))
            t.setCellWidget(i, o + 4, due)
            t.setCellWidget(i, o + 6, QLabel(r["note"], objectName="muted"))
            continue
        aid = r["id"]
        if show_case:
            a = QLabel(f"<a href='#' style='color:{T['pri']};font-family:monospace'>{escape(r['case'])}</a>", textFormat=Qt.RichText)
            a.linkActivated.connect(lambda _=None, cid=r["case_id"]: on_case(cid))
            t.setCellWidget(i, 0, a)
        t.setCellWidget(i, o, _line(r["Title"], lambda val, aid=aid: on_set(aid, "Title", val), ro))
        t.setCellWidget(i, o + 1, _combo(r["catOpts"], r["Category"], lambda val, aid=aid: on_set(aid, "Category", val), ro))
        asg = _line(r["Assignee"], lambda val, aid=aid: on_set(aid, "Assignee", val), ro)
        t.setCellWidget(i, o + 2, asg)
        t.setCellWidget(i, o + 3, _line(r["ExternalOwner"], lambda val, aid=aid: on_set(aid, "ExternalOwner", val), ro))
        due = _date(r["DueDate"], lambda val, aid=aid: on_set(aid, "DueDate", val), ro)
        if r["late"]:
            due.setStyleSheet(f"color:{RED};border:1px solid {RED}")
        t.setCellWidget(i, o + 4, due)
        t.setCellWidget(i, o + 5, _date(r["DoneDate"], lambda val, aid=aid: on_set(aid, "DoneDate", val), ro))
        t.setCellWidget(i, o + 6, _combo(r["stOpts"], r["ActionStatus"], lambda val, aid=aid: on_set(aid, "ActionStatus", val), ro))
        x = QPushButton("✕", toolTip="삭제")
        if ro:
            x.hide()          # 레이아웃에 넣기 전에 setVisible(True) 하면 따로 창으로 뜸
        x.clicked.connect(lambda _=False, aid=aid: on_del(aid))
        t.setCellWidget(i, o + 7, x)
        for j, f in enumerate(ACT_F):                 # 다시 그린 뒤 같은 칸에 포커스 (focus_restore)
            t.cellWidget(i, o + j).setProperty("fkey", f"act:{aid}:{f}")
    t.horizontalHeader().setSectionResizeMode(o, QHeaderView.Stretch)
    t.resizeRowsToContents()
    t.setMinimumHeight(min(520, 40 + 34 * max(1, len(rows))))
    return t


def open_case_window(parent, db: Db, writer, cid: str, tab: str = "", notify=None, readonly_reason: str = "") -> CaseDialog | None:
    """RCA 건 창을 엶 (v6 czOpenCase). 없는 RCA 면 안내만."""
    if not db.by_id("cases", cid):
        QMessageBox.information(parent, "RCA", "이 RCA를 찾을 수 없습니다")
        return None
    dlg = CaseDialog(db, writer, cid, parent=parent, notify=notify, readonly_reason=readonly_reason, tab=tab or "basic")
    dlg.exec()
    return dlg
