"""서버를 기다리는 동안 (서버에 저장하는 방식에서만) — 창이 멈추지 않게.

화면이 부른 요청은 새 스레드에서 하고, 화면 스레드는 그 자리에서 사건을 돌리며 기다림 (그리기 · 타이머는 돌고 사용자 입력은 받지 않음).
부른 쪽에서는 예전처럼 결과를 바로 돌려받고, 오류도 그 자리에서 남.

· 0.5초가 넘으면 작은 창을 띄움. 포커스는 쓰던 칸에 그대로 둠 — 만들던 한글이 끊기거나 이어서 친 것이 그 창으로 가지 않게
· 그사이 친 글쇠는 (기다리는 창에 간 것도) 끝난 뒤 쓰던 칸에 차례대로. 마우스는 저장이면 늘, 읽기면 창이 뜬 뒤부터 버림 —
  한 번 더 누른 '저장' 이 두 번째 저장이 되지 않게. Enter · Esc 도 단추를 누르게 되므로 버림 (여러 줄 칸의 Enter 는 줄바꿈)
· 쓰는 사이 저절로 하는 저장은 기다리지 않고 뒤에서 (send)
· 기다리는 동안 닫기는 받지 않고, 새 요청은 거부함 (한 번에 하나). 타이머로 하는 일은 busy() 를 보고 미룸
· 로그인이 끝났으면 요청하던 스레드가 화면 스레드에 로그인 창을 부탁함. 그 창의 요청만 겹쳐서 기다림.
  화면 스레드는 잠금을 쥐거나 기다리지 않고, 뒤의 일 (background · 조회 API) 은 로그인 창을 부탁하지도 기다리지도 않음
· 화면 부품은 화면 스레드에서만 지워지게: 파이썬의 쓰레기 모으기를 화면 스레드의 타이머로 하고 (_collect), 일하는 스레드가 끝난 뒤에 결과를 씀
"""
from __future__ import annotations

import gc
import logging
import threading
import time
import traceback
from typing import Callable

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QDialog, QLabel, QLineEdit, QPlainTextEdit, QTextEdit, QVBoxLayout
from shiboken6 import isValid

from ..remote import Client, Refused
from .gone import gone

log = logging.getLogger("qis.ui")
GC_MS = 1000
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
        self.gc_at = 0.0                    # 모두 훑는 것은 이때부터
        self.gc_timer = QTimer(self, interval=GC_MS)
        self.gc_timer.timeout.connect(self._collect)
        self.gc_timer.start()

    def _collect(self) -> None:
        """파이썬이 저절로 하던 것 (세대마다 정해진 수를 넘으면) 을 화면 스레드에서. 저절로 하게 두면 아무 스레드에서나 돌고,
        네트워크 스레드가 버려진 화면 부품을 지우다가 프로그램이 죽음. 모두 훑는 데 걸린 시간은 전체의 1% 까지만."""
        n, top = gc.get_count(), gc.get_threshold()
        if n[2] > top[2] and time.monotonic() >= self.gc_at:
            t = time.monotonic()
            gc.collect()
            self.gc_at = time.monotonic() + 100 * (time.monotonic() - t)
        elif n[1] > top[1]:
            gc.collect(1)
        elif n[0] > top[0]:
            gc.collect(0)

    def _do(self, fn) -> None:
        fn()


def _post(fn) -> None:
    try:
        _bridge.call.emit(fn)
    except RuntimeError:                    # 프로그램이 끝나는 중 — 받을 화면이 없음
        pass


class WaitWindow(QDialog):
    def __init__(self, what: str, parent=None):
        super().__init__(parent, Qt.Dialog | Qt.CustomizeWindowHint | Qt.WindowTitleHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("QIS")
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
        self.focus, self.held = QApplication.focusWidget(), []      # 쓰던 칸 · 기다리는 사이 먼저 온 글쇠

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
            t = threading.Thread(target=self._work, name="qis-server", daemon=True)
            t.start()
            while not self.done:
                self.loop.exec(QEventLoop.ExcludeUserInputEvents)
                if not self.done:           # 프로그램이 끝나는 중이면 고리가 바로 끝남
                    time.sleep(0.01)
            t.join()                        # 할 일은 끝났음 — 이 QObject 의 마지막 참조를 그 스레드가 놓지 않게
        finally:
            self.timer.stop()
            if self.win is not None:
                self.win.hide()
            if self.slow or self.held or self.what in ("save", "work"):
                self.flush()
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
            self.win.winId()                # QWindow 를 만듦 — 그 창에 온 입력도 거르게
            self.windows.append(self.win.windowHandle())
            self.windows[-1].installEventFilter(self)
            self.windows[-1].activeChanged.connect(self.focus_back)
        self.win.show()

    def focus_back(self) -> None:
        """기다리는 창이 그래도 포커스를 가져갔으면 (창 관리자가 표시를 따르지 않음) 쓰던 칸에 돌려줌."""
        w = self.focus
        if self.win is not None and QGuiApplication.focusWindow() is self.win.windowHandle() and w is not None and isValid(w):
            w.window().activateWindow()

    def flush(self) -> None:
        """쌓인 입력을 처리: 글쇠는 쓰던 칸으로, 마우스는 버림."""
        self.flushing = True
        self.focus_back()
        held, self.held = self.held, []
        for e in held:
            self.key(e)
        QApplication.processEvents()

    def key(self, e) -> None:
        """글쇠 하나를 쓰던 칸에. 단추를 누르거나 창을 닫게 되는 것은 버림."""
        w = self.focus
        w = w.window().focusWidget() if w is not None and isValid(w) else None        # Tab 으로 옮겨 갔을 수 있음
        if w is None or e.key() == Qt.Key_Escape or e.matches(QKeySequence.Cancel):
            return
        lines = isinstance(w, (QPlainTextEdit, QTextEdit))
        if lines or e.key() in (Qt.Key_Tab, Qt.Key_Backtab) or e.key() not in (Qt.Key_Return, Qt.Key_Enter) and (
                isinstance(w, (QLineEdit, QAbstractSpinBox)) or isinstance(w, QComboBox) and w.isEditable()):
            QApplication.sendEvent(w, e)

    def eventFilter(self, obj, e) -> bool:  # noqa: N802
        t = e.type()
        if self.paused or t != _K.Close and t not in _INPUT:
            return False
        if t == _K.Close:
            e.ignore()
            self.no_close()
            return True
        if t == _K.ShortcutOverride:        # 단축키가 되지 않고 글쇠로 오게
            e.accept()
        elif t == _K.KeyPress:
            e = QKeyEvent(t, e.key(), e.modifiers(), e.text(), e.isAutoRepeat(), e.count())
            self.key(e) if self.flushing else self.held.append(e)
        return True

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


def install(client: Client) -> None:
    """화면 스레드에서 부름: 이 연결의 요청이 창을 멈추지 않게 하고, 로그인이 끝나면 로그인 창을 띄우게 함."""
    global _ui, _bridge
    if _bridge is None or not isValid(_bridge) or _ui != threading.get_ident():
        _ui, _bridge = threading.get_ident(), _Bridge()
    gc.disable()                            # 대신 _Bridge._collect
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
    _tell(what, w.error)
    if w.error is not None:
        raise w.error
    return w.result


def _tell(what: str, err) -> None:
    for fn in list(WATCH):
        fn(what, err)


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
        _post(lambda: (t.join(), done(out, err)))           # 화면을 쥔 참조를 그 스레드가 마지막으로 놓지 않게
    t = threading.Thread(target=go, name="qis-check", daemon=True)
    t.start()


class Sending:
    """뒤에서 하는 저장 하나."""

    def __init__(self, client: Client, work: Callable, done: Callable, person: bool):
        self.client, self.work, self.done, self.person = client, work, done, person
        self.result = self.error = None
        self.end, self.told = threading.Event(), False
        self.thread = threading.Thread(target=self.go, name="qis-send", daemon=True)

    def go(self) -> None:
        try:
            with self.client.quiet(self.person):
                self.result = self.work()
        except Exception as e:  # noqa: BLE001 — 어떤 오류든 화면이 보고 정함
            self.error = e
        self.end.set()
        _post(self.finish)

    def finish(self) -> None:
        """화면 스레드에서: 결과를 넣음 (한 번만). 화면이 다른 답을 기다리는 중이면 그 뒤에."""
        global _count
        if self.told:
            return
        if busy():
            QTimer.singleShot(20, lambda: self.finish())
            return
        self.told = True
        self.thread.join()
        _count += 1
        _tell("save", self.error)
        self.done(self.result, self.error)

    def wait(self) -> None:
        """화면 스레드에서: 끝날 때까지 (다른 저장처럼) 기다려 결과를 넣음."""
        if not self.told:
            self.client.run(self.end.wait, "save")
            self.finish()


def send(client: Client, work: Callable, done: Callable, person: bool) -> Sending:
    """쓰는 사이 저절로 하는 저장: 창을 띄우지도 입력을 막지도 않음. 끝나면 화면 스레드에서 done(결과, 오류).
    로그인이 끝났으면 묻지 않고 오류로 — 치던 글이 로그인 창의 칸으로 가지 않게. person: 방금 사람이 쓴 것."""
    global _count
    _count += 1
    s = Sending(client, work, done, person)
    s.thread.start()
    return s


def place(e: BaseException) -> str:
    """로그에 남길 것: 오류의 종류와 난 자리 — 글에는 기록의 내용이 들어 있을 수 있음."""
    at = traceback.extract_tb(e.__traceback__)[-3:]
    return f"{type(e).__name__} ({' > '.join(f'{f.filename.replace(chr(92), chr(47)).rpartition(chr(47))[2]}:{f.lineno}' for f in at)})"
