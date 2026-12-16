"""테마 — v6 의 색 · 글꼴 토큰(00-base.css :root)과 '현장 도구 모양'을 Qt 스타일시트로.

색을 바꿀 때는 T 만 고친다. 화면 코드에는 색 값을 직접 쓰지 않는다 (objectName 으로 고름).
"""
from __future__ import annotations

from PySide6.QtGui import QFont

T = {
    "bg": "#F4F6F9", "card": "#FFFFFF", "ink": "#1D2433", "sub": "#5B6577", "line": "#E3E7EE", "line2": "#D8DCE3",
    "pri": "#007A78", "pri2": "#E3F3F2", "ok": "#157A4B", "warn": "#9A5B00", "bad": "#B9321F", "zero": "#6B7689",
    "nav": "#0B4F4D", "nav_ink": "#D2E8E6", "nav_gh": "#9FCBC8", "ctl": "#B8BEC9", "th": "#9AA2AF", "tool": "#F5F6F8",
    "warnb": "#FFF4E0", "drop": "#B9C6DC",
}
FONT_FAMILIES = ["Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans CJK KR", "Noto Sans KR"]
MONO = "Consolas, 'D2Coding', 'Menlo', monospace"


def app_font() -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPointSizeF(10)
    return f


QSS = f"""
QMainWindow, QWidget#page {{ background: {T['bg']}; }}
QWidget {{ color: {T['ink']}; font-size: 13px; }}
QToolTip {{ color: {T['ink']}; background: #fff; border: 1px solid {T['ctl']}; }}

QFrame#nav {{ background: {T['nav']}; }}
QLabel#brand {{ color: #fff; font-size: 18px; font-weight: 700; padding: 4px 12px 10px; }}
QLabel#navGroup {{ color: {T['nav_gh']}; font-size: 11px; font-weight: 600; padding: 14px 12px 4px; }}
QPushButton#navItem {{ text-align: left; padding: 9px 12px; border: 0; border-radius: 6px; color: {T['nav_ink']};
  background: transparent; font-size: 13px; }}
QPushButton#navItem:hover {{ background: rgba(255,255,255,20); color: #fff; }}
QPushButton#navItem:checked {{ background: rgba(255,255,255,36); color: #fff; font-weight: 600; }}
QFrame#navTop {{ background: {T['card']}; border-bottom: 1px solid {T['line2']}; }}
QFrame#navSep {{ background: {T['ctl']}; margin: 0 4px; }}
QPushButton#navItem[top="true"] {{ text-align: left; padding: 6px 10px; color: {T['ink']}; }}
QPushButton#navItem[top="true"]:hover {{ background: {T['tool']}; color: {T['ink']}; }}
QPushButton#navItem[top="true"]:checked {{ background: {T['nav']}; color: #fff; font-weight: 600; }}
QLabel#navFoot {{ color: {T['nav_gh']}; font-size: 11px; padding: 8px 12px; }}

QFrame#panel {{ background: {T['card']}; border: 1px solid {T['line2']}; }}
QWidget#toolbar {{ background: {T['tool']}; border-bottom: 1px solid {T['line2']}; }}
QLabel#title {{ font-size: 20px; font-weight: 700; }}
QLabel#muted {{ color: {T['sub']}; font-size: 12px; }}
QLabel#cardTitle {{ font-size: 12px; font-weight: 700; }}
QLabel#num {{ font-family: {MONO}; font-size: 18px; font-weight: 600; }}
QLabel#numZero {{ font-family: {MONO}; font-size: 18px; color: {T['zero']}; }}
QLabel#numBad {{ font-family: {MONO}; font-size: 18px; font-weight: 700; color: {T['bad']}; }}
QFrame#vline {{ background: {T['line2']}; }}

QPushButton {{ background: #fff; border: 1px solid {T['ctl']}; border-radius: 3px; padding: 5px 11px; }}
QPushButton:hover {{ border-color: {T['sub']}; }}
QPushButton:focus {{ border-color: {T['pri']}; }}
QLineEdit, QComboBox, QDateEdit {{ background: #fff; border: 1px solid {T['ctl']}; border-radius: 3px; padding: 4px 8px; min-height: 22px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {T['pri']}; }}

QTableView {{ background: #fff; border: 0; gridline-color: #ECEEF2; selection-background-color: {T['pri2']};
  selection-color: {T['ink']}; alternate-background-color: #FAFBFC; }}
QHeaderView::section {{ background: #fff; color: {T['sub']}; font-size: 12px; font-weight: 600; border: 0;
  border-bottom: 1px solid {T['th']}; padding: 6px 6px; }}
QLabel#sumbar {{ color: {T['sub']}; font-size: 12px; padding: 7px 12px; border-top: 1px solid {T['line2']}; }}

/* 첨부 (qis/ui/attach_box.py — v6 .ph · .ph.add · .docbox · .doc · .dk · .docwarn) */
QFrame#attachBox {{ border: 2px solid transparent; border-radius: 8px; }}
QFrame#attachBox[drag="true"] {{ border: 2px dashed {T['pri']}; background: {T['pri2']}; }}
QFrame#attachCard {{ background: {T['card']}; border: 1px solid {T['line']}; border-radius: 6px; }}
QFrame#attachCard QLineEdit {{ font-size: 12px; padding: 3px 5px; min-height: 18px; }}
QPushButton#attachAdd {{ background: {T['card']}; border: 2px dashed {T['drop']}; border-radius: 6px; color: {T['pri']};
  font-weight: 600; padding: 10px 14px; }}
QPushButton#attachAdd:hover {{ background: {T['pri2']}; }}
QPushButton#attachAddChip {{ color: {T['pri']}; }}
QToolButton#attachThumb {{ background: {T['bg']}; border: 0; border-radius: 4px; }}
QFrame#attachDoc {{ background: {T['card']}; border: 1px solid {T['line']}; border-radius: 6px; }}
QLabel#attachKind {{ font-family: {MONO}; font-size: 11px; font-weight: 600; color: #fff; background: {T['pri']};
  border-radius: 3px; padding: 5px 5px; }}
QLabel#attachName {{ font-weight: 600; }}
QLabel#attachTitle {{ font-weight: 700; }}
QLabel#attachWarn {{ font-size: 12px; color: {T['warn']}; background: {T['warnb']}; border-radius: 6px; padding: 6px 10px; }}
QPushButton#attachChipDoc {{ text-align: left; }}
QToolButton#attachRemove {{ border: 0; color: {T['sub']}; }}
QToolButton#attachRemove:hover {{ color: {T['bad']}; }}
QFrame#attachCard QPushButton#danger, QFrame#attachDoc QPushButton#danger {{ color: {T['bad']}; }}
"""
