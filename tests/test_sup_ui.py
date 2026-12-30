"""협력사 품질 화면 시험 (offscreen, 실제 qis.db) — 기간 · 도움말 · 현황 표 (칸 글 · 순서 · 제목 줄 정렬 · 접기) · 빈 표 ·
월별 입고수량 현황 (처음 접힘 · 연도 · 정렬 · 합계 줄) · 품질 이력 카드 · 연락처 카드 · 대시보드 '협력사 품질' 단추 · 메뉴 이동 ·
아무것도 쓰지 않음 (qis.db 그대로). 글 · 숫자가 v6.1 과 같은지는 tests/test_sup_golden.py 가 본다.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3

import pytest
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui.main_window import MainWindow
from qis.ui.pages import sup as US
from qis.ui.rich import HTML_ROLE
from qis.write import Writer
from test_sup_golden import GOLD, SETS, _rows, _ws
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
    recs = SETS[name]["records"]
    if recs:
        w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
        r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in recs])
        assert all(x.get("ok") for x in r["results"])
        w0.close()
    return data


@pytest.fixture
def env(tmp_path, qapp, monkeypatch, request):
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())     # 창을 띄우지 않음
    data = _load(tmp_path, getattr(request, "param", "협력사"))
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    yield {"data": data, "db": db, "writer": w, "store": store, "boxes": boxes}
    w.close()
    store.close()


def _hash(data) -> str:
    c = sqlite3.connect(str(data / "qis.db"))
    rows = c.execute("SELECT coll, id, rev, data FROM records ORDER BY coll, id").fetchall()
    n = c.execute("SELECT COUNT(*) FROM record_versions").fetchone()[0]
    c.close()
    return hashlib.sha1(repr((rows, n)).encode()).hexdigest()


def _txt(it) -> str:
    if it is None:
        return ""
    d = QTextDocument()
    d.setHtml(it.data(HTML_ROLE) or "")
    return _ws(d.toPlainText().replace("■\xa0", "").replace("■", ""))   # 배지 앞 ■ 는 이 프로그램의 표시


def _table(t) -> list[list[str]]:
    return [[_txt(t.item(r, c)) for c in range(t.columnCount())] for r in range(t.rowCount())]


def _gold(kind, **kw):
    return next(x for x in SETS["협력사"]["out"][kind] if all(x[k] == v for k, v in kw.items()))


def _page(env):
    return US.SupPage(env["db"], env["writer"], "")


def test_list_default_period_and_sort(env):
    p = _page(env)
    assert (p.d_from.iso(), p.d_to.iso()) == (TODAY[:4] + "-01-01", TODAY)       # 올해 1월 1일 ~ 오늘 (v6 state.supFrom · supTo)
    g = _gold("lists", **{"from": TODAY[:4] + "-01-01", "to": TODAY, "k": ""})
    assert p.help.text() == g["help"] and p.sq_head.text() == g["sum"]
    assert _table(p.table) == [r["cells"] for r in _rows(g["rows"])]
    assert [p.table.item(r, 0).data(US.ID_ROLE) for r in range(p.table.rowCount())] == g["ids"]
    assert p.table.horizontalHeaderItem(12).toolTip() == "기간 내 NCR의 최종 대책서 평가 평균 · 클릭해서 정렬"
    assert "■" in p.table.item(0, 3).data(HTML_ROLE) and "■" in p.table.item(0, 7).data(HTML_ROLE)     # A등급 · 등급 D 는 빨간 배지
    p.table.horizontalHeader().sectionClicked.emit(4)          # 불량수량: 처음은 큰 것부터 (v6 msClick)
    g = _gold("lists", **{"from": TODAY[:4] + "-01-01", "to": TODAY, "k": "qty", "d": -1})
    assert p.f.k == "qty" and p.f.d == -1 and p.table.horizontalHeaderItem(4).text() == "불량수량 ▼"
    assert [p.table.item(r, 0).data(US.ID_ROLE) for r in range(p.table.rowCount())] == g["ids"]
    p.table.horizontalHeader().sectionClicked.emit(4)          # 다시 누르면 반대
    g = _gold("lists", **{"from": TODAY[:4] + "-01-01", "to": TODAY, "k": "qty", "d": 1})
    assert p.f.d == 1 and [p.table.item(r, 0).data(US.ID_ROLE) for r in range(p.table.rowCount())] == g["ids"]
    p.table.horizontalHeader().sectionClicked.emit(0)          # 협력사: 처음은 가나다 순
    g = _gold("lists", **{"from": TODAY[:4] + "-01-01", "to": TODAY, "k": "name", "d": 1})
    assert p.f.d == 1 and [p.table.item(r, 0).data(US.ID_ROLE) for r in range(p.table.rowCount())] == g["ids"]
    assert p.table.horizontalHeaderItem(4).text() == "불량수량 ↕"
    p.table.horizontalHeader().sectionClicked.emit(7)          # 등급: 처음은 A 부터
    g = _gold("lists", **{"from": TODAY[:4] + "-01-01", "to": TODAY, "k": "grade", "d": 1})
    assert p.f.d == 1 and [p.table.item(r, 0).data(US.ID_ROLE) for r in range(p.table.rowCount())] == g["ids"]
    p.rl_tog.click()                                             # 세부 메뉴: 하나만 보임
    assert p.view() == "rl" and not p.table.isVisibleTo(p) and p.rl_body.isVisibleTo(p)
    p.sq_tog.click()
    assert p.view() == "sq" and p.table.isVisibleTo(p) and not p.rl_body.isVisibleTo(p)


def test_period_change_and_dashboard_filter(env):
    p = _page(env)
    p.d_from.set_iso("2026-12-01")
    p.d_to.set_iso("2026-12-31")
    g = _gold("lists", **{"from": "2026-12-01", "to": "2026-12-31", "k": ""})
    assert (p.f.frm, p.f.to) == ("2026-12-01", "2026-12-31")
    assert _table(p.table) == [r["cells"] for r in _rows(g["rows"])]
    p.apply_filter({"from": "2026-11-15", "to": "2026-12-10"})
    g = _gold("lists", **{"from": "2026-11-15", "to": "2026-12-10", "k": ""})
    assert (p.d_from.iso(), p.d_to.iso()) == ("2026-11-15", "2026-12-10")
    assert _table(p.table) == [r["cells"] for r in _rows(g["rows"])]
    p.apply_filter({"from": "2026-06-01", "to": "2026-05-01"})       # 거꾸로 된 기간도 v6 처럼 그대로 (불량 0)
    g = _gold("lists", **{"from": "2026-06-01", "to": "2026-05-01", "k": ""})
    assert _table(p.table) == [r["cells"] for r in _rows(g["rows"])]


@pytest.mark.parametrize("env", ["빈"], indirect=True)
def test_empty(env):
    p = _page(env)
    assert _table(p.table)[0][0] == "협력사를 먼저 등록하세요 (기준정보 탭)." and p.table.columnSpan(0, 0) == 19
    p.table.cellClicked.emit(0, 0)                               # 빈 줄을 눌러도 아무것도 열지 않음
    p.rcv_tog.click()
    assert _table(p.rcv)[0][0] == "협력사가 없습니다." and _table(p.rcv)[1][0] == "합계" and _table(p.rcv)[1][13] == "0"


def test_receipts_overview(env):
    p = _page(env)
    assert not p.rcv_body.isVisibleTo(p) and p.view() == "sq"     # 처음은 협력사별 품질 현황
    p.rcv_tog.click()
    assert p.rcv_body.isVisibleTo(p)
    g = _gold("rcv", y=TODAY[:4], k="")
    assert [[p.year_box.itemText(i), i == p.year_box.currentIndex()] for i in range(p.year_box.count())] == g["years"]
    assert _table(p.rcv) == [r["cells"] for r in _rows(g["rows"])]
    p.rcv.horizontalHeader().sectionClicked.emit(13)             # 합계: 큰 것부터
    g = _gold("rcv", y=TODAY[:4], k="tot", d=-1)
    assert _table(p.rcv) == [r["cells"] for r in _rows(g["rows"])] and p.rcv.horizontalHeaderItem(13).text() == "합계 ▼"
    p.rcv.horizontalHeader().sectionClicked.emit(13)
    g = _gold("rcv", y=TODAY[:4], k="tot", d=1)
    assert _table(p.rcv) == [r["cells"] for r in _rows(g["rows"])]
    p.rk, p.rd = "", 1
    p.year_box.setCurrentIndex(p.year_box.findData("2025"))
    g = _gold("rcv", y="2025", k="")
    assert p.year == "2025" and _table(p.rcv) == [r["cells"] for r in _rows(g["rows"])]
    p.refresh()                                                   # 다시 그려도 고른 연도 그대로
    assert p.year_box.currentData() == "2025"


def test_detail_and_contact_cards(env):
    p = _page(env)
    row = next(r for r in range(p.table.rowCount()) if p.table.item(r, 0).data(US.ID_ROLE) == "s1")
    opened = []
    p.open_detail = opened.append
    p.table.cellClicked.emit(row, 3)                             # 이름 칸이 아니면 열지 않음
    assert opened == []
    p.table.cellClicked.emit(row, 0)
    assert opened == ["s1"]
    del p.open_detail
    dlg = p.open_detail("s1")
    g = _gold("detail", id="s1", **{"from": TODAY[:4] + "-01-01", "to": TODAY})
    assert dlg.windowTitle() == g["title"] == "협력사s1 품질 이력"
    assert _table(dlg.contacts) == [r["cells"] for r in _rows(g["contacts"])]
    assert _table(dlg.defects) == [r["cells"] for r in _rows(g["defects"])]
    assert _table(dlg.ncrs) == [r["cells"] for r in _rows(g["ncrs"])]
    assert [c.card["kind"] for c in dlg.charts] == ["pareto", "bar"] and dlg.charts[1].card["labels"] == g["charts"][1]["labels"]
    for c in dlg.charts:
        assert c.grab().height() == c.h                          # 그리다 멈추지 않음
    cd = dlg.open_contacts()
    gc = _gold("contact", id="s1")
    assert cd.windowTitle() == gc["title"]
    assert _table(cd.table) == [r["cells"] for r in _rows(gc["contacts"])]
    def plain(h):
        d = QTextDocument()
        d.setHtml(h)
        return _ws(d.toPlainText())
    assert [plain(x) for x in re.findall(r"<li>(.*?)</li>", cd.log.text())] == gc["log"]
    assert re.findall(r"href='([^']+)'", "".join(cd.table.item(r, c).data(HTML_ROLE) for r in range(cd.table.rowCount())
                                                 for c in range(cd.table.columnCount()))) == gc["tels"]
    assert p.open_detail("없는 id") is None
    # 연락처가 없는 협력사 · 기간 끝을 비운 경우
    none = next(x["id"] for x in SETS["협력사"]["out"]["contact"] if x["contacts"] is None)
    p.d_to.set_iso("")
    dlg = p.open_detail(none)
    assert dlg.contacts is None and len(dlg.charts) == 2         # 끝을 비우면 오늘까지 (v6 은 집계가 모두 0 · 그림이 깨짐)
    assert US.ContactDialog(env["db"], none).table is None


def test_main_window_go_sup_and_nothing_written(env):
    h0 = _hash(env["data"])
    win = MainWindow(env["store"], env["writer"])
    dash = win.page("dash")
    dash.run(("go", "sup", {"from": "2026-12-01", "to": "2026-12-31"}))
    sp = win.stack.currentWidget()
    assert win.current == "sup" and isinstance(sp, US.SupPage) and (sp.d_from.iso(), sp.d_to.iso()) == ("2026-12-01", "2026-12-31")
    assert not env["boxes"]
    sp.table.horizontalHeader().sectionClicked.emit(6)
    sp.rcv_tog.click()
    sp.open_detail("s1").open_contacts()
    win.go("dash")
    win.go("sup")                                                 # 옮겨 와도 기간 · 정렬은 그대로 (v6 state)
    assert sp.d_from.iso() == "2026-12-01" and sp.f.k == "ppm"
    win.close()
    assert _hash(env["data"]) == h0                               # 읽기만 함


def test_cards_fit_small_screen(env, monkeypatch):
    """품질 이력 · 연락처 카드는 화면에 맞춤 (fit_dialog — v6 .modal 처럼 화면보다 크지 않게)."""
    monkeypatch.setenv("QIS_SCREEN", "1280x680")
    d = US.DetailDialog(env["db"], "s1", "2026-01-01", TODAY)
    c = US.ContactDialog(env["db"], "s1")
    assert d.width() <= 1280 - 32 and d.height() <= 680 - 48 and c.width() <= 820 and c.height() <= 520
