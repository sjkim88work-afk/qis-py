"""자동 열 격자 (AutoGrid) — 너비에 따라 열 수가 바뀌는 칸 배치 (v6.1 의 `.fg` · `.fg4` · `.cz .grid` · `.kgs` · `.g2`).

칸(cell) 하나 = 위에서 아래로 쌓는 위젯 몇 개 (보통 이름표 + 입력 칸). add(이름표, 입력, span=1|2|FULL).
- 자동 열 (cols 없음): 열 수 = (너비 + 간격) ÷ (최소 칸 너비 + 간격), cap 으로 상한. v6 `repeat(auto-fit,minmax(190px,1fr))`.
  auto-fit 처럼 칸이 열보다 적으면 빈 열을 접어 있는 칸이 너비를 나눠 가짐.
- 고정 열 (cols=4): 늘 그 열 수. narrow=(너비, 열) 이면 화면 너비가 그 이하일 때 그 열 수 (v6 `@media(max-width:820px)`).
  화면 너비는 창 너비로 봄. 창(대화상자)이면 v6 창 바깥 여백 32 를 더함 (v6 창 너비 = min(1040, 화면 − 32)).
- 모든 열은 같은 너비 (v6 `1fr`). span 이 열 수보다 크면 한 줄 전체. 줄에 안 들어가는 칸은 다음 줄로 (v6 grid 자동 배치).
- 한 줄의 높이 = 그 줄에서 가장 높은 칸. 칸 안의 위젯은 아래쪽에 붙임 (v6 `.fg>label:not(.full){justify-content:flex-end}`) —
  이름표 길이가 달라도 입력 칸 줄이 맞음. 한 줄 전체 칸은 위쪽에 붙임.
- fill=True 면 위젯 하나짜리 칸은 줄 높이를 다 채움 (v6 grid 기본 align-items:stretch — 대시보드 카드).
- 칸의 위젯이 모두 숨겨지면 그 칸 자리를 비움 (다음 칸이 당겨짐).
- 위젯을 지우거나 새로 만들지 않고 위치만 바꿈 (값 · 포커스 · 탭 순서 그대로). 높이는 heightForWidth (줄 수만큼).
- QGridLayout 에서 옮긴 곳을 위해 at=(행, 열) 을 주면 그 순서로 늘어놓음 (넣은 순서와 달라도). full_at 열 이상을 차지하던 칸은 한 줄 전체.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import QDialog, QLayout, QLayoutItem, QWidget, QWidgetItem

FULL = 99            # 한 줄 전체 (v6 `grid-column:1/-1`, `.full`, `.w4`)
DIALOG_PAD = 32      # v6 창 바깥 여백 (fit.PAD_W 와 같음)


class AutoGrid(QLayout):
    def __init__(self, parent: QWidget | None = None, min_w: int = 190, cols: int | None = None,
                 narrow: tuple[int, int] | None = None, cap: int | None = None, hgap: int = 10, vgap: int = 10, inner: int = 3,
                 full_at: int = 0, fill: bool = False):
        super().__init__(parent)
        self.min_w, self.cols, self.narrow, self.cap = min_w, cols, narrow, cap
        self.hgap, self.vgap, self.inner, self.full_at, self.fill = hgap, vgap, inner, full_at, fill
        self._items: list[QLayoutItem] = []
        self._cells: list[tuple[list[int], int]] = []      # (위젯 번호들, span)
        self._keys: list[tuple] = []                        # 늘어놓는 순서 (at 이 없으면 넣은 순서)
        self._hfw: dict[tuple[int, int], int] = {}
        self._last_cols = 0
        self.setContentsMargins(0, 0, 0, 0)

    # ---- 칸 넣기 ----
    def add(self, *widgets: QWidget | None, span: int = 1, at: tuple[int, int] | None = None) -> int:
        """칸 하나를 넣음 (위에서 아래로 쌓을 위젯들 · None 은 건너뜀). at = 옮기기 전 격자의 (행, 열). 돌려줌: 칸 번호."""
        idx = []
        for w in widgets:
            if w is None:
                continue
            self.addChildWidget(w)
            self._items.append(QWidgetItem(w))
            idx.append(len(self._items) - 1)
        if self.full_at and span >= self.full_at:
            span = FULL
        self._cells.append((idx, max(1, span)))
        n = len(self._cells)
        self._keys.append((*at, n) if at is not None else (1 << 30, 0, n))
        self.invalidate()
        return n - 1

    def addWidget(self, w: QWidget, row: int | None = None, col: int = 0, _rs: int = 1, cs: int = 1, *_a) -> None:
        """위젯 하나짜리 칸. QGridLayout 처럼 (행, 열, 행 수, 열 수) 를 주면 그 자리 순서 · 열 수를 씀."""
        self.add(w, span=cs, at=None if row is None else (row, col))

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)
        self._cells.append(([len(self._items) - 1], 1))
        self._keys.append((1 << 30, 0, len(self._cells)))
        self.invalidate()

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):
        if not 0 <= i < len(self._items):
            return None
        it = self._items.pop(i)
        cells, keys = [], []
        for (idx, span), key in zip(self._cells, self._keys):
            idx = [j - (j > i) for j in idx if j != i]
            if idx:
                cells.append((idx, span))
                keys.append(key)
        self._cells, self._keys = cells, keys
        self.invalidate()
        return it

    def invalidate(self) -> None:
        self._hfw.clear()
        super().invalidate()

    # ---- 열 수 ----
    def viewport_width(self) -> int:
        """v6 의 화면 너비 (@media 기준) 에 해당하는 값: 창 너비 (대화상자면 + 32)."""
        p = self.parentWidget()
        win = p.window() if p is not None else None
        if win is None:
            return 0
        return win.width() + (DIALOG_PAD if isinstance(win, QDialog) and not win.isMaximized() else 0)

    def columns(self, width: int | None = None) -> int:
        """너비 width (없으면 지금 너비) 에서 열 수."""
        if width is None:
            width = self.geometry().width()
        m = self.contentsMargins()
        inner = max(0, width - m.left() - m.right())
        if self.cols:
            n = self.cols
            if self.narrow and self.viewport_width() and self.viewport_width() <= self.narrow[0]:
                n = self.narrow[1]
            return n
        n = max(1, (inner + self.hgap) // (min(self.min_w, max(inner, 1)) + self.hgap))
        if self.cap:
            n = min(n, self.cap)
        units = sum(min(s, n) for _, s in self._shown_cells())
        return max(1, min(n, units)) if units else n

    def rows(self, width: int | None = None) -> list[list[tuple[int, int, int]]]:
        """줄별 칸 배치 [(칸 번호, 시작 열, 열 수)] (시험 · 확인용)."""
        if width is None:
            width = self.geometry().width()
        return self._rows(self.columns(width))

    # ---- 크기 ----
    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        key = (width, self.columns(width))                  # 열 수는 창 너비에도 달림
        if key not in self._hfw:
            self._hfw[key] = self._place(QRect(0, 0, width, 0), apply=False)
        return self._hfw[key]

    def minimumSize(self) -> QSize:
        m = self.contentsMargins()
        n = 1 if not self.cols else (self.narrow[1] if self.narrow else self.cols)
        cw = self.min_w if not self.cols else 60
        w = n * cw + self.hgap * (n - 1)
        return QSize(w + m.left() + m.right(), m.top() + m.bottom())

    def sizeHint(self) -> QSize:
        m = self.contentsMargins()
        n = self.cols or self.cap or 4
        cw = max((self._items[j].sizeHint().width() for k, _ in self._shown_cells() for j in self._cells[k][0]), default=self.min_w)
        cw = max(self.min_w if not self.cols else 120, min(cw, 260))
        w = n * cw + self.hgap * (n - 1) + m.left() + m.right()
        return QSize(w, self.heightForWidth(w))

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._place(rect, apply=True)

    # ---- 배치 ----
    def _shown_cells(self):
        for k in sorted(range(len(self._cells)), key=self._keys.__getitem__):
            idx, span = self._cells[k]
            if any(not self._items[j].isEmpty() for j in idx):
                yield k, span

    def _rows(self, n: int) -> list[list[tuple[int, int, int]]]:
        rows: list[list[tuple[int, int, int]]] = [[]]
        col = 0
        for k, span in self._shown_cells():
            s = min(span, n)
            if col + s > n and rows[-1]:
                rows.append([])
                col = 0
            rows[-1].append((k, col, s))
            col += s
        return [r for r in rows if r]

    def _cell_heights(self, k: int, w: int) -> list[int]:
        out = []
        for j in self._cells[k][0]:
            it = self._items[j]
            if it.isEmpty():
                out.append(0)
            else:
                out.append(it.heightForWidth(w) if it.hasHeightForWidth() else it.sizeHint().height())
        return out

    def _place(self, rect: QRect, apply: bool) -> int:
        m = self.contentsMargins()
        inner = max(0, rect.width() - m.left() - m.right())
        n = self.columns(rect.width())
        colw = (inner - self.hgap * (n - 1)) / n if n else inner
        y = rect.y() + m.top()
        rows = self._rows(n)
        for ri, row in enumerate(rows):
            geo = []
            for k, c0, s in row:
                x0 = rect.x() + m.left() + round(c0 * (colw + self.hgap))
                x1 = rect.x() + m.left() + round((c0 + s) * (colw + self.hgap) - self.hgap)
                hs = self._cell_heights(k, x1 - x0)
                shown = [h for j, h in zip(self._cells[k][0], hs) if not self._items[j].isEmpty()]
                geo.append((k, x0, x1 - x0, hs, sum(shown) + self.inner * max(0, len(shown) - 1)))
            rh = max((g[4] for g in geo), default=0)
            if apply:
                for k, x, w, hs, ch in geo:
                    if self.fill and len(hs) == 1:
                        hs = [rh]
                        ch = rh
                    yy = y + (rh - ch if self._cells[k][1] < FULL else 0)
                    for j, h in zip(self._cells[k][0], hs):
                        it = self._items[j]
                        if it.isEmpty():
                            continue
                        mw = it.maximumSize().width()
                        it.setGeometry(QRect(x, yy, min(w, mw), h))
                        yy += h + self.inner
            y += rh + (self.vgap if ri < len(rows) - 1 else 0)
        if apply:
            self._last_cols = n
        return y + m.bottom() - rect.y()
