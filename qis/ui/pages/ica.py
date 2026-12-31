"""사내 대책 창 — v6.1 editIca (수준 · 기한 · 완료일 · 유효성 검증 · 8D / 간이 대책 글 칸 · 표준화 문서 · 검증 LOT · 재대책).

판정 · 저장할 기록은 qis/domain/ica.py 가 만든다 (v6.1 과 같음 — tests/test_ica_golden.py).
사내 대책서는 저장한 뒤 PDF 로 (양식: qis/domain/def_print.py).
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtWidgets import (QDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ...domain import again
from ...domain import Db, rules as R
from ...domain import contain as K
from ...domain import ica as I
from ...domain.js import locale_num, num, or_
from ...domain.progress import def_label
from ..rich import badge
from ..tables import RowTable
from .defect_form import DateField, save_changes
from ..fit import fit_dialog
from ..widgets import Combo, grow_text
from ..theme import T


class IcaDialog(QDialog):
    def __init__(self, db: Db, writer, did: str, parent=None, notify: Callable[[str], None] | None = None, readonly_reason: str = ""):
        super().__init__(parent)
        self.db, self.writer, self.notify = db, writer, notify or (lambda m: None)
        self.f = I.open_ica(db, did)
        d = db.by_id("defects", did) or {}
        self.ro = writer is None or self.f is None or self.f.case is not None
        self.reopen = False               # 재대책 뒤 창을 다시 열어야 하는지 (v6 은 다시 엶)
        self.setWindowTitle(f"사내 대책 — {def_label(d)}")
        fit_dialog(self, 860, 780, "ica")
        outer = QVBoxLayout(self)
        if writer is None:
            outer.addWidget(QLabel("보기 전용 — " + (readonly_reason or "이 DB 에는 저장할 수 없습니다"), objectName="muted"))
        sv = R.sev_of(db, d)
        done = f" · <b style='color:{T['ok']}'>완료</b>" if (d.get("ica") or {}).get("doneDate") else ""
        outer.addWidget(QLabel(
            f"<b>{escape(str(or_(d.get('partNo'), d.get('fgNo'), '')))} {escape(str(or_(d.get('partName'), d.get('fgName'), '')))}</b> "
            f"{badge(sv['grade'] + ' ' + str(sv['score']), 'sv' + sv['grade'])} {badge('귀책 ' + str(d.get('resp') or '-'), 'mut')}{done}<br>"
            f"<span style='color:{T['sub']}'>{escape(str(d.get('date') or ''))} · {escape(str(d.get('source') or ''))} · "
            f"{escape(str(d.get('type') or ''))} · {locale_num(num(d.get('qty')))}EA</span>"))
        self.w: dict[str, QWidget] = {}
        if self.f is not None and self.f.case is not None:
            cs = self.f.case
            kept = " 이 칸에 먼저 적어 둔 사내 대책 내용은 그대로 보관됩니다." if R.ica_started(d.get("ica")) else ""
            note = QLabel(f"사내 대책은 RCA {escape(str(cs.get('CaseNo') or ''))} 에서 관리합니다 (현재 {escape(str(cs.get('Stage') or ''))}). "
                          f"원인분석 워크시트 · 조치 · 단계 게이트를 거쳐 종결하면 이 불량도 완료됩니다.{kept}")
            note.setWordWrap(True)
            outer.addWidget(note)
            outer.addStretch(1)
        elif self.f is not None:
            sc = QScrollArea(widgetResizable=True)
            body = QWidget()
            self.v = QVBoxLayout(body)
            sc.setWidget(body)
            outer.addWidget(sc, 1)
            self._build(d)
        bar = QHBoxLayout()
        self.print_btn = QPushButton("사내 대책서 출력" if self.ro else "저장 후 사내 대책서 출력")
        self.print_btn.setToolTip("사내 대책서를 PDF 파일로 저장합니다")
        self.print_btn.setVisible(self.f is not None and self.f.case is None)       # RCA 로 관리하는 건은 RCA 보고서
        self.print_btn.clicked.connect(self.print_ica)
        bar.addWidget(self.print_btn)
        bar.addStretch(1)
        c = QPushButton("닫기" if self.ro else "취소")
        c.clicked.connect(self.reject)
        bar.addWidget(c)
        self.save_btn = QPushButton("저장")
        self.save_btn.setVisible(not self.ro)
        self.save_btn.clicked.connect(self.save)
        bar.addWidget(self.save_btn)
        outer.addLayout(bar)
        if self.ro:
            for x in self.w.values():
                x.setEnabled(False)

    # ---- 칸 ----
    def _date(self, k: str) -> DateField:
        e = DateField(self.f.values.get(k, ""))
        e.dateChanged.connect(lambda _, k=k, e=e: self.f.values.__setitem__(k, e.iso()))
        self.w[k] = e
        return e

    def _build(self, d: dict) -> None:
        db, f = self.db, self.f
        vd = db.settings.get("verifyDays")
        g = QGroupBox(f"사내 대책 (RCA → 대책)  —  심각도 기준 권장: {f.auto} — A: 8D · B: 간이 대책 · C: 기록만")
        lay = QGridLayout(g)
        self.v.addWidget(g)
        lv = Combo()
        for x in f.lists["level"]:
            lv.addItem(x, x)
        lv.setCurrentIndex(max(0, lv.findData(f.values["level"])))
        lv.activated.connect(lambda _: self.set_level(lv.currentData()))
        self.w["level"] = lv
        vr = Combo()
        for x in f.lists["verifyResult"]:
            vr.addItem(x, x)
        vr.setCurrentIndex(max(0, vr.findData(f.values["verifyResult"])))
        vr.activated.connect(lambda _: f.values.__setitem__("verifyResult", vr.currentData()))
        self.w["verifyResult"] = vr
        for col, (lab, wdg) in enumerate([("대책 수준", lv), ("대책 기한", self._date("due")), ("대책 완료일 (승인)", self._date("doneDate"))]):
            lay.addWidget(QLabel(lab), 0, col)
            lay.addWidget(wdg, 1, col)
        for col, (lab, wdg) in enumerate([(f"유효성 검증 기한 (완료+{vd}일)", self._date("verifyDue")), ("유효성 검증일", self._date("verifyDate")),
                                          ("검증 결과", vr)]):
            lay.addWidget(QLabel(lab), 2, col)
            lay.addWidget(wdg, 3, col)
        self.w["verifyDue"].setToolTip(f"비우면 대책 완료일 + {vd}일로 자동 설정")
        # 8D · 간이 대책 글 칸
        self.text_lbl: dict[str, QLabel] = {}
        for k in I.TEXT8:
            lab = QLabel(I.LBL8[k])
            e = QPlainTextEdit(f.values.get(k, ""))
            grow_text(e, 48)          # 글에 맞춰 자람 (마감 2)
            self.text_lbl[k] = lab
            self.w[k] = e
            self.v.addWidget(lab)
            self.v.addWidget(e)
        # 표준화 문서
        self.std = QGroupBox("표준화 문서  —  대책을 완료하려면 문서 4개를 모두 ‘완료’ 또는 ‘해당 없음’ 으로 정합니다")
        sl = QGridLayout(self.std)
        for col, h in enumerate(["문서", "갱신", "개정번호", "개정일"]):
            sl.addWidget(QLabel(h, objectName="muted"), 0, col)
        for r, (k, lab) in enumerate(K.SD_DOCS, start=1):
            sl.addWidget(QLabel(lab), r, 0)
            st = Combo()
            for val, txt in K.SD_ST:
                st.addItem(txt, val)
            st.setCurrentIndex(max(0, st.findData(f.docs[k]["st"])))
            st.activated.connect(lambda _, k=k, st=st: f.docs[k].__setitem__("st", st.currentData()))
            rev = QLineEdit(f.docs[k]["rev"], placeholderText="예: Rev.07")
            rev.textEdited.connect(lambda t, k=k: f.docs[k].__setitem__("rev", t))
            dt = DateField(f.docs[k]["date"])
            dt.dateChanged.connect(lambda _, k=k, dt=dt: f.docs[k].__setitem__("date", dt.iso()))
            for col, wdg, part in ((1, st, "st"), (2, rev, "rev"), (3, dt, "date")):
                sl.addWidget(wdg, r, col)
                self.w[f"doc_{k}_{part}"] = wdg
        sl.addWidget(QLabel("‘해당 없음’ 사유"), 5, 0)
        na = QLineEdit(f.values.get("docNA", ""), placeholderText="예: 공정 변경 없음 — 작업자 교육으로 끝냄")
        na.textEdited.connect(lambda t: f.values.__setitem__("docNA", t))
        self.w["docNA"] = na
        sl.addWidget(na, 5, 1, 1, 3)
        self.v.addWidget(self.std)
        # 검증 LOT · 재대책
        self.vf = QGroupBox("검증 LOT  —  대책 적용 뒤의 LOT 별 결과 (LOT 가 없으면 비워 둠)")
        vl = QVBoxLayout(self.vf)
        self.lots = RowTable(f.vlots, [("lot", "LOT No.", "text"), ("date", "입고일", "date"), ("insp", "검사 (EA)", "text"),
                                       ("ng", "불량 (EA)", "text"), ("_v", "판정", "view", lambda r: I.vlot_verdict(r) or "-")],
                             new_row=lambda: {"lot": "", "date": "", "insp": "", "ng": ""}, note=lambda: I.vlot_note(db, f.vlots),
                             readonly=self.ro)
        self.w["vlots"] = self.lots
        vl.addWidget(self.lots)
        self.rework_btn = QPushButton("재대책 시작")
        self.rework_btn.clicked.connect(self.rework)
        if I.can_rework(db, f.did) and not self.ro:
            row = QHBoxLayout()
            row.addWidget(QLabel("검증 결과 <b>무효(재발)</b> — 대책이 효과가 없었습니다. 이번 검증 기록은 이력으로 남습니다."), 1)
            row.addWidget(self.rework_btn)
            vl.addLayout(row)
        if f.hist:
            vl.addWidget(QLabel("이전 검증 이력: " + " · ".join(f"{i + 1}차 {h.get('date') or ''} {h.get('result') or ''}" for i, h in enumerate(f.hist)),
                                objectName="muted"))
        self.v.addWidget(self.vf)
        self.v.addStretch(1)
        self._show()

    def set_level(self, v: str) -> None:
        self.f.values["level"] = v
        self.f.level_touched = True
        self._show()

    def _show(self) -> None:
        """수준에 따라 칸을 보이거나 숨김 (v6 icaShow). 숨긴 칸의 값도 저장에는 그대로 들어감 (v6 과 같음)."""
        lv = self.f.values["level"]
        shown = dict(I.shown_keys(lv))
        for k in I.TEXT8:
            on = k in shown
            self.text_lbl[k].setVisible(on)
            self.w[k].setVisible(on)
            self.text_lbl[k].setText(shown.get(k, I.LBL8[k]))
        none = lv == R.ICA_NONE
        self.std.setVisible(not none)
        self.vf.setVisible(not none)

    # ---- 저장 · 재대책 ----
    def _apply(self, b) -> bool:
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("defects", self.f.did))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        if warns:
            QMessageBox.information(self, "저장 알림", "\n".join(warns))
        return True

    def print_ica(self) -> str:
        """저장한 뒤 사내 대책서 PDF (v6 '저장 후 출력'). 보기 전용이면 저장 없이."""
        from . import ncr_print
        if ncr_print.busy() or not (self.ro or self.save()):
            return ""
        return ncr_print.save_defect_pdf(self.parentWidget() or self, self.db, "ica", self.f.did, self.notify)

    def save(self) -> bool:
        if self.ro:
            return False
        for k in I.TEXT8:
            self.f.values[k] = self.w[k].toPlainText()
        if not self._apply(again.build(self.db, self, "save", lambda: I.save_ica(self.db, self.f))):
            return False
        self.accept()
        return True

    def rework(self) -> bool:
        if self.ro or not I.can_rework(self.db, self.f.did):
            return False
        q = ("사내 대책을 다시 시작할까요?\n\n· 이번 검증 결과(무효)와 검증 LOT는 이력으로 남깁니다\n"
             "· 대책 완료일을 비우고 오늘 날짜부터 대책 기한을 다시 잡습니다\n"
             "· 적어 둔 대책 내용은 그대로 둡니다 — 원인과 대책을 고쳐서 다시 완료하세요\n\n"
             "이 창에서 저장하지 않은 변경은 버립니다.")
        if QMessageBox.question(self, "재대책", q) != QMessageBox.Yes:
            return False
        if not self._apply(again.build(self.db, self, "rework", lambda: I.rework(self.db, self.f.did))):
            return False
        self.reopen = True
        self.accept()
        return True
