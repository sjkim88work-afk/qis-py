"""입력 창의 Enter · 닫기 지킴이 (2026-12-31 사용성 점검).

1. Enter: Qt 의 창은 기본 단추를 정하지 않으면 첫 단추를 기본으로 삼아, 글 칸에서 Enter 를 치면 그 단추가 눌림
   (새 RCA · 신속대응 등록 = '취소' → 쓴 글이 사라짐, NCR 창 = '재발로 연결', 불량 등록 = 바로 저장하고 닫힘).
   no_enter(창) 을 걸면 Enter 는 초점이 있는 단추만 누름. 글 칸의 Enter 는 아무 단추도 누르지 않음
   (칸이 스스로 쓰는 Enter — 여러 줄 글의 줄바꿈 · 품번 검색 목록 고르기 · returnPressed — 는 그대로).
   fit.fit_dialog 가 불러 주므로 그 함수를 쓰는 창은 모두 해당. 창 하나에만 거는 필터임 (앱 전체 필터는 A3 미리보기에서 죽음).
2. 닫기: snapshot(창) 으로 처음 값을 적어 두고, 닫을 때 changed(창, 처음 값) 이면 discard_ok(창) 으로 물음.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QComboBox, QDialog, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QTableWidget, QTextEdit, QWidget)


class _NoEnter(QObject):
    def eventFilter(self, obj, e) -> bool:  # noqa: N802 (Qt 이름)
        if e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Return, Qt.Key_Enter) and isinstance(obj, QDialog):
            fw = obj.focusWidget()
            if isinstance(fw, QPushButton) and fw.isEnabled() and fw.isVisible():
                fw.click()
            return True
        return False


def no_enter(dlg: QDialog) -> None:
    """이 창에서 Enter 가 기본 단추를 누르지 않게 함 (초점이 있는 단추는 누름)."""
    if getattr(dlg, "_qis_no_enter", None) is None:
        dlg._qis_no_enter = _NoEnter(dlg)
        dlg.installEventFilter(dlg._qis_no_enter)


def snapshot(root: QWidget) -> list:
    """창 안 입력 칸의 지금 값 — 글 칸 · 고르기 · 체크 · 숫자/날짜 칸. 칸이 늘거나 줄어도 다른 값이 됨."""
    out: list = []
    for w in root.findChildren(QWidget):
        if isinstance(w, QLineEdit):
            if isinstance(w.parent(), (QComboBox, QAbstractSpinBox)) or w.objectName() == "qt_spinbox_lineedit":
                continue                      # 고르기 · 날짜 칸 안의 글 칸 — 바깥 칸에서 셈
            out.append(w.text())
        elif isinstance(w, (QPlainTextEdit, QTextEdit)):
            out.append(w.toPlainText())
        elif isinstance(w, QComboBox):
            out.append(w.currentText())
        elif isinstance(w, QAbstractSpinBox):
            out.append(w.text())
        elif isinstance(w, QAbstractButton) and w.isCheckable():
            out.append(w.isChecked())
        elif isinstance(w, QTableWidget):       # 칸에 바로 쓰는 표 (봉쇄 · 재고 처리 등)
            out.append([[(it.text() if (it := w.item(r, c)) else "") for c in range(w.columnCount())] for r in range(w.rowCount())])
    return out


def changed(root: QWidget, first: list | None) -> bool:
    return first is not None and snapshot(root) != first


def _ask(parent: QWidget) -> bool:
    return QMessageBox.question(parent, "닫기", "쓰던 내용이 있습니다 — 닫을까요?\n\n닫으면 쓰던 내용은 사라집니다.",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


ASK = _ask                 # 시험에서 바꿔 끼움


def discard_ok(parent: QWidget) -> bool:
    """쓰던 내용을 버리고 닫아도 되는지 물음."""
    return ASK(parent)
