"""대시보드 화면 시험 (offscreen) — 윗줄 · 할 일 표가 qis/domain/dash.py 의 결과를 그대로 그리는지, 누르면 맞는 창 · 화면으로 가는지.

윗줄 칸 · 묶음 단추 · 기준월 바꾸기 · 할 일 줄 (구분 · 대상 · 내용 · 단추) · 전체 보기 / 줄여 보기 · '모두 펼치기' · 누르면 하는 일
(dashGo → 거르기를 건 불량 · NCR 목록, 아직 없는 화면 안내, 불량 · NCR · 이슈 · 신속대응 창, NCR 빠른 처리, PPM 초과 → NCR 발행) ·
메뉴 옆 숫자 · 보기 전용. 숫자 · 글이 v6.1 과 같은지는 tests/test_dash_golden.py 가 본다.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLabel, QMessageBox, QPushButton

from qis.db import Store
from qis.domain import Db
from qis.domain import dash as D
from qis.paths import db_path
from qis.ui.main_window import MainWindow
from qis.ui.pages import dashboard as UD
from qis.ui.pages import ncr_actions as UNA
from qis.ui.pages import ncr_form as UNF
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


def _page(env, ro=False):
    return UD.DashboardPage(env["db"], None if ro else env["writer"], "시험" if ro else "",
                            nav=lambda k, f=None: env["navs"].append((k, f)))


def _tiles(p):
    return [(t.l.text(), t.s.text()) for t in p.tiles]


def _rows(p):
    """표의 (구분 글, 대상 글, 내용 글, 단추 글들)."""
    out = []
    for i in range(p.table.rowCount()):
        who = p.table.cellWidget(i, 1)
        txt = p.table.cellWidget(i, 2)
        bw = p.table.cellWidget(i, 3)
        out.append((p.table.item(i, 0).data(UD.HTML_ROLE), who.text() if who else "", txt.toolTip(),
                    [b.text() for b in bw.findChildren(QPushButton)] if bw else []))
    return out


@pytest.mark.parametrize("env", ["손", "기본"], indirect=True)
def test_page_draws_domain(env):
    db = env["db"]
    p = _page(env)
    want = D.top(db, "2026-12", False)
    assert [(k["l"], k["s"]) for g in want for k in g["kpis"]] == _tiles(p)
    assert [g["h"] for g in want][-1] == "2026-12 발생 이번 달"
    td = D.todo(db, False)
    short = td.shown(False)
    rows = _rows(p)
    assert len(rows) == len(short) and p.table.isVisibleTo(p)
    for (kind, who, text, btns), r in zip(rows, short):
        assert (r.kind["t"] in kind) if r.kind else kind == ""
        assert (r.who["t"] in who) if r.who else who == ""
        assert text == r.text and btns == [b["t"] for b in r.btns]
    assert p.toggle.text() == td.toggle(False) and p.toggle.isVisibleTo(p) == bool(td.toggle(False))
    assert p.late_btn.isVisibleTo(p) == bool(td.late_n)
    if td.more(False):
        assert "모두 펼치기" in p.more.text() and p.more.isVisibleTo(p)
        p.more.linkActivated.emit("all")        # 모두 펼치기
        assert p.show_all and p.table.rowCount() == len(td.shown(True)) == len(td.rows)
        assert p.toggle.text() == td.toggle(True) == "줄여 보기"
        p.toggle.click()
        assert not p.show_all and p.table.rowCount() == len(short)


def test_golden_hand_rows_shown(env):
    """손으로 만든 묶음: v6.1 과 같은 줄 (구분 · 대상 · 단추) 이 화면에."""
    p = _page(env)
    p._toggle(True)
    got = _rows(p)
    want = SETS["손"]["out"]["todo"]["rows"]
    assert len(got) == len(want)
    for g, w in zip(got, want):
        assert (w["kind"]["t"] in g[0]) if w["kind"] else g[0] == ""
        assert (w["who"]["t"] in g[1]) if w["who"] else g[1] == ""
        assert g[3] == [b["t"] for b in w["btns"]]


def test_month_change_redraws_month_group(env):
    p = _page(env)
    p.month.setDate(QDate(2026, 11, 1))
    assert p.m() == "2026-11"
    assert _tiles(p) == [(k["l"], k["s"]) for g in D.top(env["db"], "2026-11", False) for k in g["kpis"]]
    assert p.grid.itemAt(p.grid.count() - 1).widget().findChildren(QLabel)[0].text().startswith("<b>2026-11 발생</b>")


def test_dash_go_and_not_yet(env, monkeypatch):
    p = _page(env)
    navs, boxes = env["navs"], env["boxes"]
    p.run(("dashGo", "defM"))
    p.run(("dashGo", "sevA"))
    p.run(("dashGo", "ncrOpen"))
    p.run(("dashGo", "replyLate"))
    p.run(("dashGo", "inv"))
    p.run(("go", "defect"))
    p.run(("dashGo", "late"))
    p.run(("go", "prog"))
    p.run(("go", "case"))
    assert navs == [("defect", {"from": "2026-12-01", "to": "2026-12-31"}), ("defect", {"from": "2026-12-01", "to": "2026-12-31", "sev": "A"}),
                    ("ncr", {"status": "open"}), ("ncr", {"status": "replyLate"}), ("defect", {"status": "inv"}), ("defect", None),
                    ("prog", {"late": True}), ("prog", None), ("case", None)]       # 진행 현황 (5단계-다) — 지연 건만 · 그대로, RCA 목록 (6단계-가1)
    boxes.clear()
    p.run(("dashGo", "copq"))                                  # COPQ (6단계-라) — 기준월의 연도로
    assert navs.pop() == ("copq", {"year": "2026"}) and not boxes
    assert len(navs) == 9
    # 정기검사 (6단계-나): 윗줄 → 정기검사 화면 (거르기), '검사 등록' → 등록 창 (품번을 채워), '차종 주기 설정' → 주기 창
    from qis.ui.pages import insp as UIN
    boxes.clear()
    p.run(("go", "insp", "due"))
    assert navs.pop() == ("insp", {"ipf": "due"}) and not boxes
    seen = []
    monkeypatch.setattr(UIN.InspFormDialog, "exec", lambda self: seen.append((self.f.values["partNo"], self.info.text())) or 0)
    monkeypatch.setattr(UIN.ModelCyclesDialog, "exec", lambda self: seen.append(self.windowTitle()) or 0)
    assert p.run(("editInsp", None, {"partNo": "X"})) is False
    assert p.run(("inspModelCycles",)) is False
    assert seen == [("X", "품번을 고르세요"), "정기검사 차종별 기본 주기"] and not boxes
    boxes.clear()
    assert p.run(("czFromDefect", "x")) is False and not boxes          # RCA 요청 (6단계-가4) — 없는 불량이면 아무것도 안 함
    from qis.ui.pages.rca_case import CaseDialog  # RCA 건 창 (6단계-가2a)
    cid = env["db"].c["cases"][0]["id"]
    assert isinstance(p.run(("openCase", "rca", cid)), CaseDialog) and isinstance(p.run(("czOpenCase", cid, "actions")), CaseDialog)
    assert p.run(("czOpenCase", cid, "actions")).tab == "actions"
    boxes.clear()
    assert p.run(("czOpenCase", "x")) is None and boxes[0][1:] == ("RCA", "이 RCA를 찾을 수 없습니다")
    p.late_btn.click()          # 지연 N → 진행 현황 (지연 건만)
    p.prog_btn.click()
    assert navs[9:] == [("prog", {"late": True}), ("prog", None)]


def test_tiles_and_group_buttons_click(env):
    p = _page(env)
    navs = env["navs"]
    ks = [k for g in p.groups for k in g["kpis"]]
    i = [k["l"] for k in ks].index("미종결 NCR")
    QTest.mouseClick(p.tiles[i], Qt.LeftButton)
    assert navs[-1] == ("ncr", {"status": "open"}) and ks[i]["go"] == ("dashGo", "ncrOpen")
    btn = [b for b in p.findChildren(QPushButton) if b.text() == "NCR / 8D"][0]
    btn.click()
    assert navs[-1][0] == "ncr"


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
    p._todo()
    for i in range(p.table.rowCount()):
        who = p.table.cellWidget(i, 1)
        if who and "<a " in who.text():
            who.linkActivated.emit("0")
        bw = p.table.cellWidget(i, 3)
        for b in (bw.findChildren(QPushButton) if bw else []):
            b.click()
    want = []
    for r in p.rows:
        if r.who and r.who["go"]:
            want.append(r.who["go"])
        want += [b["go"] for b in r.btns]
    assert called == want and ("ppmScarIssue", "s1") in called and ("editNcr", "hn1") in called


@pytest.mark.parametrize("env", ["적음"], indirect=True)
def test_quick_notify_saves_and_redraws(env, monkeypatch):
    db, data = env["db"], env["data"]
    p = _page(env)
    acts = [act(b["go"]) for r in SETS["적음"]["out"]["todo"]["rows"] for b in r["btns"]]
    assert ("ncrQuickNotify", "n1") in acts
    p._toggle(True)
    assert any(r.who and r.who["t"] == "NCR-001" and [b["t"] for b in r.btns] == ["오늘 통보 완료"] for r in p.rows)
    asked = []
    monkeypatch.setattr(UNA, "ask_box", lambda parent, title, body, ok, alt="": asked.append(title) or True)
    p.run(("ncrQuickNotify", "n1"))
    assert asked and _rec(data, "ncrs", "n1").get("notifyDate") == TODAY and db.by_id("ncrs", "n1")["notifyDate"] == TODAY
    # 저장 뒤 표를 다시 그림 (그 단추가 사라짐)
    assert ("ncrQuickNotify", "n1") not in [b["go"] for r in D.todo(db, False).rows for b in r.btns]
    assert all(("ncrQuickNotify", "n1") != b["go"] for r in p.rows for b in r.btns)


def test_readonly(env):
    p = _page(env, ro=True)
    assert not p.add_btn.isVisibleTo(p)
    for i in range(p.table.rowCount()):
        bw = p.table.cellWidget(i, 3)
        for b in (bw.findChildren(QPushButton) if bw else []):
            assert not b.isEnabled()
    td = D.todo(env["db"], True)
    assert p.table.rowCount() == len(td.shown(False))


def test_empty_db(tmp_path, boxes):
    data = _load(tmp_path, "빈 DB")
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    p = UD.DashboardPage(db, None, "시험")
    assert not p.table.isVisibleTo(p) and not p.toggle.isVisibleTo(p) and not p.late_btn.isVisibleTo(p)
    assert p.td.more(False) == p.more.text() or not p.more.isVisibleTo(p)
    store.close()


@pytest.mark.parametrize("env", ["적음"], indirect=True)
def test_main_window_badges_and_filters(env):
    win = MainWindow(env["store"], env["writer"])
    db = win.db
    want = D.nav_counts(db)
    assert any(want.values())
    for k, n in want.items():
        assert win.badges[k].isVisibleTo(win) == bool(n) and (not n or win.badges[k].text() == str(n))
    dash = win.stack.widget(win.index["dash"])
    dp = win.stack.widget(win.index["defect"])
    dp.v_inv.click()
    assert dp.v_inv.isChecked() and dp.stack.currentIndex() == 1    # 다른 보기였어도 거르기를 걸면 '전체' 보기로
    dash.run(("dashGo", "defM"))
    assert win.current == "defect" and win.stack.currentWidget() is dp
    assert dp.d_from.iso() == "2026-12-01" and dp.d_to.iso() == "2026-12-31" and dp.v_all.isChecked() and dp.stack.currentIndex() == 0
    dash.run(("dashGo", "sevA"))
    assert dp.sev.currentData() == "A"
    dash.run(("dashGo", "inv"))
    assert dp.status.currentData() == "inv" and dp.sev.currentData() == "" and dp.d_from.iso() == ""
    dash.run(("dashGo", "replyLate"))
    assert win.current == "ncr" and win.stack.currentWidget().status.currentData() == "replyLate"
    win.go("home")
    assert win.current == "dash"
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
    dash = win.stack.widget(win.index["dash"])
    monkeypatch.setattr(UNA, "ask_box", lambda parent, title, body, ok, alt="": True)
    assert dash.run(("ncrQuickNotify", "n1"))
    assert win.current == "dash"                              # 옮기지 않았는데도
    for k, n in D.nav_counts(win.db).items():
        assert win.badges[k].text() == str(n) and win.badges[k].isVisibleTo(win) == bool(n)
    for lab in win.badges.values():
        lab.setText("999")
    from qis.ui.pages.defect_form import save_changes         # 저장이 거부되면 (아무것도 저장 안 됨) 다시 세지 않음
    ok, *_ = save_changes(win.db, type("W", (), {"sync": lambda self, p: {"results": [{"ok": False, "message": "x"}]}})(),
                          [("defects", "zz", {"id": "zz"})])
    assert not ok and all(lab.text() == "999" for lab in win.badges.values())
