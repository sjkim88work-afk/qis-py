"""진행 현황 화면 시험 (offscreen) — 목록 · 이력이 qis/domain/prog.py 의 결과를 그대로 그리는지 (골든 묶음), 단추 · 줄 · 출처를 누르면
v6 처럼 거르기 · 고르기가 바뀌고 맞는 창이 열리는지, 대시보드 '지연 N' · '진행 화면' 이 이 화면으로 오는지.
글 · 순서가 v6.1 과 같은지는 tests/test_prog_golden.py.
"""
from __future__ import annotations

from datetime import timezone

import pytest
from PySide6.QtWidgets import QLabel, QPushButton

from qis.domain.terms import ball_text
from qis.domain import Db
from qis.domain import dash_report as DR
from qis.domain import prog as PG
from qis.domain import progress as P
from qis.ui.main_window import MainWindow
from qis.ui.pages import ncr_form as UNF
from qis.ui.pages import prog as UP
from qis.ui.pages.logbook import LogDialog
from test_dash_ui import boxes, env  # noqa: F401  (시험 준비를 같이 씀)
from test_prog_golden import GOLD, SETS, W, filt

pytestmark = pytest.mark.usefixtures("v61_rules")   # v6.1 과 같은지 보는 시험


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setattr(DR, "LOCAL_TZ", timezone.utc)


def _gold(name):
    s = SETS[name]
    return Db.from_records(s["records"], today=GOLD["today"], now=GOLD["now"]), s["out"]


def _rows(p):
    t = p.table
    return [[t.item(i, c).text() for c in range(3)] for i in range(t.rowCount())]


@pytest.mark.parametrize("name", ["기본", "손", "빈 DB"])
def test_list_and_hist_draw_golden(qapp, name):
    db, out = _gold(name)
    p = UP.ProgPage(db)
    for g in out["lists"]:
        p.f = filt(g["f"])
        p.refresh()
        assert [W(b.text()) for b in p.chips] == [c["t"] for c in g["chips"]]
        assert [b.isChecked() for b in p.chips] == [c["on"] for c in g["chips"]]
        assert [p.table.horizontalHeaderItem(i).text() for i in range(4)] == g["head"]
        assert [p.owner.itemText(i) for i in range(p.owner.count())] == g["owners"]
        assert [[p.sup.itemData(i), p.sup.itemText(i)] for i in range(p.sup.count())] == g["sups"]
        assert p.sup.currentData() == g["sup"] and p.owner.currentData() == g["owner"] and p.kind.currentData() == g["kind"]
        assert W(p.help.text()) == g["help"]
        if "empty" in g["rows"][0]:
            assert p.table.rowCount() == 1 and p.table.item(0, 0).text() == g["rows"][0]["empty"]
            continue
        assert _rows(p) == [[r["name"], r["sup"], ball_text(r["st"])] for r in g["rows"]], g["f"]      # v6.1 의 '공' 은 '지금 처리할 쪽' 으로 보임
        assert [W(p.table.item(i, 3).data(UP.HTML_ROLE)) != "" for i in range(len(g["rows"]))] == [True] * len(g["rows"])
        assert [p.table.item(i, 0).toolTip() for i in range(len(g["rows"]))] == [r["title"] for r in g["rows"]]
        sel = [i for i, r in enumerate(g["rows"]) if r["sel"]]
        assert sorted({ix.row() for ix in p.table.selectionModel().selectedRows()}) == sel
    for g in out["hists"]:
        p.f = filt(g["f"])
        p.refresh()
        if "none" in g:
            assert not p.hbody.isVisibleTo(p) and not p.win.isVisible()
            continue
        assert p.hbody.isVisibleTo(p) and p.win.isVisible()
        assert W(p.h_title.text()) == g["h"] and W(p.h_sub.text()) == g["sub"]
        assert p.h_open.text() == g["btns"][1]["t"]
        assert [b.text() for b in p.hbody.findChildren(QPushButton) if b.isCheckable()] == [k["t"] for k in g["kinds"]]
        assert [b.isChecked() for b in p.hbody.findChildren(QPushButton) if b.isCheckable()] == [k["on"] for k in g["kinds"]]
        assert p.hauto.isChecked() == g["auto"]
        assert p.flow.count() - 1 == len(g["flow"])
        if "empty" in g["rows"][0]:
            assert p.ev.rowCount() == 1 and p.ev.item(0, 0).text() == g["rows"][0]["empty"]
            continue
        assert p.ev.rowCount() == len(g["rows"])
        assert [[W(p.ev.item(i, 0).text()), p.ev.item(i, 1).text(), W(p.ev.cellWidget(i, 3).text().split(">", 1)[1].rsplit("<", 1)[0]),
                 W(p.ev.item(i, 4).text())] for i in range(len(g["rows"]))] == [[r["date"], r["kind"], r["src"].replace("&", "&amp;"), r["by"]]
                                                                                 for r in g["rows"]]


def test_clicks_change_filter_like_v6(qapp):
    db, _ = _gold("기본")
    p = UP.ProgPage(db)
    n_all = p.table.rowCount()
    p.chips[1].click()                         # 지연
    assert p.f.late == "1" and all(PG.prog_list(db, p.f).rows) and p.table.rowCount() < n_all
    p.chips[1].click()                         # 다시 누르면 풂
    assert p.f.late == "" and p.table.rowCount() == n_all
    p.chips[2].click()
    assert p.f.stale == "14" and p.f.late == ""
    p.chips[3].click()                         # 끝난 건
    assert p.f.done and p.f.stale == "" and p.table.horizontalHeaderItem(3).text() == "끝난 날"
    p.chips[0].click()
    assert not p.f.done and p.chips[0].isChecked()
    p.kind.setCurrentIndex(p.kind.findData("ncr"))
    assert p.f.kind == "ncr" and all(c["kind"] == "ncr" for c in p.lst.rows)
    p.kind.setCurrentIndex(0)
    p.q.setText("없는글자")
    p._deb.timeout.emit()
    assert p.f.q == "없는글자" and p.table.rowCount() == 1 and p.table.item(0, 0).text() == "조건에 맞는 진행 중인 건이 없습니다."
    p.q.setText("")
    p._deb.timeout.emit()
    sup = p.sup.itemData(1)
    p.sup.setCurrentIndex(1)
    assert p.f.sup == sup and p.sup.currentData() == sup
    p.sup.setCurrentIndex(0)
    if p.owner.count() > 1:
        p.owner.setCurrentIndex(1)
        assert p.f.owner == p.owner.currentData() and all(c["owner"] == p.f.owner for c in p.lst.rows)
        p.owner.setCurrentIndex(0)
    # 줄 누름 → 이력, 다시 누름 → 닫음 (v6 progSel)
    c = p.lst.rows[0]
    p._row_clicked(0, 0)
    assert p.f.sel == (c["kind"], c["id"]) and p.hbody.isVisibleTo(p) and p.hs.open_ == ("openCase", c["kind"], c["id"])
    assert [ix.row() for ix in p.table.selectionModel().selectedRows()] == [0]
    kb = [b for b in p.hbody.findChildren(QPushButton) if b.isCheckable()]
    if len(kb) > 1:
        kb[1].click()
        assert p.f.hk == kb[1].text() and all(e["kind"] == p.f.hk for e in p.hs.events)
    p.hauto.setChecked(False)
    assert p.f.hauto is False and not any(e["auto"] for e in p.hs.events)
    p._row_clicked(0, 0)
    assert p.f.sel is None and p.f.hk == "" and not p.hbody.isVisibleTo(p)
    p._row_clicked(0, 0)
    assert p.win.isVisible() and p.h_title.text() in p.win.windowTitle()
    p.h_close.click()                           # 이력 창 닫기 → 고른 건을 풂
    assert p.f.sel is None and not p.win.isVisible()
    p._row_open(0)                              # 두 번 누름 · Enter 로도 엶
    assert p.f.sel == (c["kind"], c["id"]) and p.win.isVisible()
    p._row_open(0)                              # 같은 건이면 닫지 않음
    assert p.f.sel == (c["kind"], c["id"])
    p.chips[3].click()                          # 끝난 건으로 바꾸면 고른 건을 풂 (v6)
    assert p.f.done and p.f.sel is None
    p.chips[3].click()
    assert p.f.hauto is False                   # 자동 기록 설정은 그대로


def test_late_filter_and_open_case(qapp):
    db, _ = _gold("기본")
    p = UP.ProgPage(db)
    p.f = PG.ProgFilter(kind="ncr", owner="x", stale="14", sup="s", q="q", sel=("ncr", "n"), hk="NCR", done=True, hauto=False)
    p.apply_filter({"late": True})              # 대시보드 '지연 N' (v6 dashGo('late')) — 다른 거르기는 풂, 자동 기록은 그대로
    assert p.f == PG.ProgFilter(late="1", hauto=False)
    assert p.chips[1].isChecked() and all(c["late"] for c in p.lst.rows) and len(p.lst.rows) == int(p.chips[1].text().split()[-1])
    done = PG.prog_done_cases(db)[0]
    p.open_case(done["kind"], done["id"])       # 끝난 건 → '끝난 건' 보기에서 고름
    assert p.f.done and p.f.sel == (done["kind"], done["id"]) and p.f.late == "" and p.hbody.isVisibleTo(p)


def test_sources_open_windows(env, monkeypatch):
    """이력의 출처 · '열기' 단추 → 그 창 (불량 기록 · NCR · 이슈 · RCA · 정기검사 이력)."""
    p = UP.ProgPage(env["db"], env["writer"], nav=lambda k, f=None: env["navs"].append((k, f)))
    kinds = {}
    for c in P.prog_cases(env["db"]) + PG.prog_done_cases(env["db"]):
        kinds.setdefault(c["kind"], c)
    assert {"ncr", "defect"} <= set(kinds)
    c = kinds["ncr"]
    p.open_case(c["kind"], c["id"])
    d = p.run(p.hs.open_)
    assert isinstance(d, UNF.NcrDialog) and d.nid == c["id"]
    links = [p.ev.cellWidget(i, 3) for i in range(p.ev.rowCount()) if p.ev.cellWidget(i, 3)]
    got = []
    p.run = lambda a: got.append(a)
    for lab in links:
        lab.linkActivated.emit("#")
    assert got and got == [e["open"] for e in p.hs.events]
    del p.run
    c = kinds["defect"]
    p.open_case(c["kind"], c["id"])
    assert isinstance(p.run(p.hs.open_), LogDialog)
    env["boxes"].clear()
    p.run(("openCase", "rca", "x"))
    assert p.run(("inspHistory", "없는 품번")) is None             # 정기검사 이력 (6단계-나) — 없는 품번이면 아무것도 안 함
    assert [b[1] for b in env["boxes"]] == ["RCA"]
    assert env["boxes"][0][2] == "이 RCA를 찾을 수 없습니다"
    from qis.ui.pages.insp import HistoryDialog
    part = {"id": "pz", "partNo": "QP-Z", "name": "시험 부품"}
    env["db"].put("parts", part)              # 메모리에만 (이력 창은 읽기만)
    h = p.run(("inspHistory", part["partNo"]))
    assert isinstance(h, HistoryDialog) and h.pn == part["partNo"]
    assert isinstance(p.run(("openCase", "insp", part["id"])), HistoryDialog)     # v6 openCase: 부품 id → 이력
    from qis.ui.pages.rca_case import CaseDialog              # RCA 건 창 (6단계-가2a)
    c = kinds["rca"]
    p.open_case(c["kind"], c["id"])
    dlg = p.run(p.hs.open_)
    assert isinstance(dlg, CaseDialog) and dlg.cid == c["id"]


def test_menu_and_late_filter_go_here(env):
    w = MainWindow(env["store"], env["writer"])
    kpi = w.page("kpi")
    prog = w.page("prog")
    assert isinstance(prog, UP.ProgPage)
    kpi.run(("dashGo", "late"))                # 진행 현황 메뉴는 없음 (2026-12-31) — 지연은 첫 화면의 '기한 지난 것' 으로
    fu = w.stack.currentWidget()
    assert w.current == "fu" and "prog" not in w.buttons and fu.view == "late" and fu.show_.currentData() == "late"
    assert fu.model.rows and all(r.late for r in fu.model.rows)
    w.go("prog")                               # 예전 길 → 내부 탭
    assert w.current == "fu" and fu.tab == "in" and fu.view == ""
    assert not [x for x in w.findChildren(QLabel) if "진행 현황 — 파이썬판에서 아직" in x.text()]
    w.close()
