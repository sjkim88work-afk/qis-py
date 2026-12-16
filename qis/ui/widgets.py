"""공통 화면 부품 — 패널(흰 칸) · 도구 줄 · 세로선. 여러 화면이 같이 쓴다."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from .flow import FlowRow


def page() -> tuple[QWidget, QVBoxLayout]:
    w = QWidget(objectName="page")
    v = QVBoxLayout(w)
    v.setContentsMargins(20, 20, 20, 20)
    v.setSpacing(10)
    return w, v


def panel() -> tuple[QFrame, QVBoxLayout]:
    f = QFrame(objectName="panel")
    v = QVBoxLayout(f)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(0)
    return f, v


def toolbar() -> tuple[QWidget, FlowRow]:
    """거르기 · 도구 줄. 좁으면 다음 줄로 내림 (v6.1 `.row` flex-wrap) — 이 줄 때문에 창이 넓어지지 않게."""
    w = QWidget(objectName="toolbar")
    w.setAttribute(Qt.WA_StyledBackground, True)
    h = FlowRow(w)
    h.setContentsMargins(12, 8, 12, 8)
    h.setSpacing(6)
    return w, h


def vline() -> QFrame:
    f = QFrame(objectName="vline")
    f.setFixedWidth(1)
    return f


def number(n: int, bad: bool = False) -> QLabel:
    """요약 숫자: 0 이면 회색, 지연(bad)이면 빨강, 그 밖은 검정 (v6 의 현장 도구 모양과 같음)."""
    name = "numZero" if not n else ("numBad" if bad else "num")
    return QLabel(f"{n:,}", objectName=name)


def grow_text(e, min_h: int, max_h: int = 360):
    """긴 글 칸 (QPlainTextEdit) 이 글에 맞춰 자람 — min_h 부터 max_h 까지, 넘으면 안에서 스크롤 (v6.1 textarea 의 높이 조절 대신).
    전에는 높이를 고정해 긴 글이 작은 칸 안에서만 보였음."""
    def fit(*_a):
        lines = max(1.0, e.document().documentLayout().documentSize().height())
        extra = 2 * e.frameWidth() + int(2 * e.document().documentMargin()) + 8
        e.setFixedHeight(max(min_h, min(max_h, int(lines * e.fontMetrics().lineSpacing()) + extra)))
    e.document().documentLayout().documentSizeChanged.connect(fit)
    fit()
    return e
