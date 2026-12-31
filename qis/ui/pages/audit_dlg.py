"""변경 이력 창 — v6.1 관리 화면 '변경 이력' 탭 (qis/web/admin.html renderAudit) 을 창으로.

기간 · 종류 · 동작 · 검색 → 조회. 최근 것부터 200줄씩 ('더 보기'). 대상을 누르면 그 기록 1건의 이력만. CSV 로 저장.
읽기만 함 — 이력은 누구도 고치거나 지울 수 없음 (audit 표 트리거).
"""
from __future__ import annotations

import csv
from html import escape
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from ...domain import audit as AU
from ..dates import DateField
from ..fit import fit_dialog
from ..flow import FlowRow
from ..rich import HtmlDelegate, HTML_ROLE
from ..theme import T
from ..widgets import Combo

HELP = "모든 등록 · 수정 · 삭제가 기록됩니다. 이력은 누구도 고치거나 지울 수 없습니다. 고치기 전 내용은 기록마다 이전 버전으로 보관됩니다."


def _pick_save(parent, title: str, path: str, filt: str) -> str:
    return QFileDialog.getSaveFileName(parent, title, path, filt)[0]


PICK_SAVE = [_pick_save]           # 시험에서 바꿔 끼움


def _chg_html(it: dict) -> str:
    c = AU.changes(it)
    if isinstance(c, str):
        return f"<span style='color:{T['sub']}'>{escape(c)}</span>" if c else ""
    rows = []
    for k, a, b in c:
        if k == "…":
            rows.append(f"<span style='color:{T['sub']}'>{escape(a)}</span>")
            continue
        old = escape(a) if a else f"<span style='color:{T['sub']}'>(없음)</span>"
        new = escape(b) if b else f"<span style='color:{T['sub']}'>(없음)</span>"
        rows.append(f"<b>{escape(k)}</b>: <s style='color:{T['red']}'>{old}</s> → <span style='color:{T['ok']}'>{new}</span>")
    return "<span style='font-size:12px'>" + "<br>".join(rows) + "</span>"


class AuditDialog(QDialog):
    def __init__(self, db_path: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("변경 이력")
        self.db_path = Path(db_path)
        self.f = AU.empty_filter()
        self.items: list[dict] = []
        self.more = False
        v = QVBoxLayout(self)
        v.addWidget(QLabel("<b>변경 이력</b>"))
        v.addWidget(QLabel(HELP, wordWrap=True, objectName="muted"))
        row = FlowRow()
        self.d_from, self.d_to = DateField(), DateField()
        self.coll = Combo()
        self.coll.addItem("모든 종류", "")
        for k, lb in AU.COLL.items():
            self.coll.addItem(lb, k)
        self.act = Combo()
        self.act.addItem("모든 동작", "")
        for k, lb in AU.ACT.items():
            self.act.addItem(lb, k)
        self.q = QLineEdit(placeholderText="검색 (NCR 번호 · 부품 · 내용)")
        self.q.setMinimumWidth(220)
        self.q.returnPressed.connect(self.search)
        self.one = QPushButton("기록 1건만 ✕")
        self.one.setToolTip("누르면 모든 기록의 이력으로")
        self.one.clicked.connect(self.clear_one)
        self.one.hide()
        b_go = QPushButton("조회", objectName="primary")
        b_go.clicked.connect(self.search)
        b_reset = QPushButton("초기화")
        b_reset.clicked.connect(self.reset)
        b_csv = QPushButton("CSV")
        b_csv.clicked.connect(self.save_csv)
        for w in (self.d_from, QLabel("~"), self.d_to, self.coll, self.act, self.q, self.one, b_go, b_reset, b_csv):
            row.addWidget(w)
        v.addLayout(row)
        self.table = QTableWidget(0, len(AU.HEAD))
        self.table.setHorizontalHeaderLabels(AU.HEAD)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setWordWrap(True)
        self.table.setItemDelegate(HtmlDelegate(self.table))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setStretchLastSection(True)
        self.table.cellClicked.connect(self._clicked)
        v.addWidget(self.table, 1)
        bottom = QHBoxLayout()
        self.count = QLabel(objectName="muted")
        bottom.addWidget(self.count)
        bottom.addStretch(1)
        self.b_more = QPushButton("더 보기")
        self.b_more.clicked.connect(lambda: self.load(more=True))
        bottom.addWidget(self.b_more)
        b_close = QPushButton("닫기")
        b_close.clicked.connect(self.accept)
        bottom.addWidget(b_close)
        v.addLayout(bottom)
        fit_dialog(self, 1280, None, key="audit")
        self.load()

    # ---- 조회 ----
    def _read_filters(self) -> None:
        self.f.update({"from": self.d_from.iso(), "to": self.d_to.iso(), "coll": self.coll.currentData() or "",
                       "action": self.act.currentData() or "", "q": self.q.text().strip()})

    def search(self) -> None:
        self._read_filters()
        self.load()

    def reset(self) -> None:
        self.f = AU.empty_filter()
        self.d_from.set_iso("")
        self.d_to.set_iso("")
        self.coll.setCurrentIndex(0)
        self.act.setCurrentIndex(0)
        self.q.clear()
        self.load()

    def clear_one(self) -> None:
        self.f["id"] = ""
        self.load()

    def load(self, more: bool = False) -> None:
        before = self.items[-1]["id"] if more and self.items else 0
        try:
            items = AU.query(self.db_path, self.f, before_id=before)
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 화면에 알림
            self.count.setText(f"불러오지 못했습니다 — {e}")
            return
        self.items = self.items + items if more else items
        self.more = len(items) == AU.PAGE
        self.one.setVisible(bool(self.f.get("id")))
        self._fill()

    def _fill(self) -> None:
        t = self.table
        t.setRowCount(0)
        t.setRowCount(len(self.items) or 1)
        if not self.items:
            it = QTableWidgetItem("이력이 없습니다")
            it.setForeground(Qt.gray)
            t.setItem(0, 0, it)
            t.setSpan(0, 0, 1, len(AU.HEAD))
        else:
            t.clearSpans()
        for r, x in enumerate(self.items):
            act = x.get("action") or ""
            cls = "bad" if act in ("delete", "file.delete", "login.fail") else "ok" if act == "create" else ""
            color = T["red"] if cls == "bad" else T["ok"] if cls == "ok" else T["sub"]
            coll = x.get("coll") or ""
            link = bool(x.get("rec_id") and coll and coll not in ("files", "users"))
            label = escape(str(x.get("label") or x.get("rec_id") or ""))
            cells = [
                (AU.fmt(x.get("ts")), None),
                (x.get("name") or x.get("username") or "", None),
                (None, f"<span style='color:{color};font-weight:600'>{escape(AU.ACT.get(act, act))}</span>"),
                (AU.COLL.get(coll, coll), None),
                (None, f"<a style='color:{T['pri']}'>{label}</a>" if link else label),
                (None, _chg_html(x)),
            ]
            for c, (txt, html) in enumerate(cells):
                it = QTableWidgetItem(txt or "")
                it.setTextAlignment(int(Qt.AlignLeft | Qt.AlignTop))
                if html is not None:
                    it.setData(HTML_ROLE, html)
                if c == 4 and link:
                    it.setToolTip("이 기록의 이력만 보기")
                t.setItem(r, c, it)
        t.resizeColumnsToContents()
        for c, wmax in ((4, 260), (5, 560)):
            t.setColumnWidth(c, min(t.columnWidth(c), wmax))
        t.resizeRowsToContents()
        n = len(self.items)
        self.count.setText(f"{n:,}줄" + (" (더 있음)" if self.more else ""))
        self.b_more.setVisible(self.more)

    def _clicked(self, r: int, c: int) -> None:
        if c != 4 or r >= len(self.items):
            return
        x = self.items[r]
        coll = x.get("coll") or ""
        if not (x.get("rec_id") and coll and coll not in ("files", "users")):
            return
        self.f = {**AU.empty_filter(), "coll": coll, "id": x["rec_id"]}
        self.d_from.set_iso("")
        self.d_to.set_iso("")
        self.coll.setCurrentIndex(max(self.coll.findData(coll), 0))
        self.act.setCurrentIndex(0)
        self.q.clear()
        self.load()

    # ---- CSV ----
    def save_csv(self) -> str:
        from datetime import date
        d = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation) or str(Path.home())
        p = PICK_SAVE[0](self, "CSV 로 저장", str(Path(d) / f"QIS_변경이력_{date.today().isoformat()}.csv"), "CSV (*.csv)")
        if not p:
            return ""
        with open(p, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
            w.writerows(AU.csv_rows(self.items))
        self.count.setText(f"CSV 로 저장했습니다 — {Path(p).name}")
        return p
