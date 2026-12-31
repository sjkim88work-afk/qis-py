"""협력사 인증 현황 — 기준정보의 세부 메뉴 (CertPanel) 와 협력사 하나의 인증을 적는 창 (CertDialog). 판정은 qis/domain/cert.py.

목록은 보완할 협력사 (만료 지남 · 만료일 없음 · 기록 없음) 부터 보인다. 줄을 두 번 누르면 그 협력사의 인증 창이 열린다.
"""
from __future__ import annotations

from html import escape

from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QVBoxLayout,
                               QWidget)

from ...domain import again
from ...domain import Db
from ...domain import cert as C
from ...write.attach import FileOps
from ..attach_box import AttachBox
from ..colfit import fit_columns
from ..dates import DateField
from ..fit import fit_dialog
from ..rich import badge, muted
from ..rowfit import fit_rows
from ..widgets import Combo, list_panel, toolbar
from .auditview import _put, _table
from .defect_form import save_changes

HEAD = ["협력사", "상태", "가진 인증", "만료일", "남은 날", "사본", "비고"]


def _ro_of(writer, readonly_reason: str) -> str:
    return readonly_reason or ("" if writer is not None else "이 DB 에는 저장할 수 없습니다")


class CertPanel(QWidget):
    """기준정보 › 인증 현황."""

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.q, self.view = "", ""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        box, pv = list_panel()
        outer.addWidget(box)
        bar, bh = toolbar()
        self.head = QLabel()
        bh.addWidget(self.head)
        self.status = Combo()
        for k, t in C.VIEWS:
            self.status.addItem(t, k)
        self.status.currentIndexChanged.connect(lambda _i: self._set_view(self.status.currentData() or ""))
        bh.addWidget(self.status)
        self.search = QLineEdit(placeholderText=C.SEARCH)
        self.search.setMinimumWidth(260)
        self.search.textChanged.connect(self._set_q)
        bh.addWidget(self.search)
        bh.addStretch(1)
        bh.addWidget(QLabel(muted(f"품질 인증 = ISO 9001 · IATF 16949 · 곧 만료 = {C.SOON_DAYS}일 안 · 줄을 두 번 누르면 인증을 적는 창이 열립니다")))
        pv.addWidget(bar)
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(12, 6, 12, 10)
        self.table = _table(HEAD)
        self.table.setObjectName("certs")
        self.table.cellDoubleClicked.connect(lambda r, _c: self.open_row(r))     # 줄은 두 번 눌러 엶 (모든 목록이 같음)
        self.table.cellActivated.connect(lambda r, _c: self.open_row(r))
        bv.addWidget(self.table, 1)
        self.empty = QLabel(objectName="muted")
        bv.addWidget(self.empty)
        pv.addWidget(body, 1)
        self.rows: list = []

    @property
    def db(self) -> Db:
        return self.host.db

    def _set_view(self, v: str) -> None:
        self.view = v
        self.refresh()

    def _set_q(self, t: str) -> None:
        self.q = t
        self.refresh()

    def refresh(self) -> None:
        db = self.db
        k = C.kpis(db)
        self.head.setText(f"<b>인증 현황 ({k['all']})</b> &nbsp; " + " ".join(
            badge(f"{lab} {k[key]}", cls) for key, lab, cls in (("gap", "보완 필요", "bad"), ("soon", "곧 만료", "warn"), ("ok", "유효", "ok"),
                                                                ("na", "대상 아님", "mut")) if k[key]))
        self.rows = C.rows(db, self.q, self.view)
        t = self.table
        t.setRowCount(0)
        t.setRowCount(len(self.rows))
        for i, (sp, st) in enumerate(self.rows):
            name = C.s(sp.get("name") or "")
            days = "" if st.days is None else f"D-{st.days}" if st.days >= 0 else f"D+{-st.days}"
            nd = len(C.docs(sp))
            note = C.na_reason(sp) or " · ".join(C.s(c.get("note") or "") for c in C.certs(sp) if c.get("note"))
            _put(t, i, [(name, f"<b>{escape(name)}</b>"), (st.t, badge(st.t, st.cls)), (C.have(sp), escape(C.have(sp)) or muted("-")),
                        (st.exp, escape(st.exp) or muted("-")), (days, escape(days) or muted("-")),
                        (str(nd), f"{nd}개" if nd else muted("-")), (note, escape(note))], key=sp.get("id"))
        t.setVisible(bool(self.rows))
        self.empty.setVisible(not self.rows)
        self.empty.setText("등록된 협력사가 없습니다." if not db.c["suppliers"] else "해당하는 협력사가 없습니다.")
        fit_columns(t, 6, ((0, 280), (2, 260)), ((6, 160),))
        fit_rows(t)

    def open_row(self, r: int) -> "CertDialog | None":
        if not 0 <= r < len(self.rows):
            return None
        return self.open(self.rows[r][0].get("id"))

    def open(self, sid: str) -> "CertDialog":
        dlg = CertDialog(self.db, self.host.writer, sid, parent=self, notify=self.host.note, readonly_reason=self.host.readonly_reason)
        if dlg.exec():
            self.host.refresh()
        return dlg


class CertDialog(QDialog):
    """협력사 하나의 인증 — 종류 · 인증번호 · 인증기관 · 만료일 · 비고, 인증서 사본 첨부, '인증 대상 아님' 과 그 사유."""

    COLS = ["인증 종류", "인증번호", "인증기관", "만료일", "비고", ""]

    def __init__(self, db: Db, writer, sid: str, parent=None, notify=None, readonly_reason: str = "", ids=None):
        super().__init__(parent)
        self.db, self.writer, self.sid, self.ids = db, writer, sid, ids
        self.notify = notify or (lambda m: None)
        self.ro = _ro_of(writer, readonly_reason)
        sp = db.by_id("suppliers", sid) or {}
        self.rs = C.open_rows(sp)
        self.setWindowTitle(f"협력사 인증 — {C.s(sp.get('name') or '')}")
        fit_dialog(self, 900, 600, "sup_cert")
        v = QVBoxLayout(self)
        if self.ro:
            v.addWidget(QLabel("보기 전용 — " + self.ro, objectName="muted", wordWrap=True))
        self.state = QLabel()
        v.addWidget(self.state)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.horizontalHeader().setStretchLastSection(False)
        v.addWidget(self.table, 1)
        h = QHBoxLayout()
        self.add_btn = QPushButton("+ 인증 추가")
        self.add_btn.clicked.connect(lambda _=False: self.add())
        h.addWidget(self.add_btn)
        h.addStretch(1)
        v.addLayout(h)
        v.addWidget(QLabel("<b>인증서 사본</b> " + muted("파일을 끌어다 놓거나 단추로 고릅니다 · 저장을 눌러야 저장됩니다")))
        self.docs = AttachBox(db, C.docs(sp), editable=not self.ro, mode="doc", add_label="+ 인증서 사본 첨부",
                              notify=lambda m: QMessageBox.information(self, "첨부", m))
        v.addWidget(self.docs)
        self.docs.changed.connect(lambda: self._head())
        self.na = QCheckBox("인증 대상 아님")
        self.na.setChecked(bool(C.na_reason(sp)))
        self.na_why = QLineEdit(C.na_reason(sp), placeholderText="사유 (예: 고객 지정 업체 — 고객 승인 2026-03)")
        self.na.toggled.connect(self._na)
        nh = QHBoxLayout()
        nh.addWidget(self.na)
        nh.addWidget(self.na_why, 1)
        v.addLayout(nh)
        v.addWidget(QLabel(C.NA_HELP, objectName="muted", wordWrap=True))
        bar = QHBoxLayout()
        bar.addStretch(1)
        c = QPushButton("취소")
        c.clicked.connect(self.reject)
        self.save_btn = QPushButton("저장", objectName="primary")
        self.save_btn.clicked.connect(lambda _=False: self.save())
        bar.addWidget(c)
        bar.addWidget(self.save_btn)
        v.addLayout(bar)
        for w in (self.add_btn, self.save_btn, self.na, self.na_why):
            w.setEnabled(not self.ro)
        self._na(self.na.isChecked())
        self.draw()

    def _na(self, on: bool) -> None:
        self.na_why.setEnabled(on and not self.ro)

    def _set(self, i: int, k: str, val: str) -> None:
        self.rs[i][k] = val
        self._head()

    def _head(self) -> None:
        docs = getattr(self, "docs", None)         # 붙인 사본도 지금 상태에 (사본이 없으면 '사본 없음')
        sp = {"certs": self.rs, "certNA": self.na_why.text() if self.na.isChecked() else "", "certDocs": docs.ids() if docs is not None else []}
        st = C.state(self.db, sp)
        self.state.setText("지금 상태: " + badge(st.t, st.cls) + (" " + muted(" · ".join(x for x in (st.kind, st.exp) if x)) if st.kind else ""))

    def draw(self) -> None:
        t = self.table
        t.setRowCount(0)
        t.setRowCount(len(self.rs))
        for i, r in enumerate(self.rs):
            kind = Combo(editable=True)                      # 목록에 없는 인증은 직접 적음
            kinds = C.KINDS + ([r["kind"]] if r["kind"] and r["kind"] not in C.KINDS else [])
            kind.addItems(kinds)
            kind.setCurrentText(r["kind"])
            kind.currentTextChanged.connect(lambda val, i=i: self._set(i, "kind", val))
            t.setCellWidget(i, 0, kind)
            for col, (k, ph, wd) in enumerate((("no", "인증번호", 150), ("org", "예: DNV, TÜV, KFQ", 150)), start=1):
                e = QLineEdit(r[k], placeholderText=ph)
                e.setMinimumWidth(wd)
                e.textEdited.connect(lambda val, i=i, k=k: self._set(i, k, val))
                t.setCellWidget(i, col, e)
            d = DateField(r["exp"])
            d.dateChanged.connect(lambda _d, i=i, w=d: self._set(i, "exp", w.iso()))
            t.setCellWidget(i, 3, d)
            n = QLineEdit(r["note"], placeholderText="비고")
            n.setMinimumWidth(140)
            n.textEdited.connect(lambda val, i=i: self._set(i, "note", val))
            t.setCellWidget(i, 4, n)
            b = QPushButton("삭제")
            b.clicked.connect(lambda _=False, i=i: self.remove(i))
            t.setCellWidget(i, 5, b)
            for col in range(len(self.COLS)):
                t.cellWidget(i, col).setEnabled(not self.ro)
        t.resizeColumnsToContents()
        t.horizontalHeader().setStretchLastSection(False)
        self._head()

    def add(self) -> int:
        self.rs.append({"id": None, **C.blank()})
        self.draw()
        return len(self.rs) - 1

    def remove(self, i: int) -> None:
        del self.rs[i]
        self.draw()

    def save(self) -> bool:
        if self.ro:
            QMessageBox.information(self, "보기 전용", self.ro)
            return False
        na = C.js_trim(self.na_why.text()) if self.na.isChecked() else ""
        if self.na.isChecked() and not na:
            QMessageBox.information(self, "저장하지 않았습니다", "인증 대상이 아닌 사유를 적으세요")
            self.na_why.setFocus()
            return False
        blank = [r for r in self.rs if not C.used(r)]
        if blank and not na:
            QMessageBox.information(self, "저장하지 않았습니다", "인증번호 · 인증기관 · 만료일 중 하나는 적으세요 (빈 줄은 삭제)")
            return False
        b = again.build(self.db, self, "save", lambda: C.save(self.db, self.sid, self.rs, na, ids=self.ids, files=self.docs.ids()))
        if b.error:
            QMessageBox.information(self, "저장하지 않았습니다", b.error)
            return False
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("suppliers", self.sid),
                                      files=FileOps(put=self.docs.new_recs(), drop=list(self.docs.removed)))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        self.accept()
        return True
