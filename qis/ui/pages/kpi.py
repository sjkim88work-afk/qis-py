"""KPI (6단계-바1) — v6.1 renderKpi.

- 연도 (처음은 올해) · '엑셀'. 'KPI 추가' · '설정표 예시 넣기' · 줄마다 '수정' 은 6단계-바2 (지금은 꺼 둠).
- 안내 · 숨긴 KPI · '{연도} 달성 현황' (종합 점수 · KPI 칸 — 누르면 그 KPI 를 고름) · 고른 KPI 의 추이 그림 · KPI 실적 표 (KPI 이름을 눌러도 고름).
글 · 숫자 · 순서 · 그림은 qis/domain/kpi.py 가 만든다 (v6.1 과 같음 — tests/test_kpi_golden.py). 이 화면은 qis.db 에 쓰지 않음.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QComboBox, QFrame, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ...domain import Db
from ...domain import kpi as K
from ..flow import FlowRow
from ..rich import badge
from ..theme import T
from ..widgets import page, panel, toolbar
from .issues import Kpi
from .sup import ID_ROLE, _fit, _item, _table

HIT = {"ok": T["ok"], "bad": T["bad"], "warn": T["warn"]}
LATER = "6단계-바2 에서 넣습니다 (지금은 v6.1 에서 하세요)"


class KpiTile(Kpi):
    def set(self, k: dict, on: bool = False) -> None:
        self.key = k["key"]
        self.l.setText(escape(k.get("name", k["l"])) + (f" <span style='color:{T['sub']}'>{escape(k['weight'])}</span>" if k.get("weight") else ""))
        if "num" in k:
            num, unit = k["num"], k["unit"]
        else:                                                   # 종합 점수 '57.1 / 108.5'
            num, _, rest = k["v"].partition(" / ")
            unit = "/ " + rest
        self.v.setText(f"<b style='font-size:20px;color:{HIT.get(k['cls'], T['ink'])}'>{escape(num)}</b>"
                       f"<span style='font-size:12px'> {escape(unit)}</span>")
        sub = escape(k["s"])
        if k.get("red"):
            sub = sub.replace(escape(k["red"]), f"<span style='color:{HIT['bad']}'>{escape(k['red'])}</span>", 1)
        self.s.setText(sub)
        self.setToolTip(k.get("title", ""))
        self.setCursor(Qt.PointingHandCursor if k["key"] else Qt.ArrowCursor)
        line = T["pri"] if on else T["line"]
        self.setStyleSheet(f"QFrame#kpi{{background:#fff;border:{2 if on else 1}px solid {line};border-radius:8px}}")


class KpiChart(QWidget):
    """고른 KPI 의 추이 — v6.1 과 같은 SVG (kpi_chart_svg) 를 칸 너비로 다시 그림."""

    def __init__(self, row: dict):
        super().__init__()
        self.row = row
        self.setFixedHeight(230)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._w, self._r = None, None

    def svg(self) -> str:
        return K.kpi_chart_svg(self.row, max(200, self.width()))

    def paintEvent(self, e):
        p = QPainter(self)
        w = max(200, self.width())
        if self._w != w:
            self._w, self._r = w, QSvgRenderer(QByteArray(self.svg().encode("utf-8")))
        self._r.render(p, QRectF(0, 0, w, 230))


def _btn(text: str, fn, primary: bool = False) -> QPushButton:
    b = QPushButton(text, objectName="primary" if primary else "")
    b.clicked.connect(lambda _=False: fn())
    return b


def _card(title: QLabel) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame(objectName="panel")
    v = QVBoxLayout(f)
    v.setContentsMargins(12, 10, 12, 10)
    v.addWidget(title)
    return f, v


def _hit(text: str, hit: str) -> str:
    return f"<span style='color:{HIT[hit]}'>{text}</span>" if hit in HIT else text


class KpiPage(QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav=None):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.ro = readonly_reason or ("" if writer is not None else "이 DB 에는 저장할 수 없습니다")
        self.year, self.sel = db.today[:4], None
        self._filling = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        sc = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        sc.setWidget(w)
        outer.addWidget(sc)
        box, pv = panel()
        bar, bh = toolbar()
        bh.addWidget(QLabel("<b>연도</b>"))
        self.year_box = QComboBox()
        self.year_box.currentIndexChanged.connect(self._year)
        bh.addWidget(self.year_box)
        bh.addStretch(1)
        self.btn_preset = _btn("설정표 예시 넣기", lambda: None)
        self.btn_add = _btn("KPI 추가", lambda: None, primary=True)
        for b in (self.btn_preset, self.btn_add):
            b.setEnabled(False)
            b.setToolTip(LATER)
        self.btn_exp = _btn("엑셀", self.export)
        for b in (self.btn_preset, self.btn_add, self.btn_exp):
            bh.addWidget(b)
        pv.addWidget(bar)
        self.help = QLabel(wordWrap=True, objectName="muted")
        self.help.setContentsMargins(12, 6, 12, 8)
        pv.addWidget(self.help)
        self.status_msg = QLabel(objectName="muted", wordWrap=True)
        self.status_msg.setContentsMargins(12, 0, 12, 6)
        pv.addWidget(self.status_msg)
        v.addWidget(box)
        # 달성 현황
        self.tiles_title = QLabel()
        tf, tv = _card(self.tiles_title)
        self.tile_row = FlowRow()
        tv.addLayout(self.tile_row)
        self.tiles: list[KpiTile] = []
        v.addWidget(tf)
        # 추이
        self.chart_title = QLabel()
        self.chart_note = QLabel(wordWrap=True, objectName="muted")
        self.chart_box, cv = _card(self.chart_title)
        cv.addWidget(self.chart_note)
        self.chart_holder = QVBoxLayout()
        cv.addLayout(self.chart_holder)
        self.chart: KpiChart | None = None
        v.addWidget(self.chart_box)
        # 실적 표
        tt, tl = _card(QLabel("<b>KPI 실적</b>"))
        self.table = _table(22)
        self.table.setHorizontalHeaderLabels(["구분", "KPI", "가중치", "주기", "단위", "연간 목표"] + [f"{i + 1}월" for i in range(12)]
                                             + ["연간", "달성률", "점수", ""])
        self.table.cellClicked.connect(self._cell_clicked)
        tl.addWidget(self.table)
        v.addWidget(tt)
        v.addStretch(1)
        self.view: dict = {}
        self.refresh()

    def note(self, m: str) -> None:
        self.status_msg.setText(m)

    def _year(self, i: int) -> None:
        if self._filling or i < 0:
            return
        self.year = self.year_box.itemText(i)
        self.refresh()

    def select(self, key) -> None:
        self.sel = key
        self.refresh()

    def refresh(self) -> None:
        V = self.view = K.view(self.db, self.year, self.sel)
        self._filling = True
        self.year_box.clear()
        self.year_box.addItems(V["years"])
        self.year_box.setCurrentIndex(V["year_ix"])
        self._filling = False
        self.btn_preset.setVisible(V["preset"] and not self.ro)
        self.btn_add.setVisible(not self.ro)
        hid = ""
        if V["hid"] and not self.ro:
            hid = "<br>숨긴 자동 KPI: " + " · ".join(escape(n) for n, _ in V["hid"])
        self.help.setText(escape(K.HELP) + hid)
        self._fill_tiles(V)
        self._fill_chart(V)
        self._fill_table(V)

    def _fill_tiles(self, V: dict) -> None:
        self.tiles_title.setText(f"<b>{escape(V['h3'])}</b>")
        for t in self.tiles:
            t.setParent(None)
            t.deleteLater()
        self.tiles = []
        items = ([V["score"]] if V["score"] else []) + V["tiles"]
        for k in items:
            w = KpiTile(lambda key=k["key"]: key and self.select(key))
            w.set(k, bool(k.get("on")))
            w.setMinimumWidth(170)
            self.tile_row.addWidget(w, 1)
            self.tiles.append(w)

    def _fill_chart(self, V: dict) -> None:
        if self.chart is not None:
            self.chart.setParent(None)
            self.chart.deleteLater()
            self.chart = None
        self.chart_box.setVisible(V["chart"] is not None)
        if V["chart"] is None:
            return
        self.chart_title.setText(f"<b>{escape(V['chart']['h3'])}</b>")
        self.chart_note.setText(escape(V["chart"]["note"]))
        self.chart_note.setVisible(bool(V["chart"]["note"]))
        self.chart = KpiChart(V["row"])
        self.chart_holder.addWidget(self.chart)

    def _fill_table(self, V: dict) -> None:
        t = self.table
        t.clearSpans()
        t.clearContents()
        trs = V["trs"]
        t.setRowCount(len(trs))
        for r, x in enumerate(trs):
            if x["span"]:
                t.setItem(r, 0, _item(escape(x["group"] or "-")))
                if x["span"] > 1:
                    t.setSpan(r, 0, x["span"], 1)
            name = escape(x["name"]) + (" " + badge("직접 입력", "mut") if x["custom"] else "")
            if x["sel"]:
                name = f"<b>{name}</b>"
            it = _item(name, rid=x["key"])
            it.setToolTip(x["tip"])
            t.setItem(r, 1, it)
            t.setItem(r, 2, _item(escape(x["weight"]), right=True))
            t.setItem(r, 3, _item(escape(x["period"])))
            t.setItem(r, 4, _item(escape(x["unit"])))
            t.setItem(r, 5, _item(escape(x["target"]), right=True))
            c = 6
            for cell in x["cells"]:
                html = _hit(escape(cell["v"]), cell["hit"])
                if cell["cum"]:
                    html += "<br><span style='font-size:11px'>" + _hit(escape(cell["cum"]["t"]), cell["cum"]["hit"]) + "</span>"
                t.setItem(r, c, _item(html, right=True))
                if cell["span"] > 1:
                    t.setSpan(r, c, 1, cell["span"])
                c += cell["span"]
            t.setItem(r, 18, _item(f"<b>{escape(x['year'])}</b>", right=True))
            t.setItem(r, 19, _item(badge(x["rate"], "ok" if x["rate_ok"] else "bad") if x["rate"] else "", right=True))
            t.setItem(r, 20, _item(escape(x["pts"]), right=True))
        _fit(t)

    def _cell_clicked(self, r: int, c: int) -> None:
        it = self.table.item(r, 1)
        if c == 1 and it is not None and it.data(ID_ROLE) is not None:
            self.select(it.data(ID_ROLE))

    # ---- 엑셀 ----
    def export(self) -> bool:
        from .rcv import save_file
        return save_file(self, *K.export_kpi(self.db, self.year), notify=self.note)
