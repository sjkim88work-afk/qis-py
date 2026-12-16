"""RCA 원인분석 도구 화면 — v6.1 27b causeHTML 의 '분석 도구 고르기' 와 워크시트 9가지 (wsHTML).

칸 · 계산 · 단추는 qis/domain/rca_ana.py 의 보기 (v6.1 과 같은 결과 — 골든) 를 그대로 그린다.
칸은 v6 처럼 벗어나면 (고르기는 고르면, 체크는 누르면) 바로 저장하고, 다시 그리기는 미룬다 (RCA 창의 다른 칸과 같음).
"""
from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from ...domain import rca_ana as A
from ..flow import FlowRow
from ..grid import AutoGrid
from ..theme import T
from ..widgets import grow_text

if TYPE_CHECKING:
    from .rca_case import CaseDialog

RED = T["red2"]
STY = {"color:var(--red)": f"color:{RED}", "color:var(--amb)": f"color:{T['warn']}", A.RED_B: f"color:{RED};font-weight:600"}


def _idx(c: dict) -> int:
    """칸 경로의 줄 번호 (rows.3.text → 3)."""
    return int(c["p"].split(".")[1])


class Tools:
    """한 번 그릴 때의 도구 상자 — 칸을 만들면 RCA 창의 칸 목록 (dlg.w) 에 'ana:번호:경로' 로 넣음 (다시 그린 뒤 포커스)."""

    def __init__(self, dlg: "CaseDialog"):
        self.dlg = dlg
        self.ro = dlg.ro

    # ---- 칸 ----
    def ctl(self, aid: str, c: dict) -> QWidget:
        dlg, key = self.dlg, f"ana:{aid}:{c['p']}"
        if "ck" in c:
            w = QCheckBox()
            w.setChecked(c["ck"])
            w.setEnabled(not self.ro)
            w.toggled.connect(lambda on, p=c["p"]: dlg.ana_set(aid, p, bool(on)))
        elif "o" in c:
            w = QComboBox()
            for v, lab in c["o"]:
                w.addItem(lab, v)
            w.setCurrentIndex(max(0, w.findData(c["v"])))
            w.setEnabled(not self.ro)
            w.setFocusPolicy(Qt.StrongFocus)
            w.installEventFilter(dlg._wheel)
            if c["st"]:
                w.setStyleSheet(STY.get(c["st"], ""))
            w.activated.connect(lambda _=0, w=w, p=c["p"], v0=c["v"]: dlg.ana_set(aid, p, w.currentData()) if w.currentData() != v0 else None)
        else:
            w = QLineEdit(c["v"])
            w.setPlaceholderText(c.get("ph", ""))
            w.setReadOnly(self.ro)
            w.editingFinished.connect(lambda w=w, p=c["p"], v0=c["v"]: dlg.ana_set(aid, p, w.text()) if w.text() != v0 and w.isModified() else None)
        dlg.w[key] = w
        return w

    def area(self, aid: str, c: dict) -> QWidget:
        from .rca_case import _Area
        w = _Area(c["v"])
        w.setPlaceholderText(c.get("ph", ""))
        w.setReadOnly(self.ro)
        grow_text(w, 64)          # 글에 맞춰 자람 (마감 2)
        w.left.connect(lambda w=w, p=c["p"], v0=c["v"]: self.dlg.ana_set(aid, p, w.toPlainText()) if w.toPlainText() != v0 else None)
        self.dlg.w[f"ana:{aid}:{c['p']}"] = w
        return w

    def btn(self, label: str, fn, danger: bool = False) -> QPushButton:
        b = QPushButton(label)
        if danger:
            b.setObjectName("danger")
        b.clicked.connect(lambda _=False: fn())
        if self.ro:
            b.hide()          # 레이아웃에 넣기 전에 setVisible(True) 하면 따로 창으로 뜸
        return b

    def add_b(self, aid: str, kind: str, label: str, parent: str = "", cat: str = "") -> QPushButton:
        return self.btn(label, lambda: self.dlg.ana_add_item(aid, kind, parent, cat))

    def del_b(self, aid: str, lst: str, i: int) -> QPushButton:
        b = self.btn("✕", lambda: self.dlg.ana_del_item(aid, lst, i), danger=True)
        b.setToolTip("삭제")
        b.setFixedWidth(30)
        return b

    @staticmethod
    def lab(t: str, muted: bool = False, bold: bool = False) -> QLabel:
        q = QLabel(t, wordWrap=True)
        if muted:
            q.setObjectName("muted")
        if bold:
            q.setStyleSheet("font-weight:600")
        return q

    def table(self, heads: list[str], rows: list[list]) -> QGridLayout:
        """표 — 머리 글과 줄 (칸 · 글 · 단추)."""
        g = QGridLayout()
        g.setHorizontalSpacing(6)
        g.setVerticalSpacing(3)
        for j, h in enumerate(heads):
            g.addWidget(self.lab(h, bold=True), 0, j)
        for i, r in enumerate(rows, 1):
            for j, x in enumerate(r):
                if x is not None:
                    g.addWidget(x if isinstance(x, QWidget) else self.lab(str(x)), i, j)
        return g

    def bar(self, bs: list) -> QHBoxLayout:
        h = QHBoxLayout()
        for b in bs:
            h.addWidget(b)
        h.addStretch(1)
        return h

    # ---- 고르기 ----
    def picker(self, v: QVBoxLayout, t: dict) -> None:
        hint = escape(t["hint"])
        if t["rec"]:
            hint = hint.replace("권장 표시는", f"<span style='color:{T['ok']}'>권장</span> 표시는")
        v.addWidget(QLabel(f"<b>{escape(t['head'])}</b> <span style='color:{T['sub']}'>{hint}</span>", textFormat=Qt.RichText, wordWrap=True))
        g = FlowRow()                                    # v6 .cz .guide flex-wrap (마감 2 — 예전 4열 고정)
        for s, k, n in t["guide"]:
            b = QPushButton(f"{s} → {n}", flat=True)
            b.setStyleSheet(f"text-align:left;border:1px solid {T['box']};border-radius:10px;padding:2px 8px")
            b.clicked.connect(lambda _=False, k=k: self.dlg.ana_add(k))
            b.setEnabled(not self.ro)
            g.addWidget(b)
        v.addLayout(g)
        g = AutoGrid(cols=3, narrow=(900, 1))            # v6 .cz .tools 3열, 화면 900 이하 1열
        v.addLayout(g)
        for x in t["tools"]:
            b = QPushButton(("[권장] " if x["rec"] else "") + f"{x['name']}  ({x['lv']})\n{x['when']}")
            b.setStyleSheet("text-align:left;padding:6px" + (f";border:1px solid {T['ok']}" if x["rec"] else ""))
            b.setProperty("tool", x["key"])
            b.clicked.connect(lambda _=False, k=x["key"]: self.dlg.ana_add(k))
            b.setEnabled(not self.ro)
            g.add(b)

    # ---- 워크시트 ----
    def ws(self, w: dict) -> QFrame:
        aid, dlg = w["id"], self.dlg
        box = QFrame(objectName="ws")
        box.setStyleSheet(f"QFrame#ws{{border:1px solid {T['box']};border-radius:{T['r_group']}px}}")
        box.setProperty("aid", aid)
        bv = QVBoxLayout(box)
        h = QHBoxLayout()
        h.addWidget(QLabel(f"<b>{escape(w['name'])}</b> <span style='color:{T['sub']}'>{escape(w['sub'])}</span>", textFormat=Qt.RichText))
        h.addStretch(1)
        if not w["collapsed"]:
            b = QPushButton("작성 방법 보기" if w["hideHow"] else "작성 방법 접기")
            b.clicked.connect(lambda _=False: dlg.ana_toggle(aid, "hideHow"))
            h.addWidget(b)
        b = QPushButton("펼치기" if w["collapsed"] else "접기")
        b.clicked.connect(lambda _=False: dlg.ana_toggle(aid, "collapsed"))
        h.addWidget(b)
        if not self.ro:
            b = QPushButton("삭제", objectName="danger")
            b.clicked.connect(lambda _=False: dlg.ana_del(aid))
            h.addWidget(b)
        bv.addLayout(h)
        if w["collapsed"]:
            return box
        if w["how"] is not None:
            how = QLabel("<ol style='margin:0'>" + "".join(f"<li>{escape(x)}</li>" for x in w["how"]) + "</ol>", textFormat=Qt.RichText, wordWrap=True)
            how.setStyleSheet(f"background:{T['bg']};padding:4px")
            bv.addWidget(how)
        getattr(self, "b_" + str(w["tool"]), lambda *a: None)(bv, aid, w["body"])
        if w["tool"] == "5why":
            bv.addLayout(self.bar([self.btn(b[8], lambda b=b: dlg.ana_apply(aid, b[6], b[7])) for b in w["btns"] if b[0] == "anaApply"]))
        else:
            bv.addWidget(self.lab("이 도구로 얻은 결론", muted=True))
            bv.addWidget(self.area(aid, w["concl"][0]))
            bv.addLayout(self.bar([self.btn(b[8], lambda b=b: dlg.ana_apply(aid, b[6], b[7])) for b in w["btns"] if b[0] == "anaApply"]))
        return box

    def b_5why(self, v, aid, b):
        v.addWidget(self.lab("문제 정의", muted=True))
        v.addWidget(self.ctl(aid, b["problem"]))
        two = QHBoxLayout()
        for k, title in (("occ", "발생 — 왜 만들어졌나"), ("esc", "유출 — 왜 못 걸렀나")):
            rows = [[f"Why {i + 1}", self.lab(r["q"], muted=True), self.ctl(aid, r["c"][0])] for i, r in enumerate(b[k])]
            g = self.table([title, "", "답 (확인된 사실)"], rows)
            g.setColumnStretch(2, 1)
            two.addLayout(g, 1)
        v.addLayout(two)
        v.addWidget(self.lab("근거 자료 (측정 데이터 · 사진 · 재현 시험)", muted=True))
        v.addWidget(self.ctl(aid, b["evidence"]))

    def b_isnot(self, v, aid, b):
        v.addLayout(self.table(["", "질문", "IS (나타난 것)", "IS NOT (나타날 수 있었는데 안 나타난 것)", "차이점", "가능 원인"],
                               [[self.lab(r["g"], bold=True), self.lab(r["q"], muted=True)] + [self.ctl(aid, c) for c in r["c"]] for r in b["rows"]]))
        v.addWidget(self.lab("원인 후보 검증", bold=True))
        v.addLayout(self.table(["순위", "가능 원인", "근거 (차이점)", "검증 방법", "결과", ""],
                               [[r["n"]] + [self.ctl(aid, c) for c in r["c"]] + [self.del_b(aid, "cands", _idx(r["c"][0]))] for r in b["cands"]]))
        v.addLayout(self.bar([self.add_b(aid, "cand", "+ 후보 추가")]))

    def b_timeline(self, v, aid, b):
        v.addWidget(self.lab("분석 기간", muted=True))
        v.addWidget(self.ctl(aid, b["period"]))
        v.addLayout(self.table(["일시", "사건 · 작업", "담당 · 설비", "상태", "비고", ""],
                               [[self.ctl(aid, c) for c in r] + [self.del_b(aid, "rows", _idx(r[0]))] for r in b["rows"]]))
        v.addLayout(self.bar([self.add_b(aid, "tl", "+ 사건 추가")]))
        v.addWidget(self.lab("정상 → 이상 경계에서 찾은 변화점", bold=True))
        v.addLayout(self.table(["변화 시점", "변화 내용", "4M+1E", "영향도", "가능 원인", ""],
                               [[self.ctl(aid, c) for c in r] + [self.del_b(aid, "changes", _idx(r[0]))] for r in b["changes"]]))
        v.addLayout(self.bar([self.add_b(aid, "tlc", "+ 변화점 추가")]))

    def b_change(self, v, aid, b):
        v.addLayout(self.table(["구분", "항목", "변화 전", "변화 후", "영향도", "확인 결과", ""],
                               [[self.lab(r["cat"], bold=True)] + [self.ctl(aid, c) for c in r["c"]] + [self.del_b(aid, "items", _idx(r["c"][0]))]
                                for r in b["items"]]))
        v.addLayout(self.bar([self.add_b(aid, "chg", f"+ {k}", cat=k) for k in A.CHG_CATS]))

    def b_fishbone(self, v, aid, b):
        v.addWidget(self.lab("결과 (특성)", muted=True))
        v.addWidget(self.ctl(aid, b["effect"]))
        g = AutoGrid(cols=3, narrow=(900, 1), fill=True)   # v6 .cz .fbg 3열, 화면 900 이하 1열
        v.addLayout(g)
        for x in b["cats"]:
            f = QFrame(objectName="fbc")
            f.setStyleSheet(f"QFrame#fbc{{border:1px solid {T['box2']};border-radius:{T['r_group']}px}}")
            fv = QVBoxLayout(f)
            fv.addWidget(QLabel(f"<b>{escape(x['cat'])}</b> <span style='color:{T['sub']}'>{x['n']}</span>", textFormat=Qt.RichText))
            for r in x["rows"]:
                h = QHBoxLayout()
                h.addWidget(self.ctl(aid, r[0]), 1)
                h.addWidget(self.ctl(aid, r[1]))
                h.addWidget(self.del_b(aid, "rows", _idx(r[0])))
                fv.addLayout(h)
            fv.addLayout(self.bar([self.add_b(aid, "fb", "+ 원인", cat=x["cat"])]))
            fv.addStretch(1)
            g.add(f)

    def _tree(self, v, aid, b, fta: bool):
        for r in b["tree"]:
            h = QHBoxLayout()
            h.addSpacing(r["d"] * 26)
            h.addWidget(QLabel("└" if r["d"] else "•"))
            h.addWidget(self.ctl(aid, r["c"][0]), 1)
            if r["leaf"]:
                h.addWidget(QLabel(f"<span style='color:{T['sub']}'>기본원인</span>", textFormat=Qt.RichText))
            mid = self.ctl(aid, r["c"][1])
            if fta and r["leaf"]:
                mid.setFixedWidth(78)
            h.addWidget(mid)
            h.addWidget(self.ctl(aid, r["c"][2]))
            h.addWidget(self.add_b(aid, "node", "+ 하위", parent=r["id"]))
            h.addWidget(self.del_b(aid, "nodes", r["i"]))
            v.addLayout(h)
        if b["empty"]:
            v.addWidget(self.lab(b["empty"], muted=True))

    def b_fta(self, v, aid, b):
        g = QGridLayout()
        g.addWidget(self.lab("최상위 사건 (Top event)", muted=True), 0, 0, 1, 2)
        g.addWidget(self.ctl(aid, b["top"]), 1, 0, 1, 2)
        g.addWidget(self.lab("Top 바로 아래 결합", muted=True), 0, 2)
        g.addWidget(self.ctl(aid, b["gate"]), 1, 2)
        g.addWidget(self.lab("최상위 발생 확률 (계산)", muted=True), 0, 3)
        pl = QLabel(f"<b style='font-size:15px'>{escape(b['p'])}</b>" + (f" <span style='color:{T['sub']}'>{escape(b['pNote'])}</span>" if b["pNote"] else ""),
                    textFormat=Qt.RichText, wordWrap=True)
        self.dlg.ana_p = pl
        g.addWidget(pl, 1, 3)
        v.addLayout(g)
        self._tree(v, aid, b, True)
        v.addLayout(self.bar([self.add_b(aid, "node", "+ Top 아래 원인 추가", parent="TOP")]))

    def b_logic(self, v, aid, b):
        g = QGridLayout()
        g.addWidget(self.lab("문제", muted=True), 0, 0)
        g.addWidget(self.ctl(aid, b["head"][0]), 1, 0)
        g.addWidget(self.lab("분해 기준", muted=True), 0, 1)
        g.addWidget(self.ctl(aid, b["head"][1]), 1, 1)
        v.addLayout(g)
        self._tree(v, aid, b, False)
        v.addLayout(self.bar([self.add_b(aid, "node", "+ 1차 가지 추가", parent="TOP")]))
        for c, t in zip(b["mece"], ("같은 수준의 가지끼리 겹치지 않는다 (ME)", "가지를 합치면 빠짐이 없다 (CE)")):
            w = self.ctl(aid, c)
            w.setText(t)
            v.addWidget(w)

    def b_cem(self, v, aid, b):
        v.addWidget(self.lab("관계 강도: 9 강 · 3 중 · 1 약 · 0 없음", muted=True))
        g = QGridLayout()
        g.addWidget(self.lab("원인 후보 (X)", bold=True), 0, 0)
        for j, y in enumerate(b["ys"]):
            cell = QWidget()
            cv = QVBoxLayout(cell)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.addWidget(self.ctl(aid, y["c"][0]))
            h = QHBoxLayout()
            h.addWidget(self.lab("중요도", muted=True))
            h.addWidget(self.ctl(aid, y["c"][1]))
            if y["del"]:
                h.addWidget(self.del_b(aid, "ys", j))
            cv.addLayout(h)
            g.addWidget(cell, 0, j + 1)
        n = len(b["ys"])
        g.addWidget(self.lab("총점", bold=True), 0, n + 1)
        g.addWidget(self.lab("순위", bold=True), 0, n + 2)
        for i, x in enumerate(b["xs"], 1):
            g.addWidget(self.ctl(aid, x["c"][0]), i, 0)
            for j, c in enumerate(x["c"][1:]):
                g.addWidget(self.ctl(aid, c), i, j + 1)
            g.addWidget(QLabel(f"<b>{escape(x['tot'])}</b>", textFormat=Qt.RichText), i, n + 1)
            rk = QLabel(f"<b style='color:{T['pri']}'>1</b>" if x["one"] else escape(x["rank"]), textFormat=Qt.RichText)
            g.addWidget(rk, i, n + 2)
            g.addWidget(self.del_b(aid, "xs", _idx(x["c"][0])), i, n + 3)
        v.addLayout(g)
        bs = [self.add_b(aid, "x", "+ 원인 후보")] + ([self.add_b(aid, "y", "+ 결과 항목 (Y)")] if len(b["ys"]) < 5 else [])
        v.addLayout(self.bar(bs))

    def b_eta(self, v, aid, b):
        g = QGridLayout()
        g.addWidget(self.lab("초기 사건", muted=True), 0, 0)
        g.addWidget(self.ctl(aid, b["head"][0]), 1, 0)
        g.addWidget(self.lab("발생률 (%)", muted=True), 0, 1)
        g.addWidget(self.ctl(aid, b["head"][1]), 1, 1)
        g.setColumnStretch(0, 2)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        v.addLayout(self.table(["순서", "방어 단계 (검출 기회)", "놓칠 확률 (%)", ""],
                               [[r["n"]] + [self.ctl(aid, c) for c in r["c"]] + [self.del_b(aid, "sfs", _idx(r["c"][0]))] for r in b["sfs"]]))
        v.addLayout(self.bar([self.add_b(aid, "sf", "+ 방어 단계")]))
        hint = b["sec"][len("경로별 결과"):].strip()
        v.addWidget(QLabel("<b>경로별 결과</b>" + (f" <span style='color:{T['sub']}'>{escape(hint)}</span>" if hint else ""), textFormat=Qt.RichText))
        rows = []
        for p in b["paths"]:
            sty = f"color:{RED};font-weight:600" if p["out"] else ""
            rows.append([QLabel(f"<span style='{sty}'>{escape(t)}</span>", textFormat=Qt.RichText) for t in p["t"]])
        self.dlg.ana_paths = rows
        v.addLayout(self.table(["경로", "전체 대비 확률", "발생 건 중 비율"], rows))


def draw(dlg: "CaseDialog", v: QVBoxLayout, t: dict, empty_note: str) -> None:
    """원인분석 탭의 도구 고르기 · 워크시트 · '원인 결론' 머리."""
    tl = Tools(dlg)
    tl.picker(v, t)
    dlg.ws_boxes = {}
    if t["ws"]:
        v.addWidget(QLabel(f"<b>{escape(t['ws_head'])}</b>", textFormat=Qt.RichText))
        for w in t["ws"]:
            box = tl.ws(w)
            dlg.ws_boxes[w["id"]] = box
            v.addWidget(box)
    elif empty_note:
        lab = QLabel(empty_note, wordWrap=True)
        lab.setStyleSheet(f"background:{T['bg']};padding:6px;color:{T['ink']}")
        v.addWidget(lab)
    v.addWidget(QLabel(f"<b>{escape(t['concl_head'])}</b> <span style='color:{T['sub']}'>{escape(t['concl_hint'])}</span>", textFormat=Qt.RichText))
