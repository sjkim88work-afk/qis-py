"""서버를 기다리는 동안 (서버에 저장하는 방식에서만) — 창이 멈추지 않게.

화면이 부른 요청은 새 스레드에서 하고, 화면 스레드는 그 자리에서 사건을 돌리며 기다림 (그리기 · 타이머는 돌고 사용자 입력은 받지 않음).
부른 쪽에서는 예전처럼 결과를 바로 돌려받고, 오류도 그 자리에서 남.

· 0.5초가 넘으면 작은 창을 띄움. 그 전에 누른 것은 예전처럼 끝난 뒤에 받고, 창이 뜬 뒤에는 버림 (글 칸에 치던 글자만 살림)
· 기다리는 동안 닫기는 받지 않고, 새 요청은 거부함 (한 번에 하나). 타이머로 하는 일은 busy() 를 보고 미룸
· 로그인이 끝났으면 요청하던 스레드가 화면 스레드에 로그인 창을 부탁함. 그 창의 요청만 겹쳐서 기다림.
  화면 스레드는 잠금을 쥐거나 기다리지 않고, 뒤의 일 (background · 조회 API) 은 로그인 창을 부탁하지도 기다리지도 않음
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QLineEdit, QPlainTextEdit, QTextEdit, QVBoxLayout
from shiboken6 import isValid

from ..remote import Client, Refused
from .gone import gone

log = logging.getLogger("qis.ui")
SHOW_MS = 500                 # 이만큼 기다린 뒤에 창을 띄움
T_KEEP = "저장은 도중에 멈출 수 없습니다. 입력한 내용은 그대로 있습니다."
TEXT = {"read": ("서버에서 읽는 중…", ""), "save": ("서버에 저장하는 중…", T_KEEP), "work": ("서버에 저장하는 중…", T_KEEP),
        "login": ("서버에 로그인하는 중…", "")}
T_CLOSE = "지금은 닫을 수 없습니다 — 끝난 뒤에 다시 닫으세요."
T_BUSY = "서버의 답을 기다리는 중입니다 — 끝난 뒤 다시 하세요"
WATCH: list[Callable[[str, BaseException | None], None]] = []       # 화면의 요청이 끝날 때마다 (종류, 오류) — 주 창의 제목

_K = QEvent.Type
_KEYS = {_K.KeyPress, _K.KeyRelease, _K.ShortcutOverride}
_INPUT = _KEYS | {_K.MouseButtonPress, _K.MouseButtonRelease, _K.MouseButtonDblClick, _K.MouseMove, _K.Wheel, _K.ContextMenu, _K.TouchBegin,
                  _K.TouchUpdate, _K.TouchEnd, _K.TabletPress, _K.TabletRelease, _K.TabletMove, _K.DragEnter, _K.DragMove, _K.Drop}
_ui: int | None = None
_bridge: "_Bridge | None" = None
_stack: list["_Wait"] = []
_count = 0


class _Bridge(QObject):
    """다른 스레드 → 화면 스레드."""
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._do, Qt.QueuedConnection)

    def _do(self, fn) -> None:
        fn()


def _post(fn) -> None:
    try:
        _bridge.call.emit(fn)
    except RuntimeError:                    # 프로그램이 끝나는 중 — 받을 화면이 없음
        pass


class WaitWindow(QDialog):
    def __init__(self, what: str, parent=None):
        super().__init__(parent, Qt.Dialog | Qt.CustomizeWindowHint | Qt.WindowTitleHint)
        self.setWindowTitle("QIS")
        self.setWindowModality(Qt.ApplicationModal)
        self.setMinimumWidth(360)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(6)
        head, note = TEXT[what]
        self.note, self.why = QLabel(note, objectName="muted", wordWrap=True), QLabel(T_CLOSE, objectName="attachWarn", wordWrap=True)
        self.note.setVisible(bool(note))
        self.why.hide()
        for w in (QLabel(head, objectName="cardTitle"), self.note, self.why):
            v.addWidget(w)

    def labels(self) -> list[QLabel]:
        return [x for x in self.findChildren(QLabel) if not x.isHidden()]

    def reject(self) -> None:
        """Esc 로 닫히지 않음."""


class _Wait(QObject):
    """기다림 하나."""

    def __init__(self, work: Callable, what: str):
        super().__init__()
        self.work, self.what, self.ident = work, what, None
        self.loop, self.timer = QEventLoop(), QTimer(self, singleShot=True, interval=SHOW_MS)
        self.timer.timeout.connect(self.show)
        self.result = self.error = self.win = None
        self.done = self.paused = self.slow = self.flushing = False

    def _work(self) -> None:
        self.ident = threading.get_ident()
        try:
            self.result = self.work()
        except BaseException as e:  # noqa: BLE001 — 어떤 오류든 부른 쪽에서 냄
            self.error = e
        self.done = True
        _post(self.loop.quit)

    def run(self) -> None:
        self.windows = list(QGuiApplication.topLevelWindows())
        for w in self.windows:
            w.installEventFilter(self)
        _stack.append(self)
        try:
            self.timer.start()
            threading.Thread(target=self._work, name="qis-server", daemon=True).start()
            while not self.done:
                self.loop.exec(QEventLoop.ExcludeUserInputEvents)
                if not self.done:           # 프로그램이 끝나는 중이면 고리가 바로 끝남
                    time.sleep(0.01)
        finally:
            self.timer.stop()
            if self.win is not None:
                self.win.hide()
            if self.slow:                   # 창이 떠 있던 동안 쌓인 입력을 버림
                self.flushing = True
                QApplication.processEvents()
            for w in self.windows:
                if isValid(w):
                    w.removeEventFilter(self)
            _stack.remove(self)
            gone(self.win)

    def show(self) -> None:
        if self.done or self.paused:
            return
        self.slow = True
        if self.win is None:
            self.win = WaitWindow(self.what, QApplication.activeModalWidget() or QApplication.activeWindow())
        self.win.show()

    def eventFilter(self, obj, e) -> bool:  # noqa: N802
        t = e.type()
        if self.paused or t != _K.Close and t not in _INPUT:
            return False
        if t == _K.Close:
            e.ignore()
            self.no_close()
            return True
        return not (self.flushing and t in _KEYS and _typed(e))

    def no_close(self) -> None:
        self.show()
        if self.win is not None:
            self.win.why.show()

    def ask(self, fn: Callable) -> bool:
        """일하는 스레드에서: 화면 스레드에서 fn 을 하고 (로그인 창) 그 결과를 기다림."""
        got, end = [], threading.Event()

        def job():
            self.paused = True
            self.timer.stop()
            if self.win is not None:
                self.win.hide()
            try:
                got.append(fn())
            except Exception:  # noqa: BLE001 — 일하는 스레드가 끝없이 기다리지 않게
                log.exception("로그인 창")
            finally:
                self.paused = False
                self.timer.start()
                end.set()
        _post(job)
        end.wait()
        return bool(got and got[0])


def _typed(e) -> bool:
    """글 칸에 친 글자인지."""
    w = QApplication.focusWidget()
    return isinstance(w, (QLineEdit, QPlainTextEdit, QTextEdit)) and (bool(e.text()) and e.text().isprintable() or e.key() == Qt.Key_Backspace)


def install(client: Client) -> None:
    """화면 스레드에서 부름: 이 연결의 요청이 창을 멈추지 않게 하고, 로그인이 끝나면 로그인 창을 띄우게 함."""
    global _ui, _bridge
    if _bridge is None or not isValid(_bridge) or _ui != threading.get_ident():
        _ui, _bridge = threading.get_ident(), _Bridge()
    client.runner = _run
    if client.on_login is None:
        def again():
            from . import login_dlg
            return login_dlg.AGAIN[0](client)
        client.on_login = lambda: _in_ui(again)


def busy() -> bool:
    """기다리는 중 — 저절로 하는 일을 시작하지 않음."""
    return bool(_stack)


def count() -> int:
    """화면이 지금까지 한 요청의 수 — 뒤에서 읽은 것이 그사이의 저장보다 앞선 것인지 볼 때."""
    return _count


def no_close() -> None:
    """닫으려 했음을 알림."""
    if _stack:
        _stack[-1].no_close()


def _run(work: Callable, what: str):
    global _count
    if threading.get_ident() != _ui:
        return work()
    if _stack and not _stack[-1].paused:
        raise Refused("busy", T_BUSY)
    _count += 1
    w = _Wait(work, what)
    w.run()
    for fn in list(WATCH):
        fn(what, w.error)
    if w.error is not None:
        raise w.error
    return w.result


def _in_ui(fn: Callable) -> bool:
    if threading.get_ident() == _ui:
        return fn()
    w = _stack[-1] if _stack else None
    return w is not None and w.ident == threading.get_ident() and w.ask(fn)      # 화면이 기다리지 않는 스레드는 창을 띄우지 못함


def background(client: Client, work: Callable, done: Callable) -> None:
    """뒤에서 work() 를 하고 화면 스레드에서 done(결과, 오류). 창을 막지 않고, 로그인을 묻지 않음."""
    def go():
        out = err = None
        try:
            with client.quiet():
                out = work()
        except Exception as e:  # noqa: BLE001 — 어떤 오류든 화면이 보고 정함
            err = e
        _post(lambda: done(out, err))
    threading.Thread(target=go, name="qis-check", daemon=True).start()
