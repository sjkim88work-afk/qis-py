"""창에서 진행 현황으로 (v6 progOpen) — NCR 창 · 불량 진행 창의 '전체 이력 · A3 보고서'.

주 창 (MainWindow) 이 PROG_OPEN 을 걸어 둔다. 주 창이 없으면 (창만 따로 연 시험 등) 단추를 내지 않는다.
고치던 내용이 있으면 v6 처럼 먼저 묻는다 (LEAVE_ASK — 시험에서 바꿔 끼움).
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QMessageBox

PROG_OPEN: list[Callable[[str, str], None]] = []      # [주 창의 열기 함수] (마지막에 만든 주 창)
LABEL = "전체 이력 · A3 보고서"
TIP = "진행 현황에서 이 건의 전체 이력을 엽니다. A3 보고서는 건이 종결된 뒤에 거기서 출력합니다"


def _leave_ask(parent) -> bool:
    b = QMessageBox(QMessageBox.Question, "고치던 내용을 저장하지 않고 이동할까요?", "먼저 저장하려면 취소를 누른 뒤 저장하세요.", parent=parent)
    go = b.addButton("이동", QMessageBox.AcceptRole)
    b.addButton("취소", QMessageBox.RejectRole)
    b.exec()
    return b.clickedButton() is go


LEAVE_ASK = _leave_ask


def available() -> bool:
    return bool(PROG_OPEN)


def prog_open(kind: str, rid) -> bool:
    if not PROG_OPEN:
        return False
    PROG_OPEN[-1](kind, rid)
    return True


def leave_and_open(dlg, kind: str, rid, dirty: bool, close: Callable[[], None]) -> bool:
    """창을 닫고 진행 현황에서 그 건을 엶. 고치던 내용이 있으면 먼저 물음 (취소하면 그대로)."""
    if dirty and not LEAVE_ASK(dlg):
        return False
    close()
    return prog_open(kind, rid)
