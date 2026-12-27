"""진행 현황의 보드 · 타임라인 (v6.1 에 없는 보기) — 목록과 같은 건 · 같은 지연을 보이는지, 누르면 같은 이력 창이 열리는지."""
from __future__ import annotations

import pytest
from test_prog_golden import GOLD, SETS

from qis.domain import Db
from qis.domain import prog as PG
from qis.domain import prog_view as PV

TODAY = "2026-12-19"


def _gold(name):
    return Db.from_records(SETS[name]["records"], today=GOLD["today"], now=GOLD["now"])


def _ncr(i, **kw):
    n = {"id": i, "no": i, "partNo": "P-1", "partName": "NUT", "issueDate": "2026-12-01", "reqType": "8D 보고서", **kw}
    return {"coll": "ncrs", "id": i, "data": n}


def _db(bad=True):
    sent = {"notifyDate": "2026-12-01", "requestDate": "2026-12-01"}
    return Db.from_records([
        _ncr("late", **sent, dueDate="2026-12-10"),
        _ncr("soon", **sent, dueDate="2026-12-22"),
        _ncr("later", **sent, dueDate="2027-01-20"),
        _ncr("ok", **sent, dueDate="2026-12-08", replyDate="2026-12-07", validity="적정", verifyDue="2027-01-05"),
    ] + ([_ncr("bad", **sent, dueDate="날짜 아님")] if bad else []), today=TODAY, now=TODAY + "T00:00:00.000Z")


def test_board_by_due_and_by_ncr_stage():
    db = _db()
    L = PG.prog_list(db, PG.ProgFilter())
    got = {k: {L.rows[i]["id"] for i in v} for k, v in PV.board(db, L.rows)}
    assert list(got) == PV.DUE_COLS
    assert "late" in got["지연"] and got["7일 안"] == {"soon"} and got["그 뒤"] == {"later", "ok"}
    R = PG.prog_list(db, PG.ProgFilter(kind="ncr")).rows
    got = {k: {R[i]["id"] for i in v} for k, v in PV.board(db, R, "ncr")}
    assert list(got) == ["미통보", "대책요청", "대책서 검토", "승인(검증대기)"]
    assert got["대책요청"] == {"late", "soon", "later", "bad"} and got["승인(검증대기)"] == {"ok"}


@pytest.mark.parametrize("name", list(SETS))
@pytest.mark.parametrize("done", [False, True])
def test_same_cases_and_late_as_list(name, done):
    db = _gold(name)
    for kind, _ in PG.KINDS:
        rows = PG.prog_list(db, PG.ProgFilter(kind=kind, done=done)).rows
        assert sorted(i for _, v in PV.board(db, rows, kind, done) for i in v) == list(range(len(rows)))   # 빠짐 · 겹침 없음
        assert not any(" D+" in k or " D-" in k for k, _ in PV.board(db, rows, kind, done))       # 일수마다 열이 생기지 않음
        tl = PV.timeline(db, rows)
        assert len(tl) == len(rows)
        for c, t in zip(rows, tl):
            assert {m["d"] for m in t["marks"] if m["late"]} == {PV.iso(x["d"]) for x in c["late"]} - {""}
            nd = PV.iso((c["next"] or {}).get("nextDate"))
            assert not nd or any(m["d"] == nd and not m["done"] for m in t["marks"])
        a, b = PV.span(db, tl)
        assert a < db.today < b


def test_bad_and_far_dates():
    assert [PV.iso(x) for x in ("2026-12-01T10:00", "2026-13-01", "", None, 3)] == ["2026-12-01", "", "", "", ""]
    a, b = PV.span(_db(), [{"start": "0206-01-01", "end": "9999-12-31", "marks": []}])
    assert a > "2025" and b < "2029"


def test_views_draw_and_open(qapp):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from qis.ui.pages.prog import ProgPage
    db = _db(bad=False)                        # 목록의 기한 배지 (nx_badge) 는 날짜가 아닌 기한을 못 그림 — 예전부터
    p = ProgPage(db)
    p.resize(1200, 700)
    p.show()
    before = repr(db.ncrs)
    p.views[1].click()
    assert p.stack.currentWidget() is p.board and len(p.board.cards) == len(p.lst.rows) and p.zoom.isHidden()
    assert p.help.text() == PV.HELP_BOARD
    c = p.board.cards[0]
    rid = p.lst.rows[c.i]["id"]
    QTest.mouseClick(c, Qt.LeftButton)
    assert p.f.sel == ("ncr", rid) and p.win.isVisible()
    p.h_close.click()
    assert p.f.sel is None
    p.views[2].click()
    t = p.tline
    qapp.processEvents()
    assert p.stack.currentWidget() is t and not p.zoom.isHidden() and len(t.tl) == len(p.lst.rows)
    assert t.name_w() < t.x_of(db.today) < t.viewport().width()          # 처음에 오늘이 보임
    QTest.mouseClick(t.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(30, t.HEAD + t.ROW + 5))
    assert p.f.sel == ("ncr", p.lst.rows[1]["id"]) and t.sel == 1
    p.h_close.click()
    for i in range(p.zoom.count()):
        p.zoom.setCurrentIndex(i)
        assert not t.grab().isNull()
    p.q.setText("없는글자")
    p._deb.timeout.emit()
    assert t.tl == [] and not t.grab().isNull()
    p.views[1].click()
    assert p.board.cards == []
    p.views[0].click()
    assert p.stack.currentWidget() is p.table and p.table.rowCount() == 1 and p.help.text() == PG.HELP
    assert repr(db.ncrs) == before                                       # 보기만 함
    p.close()
