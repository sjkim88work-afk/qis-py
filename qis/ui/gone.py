"""다시 그릴 때 빼는 칸 지우기.

deleteLater 만 하면 지금 사건 고리가 끝날 때까지 칸이 남아 보임 — 창 (exec) 이 떠 있는 동안에는 창을 닫을 때까지 남아
새 칸과 겹쳐 보임 (2026-12-17 사용자: 증빙 첨부 안내 글이 두 번 겹쳐 보임). 먼저 숨긴 뒤 지움.
"""
from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QWidget


def gone(o: QObject | None) -> None:
    if o is None:
        return
    if isinstance(o, QWidget):
        o.hide()
    o.deleteLater()
