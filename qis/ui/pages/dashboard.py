"""대시보드 (첫 화면) — v6.1 renderDash 의 윗줄 (영역 카드 셋 + 이번 달 발생) 과 '할 일' 표.

숫자 · 줄 · 글은 qis/domain/dash.py 가 만든다 (v6.1 과 같은 결과 — tests/test_dash_golden.py). 이 화면은 그리고, 누르면 하는 일
(Act = v6 onclick 의 함수 이름 · 인자) 을 이 프로그램의 창 · 화면으로 잇는다 (run). 아직 없는 화면 (RCA · 정기검사 · 진행 현황 · COPQ 등) 은
안내만 한다. 그림표 · 월간 검토 · 주간 / 월간 보고는 5단계-나.
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (QDateEdit, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import dash as D
from ..rich import HTML_ROLE, HtmlDelegate, badge
from ..theme import T
from ..widgets import page, panel
from .issues import KPI_COL, Kpi

NOT_YET = {"case": "RCA", "insp": "정기검사", "prog": "진행 현황", "copq": "COPQ", "sup": "협력사 품질", "kpi": "KPI", "master": "기준정보",
           "data": "설정 · 백업"}


class Tile(Kpi):
    """윗줄 한 칸 — 0 이면 약하게 (v6 .kpi.z)."""

    def set(self, k: dict) -> None:
        self.l.setText(k["l"])
        col = T["sub"] if k["cls"] == "z" else KPI_COL.get(k["cls"], T["ink"])
        self.v.setText(f"<b style='font-size:20px;color:{col}'>{escape(k['v'])}</b>")
        self.s.setText(k["s"])
        self.setToolTip("누르면 해당 목록으로")


def _link(t: str, i: int) -> str:
    return f"<a href='{i}' style='color:{T['ink']};text-decoration:underline'>{escape(t)}</a>"


class DashboardPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav: Callable[[str, dict | None], object] | None = None):
        """nav(화면, 거르기) — 주 창의 메뉴 이동 (거르기를 건 채로)."""
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.ro = writer is None
        self.nav = nav or (lambda key, filt=None: None)
        self.show_all = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = QHBoxLayout()
        top.addWidget(QLabel("대시보드", objectName="title"))
        top.addSpacing(8)
        self.sub = QLabel(objectName="muted")
        top.addWidget(self.sub)
        top.addStretch(1)
        top.addWidget(QLabel("<b>기준월</b>"))
        self.month = QDateEdit(calendarPopup=True)
        self.month.setDisplayFormat("yyyy-MM")
        self.month.setDate(QDate.fromString(db.today, "yyyy-MM-dd"))
        self.month.dateChanged.connect(lambda _: self.refresh())
        top.addWidget(self.month)
        top.addStretch(1)
        self.status_msg = QLabel(objectName="muted", wordWrap=True)
        top.addWidget(self.status_msg, 2)
        self.add_btn = QPushButton("+ 불량 등록")
        self.add_btn.clicked.connect(lambda: self.run(("editDefect",)))
        self.add_btn.setVisible(not self.ro)
        top.addWidget(self.add_btn)
        v.addLayout(top)
        self.grid = QGridLayout()
        self.grid.setSpacing(10)
        v.addLayout(self.grid)
        box, pv = panel()
        head = QHBoxLayout()
        head.setContentsMargins(12, 10, 12, 6)
        self.todo_head = QLabel(textFormat=Qt.RichText)
        head.addWidget(self.todo_head)
        self.late_btn = QPushButton()
        self.late_btn.setFlat(True)
        self.late_btn.setStyleSheet(f"QPushButton{{color:{KPI_COL['bad']};font-weight:600;border:0}}")
        self.late_btn.setToolTip("누르면 지연 건만 보기")
        self.late_btn.clicked.connect(lambda: self.run(("dashGo", "late")))
        head.addWidget(self.late_btn)
        self.todo_badges = QLabel(textFormat=Qt.RichText)
        head.addWidget(self.todo_badges)
        head.addStretch(1)
        self.toggle = QPushButton()
        self.toggle.clicked.connect(self._toggle)
        head.addWidget(self.toggle)
        self.prog_btn = QPushButton("진행 화면")
        self.prog_btn.clicked.connect(lambda: self.run(("go", "prog")))
        head.addWidget(self.prog_btn)
        pv.addLayout(head)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["구분", "대상", "내용", ""])
        self.table.setItemDelegateForColumn(0, HtmlDelegate(self.table))
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        pv.addWidget(self.table, 1)
        self.more = QLabel(objectName="muted", textFormat=Qt.RichText)
        self.more.setContentsMargins(12, 4, 12, 8)
        self.more.linkActivated.connect(lambda _: self._toggle(True))
        pv.addWidget(self.more)
        v.addWidget(box, 1)
        v.addWidget(QLabel("그림표 (월별 · 파레토) · 월간 특이사항 · 주간 / 월간 보고는 다음 단계(5단계-나)에서 붙입니다. 지금은 v6.1 에서 보세요.",
                           objectName="muted", wordWrap=True))
        self.refresh()

    # ---- 그리기 ----
    def m(self) -> str:
        return self.month.date().toString("yyyy-MM")

    def refresh(self) -> None:
        db = self.db
        self.sub.setText(f"{db.settings.get('company') or '품질정보시스템'} · {db.today}")
        while self.grid.count():
            it = self.grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.groups = D.top(db, self.m(), self.ro)
        self.tiles: list[Tile] = []
        for col, g in enumerate(self.groups):
            fr = QFrame(objectName="panel")
            fv = QVBoxLayout(fr)
            fv.setContentsMargins(10, 8, 10, 8)
            title, note = self._split(g["h"])
            fv.addWidget(QLabel(f"<b>{escape(title)}</b> <span style='color:{T['sub']};font-size:12px'>{escape(note)}</span>"))
            tg = QGridLayout()
            tg.setSpacing(6)
            for n, k in enumerate(g["kpis"]):
                t = Tile(lambda a=k["go"]: self.run(a))
                t.set(k)
                self.tiles.append(t)
                tg.addWidget(t, n // 2, n % 2)
            fv.addLayout(tg)
            if g["btns"]:
                bl = QHBoxLayout()
                for b in g["btns"]:
                    pb = QPushButton(b["t"])
                    pb.clicked.connect(lambda _=False, a=b["go"]: self.run(a))
                    bl.addWidget(pb)
                bl.addStretch(1)
                fv.addLayout(bl)
            fv.addStretch(1)
            self.grid.addWidget(fr, 0, col)
        self._todo()

    @staticmethod
    def _split(h: str) -> tuple[str, str]:
        """'이슈 관리 접수 · 분류 · 신속대응' → ('이슈 관리', '접수 · 분류 · 신속대응')."""
        for t in ("이슈 관리", "부적합 관리", "정기검사 관리"):
            if h.startswith(t + " "):
                return t, h[len(t) + 1:]
        p = h.split(" ")
        return " ".join(p[:2]), " ".join(p[2:])           # '2026-12 발생 이번 달' → ('2026-12 발생', '이번 달')

    def _todo(self) -> None:
        td = D.todo(self.db, self.ro)
        self.td = td
        rows = td.shown(self.show_all)
        cnt = td.cnt()
        self.todo_head.setText(f"<b style='font-size:15px'>할 일</b> " + (f"<span style='color:{T['sub']}'>{escape(cnt[0])}</span>" if td.rows else ""))
        self.late_btn.setVisible(bool(td.late_n))
        self.late_btn.setText(f"■ 지연 {td.late_n}")
        hb = [badge(x["t"], x["cls"]) for x in td.head() if not x["t"].startswith("지연 ")]
        if td.rows and len(cnt) > 1:
            hb.append(f"<span style='color:{T['sub']}'>{escape(cnt[1])}</span>")
        elif not td.rows and cnt:
            hb.append(f"<span style='color:{T['sub']}'>{escape(cnt[0])}</span>")
        self.todo_badges.setText(" &nbsp; ".join(hb))
        tg = td.toggle(self.show_all)
        self.toggle.setVisible(bool(tg))
        self.toggle.setText(tg)
        mo = td.more(self.show_all)
        self.more.setText(escape(mo) if not rows else (escape(mo).replace("모두 펼치기", "<a href='all'>모두 펼치기</a>") if mo else ""))
        self.more.setVisible(bool(mo))
        self.table.setVisible(bool(rows))
        self.table.setRowCount(0)
        self.table.setRowCount(len(rows))
        self.rows = rows
        for i, r in enumerate(rows):
            it = QTableWidgetItem()
            it.setData(HTML_ROLE, badge(r.kind["t"], r.kind["cls"]) if r.kind else "")
            if r.kind and r.kind.get("title"):
                it.setToolTip(r.kind["title"])
            self.table.setItem(i, 0, it)
            if r.who:
                lab = QLabel(_link(r.who["t"], 0) if r.who["go"] else f"<b>{escape(r.who['t'])}</b>", textFormat=Qt.RichText)
                lab.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                lab.setContentsMargins(4, 0, 4, 0)
                lab.linkActivated.connect(lambda _, a=r.who["go"]: self.run(a))
                self.table.setCellWidget(i, 1, lab)
            txt = escape(r.text)
            for n, lk in enumerate(r.links):
                txt = txt.replace(escape(lk["t"]), _link(lk["t"], n), 1)
            tl = QLabel(txt, textFormat=Qt.RichText)
            tl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            tl.setContentsMargins(4, 0, 4, 0)
            tl.setToolTip(r.text)
            tl.linkActivated.connect(lambda h, rr=r: self.run(rr.links[int(h)]["go"]))
            self.table.setCellWidget(i, 2, tl)
            if r.btns:
                bw = QWidget()
                bl = QHBoxLayout(bw)
                bl.setContentsMargins(2, 0, 2, 0)
                for b in r.btns:
                    pb = QPushButton(b["t"])
                    pb.clicked.connect(lambda _=False, a=b["go"]: self.run(a))
                    pb.setEnabled(not self.ro)
                    bl.addWidget(pb)
                self.table.setCellWidget(i, 3, bw)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(1, min(max(self.table.columnWidth(1), 160), 320))
        self.table.resizeRowsToContents()

    def _toggle(self, on: bool | None = None) -> None:
        self.show_all = (not self.show_all) if on is None or on is False else True
        self._todo()

    # ---- 누르면 하는 일 (v6 onclick) ----
    def _done(self, changed: bool) -> None:
        if changed:
            self.refresh()

    def _not_yet(self, what: str) -> None:
        QMessageBox.information(self, what, f"{what} 화면은 파이썬판에 아직 없습니다 — v6.1 에서 여세요.")

    def run(self, a) -> object:
        """Act (함수 이름, 인자…) 를 이 프로그램의 창 · 화면으로."""
        if not a:
            return None
        fn, args = a[0], list(a[1:])
        db, w, rr, note = self.db, self.writer, self.readonly_reason, self.status_msg.setText
        if fn == "go":
            key = args[0]
            if key in NOT_YET:
                return self._not_yet(NOT_YET[key])
            return self.nav(key, {"ipf": args[1]} if len(args) > 1 else None)
        if fn == "dashGo":
            key, filt = D.dash_go(args[0], self.m())
            if key in NOT_YET:
                return self._not_yet(NOT_YET[key])
            return self.nav(key, filt)
        if fn in ("editDefect", "openLog", "openCost", "editInv", "editIca", "ncrFromDefect") and args and not db.by_id("defects", args[0]):
            return None
        if fn == "editDefect":
            from .defect_form import DefectForm
            dlg = DefectForm(db, w, args[0] if args else None, parent=self, notify=note, readonly_reason=rr)
            dlg.exec()
            self._done(dlg.saved_any or dlg.saved_id is not None)
            return dlg
        if fn == "openLog":
            from .logbook import LogDialog
            dlg = LogDialog(db, w, args[0], parent=self, notify=note, readonly_reason=rr)
            dlg.exec()
            self._done(dlg.changed)
            return dlg
        if fn == "openCost":
            from .cost import CostDialog
            dlg = CostDialog(db, w, args[0], parent=self, notify=note, readonly_reason=rr)
            self._done(bool(dlg.exec()))
            return dlg
        if fn == "editInv":
            from .inv import InvDialog
            dlg = InvDialog(db, w, args[0], stage=args[2] if len(args) > 2 else "", parent=self, notify=note, readonly_reason=rr)
            self._done(bool(dlg.exec()))
            return dlg
        if fn == "editIca":
            from .ica import IcaDialog
            while True:                   # 재대책 뒤에는 v6 처럼 창을 다시 엶
                dlg = IcaDialog(db, w, args[0], parent=self, notify=note, readonly_reason=rr)
                ok = dlg.exec()
                self._done(bool(ok))
                if not (ok and dlg.reopen):
                    return dlg
        if fn == "ncrFromDefect":
            from .ncr_form import issue_from_defect
            dlg = issue_from_defect(self, db, w, args[0], notify=note, readonly_reason=rr)
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "editNcr":
            from .ncr_form import open_ncr_window
            if not db.by_id("ncrs", args[0]):
                return None
            mode = args[2] if len(args) > 2 and args[2] else None        # v6 editNcr(id, preset, mode) — 'issue' (발행 · 통보) · 'verify' (검증)
            dlg = open_ncr_window(self, db, w, args[0], mode=mode, notify=note, readonly_reason=rr)
            self._done(dlg.changed)
            return dlg
        if fn in ("ncrQuickNotify", "ncrNudge", "ncrQuickReply"):
            from .ncr_actions import Actions
            ac = Actions(self, db, w, note, self.refresh, open_form=lambda nid, mode: self.run(("editNcr", nid)))
            return {"ncrQuickNotify": ac.notify_done, "ncrNudge": ac.nudge, "ncrQuickReply": ac.reply}[fn](args[0])
        if fn == "ppmScarIssue":
            from ...domain.ppm import ppm_scar_preset
            from .ncr_form import NcrDialog
            p = ppm_scar_preset(db, args[0])
            if not p:
                return None
            dlg = NcrDialog(db, w, None, parent=self, notify=note, readonly_reason=rr, preset=p)
            dlg.exec()
            self._done(dlg.changed)
            return dlg
        if fn == "issOpen":
            from .issue_form import open_issue
            dlg = open_issue(self, db, w, args[0], notify=note, readonly_reason=rr)
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "editIssue":
            from .issue_form import IssueFormDialog, open_issue
            dlg = IssueFormDialog(db, w, None, parent=self, notify=note)
            dlg.exec()
            if dlg.saved_id:
                self.refresh()
                if dlg.open_after:
                    open_issue(self, db, w, dlg.saved_id, notify=note, readonly_reason=rr)
                    self.refresh()
            return dlg
        if fn == "qqOpen":
            from .qrqc_form import open_qrqc
            dlg = open_qrqc(self, db, w, args[0], notify=note, readonly_reason=rr, crit=args[1] if len(args) > 1 else "")
            self._done(dlg is not None and dlg.changed)
            return dlg
        if fn == "editQrqc":
            from .qrqc_form import QrqcFormDialog, open_qrqc
            dlg = QrqcFormDialog(db, w, None, parent=self, notify=note)
            dlg.exec()
            self._done(dlg.saved_any)
            if dlg.saved_id:
                open_qrqc(self, db, w, dlg.saved_id, notify=note, readonly_reason=rr)
                self.refresh()
            return dlg
        if fn == "openCase":
            kind, rid = args
            if kind == "ncr":
                return self.run(("editNcr", rid))
            if kind == "defect":
                return self.run(("openLog", rid))
            return self._not_yet("RCA" if kind == "rca" else "정기검사")
        if fn in ("czOpenCase", "czFromDefect"):
            return self._not_yet("RCA")
        if fn in ("inspHistory", "editInsp", "inspModelCycles"):
            return self._not_yet("정기검사")
        return None
