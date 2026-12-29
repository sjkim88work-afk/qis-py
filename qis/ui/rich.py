"""표 칸 안의 표시 — v6 목록의 '현장 도구 모양' 배지 (27-plain.css) 를 표 칸에서 그린다.

목록 안의 배지는 색 상자가 아니라 글자색으로만 구분한다:
  ok · mut · C 등급 → 회색 / inf → 검정 / B 등급 → 검정 굵게 / warn → 갈색 굵게 + ■ / bad · A 등급 → 빨강 굵게 + ■
칸의 내용은 작은 HTML 조각(HTML_ROLE)으로 주고, HtmlDelegate 가 그린다.
"""
from __future__ import annotations

import math
from html import escape

from PySide6.QtCore import QEvent, QModelIndex, QSize, Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QPalette, QTextDocument
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolTip

from ..i18n import on, tr, tr_html
from .theme import MONO, T

HTML_ROLE = Qt.UserRole + 10
_RED = T["red"]
_STY = {
    "ok": f"color:{T['sub']}", "mut": f"color:{T['sub']}", "svC": f"color:{T['sub']}",
    "inf": f"color:{T['ink']}", "svB": f"color:{T['ink']};font-weight:600",
    "warn": f"color:{T['warn']};font-weight:600", "bad": f"color:{_RED};font-weight:600", "svA": f"color:{_RED};font-weight:600",
    "link": f"color:{T['pri']};font-family:{MONO};font-size:12px",
}
_DOT = {"warn", "bad", "svA"}


_BG = {"bad": "b_bad", "svA": "b_bad", "warn": "b_warn", "ok": "b_ok", "mut": "b_mut", "svC": "b_mut", "svB": "b_mut"}


def badge(text: str, cls: str) -> str:
    """v6.1 테마: 글자색 + ■ (27-plain.css). 새 스타일: ■ 없이 옅은 바탕 (theme 의 b_* 값이 있을 때)."""
    bg = T.get(_BG.get(cls, ""), "")
    if bg:
        return (f"<span style=\"{_STY.get(cls, '')};background-color:{bg};white-space:nowrap\">"
                f"&nbsp;{escape(text)}&nbsp;</span>")
    dot = "<span style='font-size:9px'>■</span>&nbsp;" if cls in _DOT else ""
    return f"<span style=\"{_STY.get(cls, '')};white-space:nowrap\">{dot}{escape(text)}</span>"


def muted(text: str, size: int = 12) -> str:
    return f"<span style='color:{T['sub']};font-size:{size}px'>{escape(text)}</span>"


class HtmlDelegate(QStyledItemDelegate):
    """HTML_ROLE 이 있는 칸은 HTML 로 그림 (없으면 보통 글)."""

    PAD = 6

    def _doc(self, option: QStyleOptionViewItem, html: str, width: int | None = None) -> QTextDocument:
        doc = QTextDocument()
        doc.setDefaultFont(option.font)
        doc.setDocumentMargin(0)
        doc.setDefaultStyleSheet(f"body{{color:{T['ink']}}}")
        doc.setHtml(tr_html(html))
        if width:
            doc.setTextWidth(width)
        return doc

    def displayText(self, value, locale):
        return tr(value) if isinstance(value, str) else super().displayText(value, locale)

    def helpEvent(self, event, view, option, index):
        tip = index.data(Qt.ToolTipRole) if on() and event.type() == QEvent.ToolTip else None
        if isinstance(tip, str) and tip:
            QToolTip.showText(event.globalPos(), tr(tip), view)
            return True
        return super().helpEvent(event, view, option, index)

    def paint(self, painter, option, index: QModelIndex):
        html = index.data(HTML_ROLE)
        if html is None:
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)
        r = opt.rect.adjusted(self.PAD, 4, -self.PAD, -4)
        doc = self._doc(opt, html, r.width())
        painter.save()
        painter.translate(r.topLeft())
        painter.setClipRect(r.translated(-r.topLeft()))
        ctx = QAbstractTextDocumentLayout.PaintContext()
        ctx.palette.setColor(QPalette.Text, opt.palette.color(QPalette.Text))
        doc.documentLayout().draw(painter, ctx)
        painter.restore()

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        html = index.data(HTML_ROLE)
        if html is None:
            return super().sizeHint(option, index)
        # 같은 글 · 같은 글꼴이면 크기도 같음 — 재 둔 값을 씀 (열 너비 · 줄 높이를 맞출 때 칸마다 HTML 을 다시 짜지 않게)
        key = (html, option.font.key())
        hit = _SIZES.get(key)
        if hit is not None:
            return QSize(hit)
        doc = self._doc(option, html)
        doc.setTextWidth(min(doc.idealWidth(), 420))
        sz = QSize(math.ceil(doc.idealWidth()) + 1 + 2 * self.PAD, math.ceil(doc.size().height()) + 8)     # 올림 — 잘린 폭이면 마지막 글자가 다음 줄로 감
        if len(_SIZES) >= _SIZES_MAX:
            _SIZES.clear()
        _SIZES[key] = QSize(sz)
        return sz


_SIZES: dict = {}                # (HTML, 글꼴) → 칸 크기. 테마 (색 · 글꼴) 는 켤 때 정해지고 바뀌면 다시 켬
_SIZES_MAX = 20000
