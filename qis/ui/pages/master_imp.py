"""기준정보 엑셀 가져오기 · BOM (6단계-마2) — v6.1 openMasterImport · miRender · miApply, BOM 구성현황 카드 (bomTable · bomTreeHTML ·
bomToggle · bomFold · exportBomCSV · bomClear) · openBomImport · bomRenderMap · bomApply.

- 협력사 · 부품 가져오기: 파일 (.xlsx · .csv) 또는 붙여넣기 → 열 연결 (틀린 열만 바꿈) → 안내 · 미리보기 (상태 · 바뀌는 칸 · 비슷한 항목 · 체크를 빼면 제외 ·
  상태별로 보기) → '등록' 한 번. '빈 양식 받기 (엑셀)'.
- BOM 가져오기: 파일 · 붙여넣기 (MES 'BOM 구성현황' 제목행이 미리 들어 있음) → 열 연결 · 등록 방식 → 안내 · 미리보기 10줄 → '등록' 한 번.
- BOM 구성현황 카드: 검색 · 왼쪽 제품 목록 (차종별) · 오른쪽 구성 트리 (줄 접기 · 모두 접기 / 펼치기) · '엑셀' · '전체 삭제' (묻고) · 'BOM 가져오기'.
파일을 읽지 못하면 (망가진 파일 · 너무 큰 파일 · 허용하지 않는 XML) 안내만 하고 아무것도 쓰지 않음 (qis/domain/xlsx.py).
저장: 협력사 가져오기 · BOM 은 한 묶음 (Writer.sync 한 번). 부품 가져오기에서 협력사를 새로 만들면 그 협력사를 먼저 저장하고, 모두 저장됐을 때만 부품을 저장.
글 · 숫자 · 상태 · 저장 내용은 qis/domain/master_imp.py · qis/domain/bom.py (v6.1 과 같음 — tests/test_master2_golden.py).
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollArea, QTableWidgetItem, QVBoxLayout, QWidget)

from ...domain import again
from ...domain import Db
from ...domain import bom as B
from ...domain import master_imp as MI
from ...domain import xlsx as X
from ..fit import fit_dialog
from ..flow import FlowRow
from ..rich import badge, muted
from ..widgets import Combo, panel, toolbar
from ..theme import T
from .defect_form import built_or_wait, save_changes
from .issue_form import _confirm
from .rcv import T_WAIT, _Base, save_file
from .sup import _fit, _item, _table

_WARN = T["warn2"]


def _combo_grid(fields, combos: dict, cols: int, on_change) -> QGridLayout:
    grid = QGridLayout()
    for i, (k, lab, req) in enumerate(fields):
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(QLabel(lab + (" *" if req else ""), objectName="muted"))
        cb = Combo()
        cb.currentIndexChanged.connect(lambda _i, k=k: on_change(k))
        bl.addWidget(cb)
        combos[k] = cb
        grid.addWidget(box, i // cols, i % cols)
    return grid


def _fill_combos(combos: dict, head: list, m: dict) -> None:
    for k, cb in combos.items():
        cb.blockSignals(True)
        cb.clear()
        cb.addItem("(없음)", None)
        for i, h in enumerate(head):
            cb.addItem(h, i)
        i = m.get(k)
        cb.setCurrentIndex(i + 1 if i is not None and 0 <= i < len(head) else 0)
        cb.blockSignals(False)


def _banner(lab: QLabel, ok: bool, lines: list) -> None:
    bg = T["info_bg"] if ok else T["red_bg2"]
    lab.setText(f"<div style='background:{bg};padding:6px'>{'<br>'.join(escape(x) for x in lines)}</div>")


# ---- 협력사 · 부품 가져오기 (v6 openMasterImport) ----
class MasterImportDialog(_Base):
    def __init__(self, db: Db, kind: str, writer=None, parent=None, notify=None, readonly_reason: str = ""):
        super().__init__(db, writer, parent, notify, readonly_reason)
        self.kind = kind
        C = MI.MIMP[kind]
        self.setWindowTitle(C["title"])
        fit_dialog(self, 1100, 840, "master_imp")
        self.st = MI.mi_open(kind)
        self.fname = ""
        self.now = self.ids = None         # 시험에서만 (기록 시각 · 번호를 골든과 같게)
        v = QVBoxLayout(self)
        self._ro(v, many=True)
        v.addWidget(QLabel(MI.HELP_TOP + "\n" + C["help"], objectName="muted", wordWrap=True))
        row = FlowRow()
        self.file_btn = QPushButton("파일 선택 (.xlsx / .csv)", objectName="primary")
        self.file_btn.clicked.connect(self.choose)
        row.addWidget(self.file_btn)
        self._sheet_box(row)
        self.name_lab = QLabel(objectName="muted")
        row.addWidget(self.name_lab)
        row.addStretch(1)
        self.tpl_btn = QPushButton("빈 양식 받기 (엑셀)")
        self.tpl_btn.clicked.connect(lambda _=False: self.template())
        row.addWidget(self.tpl_btn)
        v.addLayout(row)
        self.paste = QPlainTextEdit(placeholderText=MI.PASTE_PH)
        self.paste.setStyleSheet("font-family:Consolas,monospace;font-size:12px")
        self.paste.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.paste.setMaximumHeight(90)
        self.paste.textChanged.connect(self._pasted)
        v.addWidget(self.paste)
        sc = QScrollArea(widgetResizable=True)
        body = QWidget()
        self.bv = QVBoxLayout(body)
        self.sec = QLabel()
        self.bv.addWidget(self.sec)
        self.combos: dict[str, QComboBox] = {}
        self.grid_w = QWidget()
        self.grid_w.setLayout(_combo_grid(C["F"], self.combos, 6, self._mapped))
        self.grid_w.layout().setContentsMargins(0, 0, 0, 0)
        self.bv.addWidget(self.grid_w)
        self.buy = QCheckBox(MI.BUY_LABEL, checked=True)
        self.buy.toggled.connect(self._buy)
        self.bv.addWidget(self.buy)
        self.banner = QLabel(wordWrap=True)
        self.banner.setTextFormat(Qt.RichText)
        self.bv.addWidget(self.banner)
        chips = QHBoxLayout()
        self.chips: dict[str, QPushButton] = {}
        for k in ("", "신규", "갱신", "같음", "비슷함"):
            b = QPushButton(checkable=True)
            b.clicked.connect(lambda _=False, k=k: self.set_filter(k))
            chips.addWidget(b)
            self.chips[k] = b
        chips.addStretch(1)
        self.all_box = QCheckBox("보이는 줄 모두")
        self.all_box.clicked.connect(lambda on: self.off_all(on))
        chips.addWidget(self.all_box)
        self.offinfo = QLabel(objectName="muted")
        chips.addWidget(self.offinfo)
        self.chip_w = QWidget()
        self.chip_w.setLayout(chips)
        chips.setContentsMargins(0, 0, 0, 0)
        self.bv.addWidget(self.chip_w)
        self.table = _table(2)
        self.table.setMinimumHeight(260)
        self.table.itemChanged.connect(self._checked)
        self.bv.addWidget(self.table, 1)
        self.more = QLabel(objectName="muted", wordWrap=True)
        self.bv.addWidget(self.more)
        sc.setWidget(body)
        v.addWidget(sc, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        c = QPushButton("취소")
        c.clicked.connect(self.reject)
        self.ok_btn = QPushButton("등록", objectName="primary")
        self.ok_btn.clicked.connect(self.apply)
        self.ok_btn.setEnabled(not self.readonly_reason)
        bar.addWidget(c)
        bar.addWidget(self.ok_btn)
        v.addLayout(bar)
        self.view: dict | None = None
        self.render()

    # 읽기
    def _pasted(self) -> None:
        self.sheets = None
        self.sheet_lab.hide()
        self.sheet_box.hide()
        self.set_rows(X.parse_rows(self.paste.toPlainText()), "붙여넣기")

    def set_rows(self, rows, name) -> None:
        self.st.off.clear()
        self.st.filt = ""
        MI.mi_set(self.st, rows, name)
        self.name_lab.setText(name if name != "붙여넣기" else "")
        self.render()

    def template(self) -> bool:
        return save_file(self, *MI.mi_template(self.kind), notify=self.notify)

    # 바꾸기
    def _mapped(self, k: str) -> None:
        i = self.combos[k].currentData()
        if i is None:
            self.st.map.pop(k, None)
        else:
            self.st.map[k] = i
        self.render()

    def _buy(self, on: bool) -> None:
        self.st.buy_only = on
        self.render()

    def set_filter(self, k: str) -> None:
        self.st.filt = k
        self.render()

    def off_all(self, on: bool) -> None:
        MI.mi_off_all(self.db, self.st, on)
        self.render()

    def set_off(self, key: str, off: bool) -> None:
        MI.mi_off(self.st, key, off)
        self.render()

    def _checked(self, it: QTableWidgetItem) -> None:
        if getattr(self, "_filling", False) or it.column() != 0:
            return
        key = it.data(Qt.UserRole)
        if key is not None:
            self.set_off(key, it.checkState() != Qt.Checked)

    # 그리기
    def render(self) -> None:
        st = self.st
        show = bool(st.rows)
        for w in (self.sec, self.grid_w, self.banner):
            w.setVisible(show)
        self.buy.setVisible(False)
        if not show:
            self.view = None
            self.chip_w.hide()
            self.table.hide()
            self.more.setText(st.msg)
            return
        v = self.view = MI.mi_view(self.db, st)
        self.sec.setText("<b>열 연결 확인</b> " + muted(v["sec"]))
        _fill_combos(self.combos, v["head"], st.map)
        self.buy.setVisible(v["buy"])
        self.buy.blockSignals(True)
        self.buy.setChecked(st.buy_only)
        self.buy.blockSignals(False)
        _banner(self.banner, v["ok"], v["lines"])
        t = v["table"]
        self.chip_w.setVisible(t is not None)
        self.table.setVisible(t is not None)
        if t is None:
            self.more.setText("")
            return
        for k, b in self.chips.items():
            c = next((x for x in t["chips"] if x[0] == k), None)
            b.setVisible(c is not None)
            if c:
                b.setText(f"{c[1]} {c[2]}")
                b.setChecked(c[3])
        self.all_box.setChecked(t["all"])
        self.offinfo.setText(t["offinfo"])
        self._fill_table(t)
        self.more.setText("\n".join(x for x in (t["more"], t["foot"]) if x))

    def _fill_table(self, t: dict) -> None:
        tb = self.table
        self._filling = True
        tb.clear()
        tb.setColumnCount(len(t["cols"]) + 2)
        tb.setHorizontalHeaderLabels(["", "상태"] + t["cols"])
        tb.setRowCount(len(t["rows"]))
        for r, row in enumerate(t["rows"]):
            ck = QTableWidgetItem()
            ck.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            ck.setCheckState(Qt.Unchecked if row["off"] else Qt.Checked)
            ck.setData(Qt.UserRole, row["key"])
            tb.setItem(r, 0, ck)
            tb.setItem(r, 1, _item(badge(row["badge"], row["cls"])))
            for c, cell in enumerate(row["cells"]):
                if cell["kind"] == "first":
                    h = escape(cell["text"])
                    if cell["sim"]:
                        h += f"<br><span style='color:{_WARN};font-size:12px'>{escape(cell['sim'])}</span>"
                    if cell["extra"]:
                        h += "<br>" + muted(cell["extra"])
                    it = _item(h)
                elif cell["kind"] == "diff":
                    it = _item(f"<span style='color:{T['sub2']}'><s>{escape(cell['o'])}</s> →</span> <b>{escape(cell['n'])}</b>")
                    it.setToolTip(cell["title"])
                elif cell["kind"] == "muted":
                    it = _item(muted(cell["text"], 13))
                else:
                    it = _item(escape(cell["text"]))
                if row["off"]:
                    it.setForeground(Qt.gray)
                tb.setItem(r, c + 2, it)
        _fit(tb, 280)
        self._filling = False

    # 등록
    def apply(self) -> bool:
        """v6 miApply — 부품에서 새 협력사가 있으면 먼저 저장하고, 모두 저장됐을 때만 부품을 저장."""
        if self.readonly_reason:
            QMessageBox.information(self, "보기 전용", self.readonly_reason)
            return False
        res = built_or_wait(self, self.db, "import", lambda: MI.mi_apply(self.db, self.st, self.now, self.ids), T_WAIT)
        if res is None:
            return False
        b = res.built
        if b.error:
            QMessageBox.information(self, "등록하지 않았습니다", b.error)
            return False
        ch = b.changes
        warns: list[str] = []
        if res.new_sups:
            first = [x for x in ch if (x[0], x[1]) in set(res.new_sups)]
            ok, err, w = save_changes(self.db, self.writer, first, main=res.new_sups)
            warns += w
            if not ok:
                QMessageBox.critical(self, "저장하지 못했습니다", err + "\n\n새 협력사를 다 저장하지 못해 부품은 등록하지 않았습니다. "
                                     "일부 협력사는 저장됐을 수 있어 창을 닫습니다. 다시 열어 결과를 확인하세요.")
                self.saved = True
                self.accept()
                return False
            ch = [x for x in ch if (x[0], x[1]) not in set(res.new_sups)]
        ok, err, w = save_changes(self.db, self.writer, ch)
        warns += w
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err + "\n\n일부 기록은 저장됐을 수 있어 창을 닫습니다. 다시 열어 결과를 확인하세요.")
            self.saved = True
            self.accept()
            return False
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        self.saved = True
        self.accept()
        return True


# ---- BOM 가져오기 (v6 openBomImport) ----
class BomImportDialog(_Base):
    def __init__(self, db: Db, writer=None, parent=None, notify=None, readonly_reason: str = ""):
        super().__init__(db, writer, parent, notify, readonly_reason)
        self.setWindowTitle("BOM 가져오기")
        fit_dialog(self, 1040, 820, "bom_imp")
        self.st = B.BiState()
        self.fname = ""
        self.sel = None
        self.now = None                    # 시험에서만
        v = QVBoxLayout(self)
        self._ro(v)
        v.addWidget(QLabel(B.IMPORT_HELP, objectName="muted", wordWrap=True))
        row = FlowRow()
        self.file_btn = QPushButton("파일 선택 (.xlsx / .csv)", objectName="primary")
        self.file_btn.clicked.connect(self.choose)
        row.addWidget(self.file_btn)
        self._sheet_box(row)
        self.name_lab = QLabel(objectName="muted")
        row.addWidget(self.name_lab)
        row.addStretch(1)
        v.addLayout(row)
        v.addWidget(QLabel(B.PASTE_NOTE, objectName="muted", wordWrap=True))
        self.paste = QPlainTextEdit()
        self.paste.setStyleSheet("font-family:Consolas,monospace;font-size:12px")
        self.paste.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.paste.setTabStopDistance(80)
        self.paste.setPlainText(B.BOM_HEAD + "\n")
        self.paste.setMinimumHeight(120)
        self.paste.textChanged.connect(self._pasted)
        v.addWidget(self.paste)
        sc = QScrollArea(widgetResizable=True)
        body = QWidget()
        self.bv = QVBoxLayout(body)
        self.sec = QLabel()
        self.bv.addWidget(self.sec)
        self.combos: dict[str, QComboBox] = {}
        self.grid_w = QWidget()
        g = _combo_grid(B.BOM_F, self.combos, 6, self._mapped)
        g.setContentsMargins(0, 0, 0, 0)
        self.grid_w.setLayout(g)
        self.bv.addWidget(self.grid_w)
        mrow = QHBoxLayout()
        mrow.addWidget(QLabel("등록 방식", objectName="muted"))
        self.mode = Combo()
        for k, lab in B.MODES:
            self.mode.addItem(lab, k)
        self.mode.currentIndexChanged.connect(self._mode)
        mrow.addWidget(self.mode, 1)
        self.mode_w = QWidget()
        self.mode_w.setLayout(mrow)
        mrow.setContentsMargins(0, 0, 0, 0)
        self.bv.addWidget(self.mode_w)
        self.banner = QLabel(wordWrap=True)
        self.banner.setTextFormat(Qt.RichText)
        self.bv.addWidget(self.banner)
        self.table = _table(8)
        self.table.setMinimumHeight(200)
        self.bv.addWidget(self.table, 1)
        self.more = QLabel(objectName="muted")
        self.bv.addWidget(self.more)
        sc.setWidget(body)
        v.addWidget(sc, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        c = QPushButton("취소")
        c.clicked.connect(self.reject)
        self.ok_btn = QPushButton("등록", objectName="primary")
        self.ok_btn.clicked.connect(self.apply)
        self.ok_btn.setEnabled(not self.readonly_reason)
        bar.addWidget(c)
        bar.addWidget(self.ok_btn)
        v.addLayout(bar)
        self.loaded = False
        self.render()
        self.paste.setFocus()
        cur = self.paste.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.paste.setTextCursor(cur)

    def _pasted(self) -> None:
        self.sheets = None
        self.sheet_lab.hide()
        self.sheet_box.hide()
        self.set_rows(X.parse_rows(self.paste.toPlainText()), "붙여넣기")

    def set_rows(self, rows, name) -> None:
        B.bi_set(self.st, rows, name)
        self.loaded = True
        self.name_lab.setText(name if name != "붙여넣기" else "")
        self.render()

    def _mapped(self, k: str) -> None:
        i = self.combos[k].currentData()
        if i is None:
            self.st.map.pop(k, None)
        else:
            self.st.map[k] = i
        self.render()

    def _mode(self, _i) -> None:
        self.st.mode = self.mode.currentData()

    def render(self) -> None:
        st = self.st
        show = bool(st.rows)
        for w in (self.sec, self.grid_w, self.mode_w, self.banner, self.table):
            w.setVisible(show)
        if not show:
            self.more.setText(st.msg if self.loaded else "")
            return
        v = B.bi_view(st)
        self.sec.setText("<b>열 연결 확인</b> " + muted(v["sec"]))
        _fill_combos(self.combos, v["head"], st.map)
        self.mode.blockSignals(True)
        self.mode.setCurrentIndex(max(0, self.mode.findData(st.mode)))
        self.mode.blockSignals(False)
        _banner(self.banner, v["ok"], v["lines"])
        t = self.table
        t.clear()
        t.setHorizontalHeaderLabels(["제품", "레벨", "상위 품번", "품번", "품명", "유형", "조달", "U/S"])
        t.setRowCount(len(v["prev"]))
        for r, x in enumerate(v["prev"]):
            vals = [x["fgNo"], str(x["level"]), x["parentNo"], x["partNo"], x["partName"], x["type"], x["proc"], x["qty"]]
            for c, val in enumerate(vals):
                h = escape(val)
                if c == 1:
                    h = "&nbsp;" * (x["level"] * 2) + h
                t.setItem(r, c, _item(h, right=c == 7))
        t.setVisible(bool(v["prev"]))
        _fit(t)
        self.more.setText(v["more"])

    def apply(self) -> bool:
        if self.readonly_reason:
            QMessageBox.information(self, "보기 전용", self.readonly_reason)
            return False
        ch, msg, sel = again.build(self.db, self, "save", lambda: B.bi_apply(self.db, self.st, self.now))
        if not ch:
            QMessageBox.information(self, "등록하지 않았습니다", msg)
            return False
        ok, err, warns = save_changes(self.db, self.writer, ch)
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.sel = sel
        self.notify(" · ".join(x for x in (msg, *warns) if x))
        self.saved = True
        self.accept()
        return True


# ---- BOM 구성현황 카드 ----
class BomCard(QWidget):
    """v6 renderMaster 의 'BOM 구성현황' 카드."""

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.v = B.BomView()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        box, pv = panel()
        outer.addWidget(box)
        bar, bh = toolbar()
        bh.addWidget(QLabel(f"<b>{B.CARD_TITLE}</b> " + muted(B.CARD_SUB)))
        bh.addStretch(1)
        self.btn_x = QPushButton("엑셀 내보내기")
        self.btn_x.clicked.connect(lambda _=False: self.export())
        self.btn_clear = QPushButton("전체 삭제")
        self.btn_clear.clicked.connect(lambda _=False: self.clear())
        self.btn_imp = QPushButton("BOM 가져오기", objectName="primary")
        self.btn_imp.clicked.connect(lambda _=False: self.open_import())
        for b in (self.btn_x, self.btn_clear, self.btn_imp):
            bh.addWidget(b)
        pv.addWidget(bar)
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(12, 6, 12, 10)
        self.q = QLineEdit(placeholderText=B.SEARCH)
        self.q.textChanged.connect(self._q)
        bv.addWidget(self.q)
        self.help = QLabel(objectName="muted", wordWrap=True)
        self.help.setTextFormat(Qt.RichText)
        bv.addWidget(self.help)
        row = QHBoxLayout()
        self.left = _table(len(B.LEFT_HEAD))
        self.left.setHorizontalHeaderLabels(B.LEFT_HEAD)
        self.left.setMaximumWidth(460)
        self.left.cellClicked.connect(self._left_clicked)
        row.addWidget(self.left, 2)
        rv = QVBoxLayout()
        hr = QHBoxLayout()
        self.head = QLabel()
        self.head.setTextFormat(Qt.RichText)
        hr.addWidget(self.head, 1)
        self.fold_close = QPushButton("모두 접기")
        self.fold_close.clicked.connect(lambda _=False: self.fold(True))
        self.fold_open = QPushButton("모두 펼치기")
        self.fold_open.clicked.connect(lambda _=False: self.fold(False))
        hr.addWidget(self.fold_close)
        hr.addWidget(self.fold_open)
        rv.addLayout(hr)
        self.tree = _table(len(B.TREE_HEAD))
        self.tree.setHorizontalHeaderLabels(B.TREE_HEAD)
        self.tree.cellClicked.connect(self._tree_clicked)
        rv.addWidget(self.tree, 1)
        self.pick = QLabel(objectName="muted")
        rv.addWidget(self.pick, 0, Qt.AlignTop)
        rv.addStretch(0)                         # 고르기 전 (표가 숨음) 에도 안내 글은 위쪽에
        row.addLayout(rv, 3)
        self.body_w = QWidget()
        self.body_w.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        bv.addWidget(self.body_w, 1)
        bv.addStretch(0)                         # BOM 이 없으면 안내 글만 위쪽에
        pv.addWidget(body, 1)
        self.left_rows: list = []
        self.tree_rows: list = []

    @property
    def db(self) -> Db:
        return self.page.db

    def refresh(self) -> None:
        ix = B.bom_ix(self.db)
        has = bool(ix.by_fg)
        ro = self.page.ro
        self.btn_x.setVisible(has)
        self.btn_clear.setVisible(has)
        self.btn_clear.setEnabled(not ro)
        self.btn_imp.setEnabled(not ro)
        if ro:
            self.btn_imp.setToolTip("보기 전용 — " + ro)
        self.q.setVisible(has)
        t = B.bom_table(self.db, self.v)
        self.body_w.setVisible(t is not None)
        if t is None:
            self.help.setText(escape(B.EMPTY))
            return
        self.help.setText(escape(t["help"]))
        self._fill_left(t)
        self._fill_tree(t["tree"])

    def _q(self, s: str) -> None:
        self.v.q = s
        self.refresh()

    def _fill_left(self, t: dict) -> None:
        lt = self.left
        lt.clearSpans()
        lt.clearContents()
        self.left_rows = [x["f"] for x in t["left"]]
        lt.setRowCount(len(t["left"]) or 1)
        if not t["left"]:
            lt.setSpan(0, 0, 1, lt.columnCount())
            lt.setItem(0, 0, _item(muted(B.NO_HIT)))
            return
        for r, x in enumerate(t["left"]):
            if x["group"] is not None:
                lt.setItem(r, 0, _item(f"<b>{escape(x['group'])}</b>"))
                if x["span"] > 1:
                    lt.setSpan(r, 0, x["span"], 1)
            fg = f"<b>{escape(x['fg'])}</b>" if x["on"] else escape(x["fg"])
            vals = [fg, escape(x["name"]), escape(x["date"]), str(x["n"])]
            for c, val in enumerate(vals):
                it = _item(val, right=c == 3)
                if c == 1:
                    it.setToolTip(x["name"])
                lt.setItem(r, c + 1, it)
            if x["on"]:
                lt.selectRow(r)
        _fit(lt, 200)

    def _fill_tree(self, tr: dict | None) -> None:
        t = self.tree
        self.head.setVisible(tr is not None)
        self.tree.setVisible(tr is not None)
        self.pick.setVisible(tr is None)
        self.fold_close.setVisible(bool(tr and tr["fold"]))
        self.fold_open.setVisible(bool(tr and tr["fold"]))
        if tr is None:
            self.pick.setText(B.PICK)
            return
        h = f"<b>{escape(tr['fg'])}</b> {escape(tr['name'])}"
        if tr["model"]:
            h += " " + badge(tr["model"], "inf")
        if tr["type"]:
            h += " " + badge(tr["type"], "mut")
        self.head.setText(h + " " + muted(f"구성 {tr['n']}줄"))
        self.tree_rows = tr["rows"]
        t.clearContents()
        t.setRowCount(len(tr["rows"]))
        for r, x in enumerate(tr["rows"]):
            lv = B.lv_text(x["lv"])
            ind = "&nbsp;" * (int(x["lv"]) * 3 if x["lv"] == x["lv"] and x["lv"] < 40 else 0)
            tog = f"<a href='#'>{x['toggle']}</a> " if x["can"] else (x["toggle"] + " " if x["toggle"] else "")
            vals = [ind + tog + escape(lv), escape(x["type"]), escape(x["proc"]), escape(x["model"]), f"<b>{escape(x['partNo'])}</b>",
                    escape(x["name"]), escape(x["sup"]) if x["sup"] else muted("-"), escape(x["unit"]), escape(x["qty"])]
            for c, val in enumerate(vals):
                if x["hit"]:
                    val = f"<span style='background:{T['chg_bg']}'>{val}</span>"
                it = _item(val, right=c == 8)
                if c == 8 and x["title"]:
                    it.setToolTip(x["title"])
                if x["root"]:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                t.setItem(r, c, it)
        _fit(t, 260)

    def _left_clicked(self, r: int, c: int) -> None:
        if 0 <= r < len(self.left_rows):
            self.select(self.left_rows[r])

    def select(self, fg) -> None:
        """v6 bomSelect."""
        self.v.sel = fg
        self.refresh()

    def _tree_clicked(self, r: int, c: int) -> None:
        if c == 0 and 0 <= r < len(self.tree_rows) and self.tree_rows[r]["can"]:
            self.toggle(self.tree_rows[r]["seq"])

    def toggle(self, seq) -> None:
        B.bom_toggle(self.v, self.v.sel, seq)
        self.refresh()

    def fold(self, close: bool) -> None:
        B.bom_fold(self.db, self.v, self.v.sel, close)
        self.refresh()

    def go(self, pn) -> None:
        """v6 bomGo — 부품 표의 BOM 배지."""
        B.bom_go(self.v, pn)
        self.q.blockSignals(True)
        self.q.setText(self.v.q)
        self.q.blockSignals(False)
        self.refresh()

    def export(self) -> bool:
        return save_file(self, *B.export_bom(self.db), notify=self.page.note)

    def clear(self) -> bool:
        ro = self.page.ro
        if ro:
            QMessageBox.information(self, "보기 전용", ro)
            return False
        a = B.clear_ask(self.db)
        if not _confirm(self, a["title"], a["msg"], ok=a["ok"]):
            return False
        from ..undo import Track
        t = Track(self.db, self.page.writer)
        ok, err, warns = t.save(again.build(self.db, self, "clear", lambda: B.bom_clear(self.db)))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        t.offer("BOM 전체 삭제")                    # 10초 안에 되돌리기 (v6 offerUndo)
        self.page.note(" · ".join(x for x in ("BOM 전체 삭제", *warns) if x))
        self.page.refresh()
        return True

    def open_import(self) -> BomImportDialog:
        from .master import _show
        dlg = _show(BomImportDialog(self.db, self.page.writer, parent=self, notify=self.page.note, readonly_reason=self.page.readonly_reason), "bom")
        if dlg.saved:
            if dlg.sel is not None:
                self.v.sel = dlg.sel
            self.page.refresh()
        return dlg
