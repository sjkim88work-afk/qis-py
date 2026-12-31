"""RCA — v6.1 czRender · czViewCases · czViewActions (qis-desktop 6fe15b7 27c-rca-views.js).

위: 'RCA 목록 N' · '조치 N' 단추 (v6 seg), '+ 새 RCA'.
RCA 목록: 내가 볼 것 · 독촉 · 검색 · 상태 · 단계 · TIER · 공 · 지연으로 거름 (기본: 미종결). 줄의 '2일 뒤 다시 보기' 는 재확인일을 오늘 + 2일로 저장.
조치: 모든 RCA 의 조치를 기한 순으로 — 미완료 · 기한 초과 · 내 조치 · 전체. RCA 건 창의 조치 탭과 같은 표로 바로 고치고 지운다 (6단계-가2a).
SharePoint 이전용 CSV (Cases · Actions · Parts · Suppliers) 는 v6 과 같은 글을 파일로 저장.
목록 · 칸 · CSV 의 글은 qis/domain/rca_list.py 가 만든다 (v6.1 과 같은 결과 — tests/test_rca_list_golden.py).
줄을 두 번 누르면 RCA 건 창 (v6 czOpenCase, qis/ui/pages/rca_case.py).
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import replace
from html import escape
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ...domain import again
from ...domain import Db
from ...domain import rca_case as C
from ...domain import rca_list as RL
from ...domain.terms import BALL, ball_text
from ..acts import ActRunner
from ..rowfit import fit_rows
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..theme import MONO, T
from ..flow import FlowRow
from ..help import TermHint
from ..widgets import add_title, Combo, page, panel, toolbar, NoteLabel
from .defect_form import save_changes
from ..gone import gone

RED = T["red"]
LATE_BG = QColor(T["red_bg2"])
TIER_STY = {"t3": f"color:{RED};font-weight:600", "t2": f"color:{T['warn']};font-weight:600", "t1": f"color:{T['ink']}", "t0": f"color:{T['sub']}"}
ST_STY = {"st-ing": f"color:{T['pri']};font-weight:600", "st-hold": f"color:{T['warn']}", "st-done": f"color:{T['sub']}",
          "st-cancel": f"color:{T['sub']};text-decoration:line-through"}
DATE_STY = {"late": f"color:{RED};font-weight:600", "today": f"color:{T['warn']};font-weight:600", "": "", "muted": f"color:{T['sub']}"}
START = ("<b style='font-size:15px'>RCA · 사내 8D</b><br>사내 문제의 원인분석(RCA)과 공정 개선 · 내부 8D를 관리합니다. "
         "지금 처리할 쪽 · 다음 행동 · 재확인일과 IATF 단계 게이트로 끝까지 추적합니다.<br><b>불량 관리</b>의 진행 보기에서 ‘RCA 요청’을 누르면 불량 정보·심각도가 그대로 채워집니다.")
CSV_LAB = {"cases": "Cases", "actions": "Actions", "parts": "Parts", "suppliers": "Suppliers"}


def _ask_csv(parent, default: Path) -> str:
    return QFileDialog.getSaveFileName(parent, "CSV 로 저장", str(default), "CSV (*.csv)")[0]


ask_csv: Callable[[object, Path], str] = _ask_csv          # 시험에서 바꿔 끼움


def _mode_for(path: str) -> int:
    """바꿔 넣을 파일의 권한 — 있던 파일이면 그 권한, 없으면 새로 만든 파일과 같게 (0666 에서 umask 를 뺌)."""
    try:
        return os.stat(path).st_mode & 0o7777
    except FileNotFoundError:
        um = os.umask(0)
        os.umask(um)
        return 0o666 & ~um


def write_csv(path: str, text: str) -> None:
    """글 (BOM · CRLF 포함) 을 그대로 — 같은 폴더의 임시 파일에 다 쓴 뒤 바꿔 넣음 (쓰다 실패해도 있던 파일은 그대로)."""
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".qis-csv-", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.chmod(tmp, _mode_for(path))      # mkstemp 는 600 — 있던 파일의 권한, 새 파일이면 보통 파일처럼 (umask)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _span(t: str, sty: str) -> str:
    return f"<span style=\"{sty};white-space:nowrap\">{escape(t)}</span>"


def _date_html(d: dict) -> str:
    return _span(d["t"], DATE_STY.get(d["cls"], "")) if d["t"] else ""


def _table(cols: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().hide()
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSelectionMode(QTableWidget.NoSelection)
    t.setWordWrap(True)
    t.setItemDelegate(HtmlDelegate(t))
    return t


def _empty(t: QTableWidget, text: str) -> None:
    t.setRowCount(1)
    it = QTableWidgetItem(text)
    it.setTextAlignment(Qt.AlignCenter)
    it.setFlags(Qt.ItemIsEnabled)
    t.setItem(0, 0, it)
    t.setSpan(0, 0, 1, t.columnCount())


def _cell(t: QTableWidget, i: int, c: int, text: str = "", html: str | None = None, tip: str = "") -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    if html is not None:
        it.setData(HTML_ROLE, html)
    if tip:
        it.setToolTip(tip)
    t.setItem(i, c, it)
    return it


class RcaPage(ActRunner, QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav: Callable[[str, dict | None], object] | None = None):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.ro = writer is None
        self.nav = nav or (lambda key, filt=None: None)
        self.view = "cases"             # v6 czUi.view
        self.f = RL.RcaFilter()         # v6 czUi.filt
        self.act_f = "open"             # v6 czUi.actFilt
        self.rows: list[dict] = []
        self.acts: list[dict] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)

        top = FlowRow()                 # 좁으면 줄바꿈 (v6 .row flex-wrap)
        self.seg: dict[str, QPushButton] = {}
        for k in ("cases", "actions"):
            b = QPushButton(checkable=True)
            b.clicked.connect(lambda _=False, k=k: self.show_view(k))
            top.addWidget(b)
            self.seg[k] = b
        self.status_msg = NoteLabel(spacer=True)
        top.addWidget(self.status_msg, 1)
        self.new_btn = QPushButton("+ RCA 등록", objectName="primary")
        self.new_btn.clicked.connect(self.new_case)
        self.new_btn.setVisible(not self.ro)
        top.addWidget(self.new_btn)
        v.addLayout(top)

        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_cases())
        self.stack.addWidget(self._build_acts())
        self.refresh()

    # ---- RCA 목록 ----
    def _build_cases(self) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        add_title(v, "RCA · 사내 8D")                  # 새 스타일에서는 위 제목 · 보기 단추와 겹쳐 넣지 않음
        v.addWidget(QLabel(RL.SUB, objectName="muted", wordWrap=True))
        tb, th = toolbar()
        self.todo: dict[str, QPushButton] = {}
        for k in ("mine", "chase"):
            b = QPushButton(checkable=True, toolTip="재확인일이 된 RCA 만 보기")
            b.clicked.connect(lambda _=False, k=k: self._set(todo="" if self.f.todo == k else k))
            th.addWidget(b)
            self.todo[k] = b
        self.q = QLineEdit(placeholderText="번호 · 제목 · 부품 · 협력사 검색")
        self.q.setMinimumWidth(220)          # 고정 260 → 최소 220 + 늘어남 (좁은 창에서 줄바꿈)
        self.q.setMaximumWidth(420)
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(lambda: self._set(q=self.q.text()))
        self.q.textChanged.connect(lambda _: self._deb.start())
        th.addWidget(self.q)
        self.sel: dict[str, QComboBox] = {}
        for k, items in (("status", [("", "상태 전체")] + [(x, x) for x in RL.STATUS]), ("stage", [("", "단계 전체")] + [(x, x) for x in RL.CZ_STAGES]),
                         ("tier", [("", "TIER 전체")] + [(x, x) for x in RL.TIERS]), ("ball", [("", "처리할 쪽 전체")] + [(x, x) for x in RL.BALL]),
                         ("late", [("", "지연 전체"), ("1", "지연만")])):
            cb = Combo()
            for val, lab in items:
                cb.addItem(lab, val)
            cb.currentIndexChanged.connect(lambda _=0, k=k, cb=cb: self._set(**{k: cb.currentData()}))
            th.addWidget(cb)
            self.sel[k] = cb
            if k in ("tier", "ball"):
                th.addWidget(TermHint("TIER" if k == "tier" else BALL))
        th.addStretch(1)
        # SharePoint 이전용 CSV 넷은 단추 하나의 차림표로 — 거르기 단추처럼 보이고 늘 한 줄을 차지했음 (2026-12-31 사용성 점검)
        self.csv_menu_btn = QPushButton("CSV 내보내기", toolTip="SharePoint 이전용 CSV")
        menu = QMenu(self.csv_menu_btn)
        self.csv_btns: dict[str, QAction] = {}
        for k in RL.CSV_LISTS:
            a = menu.addAction(CSV_LAB[k])
            a.triggered.connect(lambda _=False, k=k: self.save_csv(k))
            self.csv_btns[k] = a
        self.csv_menu_btn.setMenu(menu)
        th.addWidget(self.csv_menu_btn)
        v.addWidget(tb)
        pbox, pv = panel()
        self.table = _table([ball_text(x) for x in RL.HEAD])
        self.table.cellDoubleClicked.connect(self._case_clicked)     # 줄은 두 번 눌러 엶 (모든 목록이 같음)
        pv.addWidget(self.table, 1)
        v.addWidget(pbox, 1)
        self.start = QLabel(START, wordWrap=True, textFormat=Qt.RichText)
        self.start.setContentsMargins(16, 12, 16, 12)
        v.addWidget(self.start)
        return box

    def _set(self, **kw) -> None:
        self.f = replace(self.f, **kw)
        self.refresh()

    def apply_filter(self, filt: dict) -> None:
        """다른 화면에서 (v6 czGo · czUi.filt) — view: 'cases' · 'actions', 나머지는 목록 거르기."""
        filt = dict(filt)
        self.view = filt.pop("view", self.view)
        if "act" in filt:
            self.act_f = filt.pop("act")
        if filt:
            self.f = replace(RL.RcaFilter(), **filt)
        self.refresh()

    def show_view(self, k: str) -> None:
        """v6 czGo(v)."""
        self.view = k
        self.refresh()

    def _case_clicked(self, r: int, _c: int) -> None:
        if r < len(self.rows):
            self.run(("czOpenCase", self.rows[r]["id"]))

    def bump(self, cid: str) -> bool:
        """2일 뒤 다시 보기 (v6 data-act='bump') — 재확인일 = 오늘 + 2일. 목표 종결일은 그대로.
        다른 저장과 같이 v6 save() 의 등급 고정 · RCA 맞춤까지 한 묶음으로 저장 (qis/domain/rca_case.bump)."""
        if self.ro or not self.db.by_id("cases", cid):
            return False
        return self._apply(again.build(self.db, self, ("bump", cid), lambda: C.bump(self.db, cid)), ("cases", cid))

    def _draw_cases(self) -> None:
        db, f = self.db, self.f
        k = RL.cz_counts(db)
        for key, lab, n in (("mine", "내가 볼 것", k["mine"]), ("chase", "독촉", k["chase"])):
            self.todo[key].setText(f"{lab} {n}")
            self.todo[key].setChecked(f.todo == key)
        if self.q.text() != f.q:
            self.q.blockSignals(True)
            self.q.setText(f.q)
            self.q.blockSignals(False)
        for key, cb in self.sel.items():
            cb.blockSignals(True)
            cb.setCurrentIndex(max(0, cb.findData(getattr(f, key))))
            cb.blockSignals(False)
        self.start.setVisible(not db.c["cases"])
        rows = self.rows = RL.case_rows(db, f)
        t = self.table
        t.clearSpans()
        t.setRowCount(0)
        if not rows:
            _empty(t, RL.EMPTY)
            return
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            _cell(t, i, 0, r["no"], f"<span style='font-family:{MONO}'>{escape(r['no'])}</span>")
            _cell(t, i, 1, r["title"])
            p = r["part"]
            _cell(t, i, 2, f"{p[0]} {p[1]}".strip() if p else "-",
                  f"{escape(p[0])} {muted(p[1])}" if p else muted("-"))
            _cell(t, i, 3, r["sup"] or "-", escape(r["sup"]) if r["sup"] else muted("-"))
            link = (badge(r["ncr"], "inf") + " " if r["ncr"] else "") + (badge(f"불량 {r['nd']}", "mut") if r["nd"] else "")
            _cell(t, i, 4, " ".join(x for x in (r["ncr"], f"불량 {r['nd']}" if r["nd"] else "") if x), link)
            _cell(t, i, 5, r["tier"], _span(r["tier"], TIER_STY.get(r["tier_cls"], "")))
            _cell(t, i, 6, r["stage"])
            _cell(t, i, 7, r["status"], _span(r["status"], ST_STY.get(r["st_cls"], "")))
            _cell(t, i, 8, r["ball"], _span(r["ball"], f"color:{RED};font-weight:600" if r["ball_me"] else ""))
            _cell(t, i, 9, r["next"])
            _cell(t, i, 10, r["recheck"]["t"], _date_html(r["recheck"]))
            if r["bump"] and not self.ro:
                cw = QWidget()
                h = QHBoxLayout(cw)
                h.setContentsMargins(6, 0, 4, 0)
                h.addWidget(QLabel(_date_html(r["recheck"]), textFormat=Qt.RichText))
                b = QPushButton("2일 뒤 다시 보기", toolTip=RL.BUMP_TIP)
                b.clicked.connect(lambda _=False, cid=r["id"]: self.bump(cid))
                h.addWidget(b)
                t.setCellWidget(i, 10, cw)
                t.item(i, 10).setData(HTML_ROLE, "")
            lt = r["late"]
            _cell(t, i, 11, r["target"]["t"] + (f" {lt['t']}" if lt else ""),
                  _date_html(r["target"]) + (f"<br>{badge(lt['t'], lt['cls'])}" if lt else ""), tip=lt.get("title", "") if lt else "")
            it = _cell(t, i, 12, r["days"])
            it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if r["is_late"]:                 # v6 tr.late — 지연 줄은 옅은 빨강 바탕
                for c in range(t.columnCount()):
                    t.item(i, c).setBackground(LATE_BG)
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        fit_rows(t)

    # ---- 조치 ----
    def _build_acts(self) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        add_title(v, "조치")
        v.addWidget(QLabel(RL.ACT_SUB, objectName="muted", wordWrap=True))
        tb, th = toolbar()
        self.act_tabs: dict[str, QPushButton] = {}
        for k, lab in RL.ACT_FILTS:
            b = QPushButton(lab, checkable=True)
            b.clicked.connect(lambda _=False, k=k: self.act_filter(k))
            th.addWidget(b)
            self.act_tabs[k] = b
        self.act_note = QLabel(objectName="muted")
        th.addWidget(self.act_note)
        th.addStretch(1)
        self.act_csv = QPushButton("CSV")
        self.act_csv.clicked.connect(lambda: self.save_csv("actions"))
        th.addWidget(self.act_csv)
        v.addWidget(tb)
        pbox, self.apv = panel()
        self.atable = QWidget()
        self.apv.addWidget(self.atable, 1)
        v.addWidget(pbox, 1)
        return box

    def act_filter(self, k: str) -> None:
        self.act_f = k
        self.refresh()

    def _draw_acts(self) -> None:
        """조치 표 — RCA 창의 조치 탭과 같은 칸 (v6 czActRow). 칸을 고치면 바로 저장, RCA 번호를 누르면 그 RCA 의 조치 탭."""
        from .rca_case import act_table, focus_restore, focus_state, retire
        if hasattr(self, "later"):
            self.later.pending = False
        db = self.db
        for k, b in self.act_tabs.items():
            b.setChecked(k == self.act_f)
        self.act_note.setText(RL.act_note(db, self.act_f))
        L = self.acts = RL.act_rows(db, self.act_f)
        rows = [{**C.act_row(db, db.by_id("actions", r["id"])), "case": r["case"], "case_id": r["case_id"]} for r in L] or [{"empty": RL.ACT_EMPTY}]
        t = act_table(self, rows, True, self.ro, self.act_set, self.del_act, lambda *a: None,
                      lambda cid: self.run(("czOpenCase", cid, "actions")))
        st = focus_state(self.atable)
        self._drawing = True
        try:
            self.apv.replaceWidget(self.atable, t)
            t.show()
            old, self.atable = self.atable, t
            retire(old, [])                      # 옛 표는 신호를 끊고 (지금 신호를 보내고 있는 칸일 수 있으므로) 나중에 지움
            if st:
                focus_restore([t], st)           # 다시 그린 뒤 같은 칸에 포커스 · 쓰던 글 (v6 czSoft)
            old.hide()
            gone(old)
        finally:
            self._drawing = False

    def act_set(self, aid: str, f: str, v) -> bool:
        if getattr(self, "_drawing", False):        # 옛 표가 사라지며 포커스를 잃은 것 — 저장하지 않음 (쓰던 글은 새 표로 옮김)
            return False
        return self._apply(again.build(self.db, self, ("act_set", aid, f), lambda: C.act_set(self.db, aid, f, v)), ("actions", aid), soft=True)

    def del_act(self, aid: str) -> bool:
        from .issue_form import _confirm
        a = self.db.by_id("actions", aid)
        if not a or self.ro:
            return False
        if a.get("Title") and not _confirm(self, "이 조치를 삭제할까요?", a.get("Title") or "", "삭제"):
            return False
        return self._apply(again.build(self.db, self, ("del_act", aid), lambda: C.del_act(self.db, aid)), ("actions", aid))

    def _apply(self, d, main, soft: bool = False) -> bool:
        """하는 일의 결과를 저장 (다른 화면과 같은 save_changes) 하고 다시 그림.
        soft: 칸을 벗어나며 저장한 경우 — 다시 그리기를 미룸 (RCA 창과 같이, 지금 누른 칸이 사라지지 않게)."""
        if self.ro or not d.changes:
            return False
        if soft and not hasattr(self, "later"):
            from .rca_case import Later
            self.later = Later(self.refresh, self)
        redraw = self.later.request if soft else self.refresh
        if self.db.revs is not None and main[0] == "actions":       # 남이 고친 RCA 면 거부 — 이력이 말없이 빠지지 않게
            cid = (self.db.by_id(*main) or {}).get("CaseId")
            main = [main, *([("cases", cid)] if self.db.by_id("cases", cid) else [])]
        ok, err, side = save_changes(self.db, self.writer, d.changes, main=main)
        if not ok:
            QMessageBox.warning(self, "저장하지 못했습니다", err)
            redraw()
            return False
        self.note(d.toast + ("" if not side else ("\n" if d.toast else "") + "\n".join(side)))
        redraw()
        return True

    # ---- CSV ----
    def save_csv(self, which: str) -> str:
        """SharePoint 이전용 CSV (v6 czCSV) — 저장할 곳을 묻고 v6 과 같은 글 (BOM · CRLF) 로. 돌려줌: 저장한 경로 ('' = 취소 · 실패)."""
        from . import ncr_print as NP
        fn, text = RL.csv_text(self.db, which)
        path = ask_csv(self, NP.default_path(fn))
        if not path:
            return ""
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            write_csv(path, text)
        except OSError as e:
            QMessageBox.critical(self, "CSV 를 저장하지 못했습니다", f"{path}\n\n{e}")
            return ""
        NP._last_dir.append(str(Path(path).parent))
        self.note(f"CSV 로 저장했습니다: {path}")
        return path

    # ---- 그리기 ----
    def refresh(self) -> None:
        for k, lab, n in RL.seg(self.db):
            self.seg[k].setText(f"{lab} {n}" if n else lab)
            self.seg[k].setChecked(k == self.view)
        self.stack.setCurrentIndex(0 if self.view == "cases" else 1)
        if self.view == "cases":
            self._draw_cases()
        else:
            self._draw_acts()

    def note(self, t: str) -> None:
        self.status_msg.setText(t)

    def new_case(self) -> str | None:
        """'+ 새 RCA' (v6 czNewCaseModal) — 등록하면 그 RCA 창을 엶."""
        from .rca_new import new_case
        cid = new_case(self, self.db, self.writer, notify=self.note)
        if cid:
            self.refresh()
        return cid
