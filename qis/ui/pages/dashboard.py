"""대시보드 — 0단계: 데이터 건수만 보임.

지연 · 미완료 · 미종결 같은 판정 숫자는 1단계(업무 규칙 이전)가 끝난 뒤 v6 과 같은 규칙으로 채운다.
그 전에 단순 계산으로 숫자를 보이면 v6 과 다른 숫자가 나와 혼선이 생기므로 보이지 않는다.
"""
from __future__ import annotations

from datetime import date
from typing import Callable

from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ...db import Store
from ..widgets import number, page, panel

AREAS = [
    ("이슈 관리", "접수 · 분류 · 신속대응", [("issues", "이슈", "issue"), ("qrqcs", "신속대응", "qrqc")]),
    ("부적합 관리", "불량 · NCR / 8D · RCA", [("defects", "불량", "defect"), ("ncrs", "NCR", "ncr"), ("cases", "RCA", "case")]),
    ("정기검사 관리", "협력사 부품 정기검사", [("inspections", "검사 기록", "insp")]),
    ("기준정보", "협력사 · 부품 · 입고", [("suppliers", "협력사", "master"), ("parts", "부품", "master"), ("receipts", "입고", "sup")]),
]


class DashboardPage(QWidget):
    def __init__(self, store: Store, go: Callable[[str], None]):
        super().__init__(objectName="page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        w, v = page()
        outer.addWidget(w)
        box, pv = panel()
        top = QHBoxLayout()
        top.setContentsMargins(14, 12, 14, 12)
        top.addWidget(QLabel("대시보드", objectName="title"))
        top.addSpacing(10)
        company = (store.settings().get("company") or "품질정보시스템")
        top.addWidget(QLabel(f"{company} · {date.today().isoformat()}", objectName="muted"))
        top.addStretch(1)
        pv.addLayout(top)
        sep = QWidget(objectName="toolbar")
        sep.setFixedHeight(1)
        pv.addWidget(sep)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        counts = store.counts()
        for col, (title, note, rows) in enumerate(AREAS):
            cell = QWidget()
            if col < len(AREAS) - 1:
                cell.setStyleSheet("QWidget#cell{border-right:1px solid #D8DCE3}")
            cell.setObjectName("cell")
            cv = QVBoxLayout(cell)
            cv.setContentsMargins(12, 10, 12, 12)
            cv.addWidget(QLabel(f"{title} <span style='color:#5B6577;font-weight:400'>{note}</span>", objectName="cardTitle"))
            for coll, label, key in rows:
                r = QHBoxLayout()
                b = QPushButton(label)
                b.setFlat(True)
                b.setStyleSheet("QPushButton{border:0;text-align:left;padding:3px 0}QPushButton:hover{color:#007A78}")
                b.clicked.connect(lambda _=False, k=key: go(k))
                r.addWidget(b, 1)
                r.addWidget(number(counts.get(coll, 0)))
                cv.addLayout(r)
            cv.addStretch(1)
            grid.addWidget(cell, 0, col)
        pv.addLayout(grid)
        v.addWidget(box)
        v.addWidget(QLabel("0단계: 기록 건수만 보입니다. 지연 · 미종결 같은 판정 숫자는 업무 규칙을 옮긴 뒤(1단계) v6 과 같은 결과로 보입니다.",
                           objectName="muted"))
        v.addStretch(1)
