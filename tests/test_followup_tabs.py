"""협력사 F/U 의 탭 (협력사 / 내부 / 끝난 건) — 진행 현황 메뉴를 이 화면으로 합침 (2026-12-31 사용자 결정).

내부 탭 = 진행 현황에 있던 건 가운데 협력사 탭에 없는 것. 두 탭을 합치면 진행 현황의 건이 하나도 빠지지 않아야 함.
"""
from __future__ import annotations

import pytest

from qis.domain import Db
from qis.domain import followup as F
from qis.domain import prog as PG
from qis.domain import progress as P
from qis.ui import nav
from qis.ui.pages import followup as U
from test_prog_golden import GOLD, SETS


@pytest.fixture()
def db():
    return Db.from_records(SETS["기본"]["records"], today=GOLD["today"], now=GOLD["now"])


def test_no_case_is_lost(db):
    """진행 현황에 있던 건은 협력사 탭이나 내부 탭 어느 한 곳에 있음 (NCR 은 협력사 탭)."""
    sup = {(r.kind, r.id) for r in F.rows(db)}
    inn = {(r.kind, r.id) for r in F.in_rows(db)}
    cases = {(c["kind"], c["id"]) for c in P.prog_cases(db)}
    assert inn and not (sup & inn) and all(k != "ncr" for k, _ in inn)
    assert {x for x in cases if x[0] != "ncr"} <= sup | inn
    assert {r.id for r in F.rows(db) if r.kind == "ncr"} >= {i for k, i in cases if k == "ncr"}
    assert [(r.kind, r.id) for r in F.done_rows(db)] == [(c["kind"], c["id"]) for c in PG.prog_done_cases(db)][:F.DONE_MAX]


def test_internal_rows_show_step_and_task(db):
    rs = F.in_rows(db)
    assert {r.kind for r in rs} <= {"rca", "insp", "defect"}
    for r in rs:
        c = next(c for c in P.prog_cases(db) if (c["kind"], c["id"]) == (r.kind, r.id))
        cur = [x for x in r.steps if x["st"] in ("cur", "late")]
        assert len(cur) == 1 and r.do and r.tag == F.KIND_KO[r.kind] and r.hist == (r.kind, r.id) and r.go and r.act == r.go
        assert r.late == bool(c["late"]) and (cur[0]["st"] == "late") == (bool(c["late"]) or (r.kind == "insp" and P.insp_state(db, c["obj"]) in ("ng", "late")))
        if r.kind == "rca":
            assert cur[0]["l"] == c["obj"]["Stage"] and r.go == ("czOpenCase", r.id)
    late = [r for r in rs if r.late]
    assert rs[:len(late)] == late                                  # 지난 것이 위
    assert F.badge_n(db) == sum(1 for r in F.rows(db) if r.late or r.ask) + len(late)


def test_tabs_on_page(qapp, db, monkeypatch):
    p = U.FollowupPage(db, writer=object())
    did, opened = [], []
    monkeypatch.setattr(p, "run", lambda a: did.append(a))
    monkeypatch.setattr(nav, "PROG_OPEN", [lambda k, i: opened.append((k, i))])
    p.resize(1300, 800)
    p.show()
    assert p.tabs["sup"].isChecked() and p.tabs["in"].text() == f"내부 {len(F.in_rows(db))}" and p.tabs["done"].text() == "끝난 건"
    assert not p.todo.isVisible() and p.kpi_row.isVisible() and not p.table.isColumnHidden(U.C_MISS)
    p.table.clicked.emit(p.model.index(0, U.C_HIST))               # 줄의 '이력' 단추 → 전체 이력 창
    r0 = p.model.rows[0]
    assert opened == [(r0.kind, r0.id)] and did == []
    p.tabs["in"].click()
    assert p.tab == "in" and [r.id for r in p.model.rows] == [r.id for r in F.in_rows(db)]
    assert "끝나지 않은 내부 건" in p.count.text() and not p.kpi_row.isVisible() and p.table.isColumnHidden(U.C_MISS)
    assert p.todo.isVisible() == bool(p.todo.rows)
    assert p.model.headerData(U.C_CASE, U.Qt.Horizontal) == "건"
    r = p.model.rows[0]
    p.table.clicked.emit(p.model.index(0, U.C_BTN))
    p.table.clicked.emit(p.model.index(0, U.C_HIST))
    assert did == [r.go] and opened[-1] == (r.kind, r.id)
    p.set_view("late")
    assert p.model.rows and all(x.late for x in p.model.rows) and p.show_.currentData() == "late"
    p.tabs["done"].click()
    assert [x.id for x in p.model.rows] == [x.id for x in F.done_rows(db)] and all(x.done for x in p.model.rows)
    assert p.table.isColumnHidden(U.C_BTN) and p.show_.isHidden() and p.model.headerData(U.C_DUE, U.Qt.Horizontal) == "끝난 날"
    p.table.clicked.emit(p.model.index(0, U.C_HIST))
    assert opened[-1] == (p.model.rows[0].kind, p.model.rows[0].id)
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QPixmap
    for k in ("sup", "in", "done"):
        p.set_tab(k)
        p.render(QPixmap(p.size()), QPoint())                      # 그리기가 오류 없이 됨
    p.apply_filter({"view": "me"})                                 # 다른 화면에서 건 거르기는 협력사 탭으로
    assert p.tab == "sup" and p.view == "me"
    p.close()
