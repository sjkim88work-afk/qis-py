"""진행 현황 이력에 다른 해 날짜가 섞여 순서가 틀린 것처럼 보이던 것 (2026-12-29) — 바퀴 · 평가일 확인 · 승인일 따라감 · 연도 표시."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from qis.domain import Db
from qis.domain import ncr_eval as E
from qis.domain import ncr_form as F
from qis.domain import prog as PG
from qis.ui.dates import DateField
from qis.ui.pages.defects import DateBox

TODAY = "2026-12-29"


def _db(day="2023-12-28", approved=None):
    ev = {"id": "e1", "type": "간이 대책서", "date": day, "by": "", "sc": {"s1": 1, "s2": 1, "s3": 1, "s4": 1}, "cm": {}, "note": ""}
    n = {"id": "n1", "no": "N-1", "issueDate": "2026-12-15", "notifyDate": "2026-12-15", "reqType": "간이 대책서", "requestDate": "2026-12-18",
         "dueDate": "2026-12-23", "replyDate": "2026-12-24", "validity": "적정", "evals": [ev], "approvedDate": approved or day,
         "evalScore": 100, "evalVerdict": "승인", "defectIds": [], "logs": []}
    return Db.from_records([{"coll": "ncrs", "id": "n1", "data": n}], today=TODAY, now=TODAY + "T00:00:00.000Z")


@pytest.mark.parametrize("cls", [DateField, DateBox])
@pytest.mark.parametrize("focus", [False, True])
def test_wheel_does_not_change_date(qapp, cls, focus):
    w = cls()
    w.set_iso("2026-12-28")
    w.show()
    if focus:
        w.setFocus()
    p = QPointF(w.rect().center())
    for o in (w, w.lineEdit()):
        e = QWheelEvent(p, w.mapToGlobal(p), QPoint(), QPoint(0, -360), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(o, e)
        assert not e.isAccepted()                 # 바깥 창이 굴러감
    assert w.iso() == "2026-12-28"
    w.close()


def test_eval_before_issue_is_refused():
    db = _db()
    r = F.save_ncr(db, F.open_ncr(db, "n1"))
    assert "평가일" in r.error and r.tab == "r" and not r.changes


def test_approved_date_follows_corrected_eval():
    db = _db()
    f = F.open_ncr(db, "n1")
    E.set_field(f, "date", "2026-12-28")
    r = F.save_ncr(db, f)
    assert not r.error and r.record["approvedDate"] == "2026-12-28"


def test_other_approved_date_is_kept():
    db = _db("2026-12-27", approved="2026-12-26")
    f = F.open_ncr(db, "n1")
    E.set_field(f, "date", "2026-12-28")
    assert F.save_ncr(db, f).record["approvedDate"] == "2026-12-26"


def test_other_year_is_shown():
    db = _db()
    got = [PG.event_cells(e, db.today)["date"] for e in PG.prog_events(db, PG.prog_bundle(db, "ncr", "n1"))]
    assert got[0] == "12-24" and got[-2:] == ["2023-12-28", "2023-12-28"]
