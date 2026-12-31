"""v6.1 대시보드에서 옮긴 것의 화면 시험 (offscreen) — 진행 현황의 '오늘 챙길 일' (TodoBox) · KPI 의 '월별 불량' · 메뉴 옆 숫자.

줄 · 숫자가 v6.1 과 같은지는 tests/test_dash_golden.py 가 본다. 여기서는 협력사 F/U 에 있는 건을 빼는지, 누르면 맞는 창 · 화면으로 가는지.
"""
from __future__ import annotations

import json
import sqlite3
from html import escape
from pathlib import Path

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton

from qis.db import Store
from qis.domain import Db
from qis.domain import dash as D
from qis.domain import followup as FU
from qis.paths import db_path
from qis.ui.main_window import MainWindow
from qis.ui.pages import kpi as UK
from qis.ui.pages import ncr_actions as UNA
from qis.ui.pages import ncr_form as UNF
from qis.ui.pages import prog as UP
from qis.ui.rich import HTML_ROLE
from qis.write import Writer
from test_dash_golden import SETS, act
from test_write_golden import base_db

GOLD = json.loads((Path(__file__).parent / "golden" / "dash_v61.json").read_text(encoding="utf-8"))
TODAY = GOLD["today"]


def _load(tmp_path, name):
    """골든 묶음의 기록만 든 v6.1 (스키마 4) DB."""
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))          # 시험용 기본 기록은 비움 (v6.1 표 · 사용자는 둠)
    for t in ("records", "record_versions", "defects", "ncrs", "ncr_defects", "parts", "receipts", "suppliers", "files"):
        c.execute(f"DELETE FROM {t}")
    c.commit()
    c.close()
    recs = SETS[name]["records"]
    if recs:
        w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
        r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in recs])
        assert all(x.get("ok") for x in r["results"])
        w0.close()
    return data


@pytest.fixture
def boxes(qapp, monkeypatch):
    out = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: out.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())     # 창을 띄우지 않음
    return out


@pytest.fixture
def env(tmp_path, boxes, request):
    data = _load(tmp_path, getattr(request, "param", "손"))
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    navs = []
    yield {"data": data, "db": db, "writer": w, "boxes": boxes, "navs": navs, "store": store}
    w.close()
    store.close()


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid)).fetchone()
    c.close()
    return json.loads(r[0]) if r else None


def _page(env, ro=False, cls=UP.ProgPage):
    return cls(env["db"], None if ro else env["writer"], "시험" if ro else "", nav=lambda k, f=None: env["navs"].append((k, f)))


def _want(db, ro=False):
    return D.today_items(db, ro, skip={r.id for r in FU.rows(db)})


def _rows(box):
    """표의 (구분 글, 대상 글, 내용 글, 단추 글들)."""
    out = []
    for i in range(box.table.rowCount()):
        who, bw = box.table.cellWidget(i, 1), box.table.cellWidget(i, 3)
        out.append((box.table.item(i, 0).data(HTML_ROLE), who.text() if who else "", box.table.cellWidget(i, 2).toolTip(),
                    [b.text() for b in bw.findChildren(QPushButton)] if bw else []))
    return out


@pytest.mark.parametrize("env", ["손", "기본"], indirect=True)
def test_todo_draws_domain(env):
    p = _page(env)
    want = _want(env["db"])
    rows = _rows(p.todo)
    assert want and len(rows) == len(want) and p.todo.isVisibleTo(p) and p.todo.fold.text() == f"오늘 챙길 일 {len(want)}건"
    assert not p.todo.table.isVisibleTo(p)       # 처음에는 접혀 있음 (표가 가려지지 않게 — 2026-12-31)
    p.todo.fold.click()                          # 제목을 누르면 펼침
    assert p.todo.table.isVisibleTo(p)
    for (kind, who, text, btns), r in zip(rows, want):
        assert (escape(r.kind["t"]) in kind) if r.kind else kind == ""
        assert (escape(r.who["t"]) in who) if r.who else who == ""
        assert text == r.text and btns == [b["t"] for b in r.btns]
    p.todo.fold.click()                          # 접으면 다시 그려도 접힌 채
    p.refresh()
    assert not p.todo.table.isVisibleTo(p) and p.todo.isVisibleTo(p)


@pytest.mark.parametrize("env", ["기본"], indirect=True)
def test_todo_has_all_but_followup_rows(env):
    """v6.1 할 일 = 협력사 F/U + '오늘 챙길 일' — 옮기면서 빠진 건이 없음. F/U 에 없는 표시 (에스컬레이션 · 원인 불명 · RCA 권고) 는 F/U 의 건도 남음."""
    db = env["db"]
    fu = {r.id for r in FU.rows(db)}
    key = lambda r: (r.kind["t"] if r.kind else "", r.who["t"] if r.who else "", r.text)  # noqa: E731
    al, mine = D.today_items(db), _want(db)
    gone = [r for r in al if key(r) not in {key(x) for x in mine}]
    assert gone and all(r.ids & fu or r.text.startswith("외 ") for r in gone)
    tags = {r.kind["t"] for r in mine if r.kind}
    assert {"격리 확인", "이슈 분류 대기", "신속대응 지연", "정기검사 지연"} <= tags
    in_fu = {"회신지연", "미통보", "D3 봉쇄 지연", "NCR 권고", "FAR 미요청", "FAR 회신 지연"}          # F/U 가 안 보이는 건 (처리 완료 · 협력사 없음) 만 남음
    assert not [r for r in mine if r.kind and r.kind["t"] in in_fu and r.ids & fu]
    esc = {r.who["t"] for r in al if r.kind and r.kind["t"].startswith("에스컬레이션")}
    assert esc and esc == {r.who["t"] for r in mine if r.kind and r.kind["t"].startswith("에스컬레이션")}


def test_todo_is_not_redrawn_by_list_filters(env, monkeypatch):
    p = _page(env)
    n = []
    monkeypatch.setattr(p.todo, "refresh", lambda: n.append(1))
    p.chip(1)
    p._set(q="zz")
    assert n == []
    p.refresh()
    assert n == [1]


def test_kpi_month(env, monkeypatch):
    """KPI 의 '월별 불량' — 숫자는 v6.1 '이번 달 발생' 그대로, 기준월을 바꾸면 다시 셈, 누르면 거르기를 건 목록으로."""
    db, navs = env["db"], env["navs"]
    p = _page(env, cls=UK.KpiPage)

    def tiles():
        return [(t.l.text(), t.s.text()) for t in p.mon_tiles]
    assert tiles() == [(k["l"], k["s"]) for k in D.month_kpis(db, "2026-12")]
    for i in range(4):
        QTest.mouseClick(p.mon_tiles[i], Qt.LeftButton)
    m12 = {"from": "2026-12-01", "to": "2026-12-31"}
    assert navs == [("defect", m12), ("defect", m12), ("copq", {"year": "2026"}), ("defect", {**m12, "sev": "A"})]
    monkeypatch.setattr(p.month, "hasFocus", lambda: True)          # 칸에서 치는 중에는 그대로
    p.month.setDate(QDate(2026, 11, 1))
    assert p._mon_shown == "2026-12"
    p.month.editingFinished.emit()
    assert p.m() == p._mon_shown == "2026-11" and tiles() == [(k["l"], k["s"]) for k in D.month_kpis(db, "2026-11")]


def test_run_targets(env, monkeypatch):
    """누르면 하는 일 (qis/ui/acts.py) — 진행 현황 · KPI · 협력사 F/U 가 같이 씀."""
    p = _page(env, cls=UK.KpiPage)
    navs, boxes = env["navs"], env["boxes"]
    for a in (("dashGo", "ncrOpen"), ("dashGo", "replyLate"), ("dashGo", "inv"), ("go", "defect"), ("dashGo", "late"), ("go", "prog"), ("go", "case"),
              ("go", "insp", "due")):
        p.run(a)
    assert navs == [("ncr", {"status": "open"}), ("ncr", {"status": "replyLate"}), ("defect", {"status": "inv"}), ("defect", None),
                    ("prog", {"late": True}), ("prog", None), ("case", None), ("insp", {"ipf": "due"})]
    from qis.ui.pages import insp as UIN
    boxes.clear()
    seen = []
    monkeypatch.setattr(UIN.InspFormDialog, "exec", lambda self: seen.append((self.f.values["partNo"], self.info.text())) or 0)
    monkeypatch.setattr(UIN.ModelCyclesDialog, "exec", lambda self: seen.append(self.windowTitle()) or 0)
    assert p.run(("editInsp", None, {"partNo": "X"})) is False
    assert p.run(("inspModelCycles",)) is False
    assert seen == [("X", "품번을 고르세요"), "정기검사 차종별 기본 주기"] and not boxes
    assert p.run(("czFromDefect", "x")) is False and not boxes          # RCA 요청 (6단계-가4) — 없는 불량이면 아무것도 안 함
    from qis.ui.pages.rca_case import CaseDialog  # RCA 건 창 (6단계-가2a)
    cid = env["db"].c["cases"][0]["id"]
    assert isinstance(p.run(("openCase", "rca", cid)), CaseDialog)
    assert p.run(("czOpenCase", cid, "actions")).tab == "actions"
    boxes.clear()
    assert p.run(("czOpenCase", "x")) is None and boxes[0][1:] == ("RCA", "이 RCA를 찾을 수 없습니다")


def test_rows_open_windows(env, monkeypatch):
    from qis.ui.pages.cost import CostDialog
    from qis.ui.pages.defect_form import DefectForm
    from qis.ui.pages.logbook import LogDialog
    p = _page(env)
    d = p.run(("editNcr", "hn1"))
    assert isinstance(d, UNF.NcrDialog) and d.nid == "hn1"
    assert isinstance(p.run(("openCase", "ncr", "hn2")), UNF.NcrDialog)
    assert isinstance(p.run(("openLog", "h2")), LogDialog)
    assert isinstance(p.run(("openCase", "defect", "h2")), LogDialog)
    assert isinstance(p.run(("editDefect", "h1")), DefectForm)
    assert isinstance(p.run(("openCost", "h1")), CostDialog)
    assert p.run(("editDefect", "없음")) is None and p.run(("editNcr", "없음")) is None
    d = p.run(("ppmScarIssue", "s1"))          # PPM 초과 → 협력사 · 기간이 채워진 새 NCR
    assert isinstance(d, UNF.NcrDialog) and d.nid is None and d.f.values["supplierId"] == "s1"
    monkeypatch.setattr(UNF, "_ask", lambda title, body, ok, alt: True)
    d = p.run(("ncrFromDefect", "h1"))
    assert isinstance(d, UNF.NcrDialog) and d.nid is None and d.f.links == ["h1"]
    # 표의 링크 · 단추가 run 으로 이어짐
    called = []
    monkeypatch.setattr(p, "run", lambda a: called.append(a))
    p.todo.refresh()
    for i in range(p.todo.table.rowCount()):
        who = p.todo.table.cellWidget(i, 1)
        if who and "<a " in who.text():
            who.linkActivated.emit("0")
        bw = p.todo.table.cellWidget(i, 3)
        for b in (bw.findChildren(QPushButton) if bw else []):
            b.click()
    want = []
    for r in p.todo.rows:
        if r.who and r.who["go"]:
            want.append(r.who["go"])
        want += [b["go"] for b in r.btns]
    assert called == want and ("ppmScarIssue", "s1") in called


@pytest.mark.parametrize("env", ["적음"], indirect=True)
def test_quick_notify_saves_and_redraws(env, monkeypatch):
    db, data = env["db"], env["data"]
    p = _page(env)
    n = []
    monkeypatch.setattr(p.todo, "refresh", lambda: n.append(1))
    asked = []
    monkeypatch.setattr(UNA, "ask_box", lambda parent, title, body, ok, alt="": asked.append(title) or True)
    p.run(("ncrQuickNotify", "n1"))
    assert asked and _rec(data, "ncrs", "n1").get("notifyDate") == TODAY and db.by_id("ncrs", "n1")["notifyDate"] == TODAY
    assert n                                                  # 저장 뒤 다시 그림


def test_readonly(env):
    p = _page(env, ro=True)
    btns = p.todo.table.findChildren(QPushButton)
    assert not any(b.isEnabled() for b in btns) and p.todo.table.rowCount() == len(_want(env["db"], True))


def test_empty_db(tmp_path, boxes):
    data = _load(tmp_path, "빈 DB")
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    p = UP.ProgPage(db, None, "시험")
    assert not p.todo.isVisibleTo(p)
    store.close()


@pytest.mark.parametrize("env", ["적음"], indirect=True)
def test_main_window_badges_and_filters(env, monkeypatch):
    monkeypatch.setattr("qis.domain.model._clock", lambda: TODAY)      # 주 창은 DB 를 스스로 읽어 이 PC 의 오늘을 씀
    win = MainWindow(env["store"], env["writer"])
    db = win.db
    want = D.nav_counts(db)
    assert any(want.values())
    assert "prog" not in win.badges                          # 진행 현황 메뉴는 없음 — 그 숫자는 첫 화면 (협력사 F/U) 에
    for k, n in want.items():
        if k in win.badges:
            assert win.badges[k].isVisibleTo(win) == bool(n) and (not n or win.badges[k].text() == str(n))
    kpi = win.page("kpi")
    dp = win.page("defect")
    dp.v_inv.click()
    assert dp.v_inv.isChecked() and dp.stack.currentIndex() == 1    # 다른 보기였어도 거르기를 걸면 '전체' 보기로
    kpi.run(("dashGo", "defM"))
    assert win.current == "defect" and win.stack.currentWidget() is dp
    assert dp.d_from.iso() == "2026-12-01" and dp.d_to.iso() == "2026-12-31" and dp.v_all.isChecked() and dp.stack.currentIndex() == 0
    kpi.run(("dashGo", "sevA"))
    assert dp.sev.currentData() == "A"
    kpi.run(("dashGo", "inv"))
    assert dp.status.currentData() == "inv" and dp.sev.currentData() == "" and dp.d_from.iso() == ""
    kpi.run(("dashGo", "replyLate"))
    assert win.current == "ncr" and win.stack.currentWidget().status.currentData() == "replyLate"
    win.go("home")
    assert win.current == "fu"
    # 저장으로 숫자가 바뀌면 옮길 때 다시 셈
    n0 = want["defect"]
    win.badges["defect"].setText("999")
    win.go("issue")
    assert win.badges["defect"].text() == str(n0)


def test_edit_ncr_mode_like_v6(env):
    """v6 editNcr(id, null, 'issue' | 'verify') — 세 번째 인자는 NCR 창의 화면 (발행 · 통보 / 검증 · 종결). 없으면 창이 고름."""
    p = _page(env)
    default = p.run(("editNcr", "hn1")).f.mode
    assert p.run(("editNcr", "hn1", None, "issue")).f.mode == "issue"
    assert p.run(("editNcr", "hn1", None, "verify")).f.mode == "verify"
    assert p.run(("editNcr", "hn1", None)).f.mode == default
    want = [act(r["who"]["go"]) for r in SETS["기본"]["out"]["todo"]["rows"] if r["who"] and r["who"]["go"].startswith("editNcr")]
    assert ("editNcr", "n14", None, "issue") in want          # 골든의 '미통보' 줄은 발행 · 통보 화면으로 엶
    from qis.ui.pages import ncr_actions as NA                # 빠른 처리 뒤 창을 열 때도 화면을 넘김 ('지금 평가하기' → 회신 화면)
    seen = []
    monkeypatch_open = NA.Actions.__init__

    def spy(self, *a, **k):
        monkeypatch_open(self, *a, **k)
        seen.append(self.open_form)
    NA.Actions.__init__ = spy
    try:
        p.run(("ncrNudge", "없음"))
    finally:
        NA.Actions.__init__ = monkeypatch_open
    assert seen[0]("hn1", "reply").f.mode == "reply" and seen[0]("hn1", "verify").f.mode == "verify"


@pytest.mark.parametrize("env", ["적음"], indirect=True)
def test_badges_refresh_after_any_save(env, monkeypatch):
    """메뉴 옆 숫자는 화면을 옮길 때만이 아니라 저장할 때마다 다시 셈 (save_changes → Db.saved → 주 창)."""
    win = MainWindow(env["store"], env["writer"])
    for lab in win.badges.values():
        lab.setText("999")
        lab.show()
    prog = win.page("prog")
    monkeypatch.setattr(UNA, "ask_box", lambda parent, title, body, ok, alt="": True)
    assert prog.run(("ncrQuickNotify", "n1"))
    assert win.current == "fu"                                # 옮기지 않았는데도
    for k, n in D.nav_counts(win.db).items():
        if k in win.badges:
            assert win.badges[k].text() == str(n) and win.badges[k].isVisibleTo(win) == bool(n)
    for lab in win.badges.values():
        lab.setText("999")
    from qis.ui.pages.defect_form import save_changes         # 저장이 거부되면 (아무것도 저장 안 됨) 다시 세지 않음
    ok, *_ = save_changes(win.db, type("W", (), {"sync": lambda self, p: {"results": [{"ok": False, "message": "x"}]}})(),
                          [("defects", "zz", {"id": "zz"})])
    assert not ok and all(lab.text() == "999" for lab in win.badges.values())
