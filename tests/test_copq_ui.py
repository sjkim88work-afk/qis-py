"""COPQ 화면 시험 (offscreen, 실제 qis.db) — 6단계-라.

- 연도 · 집계 기준 · 도움말 · 윗줄 일곱 칸 · 비용 미입력 · 구상 미청구 · 미회수 표 · 월별 상세가 v6 골든과 같은 글.
- 연도 · 기준을 바꾸면 다시 셈, 대시보드 'COPQ' (기준월의 연도) · 메뉴 이동, 목록에 없는 연도.
- '비용 없음' → 그 불량만 qis.db 에 noCost (v6 과 같은 기록), 목록에서 빠짐. 보기 전용이면 단추를 끄고 쓰지 않음.
- '입력' · '청구 입력' · '관리' · 불량 글 → 비용 · 구상 창, '귀책 미정 비용' 의 '목록' → 불량 목록 (귀책 조사 중, 다른 거르기 그대로).
- 엑셀 두 가지 (v6 과 같은 바이트) · 보기만 하면 qis.db 그대로.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton

from qis.db import Store
from qis.domain import Db
from qis.domain import copq as CQ
from qis.paths import db_path
from qis.ui.main_window import MainWindow
from qis.ui.pages import copq as UC
from qis.ui.pages import rcv as UR
from qis.write import Writer
from test_copq_golden import GOLD, SETS, _ws
from test_write_golden import base_db

TODAY = GOLD["today"]


def _load(tmp_path, name):
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))
    for t in ("records", "record_versions", "defects", "ncrs", "ncr_defects", "parts", "receipts", "suppliers", "files"):
        c.execute(f"DELETE FROM {t}")
    c.commit()
    c.close()
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in SETS[name]["records"]])
    assert all(x.get("ok") for x in r["results"])
    w0.close()
    return data


@pytest.fixture
def env(tmp_path, qapp, monkeypatch, request):
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    data = _load(tmp_path, getattr(request, "param", "비용"))
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    saves = []
    UR.UI_FILE["save"] = lambda name: saves.append(name) or str(tmp_path / name)
    yield {"data": data, "db": db, "writer": w, "store": store, "boxes": boxes, "saves": saves, "tmp": tmp_path}
    UR.UI_FILE.clear()
    w.close()
    store.close()


def _hash(data) -> str:
    c = sqlite3.connect(str(data / "qis.db"))
    rows = c.execute("SELECT coll, id, rev, data FROM records ORDER BY coll, id").fetchall()
    n = c.execute("SELECT COUNT(*) FROM record_versions").fetchone()[0]
    c.close()
    return hashlib.sha1(repr((rows, n)).encode()).hexdigest()


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    row = c.execute("SELECT data FROM records WHERE coll=? AND id=?", (coll, rid)).fetchone()
    c.close()
    return json.loads(row[0]) if row else None


def _gold(name, y, basis):
    return next(v for v in SETS[name]["out"]["views"] if v["y"] == y and v["basis"] == basis)


def _cells(t, n):
    from qis.ui.rich import HTML_ROLE
    from PySide6.QtGui import QTextDocument
    out = []
    for r in range(t.rowCount()):
        row = []
        for c in range(n):
            d = QTextDocument()
            d.setHtml(t.item(r, c).data(HTML_ROLE) or "")
            row.append(_ws(d.toPlainText().replace("■\xa0", "").replace("■", "")))
        out.append(row)
    return out


def _btns(t, r, c):
    return [b for b in t.cellWidget(r, c).findChildren(QPushButton)]


def _check(p, g):
    """화면 글이 골든 한 화면과 같은지."""
    assert [p.year_box.itemText(i) for i in range(p.year_box.count())] == [x for x, _ in g["years"]]
    assert p.basis_box.currentData() == (g["basis"] or "cost") and _ws(p.help.text()) == g["help"]
    from PySide6.QtGui import QTextDocument

    def plain(h):
        d = QTextDocument()
        d.setHtml(h)
        return _ws(d.toPlainText())
    assert [[plain(k.l.text()), plain(k.v.text()), plain(k.s.text())] for k in p.kpis] == [[k["l"], k["v"], k["s"]] for k in g["kpis"]]
    assert p.lists.isVisibleTo(p) == bool(g["nc"])
    if g["nc"]:
        for t, gg, n in ((p.nc, g["nc"], 4), (p.ncl, g["ncl"], 3)):
            rows = gg["rows"] or []
            assert t.rowCount() == len(rows) and t.isVisibleTo(p) == bool(rows)
            assert _cells(t, n) == [r["cells"][:n] for r in rows]
            assert [" ".join(b.text() for b in _btns(t, r, n)) for r in range(t.rowCount())] == [r["cells"][n] for r in rows]
    rows = g["oc"]["rows"] or []
    assert p.oc.rowCount() == len(rows) and p.oc_none.isVisibleTo(p) == (not rows)
    nosp = lambda cs: cs[:8] + [cs[8].replace(" ", "")]      # noqa: E731 (상태 칸: v6 은 상태 · 이의 사유를 <br> 로 — 글로는 붙어 보임)
    assert [nosp(r) for r in _cells(p.oc, 9)] == [nosp(r["cells"][:9]) for r in rows]
    assert _cells(p.detail, 12) == [r["cells"] for r in g["detail"]["rows"]]


def test_view_matches_golden(env):
    h0 = _hash(env["data"])
    p = UC.CopqPage(env["db"], env["writer"], "")
    _check(p, _gold("비용", "2026", "cost"))
    p.basis_box.setCurrentIndex(p.basis_box.findData("defect"))
    _check(p, _gold("비용", "2026", "defect"))
    p.year_box.setCurrentIndex(p.year_box.findData("2025"))
    _check(p, _gold("비용", "2025", "defect"))
    assert [c.card["kind"] for c in p.charts] == ["bar", "pareto", "pareto"] and p.charts[0].card["fmt"] is CQ.won
    for c in p.charts:
        c.resize(640, c.h)
        assert c.svg().startswith("<svg") or c.empty()
    assert _hash(env["data"]) == h0 and not env["boxes"]


def test_dash_year_and_menu(env, monkeypatch):
    """대시보드 'COPQ' 숫자 → COPQ 화면 (기준월의 연도), 메뉴 → 그 연도 그대로 · 다시 셈. 보기만 하면 qis.db 그대로."""
    h0 = _hash(env["data"])
    win = MainWindow(env["store"], env["writer"])
    dash = win.stack.widget(win.index["dash"])
    monkeypatch.setattr(dash, "m", lambda: "2025-07")
    dash.run(("dashGo", "copq"))
    cp = win.stack.currentWidget()
    assert win.current == "copq" and isinstance(cp, UC.CopqPage) and cp.year == "2025" and cp.year_box.currentText() == "2025"
    assert not env["boxes"]
    win.go("dash")
    win.go("copq")
    assert cp.year == "2025" and win.stack.currentWidget() is cp
    assert _hash(env["data"]) == h0


def test_unknown_year_shown(env):
    p = UC.CopqPage(env["db"], env["writer"], "")
    p.apply_filter({"year": "2030"})
    assert p.year == "2030" and p.year_box.currentText() == "2030" and "2030" not in CQ.years(env["db"])
    g = _gold("비용", "2030", "cost")
    assert [k.v.text() for k in p.kpis][0].endswith(">0</b>") and g["kpis"][0]["v"] == "0"
    p.apply_filter({})
    assert p.year == "2030"


def test_mark_no_cost_saves_one_defect(env):
    p = UC.CopqPage(env["db"], env["writer"], "")
    did = p.nc.item(0, 0).data(UC.ID_ROLE)
    n0 = p.nc.rowCount()
    before = _rec(env["data"], "defects", did)
    assert not before.get("noCost")
    b = [x for x in _btns(p.nc, 0, 4) if x.text() == "비용 없음"][0]
    assert b.isEnabled()
    b.click()
    after = _rec(env["data"], "defects", did)
    assert after["noCost"] is True and after["updatedAt"] and {k: v for k, v in after.items() if k not in ("noCost", "updatedAt", "createdAt")} == \
        {k: v for k, v in env["db"].by_id("defects", did).items() if k not in ("noCost", "updatedAt", "createdAt")}
    assert p.status_msg.text().startswith(CQ.NO_COST_MSG) and not env["boxes"]
    assert did not in [p.nc.item(r, 0).data(UC.ID_ROLE) for r in range(p.nc.rowCount())] and p.nc.rowCount() in (n0 - 1, min(n0, CQ.LIST_MAX))
    # 골든: 같은 불량을 v6 에서 '비용 없음' 했을 때 바뀌는 칸 (noCost · updatedAt) 과 같은지 — 내용은 test_copq_golden 이 봄
    db2 = Db.from_store(env["store"], today=TODAY, lock=True)
    assert db2.by_id("defects", did)["noCost"] is True


def test_mark_no_cost_save_rejected(env, monkeypatch):
    """저장이 거부되면 안내하고 다시 그림 — 그 불량은 목록에 그대로 (qis.db 에도 noCost 없음)."""
    w = env["writer"]
    real = w.sync

    def sync(changes):
        res = real([c for c in changes if c["coll"] != "defects"])
        it = iter(res["results"])
        return {**res, "results": [{"coll": c["coll"], "id": c["id"], "ok": False, "message": "거부 (시험)"} if c["coll"] == "defects" else next(it)
                                   for c in changes]}
    monkeypatch.setattr(w, "sync", sync)
    p = UC.CopqPage(env["db"], env["writer"], "")
    did = p.nc.item(0, 0).data(UC.ID_ROLE)
    calls = []
    real_refresh = p.refresh
    monkeypatch.setattr(p, "refresh", lambda: calls.append(1) or real_refresh())
    assert p.mark_no_cost(did) is False
    assert env["boxes"][-1][:2] == ("critical", "저장하지 못했습니다") and "거부 (시험)" in env["boxes"][-1][2] and calls == [1]
    assert not _rec(env["data"], "defects", did).get("noCost") and not env["db"].by_id("defects", did).get("noCost")
    assert did in [p.nc.item(r, 0).data(UC.ID_ROLE) for r in range(p.nc.rowCount())]


def test_mark_no_cost_readonly(env):
    h0 = _hash(env["data"])
    p = UC.CopqPage(env["db"], None, "보기 전용 (시험)")
    assert all(not b.isEnabled() for r in range(p.nc.rowCount()) for b in _btns(p.nc, r, 4) if b.text() == "비용 없음")
    assert p.mark_no_cost(p.nc.item(0, 0).data(UC.ID_ROLE)) is False
    assert env["boxes"] and env["boxes"][-1][1] == "보기 전용"
    assert _hash(env["data"]) == h0
    assert p.btn_copq.isEnabled() and p.btn_claim.isEnabled()          # 내보내기는 보기 전용에서도


def test_open_cost_and_inv_link(env):
    navs = []
    p = UC.CopqPage(env["db"], env["writer"], "", nav=lambda k, f=None: navs.append((k, f)))
    from qis.ui.pages.cost import CostDialog
    did = p.nc.item(0, 0).data(UC.ID_ROLE)
    seen = []
    orig = UC.CopqPage.open_cost

    def spy(self, i):
        dlg = orig(self, i)
        seen.append((i, isinstance(dlg, CostDialog)))
        return dlg
    p.open_cost = spy.__get__(p)
    [x for x in _btns(p.nc, 0, 4) if x.text() == "입력"][0].click()
    p.nc.cellClicked.emit(0, 0)
    p.nc.cellClicked.emit(0, 1)                                       # 협력사 칸은 아무것도 안 함
    _btns(p.ncl, 0, 3)[0].click()
    ncl_id = p.ncl.item(0, 0).data(UC.ID_ROLE)
    oc_id = p.oc.item(0, 0).data(UC.ID_ROLE)
    p.oc.cellWidget(0, 9).click()
    p.oc.cellClicked.emit(0, 1)
    assert seen == [(did, True), (did, True), (ncl_id, True), (oc_id, True), (oc_id, True)]
    assert p.open_cost("없는불량") is None
    p.kpis[6].s.linkActivated.emit("#")
    p.kpis[0].on_click()
    assert navs == [("defect", {"keep": True, "status": "inv", "from": ""})]


def test_inv_link_keeps_other_filters(env):
    from qis.ui.pages.defects import DefectsPage
    d = DefectsPage(env["db"], env["writer"], "")
    d.sup.setCurrentIndex(1)
    sup = d.sup.currentData()
    d.d_from.set_iso("2026-01-01")
    d.d_to.set_iso("2026-12-31")
    d.q.setText("QP")
    d.apply_filter({"keep": True, "status": "inv", "from": ""})
    assert d.status.currentData() == "inv" and d.d_from.iso() == "" and d.d_to.iso() == "2026-12-31"
    assert d.q.text() == "QP" and d.sup.currentData() == sup


def test_exports_same_bytes(env):
    p = UC.CopqPage(env["db"], None, "보기 전용 (시험)")
    h0 = _hash(env["data"])
    assert p.export_copq()
    t = next(e for e in SETS["비용"]["out"]["exp"] if e["e"] == ["copq", "2026"])["files"][0]
    assert env["saves"][-1] == t[0] and (env["tmp"] / t[0]).read_bytes() == base64.b64decode(t[1])
    assert p.export_claim()
    t = next(e for e in SETS["비용"]["out"]["exp"] if e["e"] == ["claim"])["files"][0]
    assert env["saves"][-1] == t[0] and (env["tmp"] / t[0]).read_bytes() == base64.b64decode(t[1])
    assert p.status_msg.text() == f"{t[0]} 저장됨"
    UR.UI_FILE["save"] = lambda name: None                            # 저장할 곳을 고르지 않음
    assert p.export_claim() is False
    assert _hash(env["data"]) == h0


@pytest.mark.parametrize("env", ["빈"], indirect=True)
def test_empty(env):
    p = UC.CopqPage(env["db"], env["writer"], "")
    _check(p, _gold("빈", "2026", "cost"))
    assert not p.lists.isVisibleTo(p) and p.oc_none.isVisibleTo(p) and p.oc_none.text() == CQ.OC_EMPTY
