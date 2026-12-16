"""줄바꿈 줄 (FlowRow) — 칸이 한 줄에 안 들어가면 다음 줄로 내림 (v6.1 의 `.row` · `.cz .bar` 의 flex-wrap:wrap).

QHBoxLayout 처럼 addWidget · addStretch · addSpacing 을 쓴다. 다른 점:
- 너비가 모자라면 다음 줄로. 높이는 heightForWidth 로 (줄 수에 맞춤).
- 한 줄에서 남는 너비는 늘어나는 칸이 나눠 가짐: addStretch 자리 · stretch 를 준 칸 · 가로로 늘어나는 칸 (검색칸 QLineEdit 등).
  칸의 최대 너비는 넘지 않음. 늘어나는 칸이 없으면 왼쪽에 붙임.
- 가장 작은 너비 = 가장 넓은 칸 하나 (줄 전체의 합이 아님) → 이 줄 때문에 창이 넓어지지 않음.
- 칸을 지우거나 새로 만들지 않고 위치만 바꿈 (값 · 포커스 · 탭 순서 그대로).
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QSizePolicy, QSpacerItem, QWidget, QWidgetItem


class FlowRow(QLayout):
    def __init__(self, parent: QWidget | None = None, spacing: int = 6):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._stretch: list[int] = []          # 칸마다 늘어나는 몫 (0 = 늘지 않음, 가로로 늘어나는 칸은 1)
        self._hfw: dict[int, int] = {}
        self.setSpacing(spacing)

    # ---- QHBoxLayout 과 같은 쓰임 ----
    def addWidget(self, w: QWidget, stretch: int = 0, alignment=None) -> None:   # noqa: N802 (Qt 이름)
        self.addChildWidget(w)
        self._add(QWidgetItem(w), stretch)

    def addStretch(self, stretch: int = 1) -> None:  # noqa: N802
        self._add(QSpacerItem(0, 0, QSizePolicy.Expanding, QSizePolicy.Minimum), max(1, stretch))

    def addSpacing(self, size: int) -> None:  # noqa: N802
        self._add(QSpacerItem(size, 0, QSizePolicy.Fixed, QSizePolicy.Minimum), 0)

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802
        self._add(item, 0)

    def _add(self, item: QLayoutItem, stretch: int) -> None:
        self._items.append(item)
        self._stretch.append(stretch)
        self.invalidate()

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):  # noqa: N802
        if 0 <= i < len(self._items):
            self._stretch.pop(i)
            it = self._items.pop(i)
            self.invalidate()
            return it
        return None

    def invalidate(self) -> None:
        self._hfw.clear()
        super().invalidate()

    # ---- 크기 ----
    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        if width not in self._hfw:
            self._hfw[width] = self._place(QRect(0, 0, width, 0), apply=False)
        return self._hfw[width]

    def _margins(self) -> tuple[int, int, int, int]:
        m = self.contentsMargins()
        return m.left(), m.top(), m.right(), m.bottom()

    def minimumSize(self) -> QSize:  # noqa: N802
        l, t, r, b = self._margins()
        shown = list(self._shown())
        w = max((it.minimumSize().width() for it in shown), default=0)
        h = max((it.minimumSize().height() for it in shown), default=0)
        return QSize(w + l + r, h + t + b)              # 높이는 한 줄 — 실제 높이는 heightForWidth (줄 수만큼)

    def sizeHint(self) -> QSize:  # noqa: N802
        l, t, r, b = self._margins()
        shown = list(self._shown())
        w = sum(it.sizeHint().width() for it in shown) + self.spacing() * max(0, len(shown) - 1)
        h = max((it.sizeHint().height() for it in shown), default=0)
        return QSize(w + l + r, h + t + b)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._place(rect, apply=True)

    def lines(self, width: int | None = None) -> int:
        """너비 width (없으면 지금 너비) 에서 몇 줄인지 (시험 · 확인용)."""
        l, _, r, _ = self._margins()
        return len(self._lines(max(0, (self.geometry().width() if width is None else width) - l - r)))

    # ---- 배치 ----
    def _shown(self):
        return (it for it in self._items if not it.isEmpty() or isinstance(it, QSpacerItem))

    def _lines(self, inner: int) -> list[list[int]]:
        """칸 번호를 줄별로 나눔 (sizeHint 너비 기준, 앞에서부터 채움)."""
        sp = self.spacing()
        lines: list[list[int]] = [[]]
        used = 0
        for i, it in enumerate(self._items):
            if it.isEmpty() and not isinstance(it, QSpacerItem):
                continue
            w = it.sizeHint().width()
            if lines[-1] and used + sp + w > inner and any(not isinstance(self._items[j], QSpacerItem) for j in lines[-1]):
                lines.append([])
                used = 0
            used += (sp if lines[-1] else 0) + w
            lines[-1].append(i)
        return [ln for ln in lines if ln]

    def _widths(self, line: list[int], inner: int) -> list[int]:
        """한 줄의 칸 너비: sizeHint 에서 시작해 남는 너비를 늘어나는 칸이 나눠 가짐 (최대 너비까지). 넘치면 최소 너비까지 줄임."""
        items = [self._items[i] for i in line]
        ws = [it.sizeHint().width() for it in items]
        room = inner - sum(ws) - self.spacing() * (len(items) - 1)
        if room < 0:                                        # 한 칸이 줄보다 넓음 → 최소 너비까지 줄임
            for k, it in enumerate(items):
                cut = min(-room, ws[k] - it.minimumSize().width())
                if cut > 0:
                    ws[k] -= cut
                    room += cut
            return ws
        weight = []
        for i, it in zip(line, items):
            s = self._stretch[i]
            if not s and it.widget() is not None and it.widget().sizePolicy().horizontalPolicy().value & QSizePolicy.PolicyFlag.ExpandFlag.value:
                s = 1
            weight.append(s)
        live = [k for k, s in enumerate(weight) if s]
        while room > 0 and live:
            tot = sum(weight[k] for k in live)
            give = room
            nxt = []
            for k in live:
                add = give * weight[k] // tot
                cap = items[k].maximumSize().width() - ws[k]
                if add >= cap:
                    add = cap
                else:
                    nxt.append(k)
                ws[k] += add
                room -= add
            if nxt == live:                                 # 나머지 (나눗셈 끝수) 는 앞 칸에
                if room > 0:
                    ws[live[0]] += room
                    room = 0
                break
            live = nxt
        return ws

    def _place(self, rect: QRect, apply: bool) -> int:
        l, t, r, b = self._margins()
        inner = max(0, rect.width() - l - r)
        sp = self.spacing()
        y = rect.y() + t
        lines = self._lines(inner)
        for li, line in enumerate(lines):
            ws = self._widths(line, inner)
            hs = []
            for i, w in zip(line, ws):
                it = self._items[i]
                hs.append(it.heightForWidth(w) if it.hasHeightForWidth() else it.sizeHint().height())
            lh = max(hs, default=0)
            if apply:
                x = rect.x() + l
                for i, w, h in zip(line, ws, hs):
                    self._items[i].setGeometry(QRect(QPoint(x, y + (lh - h) // 2), QSize(w, h)))
                    x += w + sp
            y += lh + (sp if li < len(lines) - 1 else 0)
        return y + b - rect.y()
