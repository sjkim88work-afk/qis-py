"""기준정보 (6단계-마1 · 마2) — v6.1 renderMaster · msSupTable · msPartTable · editSup · editPart · delSup · delPart · exportContactsCSV.

- 세부 메뉴 (협력사 · 부품 · BOM 구성현황) 에서 하나를 골라 화면 전체 높이로 봄. '부품 수' · BOM 배지를 누르면 그 세부 메뉴로 옮겨 감.
- 협력사: 검색 (코드 · 협력사명 · 약어 · 국가 · 품목 · 담당자) · 제목 줄 정렬 (다시 누르면 반대 — v6 msClick) · '부품 수' 를 누르면 그 협력사 부품만 ·
  '외 N명' 을 누르면 연락처 카드 · 수정 · 삭제 · '연락망 엑셀' · '+ 추가'.
- 부품: 검색 (번호 · 품명 · 차종 · 협력사, 띄어 쓴 말은 모두 들어간 것) · 협력사 · 차종 · BOM 있음/없음 · '필터 해제' · 정렬 · 수정 · 삭제 · '+ 추가'.
- 협력사 창: 칸 · 연락처 (★ 주담당 · 해제 · 복귀 · 삭제 · 이전 담당자 보기) · 담당자 교체 · 변경 사유 · 연락처 변경 이력.
- 부품 창: 품번 · 품명 · 차종 · 협력사 · 단가 · 통화 (원화 환산 안내) · 안전특성 · 정기검사 주기.
글 · 숫자 · 순서 · 저장 내용은 qis/domain/master.py 가 만든다 (v6.1 과 같음 — tests/test_master_golden.py).
엑셀 가져오기 (협력사 · 부품) · BOM 구성현황 카드 · BOM 가져오기는 qis/ui/pages/master_imp.py (6단계-마2). 부품 표의 BOM 배지를 누르면 그 품번으로 BOM 을 찾음.
"""
from __future__ import annotations

import copy
from collections.abc import Callable
from html import escape

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QCompleter, QDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QScrollArea, QStackedWidget, QTableWidget, QVBoxLayout,
                               QWidget)

from ...domain import again
from ...domain import Db
from ...domain import master as M
from ..fit import fit_dialog
from ..flow import FlowRow
from .. import lazycells
from ..rich import badge, muted
from ..undo import Track
from ..widgets import Combo, grow_text, list_panel, page, segment, toolbar, NoteLabel
from ..theme import T
from .defect_form import save_changes
from .issue_form import UI_ASK, _confirm
from .sup import _arrow, _fit, _item, _table

UI_DLG: dict[str, Callable] = {}     # 시험에서 창을 띄우기 전에 손댐: 'sup' · 'part' · 'imp' (가져오기) · 'bom' (BOM 가져오기)
_NUM_RX = QRegularExpression(r"^-?([0-9]+\.?[0-9]*|\.[0-9]+)?([eE][+-]?[0-9]*)?$")


def _ask_body(a: dict) -> str:
    return "\n".join(x for x in (a.get("msg", ""), "\n".join("· " + i for i in a.get("items", [])), a.get("note", "")) if x)


def _ro_of(writer, readonly_reason: str) -> str:
    return readonly_reason or ("" if writer is not None else "이 DB 에는 저장할 수 없습니다")


def _show(dlg: QDialog, kind: str) -> QDialog:
    if kind in UI_DLG:
        UI_DLG[kind](dlg)
    dlg.exec()
    return dlg


# ---- 협력사 창 (v6 editSup) ----
class SupDialog(QDialog):
    def __init__(self, db: Db, writer, sid=None, parent=None, notify=None, readonly_reason: str = "", ids=None):
        super().__init__(parent)
        self.db, self.writer, self.ids = db, writer, ids
        self._new_id: str | None = None     # 저장되지 못한 뒤 다시 저장할 때 같은 id 로 — 두 건이 생기지 않게
        self.notify = notify or (lambda m: None)
        self.ro = _ro_of(writer, readonly_reason)
        self.saved = False
        self.saved_id = None
        self.f = M.open_sup(db, sid, ids)
        self.start = self._state()
        self.setWindowTitle(self.f.title)
        fit_dialog(self, 1080, 760, "master_sup")
        outer = QVBoxLayout(self)
        sc = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        body = QWidget()
        v = QVBoxLayout(body)
        sc.setWidget(body)
        outer.addWidget(sc, 1)
        if self.ro:
            v.addWidget(QLabel("보기 전용 — " + self.ro, objectName="muted", wordWrap=True))
        g = QGridLayout()
        self.ed: dict[str, QLineEdit] = {}
        for k, lab, r, c, span, ph in (("code", "코드", 0, 0, 1, ""), ("name", "협력사명 *", 0, 1, 1, ""), ("short", "약어", 0, 2, 1, "예: EMK"),
                                       ("country", "국가", 1, 0, 1, "예: KR, CN, DE"), ("address", "주소", 2, 0, 3, ""), ("items", "주요 품목", 3, 0, 3, "")):
            e = QLineEdit(self.f.vals[k], placeholderText=ph)
            self.ed[k] = e
            g.addWidget(self._lab(lab, e), r, c, 1, span)
        comp = QCompleter([f"{k}" for k in M.COUNTRY])
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        self.ed["country"].setCompleter(comp)
        self.ed["country"].setToolTip(" · ".join(f"{k} {n}" for k, n in M.COUNTRY.items()))
        self.ed["country"].textEdited.connect(self._country)
        self.region = Combo()
        rv = self.f.vals["region"]
        for x in M.REGIONS + ([rv] if rv and rv not in M.REGIONS else []):     # v6 opts — 목록에 없는 값도 보임
            self.region.addItem(x)
        self.region.setCurrentText(rv)
        self.region.activated.connect(lambda _i: setattr(self.f, "region_touched", True))
        g.addWidget(self._lab("국내 · 국외", self.region), 1, 1)
        self.note_ed = QPlainTextEdit(self.f.vals["note"])
        grow_text(self.note_ed, 64)          # 글에 맞춰 자람 (마감 2)
        g.addWidget(self._lab("메모", self.note_ed), 4, 0, 1, 3)
        v.addLayout(g)
        # 연락처
        sec = QHBoxLayout()
        sec.addWidget(QLabel("<b>연락처</b> " + muted("★ = 주담당 (목록·출력물에 대표로 표시)")))
        sec.addStretch(1)
        self.add_btn = QPushButton("+ 연락처 추가")
        self.add_btn.clicked.connect(lambda _=False: self.add_contact())
        self.rp_btn = QPushButton("담당자 교체")
        self.rp_btn.clicked.connect(lambda _=False: self.open_replace())
        sec.addWidget(self.add_btn)
        sec.addWidget(self.rp_btn)
        v.addLayout(sec)
        self.ct = _table(9)
        self.ct.setHorizontalHeaderLabels(["★", "역할", "이름", "부서/직급", "전화", "휴대폰", "이메일", "비고", ""])
        self.ct.setSelectionMode(QTableWidget.NoSelection)
        v.addWidget(self.ct)
        self.ina_btn = QPushButton(flat=True)
        self.ina_btn.setStyleSheet("text-align:left")
        self.ina_btn.clicked.connect(self._toggle_inactive)
        v.addWidget(self.ina_btn)
        self.rp_box = self._replace_box()
        v.addWidget(self.rp_box)
        self.reason = QLineEdit(placeholderText="예: 품질팀 인사이동, 전화번호 변경 통보(10/24)")
        v.addWidget(self._lab("변경 사유 / 메모 (이력에 함께 기록)", self.reason))
        self.log = None
        if sid:
            v.addWidget(QLabel(f"<b>연락처 변경 이력 ({len(self.f.log)})</b>"))
            if self.f.log:
                self.log = _table(4)
                self.log.setHorizontalHeaderLabels(["적용일", "내용", "사유", "기록 시각"])
                self.log.setRowCount(len(self.f.log))
                for r, row in enumerate(self.f.log):
                    for k, val in enumerate(row):
                        self.log.setItem(r, k, _item(muted(val) if k == 3 else escape(val).replace("\n", "<br>")))
                _fit(self.log, 520)
                self.log.setMaximumHeight(220)
                v.addWidget(self.log)
            else:
                v.addWidget(QLabel(M.LOG_EMPTY, objectName="muted", wordWrap=True))
        v.addStretch(1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        c = QPushButton("취소")
        c.clicked.connect(self.reject)
        self.save_btn = QPushButton("저장", objectName="primary")
        self.save_btn.clicked.connect(lambda _=False: self.save())
        self.save_btn.setEnabled(not self.ro)
        bar.addWidget(c)
        bar.addWidget(self.save_btn)
        outer.addLayout(bar)
        self.render_contacts()

    @staticmethod
    def _lab(text: str, w: QWidget) -> QWidget:
        box = QWidget()
        lv = QVBoxLayout(box)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(2)
        lv.addWidget(QLabel(text, objectName="muted"))
        lv.addWidget(w)
        return box

    def _country(self, t: str) -> None:
        if not self.f.region_touched:
            self.region.setCurrentText(M.country_region(t))

    # ---- 연락처 표 (v6 renderContacts) ----
    def render_contacts(self) -> None:
        cv = M.contact_view(self.f)
        shown = cv["inactive"] if cv["show"] else []
        base = 0 if cv["active"] else 1                    # 지금 담당자가 없으면 첫 줄은 '등록된 연락처가 없습니다.'
        self.ct.clearSpans()
        self.ct.setRowCount(0)
        self.ct.setRowCount(base + len(cv["active"]) + len(shown))
        self.grp = QButtonGroup(self)
        if base:
            self.ct.setSpan(0, 0, 1, 9)
            self.ct.setItem(0, 0, _item(muted(M.CT_EMPTY)))
        for r, (i, c) in enumerate(cv["active"] + shown):
            self._contact_row(base + r, i, c)
        n = len(cv["inactive"])
        self.ina_btn.setVisible(bool(n))
        self.ina_btn.setText(f"{'▾' if cv['show'] else '▸'} 이전 담당자 {n}명 {'숨기기' if cv['show'] else '보기'}")
        self.ct.resizeColumnsToContents()
        self.ct.setFixedHeight(min(420, 36 + 38 * max(1, self.ct.rowCount())))

    def _contact_row(self, r: int, i: int, c: dict) -> None:
        act = c.get("active") is not False
        if act:
            rb = QRadioButton(toolTip="주담당")
            rb.setChecked(bool(M.truthy(c.get("primary"))))
            self.grp.addButton(rb)
            rb.toggled.connect(lambda on, i=i: on and self.set_primary(i))
            self.ct.setCellWidget(r, 0, self._center(rb))
        else:
            self.ct.setCellWidget(r, 0, QWidget())
        role = Combo()
        rv = c.get("role")
        roles = M.ROLES + ([M._js(rv)] if M.truthy(rv) and rv not in M.ROLES else [])
        role.addItems(roles)
        role.setCurrentIndex(roles.index(rv) if rv in roles else 0)
        role.activated.connect(lambda _k, i=i, w=role: self._set(i, "role", w.currentText()))
        self.ct.setCellWidget(r, 1, role)
        for col, (k, ph, wd) in enumerate((("name", "이름 *", 76), ("dept", "부서/직급", 86), ("phone", "전화", 104), ("mobile", "휴대폰", 108),
                                           ("email", "이메일", 140), ("note", "비고", 80)), start=2):
            e = QLineEdit(M._t(c.get(k)), placeholderText=ph)
            e.setMinimumWidth(wd)
            e.textEdited.connect(lambda t, i=i, k=k: self._set(i, k, t))
            self.ct.setCellWidget(r, col, e)
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(2, 0, 2, 0)
        if act:
            b = QPushButton("해제", toolTip="퇴사·담당 해제 (이력 보존)")
            b.clicked.connect(lambda _=False, i=i: self.deactivate(i))
            h.addWidget(b)
        else:
            h.addWidget(QLabel(badge(f"{M._t(c.get('until'))} 종료", "mut")))
            b = QPushButton("복귀")
            b.clicked.connect(lambda _=False, i=i: self.reactivate(i))
            h.addWidget(b)
        d = QPushButton("삭제", toolTip="잘못 입력한 경우에만 삭제")
        d.clicked.connect(lambda _=False, i=i: self.remove_contact(i))
        h.addWidget(d)
        self.ct.setCellWidget(r, 8, box)
        if not act:
            for k in range(9):
                w = self.ct.cellWidget(r, k)
                if w is not None and k != 8:
                    w.setStyleSheet(f"color:{T['mute']}")

    @staticmethod
    def _center(w: QWidget) -> QWidget:
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(w, 0, Qt.AlignCenter)
        return box

    def _set(self, i: int, k: str, v: str) -> None:
        self.f.contacts[i][k] = v

    def _toggle_inactive(self) -> None:
        self.f.show_inactive = not self.f.show_inactive
        self.render_contacts()

    def add_contact(self) -> int:
        i = M.add_contact(self.db, self.f, self.ids)
        self.render_contacts()
        return i

    def set_primary(self, i: int) -> None:
        M.set_primary(self.f, i)

    def deactivate(self, i: int) -> bool:
        a = M.deactivate_ask(self.f, i)
        if not _confirm(self, a["title"], a["msg"], ok=a["ok"]):
            return False
        M.deactivate(self.db, self.f, i)
        self.render_contacts()
        return True

    def reactivate(self, i: int) -> None:
        M.reactivate(self.f, i)
        self.render_contacts()

    def remove_contact(self, i: int) -> bool:
        a = M.remove_ask(self.f, i)
        if a and not _confirm(self, a["title"], _ask_body(a)):
            return False
        M.remove_contact(self.f, i)
        self.render_contacts()
        return True

    # ---- 담당자 교체 (v6 openReplace · applyReplace) ----
    def _replace_box(self) -> QGroupBox:
        gb = QGroupBox("담당자 교체")
        g = QGridLayout(gb)
        self.rp_old = Combo()
        self.rp_date = QLineEdit(placeholderText="YYYY-MM-DD")
        self.rp_name, self.rp_dept, self.rp_phone, self.rp_mobile, self.rp_email = (QLineEdit() for _ in range(5))
        self.rp_keep = QCheckBox("기존 담당자를 다른 역할로 유지")
        for k, (lab, w) in enumerate((("기존 담당자", self.rp_old), ("적용일", self.rp_date), ("새 담당자 이름 *", self.rp_name),
                                      ("부서/직급", self.rp_dept), ("전화", self.rp_phone), ("휴대폰", self.rp_mobile), ("이메일", self.rp_email))):
            g.addWidget(self._lab(lab, w), k // 3, k % 3)
        g.addWidget(self.rp_keep, 2, 1, 1, 2)
        bar = QHBoxLayout()
        bar.addStretch(1)
        cl = QPushButton("닫기")
        cl.clicked.connect(lambda _=False: gb.hide())
        ap = QPushButton("교체 적용", objectName="primary")
        ap.clicked.connect(lambda _=False: self.apply_replace())
        bar.addWidget(cl)
        bar.addWidget(ap)
        g.addLayout(bar, 3, 0, 1, 3)
        gb.hide()
        return gb

    def open_replace(self) -> bool:
        ch, pi = M.replace_choices(self.f)
        if not ch:
            self.notify(M.REPLACE_NONE)
            QMessageBox.information(self, "담당자 교체", M.REPLACE_NONE)
            return False
        self.rp_old.clear()
        for i, t in ch:
            self.rp_old.addItem(t, i)
        self.rp_old.setCurrentIndex([i for i, _ in ch].index(pi))
        self.rp_date.setText(self.db.today)
        for e in (self.rp_name, self.rp_dept, self.rp_phone, self.rp_mobile, self.rp_email):
            e.clear()
        self.rp_keep.setChecked(False)
        self.rp_box.show()
        self.rp_name.setFocus()
        return True

    def apply_replace(self) -> bool:
        err, msg = M.apply_replace(self.db, self.f, self.rp_old.currentData(), self.rp_name.text(), M.js_trim(self.rp_date.text()),
                                   self.rp_dept.text(), self.rp_phone.text(), self.rp_mobile.text(), self.rp_email.text(),
                                   self.rp_keep.isChecked(), self.ids)
        if err:
            QMessageBox.information(self, "담당자 교체", err)
            self.rp_name.setFocus()
            return False
        self.rp_box.hide()
        self.render_contacts()
        self.notify(msg)
        return True

    # ---- 저장 ----
    def _gather(self) -> None:
        for k, e in self.ed.items():
            self.f.vals[k] = e.text()
        self.f.vals["region"] = self.region.currentText()
        self.f.vals["note"] = self.note_ed.toPlainText()
        self.f.vals["chgReason"] = self.reason.text()

    def _state(self):
        return copy.deepcopy((self.f.vals, self.f.contacts, self.f.events))

    def dirty(self) -> bool:
        self._gather()
        return self._state() != self.start

    def save(self) -> bool:
        if self.ro:
            QMessageBox.information(self, "보기 전용", self.ro)
            return False
        self._gather()
        b = again.build(self.db, self, "save", lambda: M.save_sup(self.db, self.f, ids=self.ids, new_id=self._new_id), given=self._new_id)
        if b.error:
            QMessageBox.information(self, "저장하지 않았습니다", b.error)
            return False
        rid = b.record.get("id")
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("suppliers", rid))
        if not ok:
            self._new_id = rid
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved, self.saved_id = True, rid
        self.notify(" · ".join(x for x in (b.message or "저장했습니다", b.offer, *warns) if x))
        if b.offer:
            QMessageBox.information(self, "확인하세요", b.offer)
        self.done(QDialog.Accepted)
        return True

    def reject(self) -> None:
        if not self.saved and not self.ro and self.dirty() and not _confirm(self, "작성 중인 내용이 있습니다", "저장하지 않고 닫으면 입력한 내용이 사라집니다.",
                                                                             ok="저장 안 하고 닫기"):
            return
        super().reject()


# ---- 부품 창 (v6 editPart) ----
def _ask_move(parent, a: dict) -> str:
    """품번을 고칠 때: 'all' 이어진 기록도 함께 · 'one' 부품만 · '' 취소. 시험은 UI_ASK['move'] 로 바꿔 끼움."""
    if "move" in UI_ASK:
        return UI_ASK["move"](a["title"], a["body"])
    m = QMessageBox(QMessageBox.Question, "확인", f"{a['title']}\n\n{a['body']}", parent=parent)
    b_all = m.addButton(a["all"], QMessageBox.AcceptRole)
    b_one = m.addButton(a["one"], QMessageBox.ActionRole)
    m.addButton("취소", QMessageBox.RejectRole)
    m.setDefaultButton(b_all)
    m.exec()
    return {b_all: "all", b_one: "one"}.get(m.clickedButton(), "")


class PartDialog(QDialog):
    def __init__(self, db: Db, writer, pid=None, parent=None, notify=None, readonly_reason: str = "", ids=None):
        super().__init__(parent)
        self.db, self.writer, self.ids = db, writer, ids
        self._new_id: str | None = None     # 저장되지 못한 뒤 다시 저장할 때 같은 id 로 — 두 건이 생기지 않게
        self.notify = notify or (lambda m: None)
        self.ro = _ro_of(writer, readonly_reason)
        self.saved = False
        self.saved_id = None
        self.offer = ""
        self.f = M.open_part(db, pid)
        self.setWindowTitle(self.f.title)
        fit_dialog(self, 720, 380, "master_part")
        v = QVBoxLayout(self)
        if self.ro:
            v.addWidget(QLabel("보기 전용 — " + self.ro, objectName="muted", wordWrap=True))
        g = QGridLayout()
        self.ed = {k: QLineEdit(self.f.vals[k]) for k in ("partNo", "name", "model")}
        g.addWidget(SupDialog._lab("품번 *", self.ed["partNo"]), 0, 0)
        g.addWidget(SupDialog._lab("품명", self.ed["name"]), 0, 1)
        g.addWidget(SupDialog._lab("차종", self.ed["model"]), 1, 0)
        self.sup = Combo()
        self.sup.addItem("-", "")
        for sid, t in M.sup_opts(db):
            self.sup.addItem(t, sid)
        k = self.sup.findData(self.f.vals["supplierId"]) if self.f.vals["supplierId"] != "" else 0
        self.sup.setCurrentIndex(max(0, k))
        g.addWidget(SupDialog._lab("협력사", self.sup), 1, 1)
        pr = QWidget()
        ph = QHBoxLayout(pr)
        ph.setContentsMargins(0, 0, 0, 0)
        self.price = QLineEdit(self.f.vals["price"])
        self.price.setValidator(QRegularExpressionValidator(_NUM_RX, self.price))
        self.cur = Combo()
        self.cur.addItems(M.CURS)
        self.cur.setCurrentText(self.f.vals["currency"])
        ph.addWidget(self.price, 1)
        ph.addWidget(self.cur)
        self.fx = QLabel(objectName="muted")
        pw = SupDialog._lab("단가", pr)
        pw.layout().addWidget(self.fx)
        g.addWidget(pw, 2, 0)
        self.safety = Combo()
        so = M.safety_opts(self.f)
        self.safety.addItems(so)
        self.safety.setCurrentText(self.f.vals["safety"])
        g.addWidget(SupDialog._lab("안전특성 (RCA 화면에 표시)", self.safety), 2, 1)
        self.cyc = QLineEdit(self.f.vals["inspCycle"], placeholderText="비우면 대상 아님")
        self.cyc.setValidator(QRegularExpressionValidator(_NUM_RX, self.cyc))
        g.addWidget(SupDialog._lab("정기검사 주기 (개월) — 비우면 대상 아님", self.cyc), 3, 0)
        v.addLayout(g)
        self.price.textChanged.connect(lambda _t: self.fx_hint())
        self.cur.currentIndexChanged.connect(lambda _i: self.fx_hint())
        v.addStretch(1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        c = QPushButton("취소")
        c.clicked.connect(self.reject)
        self.save_btn = QPushButton("저장", objectName="primary")
        self.save_btn.clicked.connect(lambda _=False: self.save())
        self.save_btn.setEnabled(not self.ro)
        bar.addWidget(c)
        bar.addWidget(self.save_btn)
        v.addLayout(bar)
        self.start = self._vals()
        self.fx_hint()

    def fx_hint(self) -> None:
        self.fx.setText(M.part_fx_hint(self.db, self.cur.currentText(), M._html_num(self.price.text().strip())))

    def _vals(self) -> dict:
        o = {k: e.text() for k, e in self.ed.items()}
        o.update(supplierId=self.sup.currentData() or "", price=self.price.text(), currency=self.cur.currentText(), safety=self.safety.currentText(),
                 inspCycle=self.cyc.text())
        return o

    def save(self) -> bool:
        if self.ro:
            QMessageBox.information(self, "보기 전용", self.ro)
            return False
        self.f.vals = self._vals()
        ren = M.renamed(self.db, self.f)
        refs, move = M.part_refs(self.db, *ren) if ren else {}, False
        b = again.build(self.db, self, "save", lambda: M.save_part(self.db, self.f, ids=self.ids, new_id=self._new_id), given=self._new_id)
        if refs and not b.error:
            how = _ask_move(self, M.move_ask(*ren, refs))
            if not how:
                return False
            move = how == "all"
            if move:
                b = again.build(self.db, self, "save", lambda: M.save_part(self.db, self.f, ids=self.ids, move=True, new_id=self._new_id), given=self._new_id)
        self.offer = b.offer or ""
        if b.error:
            QMessageBox.information(self, "저장하지 않았습니다", b.error + (f"\n\n{b.offer}" if b.offer else ""))
            return False
        rid = b.record.get("id")
        mains = [("parts", rid), *((k, i) for k, v in refs.items() for i in v if move)]
        tr = Track(self.db, self.writer)
        ok, err, warns = tr.save(b.changes, main=mains)
        if not ok:
            self._new_id = rid
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved, self.saved_id = True, rid
        done = f"품번을 {ren[1]}(으)로 바꾸고 이어진 기록 {len(mains) - 1}건도 바꿨습니다" if move else "저장했습니다"
        self.notify(" · ".join(x for x in (done, b.offer, *warns) if x))
        if move:
            tr.offer(done)
        self.done(QDialog.Accepted)
        return True

    def reject(self) -> None:
        if not self.saved and not self.ro and self._vals() != self.start and not _confirm(
                self, "작성 중인 내용이 있습니다", "저장하지 않고 닫으면 입력한 내용이 사라집니다.", ok="저장 안 하고 닫기"):
            return
        super().reject()


# ---- 화면 ----
class MasterPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav=None):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.nav = nav or (lambda key, filt=None: None)
        self.ro = _ro_of(writer, readonly_reason)
        self.sq, self.sk, self.sd = "", "name", 1          # v6 msState.sq · sup
        self.pf = M.PartFilter()                           # v6 msState.pq · psup · pmodel · pbom · part
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        # 세부 메뉴 — 하나를 골라 화면 전체 높이로 봄 (v6.1 은 셋을 위아래로 두고 굴림, 사용자 요청 2026-12-23 — 협력사 품질과 같은 방식)
        sub = FlowRow()
        self.sup_tog = QPushButton("협력사", checkable=True, autoExclusive=True)
        self.part_tog = QPushButton("부품", checkable=True, autoExclusive=True)
        self.bom_tog = QPushButton("BOM 구성현황", checkable=True, autoExclusive=True)
        self.cert_tog = QPushButton("인증 현황", checkable=True, autoExclusive=True)
        self.tabs = {"sup": self.sup_tog, "part": self.part_tog, "bom": self.bom_tog, "cert": self.cert_tog}
        segment(sub, list(self.tabs.values()))
        sub.addStretch(1)
        v.addLayout(sub)
        self.status_msg = NoteLabel()
        self.status_msg.setVisible(False)              # 알림이 없을 때 빈 자리를 남기지 않음
        v.addWidget(self.status_msg)
        self.views = QStackedWidget()
        v.addWidget(self.views, 1)
        # 협력사
        box, pv = list_panel()
        bar, bh = toolbar()
        self.sup_h = QLabel()
        bh.addWidget(self.sup_h)
        bh.addStretch(1)
        self.btn_cx = QPushButton("연락망 엑셀 내보내기")
        self.btn_cx.clicked.connect(lambda _=False: self.export_contacts())
        self.btn_si = QPushButton("엑셀 가져오기")
        self.btn_si.clicked.connect(lambda _=False: self.open_import("sup"))
        self.btn_sa = QPushButton("+ 협력사 등록", objectName="primary")
        self.btn_sa.clicked.connect(lambda _=False: self.edit_sup())
        for b in (self.btn_cx, self.btn_si, self.btn_sa):
            bh.addWidget(b)
        pv.addWidget(bar)
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(12, 6, 12, 10)
        self.sup_q = QLineEdit(placeholderText=M.SUP_SEARCH)
        self.sup_q.textChanged.connect(self._sup_q)
        bv.addWidget(self.sup_q)
        self.sup_n = QLabel(objectName="muted")
        bv.addWidget(self.sup_n)
        self.sups = _table(len(M.SUP_HEAD) + 1)
        self.sups.setObjectName("QTableWidget0")       # 열 너비를 기억하는 이름 (colwidth.table_key) — 세부 메뉴로 나누기 전과 같게 (쌓은 화면은 자식 순서가 바뀜)
        self.sups.horizontalHeader().sectionClicked.connect(self.sup_sort_by)
        self.sups.cellClicked.connect(self._sup_clicked)
        bv.addWidget(self.sups, 1)
        pv.addWidget(body, 1)
        self.views.addWidget(box)
        # 부품
        box, pv = list_panel()
        bar, bh = toolbar()
        self.part_h = QLabel()
        bh.addWidget(self.part_h)
        bh.addStretch(1)
        self.btn_pi = QPushButton("엑셀 가져오기")
        self.btn_pi.clicked.connect(lambda _=False: self.open_import("part"))
        self.btn_pa = QPushButton("+ 부품 등록", objectName="primary")
        self.btn_pa.clicked.connect(lambda _=False: self.edit_part())
        bh.addWidget(self.btn_pi)
        bh.addWidget(self.btn_pa)
        pv.addWidget(bar)
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(12, 6, 12, 10)
        fr = FlowRow()
        self.part_q = QLineEdit(placeholderText=M.PART_SEARCH)
        self.part_q.setMinimumWidth(200)
        self.part_q.textChanged.connect(self._part_q)
        self.part_sup, self.part_model, self.part_bom = Combo(), Combo(), Combo()
        for x, lab in (("", "BOM 전체"), ("y", "BOM에 있음"), ("n", "BOM에 없음")):
            self.part_bom.addItem(lab, x)
        self.part_clear = QPushButton("필터 해제")
        self.part_clear.clicked.connect(lambda _=False: self.clear_filters())
        for wdg in (self.part_q, self.part_sup, self.part_model, self.part_bom, self.part_clear):
            fr.addWidget(wdg)
        for cb, k in ((self.part_sup, "sup"), (self.part_model, "model"), (self.part_bom, "bom")):
            cb.activated.connect(lambda _i, cb=cb, k=k: self._part_combo(k, cb))
        bv.addLayout(fr)
        self.part_n = QLabel(objectName="muted")
        bv.addWidget(self.part_n)
        self.parts = _table(len(M.PART_HEAD) + 1)
        self.parts.setObjectName("QTableWidget1")
        self.parts.horizontalHeader().sectionClicked.connect(self.part_sort_by)
        self.parts.cellClicked.connect(self._part_clicked)
        bv.addWidget(self.parts, 1)
        pv.addWidget(body, 1)
        self.views.addWidget(box)
        # BOM 구성현황
        from .master_imp import BomCard
        self.bom_card = BomCard(self)
        self.views.addWidget(self.bom_card)
        # 인증 현황 (v6.1 에 없음 — 협력사마다 품질 인증과 만료일, qis/ui/pages/cert.py)
        from .cert import CertPanel
        self.cert_panel = CertPanel(self)
        self.views.addWidget(self.cert_panel)
        for k, b in self.tabs.items():
            b.clicked.connect(lambda _=False, k=k: self.show_view(k))
        self.sup_tog.setChecked(True)
        for b in (self.btn_sa, self.btn_pa, self.btn_si, self.btn_pi):
            b.setEnabled(not self.ro)
            if self.ro:
                b.setToolTip("보기 전용 — " + self.ro)
        self.refresh()

    def note(self, m: str) -> None:
        self.status_msg.setText(m)
        self.status_msg.setVisible(bool(m))

    def view(self) -> str:
        """지금 보는 세부 메뉴: sup (협력사) · part (부품) · bom (BOM 구성현황) · cert (인증 현황)."""
        return tuple(self.tabs)[self.views.currentIndex()]

    def show_view(self, k: str) -> None:
        self.tabs[k].setChecked(True)
        self.views.setCurrentIndex(tuple(self.tabs).index(k))

    def apply_filter(self, f: dict | None) -> None:
        if f and "psup" in f:
            self.show_sup_parts(f["psup"])
        elif f and "tab" in f:                             # 대시보드 '시작하기' — 그 세부 메뉴로
            self.refresh()
            self.show_view(f["tab"])

    def refresh(self) -> None:
        if self.pf.sup and not self.db.by_id("suppliers", self.pf.sup):
            self.pf.sup = ""
        self.sup_h.setText(f"<b>협력사 ({len(self.db.c['suppliers'])})</b>")
        self.part_h.setText(f"<b>부품 ({len(self.db.c['parts'])})</b>")
        self._fill_combos()
        self.fill_sup()
        self.fill_part()
        self.bom_card.refresh()
        self.cert_panel.refresh()

    # ---- 협력사 표 ----
    def _sup_q(self, t: str) -> None:
        self.sq = t
        self.fill_sup()

    def sup_sort_by(self, col: int) -> None:
        k = M.SUP_HEAD[col][0] if col < len(M.SUP_HEAD) else None
        if not k:
            return
        self.sk, self.sd = (k, -self.sd) if self.sk == k else (k, 1)
        self.fill_sup()

    def fill_sup(self) -> None:
        L = M.sup_rows(self.db, self.sq, self.sk, self.sd)
        self.sup_list = L
        self.sup_n.setText(M.sup_count(self.db, L))
        self.sups.setHorizontalHeaderLabels([f"{lab} {_arrow(self.sk == k, self.sd)}" if k else lab for k, lab, _n in M.SUP_HEAD] + [""])
        t = self.sups
        t.clearSpans()
        t.setRowCount(len(L) or 1)
        if not L:
            for c in range(t.columnCount()):
                t.setCellWidget(0, c, None)
            t.setSpan(0, 0, 1, t.columnCount())
            t.setItem(0, 0, _item(muted(M.sup_empty(self.db))))
            return
        for r, sp in enumerate(L):
            c = M.sup_cells(self.db, sp)
            name = f"<b>{escape(c['name'])}</b>" + (" " + muted(c["short"]) if c["short"] else "") + \
                (" " + badge(c["country"][0], "inf") if c["country"] else "")
            prim = (f"<b>{escape(c['primary'][0])}</b> " + muted(c["primary"][1])) if c["primary"] else muted("-")
            if c["more"]:
                prim += f" <a href='#'>외 {c['more']}명</a>"
            np = f"<a href='#'>{c['np']}</a>" if c["np"] else muted("0")
            vals = [escape(c["code"]), name, escape(c["items"]), np, prim, escape(c["tel"]), escape(c["mail"])]
            for k, val in enumerate(vals):
                it = _item(val, right=k == 3, rid=c["id"])
                if k == 1 and c["country"]:
                    it.setToolTip(c["country"][1])
                if k == 3 and c["np"]:
                    it.setToolTip("이 협력사 부품만 보기")
                t.setItem(r, k, it)
            t.setCellWidget(r, 7, self._acts(lambda sid=c["id"]: self.edit_sup(sid), lambda sid=c["id"]: self.del_sup(sid)))
        _fit(t, 300)

    def _acts(self, edit, delete) -> QWidget:
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(2, 0, 2, 0)
        e = QPushButton("수정")
        e.clicked.connect(lambda _=False: edit())
        d = QPushButton("삭제", objectName="danger")
        d.clicked.connect(lambda _=False: delete())
        d.setEnabled(not self.ro)
        h.addWidget(e)
        h.addWidget(d)
        return box

    def _sup_clicked(self, r: int, c: int) -> None:
        if not self.sup_list or r >= len(self.sup_list):
            return
        sp = self.sup_list[r]
        cells = M.sup_cells(self.db, sp)
        if c == 3 and cells["np"]:
            self.show_sup_parts(sp.get("id"))
        elif c == 4 and cells["more"]:
            self.open_contacts(sp.get("id"))

    def show_sup_parts(self, sid) -> None:
        """'부품 수' (v6 msState.psup=id; pq=''; msRefreshPart(true)) — 부품 세부 메뉴로 옮겨 감."""
        self.pf.sup, self.pf.q = sid, ""
        self.part_q.blockSignals(True)
        self.part_q.setText("")
        self.part_q.blockSignals(False)
        self.refresh()
        self.show_view("part")

    def open_contacts(self, sid):
        from .sup import ContactDialog
        dlg = ContactDialog(self.db, sid, parent=self, writer=self.writer, readonly_reason=self.readonly_reason, notify=self.note)
        dlg.exec()
        if getattr(dlg, "saved", False):
            self.refresh()
        return dlg

    # ---- 부품 표 ----
    def _fill_combos(self) -> None:
        self.part_sup.blockSignals(True)
        self.part_sup.clear()
        self.part_sup.addItem("전체 협력사", "")
        for sid, t in M.sup_opts(self.db):
            self.part_sup.addItem(t, sid)
        self.part_sup.setCurrentIndex(max(0, self.part_sup.findData(self.pf.sup)) if self.pf.sup else 0)
        self.part_sup.blockSignals(False)
        self.part_model.blockSignals(True)
        self.part_model.clear()
        self.part_model.addItem("전체 차종", "")
        for m in M.models(self.db):
            self.part_model.addItem(M._js(m), m)
        k = next((i for i in range(1, self.part_model.count()) if self.part_model.itemData(i) == self.pf.model), 0)
        self.part_model.setCurrentIndex(k)
        self.part_model.blockSignals(False)
        self.part_bom.setVisible(M.has_bom(self.db))
        self.part_bom.setCurrentIndex(max(0, self.part_bom.findData(self.pf.bom)))

    def _part_q(self, t: str) -> None:
        self.pf.q = t
        self.fill_part()

    def _part_combo(self, k: str, cb: QComboBox) -> None:
        setattr(self.pf, k, cb.currentData() or "")
        self.fill_part()

    def clear_filters(self) -> None:
        self.pf.sup = self.pf.model = self.pf.q = self.pf.bom = ""
        self.part_q.blockSignals(True)
        self.part_q.setText("")
        self.part_q.blockSignals(False)
        self.refresh()

    def part_sort_by(self, col: int) -> None:
        heads = self._part_heads()
        k = heads[col][0] if col < len(heads) else None
        if not k:
            return
        self.pf.k, self.pf.d = (k, -self.pf.d) if self.pf.k == k else (k, 1)
        self.fill_part()

    def _part_heads(self) -> list:
        return [h for h in M.PART_HEAD if h[0] != "bom" or M.has_bom(self.db)]

    def fill_part(self) -> None:
        heads = self._part_heads()
        hb = M.has_bom(self.db)
        L = M.part_rows(self.db, self.pf)
        self.part_list = L
        self.part_clear.setVisible(bool(self.pf.sup or self.pf.model or self.pf.q or self.pf.bom))
        self.part_n.setText(M.part_count(self.db, L))
        t = self.parts
        t.setColumnCount(len(heads) + 1)
        t.setHorizontalHeaderLabels([f"{lab} {_arrow(self.pf.k == k, self.pf.d)}" for k, lab, _n, _tip in heads] + [""])
        for c, h in enumerate(heads):
            t.horizontalHeaderItem(c).setToolTip((h[3] + " · " if h[3] else "") + "클릭해서 정렬")
        t.clearSpans()
        lazycells.start(t, len(L))
        t.setRowCount(len(L) or 1)
        if not L:
            for c in range(t.columnCount()):
                t.setCellWidget(0, c, None)
            t.setSpan(0, 0, 1, t.columnCount())
            t.setItem(0, 0, _item(muted(M.part_empty(self.db))))
            return
        for r, p in enumerate(L):
            c = M.part_cells(self.db, p)
            m = c["models"]
            if "text" in m:
                mh = escape(m["text"])
            else:
                mh = badge(f"공용 {m['co']}", "inf") + " " + (" ".join(badge(M._js(x), "mut") for x in m["models"]) or muted("쓰는 차종 없음"))
            vals = [f"<b>{escape(c['partNo'])}</b>", escape(c["name"]) + (" " + badge(c["safety"], "bad") if c["safety"] else ""), mh,
                    escape(c["supCode"]), escape(c["sup"]) + (" " + muted(c["short"]) if c["short"] else ""),
                    escape(c["price"]) + ("<br>" + muted(c["price_sub"]) if c["price_sub"] else "")]
            if hb:
                vals.append(" ".join(muted(x[1]) if x[0] == "none" else badge(x[1], x[0]) for x in c["bom"]))
            for k, val in enumerate(vals):
                it = _item(val, right=k == 5, rid=c["id"])
                if k == 2 and "co" in m:
                    it.setToolTip("여러 차종에 들어가는 공용(캐리오버) 부품")
                if hb and k == 6:
                    it.setToolTip(" / ".join(x[2] for x in c["bom"]))
                t.setItem(r, k, it)
            lazycells.put(t, r, len(vals), lambda pid=c["id"]: self._acts(lambda: self.edit_part(pid), lambda: self.del_part(pid)))
        _fit(t, 300)
        lazycells.done(t)

    def _part_clicked(self, r: int, c: int) -> None:
        """BOM 배지 (v6 bomGo) — 그 품번으로 BOM 구성현황을 찾고 그 세부 메뉴로 옮겨 감."""
        heads = self._part_heads()
        if c >= len(heads) or heads[c][0] != "bom" or not getattr(self, "part_list", None) or r >= len(self.part_list):
            return
        p = self.part_list[r]
        if M.bom_use_n(self.db, p) > 0:
            self.bom_go(p.get("partNo"))

    def bom_go(self, pn) -> None:
        self.bom_card.go(pn)
        self.show_view("bom")

    # ---- 가져오기 ----
    def open_import(self, kind: str):
        from .master_imp import MasterImportDialog
        dlg = _show(MasterImportDialog(self.db, kind, self.writer, parent=self, notify=self.note, readonly_reason=self.readonly_reason), "imp")
        if dlg.saved:
            self.refresh()
        return dlg

    # ---- 고치기 · 지우기 ----
    def edit_sup(self, sid=None, ids=None) -> SupDialog:
        dlg = _show(SupDialog(self.db, self.writer, sid, parent=self, notify=self.note, readonly_reason=self.readonly_reason, ids=ids), "sup")
        if dlg.saved:
            self.refresh()
        return dlg

    def edit_part(self, pid=None, ids=None) -> PartDialog:
        dlg = _show(PartDialog(self.db, self.writer, pid, parent=self, notify=self.note, readonly_reason=self.readonly_reason, ids=ids), "part")
        if dlg.saved:
            self.refresh()
        return dlg

    def del_sup(self, sid) -> bool:
        """v6 delSup — 묻고, 참조하는 기록의 협력사 칸을 먼저 비운 뒤 (모두 저장됐을 때만) 월별 입고수량 · 협력사를 지움."""
        if self.ro:
            QMessageBox.information(self, "보기 전용", self.ro)
            return False
        a = M.del_sup_ask(self.db, sid)
        if not a or not _confirm(self, a["title"], _ask_body(a)):
            return False
        first, mains, rcv, sup, msg = again.build(self.db, self, ("delete", sid), lambda: M.del_sup(self.db, sid))
        warns: list[str] = []
        t = Track(self.db, self.writer)          # 나눠 저장해도 지우기 전 내용을 모아 한 번에 되돌림 (v6 offerUndo)
        if first:
            ok, err, warns = t.save(first, main=mains)
            if not ok:
                QMessageBox.critical(self, "저장하지 못했습니다", err + "\n\n협력사 칸을 다 비우지 못해 협력사는 지우지 않았습니다. 일부 기록은 이미 비워졌을 수 있습니다.")
                self.refresh()
                return False
        if rcv:
            ok, err, w_rcv = t.save(rcv)
            warns = [*warns, *w_rcv]
            if not ok:
                QMessageBox.critical(self, "저장하지 못했습니다", err + "\n\n월별 입고수량을 다 지우지 못해 협력사는 지우지 않았습니다.")
                self.refresh()
                return False
        ok, err, warns2 = t.save(sup)
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            self.refresh()
            return False
        self.note(" · ".join(x for x in (msg, *warns, *warns2) if x))      # 함께 맞추려던 다른 기록이 거부된 것 · 규칙 알림도 보임
        t.offer(msg)
        self.refresh()
        return True

    def del_part(self, pid) -> bool:
        if self.ro:
            QMessageBox.information(self, "보기 전용", self.ro)
            return False
        a = M.del_part_ask(self.db, pid)
        if not a or not _confirm(self, a["title"], _ask_body(a)):
            return False
        ch, msg = again.build(self.db, self, ("delete", pid), lambda: M.del_part(self.db, pid))
        t = Track(self.db, self.writer)
        ok, err, warns = t.save(ch, main=("parts", pid))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            self.refresh()                       # 함께 보낸 다른 기록은 저장됐을 수 있음
            return False
        self.note(" · ".join(x for x in (msg, *warns) if x))
        t.offer(msg)
        self.refresh()
        return True

    def export_contacts(self) -> bool:
        from .rcv import save_file
        return save_file(self, *M.export_contacts(self.db), notify=self.note)
