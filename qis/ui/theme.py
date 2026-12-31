"""테마 — 화면 색 · 글꼴 · 둥근 정도. 테마는 둘: "v61" (v6.1 과 같은 청록 '현장 도구 모양') · "new" (새 스타일).

- 색을 바꿀 때는 THEMES 만 고친다. 화면 코드에는 색 값을 직접 쓰지 않는다 (objectName 으로 고르거나 T[...] 를 씀).
- T 는 지금 테마의 값 (같은 dict 를 바꿔 씀 — `from .theme import T` 한 곳도 같이 바뀜). 화면을 만들기 전에 use() 로 정한다.
  화면 모듈이 읽어 들일 때 T 로 만든 값 (예: 배지 글 모양) 이 있어서, 테마를 바꾸면 프로그램을 다시 켤 때 모두 바뀐다.
- 고른 테마는 이 PC 에만 기억 (fit._settings — QIS_UI_INI 또는 QSettings "QIS"/"qis-py", 키 ui/theme). qis.db 에는 쓰지 않는다.
- 출력물 (8D · 통보서 · A3 · 월간 보고 PDF) 은 테마와 상관없이 v6 양식 그대로 (qis/domain).
"""
from __future__ import annotations

import sys

from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase

_V61 = {
    "bg": "#F4F6F9", "card": "#FFFFFF", "ink": "#1D2433", "sub": "#5B6577", "line": "#E3E7EE", "line2": "#D8DCE3",
    "pri": "#007A78", "pri2": "#E3F3F2", "ok": "#157A4B", "warn": "#9A5B00", "bad": "#B9321F", "zero": "#6B7689",
    "nav": "#0B4F4D", "nav_ink": "#D2E8E6", "nav_gh": "#9FCBC8", "ctl": "#B8BEC9", "th": "#9AA2AF", "tool": "#F5F6F8",
    "warnb": "#FFF4E0", "drop": "#B9C6DC",
    "mark": "#FFF3B0",     # 검색 목록에서 찾은 글자 바탕 (v6 hiTxt <mark>)
    # 메뉴
    "brand_ink": "#FFFFFF", "nav_hover": "rgba(255,255,255,20)", "nav_on": "rgba(255,255,255,36)", "nav_on_ink": "#FFFFFF",
    "top_on": "#0B4F4D", "top_on_ink": "#FFFFFF", "badge": "#B42318",
    # 단추 · 칸
    "on_pri": "#FFFFFF", "pri_h": "#00625F", "pri_off": "#9FCBC8", "bad_off": "#D9A49C", "dis_ink": "#A4ABB6",
    "ctl_in": "#D5DBE5", "focus_bg": "#FCFEFE", "grid": "#ECEEF2", "alt": "#FAFBFC",
    # 화면 코드에서 쓰던 v6 색 (27-plain.css · 각 화면 css)
    "red": "#B42318", "red2": "#C0392B", "red_bg": "#FDF3F2", "red_bg2": "#FEF3F2", "hot_bg": "#FDF2F2",
    "ok2": "#067647", "ok3": "#1F7A4D", "amb2": "#B7791F", "warn2": "#93370D", "chg_bg": "#FEF0C7",
    "mute": "#9AA3AF", "mute2": "#8A94A3", "mute3": "#C4CAD4", "skip": "#B8BEC6", "sub2": "#667085", "ink2": "#3D4659",
    "box": "#D0D5DD", "box2": "#E4E7EC", "grp_bg": "#F3F5F8", "info_bg": "#EEF4FF",
    # 둥근 정도 (px)
    "r_btn": 3, "r_in": 3, "r_panel": 0, "r_group": 4, "r_card": 8,
    # 배지 바탕 — v6.1 은 바탕 없이 글자색 + ■ (27-plain.css). 새 스타일만 옅은 바탕
    "b_bad": "", "b_warn": "", "b_ok": "", "b_mut": "", "btn2": "", "btn2_h": "",
    # 대시보드 (디자인-4): 윗줄 숫자 크기 · 영역 제목 글 모양
    "kpi_num": 20, "area_h": "",
}

_NEW = {
    "bg": "#F5F5F7", "card": "#FFFFFF", "ink": "#1D1D1F", "sub": "#6E6E73", "line": "#E8E8ED", "line2": "#D2D2D7",
    "pri": "#0066CC", "pri2": "#E8F1FC", "ok": "#1D7A33", "warn": "#B25000", "bad": "#D70015", "zero": "#6E6E73",
    "nav": "#ECECF0", "nav_ink": "#1D1D1F", "nav_gh": "#636368", "ctl": "#D2D2D7", "th": "#D2D2D7", "tool": "#FAFAFC",
    "warnb": "#FFF4E5", "drop": "#A8C7F0",
    "mark": "#FFF3B0",
    "brand_ink": "#1D1D1F", "nav_hover": "rgba(0,0,0,13)", "nav_on": "#FFFFFF", "nav_on_ink": "#1D1D1F",
    "top_on": "#1D1D1F", "top_on_ink": "#FFFFFF", "badge": "#D70015",
    "on_pri": "#FFFFFF", "pri_h": "#0055B3", "pri_off": "#99C7F4", "bad_off": "#F0A3AE", "dis_ink": "#A1A1A6",
    "ctl_in": "#D2D2D7", "focus_bg": "#FFFFFF", "grid": "#F0F0F3", "alt": "#FAFAFC",
    "red": "#D70015", "red2": "#D70015", "red_bg": "#FDECEE", "red_bg2": "#FDECEE", "hot_bg": "#FDECEE",
    "ok2": "#1D7A33", "ok3": "#1D7A33", "amb2": "#B25000", "warn2": "#8F4000", "chg_bg": "#FFF4D6",
    "mute": "#A1A1A6", "mute2": "#86868B", "mute3": "#C7C7CC", "skip": "#C7C7CC", "sub2": "#6E6E73", "ink2": "#424245",
    "box": "#D2D2D7", "box2": "#E8E8ED", "grp_bg": "#F5F5F7", "info_bg": "#EEF5FE",
    "r_btn": 8, "r_in": 8, "r_panel": 12, "r_group": 10, "r_card": 12,
    "b_bad": "#FDECEE", "b_warn": "#FDF1E4", "b_ok": "#E7F4EA", "b_mut": "#F2F2F5", "btn2": "#E8E8ED", "btn2_h": "#DCDCE1",
    "kpi_num": 28, "area_h": "font-size:17px",
}

THEMES = {"v61": _V61, "new": _NEW}
NAMES = {"new": "새 스타일", "v61": "기존 (v6.1)"}
DEFAULT = "new"          # 디자인-4 에서 새 스타일을 기본으로 (docs/디자인_개편_계획.md). 고른 적 없는 PC 는 새 스타일로 켜짐

_FONTS = {
    "v61": ["Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans CJK KR", "Noto Sans KR"],
    "new": ["Pretendard", "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans CJK KR", "Noto Sans KR"],
}
if sys.platform == "win32":
    # Windows: Pretendard 는 Qt 가 흐리고 가늘게 그려 읽기 힘듦 (2026-12-17 사용자) — 화면 글꼴 맑은 고딕을 먼저 씀
    _FONTS["new"] = ["Malgun Gothic", "Pretendard", "Noto Sans CJK KR", "Noto Sans KR"]
def _font_dir() -> Path:
    """실은 글꼴의 자리 — 묶은 프로그램 (PyInstaller) 이면 sys._MEIPASS/qis/resources/fonts."""
    import sys
    base = getattr(sys, "_MEIPASS", None)
    return (Path(base) / "qis" if base else Path(__file__).resolve().parent.parent) / "resources" / "fonts"


FONT_DIR = _font_dir()

T: dict = dict(_V61)
CURRENT = ["v61"]
FONT_FAMILIES = list(_FONTS["v61"])
MONO = "Consolas, 'D2Coding', 'Menlo', monospace"


def load_fonts() -> list[str]:
    """프로그램에 넣은 글꼴 (Pretendard — OFL) 을 등록. 돌려줌: 등록된 글꼴 이름. 파일이 없으면 [] (시스템 글꼴로)."""
    names: list[str] = []
    for f in sorted(FONT_DIR.glob("*.otf")):
        fid = QFontDatabase.addApplicationFont(str(f))
        if fid >= 0:
            names += QFontDatabase.applicationFontFamilies(fid)
    return sorted(set(names))


def use(name: str) -> str:
    """테마를 정함 — T · FONT_FAMILIES 를 바꾸고 그 스타일시트를 돌려줌. 모르는 이름이면 DEFAULT."""
    name = name if name in THEMES else DEFAULT
    T.clear()
    T.update(THEMES[name])
    FONT_FAMILIES[:] = _FONTS[name]
    CURRENT[0] = name
    return qss()


def saved() -> str:
    """이 PC 에 기억한 테마 이름 (없으면 DEFAULT)."""
    from .fit import _settings
    v = str(_settings().value("ui/theme", DEFAULT) or DEFAULT)
    return v if v in THEMES else DEFAULT


def save(name: str) -> None:
    from .fit import _settings
    s = _settings()
    s.setValue("ui/theme", name if name in THEMES else DEFAULT)
    s.sync()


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
    try:
        d = Path(tempfile.gettempdir()) / "qis-ui"
        d.mkdir(exist_ok=True)
        f = d / name
        if not f.exists() or f.read_text(encoding="utf-8") != svg:
            f.write_text(svg, encoding="utf-8")
        return f.as_posix()
    except OSError:
        return ""


def qss() -> str:
    """지금 테마 (T) 로 만든 앱 전체 스타일시트."""
    _arrow = _icon(f"arrow_down_{T['sub'][1:]}.svg", _ARROW_SVG.replace("#5B6577", T["sub"]))
    combo = (f"QComboBox::drop-down {{ border: 0; width: 24px; background: transparent; }}\n"
             f"QComboBox::down-arrow {{ image: url({_arrow}); width: 10px; height: 6px; }}\n") if _arrow else ""
    _COMBO_ARROW = combo
    return f"""
QMainWindow, QWidget#page {{ background: {T['bg']}; }}
QWidget {{ color: {T['ink']}; font-size: 13px; }}
QToolTip {{ color: {T['ink']}; background: {T['card']}; border: 1px solid {T['ctl']}; }}

QFrame#nav {{ background: {T['nav']}; }}
QLabel#brand {{ color: {T['brand_ink']}; font-size: 18px; font-weight: 700; padding: 4px 12px 10px; }}
QLabel#navGroup {{ color: {T['nav_gh']}; font-size: 11px; font-weight: 600; padding: 14px 12px 4px; }}
QPushButton#navItem {{ text-align: left; padding: 9px 12px; border: 0; border-radius: 6px; color: {T['nav_ink']};
  background: transparent; font-size: 13px; }}
QPushButton#navItem:hover {{ background: {T['nav_hover']}; color: {T['nav_on_ink']}; }}
QPushButton#navItem:checked {{ background: {T['nav_on']}; color: {T['nav_on_ink']}; font-weight: 600; }}
QFrame#navTop {{ background: {T['card']}; border-bottom: 1px solid {T['line2']}; }}
QFrame#navSep {{ background: {T['ctl']}; margin: 0 4px; }}
QPushButton#navItem[top="true"] {{ text-align: left; padding: 6px 10px; color: {T['ink']}; }}
QPushButton#navItem[top="true"]:hover {{ background: {T['tool']}; color: {T['ink']}; }}
QPushButton#navItem[top="true"]:checked {{ background: {T['top_on']}; color: {T['top_on_ink']}; font-weight: 600; }}
QToolButton#navHelp {{ text-align: left; padding: 8px 12px; border: 0; border-radius: 6px; color: {T['nav_ink']}; background: transparent; }}
QToolButton#navHelp:hover {{ background: {T['nav_hover']}; color: {T['nav_on_ink']}; }}
QToolButton#navHelp[top="true"] {{ padding: 6px 10px; color: {T['ink']}; }}
QToolButton#navHelp[top="true"]:hover {{ background: {T['tool']}; color: {T['ink']}; }}
QToolButton#termHint {{ border: 0; background: transparent; color: {T['pri']}; font-size: 14px; padding: 0 2px; }}
QLabel#navFoot {{ color: {T['nav_gh']}; font-size: 11px; padding: 8px 12px; }}

QFrame#panel {{ background: {T['card']}; border: 1px solid {T['line2']}; border-radius: {T['r_panel']}px; }}
QFrame#qqCol, QFrame#qqNow {{ background: {T['bg']}; border: 0; border-radius: {T['r_group']}px; }}
QFrame#qqCol[late="true"], QFrame#qqNow[late="true"] {{ background: {T['red_bg']}; }}
QWidget#toolbar {{ background: {T['tool']}; border-bottom: 1px solid {T['line2']}; }}
QLabel#title {{ font-size: 20px; font-weight: 700; }}
QLabel#muted {{ color: {T['sub']}; font-size: 12px; }}
QLabel#cardTitle {{ font-size: 12px; font-weight: 700; }}
QLabel#num {{ font-family: {MONO}; font-size: 18px; font-weight: 600; }}
QLabel#numZero {{ font-family: {MONO}; font-size: 18px; color: {T['zero']}; }}
QLabel#numBad {{ font-family: {MONO}; font-size: 18px; font-weight: 700; color: {T['bad']}; }}
QFrame#vline {{ background: {T['line2']}; }}

QPushButton {{ background: {T['card']}; border: 1px solid {T['ctl']}; border-radius: {T['r_btn']}px; padding: 5px 11px; }}
QPushButton:hover {{ border-color: {T['sub']}; }}
QPushButton:focus {{ border-color: {T['pri']}; }}
QPushButton#primary {{ background: {T['pri']}; color: {T['on_pri']}; border-color: {T['pri']}; font-weight: 600; }}
QPushButton#primary:hover {{ background: {T['pri_h']}; border-color: {T['pri_h']}; }}
QPushButton#primary:disabled {{ background: {T['pri_off']}; border-color: {T['pri_off']}; color: {T['on_pri']}; }}
QPushButton#danger {{ color: {T['bad']}; }}
QPushButton#danger:disabled {{ color: {T['bad_off']}; }}
QPushButton:disabled {{ color: {T['dis_ink']}; }}

QDialog {{ background: {T['card']}; }}
QLineEdit, QComboBox, QDateEdit, QSpinBox, QDoubleSpinBox {{ background: {T['card']}; border: 1px solid {T['ctl_in']}; border-radius: {T['r_in']}px; padding: 6px 8px;
  min-height: 21px; }}
QPlainTextEdit, QTextEdit {{ background: {T['card']}; border: 1px solid {T['ctl_in']}; border-radius: {T['r_in']}px; padding: 3px 4px; }}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
  border: 1px solid {T['pri']}; background: {T['focus_bg']}; }}
QLineEdit:disabled, QComboBox:disabled, QDateEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QLineEdit:read-only {{
  background: {T['tool']}; color: {T['sub']}; }}
{_COMBO_ARROW}{_COMBO_ARROW.replace("QComboBox", "QDateEdit")}QComboBox QAbstractItemView {{ background: {T['card']}; border: 1px solid {T['ctl_in']}; selection-background-color: {T['pri2']}; selection-color: {T['ink']};
  outline: 0; }}
QCheckBox, QRadioButton {{ spacing: 6px; }}

QGroupBox {{ background: {T['card']}; border: 1px solid {T['line2']}; border-radius: {T['r_group']}px; margin-top: 22px; padding: 10px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 0; padding: 3px 10px; color: {T['ink']};
  font-weight: 700; background: {T['tool']}; border: 1px solid {T['line2']}; border-bottom: 0; border-top-left-radius: {T['r_group']}px;
  border-top-right-radius: {T['r_group']}px; }}
QTabWidget::pane {{ border: 0; border-top: 1px solid {T['line2']}; }}
QTabBar::tab {{ background: transparent; border: 0; border-bottom: 2px solid transparent; padding: 8px 14px; color: {T['sub']}; }}
QTabBar::tab:selected {{ color: {T['pri']}; border-bottom-color: {T['pri']}; font-weight: 600; }}
QTabBar::tab:hover {{ color: {T['ink']}; }}
QCalendarWidget QAbstractItemView {{ selection-background-color: {T['pri']}; selection-color: {T['on_pri']}; }}
QLabel#splash {{ background: {T['card']}; color: {T['ink']}; border: 1px solid {T['line']}; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {T['card']}; border-bottom: 1px solid {T['line']}; }}
QCalendarWidget QToolButton {{ color: {T['ink']}; background: transparent; border: 0; font-weight: 600; padding: 4px 6px; }}
QCalendarWidget QToolButton:hover {{ background: {T['tool']}; }}
QFrame#pickBox {{ background: {T['card']}; border: 1px solid {T['ctl']}; }}
QFrame#undoBar {{ background: {T['ink']}; border-radius: 8px; }}
QFrame#undoBar QLabel {{ color: {T['card']}; background: transparent; }}
QFrame#undoBar QPushButton {{ background: {T['card']}; color: {T['ink']}; border: 0; border-radius: 5px; padding: 5px 12px; font-weight: bold; }}
QLabel#pickFoot {{ color: {T['sub']}; font-size: 11px; padding: 4px 8px; border-top: 1px solid {T['line']}; }}

QTableView {{ background: {T['card']}; border: 0; gridline-color: {T['grid']}; selection-background-color: {T['pri2']};
  selection-color: {T['ink']}; alternate-background-color: {T['alt']}; }}
QHeaderView::section {{ background: {T['card']}; color: {T['sub']}; font-size: 12px; font-weight: 600; border: 0;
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
QLabel#attachKind {{ font-family: {MONO}; font-size: 11px; font-weight: 600; color: {T['on_pri']}; background: {T['pri']};
  border-radius: 3px; padding: 5px 5px; }}
QLabel#attachName {{ font-weight: 600; }}
QLabel#attachTitle {{ font-weight: 700; }}
QLabel#attachWarn {{ font-size: 12px; color: {T['warn']}; background: {T['warnb']}; border-radius: 6px; padding: 6px 10px; }}
QPushButton#attachChipDoc {{ text-align: left; }}
QToolButton#attachRemove {{ border: 0; color: {T['sub']}; }}
QToolButton#attachRemove:hover {{ color: {T['bad']}; }}

/* 화면 코드에서 옮겨 온 모양 (디자인-1) — 색은 T 에서만 */
QScrollArea#navScroll {{ background: {T['nav']}; border: 0; }}
QLabel#navBadge {{ background: {T['badge']}; color: {T['on_pri']}; border-radius: 8px; padding: 0 6px; font-size: 11px; font-weight: 600; }}
QFrame#kpi {{ background: {T['card']}; border: 1px solid {T['line']}; border-radius: {T['r_card']}px; }}
QFrame#kpi[on="true"] {{ border: 1px solid {T['pri']}; }}
""" + (_new_extra() if CURRENT[0] == "new" else "")



def _new_extra() -> str:
    """새 스타일에만 더하는 모양 (디자인-2 공용 부품): 알약 단추 · 둥근 입력 칸 · 테두리 없는 카드 · 격자선 없는 표 · 세그먼트 같은 보기 단추.
    v6.1 테마에는 더하지 않는다 (v6.1 모양은 그대로)."""
    return f"""
/* 메뉴 · 화면 머리 (디자인-3) */
QFrame#nav {{ border-right: 1px solid {T['line2']}; }}
QLabel#brand {{ font-size: 17px; padding: 6px 12px 12px; }}
QLabel#navGroup {{ font-size: 11px; padding: 16px 12px 4px; }}
QPushButton#navItem {{ padding: 8px 12px; border-radius: 8px; font-size: 14px; }}
QPushButton#navItem:checked {{ border: 0; padding: 8px 12px; }}
QPushButton#navItem:focus {{ border: 0; padding: 8px 12px; }}
QPushButton#navItem[top="true"] {{ padding: 6px 8px; border-radius: 15px; }}
QPushButton#navItem[top="true"]:checked, QPushButton#navItem[top="true"]:focus {{ padding: 6px 8px; }}
QToolButton#navHelp[top="true"] {{ padding: 6px 8px; }}
QFrame#navTop {{ border-bottom: 1px solid {T['line']}; }}
QWidget#pageHead {{ background: {T['bg']}; }}
QLabel#headGroup {{ color: {T['sub']}; font-size: 13px; font-weight: 600; }}
QLabel#headTitle {{ font-size: 22px; font-weight: 700; }}

/* 대시보드 (디자인-4): 영역 카드 안 숫자 칸은 옅은 회색 바탕, 테두리 없음 */
QFrame#kpi {{ background: {T['card']}; border: 0; border-radius: 12px; }}          /* 회색 화면 위: 흰 카드 */
QFrame#kpi[on="true"] {{ border: 2px solid {T['pri']}; }}
QFrame#panel QFrame#kpi {{ background: {T['bg']}; border-radius: 10px; }}           /* 흰 카드 안 (대시보드 영역): 옅은 회색 */
QPushButton[small="true"], QTableView QPushButton {{ padding: 4px 10px; border-radius: 10px; }}

/* 단추: 보조 = 회색 알약, 주 = 강조색 알약 */
QPushButton {{ background: {T['btn2']}; border: 0; border-radius: 15px; padding: 7px 16px; color: {T['ink']}; }}
QPushButton:hover {{ background: {T['btn2_h']}; }}
QPushButton:focus {{ border: 2px solid {T['pri']}; padding: 5px 14px; }}
QPushButton:checked {{ background: {T['card']}; border: 1px solid {T['line2']}; padding: 6px 15px; font-weight: 600; }}
QPushButton#primary {{ background: {T['pri']}; color: {T['on_pri']}; border: 0; font-weight: 600; }}
QPushButton#primary:hover {{ background: {T['pri_h']}; }}
QPushButton#primary:disabled {{ background: {T['pri_off']}; color: {T['on_pri']}; }}
QPushButton#qqCard, QPushButton#qqCard:hover, QPushButton#qqCard:focus, QPushButton#qqCard:checked {{ background: {T['card']}; border: 1px solid {T['line']};
  border-left: 4px solid {T['mute3']}; border-radius: 8px; padding: 0; }}
QPushButton#qqCard[lk="true"] {{ border-left: 4px solid {T['pri']}; }}
QPushButton#qqCard:checked, QPushButton#qqCard:focus {{ border-top-color: {T['pri']}; border-right-color: {T['pri']}; border-bottom-color: {T['pri']}; }}
QPushButton#danger {{ color: {T['bad']}; }}
QPushButton:flat {{ background: transparent; }}

/* 입력 칸 */
QLineEdit, QComboBox, QDateEdit, QSpinBox, QDoubleSpinBox {{ border-radius: 8px; padding: 7px 10px; }}
QPlainTextEdit, QTextEdit {{ border-radius: 8px; padding: 5px 7px; }}
QComboBox QAbstractItemView {{ border-radius: 8px; padding: 4px; }}

/* 카드 · 도구 줄 */
QFrame#panel {{ border: 0; }}
QWidget#toolbar {{ background: {T['card']}; border-bottom: 1px solid {T['line']}; border-top-left-radius: {T['r_panel']}px;
  border-top-right-radius: {T['r_panel']}px; }}
QGroupBox {{ border: 0; border-radius: {T['r_group']}px; margin-top: 26px; padding: 12px 10px 10px; }}
QGroupBox::title {{ background: transparent; border: 0; padding: 4px 2px; font-size: 14px; }}
QFrame#pickBox {{ border-radius: 10px; }}

/* 탭: 고른 탭은 옅은 알약 */
QTabBar::tab {{ border: 0; border-radius: 8px; margin: 4px 2px; padding: 6px 14px; }}
QTabBar::tab:selected {{ background: {T['pri2']}; color: {T['pri']}; }}
QTabWidget::pane {{ border-top: 1px solid {T['line']}; }}

/* 표: 세로 격자선 없이 가로 줄만, 머리글은 작은 회색 */
QTableView {{ gridline-color: {T['card']}; }}
QTableView::item {{ border-bottom: 1px solid {T['line']}; }}       /* 옆 여백은 두지 않음 — 칸 안 단추 (setCellWidget) 가 그만큼 좁아져 글자가 잘림 */
QHeaderView::section {{ font-weight: 500; border-bottom: 1px solid {T['line2']}; padding: 8px 6px; }}
QLabel#sumbar {{ border-top: 1px solid {T['line']}; }}

/* 목록 화면 (디자인-5): 거르기 줄 카드와 표 카드를 나눔 (list_panel) · 보기 단추는 세그먼트 (segment) */
QFrame#listBox {{ background: transparent; border: 0; }}
QFrame#listBox > QWidget#toolbar {{ border: 0; border-radius: {T['r_panel']}px; }}
QFrame#listBox > QLabel#sumbar {{ border: 0; background: transparent; padding: 0 4px; }}
QFrame#listBox > QTableView {{ background: {T['card']}; border: 0; border-radius: {T['r_panel']}px; padding: 4px 10px; }}
QWidget#seg {{ background: {T['btn2']}; border-radius: 10px; }}
QWidget#seg QPushButton {{ background: transparent; border: 0; border-radius: 8px; padding: 5px 14px; }}
QWidget#seg QPushButton:hover {{ background: {T['btn2_h']}; }}
QWidget#seg QPushButton:checked {{ background: {T['card']}; border: 0; padding: 5px 14px; font-weight: 600; }}
QWidget#seg QPushButton:focus {{ border: 0; padding: 5px 14px; }}

/* 입력 창 (디자인-6): 스크롤 상자는 테두리 없이 흰 바탕. 칸 묶음 카드가 있는 창 (불량) 은 둥근 회색 바탕 위에 흰 카드 */
QDialog QScrollArea {{ background: {T['card']}; border: 0; }}
QDialog QScrollArea > QWidget#qt_scrollarea_viewport, QDialog QScrollArea > QWidget#qt_scrollarea_viewport > QWidget {{ background: {T['card']}; }}
QScrollArea#cardScroll, QScrollArea#cardScroll > QWidget#qt_scrollarea_viewport,
QScrollArea#cardScroll > QWidget#qt_scrollarea_viewport > QWidget {{ background: {T['bg']}; border-radius: {T['r_panel']}px; }}
"""


QSS = qss()          # v6.1 테마의 스타일시트 (예전 이름 — 새 코드는 use())
