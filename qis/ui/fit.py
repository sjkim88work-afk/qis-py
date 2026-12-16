"""창 크기를 화면에 맞춤 (v6.1 의 `.modal{width:min(1040px,100%);max-height:100%}` 와 바깥 여백 16 · 24px).

- fit_dialog: 처음 크기 = min(원하는 크기, 화면 사용 영역 − 32 · 48). 화면이 760 보다 좁으면 최대화로 엶 (v6 `.modal` 760px 아래 전체 화면).
  최대화 · 최소화 단추를 켬. 마지막 크기를 창 종류별로 기억 (다음에 열 때 그 크기, 단 지금 화면보다 크지 않게).
- fit_main: 주 창 처음 크기 = min(1440×880, 사용 영역의 95%). 화면이 그보다 작으면 최대화로 엶.

시험: 화면 크기는 환경 변수 QIS_SCREEN ("1920x1080") 으로 바꿔 끼움 (Qt offscreen 화면은 800×800 이라).
기억하는 곳은 QIS_UI_INI (ini 파일 경로) — 없으면 사용자 설정 (QSettings "QIS" / "qis-py").
"""
from __future__ import annotations

import os

from PySide6.QtCore import QRect, QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QWidget

PAD_W, PAD_H = 32, 48                 # v6 창 바깥 여백 (좌우 16 · 위아래 24)
FULL_BELOW = 760                      # 이보다 좁은 화면은 창을 화면 가득 (v6 @media max-width:760px)
MAIN_W, MAIN_H = 1440, 880            # 주 창 처음 크기


def avail(w: QWidget | None = None) -> QRect:
    """창을 놓을 수 있는 화면 영역 (작업 표시줄 뺀 곳). 시험은 QIS_SCREEN 으로."""
    s = os.environ.get("QIS_SCREEN", "")
    if "x" in s:
        a, b = s.lower().split("x", 1)
        return QRect(0, 0, int(a), int(b))
    scr = None
    if w is not None:
        p = w.parentWidget()
        scr = (p.window().screen() if p is not None else None) or w.screen()
    scr = scr or QGuiApplication.primaryScreen()
    return scr.availableGeometry() if scr is not None else QRect(0, 0, MAIN_W, MAIN_H)


def _settings() -> QSettings:
    ini = os.environ.get("QIS_UI_INI", "")
    return QSettings(ini, QSettings.IniFormat) if ini else QSettings("QIS", "qis-py")


def remembered(key: str) -> tuple[int, int, bool] | None:
    v = _settings().value(f"size/{key}")
    try:
        w, h, m = (int(x) for x in str(v).split(","))
        return (w, h, bool(m)) if w > 0 and h > 0 else None
    except (TypeError, ValueError):
        return None


def remember(key: str, dlg: QWidget) -> None:
    g = dlg.normalGeometry() if dlg.isMaximized() else dlg.geometry()
    if g.width() > 0 and g.height() > 0:
        _settings().setValue(f"size/{key}", f"{g.width()},{g.height()},{int(dlg.isMaximized())}")


def first_size(dlg: QWidget, w: int, h: int | None) -> tuple[int, int, bool]:
    """(너비, 높이, 최대화). h=None 은 화면 높이 − 48 (v6 RCA 창)."""
    a = avail(dlg)
    cw = min(w, a.width() - PAD_W)
    ch = a.height() - PAD_H if h is None else min(h, a.height() - PAD_H)
    return max(cw, 200), max(ch, 200), a.width() < FULL_BELOW


def fit_dialog(dlg: QDialog, w: int, h: int | None = None, key: str = "") -> None:
    """창 크기를 화면에 맞추고 최대화 단추를 켬. key 가 있으면 닫을 때 크기를 기억하고 다음에 그 크기로 엶."""
    dlg.setWindowFlags(dlg.windowFlags() | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint)
    cw, ch, full = first_size(dlg, w, h)
    a = avail(dlg)
    if key and (r := remembered(key)):
        cw, ch = min(r[0], a.width() - PAD_W), min(r[1], a.height() - PAD_H)
        full = full or r[2]
    dlg.resize(max(cw, 200), max(ch, 200))
    if full:
        dlg.setWindowState(dlg.windowState() | Qt.WindowMaximized)
    if key:
        dlg.finished.connect(lambda _=0: remember(key, dlg))


def fit_main(win: QWidget) -> bool:
    """주 창 처음 크기. 돌려줌: 최대화로 열어야 하는지 (화면이 1440×880 보다 작음)."""
    a = avail(win)
    win.resize(min(MAIN_W, int(a.width() * 0.95)), min(MAIN_H, int(a.height() * 0.95)))
    return a.width() < MAIN_W or a.height() < MAIN_H
