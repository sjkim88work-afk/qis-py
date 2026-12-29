"""진행 현황의 보드 · 타임라인 그림 — 나누는 규칙은 qis/domain/prog_view.py. 보기만 하고, 건을 누르면 opened(목록 순번) 을 알림."""
from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractScrollArea, QFrame, QHBoxLayout, QLabel, QScrollArea, QToolTip, QVBoxLayout, QWidget

from ...i18n import tr
from ...domain import prog_view as PV
from ..gone import gone
from ..theme import T


class Card(QFrame):
    """보드의 건 하나. 누름 · Enter · Space 로 엶."""
    opened = Signal(int)

    def __init__(self, i: int, x: dict, owner: str, due_html: str, sel: bool, late: bool):
        super().__init__(objectName="progCard")
        self.i = i
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f"{x['name']} {x['st']}")
        self.setToolTip(x["title"])
        edge = T["pri"] if sel else T["line2"]
        left = f"border-left:4px solid {T['bad']};" if late else ""
        self.setStyleSheet(f"#progCard{{background:{T['card']};border:1px solid {edge};{left}border-radius:{T['r_btn']}px}}"
                           f"#progCard:hover,#progCard:focus{{border-color:{T['pri']}}}")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(3)
        name = QLabel(x["name"], textFormat=Qt.PlainText, wordWrap=True)
        name.setStyleSheet("font-weight:600")
        v.addWidget(name)
        for t in (x["st"], " / ".join(z for z in (x["sup"], owner) if z)):
            if t:
                v.addWidget(QLabel(t, objectName="muted", textFormat=Qt.PlainText, wordWrap=True))
        v.addWidget(QLabel(due_html, textFormat=Qt.RichText))

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.opened.emit(self.i)

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.opened.emit(self.i)
        else:
            super().keyPressEvent(e)


class BoardView(QScrollArea):
    opened = Signal(int)

    def __init__(self):
        super().__init__(widgetResizable=True, frameShape=QFrame.NoFrame)
        self.cards: list[Card] = []
        self.cols: list[tuple[str, list[int]]] = []

    def draw(self, cols, cells: list[dict], rows: list[dict], due: list[str], sel, empty: str) -> None:
        at = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        self.cols, self.cards = cols, []
        w = QWidget(objectName="progBoard")
        w.setStyleSheet(f"#progBoard{{background:{T['card']}}}")
        h = QHBoxLayout(w)
        h.setContentsMargins(12, 12, 12, 12)
        h.setSpacing(10)
        if not rows:
            h.addWidget(QLabel(empty, objectName="muted", alignment=Qt.AlignCenter))
            cols = []
        for name, idx in cols:
            box = QFrame(objectName="progCol")
            box.setStyleSheet(f"#progCol{{background:{T['grp_bg']};border:none;border-radius:{T['r_group']}px}}")
            box.setMinimumWidth(210)
            box.setMaximumWidth(380)
            v = QVBoxLayout(box)
            v.setContentsMargins(8, 8, 8, 8)
            v.setSpacing(8)
            head = QLabel(f"{name}  {len(idx)}", textFormat=Qt.PlainText)
            head.setStyleSheet("font-weight:600")
            v.addWidget(head)
            for i in idx:
                c = Card(i, cells[i], str(rows[i].get("owner") or ""), due[i], bool(sel and sel["id"] == rows[i]["id"]), bool(rows[i]["late"]))
                c.opened.connect(self.opened)
                v.addWidget(c)
                self.cards.append(c)
            v.addStretch(1)
            h.addWidget(box, 1)
        old = self.takeWidget()
        self.setWidget(w)
        gone(old)                       # 카드를 누른 처리 중일 수 있어 바로 지우지 않음
        w.layout().activate()
        self.horizontalScrollBar().setValue(at[0])
        self.verticalScrollBar().setValue(at[1])


class TimelineView(QAbstractScrollArea):
    """왼쪽 이름 칸과 위쪽 날짜 줄은 고정, 오른쪽 막대만 굴림. 보이는 줄만 그림."""
    opened = Signal(int)
    HEAD, ROW = 34, 46

    def __init__(self):
        super().__init__(frameShape=QFrame.NoFrame)
        self.px = 10
        self.tl: list[dict] = []
        self.cells: list[dict] = []
        self.sel = self.cur = -1
        self.empty = ""
        self.d0 = self.d1 = self.today = date.today()
        self._placed = False
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("진행 현황 타임라인")
        self.viewport().setMouseTracking(True)

    # ---- 자리 ----
    def name_w(self) -> int:
        return max(150, min(300, self.viewport().width() // 3))

    def x_of(self, d: str) -> float:
        k = min(max(date.fromisoformat(d), self.d0), self.d1)
        return self.name_w() + (k - self.d0).days * self.px - self.horizontalScrollBar().value()

    def row_at(self, y: float) -> int:
        i = int((y - self.HEAD + self.verticalScrollBar().value()) // self.ROW)
        return i if y >= self.HEAD and 0 <= i < len(self.tl) else -1

    def _bars(self) -> None:
        w, h = self.viewport().width() - self.name_w(), self.viewport().height() - self.HEAD
        hb, vb = self.horizontalScrollBar(), self.verticalScrollBar()
        hb.setRange(0, max(0, ((self.d1 - self.d0).days + 1) * self.px - w))
        hb.setPageStep(max(1, w))
        hb.setSingleStep(self.px * 7)
        vb.setRange(0, max(0, len(self.tl) * self.ROW - h))
        vb.setPageStep(max(1, h))
        vb.setSingleStep(self.ROW)

    def go_today(self) -> None:
        self._bars()
        w = self.viewport().width() - self.name_w()
        self.horizontalScrollBar().setValue((self.today - self.d0).days * self.px - w // 2)

    def set_zoom(self, px: int) -> None:
        self.px = px
        self.go_today()
        self.viewport().update()

    def draw(self, tl: list[dict], cells: list[dict], sel: int, today: str, span: tuple[str, str], empty: str) -> None:
        old = self.d0
        self.tl, self.cells, self.sel, self.empty = tl, cells, sel, empty
        self.cur = sel if sel >= 0 else min(self.cur, len(tl) - 1)
        self.today = date.fromisoformat(today[:10])
        self.d0, self.d1 = (date.fromisoformat(x) for x in span)
        keep = self.horizontalScrollBar().value() + (old - self.d0).days * self.px      # 거르기로 처음 날짜가 바뀌어도 보던 날짜 그대로
        self._bars()
        if self._placed:
            self.horizontalScrollBar().setValue(keep)
        self.viewport().update()

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        if not self._placed:
            self._placed = True
            self.go_today()

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self._bars()

    def scrollContentsBy(self, _dx, _dy):  # noqa: N802
        self.viewport().update()

    # ---- 누름 · 키 ----
    def mouseReleaseEvent(self, e):  # noqa: N802
        i = self.row_at(e.position().y())
        if e.button() == Qt.LeftButton and i >= 0:
            self.cur = i
            self.opened.emit(i)

    def mouseMoveEvent(self, e):  # noqa: N802
        self.viewport().setCursor(Qt.PointingHandCursor if self.row_at(e.position().y()) >= 0 else Qt.ArrowCursor)

    def keyPressEvent(self, e):  # noqa: N802
        k = e.key()
        if k in (Qt.Key_Up, Qt.Key_Down) and self.tl:
            self.cur = max(0, min(len(self.tl) - 1, self.cur + (1 if k == Qt.Key_Down else -1)))
            vb, y = self.verticalScrollBar(), self.cur * self.ROW
            if y < vb.value():
                vb.setValue(y)
            elif y + self.ROW > vb.value() + vb.pageStep():
                vb.setValue(y + self.ROW - vb.pageStep())
            self.viewport().update()
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and 0 <= self.cur < len(self.tl):
            self.opened.emit(self.cur)
        else:
            super().keyPressEvent(e)

    def tip(self, i: int) -> str:
        x, t = self.cells[i], self.tl[i]
        return "\n".join([x["name"], x["st"]] + ([PV.mark_text(m) for m in t["marks"]] or ["날짜 없음"]))

    def viewportEvent(self, e):  # noqa: N802
        if e.type() == QEvent.ToolTip:
            i = self.row_at(e.pos().y())
            QToolTip.showText(e.globalPos(), self.tip(i) if i >= 0 else "", self.viewport())
            return True
        return super().viewportEvent(e)

    # ---- 그리기 ----
    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        W, H, nw = self.viewport().width(), self.viewport().height(), self.name_w()
        p.fillRect(0, 0, W, H, QColor(T["card"]))
        if not self.tl:
            p.setPen(QColor(T["sub"]))
            p.drawText(QRect(0, 0, W, H), Qt.AlignCenter, tr(self.empty))
            return
        base = QFont(self.font())
        bold = QFont(base)
        bold.setBold(True)
        first = self.verticalScrollBar().value() // self.ROW
        vis = range(first, min(len(self.tl), first + H // self.ROW + 2))
        ys = {i: self.HEAD + i * self.ROW - self.verticalScrollBar().value() for i in vis}
        for i in vis:
            if i == self.sel or (i == self.cur and self.hasFocus()):
                p.fillRect(0, ys[i], W, self.ROW, QColor(T["pri2"]))
        # 날짜 눈금 · 막대 (이름 칸 밖만)
        p.save()
        p.setClipRect(nw, 0, W - nw, H)
        d = self.d0
        while d <= self.d1:
            monthly = self.px < 8
            if (d.day == 1) if monthly else (d.weekday() == 0):
                x = self.x_of(d.isoformat())
                if -80 < x < W + 1:
                    p.setPen(QColor(T["line"]))
                    p.drawLine(QPointF(x, 0), QPointF(x, H))
                    p.setPen(QColor(T["sub"]))
                    p.drawText(QRectF(x + 4, 0, 80, self.HEAD), Qt.AlignVCenter | Qt.AlignLeft,
                               f"{d.year}.{d.month}" if monthly else f"{d.month}/{d.day}")
            d += timedelta(days=1)
        p.setClipRect(nw, self.HEAD, W - nw, H - self.HEAD)
        tx = self.x_of(self.today.isoformat())
        p.setPen(QPen(QColor(T["ink"]), 1, Qt.DashLine))
        p.drawLine(QPointF(tx, self.HEAD), QPointF(tx, H))
        for i in vis:
            t, mid = self.tl[i], ys[i] + self.ROW / 2
            if not t["start"]:
                p.setPen(QColor(T["sub"]))
                p.drawText(QRectF(nw + 10, ys[i], 200, self.ROW), Qt.AlignVCenter | Qt.AlignLeft, tr("날짜 없음"))
                continue
            late = any(m["late"] for m in t["marks"])
            a, b = self.x_of(t["start"]), self.x_of(t["end"])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T["red_bg"] if late else T["pri2"]))
            if i == self.sel and not late:
                p.setBrush(QColor(T["card"]))
            p.drawRoundedRect(QRectF(a - 7, mid - 8, b - a + 14, 16), 8, 8)
            for m in t["marks"]:
                x = self.x_of(m["d"])
                col = QColor(T["bad"] if m["late"] else T["ok"] if m["done"] else T["pri"])
                p.setPen(QPen(col, 2))
                p.setBrush(col if m["late"] or m["done"] else QColor(T["card"]))
                if m["late"]:                       # 색을 못 가려도 알아보게 지연은 마름모
                    p.drawPolygon(QPolygonF([QPointF(x, mid - 6), QPointF(x + 6, mid), QPointF(x, mid + 6), QPointF(x - 6, mid)]))
                else:
                    p.drawEllipse(QPointF(x, mid), 4, 4)
        p.restore()
        # 이름 칸
        p.setPen(QColor(T["line"]))
        p.drawLine(0, self.HEAD - 1, W, self.HEAD - 1)
        p.drawLine(nw, 0, nw, H)
        p.save()
        p.setClipRect(0, self.HEAD, W, H - self.HEAD)
        for i in vis:
            y, x = ys[i], self.cells[i]
            p.setPen(QColor(T["line"]))
            p.drawLine(0, y + self.ROW - 1, W, y + self.ROW - 1)
            for f, col, txt, dy in ((bold, T["ink"], x["name"], 4), (base, T["sub"], " / ".join(z for z in (x["st"], x["sup"]) if z), 23)):
                p.setFont(f)
                p.setPen(QColor(col))
                p.drawText(QRect(12, y + dy, nw - 20, 19), Qt.AlignVCenter | Qt.AlignLeft,
                           p.fontMetrics().elidedText(tr(txt), Qt.ElideRight, nw - 20))
        p.restore()
        if nw < tx < W:
            p.setFont(bold)
            r = QRectF(tx - 20, 7, 40, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T["ink"]))
            p.drawRoundedRect(r, 4, 4)
            p.setPen(QColor(T["card"]))
            p.drawText(r, Qt.AlignCenter, tr("오늘"))
