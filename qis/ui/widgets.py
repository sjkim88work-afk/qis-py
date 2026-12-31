"""공통 화면 부품 — 패널(흰 칸) · 도구 줄 · 세로선. 여러 화면이 같이 쓴다."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..i18n import on, tr
from . import theme
from .flow import FlowRow


def _new() -> bool:
    return theme.CURRENT[0] == "new"


class Combo(QComboBox):
    """입력 창의 고르기 상자. 바퀴로 값이 바뀌지 않음 (날짜 칸은 dates.NoWheelDate).

    Qt 의 고르기 상자는 초점이 없어도 바퀴를 받아 값을 바꾸고 activated 도 보냄 — 창을 내리다 모르고 저장하게 됨.
    바퀴는 바깥 창이 받아 그대로 내려감. 펼친 목록 안의 바퀴는 목록이 받으므로 그대로."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.setFocusPolicy(Qt.StrongFocus)          # 바퀴만 굴려도 초점이 옮겨 오지 않게

    def wheelEvent(self, e) -> None:  # noqa: N802 (Qt 이름)
        e.ignore()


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


def need_text(names: list[str]) -> str:
    """빠진 필수 칸 알림 글 — 한 줄에 하나."""
    return "아래 칸을 채운 뒤 저장하세요.\n\n" + "\n".join(f"· {tr(x)}" for x in names)


class EmptyBox(QWidget):
    """빈 목록 자리의 안내: 지금 상태 한 줄 + 다음에 할 일 단추. 목록 표와 번갈아 보임 (show_for)."""

    def __init__(self, table: QWidget):
        super().__init__()
        self.table, self._fn = table, None
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 48, 24, 48)
        v.setSpacing(12)
        self.lab = QLabel(wordWrap=True, alignment=Qt.AlignCenter)
        self.btn = QPushButton(objectName="primary")
        self.btn.clicked.connect(lambda: self._fn and self._fn())
        v.addStretch(1)
        v.addWidget(self.lab)
        v.addWidget(self.btn, 0, Qt.AlignCenter)
        v.addStretch(2)
        self.hide()

    def show_for(self, what: tuple[str, str, Callable] | None) -> None:
        """what: (안내, 단추 글 — 없으면 '', 할 일). None 이면 표를 보임."""
        self.table.setVisible(what is None)
        self.setVisible(what is not None)
        if what:
            self.lab.setText(what[0])
            self.btn.setText(what[1])
            self.btn.setVisible(bool(what[1]))
            self._fn = what[2]


class NoteLabel(QLabel):
    """화면 안 알림 줄 (저장 결과 등). 새 스타일: 글이 없으면 숨겨 빈 줄을 남기지 않음. v6.1: 늘 자리를 둠 (전과 같음).

    새 스타일이고 주 창 안이면 알림은 창 아래쪽 띠 (되돌리기 띠와 같은 자리) 에 몇 초 보였다 사라짐 — 화면마다 자리가 다르고
    눈에 띄지 않던 것을 한 자리로 (2026-12-31 사용성 점검). 이 줄에는 그리지 않지만 text() 는 마지막 알림을 돌려줌.
    spacer=True: 단추 줄 안에서 남는 너비를 차지하는 자리 (숨기지 않음)."""

    def __init__(self, spacer: bool = False):
        super().__init__(objectName="muted", wordWrap=True)
        self.spacer = spacer
        self._said = ""
        if _new() and not spacer:   # v6.1 에서는 건드리지 않음 — 놓기 전에 setVisible(True) 하면 따로 창으로 뜸
            self.hide()

    def _bar(self):
        from .undo import BARS
        w = self.window()
        return next((b for b in BARS if b.parentWidget() is w), None) if _new() else None

    def text(self) -> str:
        return self._said

    def setText(self, t: str) -> None:  # noqa: N802 (Qt 이름)
        self._said = t = t or ""
        bar = self._bar()
        if bar is not None:
            super().setText("")
            if not self.spacer:
                self.hide()
            if t:
                bar.toast(t)
            return
        super().setText(t)
        if _new() and not self.spacer:
            self.setVisible(bool(t))

    def setVisible(self, on: bool) -> None:  # noqa: N802 (Qt 이름)
        super().setVisible(on and not (self._bar() is not None and not self.spacer))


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
        if on():                     # 고르면 굵어짐 — 긴 영문이 잘리지 않게 굵은 글자 몫을 둠
            b.ensurePolished()
            b.setMinimumWidth(b.fontMetrics().horizontalAdvance(tr(b.text())) * 108 // 100 + 32)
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


class _Refit(QObject):
    """grow_text 칸의 크기 · 글꼴 · 스타일이 바뀌면 높이를 다시 잼 (줄바꿈 위치와 줄 높이가 달라지므로)."""
    _EV = (QEvent.Resize, QEvent.Show, QEvent.FontChange, QEvent.StyleChange, QEvent.PolishRequest)

    def __init__(self, e, fit):
        super().__init__(e)
        self._fit = fit

    def eventFilter(self, obj, ev):
        if ev.type() in self._EV:
            self._fit()
        return False


def grow_text(e, min_h: int, max_h: int = 360):
    """긴 글 칸 (QPlainTextEdit) 이 글에 맞춰 자람 — min_h 부터 max_h 까지, 넘으면 안에서 스크롤 (v6.1 textarea 의 높이 조절 대신).
    높이는 실제로 그린 줄 높이 (blockBoundingRect) 의 합 + 칸 테두리 · 안쪽 여백 (스타일시트 padding 포함 — 칸 높이 - 보이는 글 영역 높이).
    전에는 '줄 수 x 글꼴 줄 간격 + 고정 여백' 으로 재서, 스타일시트 여백 · 실제 한글 줄 높이 · 창 크기를 바꾼 뒤 줄바꿈이 빠져
    칸이 글보다 작았음 (긴 진행 기록이 작은 칸 안에서 스크롤로만 보임)."""
    def fit(*_a):
        doc = e.document()
        lay = doc.documentLayout()
        h, b = 0.0, doc.begin()
        while b.isValid():
            h += lay.blockBoundingRect(b).height()
            b = b.next()
        chrome = max(0, e.height() - e.viewport().height())      # 테두리 + padding + 여백
        want = int(h + 2 * doc.documentMargin() + chrome + 2.999)
        want = max(min_h, min(max_h, want))
        if e.height() != want or e.minimumHeight() != want:
            e.setFixedHeight(want)
    tm = QTimer(e)             # 글을 붙여 넣는 중에는 줄 높이가 덜 잡혀 있음 — 한 번에 모아 다음 차례에 잼 (칸과 함께 지워짐)
    tm.setSingleShot(True)
    tm.setInterval(0)
    tm.timeout.connect(fit)

    def later(*_a):
        if not tm.isActive():
            tm.start()
    e.document().documentLayout().documentSizeChanged.connect(later)
    e.document().contentsChanged.connect(later)
    e.installEventFilter(_Refit(e, later))
    fit()
    return e

