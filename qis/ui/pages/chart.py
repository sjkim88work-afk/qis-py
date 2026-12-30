"""그림표 한 칸 (막대 · 파레토) — KPI · 협력사 품질 · COPQ 가 같이 씀. 그림 (SVG) 은 qis/domain/dash_report.py 가 v6.1 과 같게 만든다."""
from __future__ import annotations

import re
from html import escape, unescape

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QSizePolicy, QWidget

from ...domain import dash_report as DR
from ...i18n import on, tr, tr_html

_BAR = re.compile(r"(<title>(.*?): [^<]*</title></rect><text [^>]*>[^<]*</text><text [^>]*>)[^<]*</text>")


def _cut(t: str, n: int) -> str:
    return t if len(t) <= n else t[:n - 1].rstrip(" (/·") + "…"


class Chart(QWidget):
    """그림표 한 칸 — v6.1 과 같은 SVG (qis/domain/dash_report.py) 를 칸 너비로 다시 그림 (v6 fitCharts 처럼 글자 · 막대가 늘어나지 않게)."""

    def __init__(self, card: dict):
        super().__init__()
        self.card = card
        self.h = 230 if card["kind"] == "bar" else 250
        self.setFixedHeight(self.h)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._w = None
        self._r = None

    def svg(self) -> str:
        """화면용: Qt 의 SVG 그리기는 paint-order 를 몰라 누적% 글자의 흰 테두리가 글자를 덮으므로 그 테두리만 뺌 (PDF 는 v6 그대로)."""
        s = DR.card_svg(self.card, max(200, self.width())).replace(' stroke="#fff" stroke-width="3" paint-order="stroke"', "")
        if on() and self.card["kind"] == "pareto":      # 막대 이름은 이미 잘려 있음 — 온전한 이름 (<title>) 을 옮긴 뒤 막대 간격에 맞춰 자름
            n = max(6, int((self.width() - 88) / max(1, min(8, s.count("<title>"))) / 6.2))
            s = _BAR.sub(lambda m: m[1] + escape(_cut(tr(unescape(m[2])), n)) + "</text>", s)
        return tr_html(s)

    def empty(self) -> bool:
        return self.card["kind"] == "pareto" and not DR.has_data(self.card["map"])

    def paintEvent(self, e):
        p = QPainter(self)
        if self.empty():
            p.setPen(Qt.gray)
            p.drawText(self.rect(), Qt.AlignCenter, tr("해당 기간 데이터 없음"))
            return
        w = max(200, self.width())
        if self._w != w:
            self._w, self._r = w, QSvgRenderer(QByteArray(self.svg().encode("utf-8")))
        self._r.render(p, QRectF(0, 0, w, self.h))
