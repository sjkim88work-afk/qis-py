"""RCA — v6.1 czRender · czViewCases · czViewActions (qis-desktop 6fe15b7 27c-rca-views.js).

위: 'RCA 목록 N' · '조치 N' 단추 (v6 seg), '+ 새 RCA'.
RCA 목록: 내가 볼 것 · 독촉 · 검색 · 상태 · 단계 · TIER · 공 · 지연으로 거름 (기본: 미종결). 줄의 '2일 뒤 다시 보기' 는 재확인일을 오늘 + 2일로 저장.
조치: 모든 RCA 의 조치를 기한 순으로 — 미완료 · 기한 초과 · 내 조치 · 전체. 이 단계 (6단계-가1) 에서는 보기만 한다 (고치기는 RCA 건 창과 함께).
SharePoint 이전용 CSV (Cases · Actions · Parts · Suppliers) 는 v6 과 같은 글을 파일로 저장.
목록 · 칸 · CSV 의 글은 qis/domain/rca_list.py 가 만든다 (v6.1 과 같은 결과 — tests/test_rca_list_golden.py).
줄을 누르면 RCA 건 창 (v6 czOpenCase) — 6단계-가2 까지는 안내만.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import replace
from html import escape
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import rca_list as RL
from ...domain.defect_form import now_iso
from ..acts import ActRunner
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..theme import MONO, T
from ..widgets import page, panel, toolbar
from .defect_form import save_changes

RED = "#B42318"
LATE_BG = QColor("#FEF3F2")
TIER_STY = {"t3": f"color:{RED};font-weight:600", "t2": f"color:{T['warn']};font-weight:600", "t1": f"color:{T['ink']}", "t0": f"color:{T['sub']}"}
ST_STY = {"st-ing": f"color:{T['pri']};font-weight:600", "st-hold": f"color:{T['warn']}", "st-done": f"color:{T['sub']}",
          "st-cancel": f"color:{T['sub']};text-decoration:line-through"}
DATE_STY = {"late": f"color:{RED};font-weight:600", "today": f"color:{T['warn']};font-weight:600", "": "", "muted": f"color:{T['sub']}"}
START = ("<b style='font-size:15px'>RCA · 사내 8D</b><br>사내 문제의 원인분석(RCA)과 공정 개선 · 내부 8D를 관리합니다. "
         "공 · 다음 행동 · 재확인일과 IATF 단계 게이트로 끝까지 추적합니다.<br><b>불량 관리</b>의 진행 보기에서 ‘RCA 요청’을 누르면 불량 정보·심각도가 그대로 채워집니다.")
ACT_RO = "지금은 보기만 합니다 — 조치를 고치거나 지우는 것은 RCA 건 창과 함께 들어옵니다 (다음 단계). 그 전에는 v6.1 에서 고치세요."
CSV_LAB = {"cases": "Cases", "actions": "Actions", "parts": "Parts", "suppliers": "Suppliers"}


def _ask_csv(parent, default: Path) -> str:
    return QFileDialog.getSaveFileName(parent, "CSV 로 저장", str(default), "CSV (*.csv)")[0]


ask_csv: Callable[[object, Path], str] = _ask_csv          # 시험에서 바꿔 끼움


def write_csv(path: str, text: str) -> None:
    """글 (BOM · CRLF 포함) 을 그대로 — 같은 폴더의 임시 파일에 다 쓴 뒤 바꿔 넣음 (쓰다 실패해도 있던 파일은 그대로)."""
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".qis-csv-", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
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

        top = QHBoxLayout()
        self.seg: dict[str, QPushButton] = {}
        for k in ("cases", "actions"):
            b = QPushButton(checkable=True)
            b.clicked.connect(lambda _=False, k=k: self.show_view(k))
            top.addWidget(b)
            self.seg[k] = b
        self.status_msg = QLabel(objectName="muted", wordWrap=True)
        top.addWidget(self.status_msg, 1)
        self.new_btn = QPushButton("+ 새 RCA", objectName="primary")
        self.new_btn.clicked.connect(lambda: self._not_yet("새 RCA"))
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
        v.addWidget(QLabel("<b style='font-size:20px'>RCA · 사내 8D</b>"))
        v.addWidget(QLabel(RL.SUB, objectName="muted", wordWrap=True))
        tb, th = toolbar()
        self.todo: dict[str, QPushButton] = {}
        for k in ("mine", "chase"):
            b = QPushButton(checkable=True, toolTip="재확인일이 된 RCA 만 보기")
            b.clicked.connect(lambda _=False, k=k: self._set(todo="" if self.f.todo == k else k))
            th.addWidget(b)
            self.todo[k] = b
        self.q = QLineEdit(placeholderText="번호 · 제목 · 부품 · 협력사 검색")
        self.q.setFixedWidth(260)
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(lambda: self._set(q=self.q.text()))
        self.q.textChanged.connect(lambda _: self._deb.start())
        th.addWidget(self.q)
        self.sel: dict[str, QComboBox] = {}
        for k, items in (("status", [("", "상태 전체")] + [(x, x) for x in RL.STATUS]), ("stage", [("", "단계 전체")] + [(x, x) for x in RL.CZ_STAGES]),
                         ("tier", [("", "TIER 전체")] + [(x, x) for x in RL.TIERS]), ("ball", [("", "공 전체")] + [(x, x) for x in RL.BALL]),
                         ("late", [("", "지연 전체"), ("1", "지연만")])):
            cb = QComboBox()
            for val, lab in items:
                cb.addItem(lab, val)
            cb.currentIndexChanged.connect(lambda _=0, k=k, cb=cb: self._set(**{k: cb.currentData()}))
            th.addWidget(cb)
            self.sel[k] = cb
        th.addStretch(1)
        th.addWidget(QLabel("SharePoint 이전용 CSV", objectName="muted"))
        self.csv_btns: dict[str, QPushButton] = {}
        for k in RL.CSV_LISTS:
            b = QPushButton(CSV_LAB[k])
            b.clicked.connect(lambda _=False, k=k: self.save_csv(k))
            th.addWidget(b)
            self.csv_btns[k] = b
        v.addWidget(tb)
        pbox, pv = panel()
        self.table = _table(RL.HEAD)
        self.table.cellClicked.connect(self._case_clicked)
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
        """2일 뒤 다시 보기 (v6 data-act='bump') — 재확인일 = 오늘 + 2일. 목표 종결일은 그대로."""
        if self.ro or not self.db.by_id("cases", cid):
            return False
        new, msg = RL.bump(self.db, cid, now_iso())
        ok, err, side = save_changes(self.db, self.writer, [("cases", cid, new)], main=("cases", cid))
        if not ok:
            QMessageBox.warning(self, "저장하지 못했습니다", err)
            return False
        self.note(msg + ("" if not side else "\n" + "\n".join(side)))
        self.refresh()
        return True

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
        t.resizeRowsToContents()

    # ---- 조치 ----
    def _build_acts(self) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(QLabel("<b style='font-size:20px'>조치</b>"))
        v.addWidget(QLabel(RL.ACT_SUB, objectName="muted", wordWrap=True))
        self.act_ro = QLabel(ACT_RO, objectName="muted", wordWrap=True)
        v.addWidget(self.act_ro)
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
        pbox, pv = panel()
        self.atable = _table(RL.ACT_HEAD[:-1])          # 지우기 (✕) 는 고치기와 함께 (다음 단계)
        self.atable.cellClicked.connect(self._act_clicked)
        pv.addWidget(self.atable, 1)
        v.addWidget(pbox, 1)
        return box

    def act_filter(self, k: str) -> None:
        self.act_f = k
        self.refresh()

    def _act_clicked(self, r: int, c: int) -> None:
        if c == 0 and r < len(self.acts):
            self.run(("czOpenCase", self.acts[r]["case_id"], "actions"))

    def _draw_acts(self) -> None:
        db = self.db
        for k, b in self.act_tabs.items():
            b.setChecked(k == self.act_f)
        self.act_note.setText(RL.act_note(db, self.act_f))
        rows = self.acts = RL.act_rows(db, self.act_f)
        t = self.atable
        t.clearSpans()
        t.setRowCount(0)
        if not rows:
            _empty(t, RL.ACT_EMPTY)
            return
        t.setRowCount(len(rows))
        for i, a in enumerate(rows):
            _cell(t, i, 0, a["case"], f"<a href='#' style='color:{T['pri']};font-family:{MONO}'>{escape(a['case'])}</a>", tip="누르면 RCA 가 열림")
            _cell(t, i, 1, a["Title"])
            _cell(t, i, 2, RL.opt_shown(RL.ACT_CAT, a["Category"]))
            _cell(t, i, 3, a["Assignee"])
            _cell(t, i, 4, a["ExternalOwner"])
            _cell(t, i, 5, a["DueDate"], _span(a["DueDate"], f"color:{RED};font-weight:600") if a["late"] else None)
            _cell(t, i, 6, a["DoneDate"])
            _cell(t, i, 7, RL.opt_shown(RL.ACT_STATUS, a["ActionStatus"]))
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)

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
