"""창 크기를 화면에 맞춤 (v6.1 의 `.modal{width:min(1040px,100%);max-height:100%}` 와 바깥 여백 16 · 24px).

- fit_dialog: 처음 크기 = min(원하는 크기, 화면 사용 영역 − 32 · 48). 화면이 760 보다 좁으면 최대화로 엶 (v6 `.modal` 760px 아래 전체 화면).
  최대화 · 최소화 단추를 켬. 마지막 크기를 창 종류별로 기억 (다음에 열 때 그 크기, 단 지금 화면보다 크지 않게).
- 최대 너비 (v6 `.modal` 1040 · RCA 1320): 창을 그보다 넓게 (최대화) 하면 내용은 가운데에 그 너비로 — 칸이 끝없이 늘지 않음.
  창의 바깥 레이아웃 좌우 여백을 늘려서 함 (칸 · 단추 줄 모두). 원래 처음 너비가 1040 보다 큰 창은 그 너비가 상한.
- fit_main: 주 창 처음 크기 = min(1440×880, 사용 영역의 95%). 화면이 그보다 작으면 최대화로 엶.

시험: 화면 크기는 환경 변수 QIS_SCREEN ("1920x1080") 으로 바꿔 끼움 (Qt offscreen 화면은 800×800 이라).
기억하는 곳은 QIS_UI_INI (ini 파일 경로) — 없으면 사용자 설정 (QSettings "QIS" / "qis-py").
"""
from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QObject, QRect, QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QWidget

from ..i18n import on

PAD_W, PAD_H = 32, 48                 # v6 창 바깥 여백 (좌우 16 · 위아래 24)
FULL_BELOW = 760                      # 이보다 좁은 화면은 창을 화면 가득 (v6 @media max-width:760px)
MAIN_W, MAIN_H = 1440, 880            # 주 창 처음 크기
MODAL_MAX = 1040                      # v6 `.modal{width:min(1040px,100%)}` (RCA 창은 1320)
BODY_MAX = 1440                       # v6 `main{max-width:1440px}`


class _Cap(QObject):
    """창 너비가 상한보다 크면 바깥 레이아웃 좌우 여백을 늘려 내용을 가운데에 상한 너비로 둠."""

    def __init__(self, dlg: QWidget, cap: int):
        super().__init__(dlg)
        self.cap, self.base = cap, None
        self.shown = False
        dlg.installEventFilter(self)

    def first_show(self, dlg: QWidget) -> None:
        """처음 보일 때: 최소화 상태로 열리지 않게 · 주 창 앞에 · 창 안 표에 열 너비 기억 (2026-12-17 사용자 — Windows 에서 창이 작게 · 주 창 뒤에 열림)."""
        self.shown = True
        if dlg.windowState() & Qt.WindowMinimized:
            dlg.setWindowState(dlg.windowState() & ~Qt.WindowMinimized)
        dlg.raise_()
        dlg.activateWindow()
        from . import colwidth
        colwidth.attach_all(dlg)

    def apply(self, dlg: QWidget) -> None:
        lay = dlg.layout()
        if lay is None:
            return
        if self.base is None:
            m = lay.contentsMargins()
            self.base = (m.left(), m.top(), m.right(), m.bottom())
        l, t, r, b = self.base
        side = max(0, (dlg.width() - self.cap) // 2)
        cur = lay.contentsMargins()
        if (cur.left(), cur.right()) != (l + side, r + side):
            lay.setContentsMargins(l + side, t, r + side, b)
        # 늘린 여백이 창의 가장 작은 너비를 키우지 않게 — 가장 작은 크기는 원래 여백 기준으로 직접 둠
        # (안 그러면 최대화를 풀거나 창을 한 번에 줄일 때 넓은 채로 남음)
        m = lay.totalMinimumSize()
        want = (max(0, m.width() - 2 * side), m.height())
        if (dlg.minimumWidth(), dlg.minimumHeight()) != want:
            dlg.setMinimumSize(*want)

    def eventFilter(self, obj, e) -> bool:
        if e.type() in (QEvent.Resize, QEvent.Show, QEvent.LayoutRequest):
            self.apply(obj)
        if e.type() == QEvent.Show and not self.shown:
            self.first_show(obj)
        return False


def cap_width(dlg: QWidget, cap: int) -> _Cap:
    """창 내용의 최대 너비 (v6 창 · 본문 너비 상한)."""
    return _Cap(dlg, cap)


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
        return (w, h, bool(m)) if w >= MIN_W and h >= MIN_H else None
    except (TypeError, ValueError):
        return None


MIN_W, MIN_H = 480, 320               # 이보다 작은 크기는 기억하지 않음 · 기억한 값이 이보다 작으면 쓰지 않음


def remember(key: str, dlg: QWidget) -> None:
    """닫을 때 크기를 기억. 최소화된 채 닫았거나, 최대화로만 써서 보통 크기를 모르면 (Windows 는 아주 작은 값을 줌)
    그 크기는 기억하지 않음 — 다음에 창이 아주 작게 열리던 문제 (2026-12-17 사용자)."""
    if dlg.isMinimized():
        return
    full = dlg.isMaximized()
    g = dlg.normalGeometry() if full else dlg.geometry()
    if g.width() >= MIN_W and g.height() >= MIN_H:
        _settings().setValue(f"size/{key}", f"{g.width()},{g.height()},{int(full)}")
    elif full and (r := remembered(key)):
        _settings().setValue(f"size/{key}", f"{r[0]},{r[1]},1")


def first_size(dlg: QWidget, w: int, h: int | None) -> tuple[int, int, bool]:
    """(너비, 높이, 최대화). h=None 은 화면 높이 − 48 (v6 RCA 창)."""
    a = avail(dlg)
    cw = min(w, a.width() - PAD_W)
    ch = a.height() - PAD_H if h is None else min(h, a.height() - PAD_H)
    return max(cw, 200), max(ch, 200), a.width() < FULL_BELOW


def fit_dialog(dlg: QDialog, w: int, h: int | None = None, key: str = "") -> None:
    """창 크기를 화면에 맞추고 최대화 단추를 켬. key 가 있으면 닫을 때 크기를 기억하고 다음에 그 크기로 엶.
    창을 max(w, 1040) 보다 넓게 하면 내용은 그 너비로 가운데 (v6 창 너비 상한)."""
    if on():
        w, key = int(w * 1.2), key and key + "@en"      # 영문은 글이 길어 처음 창을 조금 넓게, 기억하는 크기도 따로
    dlg._qis_cap = cap_width(dlg, max(w, MODAL_MAX))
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
    from .guard import no_enter
    no_enter(dlg)                    # 글 칸의 Enter 가 창의 첫 단추 (취소 등) 를 누르지 않게 — qis/ui/guard.py


def fit_main(win: QWidget) -> bool:
    """주 창 처음 크기. 돌려줌: 최대화로 열어야 하는지 (화면이 1440×880 보다 작음)."""
    a = avail(win)
    win.resize(min(MAIN_W, int(a.width() * 0.95)), min(MAIN_H, int(a.height() * 0.95)))
    return a.width() < MAIN_W or a.height() < MAIN_H
