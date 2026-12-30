"""입력 창을 마우스 바퀴로 내리다 고르기 상자의 값이 바뀌지 않는지 (2026-12-30) — 고른 뒤 초점이 남아 있어도, 바퀴는 바깥 창이 받음."""
from __future__ import annotations

import copy

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox

from qis.ui.pages.defect_form import DefectForm
from qis.ui.pages.inv import InvDialog
from qis.ui.pages.issue_form import IssueFormDialog
from qis.ui.pages.ncr_form import NcrDialog
from qis.ui.pages.qrqc_form import QrqcFormDialog
from qis.ui.pages.supaudit import AuditDialog
from test_defect_form_ui import env  # noqa: F401  (같은 시험 데이터)

OPEN = {
    "불량 등록": lambda db, w: DefectForm(db, w, None),
    "불량 상세": lambda db, w: DefectForm(db, w, "d5"),
    "NCR 발행": lambda db, w: NcrDialog(db, w, None),
    "귀책 조사": lambda db, w: InvDialog(db, w, "d5"),
    "이슈": lambda db, w: IssueFormDialog(db, w, None),
    "신속대응": lambda db, w: QrqcFormDialog(db, w, None),
    "협력사 심사": lambda db, w: AuditDialog(db, w),
}


def roll(w, dy=-120) -> bool:
    """바퀴 한 칸. 돌려줌: 이 칸이 받았는지 (받지 않으면 바깥 창이 굴러감)."""
    p = QPointF(w.rect().center())
    e = QWheelEvent(p, w.mapToGlobal(p), QPoint(), QPoint(0, dy), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(w, e)
    return e.isAccepted()


@pytest.mark.parametrize("name", list(OPEN))
def test_wheel_does_not_change_choice(env, name):  # noqa: F811
    dlg = OPEN[name](env["db"], env["writer"])
    dlg.show()
    box = [c for c in dlg.findChildren(QComboBox) if c.count() > 1]
    assert box
    form = getattr(dlg, "form", None) or getattr(dlg, "f", None)
    before = copy.deepcopy(getattr(form, "values", None))
    bad = []
    for c in box:
        for focus in (False, True):
            if focus:
                c.setFocus()                      # 값을 고른 바로 뒤에는 초점이 남아 있음
            i, t = c.currentIndex(), c.currentText()
            took = roll(c) | roll(c, 120) | roll(c)
            if took or (c.currentIndex(), c.currentText()) != (i, t):
                bad.append((focus, t, c.currentText()))
    assert not bad
    assert getattr(form, "values", None) == before
    dlg.close()


def test_wheel_in_rca_choice(qapp):
    """RCA 창 · 조치 표의 고르기 상자 — 전에는 초점이 있으면 바뀌었음."""
    from qis.ui.pages.rca_case import _combo
    got = []
    c = _combo([["a", "가"], ["b", "나"]], "a", got.append, False)
    c.show()
    c.setFocus()
    assert not roll(c) and c.currentData() == "a" and not got
    c.close()
