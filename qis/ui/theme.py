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
    "mark": "#FFF3B0",     # 검색 목록에서 찾은 글자 바탕 (v6 hiTxt <mark>)
}
FONT_FAMILIES = ["Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans CJK KR", "Noto Sans KR"]
MONO = "Consolas, 'D2Coding', 'Menlo', monospace"


def app_font() -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPointSizeF(10)
    return f


_ARROW_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="6" viewBox="0 0 10 6"><path d="M1 1l4 4 4-4" fill="none" '
              'stroke="#5B6577" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>')


def _icon(name: str, svg: str) -> str:
    """스타일시트가 읽을 작은 그림을 임시 폴더에 써 두고 그 경로 (/ 구분). 못 쓰면 '' (그 규칙을 빼고 Qt 기본 모양)."""
    import tempfile
    from pathlib import Path
    try:
        d = Path(tempfile.gettempdir()) / "qis-ui"
        d.mkdir(exist_ok=True)
        f = d / name
        if not f.exists() or f.read_text(encoding="utf-8") != svg:
            f.write_text(svg, encoding="utf-8")
        return f.as_posix()
    except OSError:
        return ""


_ARROW = _icon("arrow_down.svg", _ARROW_SVG)
_CTL = "#D5DBE5"            # v6.1 칸 테두리
_COMBO_ARROW = (f"QComboBox::drop-down {{ border: 0; width: 24px; background: transparent; }}\n"
                f"QComboBox::down-arrow {{ image: url({_ARROW}); width: 10px; height: 6px; }}\n") if _ARROW else ""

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
QPushButton#primary {{ background: {T['pri']}; color: #fff; border-color: {T['pri']}; font-weight: 600; }}
QPushButton#primary:hover {{ background: #00625F; border-color: #00625F; }}
QPushButton#primary:disabled {{ background: #9FCBC8; border-color: #9FCBC8; color: #fff; }}
QPushButton#danger {{ color: {T['bad']}; }}
QPushButton#danger:disabled {{ color: #D9A49C; }}
QPushButton:disabled {{ color: #A4ABB6; }}

QDialog {{ background: #fff; }}
QLineEdit, QComboBox, QDateEdit, QSpinBox, QDoubleSpinBox {{ background: #fff; border: 1px solid {_CTL}; border-radius: 3px; padding: 6px 8px;
  min-height: 21px; }}
QPlainTextEdit, QTextEdit {{ background: #fff; border: 1px solid {_CTL}; border-radius: 3px; padding: 3px 4px; }}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
  border: 1px solid {T['pri']}; background: #FCFEFE; }}
QLineEdit:disabled, QComboBox:disabled, QDateEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QLineEdit:read-only {{
  background: {T['tool']}; color: {T['sub']}; }}
{_COMBO_ARROW}{_COMBO_ARROW.replace("QComboBox", "QDateEdit")}QComboBox QAbstractItemView {{ background: #fff; border: 1px solid {_CTL}; selection-background-color: {T['pri2']}; selection-color: {T['ink']};
  outline: 0; }}
QCheckBox, QRadioButton {{ spacing: 6px; }}

QGroupBox {{ background: #fff; border: 1px solid {T['line2']}; border-radius: 4px; margin-top: 22px; padding: 10px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 0; padding: 3px 10px; color: {T['ink']};
  font-weight: 700; background: {T['tool']}; border: 1px solid {T['line2']}; border-bottom: 0; border-top-left-radius: 4px;
  border-top-right-radius: 4px; }}
QTabWidget::pane {{ border: 0; border-top: 1px solid {T['line2']}; }}
QTabBar::tab {{ background: transparent; border: 0; border-bottom: 2px solid transparent; padding: 8px 14px; color: {T['sub']}; }}
QTabBar::tab:selected {{ color: {T['pri']}; border-bottom-color: {T['pri']}; font-weight: 600; }}
QTabBar::tab:hover {{ color: {T['ink']}; }}
QCalendarWidget QAbstractItemView {{ selection-background-color: {T['pri']}; selection-color: #fff; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: #fff; border-bottom: 1px solid {T['line']}; }}
QCalendarWidget QToolButton {{ color: {T['ink']}; background: transparent; border: 0; font-weight: 600; padding: 4px 6px; }}
QCalendarWidget QToolButton:hover {{ background: {T['tool']}; }}
QFrame#pickBox {{ background: #fff; border: 1px solid {T['ctl']}; }}
QFrame#undoBar {{ background: {T['ink']}; border-radius: 8px; }}
QFrame#undoBar QLabel {{ color: #fff; background: transparent; }}
QFrame#undoBar QPushButton {{ background: #fff; color: {T['ink']}; border: 0; border-radius: 5px; padding: 5px 12px; font-weight: bold; }}
QLabel#pickFoot {{ color: {T['sub']}; font-size: 11px; padding: 4px 8px; border-top: 1px solid {T['line']}; }}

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
"""
