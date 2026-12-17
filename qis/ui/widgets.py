"""공통 화면 부품 — 패널(흰 칸) · 도구 줄 · 세로선. 여러 화면이 같이 쓴다."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import theme
from .flow import FlowRow


def _new() -> bool:
    return theme.CURRENT[0] == "new"


def page() -> tuple[QWidget, QVBoxLayout]:
    w = QWidget(objectName="page")
    v = QVBoxLayout(w)
    if _new():                       # 새 스타일 (디자인-5): 넓은 여백 · 카드 사이 간격 (위는 주 창 화면 머리가 띄움)
        v.setContentsMargins(28, 10, 28, 24)
        v.setSpacing(14)
    else:
        v.setContentsMargins(20, 20, 20, 20)
        v.setSpacing(10)
    return w, v


def panel() -> tuple[QFrame, QVBoxLayout]:
    f = QFrame(objectName="panel")
    v = QVBoxLayout(f)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(0)
    return f, v


def list_panel() -> tuple[QFrame, QVBoxLayout]:
    """목록 화면의 거르기 줄 + 표 상자. v6.1: 흰 패널 하나 (panel 과 같음).
    새 스타일 (디자인-5): 상자는 투명, 거르기 줄과 표가 따로 둥근 카드 (사이 12px)."""
    f, v = panel()
    if _new():
        f.setObjectName("listBox")
        v.setSpacing(12)
    return f, v


def add_title(row, text: str) -> QLabel | None:
    """화면 안 큰 제목 (v6.1 20px). 새 스타일은 주 창 화면 머리가 같은 이름을 크게 그리므로 넣지 않음 (두 번 나오지 않게)."""
    if _new():
        return None
    lab = QLabel(f"<b style='font-size:20px'>{text}</b>")
    row.addWidget(lab)
    return lab


def segment(row, buttons: list[QPushButton]) -> None:
    """보기 단추 (checkable · autoExclusive) 를 줄에 넣음. 새 스타일: 회색 틀 안 붙은 단추 (세그먼트), 고른 것은 흰 칸.
    v6.1: 단추를 그대로 줄에 (전과 같음)."""
    if not _new():
        for b in buttons:
            row.addWidget(b)
        return
    box = QWidget(objectName="seg")
    box.setAttribute(Qt.WA_StyledBackground, True)
    h = QHBoxLayout(box)
    h.setContentsMargins(3, 3, 3, 3)
    h.setSpacing(2)
    for b in buttons:
        h.addWidget(b)
    row.addWidget(box)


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
