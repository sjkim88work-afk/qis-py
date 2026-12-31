"""입고 가져오기 · 직접 입력 창 (6단계-다2) — v6.1 openRcvLineImport · openRcvImport · editReceipts.

- 입고 내역 가져오기 (MES 거래명세서): 파일 (.xlsx · .csv) 또는 붙여넣기 → 열 연결 (틀린 열만 바꿈) → 안내 · 미리보기 12줄 → '등록' 한 번.
- 월별 입고수량 가져오기: 월이 없을 때의 월 · 연도 · 덮어쓰기 / 더하기 · 미등록 협력사 추가 → 파일 · 붙여넣기 → 열 연결 → 미리보기 →
  'N건 반영' (덮어쓰는 달이 있으면 묻고) 한 번. '양식 내려받기' 는 xlsx.
- 직접 입력 · 수정: 대상월의 협력사별 입고수량 (입고 내역이 있는 달은 내역 합계 — 고칠 수 없음). 칸을 비우면 묻고 지움.
파일을 읽지 못하면 (망가진 파일 · 너무 큰 파일 · 허용하지 않는 XML) 안내만 하고 아무것도 쓰지 않음. 저장은 한 묶음 (Writer.sync 한 번).
글 · 숫자 · 상태는 qis/domain/rcv.py (v6.1 과 같음 — tests/test_rcv_golden.py).
"""
from __future__ import annotations

import os
import re
from collections.abc import Callable
from html import escape

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import rcv as R
from ...domain import xlsx as X
from ..fit import fit_dialog
from ..flow import FlowRow
from ..rich import badge, muted
from ..theme import T
from .defect_form import built_or_wait, save_changes
from .issue_form import _confirm
from .sup import _fit, _item, _table
from ..gone import gone
from ..widgets import Combo

UI_FILE: dict[str, Callable] = {}     # 시험에서 파일 고르기를 바꿔 끼움: 'open'() → 경로 | None · 'save'(이름) → 경로 | None
# 기준정보 · 입고 가져오기는 모두 한 가지 일로 봄 — 어느 것이든 협력사를 새로 만들 수 있어 두 곳이 생길 수 있음
T_WAIT = ("앞서 보낸 가져오기 · 입고수량이 저장됐는지 아직 확인하지 못했습니다 — 두 번 들어가지 않도록 이번에는 저장하지 않았습니다.\n"
          "열린 창을 모두 닫고 목록이 새로 고쳐지면, 들어갔는지 확인한 뒤 다시 하세요.")
_MONTH = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")


def pick_file(parent) -> str | None:
    if "open" in UI_FILE:
        return UI_FILE["open"]()
    p, _ = QFileDialog.getOpenFileName(parent, "파일 선택", "", "엑셀 · CSV (*.xlsx *.csv *.txt);;모든 파일 (*)")
    return p or None


def ask_save(parent, name: str) -> str | None:
    if "save" in UI_FILE:
        return UI_FILE["save"](name)
    p, _ = QFileDialog.getSaveFileName(parent, "엑셀로 저장", name, "엑셀 (*.xlsx)")
    return p or None


def save_file(parent, name: str, data: bytes, notify=None) -> bool:
    """내보내기 — 저장할 곳을 묻고 xlsx 를 씀 (qis.db 는 건드리지 않음)."""
    p = ask_save(parent, name)
    if not p:
        return False
    try:
        with open(p, "wb") as f:
            f.write(data)
    except OSError as e:
        QMessageBox.critical(parent, "저장하지 못했습니다", str(e))
        return False
    if notify:
        notify(f"{os.path.basename(p)} 저장됨")
    return True


def read_path(path: str):
    """파일을 읽어 (시트들 | None, 행 | None). 크기를 먼저 보고 너무 크면 읽지 않음. 오류는 XlsxError."""
    try:
        if os.path.getsize(path) > X.MAX_FILE:
            raise X.XlsxError(f"파일이 너무 큽니다 ({X.MAX_FILE // (1024 * 1024)}MB 까지)")
        with open(path, "rb") as f:
            buf = f.read(X.MAX_FILE + 1)
    except OSError as e:
        raise X.XlsxError(str(e)) from None
    return X.read_file(os.path.basename(path), buf)


def _num_edit(v: str = "") -> QLineEdit:
    e = QLineEdit(v)
    e.setValidator(QRegularExpressionValidator(QRegularExpression(r"-?([0-9]*\.?[0-9]*)([eE][+-]?[0-9]*)?")))
    e.setAlignment(Qt.AlignRight)
    e.setFixedWidth(140)
    return e


def _month_edit(v: str) -> QLineEdit:
    e = QLineEdit(v, placeholderText="YYYY-MM")
    e.setValidator(QRegularExpressionValidator(QRegularExpression(r"[0-9]{0,4}(-[0-9]{0,2})?")))
    e.setFixedWidth(100)
    return e


def _month(e: QLineEdit) -> str:
    t = e.text().strip()
    return t if _MONTH.match(t) else ""


T_MANY = "서버에는 한 번에 1,000건까지 저장할 수 있습니다. 그보다 많으면 파일을 나눠서 가져오세요."


class _Base(QDialog):
    def __init__(self, db: Db, writer, parent, notify, readonly_reason: str):
        super().__init__(parent)
        self.db, self.writer = db, writer
        self.notify = notify or (lambda m: None)
        self.readonly_reason = readonly_reason or ("" if writer is not None else "이 DB 에는 저장할 수 없습니다")
        self.saved = False
        self.sheets: dict | None = None
        self.cur = ""
        self.msg = ""

    def _ro(self, v: QVBoxLayout, many: bool = False) -> None:
        """many: 여러 건을 한 번에 등록하는 창."""
        if many and hasattr(self.writer, "client"):
            v.addWidget(QLabel(T_MANY, objectName="attachWarn", wordWrap=True))
        if self.readonly_reason:
            v.addWidget(QLabel("보기 전용 — " + self.readonly_reason, objectName="muted", wordWrap=True))

    def _save(self, b) -> bool:
        if b is None:
            return False
        if b.error:
            QMessageBox.information(self, "저장하지 않았습니다", b.error)
            return False
        if self.readonly_reason:
            QMessageBox.information(self, "보기 전용", self.readonly_reason)
            return False
        ok, err, warns = save_changes(self.db, self.writer, b.changes)
        if not ok:
            # 묶음의 일부는 저장됐을 수 있음 (기록마다 결과) — 미리보기를 그대로 두면 '더하기' 로 다시 눌렀을 때 저장된 달에 또 더해짐.
            # 창을 닫아 다음에 열 때 저장된 내용으로 다시 읽게 함.
            QMessageBox.critical(self, "저장하지 못했습니다", err + "\n\n일부 기록은 저장됐을 수 있어 창을 닫습니다. 다시 열어 결과를 확인하세요.")
            self.saved = True
            self.accept()
            return False
        self.notify(" · ".join(x for x in (b.message or b.offer, *warns) if x))
        self.saved = True
        self.accept()
        return True

    def _sheet_box(self, row: QHBoxLayout | FlowRow) -> None:
        self.sheet_lab = QLabel("시트")
        self.sheet_box = Combo()
        self.sheet_box.currentIndexChanged.connect(self._sheet)
        row.addWidget(self.sheet_lab)
        row.addWidget(self.sheet_box)
        self.sheet_lab.hide()
        self.sheet_box.hide()

    def load_path(self, path: str) -> bool:
        """파일 하나를 읽어 시트 상자를 채우고 set_rows (v6 sheetFile). 못 읽으면 안내만."""
        try:
            sh, rows = read_path(path)
        except X.XlsxError as e:
            self.msg = "파일 읽기 실패: " + str(e)
            self.notify(self.msg)
            QMessageBox.warning(self, "파일 읽기 실패", str(e))
            return False
        name = os.path.basename(path)
        self.fname = name
        self.sheet_box.blockSignals(True)
        self.sheet_box.clear()
        if sh is not None:
            self.sheets, self.cur = sh, X.first_sheet(sh)
            names = list(sh)
            for n in names:
                self.sheet_box.addItem(n, n)
            self.sheet_box.setCurrentIndex(names.index(self.cur))
            self.sheet_lab.setVisible(len(names) > 1)
            self.sheet_box.setVisible(len(names) > 1)
            rows = sh[self.cur]
        else:
            self.sheets = None
            self.sheet_lab.hide()
            self.sheet_box.hide()
        self.sheet_box.blockSignals(False)
        self.set_rows(rows, name)
        return True

    def _sheet(self, _i) -> None:
        n = self.sheet_box.currentData()
        if self.sheets and n in self.sheets:
            self.set_rows(self.sheets[n], self.fname)

    def choose(self) -> None:
        p = pick_file(self)
        if p:
            self.load_path(p)

    def set_rows(self, rows, name) -> None:          # 자식이 채움
        raise NotImplementedError


# ---- 입고 내역 가져오기 ----
class RlImportDialog(_Base):
    def __init__(self, db: Db, writer=None, parent=None, notify=None, readonly_reason: str = ""):
        super().__init__(db, writer, parent, notify, readonly_reason)
        self.setWindowTitle("입고 내역 가져오기 (MES 거래명세서현황)")
        fit_dialog(self, 1040, 820, "rcv_lines")
        self.st = R.RlState()
        v = QVBoxLayout(self)
        self._ro(v, many=True)
        v.addWidget(QLabel(R.RL_HELP, objectName="muted", wordWrap=True))
        row = FlowRow()
        self.file_btn = QPushButton("파일 선택 (.xlsx / .csv)", objectName="primary")
        self.file_btn.clicked.connect(self.choose)
        row.addWidget(self.file_btn)
        self._sheet_box(row)
        self.add_sup = QCheckBox("기준정보에 없는 협력사는 새로 추가")
        self.add_sup.toggled.connect(self._add_sup)
        row.addWidget(self.add_sup)
        row.addStretch(1)
        v.addLayout(row)
        self.paste = QPlainTextEdit()
        self.paste.setPlainText(R.RCV_HEAD + "\n")
        self.paste.setStyleSheet("font-family:Consolas,monospace;font-size:12px")
        self.paste.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.paste.setMinimumHeight(110)
        self.paste.textChanged.connect(self._pasted)
        v.addWidget(self.paste)
        sc = QScrollArea(widgetResizable=True)
        body = QWidget()
        self.bv = QVBoxLayout(body)
        self.sec = QLabel()
        self.bv.addWidget(self.sec)
        self.grid = QGridLayout()
        self.bv.addLayout(self.grid)
        self.combos: dict[str, QComboBox] = {}
        for i, (k, lab, req) in enumerate(R.RL_F):
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.addWidget(QLabel(lab + (" *" if req else ""), objectName="muted"))
            cb = Combo()
            cb.currentIndexChanged.connect(lambda _i, k=k: self._mapped(k))
            bl.addWidget(cb)
            self.combos[k] = cb
            self.grid.addWidget(box, i // 6, i % 6)
        self.banner = QLabel(wordWrap=True)
        self.banner.setTextFormat(Qt.RichText)
        self.bv.addWidget(self.banner)
        self.table = _table(1)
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
        self.render()

    def _pasted(self) -> None:
        self.sheets = None
        self.sheet_lab.hide()
        self.sheet_box.hide()
        self.set_rows(X.parse_rows(self.paste.toPlainText()), "붙여넣기")

    def set_rows(self, rows, name) -> None:
        R.rl_set(self.st, rows, name)
        self.loaded = True
        self.render()

    def _add_sup(self, on: bool) -> None:
        self.st.add_sup = on
        self.render()

    def _mapped(self, k: str) -> None:
        if getattr(self, "_filling", False):
            return
        i = self.combos[k].currentData()
        if i is None:
            self.st.map.pop(k, None)
        else:
            self.st.map[k] = i
        self.render()

    def render(self) -> None:
        st = self.st
        show = bool(st.rows)
        for w in (self.sec, self.banner, self.table):
            w.setVisible(show)
        for cb in self.combos.values():
            cb.parentWidget().setVisible(show)
        if not show:
            self.more.setText(R.RL_EMPTY if getattr(self, "loaded", False) else "")
            return
        v = R.rl_view(self.db, st)
        sub = f"{escape(v['name'])} · 제목행 {v['hdr'] + 1}번째 줄 · 틀린 열만 바꾸세요"
        self.sec.setText("<b>열 연결 확인</b> " + muted(sub))
        self._filling = True
        for k, cb in self.combos.items():
            cb.clear()
            cb.addItem("(없음)", None)
            for i, h in enumerate(v["head"]):
                cb.addItem(h, i)
            i = st.map.get(k)
            cb.setCurrentIndex(i + 1 if i is not None and 0 <= i < len(v["head"]) else 0)
        self._filling = False
        lines = [escape(x) for x in v["lines"]]
        bg = T["info_bg"] if v["ok"] else T["red_bg2"]
        self.banner.setText(f"<div style='background:{bg};padding:6px'>{'<br>'.join(lines)}</div>")
        t = self.table
        t.clear()
        t.setColumnCount(len(v["cols"]) + 1)
        t.setHorizontalHeaderLabels(["상태"] + v["cols"])
        t.setRowCount(len(v["rows"]))
        for r, row in enumerate(v["rows"]):
            t.setItem(r, 0, _item(badge(row["st"], row["cls"])))
            for c, (txt, cls) in enumerate(row["cells"]):
                f = [f for f, lab, _ in R.RL_F if lab == v["cols"][c]][0]
                h = badge(txt, cls) if f == "verdict" else (f"<span style='color:{T['red']}'>{escape(txt)}</span>" if cls == "bad" else escape(txt))
                t.setItem(r, c + 1, _item(h, right=f == "qty"))
        t.setVisible(bool(v["rows"]))
        _fit(t)
        self.more.setText(v["more"])

    def apply(self) -> bool:
        return self._save(built_or_wait(self, self.db, "import", lambda: R.rl_apply(self.db, self.st), T_WAIT))


# ---- 월별 입고수량 가져오기 ----
class RiImportDialog(_Base):
    def __init__(self, db: Db, writer=None, parent=None, notify=None, readonly_reason: str = ""):
        super().__init__(db, writer, parent, notify, readonly_reason)
        self.setWindowTitle("월별 입고수량 가져오기")
        fit_dialog(self, 1040, 820, "rcv_month")
        self.st = R.ri_open(db)
        v = QVBoxLayout(self)
        self._ro(v, many=True)
        v.addWidget(QLabel(R.RI_HELP, objectName="muted", wordWrap=True))
        fg = FlowRow()
        fg.addWidget(QLabel("월이 없을 때 적용할 월"))
        self.def_month = _month_edit(self.st.def_month)
        self.def_month.textChanged.connect(self._opts)
        fg.addWidget(self.def_month)
        fg.addWidget(QLabel("‘1월’처럼 연도가 없는 열의 연도"))
        self.year = Combo()
        for y in R.ri_years(db):
            self.year.addItem(y, y)
        self.year.currentIndexChanged.connect(self._year)
        fg.addWidget(self.year)
        fg.addWidget(QLabel("이미 값이 있는 달"))
        self.mode = Combo()
        self.mode.addItem("파일 값으로 덮어쓰기", "replace")
        self.mode.addItem("기존 값에 더하기", "add")
        self.mode.currentIndexChanged.connect(self._opts)
        fg.addWidget(self.mode)
        self.add_sup = QCheckBox("미등록 협력사 자동 추가")
        self.add_sup.toggled.connect(self._opts)
        fg.addWidget(self.add_sup)
        fg.addStretch(1)
        v.addLayout(fg)
        row = FlowRow()
        self.file_btn = QPushButton("파일 선택 (.xlsx / .csv)", objectName="primary")
        self.file_btn.clicked.connect(self.choose)
        row.addWidget(self.file_btn)
        self.tpl_btn = QPushButton("양식 내려받기")
        self.tpl_btn.clicked.connect(lambda: save_file(self, *R.export_template(), notify=self.notify))
        row.addWidget(self.tpl_btn)
        self._sheet_box(row)
        self.name_lab = QLabel(objectName="muted")
        row.addWidget(self.name_lab)
        row.addStretch(1)
        v.addLayout(row)
        pr = QHBoxLayout()
        self.paste = QPlainTextEdit(placeholderText="또는 엑셀에서 복사해 붙여넣기 — 제목행 포함해서 Ctrl+V")
        self.paste.setMaximumHeight(90)
        pr.addWidget(self.paste, 1)
        self.paste_btn = QPushButton("붙여넣은 내용 읽기")
        self.paste_btn.clicked.connect(self.read_paste)
        pr.addWidget(self.paste_btn)
        v.addLayout(pr)
        self.sec = QLabel()
        v.addWidget(self.sec)
        self.map_row = FlowRow()
        mw = QWidget()
        mw.setLayout(self.map_row)
        v.addWidget(mw)
        self.badges = QLabel(wordWrap=True)
        v.addWidget(self.badges)
        self.table = _table(6)
        self.table.setHorizontalHeaderLabels(["협력사", "월", "파일 수량", "기존", "반영 후", "구분"])
        v.addWidget(self.table, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        c = QPushButton("취소")
        c.clicked.connect(self.reject)
        self.ok_btn = QPushButton("반영", objectName="primary")
        self.ok_btn.setEnabled(False)
        self.ok_btn.clicked.connect(self.commit)
        bar.addWidget(c)
        bar.addWidget(self.ok_btn)
        v.addLayout(bar)
        self.map_boxes: list[QComboBox] = []
        self.render_map()
        self.preview()

    def _sync(self) -> None:
        self.st.def_month = _month(self.def_month)
        self.st.mode = self.mode.currentData()
        self.st.add_sup = self.add_sup.isChecked()

    def _opts(self, *_a) -> None:
        self._sync()
        self.preview()

    def _year(self, _i) -> None:
        self.st.year = self.year.currentData()
        if self.st.rows:
            self.set_rows(self.st.rows, self.st.name)

    def read_paste(self) -> None:
        self.set_rows(X.parse_csv(self.paste.toPlainText()), "붙여넣기")

    def set_rows(self, rows, name) -> None:
        self._sync()
        if not R.ri_set(self.db, self.st, rows, name):
            self.notify(R.RI_FEW)
            QMessageBox.information(self, "가져오기", R.RI_FEW)
            return
        self.name_lab.setText(f"{name} · 데이터 {R.ri_data_rows(self.st)}행")
        self.render_map()
        self.preview()

    def render_map(self) -> None:
        while self.map_row.count():
            it = self.map_row.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                gone(w)
        self.map_boxes = []
        if not self.st.rows:
            self.sec.setText("")
            return
        self.sec.setText("<b>열 연결 확인</b> " + muted("가로형(월별 열)으로 인식했습니다" if R.ri_wide(self.st) else "자동 인식 결과 · 틀린 열만 바꾸세요"))
        for col in R.ri_columns(self.st):
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.addWidget(QLabel(escape(col["head"]), objectName="muted"))
            cb = Combo()
            cb.addItem("무시", "")
            for k, lab, _ in R.RCV_FIELDS:
                cb.addItem(lab, k)
            if col["extra"]:
                cb.addItem(col["extra"][1], col["extra"][0])
            cb.setCurrentIndex(max(0, cb.findData(col["value"])))
            cb.currentIndexChanged.connect(lambda _i, cb=cb, i=col["i"]: self._mapped(i, cb.currentData()))
            bl.addWidget(cb)
            self.map_row.addWidget(box)
            self.map_boxes.append(cb)

    def _mapped(self, i: int, k: str) -> None:
        self.st.map[i] = k
        self.preview()

    def preview(self) -> dict:
        p = R.ri_preview(self.db, self.st)
        self.pv = p
        t = self.table
        if p["msg"]:
            self.badges.setText(f"<div style='background:{T['red_bg2']};padding:6px'>{escape(p['msg'])}</div>")
            t.setRowCount(0)
        elif self.st.rows:
            self.badges.setText(" ".join(badge(x, c) for c, x in p["badges"]) + " " + muted(p["src"]))
            t.clearSpans()
            t.setRowCount(max(1, len(p["rows"])))
            if not p["rows"]:
                t.setSpan(0, 0, 1, 6)
                t.setItem(0, 0, _item(muted("반영할 데이터가 없습니다.")))
            for r, x in enumerate(p["rows"]):
                dim = (lambda h: f"<span style='color:{T['mute']}'>{h}</span>") if x["dim"] else (lambda h: h)
                vals = [escape(x["label"]), x["m"], x["qty"] + (" " + muted(f"({x['rows']}행 합산)", 11) if x["rows"] > 1 else ""), x["cur"],
                        f"<b>{x['after']}</b>", badge(x["st"], x["cls"])]
                for c, h in enumerate(vals):
                    t.setItem(r, c, _item(dim(h), right=c in (2, 3, 4)))
            _fit(t)
        else:
            self.badges.setText("")
            t.setRowCount(0)
        self.ok_btn.setText(p["button"])
        self.ok_btn.setEnabled(bool(p["n"]) and not p["msg"] and not self.readonly_reason)
        return p

    def commit(self) -> bool:
        if not self.st.built:
            return False
        q = R.ri_confirm(self.db, self.st)
        if q and not _confirm(self, q["title"], "\n".join(q["items"]), ok=q["ok"]):
            return False
        return self._save(built_or_wait(self, self.db, "import", lambda: R.ri_commit(self.db, self.st), T_WAIT))


# ---- 직접 입력 · 수정 ----
class ReceiptsDialog(_Base):
    def __init__(self, db: Db, writer=None, month: str = "", parent=None, notify=None, readonly_reason: str = ""):
        super().__init__(db, writer, parent, notify, readonly_reason)
        self.setWindowTitle("월별 입고수량")
        fit_dialog(self, 760, 720, "rcv_edit")
        v = QVBoxLayout(self)
        self._ro(v)
        top = FlowRow()
        top.addWidget(QLabel("<b>대상월</b>"))
        self.month = _month_edit("")
        self.month.editingFinished.connect(self._month_changed)
        top.addWidget(self.month)
        top.addWidget(QLabel("ERP 입고실적을 월별로 입력하면 PPM이 계산됩니다.", objectName="muted"))
        top.addStretch(1)
        v.addLayout(top)
        self.table = _table(3)
        self.table.setHorizontalHeaderLabels(["협력사", "품목", "입고수량"])
        v.addWidget(self.table, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        c = QPushButton("취소")
        c.clicked.connect(self.reject)
        self.ok_btn = QPushButton("저장", objectName="primary")
        self.ok_btn.clicked.connect(self.save)
        self.ok_btn.setEnabled(not self.readonly_reason)
        bar.addWidget(c)
        bar.addWidget(self.ok_btn)
        v.addLayout(bar)
        self.load(month)

    def load(self, month: str) -> None:
        f = R.receipts_form(self.db, month)
        self.cur_month = f["month"]
        self.month.setText(f["month"])
        self.edits: dict[str, QLineEdit] = {}
        self.first: dict[str, str] = {}
        t = self.table
        t.clearSpans()
        t.setRowCount(max(1, len(f["rows"])))
        if not f["rows"]:
            t.setSpan(0, 0, 1, 3)
            t.setItem(0, 0, _item(muted("협력사가 없습니다.")))
        for r, x in enumerate(f["rows"]):
            t.setItem(r, 0, _item(escape(x["name"])))
            t.setItem(r, 1, _item(muted(escape(x["items"]))))
            if x["lines"]:
                it = _item(f"{x['value']} {badge('내역', 'inf')}", right=True)
                it.setToolTip("입고 내역(거래명세서)으로 계산 — 협력사 품질 탭의 입고 내역에서 확인")
                t.setItem(r, 2, it)
                t.setCellWidget(r, 2, None)
            else:
                t.setItem(r, 2, _item(""))
                e = _num_edit(x["value"])
                self.edits[x["id"]] = e
                self.first[x["id"]] = x["value"]
                t.setCellWidget(r, 2, e)
        _fit(t)
        t.setColumnWidth(2, 160)

    def dirty(self) -> bool:
        return any(e.text() != self.first[k] for k, e in self.edits.items())

    def _month_changed(self) -> None:
        m = _month(self.month)
        if not m or m == self.cur_month:
            return
        if self.dirty() and not _confirm(self, "입력한 수량을 저장하지 않고 월을 바꿀까요?",
                                         f"{self.cur_month} 에 입력한 수량은 사라집니다. 먼저 저장하려면 취소 후 ‘저장’을 누르세요.", ok="월 변경"):
            self.month.setText(self.cur_month)
            return
        self.load(m)

    def values(self) -> dict:
        return {k: e.text() for k, e in self.edits.items()}

    def save(self) -> bool:
        m = _month(self.month)
        if not m:
            QMessageBox.information(self, "월별 입고수량", "대상월을 선택하세요")
            return False
        if m != self.cur_month:          # 월만 바꾸고 칸을 떠나지 않은 채 저장 — v6 처럼 그 달로 연 뒤 저장하게 함
            self._month_changed()
            return False
        vals = self.values()
        q = R.receipts_confirm(self.db, m, vals)
        if q and not _confirm(self, q["title"], "\n".join([q["msg"], *q["items"], q["note"]]), ok=q["ok"]):
            return False
        return self._save(built_or_wait(self, self.db, "import", lambda: R.save_receipts(self.db, m, vals), T_WAIT))


def run(dlg: QDialog) -> bool:
    dlg.exec()
    return bool(getattr(dlg, "saved", False))
