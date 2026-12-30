"""용어 풀이: 용어 옆 ⓘ (올리거나 누르면 짧은 풀이) 와 '용어 · 도움말' 창. 풀이 글은 qis/domain/terms.py 한 곳에만 있다."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QToolButton, QToolTip, QVBoxLayout, QWidget

from ..domain import terms as TM
from ..i18n import tr
from .fit import fit_dialog
from .theme import T


def tip_html(names: list[str]) -> str:
    """풀이 말풍선 (이미 화면 말로 바꾼 글)."""
    return "".join(f"<p style='margin:2px 0'><b>{escape(tr(k))}</b><br>{escape(tr(TM.TEXT[k]))}</p>" for k in names)


class TermHint(QToolButton):
    """ⓘ — 마우스를 올리거나 누르면 (키보드는 Space) 풀이가 나옴."""

    def __init__(self, *names: str):
        super().__init__(objectName="termHint", cursor=Qt.PointingHandCursor)
        self.setText("ⓘ")
        self.setAutoRaise(True)
        self.clicked.connect(self.pop)
        self.set_terms(list(names))

    def set_terms(self, names: list[str]) -> None:
        self.names = names
        self.setToolTip(tip_html(names))
        self.setAccessibleName(" · ".join(tr(k) for k in names))

    def pop(self) -> None:
        QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), self.toolTip(), self, msecShowTime=20_000)


class HelpWindow(QDialog):
    """용어 · 도움말 — 일의 순서와 모든 용어. 다른 화면을 쓰면서 옆에 열어 둘 수 있음 (막지 않는 창)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("용어 · 도움말")
        fit_dialog(self, 640, 720, "help")
        v = QVBoxLayout(self)
        self.q = QLineEdit(placeholderText="용어 찾기 (예: FAR)", clearButtonEnabled=True)
        self.q.textChanged.connect(lambda _: self.draw())
        v.addWidget(self.q)
        sc = QScrollArea(widgetResizable=True)
        body = QWidget()
        bv = QVBoxLayout(body)
        self.text = QLabel(wordWrap=True, textFormat=Qt.RichText, alignment=Qt.AlignTop | Qt.AlignLeft)
        self.text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bv.addWidget(self.text)
        bv.addStretch(1)
        sc.setWidget(body)
        v.addWidget(sc, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        c = QPushButton("닫기")
        c.clicked.connect(self.close)
        bar.addWidget(c)
        v.addLayout(bar)
        self.draw()

    def draw(self) -> None:
        q = self.q.text()
        out = []
        if not q.strip():
            out.append(f"<h3>{escape(tr('일의 순서'))}</h3><ol style='margin:0'>")
            out += [f"<li style='margin-bottom:6px'><b>{escape(tr(k))}</b><br>{escape(tr(v))}</li>" for k, v in TM.FLOW]
            out.append("</ol>")
        found = TM.find(q)
        for g, items in found:
            out.append(f"<h3>{escape(tr(g))}</h3>")
            out += [f"<p style='margin:0 0 8px 0'><b>{escape(tr(k))}</b><br><span style='color:{T['sub']}'>{escape(tr(v))}</span></p>" for k, v in items]
        if not found:
            out.append(f"<p>{escape(tr('찾는 용어가 없습니다.'))}</p>")
        self.text.setText("".join(out))



def with_hint(text: str, *names: str) -> QWidget:
    """칸 이름 + ⓘ."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(2)
    h.addWidget(QLabel(text))
    h.addWidget(TermHint(*names))
    h.addStretch(1)
    return w
