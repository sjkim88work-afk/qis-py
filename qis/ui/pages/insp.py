"""정기검사 — 목록 (차종별 묶음 · 윗줄 · 거르기), 이력 창, 등록 · 수정 창, 차종 주기 창, 부품 예외 주기 창
(v6.1 inspection/12a-insp.js renderInsp · inspHistory · editInsp · saveInsp · inspToDefect · delInsp · inspModelCycles · inspPartCycle).

칸의 글 · 순서 · 묶음 · 저장할 묶음 · 안내 글은 qis/domain/insp.py 가 만든다 (v6.1 과 같은 결과 — tests/test_insp_golden.py).
줄을 두 번 누르거나 '이력' 을 누르면 이력 창. 불합격을 저장하면 v6 처럼 불량으로 등록할지 묻고, 예면 불량 등록 창 (저장하면 검사 기록에 연결).
재검사 합격이면 그 불합격의 열린 NCR 유효성 검증으로 갈지 묻는다 (v6 은 12초 안내 단추).
성적서 · 첨부: 등록 · 수정 창의 항목별 상자 (파일 선택 · 끌어다 놓기 · 열기 · 빼기 — 저장할 때 기록과 함께, 뺀 첨부는 휴지통으로),
이력 표의 이름을 누르면 열기.
삭제하면 10초 동안 되돌리기 (v6 offerUndo — qis/ui/undo.py).
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import QDate, QRegularExpression, Qt, QTimer
from PySide6.QtGui import QColor, QRegularExpressionValidator
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ...domain import again
from ...domain import Db
from ...domain import insp as IN
from ... import attach as A
from ...remote import RemoteError
from ...write.attach import FileOps
from ..attach_box import AttachBox, open_rec, store_of
from .. import lazycells
from ..fit import fit_dialog
from ..flow import FlowRow
from ..rowfit import fit_rows
from ..rich import HTML_ROLE, HtmlDelegate, badge, muted
from ..theme import MONO, T
from ..picker import part_picker
from ..undo import Track
from ..widgets import Combo, NoteLabel, add_title, grow_text, list_panel, page, toolbar
from .defect_form import DateField, save_changes
from .issue_form import _confirm
from .issues import Kpi

LATE_BG = QColor(T["red_bg"])
GRP_BG = QColor(T["grp_bg"])
HEAD = ["상태", "품번", "품명", "협력사", "주기", "최근 검사", "다음 예정일", ""]
H_HEAD = ["검사일", "결과 (외관 · 치수 / 재질 / 중금속)", "검사자", "비고", "성적서 · 첨부", "불량", ""]
NUM_RE = QRegularExpression(r"^\d{0,3}(\.\d{0,2})?$")      # 주기 (개월) — 숫자만


def _nl(t: str) -> str:
    return "<br>".join(escape(x) for x in str(t or "").split("\n"))


def _cell(t: QTableWidget, i: int, c: int, text: str = "", html: str | None = None, tip: str = "") -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    if html is not None:
        it.setData(HTML_ROLE, html)
    if tip:
        it.setToolTip(tip)
    t.setItem(i, c, it)
    return it


def _btns(*bs: QPushButton) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(4, 0, 4, 0)
    h.setSpacing(4)
    for b in bs:
        h.addWidget(b)
    h.addStretch(1)
    return w


def _nx(b: dict, pre: str = "") -> str:
    return escape(pre) + badge(b["t"], b["cls"])


def _files_of(db: Db, ids: list) -> tuple[dict, str]:
    """({id: 첨부}, 읽지 못한 까닭). 첨부를 못 읽어도 이력은 보임 (v6 도 같음)."""
    try:
        return {r.get("id"): r for r in db.files.get_many(ids)}, ""
    except RemoteError as e:
        return {r.get("id"): r for r in getattr(e, "got", [])}, str(e)
    except Exception:
        return {}, ""


# ---- 흐름 (목록 · 이력 · 대시보드가 같이 씀) ----
def edit_insp(parent, db: Db, writer, rid: str | None = None, pre: dict | None = None, notify=None, readonly_reason: str = "") -> bool:
    """검사 등록 · 수정 (v6 editInsp → saveInsp). 저장 뒤: 재검사 합격이면 NCR 유효성 검증으로 갈지, 불합격이면 불량으로 등록할지 물음.
    돌려줌: 무엇이든 저장했는지."""
    if writer is None or (rid and not db.by_id("inspections", rid)):
        return False
    dlg = InspFormDialog(db, writer, rid, pre, parent=parent, notify=notify)
    dlg.exec()
    b = dlg.saved
    if b is None:
        return dlg.saved_any
    if b.action and b.ncr_id and db.by_id("ncrs", b.ncr_id) and _confirm(parent, b.offer, "", ok=b.action):
        from .ncr_form import open_ncr_window
        open_ncr_window(parent, db, writer, b.ncr_id, mode="verify", notify=notify, readonly_reason=readonly_reason)
    if b.ask and _confirm(parent, b.ask["title"], "\n".join([b.ask["msg"], *b.ask["items"]]), ok=b.ask["ok"]):
        to_defect(parent, db, writer, b.record["id"], notify=notify, readonly_reason=readonly_reason)
    return True


def to_defect(parent, db: Db, writer, rid: str, notify=None, readonly_reason: str = "") -> bool:
    """불합격 검사 → 불량 등록 창 (v6 inspToDefect). 저장하면 검사 기록에 불량을 연결 (v6 inspAfterDefect)."""
    from .defect_form import DefectForm
    pre = IN.defect_preset(db, rid)
    if pre is None or writer is None:
        return False
    dlg = DefectForm(db, writer, None, parent=parent, notify=notify, readonly_reason=readonly_reason, preset=pre, insp_id=rid)
    dlg.exec()
    return bool(dlg.saved_any)


def open_history(parent, db: Db, writer, part_no, notify=None, readonly_reason: str = "") -> "HistoryDialog | None":
    if not IN.part_by_no(db, part_no):
        return None
    dlg = HistoryDialog(db, writer, part_no, parent=parent, notify=notify, readonly_reason=readonly_reason)
    dlg.exec()
    return dlg


def model_cycles(parent, db: Db, writer, notify=None) -> bool:
    if writer is None:
        return False
    dlg = ModelCyclesDialog(db, writer, parent=parent, notify=notify)
    dlg.exec()
    return dlg.saved


def part_cycle(parent, db: Db, writer, part_no="", notify=None) -> bool:
    if writer is None:
        return False
    dlg = PartCycleDialog(db, writer, part_no, parent=parent, notify=notify)
    dlg.exec()
    return dlg.saved


# ---- 목록 ----
class InspPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = ""):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.ro = writer is None
        self.f = IN.IpFilter()          # v6 state.ipf
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        top = FlowRow()                 # 좁으면 줄바꿈 (v6 .row flex-wrap)
        add_title(top, "정기검사")
        intro = QLabel(IN.INTRO, objectName="muted", wordWrap=True)
        top.addWidget(intro, 1)
        self.b_cycles = QPushButton("차종 주기 설정")
        self.b_cycles.clicked.connect(self.model_cycles)
        self.b_new = QPushButton("+ 검사 등록", objectName="primary")
        self.b_new.clicked.connect(lambda: self.new_insp())
        for b in (self.b_cycles, self.b_new):
            b.setVisible(not self.ro)
            top.addWidget(b)
        v.addLayout(top)
        self.status_msg = NoteLabel()
        v.addWidget(self.status_msg)
        kr = FlowRow()
        self.kpis = [Kpi(lambda n=n: self.kpi_go(n), compact=True) for n in range(5)]
        for k in self.kpis:
            kr.addWidget(k, 1)
        v.addLayout(kr)
        box, pv = list_panel()
        bar, bh = toolbar()
        self.model = Combo()
        self.model.currentIndexChanged.connect(lambda _: self._pick("model", self.model.currentData()))
        self.status = Combo()
        for val, lab in IN.STATUS_OPTS:
            self.status.addItem(lab, val)
        self.status.currentIndexChanged.connect(lambda _: self._pick("status", self.status.currentData()))
        bh.addWidget(self.model)
        bh.addWidget(self.status)
        hint = QLabel(IN.HINT, objectName="muted", wordWrap=True)
        bh.addWidget(hint, 1)
        self.q = QLineEdit(placeholderText=IN.SEARCH_PH)
        self.q.setMinimumWidth(220)
        self._deb = QTimer(self, singleShot=True, interval=200)
        self._deb.timeout.connect(lambda: self._pick("q", self.q.text()))
        self.q.textChanged.connect(lambda _: self._deb.start())
        bh.addWidget(self.q)
        pv.addWidget(bar)
        t = self.table = QTableWidget(0, len(HEAD))
        t.setHorizontalHeaderLabels(HEAD)
        t.verticalHeader().hide()
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.setSelectionMode(QTableWidget.SingleSelection)
        t.setShowGrid(False)
        t.setWordWrap(True)
        t.setItemDelegate(HtmlDelegate(t))
        t.cellDoubleClicked.connect(self._dbl)
        pv.addWidget(t, 1)
        self.empty = QLabel(objectName="muted", alignment=Qt.AlignCenter, wordWrap=True)
        pv.addWidget(self.empty)
        v.addWidget(box, 1)
        self.parts: list = []           # 줄마다 품번 (묶음 줄은 None)
        self.refresh()

    # ---- 거르기 ----
    def _pick(self, key: str, val) -> None:
        setattr(self.f, key, val or "")
        self.refresh()

    def apply_filter(self, filt: dict) -> None:
        """대시보드 윗줄 (v6 state.ipf={status, q:''} → go('insp')) — 차종 · 검색은 풂."""
        self.f = IN.IpFilter(status=str(filt.get("ipf") or ""))
        self.q.blockSignals(True)
        self.q.setText("")
        self.q.blockSignals(False)
        self.refresh()

    def kpi_go(self, n: int) -> None:
        self.f.status = IN.kpis(self.db)[n]["status"]
        self.refresh()

    def refresh(self) -> None:
        db, f = self.db, self.f
        for k, w in zip(IN.kpis(db), self.kpis):
            w.set({**k, "cls": "" if k["cls"] in ("z", "on", "ok") else k["cls"]})
        ms = IN.models(db)
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItem("전체 차종", "")
        for m in ms:
            self.model.addItem(m, m)
        self.model.setCurrentIndex(max(0, self.model.findData(f.model)))
        self.model.blockSignals(False)
        self.status.blockSignals(True)
        self.status.setCurrentIndex(max(0, self.status.findData(f.status)))
        self.status.blockSignals(False)
        G = IN.groups(db, f)
        t = self.table
        t.clearSpans()
        t.setRowCount(0)
        self.parts = []
        n = sum(1 + len(rs) for _, rs in G)
        lazycells.start(t, n)
        t.setRowCount(n)
        i = 0
        for mdl, rs in G:
            h = IN.group_head(db, mdl, rs)
            html = (f"<b>{escape(h['name'])}</b> " + muted(h["sub"], 13)
                    + (" · " + badge(f"지연 · 재검사 {h['late']}", "bad") if h["late"] else "")
                    + (" · " + badge(f"도래 {h['due']}", "warn") if h["due"] else ""))
            it = _cell(t, i, 0, h["name"], html)
            it.setBackground(GRP_BG)
            for c in range(1, len(HEAD)):
                _cell(t, i, c).setBackground(GRP_BG)
            t.setSpan(i, 0, 1, len(HEAD))
            self.parts.append(None)
            i += 1
            for r in rs:
                self._row(i, IN.row(db, r))
                i += 1
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        fit_rows(t)
        lazycells.done(t)
        self.empty.setText(IN.empty_text(db))
        self.empty.setVisible(not G)
        t.setVisible(bool(G))

    def _row(self, i: int, w: dict) -> None:
        t = self.table
        self.parts.append(w["part"])
        _cell(t, i, 0, w["badge"][1], badge(w["badge"][1], w["badge"][0]))
        _cell(t, i, 1, w["part"], f"<b style='font-family:{MONO}'>{escape(str(w['part']))}</b>" + (" " + badge("공용", "mut") if w["co"] else ""),
              tip=IN.CO_TIP if w["co"] else "")
        _cell(t, i, 2, w["name"], escape(w["name"]) + (("<br>" if w["name"] else "") + muted(w["ms"]) if w["co"] else ""), tip=w["ms_tip"])
        _cell(t, i, 3, w["sup"], escape(w["sup"]))
        _cell(t, i, 4, f"{w['cycle']}개월", f"<span style='font-family:{MONO}'>{w['cycle']}개월</span>" + (" " + muted("예외") if w["exc"] else ""),
              tip=IN.EXC_TIP if w["exc"] else "")
        lt = w["last"]
        if lt:
            html = (f"<span style='font-family:{MONO}'>{escape(lt['date'])}</span> " + (badge("불합격", "bad") if lt["ng"] else badge("합격", "ok"))
                    + (" " + muted(lt["inspector"]) if lt["inspector"] else ""))
            _cell(t, i, 5, " ".join(x for x in (lt["date"], "불합격" if lt["ng"] else "합격", lt["inspector"]) if x), html)
        else:
            _cell(t, i, 5, "검사 기록 없음", muted("검사 기록 없음"))
        _cell(t, i, 6, w["next_pre"] + w["next"]["t"], _nx(w["next"], w["next_pre"]))
        _cell(t, i, 7)
        pn, hn = w["part"], w["hist_n"]

        def make(pn=pn, hn=hn):
            bs = []
            if not self.ro:
                b = QPushButton("검사 등록", objectName="primary")
                b.clicked.connect(lambda _=False, pn=pn: self.new_insp({"partNo": pn}))
                bs.append(b)
            b = QPushButton(f"이력 {hn}" if hn else "이력")
            b.clicked.connect(lambda _=False, pn=pn: self.history(pn))
            bs.append(b)
            if not self.ro:
                b = QPushButton("예외 주기", toolTip="이 부품에만 다른 주기를 정함")
                b.clicked.connect(lambda _=False, pn=pn: self.part_cycle(pn))
                bs.append(b)
            return _btns(*bs)
        lazycells.put(t, i, 7, make)
        if w["late"]:
            for c in range(len(HEAD)):
                t.item(i, c).setBackground(LATE_BG)

    def _dbl(self, r: int, c: int) -> None:
        pn = self.parts[r] if 0 <= r < len(self.parts) else None
        if pn is not None:
            self.history(pn)

    # ---- 창 ----
    def note(self, m: str) -> None:
        self.status_msg.setText(m)

    def new_insp(self, pre: dict | None = None) -> bool:
        ch = edit_insp(self, self.db, self.writer, None, pre, notify=self.note, readonly_reason=self.readonly_reason)
        if ch:
            self.refresh()
        return ch

    def history(self, pn):
        dlg = open_history(self, self.db, self.writer, pn, notify=self.note, readonly_reason=self.readonly_reason)
        if dlg is not None and dlg.changed:
            self.refresh()
        return dlg

    def part_cycle(self, pn="") -> bool:
        ch = part_cycle(self, self.db, self.writer, pn, notify=self.note)
        if ch:
            self.refresh()
        return ch

    def model_cycles(self) -> bool:
        ch = model_cycles(self, self.db, self.writer, notify=self.note)
        if ch:
            self.refresh()
        return ch


# ---- 이력 ----
class HistoryDialog(QDialog):
    """부품 하나의 정기검사 이력 (v6 inspHistory) — 수정 · 삭제 · 불량 등록 · 연결된 불량 열기."""

    def __init__(self, db: Db, writer, part_no, parent=None, notify: Callable[[str], None] | None = None, readonly_reason: str = ""):
        super().__init__(parent)
        self.db, self.writer, self.pn, self.readonly_reason = db, writer, part_no, readonly_reason
        self.ro = writer is None
        self.notify = notify or (lambda m: None)
        self.changed = False
        fit_dialog(self, 1000, 560, "insp_history")
        v = QVBoxLayout(self)
        if self.ro:
            v.addWidget(QLabel("보기 전용 — " + (readonly_reason or "이 DB 에는 저장할 수 없습니다"), objectName="muted", wordWrap=True))
        self.head = QLabel(textFormat=Qt.RichText, wordWrap=True)
        v.addWidget(self.head)
        t = self.table = QTableWidget(0, len(H_HEAD))
        t.setHorizontalHeaderLabels(H_HEAD)
        t.verticalHeader().hide()
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionMode(QTableWidget.NoSelection)
        t.setWordWrap(True)
        t.setItemDelegate(HtmlDelegate(t))
        v.addWidget(t, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        b = QPushButton("닫기")
        b.clicked.connect(self.reject)
        bar.addWidget(b)
        self.b_add = QPushButton("검사 등록", objectName="primary")
        self.b_add.clicked.connect(self.add)
        self.b_add.setVisible(not self.ro)
        bar.addWidget(self.b_add)
        v.addLayout(bar)
        self.refresh()

    def refresh(self) -> None:
        h = IN.history(self.db, self.pn, ro=self.ro)
        if h is None:
            return
        self.setWindowTitle(h["title"])
        self.head.setText(f"{badge(h['badge'][1], h['badge'][0])} &nbsp; " + muted(h["head"], 13) + " " + badge(h["next"]["t"], h["next"]["cls"]))
        t = self.table
        t.clearSpans()
        t.setRowCount(0)
        rows = h["rows"]
        if not rows:
            t.setRowCount(1)
            it = _cell(t, 0, 0, h["empty"])
            it.setTextAlignment(Qt.AlignCenter)
            t.setSpan(0, 0, 1, len(H_HEAD))
            return
        recs = {r["id"]: self.db.by_id("inspections", r["id"]) for r in rows}
        files, lost = _files_of(self.db, [i for x in recs.values() if x for i in IN.all_docs(x)])
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            rec = recs[r["id"]] or {}
            res = IN.mark(r["result"])
            items = " ".join(f"<span style='white-space:nowrap'>{escape(lab)} {badge(IN.mark(s)[1], IN.mark(s)[0])}</span>" for lab, s in r["items"])
            _cell(t, i, 0, r["date"], f"<span style='font-family:{MONO}'>{escape(r['date'])}</span>")
            _cell(t, i, 1, res[1], badge(res[1], res[0]) + f"<br><span style='font-size:12px'>{items}</span>")
            _cell(t, i, 2, r["inspector"], escape(r["inspector"]))
            _cell(t, i, 3, r["note"], _nl(r["note"]))
            fg = IN.file_groups(rec, files) if r["doc_n"] else []
            if fg:                                   # v6 inspFillFiles — 항목별 이름 · 누르면 열기
                html = "<br>".join(muted(lab) + " " + ", ".join(f"<a href='{escape(fid)}'>{escape(n)}</a>" for fid, n in links) for lab, links in fg) + (f"<br>{escape(lost)}" if lost and r["doc_n"] > sum(len(x) for _, x in fg) else "")
                _cell(t, i, 4, "", html)
                lb = QLabel(html, textFormat=Qt.RichText, wordWrap=True)
                lb.setAutoFillBackground(True)
                lb.linkActivated.connect(lambda fid, fs=files: open_rec(self, fs.get(fid), store_of(self.db), [x for x in fs.values()]))
                t.setCellWidget(i, 4, lb)
            else:
                _cell(t, i, 4, "", muted(f"첨부 {r['doc_n']}개") + (f"<br>{escape(lost)}" if lost else "") if r["doc_n"] else "")
            _cell(t, i, 5)
            _cell(t, i, 6)
            if r["defect"]:
                did, lab = r["defect"]
                b = QPushButton(lab, objectName="link")
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, did=did: self.open_defect(did))
                bs = [b]
                if not self.ro:
                    bs.append(self._link_btn(r["id"], "변경"))
                t.setCellWidget(i, 5, _btns(*bs))
            elif r["to_defect"]:
                b = QPushButton("불량 등록")
                b.clicked.connect(lambda _=False, rid=r["id"]: self.to_defect(rid))
                t.setCellWidget(i, 5, _btns(b, self._link_btn(r["id"], "등록된 불량 연결")))
            if not self.ro:
                be, bd = QPushButton("수정"), QPushButton("삭제", objectName="danger")
                be.clicked.connect(lambda _=False, rid=r["id"]: self.edit(rid))
                bd.clicked.connect(lambda _=False, rid=r["id"]: self.delete(rid))
                t.setCellWidget(i, 6, _btns(be, bd))
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        t.resizeRowsToContents()

    def _after(self, ch: bool) -> None:
        if ch:
            self.changed = True
            self.refresh()

    def add(self) -> bool:
        ch = edit_insp(self, self.db, self.writer, None, {"partNo": self.pn}, notify=self.notify, readonly_reason=self.readonly_reason)
        self._after(ch)
        return ch

    def edit(self, rid: str) -> bool:
        ch = edit_insp(self, self.db, self.writer, rid, None, notify=self.notify, readonly_reason=self.readonly_reason)
        self._after(ch)
        return ch

    def to_defect(self, rid: str) -> bool:
        ch = to_defect(self, self.db, self.writer, rid, notify=self.notify, readonly_reason=self.readonly_reason)
        self._after(ch)
        return ch

    def _link_btn(self, rid: str, text: str) -> QPushButton:
        b = QPushButton(text, toolTip="이미 등록한 불량을 골라 이 검사에 연결합니다")
        b.clicked.connect(lambda _=False: self.link_defect(rid))
        return b

    def link_defect(self, rid: str) -> bool:
        """이미 등록한 불량을 골라 이 검사에 연결."""
        from .link_def import link_defects
        ch = link_defects(self, self.db, self.writer, "insp", rid, notify=self.notify)
        self._after(ch)
        return ch

    def open_defect(self, did: str):
        from .defect_form import DefectForm
        if not self.db.by_id("defects", did):
            return None
        dlg = DefectForm(self.db, self.writer, did, parent=self, notify=self.notify, readonly_reason=self.readonly_reason)
        dlg.exec()
        self._after(bool(dlg.saved_any or dlg.saved_id))
        return dlg

    def delete(self, rid: str) -> bool:
        """검사 기록 삭제 (v6 delInsp) — 묻고 지움. 첨부 파일 · 연결된 불량 · NCR 은 남음."""
        q = IN.delete_info(self.db, rid)
        if self.ro or q is None:
            return False
        items = [x for x in q["items"] if not x.startswith("첨부 ")]
        if q["files"]:
            items.insert(1, f"첨부 {q['files']}개 — 파일은 지우지 않고 남겨 둡니다")
        if not _confirm(self, q["title"], "\n".join(items), ok="삭제"):
            return False
        b = again.build(self.db, self, ("delete", rid), lambda: IN.delete_insp(self.db, rid))
        if b.error:
            QMessageBox.warning(self, "삭제하지 못했습니다", b.error)
            return False
        t = Track(self.db, self.writer)
        ok, err, warns = t.save(b.changes, main=("inspections", rid))
        if not ok:
            QMessageBox.critical(self, "삭제하지 못했습니다", err)
            return False
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        t.offer(b.message)                       # 10초 안에 되돌리기 (v6 offerUndo)
        self._after(True)
        return True


# ---- 등록 · 수정 ----
class InspFormDialog(QDialog):
    """정기검사 등록 · 수정 (v6 editInsp). 저장하면 saved (domain Saved — 안내 · 물음)."""

    def __init__(self, db: Db, writer, rid: str | None = None, pre: dict | None = None, parent=None, notify: Callable[[str], None] | None = None):
        super().__init__(parent)
        self.db, self.writer, self.rid = db, writer, rid
        self.notify = notify or (lambda m: None)
        self.f = IN.open_form(db, rid, pre)
        self.saved: IN.Saved | None = None
        self.saved_any = False
        self._new_id: str | None = None     # 새 검사가 저장되지 못한 뒤 다시 저장할 때 같은 id 로 — 두 건이 생기지 않게
        self.setWindowTitle(self.f.title)
        fit_dialog(self, 760, 620, "insp_form")
        v = QVBoxLayout(self)
        g = QGridLayout()
        v.addLayout(g)
        val = self.f.values
        self.w: dict[str, QWidget] = {}
        pn = self.w["partNo"] = QLineEdit(val["partNo"], placeholderText="품번 · 품명 · 차종으로 검색")
        self.pick = part_picker(pn, db)
        self.pick.picked.connect(lambda _t: self.part_fill())
        pn.editingFinished.connect(self.part_fill)
        self.info = QLabel(self.f.info, objectName="muted", wordWrap=True)
        self.w["date"] = DateField(val["date"])
        self.w["date"].setMaximumDate(QDate.fromString(db.today, "yyyy-MM-dd"))
        owners = [x for x in dict.fromkeys([*(db.settings.get("owners") or []), val["inspector"]]) if x]
        ins = self.w["inspector"] = Combo(editable=True)
        ins.addItems(owners)
        ins.setEditText(val["inspector"])
        cells = [("품번 *", pn), ("품명 · 협력사", self.info), ("검사일 *", self.w["date"]), ("검사자", ins)]
        for n, (lab, wd) in enumerate(cells):
            g.addWidget(QLabel(lab), n // 2, (n % 2) * 2)
            g.addWidget(wd, n // 2, (n % 2) * 2 + 1)
        g.addWidget(QLabel("검사 항목 — 항목마다 결과와 성적서를 남깁니다. 하나라도 불합격이면 전체 불합격", objectName="muted", wordWrap=True), 2, 0, 1, 4)
        self.boxes: dict[str, AttachBox] = {}    # 항목별 성적서 · 기타 첨부 (v6 inspDraft — 저장할 때 기록과 함께)
        r0 = 3
        for k, lab in IN.INSP_ITEMS:
            c = self.w["it_" + k] = Combo()
            for x in IN.INSP_IS:
                c.addItem(x, x)
            c.setCurrentIndex(max(0, c.findData(val["it_" + k])))
            g.addWidget(QLabel(f"<b>{escape(lab)}</b>"), r0, 0)
            g.addWidget(c, r0, 1)
            g.addWidget(self._box(k), r0, 2, 1, 2)
            r0 += 1
        note = self.w["note"] = QPlainTextEdit(val["note"])
        note.setPlaceholderText(IN.NOTE_PH)
        grow_text(note, 80)          # 글에 맞춰 자람 (마감 2)
        g.addWidget(QLabel("비고 (측정 요약 · 불합격 내용)"), r0, 0)
        g.addWidget(note, r0, 1, 1, 3)
        g.addWidget(QLabel("기타 첨부"), r0 + 1, 0)
        g.addWidget(self._box(""), r0 + 1, 1, 1, 3)
        v.addStretch(1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        b = QPushButton("취소")
        b.clicked.connect(self.reject)
        bar.addWidget(b)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.clicked.connect(self.save)
        bar.addWidget(self.b_save)
        v.addLayout(bar)

    def _box(self, k: str) -> AttachBox:
        b = AttachBox(self.db, self.f.keep[k], editable=self.writer is not None, mode="chip", accept=A.INSP_ACCEPT,
                      notify=lambda m: QMessageBox.information(self, "첨부", m))
        self.boxes[k] = b
        return b

    def _collect(self) -> None:
        v = self.f.values
        v["partNo"] = self.w["partNo"].text()
        v["date"] = self.w["date"].iso()
        v["inspector"] = self.w["inspector"].currentText()
        v["note"] = self.w["note"].toPlainText()
        for k, _ in IN.INSP_ITEMS:
            v["it_" + k] = self.w["it_" + k].currentData() or ""

    def part_fill(self) -> None:
        """v6 inspPartFill — 품번을 고르면 품명 · 협력사 · 차종 · 주기."""
        self.info.setText(IN.part_info(self.db, self.w["partNo"].text()))

    def save(self) -> bool:
        self._collect()
        order = [k for k, _ in IN.INSP_ITEMS] + [""]
        for k in order:
            self.f.keep[k] = self.boxes[k].ids()
        b = again.build(self.db, self, "save", lambda: IN.save_insp(self.db, self.f, new_id=self._new_id), given=self._new_id)
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        rid = b.record["id"]
        # v6 saveInsp: 새 첨부는 고른 그대로 (isNew 포함) 항목 순서 → 기타, 뺀 첨부는 휴지통으로 (attDrop)
        files = FileOps(put=[r for k in order for r in self.boxes[k].new_recs()], drop=[i for k in order for i in self.boxes[k].removed])
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("inspections", rid), files=files)
        if not ok:
            if not self.rid:
                self._new_id = rid
                self.saved_any = self.db.by_id("inspections", rid) is not None
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved, self.saved_any = b, True
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        if warns:
            QMessageBox.information(self, "저장 알림", "\n".join(warns))
        self.accept()
        return True


# ---- 차종별 기본 주기 ----
class ModelCyclesDialog(QDialog):
    """v6 inspModelCycles — 차종마다 기본 주기 (개월). 비우면 그 차종은 대상이 아님."""

    def __init__(self, db: Db, writer, parent=None, notify: Callable[[str], None] | None = None):
        super().__init__(parent)
        self.db, self.writer = db, writer
        self.notify = notify or (lambda m: None)
        self.saved = False
        self.setWindowTitle("정기검사 차종별 기본 주기")
        fit_dialog(self, 520, 520, "insp_model_cycles")
        v = QVBoxLayout(self)
        v.addWidget(QLabel(IN.MC_HELP, objectName="muted", wordWrap=True))
        rows = IN.model_cycles(db)
        t = self.table = QTableWidget(max(1, len(rows)), 3)
        t.setHorizontalHeaderLabels(["차종", "부품 수", "기본 주기 (개월)"])
        t.verticalHeader().hide()
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionMode(QTableWidget.NoSelection)
        self.inputs: dict[str, QLineEdit] = {}
        if not rows:
            _cell(t, 0, 0, IN.MC_EMPTY)
            t.setSpan(0, 0, 1, 3)
        for i, r in enumerate(rows):
            _cell(t, i, 0, r["model"], f"<b>{escape(r['model'])}</b>")
            _cell(t, i, 1, str(r["n"]))
            e = QLineEdit(r["value"], placeholderText="없음")
            e.setValidator(QRegularExpressionValidator(NUM_RE, e))
            t.setCellWidget(i, 2, e)
            self.inputs[r["model"]] = e
        t.setItemDelegate(HtmlDelegate(t))
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        v.addWidget(t, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        b = QPushButton("취소")
        b.clicked.connect(self.reject)
        bar.addWidget(b)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.clicked.connect(self.save)
        bar.addWidget(self.b_save)
        v.addLayout(bar)

    def save(self) -> bool:
        b = again.build(self.db, self, "save", lambda: IN.save_model_cycles(self.db, {m: e.text() for m, e in self.inputs.items()}))
        if b.changes:
            ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("doc", "settings"))
            if not ok:
                QMessageBox.critical(self, "저장하지 못했습니다", err)
                return False
        self.saved = True
        self.notify(b.message)
        self.accept()
        return True


# ---- 부품 예외 주기 ----
class PartCycleDialog(QDialog):
    """v6 inspPartCycle — 이 부품에만 다른 주기. 비우면 차종 기본 주기를 따름."""

    def __init__(self, db: Db, writer, part_no="", parent=None, notify: Callable[[str], None] | None = None):
        super().__init__(parent)
        self.db, self.writer = db, writer
        self.notify = notify or (lambda m: None)
        self.saved = False
        self.setWindowTitle("부품 예외 주기")
        fit_dialog(self, 520, 240, "insp_part_cycle")
        v = QVBoxLayout(self)
        val = IN.part_cycle_form(db, part_no)
        g = QGridLayout()
        self.pn = QLineEdit(val["partNo"], placeholderText="품번 · 품명 · 차종으로 검색")
        self.pick = part_picker(self.pn, db)
        self.cyc = QLineEdit(val["inspCycle"])
        self.cyc.setValidator(QRegularExpressionValidator(NUM_RE, self.cyc))
        g.addWidget(QLabel("품번 *"), 0, 0)
        g.addWidget(self.pn, 0, 1)
        g.addWidget(QLabel("이 부품의 주기 (개월)"), 1, 0)
        g.addWidget(self.cyc, 1, 1)
        g.addWidget(QLabel("비우면 차종 기본 주기를 따름", objectName="muted"), 1, 2)
        v.addLayout(g)
        v.addWidget(QLabel(IN.PC_HELP, objectName="muted", wordWrap=True))
        v.addStretch(1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        b = QPushButton("취소")
        b.clicked.connect(self.reject)
        bar.addWidget(b)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.clicked.connect(self.save)
        bar.addWidget(self.b_save)
        v.addLayout(bar)

    def save(self) -> bool:
        b = again.build(self.db, self, "save", lambda: IN.save_part_cycle(self.db, self.pn.text(), self.cyc.text()))
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            self.pn.setFocus()
            return False
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("parts", b.record["id"]))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved = True
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        self.accept()
        return True
