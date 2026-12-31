"""KPI (6단계-바) — v6.1 renderKpi · kpiEdit.

- 연도 (처음은 올해) · '설정표 예시 넣기' (가중치가 있는 KPI 가 없을 때) · 'KPI 추가' · '엑셀'.
- 안내 · 숨긴 KPI (누르면 수정 창) · '{연도} 달성 현황' (종합 점수 · KPI 칸 — 누르면 그 KPI 를 고름) · 고른 KPI 의 추이 그림 ('수정') ·
  KPI 실적 표 (KPI 이름을 눌러도 고름 · 줄마다 '수정') · 월별 불량 (기준월 숫자 넷 · 그림표 — v6.1 대시보드에서 옮김).
- 추가 · 수정 창 (KpiEditDialog): 자동 KPI 는 구분 · 가중치 · 주기 · 그 해 목표 · 숨김, 직접 입력 KPI 는 이름 · 단위 · 방향 · 연간 값 계산 · 그 해 실적
  (월간이면 달 칸, 분기면 분기 칸) 도. 직접 입력 KPI 는 '삭제' (묻고 — 모든 연도의 목표 · 실적도).
글 · 숫자 · 순서 · 그림 · 저장 내용은 qis/domain/kpi.py 가 만든다 (v6.1 과 같음 — tests/test_kpi_golden.py · test_kpi2_golden.py).
qis.db 에 쓰는 것은 설정 문서 하나 (settings.kpi 만 바꾼 설정 — 다른 칸은 그대로). 저장이 거부되면 qis.db · 메모리 모두 그대로. 보기 전용이면 쓰는 단추를 숨김.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer
from typing import Callable

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ...i18n import tr_html
from ...domain import again
from ...domain import Db
from ...domain import dash as D
from ...domain import dash_report as DR
from ...domain import kpi as K
from ...domain.defect_form import _html_num
from ..acts import ActRunner
from ..fit import fit_dialog
from ..flow import FlowRow
from ..grid import AutoGrid
from ..month import MonthEdit
from ..rich import badge
from ..theme import T
from ..undo import Track
from ..widgets import Combo, NoteLabel, list_panel, page, toolbar
from .defect_form import save_changes
from .issue_form import _confirm
from .chart import Chart
from .issues import KPI_COL, Kpi
from .sup import ID_ROLE, _fit, _item, _table
from ..gone import gone

HIT = {"ok": T["ok"], "bad": T["bad"], "warn": T["warn"]}
UI_DLG: dict[str, Callable] = {}     # 시험에서 창을 띄우기 전에 손댐: 'edit'


class KpiTile(Kpi):
    def set(self, k: dict, on: bool = False) -> None:
        self.key = k["key"]
        self.l.setText(escape(k.get("name", k["l"])) + (f" <span style='color:{T['sub']}'>{escape(k['weight'])}</span>" if k.get("weight") else ""))
        if "num" in k:
            num, unit = k["num"], k["unit"]
        else:                                                   # 종합 점수 '57.1 / 108.5'
            num, _, rest = k["v"].partition(" / ")
            unit = "/ " + rest
        self.v.setText(f"<b style='font-size:{T['kpi_num']}px;color:{HIT.get(k['cls'], T['ink'])}'>{escape(num)}</b>"
                       f"<span style='font-size:12px'> {escape(unit)}</span>")
        sub = escape(k["s"])
        if k.get("red"):
            sub = sub.replace(escape(k["red"]), f"<span style='color:{HIT['bad']}'>{escape(k['red'])}</span>", 1)
        self.s.setText(sub)
        self.setToolTip(k.get("title", ""))
        self.setCursor(Qt.PointingHandCursor if k["key"] else Qt.ArrowCursor)
        line = T["pri"] if on else T["line"]
        self.setStyleSheet(f"QFrame#kpi{{background:{T['card']};border:{2 if on else 1}px solid {line};border-radius:{T['r_card']}px}}")


class MonthTile(Kpi):
    """이번 달 발생 한 칸 — 0 이면 약하게 (v6 .kpi.z)."""

    def set(self, k: dict) -> None:
        self.l.setText(k["l"])
        col = T["sub"] if k["cls"] == "z" else KPI_COL.get(k["cls"], T["ink"])
        self.v.setText(f"<b style='font-size:{T['kpi_num']}px;color:{col}'>{escape(k['v'])}</b>")
        self.s.setText(k["s"])
        self.setToolTip("누르면 해당 목록으로")


class KpiChart(QWidget):
    """고른 KPI 의 추이 — v6.1 과 같은 SVG (kpi_chart_svg) 를 칸 너비로 다시 그림."""

    def __init__(self, row: dict):
        super().__init__()
        self.row = row
        self.setFixedHeight(230)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._w, self._r = None, None

    def svg(self) -> str:
        return tr_html(K.kpi_chart_svg(self.row, max(200, self.width())))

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


class KpiPage(ActRunner, QWidget):
    def __init__(self, db: Db, writer=None, readonly_reason: str = "", nav=None):
        super().__init__(objectName="page")
        self.db, self.writer, self.readonly_reason = db, writer, readonly_reason
        self.ro = readonly_reason or ("" if writer is not None else "이 DB 에는 저장할 수 없습니다")
        self.year, self.sel = db.today[:4], None
        self.nav = nav or (lambda key, filt=None: None)
        self._filling = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        sc = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        sc.setWidget(w)
        outer.addWidget(sc)
        box, pv = list_panel()
        bar, bh = toolbar()
        bh.addWidget(QLabel("<b>연도</b>"))
        self.year_box = Combo()
        self.year_box.currentIndexChanged.connect(self._year)
        bh.addWidget(self.year_box)
        bh.addStretch(1)
        self.ids = None                                         # 시험: 새 KPI 번호 (없으면 uid)
        self.btn_preset = _btn("설정표 예시 넣기", self.preset)
        self.btn_add = _btn("+ KPI 등록", lambda: self.open_edit(None), primary=True)
        self.btn_exp = _btn("엑셀 내보내기", self.export)
        for b in (self.btn_preset, self.btn_add, self.btn_exp):
            bh.addWidget(b)
        pv.addWidget(bar)
        self.help = QLabel(wordWrap=True, objectName="muted", textFormat=Qt.RichText)      # escape 한 글 (따옴표가 &quot; 로 보이지 않게)
        self.help.setContentsMargins(12, 6, 12, 8)
        self.help.linkActivated.connect(self.open_edit)
        pv.addWidget(self.help)
        self.status_msg = NoteLabel()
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
        self.chart_edit = _btn("수정", lambda: self.open_edit(self.view.get("sel")))
        cv.removeWidget(self.chart_title)
        head = QHBoxLayout()                                    # 제목 옆에 '수정' (v6 과 같음)
        head.addWidget(self.chart_title)
        head.addStretch(1)
        head.addWidget(self.chart_edit)
        cv.insertLayout(0, head)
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
        v.addWidget(self._month_box())
        self.charts = AutoGrid(cols=2, narrow=(1000, 1), hgap=10, vgap=10, fill=True)   # v6 .g2 2열, 화면 1000 이하 1열
        v.addLayout(self.charts)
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
            hid = "<br>숨긴 자동 KPI: " + " · ".join(f"<a href='{escape(k or '')}'>{escape(n)}</a>" for n, k in V["hid"])
        self.help.setText(escape(K.HELP) + hid)
        self._fill_tiles(V)
        self._fill_chart(V)
        self._fill_table(V)
        self._fill_month()

    # ---- 월별 불량 (v6.1 대시보드의 '이번 달 발생' 과 그림표를 옮김) ----
    def m(self) -> str:
        return self.month.m()

    def _month_box(self) -> QFrame:
        fr = QFrame(objectName="panel")
        fv = QVBoxLayout(fr)
        fv.setContentsMargins(12, 10, 12, 10)
        hd = QHBoxLayout()
        hd.addWidget(QLabel("<b>월별 불량</b>"))
        hd.addSpacing(8)
        hd.addWidget(QLabel("기준월"))
        self.month = MonthEdit(self.db.today)
        self.month.picked.connect(lambda: self.m() != self._mon_shown and self._fill_month())
        hd.addWidget(self.month)
        hd.addStretch(1)
        fv.addLayout(hd)
        self.mon_row = FlowRow()
        fv.addLayout(self.mon_row)
        self.mon_tiles: list[MonthTile] = []
        self.chart_views: list[Chart] = []
        return fr

    def _fill_month(self) -> None:
        m = self._mon_shown = self.m()
        for t in self.mon_tiles:
            t.setParent(None)
            gone(t)
        self.mon_tiles = []
        for k in D.month_kpis(self.db, m):
            t = MonthTile(lambda a=k["go"]: self.run(a))
            t.set(k)
            t.setMinimumWidth(170)
            self.mon_row.addWidget(t, 1)
            self.mon_tiles.append(t)
        while self.charts.count():
            it = self.charts.takeAt(0)
            if it.widget():
                it.widget().hide()               # 지우기 전 한 순간 (0,0) 에 남아 그려지지 않게
                gone(it.widget())
        self.chart_views = []
        for n, c in enumerate(DR.chart_cards(self.db, m)):
            fr = QFrame(objectName="panel")
            fv = QVBoxLayout(fr)
            fv.setContentsMargins(12, 8, 12, 8)
            hd = QHBoxLayout()
            hd.addWidget(QLabel(f"<b>{escape(c['h'])}</b>"))
            hd.addStretch(1)
            if c.get("btn"):
                b = _btn(c["btn"]["t"], lambda a=c["btn"]["go"]: self.run(a))
                b.setToolTip("협력사 품질을 이 달 기간으로 엶")
                hd.addWidget(b)
            fv.addLayout(hd)
            cv = Chart(c)
            self.chart_views.append(cv)
            fv.addWidget(cv)
            self.charts.addWidget(fr, n // 2, n % 2)

    def _fill_tiles(self, V: dict) -> None:
        self.tiles_title.setText(f"<b>{escape(V['h3'])}</b>")
        for t in self.tiles:
            t.setParent(None)
            gone(t)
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
            gone(self.chart)
            self.chart = None
        self.chart_box.setVisible(V["chart"] is not None)
        if V["chart"] is None:
            return
        self.chart_title.setText(f"<b>{escape(V['chart']['h3'])}</b>")
        self.chart_edit.setVisible(not self.ro and isinstance(V["sel"], str) and bool(V["sel"]))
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
            if not self.ro and isinstance(x["key"], str) and x["key"]:       # 번호 없는 (망가진) 직접 입력 KPI 는 고치지 않음
                b = QPushButton("수정")
                b.clicked.connect(lambda _=False, k=x["key"]: self.open_edit(k))
                t.setCellWidget(r, 21, b)
        _fit(t)
        bar = t.horizontalScrollBar().sizeHint().height()          # 아래에 월별 불량이 붙어 표가 눌리지 않게 — 줄을 모두 보임 (화면이 내려감)
        t.setMinimumHeight(t.horizontalHeader().height() + sum(t.rowHeight(i) for i in range(t.rowCount())) + bar + 4)

    def _cell_clicked(self, r: int, c: int) -> None:
        it = self.table.item(r, 1)
        if c == 1 and it is not None and it.data(ID_ROLE) is not None:
            self.select(it.data(ID_ROLE))

    # ---- 엑셀 ----
    def export(self) -> bool:
        from .rcv import save_file
        return save_file(self, *K.export_kpi(self.db, self.year), notify=self.note)

    # ---- 추가 · 수정 · 예시 ----
    def open_edit(self, key) -> "KpiEditDialog | None":
        if self.ro:
            return None
        if K.edit_form(self.db, key or None, self.year) is None:
            return None
        dlg = KpiEditDialog(self.db, self.writer, key or None, self.year, parent=self, notify=self.note, ids=self.ids)
        if "edit" in UI_DLG:
            UI_DLG["edit"](dlg)
        dlg.exec()
        if dlg.saved:
            if dlg.sel is not None:
                self.sel = dlg.sel
            self.refresh()
        return dlg

    def preset(self) -> bool:
        if self.ro:
            return False
        a = K.PRESET_ASK
        if not _confirm(self, a["title"], a["msg"], ok=a["ok"]):
            return False
        r = again.build(self.db, self, "preset", lambda: K.kpi_preset(self.db, self.ids))
        tr = Track(self.db, self.writer)
        ok, err, warns = tr.save(r.changes, main=("doc", "settings"))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            self.refresh()
            return False
        tr.offer("KPI 설정표 예시를 넣었습니다")              # v6 offerUndo(snap, 'KPI 설정표 예시를 넣었습니다') — 10초 안에 되돌리기
        self.note(" · ".join([r.message, *warns]))
        self.refresh()
        return True


def _num_text(t: str) -> str:
    """type=number 칸처럼 숫자 모양이 아니면 빈 칸."""
    return _html_num(t.strip())


class KpiEditDialog(QDialog):
    """v6 kpiEdit — KPI 추가 · 수정 창."""

    def __init__(self, db: Db, writer, key, year: str, parent=None, notify=None, ids=None):
        super().__init__(parent)
        self.db, self.writer, self.key, self.year, self.ids = db, writer, key, year, ids
        self.notify = notify or (lambda m: None)
        self.saved, self.deleted, self.sel = False, False, None
        fm = self.fm = K.edit_form(db, key, year)
        vals = fm["vals"]
        self.setWindowTitle(fm["title"])
        fit_dialog(self, 560, 620 if not fm["auto"] else 380, key="kpi_edit")
        v = QVBoxLayout(self)
        self.ed: dict[str, QLineEdit] = {}
        self.cb: dict[str, QComboBox] = {}
        if fm["auto"]:
            note = QLabel(escape(fm["note"]), wordWrap=True, objectName="muted")
            v.addWidget(note)
        form = QFormLayout()
        v.addLayout(form)

        def line(name, value, ph=""):
            e = QLineEdit(value)
            e.setPlaceholderText(ph)
            self.ed[name] = e
            return e

        def combo(name, opts, cur):
            c = Combo()
            for k, t in opts:
                c.addItem(t, k)
            i = c.findData(cur)
            c.setCurrentIndex(i if i >= 0 else 0)
            self.cb[name] = c
            return c
        if not fm["auto"]:
            form.addRow("KPI 이름 *", line("name", vals["name"], "예: 협력사 방문 진단 / Level up"))
            form.addRow("단위", line("unit", vals["unit"], "예: 건, %, 점"))
            form.addRow("방향", combo("dir", list(K.KPI_DIR.items()), vals["dir"]))
            form.addRow("연간 값 계산", combo("agg", list(K.KPI_AGG.items()), vals["agg"]))
        form.addRow("구분", combo("group", K.GRP_OPTS, vals["group"]))
        form.addRow("가중치 (%) — 종합 점수에 씀 · 비우면 0", line("weight", vals["weight"]))
        form.addRow("주기", combo("period", list(K.KPI_PER.items()), vals["period"]))
        form.addRow(f"{fm['target_label']} — {fm['target_hint']}", line("target", vals["target"]))
        self.hide_box = None
        self.mbox = self.qbox = None
        if fm["auto"]:
            self.hide_box = QCheckBox("이 KPI를 화면에서 숨기기")
            self.hide_box.setChecked(bool(vals["hide"]))
            v.addWidget(self.hide_box)
        else:
            v.addWidget(QLabel(f"<b>{escape(fm['h4'])}</b> <span style='color:{T['sub']}'>비운 칸은 계산에서 뺍니다</span>"))
            self.mbox, self.qbox = QWidget(), QWidget()
            for box, keys, labs, cols in ((self.mbox, K.MONTH_KEYS, [f"{i}월" for i in range(1, 13)], 4),
                                          (self.qbox, K.Q_KEYS, [f"{i}분기" for i in range(1, 5)], 4)):
                g = QGridLayout(box)
                g.setContentsMargins(0, 0, 0, 0)
                for i, (k, lab) in enumerate(zip(keys, labs)):
                    g.addWidget(QLabel(lab), (i // cols) * 2, i % cols)
                    g.addWidget(line(k, vals[k]), (i // cols) * 2 + 1, i % cols)
                v.addWidget(box)
            self.cb["period"].currentIndexChanged.connect(self._per_sw)
            self._per_sw()
        v.addStretch(1)
        bar = QHBoxLayout()
        self.b_del = None
        if fm["can_del"]:
            self.b_del = QPushButton("삭제", objectName="danger")
            self.b_del.clicked.connect(self.delete)
            bar.addWidget(self.b_del)
        bar.addStretch(1)
        b = QPushButton("취소")
        b.clicked.connect(self.reject)
        bar.addWidget(b)
        self.b_save = QPushButton("저장", objectName="primary")
        self.b_save.clicked.connect(self.save)
        bar.addWidget(self.b_save)
        v.addLayout(bar)

    def _per_sw(self, _i=None) -> None:
        """v6 kpiPerSw — 분기면 분기 칸, 아니면 달 칸."""
        q = self.cb["period"].currentData() == "q"
        self.mbox.setVisible(not q)
        self.qbox.setVisible(q)

    def values(self) -> dict:
        f = {k: c.currentData() for k, c in self.cb.items()}
        for k, e in self.ed.items():
            f[k] = e.text() if k in ("name", "unit") else _num_text(e.text())
        f["hide"] = bool(self.hide_box and self.hide_box.isChecked())
        return f

    def save(self) -> bool:
        r = again.build(self.db, self, "save", lambda: K.kpi_save(self.db, self.key, self.values(), self.year, self.ids))
        if r.error:
            QMessageBox.warning(self, "확인하세요", r.error)
            return False
        ok, err, warns = save_changes(self.db, self.writer, r.changes, main=("doc", "settings"))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved, self.sel = True, r.sel
        self.notify(" · ".join([r.message, *warns]))
        self.accept()
        return True

    def delete(self) -> bool:
        a = K.del_ask(self.db, self.key)
        if a is None or not _confirm(self, a["title"], a["msg"], ok=a["ok"]):
            return False
        r = again.build(self.db, self, "delete", lambda: K.kpi_del(self.db, self.key))
        t = Track(self.db, self.writer)
        ok, err, warns = t.save(r.changes, main=("doc", "settings"))
        if not ok:
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved = self.deleted = True
        self.notify(" · ".join([r.message, *warns]))
        t.offer(r.message)                       # 10초 안에 되돌리기 (v6 offerUndo 'KPI를 삭제했습니다')
        self.accept()
        return True
