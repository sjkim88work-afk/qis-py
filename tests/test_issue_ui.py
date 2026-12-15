"""이슈 목록 화면 시험 (offscreen) — 거르기 · 윗줄 칸 누르기 · 칸 글 · 늦은 줄 · 빈 목록 안내 · 주 창의 메뉴."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt

from qis.domain import Db
from qis.domain import issue as I
from qis.ui.pages import issues as UI
from qis.ui.rich import HTML_ROLE

G = json.loads((Path(__file__).parent / "golden" / "issuelist_v61.json").read_text(encoding="utf-8"))
S = G["sets"][0]


def _page():
    db = Db.from_records(S["records"], today=G["today"], now=G["now"])
    return db, UI.IssuePage(db)


def _ids(p) -> list[str]:
    return [p.proxy.index(r, 0).data(UI.ID_ROLE) for r in range(p.proxy.rowCount())]


def test_list_filters_and_cells(qapp):
    db, p = _page()
    assert p.status.currentData() == "open" and _ids(p) == [w for w in S["out"]["filt"] if w["f"] == {"status": "open"}][0]["ids"]
    for w in S["out"]["filt"]:
        f = w["f"]
        p.status.setCurrentIndex(p.status.findData(f.get("status", "")))
        p.src.setCurrentIndex(p.src.findData(f.get("src", "")))
        p.hot.setChecked(bool(f.get("hot")))
        p.q.setText(f.get("q", ""))
        p.refresh()
        assert _ids(p) == w["ids"], f
        assert p.empty.isVisibleTo(p) == (not w["ids"])
        assert p.count.text() == f"{len(w['ids'])}/{len(db.c['issues'])}건"
    p.q.setText("")
    p.set_filter(status="", hot=False)
    p.src.setCurrentIndex(0)
    rows = {r["id"]: r for r in S["out"]["rows"]}
    late = 0
    for r in range(p.proxy.rowCount()):
        iid = p.proxy.index(r, 0).data(UI.ID_ROLE)
        st = p.proxy.index(r, UI.C_ST).data(HTML_ROLE)
        assert rows[iid]["cells"][UI.C_ST] in st
        if p.proxy.index(r, 0).data(Qt.BackgroundRole) is not None:
            late += 1
            assert rows[iid]["late"]
    assert late == sum(r["late"] for r in S["out"]["rows"]) > 0


def test_kpi_tiles_click_like_v6(qapp):
    db, p = _page()
    ks = S["out"]["kpis"]
    assert [(k.l.text(), k.s.text()) for k in p.kpis] == [(k["l"], k["s"]) for k in ks]
    assert all(k["v"] in w.v.text() for k, w in zip(ks, p.kpis))
    p.kpis[1].on_click()
    assert p.status.currentData() == "wait" and not p.hot.isChecked()
    p.kpis[2].on_click()                                              # 긴급 · 특별특성: 켜고 열린 이슈로
    assert p.status.currentData() == "open" and p.hot.isChecked()
    assert _ids(p) == [i["id"] for i in I.filter_issues(db, I.IssueFilter(status="open", hot=True))]
    p.kpis[2].on_click()                                              # 다시 누르면 끔
    assert not p.hot.isChecked()
    p.kpis[3].on_click()
    assert p.status.currentData() == "closed"
    p.kpis[0].on_click()
    assert p.status.currentData() == "open"


def test_main_window_has_issue_page(qapp, tmp_path):
    from conftest import make_db
    from qis.db import Store
    from qis.paths import db_path
    from qis.ui.main_window import MainWindow
    make_db(tmp_path / "d", records=[{"rev": 1, "seq": n + 1, **r} for n, r in enumerate(S["records"])])
    w = MainWindow(Store(db_path(tmp_path / "d")), None, "시험")
    w.go("issue")
    assert isinstance(w.stack.currentWidget(), UI.IssuePage)
