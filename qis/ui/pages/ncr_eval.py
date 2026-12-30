"""NCR 창의 대책서 평가 입력 (협력사 회신 화면) — v6.1 renderEval 과 같은 모양: 회차 단추 · 평가일 · 평가자 · 항목별 미흡/부분/충족 · 의견 · 총점 · 판정.

규칙과 보이는 글은 qis/domain/ncr_eval.py (v6.1 과 같음 — tests/test_ncr_form_golden.py 의 '평가' 장면).
평가는 창에 두었다가 창의 '저장'에서 함께 저장한다 (v6 과 같음). 바꾸면 on_change (창의 '저장하지 않은 바꾼 값').
"""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from ...domain import Db
from ...domain import ncr_eval as E
from ...domain import rules as R
from ..rich import badge
from ..theme import T
from .defect_form import DateField
from ..gone import gone
from ..widgets import Combo

LV_COLOR = {0: T["red2"], 1: T["amb2"], 2: T["ok3"]}      # 미흡 · 부분 · 충족 (v6 .evb.on0 · on05 · on1)


class EvalBox(QWidget):
    def __init__(self, db: Db, form, on_change: Callable[[], None], readonly: bool = False, ask=None):
        super().__init__()
        self.db, self.f, self.on_change, self.ro = db, form, on_change, readonly
        self.ask = ask or (lambda title: QMessageBox.question(self, title, "NCR 창에서 저장해야 반영됩니다.") == QMessageBox.Yes)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self._key = None
        self.render()

    # ---- 그리기 (점수 · 회차가 바뀔 때만 다시 — 글을 쓰는 동안은 그대로) ----
    def render(self, force: bool = False) -> None:
        v = E.view(self.db, self.f)
        key = repr({k: x for k, x in v.items() if k not in ("date", "by", "note")}
                   | {"rows": [(r["on"], r["score"]) for r in v.get("rows", [])], "n": len(self.f.evals), "i": self.f.ev_idx})
        if key == self._key and not force:
            return
        self._key = key
        if getattr(self, "body", None) is not None:
            self.lay.removeWidget(self.body)
            gone(self.body)
        self.body = QWidget()
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lay.addWidget(self.body)
        self.w: dict = {}
        if "msg" in v:
            row = QHBoxLayout()
            row.addWidget(QLabel(v["msg"], objectName="muted"))
            if v.get("start"):
                b = QPushButton(E.START, objectName="primary")
                b.setEnabled(not self.ro)
                b.clicked.connect(self.add)
                row.addWidget(b)
                self.w["start"] = b
            row.addStretch(1)
            lay.addLayout(row)
            return
        top = QHBoxLayout()
        self.w["tabs"] = []
        n = len(self.f.evals)
        for i, t in enumerate(v["tabs"][:n]):
            b = QPushButton(t, objectName="primary" if i == v["cur"] else "")
            b.clicked.connect(lambda _=False, i=i: self.pick(i))
            top.addWidget(b)
            self.w["tabs"].append(b)
        b = QPushButton(E.RESUB, toolTip="협력사가 보완해서 다시 제출한 대책서 평가")
        b.setEnabled(not self.ro)
        b.clicked.connect(self.add)
        top.addWidget(b)
        self.w["resub"] = b
        top.addStretch(1)
        top.addWidget(QLabel("평가일"))
        d = DateField(v["date"])
        d.setEnabled(not self.ro)
        d.dateChanged.connect(lambda *_: self._field("date", d.iso()))
        top.addWidget(d)
        top.addWidget(QLabel("평가자"))
        by = Combo(editable=True)
        by.addItems([str(x) for x in (self.db.settings.get("owners") or [])])
        by.setEditText(v["by"])
        by.setEnabled(not self.ro)
        by.setMinimumWidth(90)
        by.editTextChanged.connect(lambda t: self._field("by", t))
        top.addWidget(by)
        self.w["date"], self.w["by"] = d, by
        if E.DEL in v["tabs"]:
            b = QPushButton(E.DEL, objectName="danger")
            b.setEnabled(not self.ro)
            b.clicked.connect(self.delete)
            top.addWidget(b)
            self.w["del"] = b
        lay.addLayout(top)

        g = QGridLayout()
        g.setHorizontalSpacing(8)
        for c, h in enumerate(["항목", "배점", "점검 기준", "평가", "점수", "의견 (보완 요청 사항)"]):
            g.addWidget(QLabel(f"<b>{h}</b>"), 0, c)
        self.w["rows"] = []
        for r, x in enumerate(v["rows"], start=1):
            lab = QLabel(f"<b>{escape(x['t'])}</b>" + ("<br>" + badge("필수", "bad") if x["must"] else ""),
                         toolTip="미흡이면 총점과 관계없이 반려" if x["must"] else "")
            g.addWidget(lab, r, 0)
            g.addWidget(QLabel(str(x["w"]), alignment=Qt.AlignRight | Qt.AlignVCenter), r, 1)
            cr = QLabel("<br>".join("· " + escape(c) for c in x["c"]), wordWrap=True)
            cr.setStyleSheet(f"font-size:12px;color:{T['ink2']}")
            g.addWidget(cr, r, 2)
            bh = QHBoxLayout()
            btns = []
            for li, (val, sym, name) in enumerate(R.EV_LV):
                b = QPushButton(f"{sym} {name}", checkable=True, toolTip=name)
                b.setChecked(x["on"] == li)
                if x["on"] == li:
                    b.setStyleSheet(f"background:{LV_COLOR[li]};color:{T['on_pri']};font-weight:bold")
                b.setEnabled(not self.ro)
                b.clicked.connect(lambda _=False, k=x["k"], val=val: self.score(k, val))
                bh.addWidget(b)
                btns.append(b)
            g.addLayout(bh, r, 3)
            sc = QLabel(f"<b>{x['score']}</b>", alignment=Qt.AlignRight | Qt.AlignVCenter)
            g.addWidget(sc, r, 4)
            cm = QLineEdit(x["cm"], placeholderText=x["ph"])
            cm.setMinimumWidth(150)
            cm.setReadOnly(self.ro)
            cm.textEdited.connect(lambda t, k=x["k"]: self._comment(k, t))
            g.addWidget(cm, r, 5)
            self.w["rows"].append({"btns": btns, "cm": cm, "score": sc, "label": lab})
        g.setColumnStretch(2, 2)
        g.setColumnStretch(5, 2)
        lay.addLayout(g)

        foot = QHBoxLayout()
        foot.addStretch(1)
        self.w["rule"] = QLabel(f"<b>총점</b> <span style='font-size:12px;color:{T["sub"]}'>{escape(v['rule'])}</span>")
        foot.addWidget(self.w["rule"])
        self.w["total"] = QLabel(f"<span style='font-size:18px'><b>{v['total']}</b></span>")
        foot.addWidget(self.w["total"])
        vd = v["verdict"]
        self.w["foot"] = QLabel((badge(vd, R.VD_CLS[vd]) + " " + escape(v["foot"][len(vd):].strip())) if vd else escape(v["foot"]))
        foot.addWidget(self.w["foot"])
        lay.addLayout(foot)
        note = QLineEdit(v["note"], placeholderText="종합 의견 (예: D4 유출원인 미규명 — 검사 공정 누락 원인 보완 후 10/30까지 재제출)")
        note.setReadOnly(self.ro)
        note.textEdited.connect(lambda t: self._field("note", t))
        lay.addWidget(note)
        self.w["note"] = note

    # ---- 조작 ----
    def _changed(self) -> None:
        self.render()
        self.on_change()

    def add(self) -> None:
        E.add_eval(self.db, self.f)
        self._changed()

    def pick(self, i: int) -> None:
        E.pick(self.f, i)
        self.render()

    def score(self, k: str, val) -> None:
        E.set_ev(self.f, k, val)
        self._changed()

    def delete(self) -> bool:
        if not self.ask(E.del_question(self.f)):
            return False
        E.del_eval(self.f)
        self._changed()
        return True

    def _field(self, key: str, value: str) -> None:
        e = E.cur(self.f)
        if self.ro or e is None or (e.get(key) or "") == value:
            return
        E.set_field(self.f, key, value)
        self._changed()

    def _comment(self, k: str, value: str) -> None:
        E.set_comment(self.f, k, value)
        self._changed()

