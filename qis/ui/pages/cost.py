"""비용 · 구상 창 — v6.1 openCost (불량 발생수량 · 단가, 비용 줄, 인건비 계산, 협력사 구상 · 회수 줄).

계산 · 저장할 기록은 qis/domain/cost.py 가 만든다 (v6.1 과 같음 — tests/test_costlog_golden.py).
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtWidgets import (QCheckBox, QDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ...domain import again
from ...domain import Db
from ...domain import cost as C
from ...domain import defect_list as L
from ...domain.defect_form import uid
from ...domain.js import js_str, locale_num, num
from ...domain.progress import def_label, sup_name
from ..rich import badge
from ..tables import RowTable
from .defect_form import DateField, save_changes
from ..fit import fit_dialog
from ..theme import T
from ..widgets import Combo


class CostDialog(QDialog):
    def __init__(self, db: Db, writer, did: str, parent=None, notify: Callable[[str], None] | None = None, readonly_reason: str = ""):
        super().__init__(parent)
        self.db, self.writer, self.notify = db, writer, notify or (lambda m: None)
        self.f = C.open_cost(db, did)
        self.ro = writer is None or self.f is None
        d = db.by_id("defects", did) or {}
        self.setWindowTitle(f"비용 · 구상 — {def_label(d)} ({sup_name(db, d.get('supplierId')) or '-'})")
        fit_dialog(self, 980, 800, "cost")
        outer = QVBoxLayout(self)
        if writer is None:
            outer.addWidget(QLabel("보기 전용 — " + (readonly_reason or "이 DB 에는 저장할 수 없습니다"), objectName="muted"))
        outer.addWidget(QLabel(f"{escape(str(d.get('type') or ''))} {js_str(num(d.get('qty')))}개 · 처리 {escape(str(d.get('disposition') or '-'))} · "
                               f"귀책 {escape(str(d.get('resp') or '-'))}", objectName="muted"))
        self.msg = QLabel("")
        self.msg.setStyleSheet(f"color:{T['warn']};font-weight:600")
        outer.addWidget(self.msg)
        self.w: dict[str, QWidget] = {}
        if self.f is not None:
            sc = QScrollArea(widgetResizable=True)
            body = QWidget()
            self.v = QVBoxLayout(body)
            sc.setWidget(body)
            outer.addWidget(sc, 1)
            self._build()
        bar = QHBoxLayout()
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

    def _say(self, m: str) -> None:
        self.msg.setText(m)

    def _build(self) -> None:
        db, f = self.db, self.f
        # 불량 발생수량 × 단가
        g = QGroupBox("불량 발생수량 × 단가  —  부품 단가 · 불량 수량이 기본값이며, 바꾸면 이 불량에 따로 저장됩니다")
        h = QHBoxLayout(g)
        qv = f.base.get("qty") if f.base.get("qty") is not None else (num(f.d.get("qty")) or "")
        pt = C._part(db, f)
        ptp = C.part_krw(db, pt) if pt else 0
        pv = f.base.get("price") if f.base.get("price") is not None else (ptp or "")
        self.bq = QLineEdit(js_str(qv) if qv != "" else "", placeholderText="수량")
        self.bp = QLineEdit(js_str(pv) if pv != "" else "", placeholderText="원")
        self.bq.textEdited.connect(lambda t: self.set_base("qty", t))
        self.bp.textEdited.connect(lambda t: self.set_base("price", t))
        self.b_amt = QLabel()
        self.b_cat = Combo()
        for x in C.COST_CATS:
            self.b_cat.addItem(x, x)
        self.b_cat.setCurrentIndex(self.b_cat.findData(C.default_cat(f)))
        add = QPushButton("비용 내역에 추가")
        add.clicked.connect(self.add_base)
        for wdg in (QLabel("불량 발생수량"), self.bq, QLabel("개 × 단가"), self.bp, QLabel("원 ="), self.b_amt, self.b_cat, add):
            h.addWidget(wdg)
        self.w.update(bq=self.bq, bp=self.bp, b_cat=self.b_cat, b_add=add)
        self.v.addWidget(g)
        # 비용 줄
        g = QGroupBox("비용 내역  —  발생할 때마다 한 줄씩 추가합니다. COPQ 는 비용 발생일이 속한 달로 집계됩니다")
        gv = QVBoxLayout(g)
        self.rows = RowTable(f.costs, [("date", "비용 발생일", "date"), ("cat", "항목", "choice", [(x, x) for x in C.COST_CATS]),
                                       ("qty", "수량", "num"), ("price", "단가(원)", "num"), ("amt", "금액(원)", "num"),
                                       ("basis", "산출 근거", "text"), ("memo", "메모", "text")],
                             new_row=lambda: {"id": uid(), "date": db.today, "cat": "기타", "amt": "", "basis": "", "memo": ""},
                             add_label="+ 비용 추가", note=lambda: f"합계 {L.won(C.cost_sum(f))}원", readonly=self.ro,
                             setter=lambda i, k, v: C.set_row(f, i, k, v), confirm_del=self._confirm_del, on_change=self._refresh, height=190)
        self.w["rows"] = self.rows
        gv.addWidget(self.rows)
        lab = QHBoxLayout()
        self.lb_h = QLineEdit(placeholderText="시간")
        self.lb_n = QLineEdit("1")
        self.lb_h.setFixedWidth(70)
        self.lb_n.setFixedWidth(50)
        lb = QPushButton(("재작업비" if f.d.get("disposition") == "재작업" else "선별비") + "로 추가")
        lb.clicked.connect(self.add_labor)
        for wdg in (QLabel("인건비 계산"), self.lb_h, QLabel("h ×"), self.lb_n, QLabel(f"명 × {L.won(db.settings.get('laborRate'))}원"), lb):
            lab.addWidget(wdg)
        lab.addStretch(1)
        self.w.update(lb_h=self.lb_h, lb_n=self.lb_n, lb_add=lb)
        gv.addLayout(lab)
        self.v.addWidget(g)
        # 구상
        g = QGroupBox("협력사 구상 (회수)")
        lay = QGridLayout(g)
        self.badge = QLabel()
        lay.addWidget(self.badge, 0, 0, 1, 2)
        lay.addWidget(QLabel(C.claim_note(f), objectName="muted"), 0, 2, 1, 2)
        c = f.claim
        self.c_req_d = DateField(str(c.get("reqDate") or ""))
        self.c_req_d.dateChanged.connect(lambda _: self.set_claim("reqDate", self.c_req_d.iso()))
        self.c_req = QLineEdit(js_str(c.get("reqAmt")) if c.get("reqAmt") not in ("", None) else "")
        self.c_req.textEdited.connect(lambda t: self.set_claim("reqAmt", t))
        self.c_agr = QLineEdit(js_str(c.get("agreeAmt")) if c.get("agreeAmt") not in ("", None) else "")
        self.c_agr.textEdited.connect(lambda t: self.set_claim("agreeAmt", t))
        self.c_agr_d = DateField(str(c.get("agreeDate") or ""))
        self.c_agr_d.dateChanged.connect(lambda _: self.set_claim("agreeDate", self.c_agr_d.iso()))
        shr = C.share_pct(f)
        b1 = QPushButton(f"비용 합계 × {js_str(shr)}% 넣기" if shr < 100 else "비용 합계 넣기")
        b1.clicked.connect(lambda: self.fill_req(False))
        b2 = QPushButton("수량×단가" + (f" × {js_str(shr)}%" if shr < 100 else "") + " 넣기")
        b2.clicked.connect(lambda: self.fill_req(True))
        for col, (lab_, wdg) in enumerate([("청구일", self.c_req_d), ("청구액 (원)", self.c_req), ("합의액 (원)", self.c_agr), ("합의일", self.c_agr_d)]):
            lay.addWidget(QLabel(lab_), 1, col)
            lay.addWidget(wdg, 2, col)
        lay.addWidget(b1, 3, 1)
        lay.addWidget(b2, 3, 2)
        lay.addWidget(QLabel("회수 — 나눠 받으면 줄을 더하세요 (받은 달마다 COPQ 회수에 들어갑니다)"), 4, 0, 1, 4)
        self.recvs = RowTable(c["recvs"], [("date", "회수일", "date"), ("amt", "회수액 (원)", "num")],
                              new_row=lambda: {"date": db.today, "amt": ""}, add_label="+ 회수 줄", readonly=self.ro, on_change=self._refresh,
                              height=110)
        lay.addWidget(self.recvs, 5, 0, 1, 4)
        self.c_method = Combo()
        ms = [""] + C.METHODS + ([str(c["method"])] if c.get("method") and c["method"] not in C.METHODS else [])
        for x in ms:
            self.c_method.addItem(x, x)
        self.c_method.setCurrentIndex(max(0, self.c_method.findData(str(c.get("method") or ""))))
        self.c_method.activated.connect(lambda _: self.set_claim("method", self.c_method.currentData()))
        self.c_memo = QLineEdit(str(c.get("memo") or ""), placeholderText="공문 번호 등")
        self.c_memo.textEdited.connect(lambda t: self.set_claim("memo", t))
        lay.addWidget(QLabel("회수 방법"), 6, 0)
        lay.addWidget(self.c_method, 7, 0)
        lay.addWidget(QLabel("메모"), 6, 1)
        lay.addWidget(self.c_memo, 7, 1, 1, 3)
        self.c_disp = QCheckBox("협력사 이의 제기", checked=bool(c.get("dispute")))
        self.c_disp_r = QLineEdit(str(c.get("disputeReason") or ""), placeholderText="이의 사유")
        self.c_waive = QCheckBox("청구 포기 (당사 부담)", checked=bool(c.get("waive")))
        self.c_waive_r = QLineEdit(str(c.get("waiveReason") or ""), placeholderText="포기 사유")
        self.c_disp.toggled.connect(lambda on: self.set_claim("dispute", on))
        self.c_waive.toggled.connect(lambda on: self.set_claim("waive", on))
        self.c_disp_r.textEdited.connect(lambda t: self.set_claim("disputeReason", t))
        self.c_waive_r.textEdited.connect(lambda t: self.set_claim("waiveReason", t))
        lay.addWidget(self.c_disp, 8, 0)
        lay.addWidget(self.c_disp_r, 8, 1, 1, 3)
        lay.addWidget(self.c_waive, 9, 0)
        lay.addWidget(self.c_waive_r, 9, 1, 1, 3)
        self.w.update(c_req_d=self.c_req_d, c_req=self.c_req, c_agr=self.c_agr, c_agr_d=self.c_agr_d, b1=b1, b2=b2, recvs=self.recvs,
                      c_method=self.c_method, c_memo=self.c_memo, c_disp=self.c_disp, c_disp_r=self.c_disp_r, c_waive=self.c_waive,
                      c_waive_r=self.c_waive_r)
        self.v.addWidget(g)
        self.v.addStretch(1)
        self._refresh()

    # ---- 조작 ----
    def _refresh(self) -> None:
        if not hasattr(self, "c_waive_r"):
            return
        db, f = self.db, self.f
        self.b_amt.setText(f"<b>{L.won(C.base_qty(f) * C.base_price(db, f))}</b> 원")
        st, o = C.claim_badge(db, f)
        self.badge.setText((badge(st, L.CLAIM_CLS[st]) + (" &nbsp;" + badge(f"미회수 {L.won(o)}원", "bad") if o else "")) if st else badge("미청구", "mut"))
        self.c_disp_r.setVisible(bool(f.claim.get("dispute")))
        self.c_waive_r.setVisible(bool(f.claim.get("waive")))

    def set_base(self, k: str, v: str) -> None:
        from ..tables import _NUM
        self.f.base[k] = v if _NUM.match(v) else ""
        self._refresh()

    def set_claim(self, k: str, v) -> None:
        from ..tables import _NUM
        if k in ("reqAmt", "agreeAmt") and not _NUM.match(str(v)):
            v = ""
        self.f.claim[k] = v
        self._refresh()

    def add_base(self) -> None:
        self._say(C.add_base_cost(self.db, self.f, self.b_cat.currentData()))
        self.rows.render()

    def add_labor(self) -> None:
        self._say(C.add_labor(self.db, self.f, self.lb_h.text(), self.lb_n.text()))
        self.rows.render()

    def fill_req(self, from_base: bool) -> None:
        C.req_from_base(self.db, self.f) if from_base else C.req_from_costs(self.f)
        self.c_req.setText(js_str(self.f.claim["reqAmt"]))
        self._refresh()

    def _confirm_del(self, i: int) -> bool:
        c = self.f.costs[i]
        if not num(c.get("amt")):
            return True
        q = f"비용 줄을 삭제할까요?\n\n{c.get('date') or ''} · {c.get('cat') or ''} · {L.won(c.get('amt'))}원\n\n저장해야 반영됩니다."
        return QMessageBox.question(self, "비용 줄 삭제", q) == QMessageBox.Yes

    def save(self) -> bool:
        if self.ro:
            return False
        b = again.build(self.db, self, "save", lambda: C.save_cost(self.db, self.f))
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=("defects", self.f.did))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.notify(" · ".join(x for x in (b.message, *warns) if x))
        if warns:
            QMessageBox.information(self, "저장 알림", "\n".join(warns))
        self.accept()
        return True


__all__ = ["CostDialog", "locale_num"]
