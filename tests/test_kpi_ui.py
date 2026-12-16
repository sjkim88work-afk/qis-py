"""KPI 화면 시험 (offscreen, 실제 qis.db) — 6단계-바1.

- 연도 · 안내 (숨긴 KPI) · 종합 점수 · KPI 칸 · 추이 그림 · 실적 표가 v6 골든과 같은 글 · 그림.
- 칸 · 표의 KPI 이름을 누르면 그 KPI 를 고름, 연도를 바꾸면 다시 셈, 목록에 없는 연도.
- 엑셀 (v6 과 같은 바이트) · 보기 · 엑셀은 qis.db 를 바꾸지 않음. 'KPI 추가' · '설정표 예시' 는 켜져 있고 (추가 · 수정 · 삭제 · 예시는 tests/test_kpi2_ui.py), 보기 전용이면 숨김.
- 메뉴 'KPI' 가 이 화면을 엶.
"""
from __future__ import annotations

import base64
import hashlib
import sqlite3

import pytest
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.domain import kpi as K
from qis.paths import db_path
from qis.ui import acts
from qis.ui.main_window import MainWindow
from qis.ui.pages import kpi as UK
from qis.ui.pages import rcv as UR
from qis.ui.rich import HTML_ROLE
from qis.write import Writer
from test_kpi_golden import GOLD, SETS, _ws, records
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
    r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in records(name)])
    assert all(x.get("ok") for x in r["results"])
    w0.close()
    return data


@pytest.fixture
def env(tmp_path, qapp, monkeypatch, request):
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    data = _load(tmp_path, getattr(request, "param", "설정"))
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


def plain(h) -> str:
    d = QTextDocument()
    d.setHtml(str(h or ""))
    return _ws(d.toPlainText().replace("■\xa0", "").replace("■", ""))


def _gview(name, y, sel):
    return next(v for v in SETS[name]["out"]["views"] if v["y"] == y and v["sel"] == sel)


def _cell(t, r, c) -> str:
    it = t.item(r, c)
    return plain(it.data(HTML_ROLE)) if it is not None else ""


def check_page(p: UK.KpiPage, g: dict) -> None:
    assert [p.year_box.itemText(i) for i in range(p.year_box.count())] == [y for y, _ in g["years"]]
    assert p.year_box.currentText() == next(y for y, on in g["years"] if on)
    assert plain(p.help.text()) == _ws(g["help"].replace("비교합니다.숨긴", "비교합니다. 숨긴"))
    assert plain(p.tiles_title.text()) == g["h3"]
    assert [[plain(t.l.text()), plain(t.v.text()), plain(t.s.text()), t.toolTip()] for t in p.tiles] == \
        [[k["l"], k["v"], k["s"], k["title"]] for k in g["tiles"]]
    if g["chart"] is None:
        assert not p.chart_box.isVisibleTo(p)
    else:
        assert plain(p.chart_title.text()) + " 수정" == g["chart"]["h3"] and _ws(p.chart_note.text()) == g["chart"]["note"]
        assert [K.kpi_chart_svg(p.chart.row, 620), K.kpi_chart_svg(p.chart.row, 1000), 230] == g["chart"]["svg"][0]
    t = p.table
    assert t.rowCount() == len(g["trs"])
    for r, tr in enumerate(g["trs"]):
        tds = tr["tds"]
        o = 1 if tds[0][1] == "kgrp" else 0
        if o:
            assert _cell(t, r, 0) == tds[0][0] and t.rowSpan(r, 0) == int(tds[0][2])
        assert _cell(t, r, 1) == tds[o][0] and t.item(r, 1).toolTip() == tds[o][5][1] and t.item(r, 1).data(UK.ID_ROLE) == tds[o][5][0]
        assert [_cell(t, r, c) for c in range(2, 6)] == [x[0] for x in tds[o + 1:o + 5]]
        cells = tds[o + 5:-4]
        c = 6
        for x in cells:
            want = x[0] if not x[6] else _ws(x[0][:-len(x[6][0])] + " " + x[6][0])     # 값 아래 줄에 누계
            assert _cell(t, r, c) == want, (r, c)
            c += int(x[3] or 1)
        assert [_cell(t, r, c) for c in (18, 19, 20)] == [x[0] for x in tds[-4:-1]]


@pytest.mark.parametrize("y,sel", [("2026", None), ("2026", "ncrDays"), ("2026", "c_b"), ("2026", "supClaim"), ("2026", "claim"), ("2024", "c_b"), ("2030", "c_a")])
def test_view_matches_golden(env, y, sel):
    p = UK.KpiPage(env["db"], env["writer"], "")
    p.year, p.sel = y, sel
    p.refresh()
    check_page(p, _gview("설정", y, sel))


def test_click_tile_and_table_and_year(env):
    h0 = _hash(env["data"])
    p = UK.KpiPage(env["db"], env["writer"], "")
    assert p.view["sel"] == "ppm" and p.tiles[0].key is None            # 첫 칸은 종합 점수 (누르면 아무 일 없음)
    p.tiles[0].on_click()
    assert p.view["sel"] == "ppm"
    k = next(t for t in p.tiles if t.key == "c_c")
    k.on_click()
    check_page(p, _gview("설정", "2026", "c_c"))
    r = next(r for r in range(p.table.rowCount()) if p.table.item(r, 1).data(UK.ID_ROLE) == "ncrDays")
    p._cell_clicked(r, 2)
    assert p.sel == "c_c"
    p._cell_clicked(r, 1)
    check_page(p, _gview("설정", "2026", "ncrDays"))
    p.year_box.setCurrentIndex(p.year_box.findText("2025"))
    p.sel = None
    p.refresh()
    check_page(p, _gview("설정", "2025", None))
    p.grab()                                                            # 그림까지 그려 봄
    assert _hash(env["data"]) == h0


def test_export_same_bytes_and_buttons(env):
    h0 = _hash(env["data"])
    p = UK.KpiPage(env["db"], env["writer"], "")
    assert p.btn_add.isEnabled() and p.btn_add.isVisibleTo(p) and not p.btn_preset.isVisibleTo(p)   # 가중치가 있으면 예시 단추 없음
    for y in ("2026", "2025"):
        p.year = y
        p.refresh()
        assert p.export()
        g = next(e for e in SETS["설정"]["out"]["exp"] if e["y"] == y)
        name, b64 = g["files"][0]
        assert env["saves"][-1] == name and base64.b64encode((env["tmp"] / name).read_bytes()).decode() == b64
        assert p.status_msg.text() == f"{name} 저장됨"
    assert _hash(env["data"]) == h0


def test_readonly_hides_edit_buttons(env):
    p = UK.KpiPage(env["db"], None, "보기 전용 (시험)")
    assert not p.btn_add.isVisibleTo(p) and not p.btn_preset.isVisibleTo(p) and p.btn_exp.isEnabled()
    assert "숨긴 자동 KPI" not in p.help.text()


@pytest.mark.parametrize("env", ["기본"], indirect=True)
def test_no_config_shows_preset_button(env):
    p = UK.KpiPage(env["db"], env["writer"], "")
    assert p.btn_preset.isVisibleTo(p) and p.btn_preset.isEnabled()          # 누르면 묻고 넣음 — tests/test_kpi2_ui.py
    check_page(p, _gview("기본", "2026", None))


@pytest.mark.parametrize("env", ["빈"], indirect=True)
def test_empty(env):
    p = UK.KpiPage(env["db"], env["writer"], "")
    check_page(p, _gview("빈", "2026", None))


@pytest.mark.parametrize("env", ["기본"], indirect=True)
def test_menu_opens_kpi(env):
    assert "kpi" not in acts.NOT_YET
    win = MainWindow(env["store"], env["writer"])
    win.go("kpi")
    assert isinstance(win.stack.currentWidget(), UK.KpiPage)
