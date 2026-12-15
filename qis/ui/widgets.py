"""공통 화면 부품 — 패널(흰 칸) · 도구 줄 · 세로선. 여러 화면이 같이 쓴다."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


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


def toolbar() -> tuple[QWidget, QHBoxLayout]:
    w = QWidget(objectName="toolbar")
    w.setAttribute(Qt.WA_StyledBackground, True)
    h = QHBoxLayout(w)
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
