"""Qt 의 진짜 입력 줄에 글쇠와 누르기를 넣음 — 사용자가 프로그램이 바쁜 사이 친 것처럼 다음에 사건을 돌릴 때 전해짐.

QTest 는 넣자마자 전해서 (사건을 스스로 돌림) 쌓이는 입력을 흉내낼 수 없음. 리눅스 · 맥의 Qt 에서만 (CI 의 server 작업은 리눅스).
"""
from __future__ import annotations

import ctypes
import functools
import sys
from pathlib import Path

import PySide6
from PySide6.QtCore import QEvent, Qt
from shiboken6 import getCppPointer

NAMED = {"\t": Qt.Key_Tab, "\n": Qt.Key_Return, "\b": Qt.Key_Backspace, "\x1b": Qt.Key_Escape}
KEY = "_ZN22QWindowSystemInterface14handleKeyEventINS_20AsynchronousDeliveryEEEbP7QWindowN6QEvent4TypeEi6QFlagsIN2Qt16KeyboardModifierEERK7QStringbt"
MOUSE = ("_ZN22QWindowSystemInterface16handleMouseEventINS_20AsynchronousDeliveryEEEbP7QWindowRK7QPointFS6_6QFlagsIN2Qt11MouseButtonEES9_"
         "N6QEvent4TypeES7_INS8_16KeyboardModifierEENS8_16MouseEventSourceE")


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _String(ctypes.Structure):
    """QString."""
    _fields_ = [("d", ctypes.c_void_p), ("ptr", ctypes.c_void_p), ("size", ctypes.c_ssize_t)]


_kept = []                      # 줄에 선 글자 — _String 은 가리키기만 함


@functools.cache
def _call(name: str, *args):
    lib = "QtGui.framework/Versions/A/QtGui" if sys.platform == "darwin" else "libQt6Gui.so.6"
    f = ctypes.CDLL(str(Path(PySide6.__file__).parent / "Qt" / "lib" / lib))[name]
    f.argtypes, f.restype = args, ctypes.c_bool
    return f


def keys(window, text: str) -> None:
    """window: QWindow. 글자마다 누름 · 뗌."""
    f = _call(KEY, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(_String), ctypes.c_bool, ctypes.c_ushort)
    for ch in text:
        code = NAMED.get(ch) or Qt.Key(ord(ch.upper()))
        raw = ch.replace("\n", "\r").encode("utf-16-le")
        _kept.append(ctypes.create_string_buffer(raw + b"\0\0"))
        q = _String(None, ctypes.addressof(_kept[-1]), len(raw) // 2)
        for t in (QEvent.KeyPress, QEvent.KeyRelease):
            f(getCppPointer(window)[0], t.value, int(code), 0, ctypes.byref(q), False, 1)


def click(widget) -> None:
    """부품 가운데를 한 번 누름."""
    point = ctypes.POINTER(_Point)
    f = _call(MOUSE, ctypes.c_void_p, point, point, *[ctypes.c_int] * 5)
    top = widget.window()
    p = widget.mapTo(top, widget.rect().center())
    g = top.mapToGlobal(p)
    for t, held in ((QEvent.MouseButtonPress, 1), (QEvent.MouseButtonRelease, 0)):
        f(getCppPointer(top.windowHandle())[0], ctypes.byref(_Point(p.x(), p.y())), ctypes.byref(_Point(g.x(), g.y())), held, 1, t.value, 0, 0)
