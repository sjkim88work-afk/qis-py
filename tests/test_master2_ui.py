"""기준정보 엑셀 가져오기 · BOM 화면 시험 (offscreen, 실제 qis.db) — 6단계-마2.

- 협력사 가져오기: xlsx 파일 → 열 연결 · 안내 · 미리보기 (v6 골든과 같은 글) → '등록' → qis.db 에 v6 과 같은 기록 (연락처 · 이력).
- 부품 가져오기: CSV 파일 → 등록. 새 협력사를 먼저 저장하고, 그것이 거부되면 부품은 저장하지 않음.
- 체크를 빼거나 상태별로 보고 '보이는 줄 모두' 를 빼면 그 줄은 등록하지 않음. 붙여넣기 · 2줄 미만 안내 · 빈 양식.
- 망가진 · 허용하지 않는 · 너무 큰 파일, 필수 열 없음, 보기 전용이면 qis.db 를 건드리지 않음.
- BOM: 붙여넣기 · 파일 → 등록 (v6 과 같은 BOM 기록) → 카드가 그 제품을 고름. 구성현황 표 · 트리 = 골든, 줄 접기 · 모두 접기 / 펼치기 · 검색,
  부품 표의 BOM 배지 → 그 품번으로 찾기, BOM 엑셀 (바이트), 전체 삭제 (묻고 · 취소면 그대로).
"""
from __future__ import annotations

import base64
import io
import sqlite3
import zipfile

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.domain import bom as B
from qis.domain import master as M
from qis.domain import master_imp as MI
from qis.domain import xlsx as X
from qis.paths import db_path
from qis.ui.pages import issue_form as UI
from qis.ui.pages import master as UM
from qis.ui.pages import master_imp as UMI
from qis.ui.pages import rcv as UR
from qis.ui.rich import HTML_ROLE
from qis.write import Writer
from test_master2_golden import GOLD, NOW, SETS, _tree, _ws, ids_of, jj
from test_master_ui import _all, _hash, _plain, _rec
from test_write_golden import base_db

TODAY = GOLD["today"]
G = SETS["기준"]["out"]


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
    boxes, asks = [], []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    answers = []
    UI.UI_ASK["confirm"] = lambda title, body: asks.append((title, body)) or (answers.pop(0) if answers else True)
    data = _load(tmp_path, getattr(request, "param", "기준"))
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    saves = []
    UR.UI_FILE["save"] = lambda name: saves.append(name) or str(tmp_path / name)
    yield {"data": data, "db": db, "writer": w, "store": store, "boxes": boxes, "asks": asks, "answers": answers, "saves": saves, "tmp": tmp_path}
    UI.UI_ASK.clear()
    UR.UI_FILE.clear()
    UM.UI_DLG.clear()
    w.close()
    store.close()


def _page(env, writer=True, rr=""):
    return UM.MasterPage(env["db"], env["writer"] if writer else None, rr)


def _legacy(db: Db, legacy: dict) -> None:
    """v6 은 읽을 때 옛 형식 협력사에 연락처를 만듦 — 같은 번호로 메모리에서만 (저장할 때 함께 감, v6 과 같음)."""
    for sid, cids in legacy.items():
        sp = db.by_id("suppliers", sid)
        if sp is not None and not isinstance(sp.get("contacts"), list):
            it = iter(cids)
            M.ensure_contacts(sp, lambda: next(it))


def _xlsx(tmp, name, rows) -> str:
    p = tmp / name
    p.write_bytes(X.xlsx_bytes([{"name": "Sheet1", "rows": rows}]))
    return str(p)


def _paste(rows) -> str:
    return "\n".join("\t".join(r) for r in rows)


def _check_saved(env, changes) -> None:
    for coll, rid, d in changes:
        assert _rec(env["data"], coll, rid) == d, (coll, rid)


def _texts(t, c0=0):
    out = []
    for r in range(t.rowCount()):
        row = []
        for c in range(c0, t.columnCount()):
            it = t.item(r, c)
            row.append(_plain(it.data(HTML_ROLE)) if it is not None and it.data(HTML_ROLE) is not None else "")
        out.append(row)
    return out


# ---- 협력사 가져오기 ----
def test_sup_import_from_xlsx(env):
    g = G["mi"][0]
    _legacy(env["db"], g["legacy"])
    p = _page(env)
    path = _xlsx(env["tmp"], "거래처.xlsx", g["c"]["rows"])
    UR.UI_FILE["open"] = lambda: path
    seen = {}

    def run(dlg):
        dlg.choose()
        seen["lines"] = dlg.view["lines"]
        seen["rows"] = _texts(dlg.table, 2)
        seen["chk"] = [dlg.table.item(r, 0).checkState() for r in range(dlg.table.rowCount())]
        dlg.now, dlg.ids = NOW, ids_of(g["res"]["uids"])
        assert dlg.apply()
    UM.UI_DLG["imp"] = run
    dlg = p.open_import("sup")
    assert dlg.saved and dlg.windowTitle() == "협력사 가져오기"
    assert [_ws(x) for x in seen["lines"]] == g["view"]["ban"][1]
    assert seen["rows"] == [[_ws(" ".join([c[0]] + c[3])) for c in r["cells"]] for r in g["view"]["rows"]]
    assert seen["chk"] == [Qt.Checked] * len(g["view"]["rows"])
    _check_saved(env, [x for x in g["res"]["changes"] if x[0] == "suppliers"])
    assert g["res"]["toast"][0] in p.status_msg.text()
    assert p.sup_h.text() == f"<b>협력사 ({len(_all(env['data'], 'suppliers'))})</b>"


def test_sup_import_off_rows(env):
    """'⚠ 비슷함' 만 보고 한 줄의 체크를 빼면 그 줄은 등록하지 않음 (v6 골든 mi2 와 같은 기록)."""
    g = G["mi"][2]
    _legacy(env["db"], g["legacy"])
    p = _page(env)

    def run(dlg):
        dlg.paste.setPlainText(_paste(g["c"]["rows"]))
        dlg.chips["비슷함"].click()
        assert dlg.st.filt == "비슷함" and all(r["st"] == "비슷함" for r in dlg.view["table"]["rows"])
        r = next(i for i, x in enumerate(dlg.view["table"]["rows"]) if x["key"] == "n:ABC정밀")
        dlg.table.item(r, 0).setCheckState(Qt.Unchecked)
        assert dlg.st.off == {"n:ABC정밀"} and "제외 1건" in dlg.offinfo.text()
        dlg.now, dlg.ids = NOW, ids_of(g["res"]["uids"])
        assert dlg.apply()
    UM.UI_DLG["imp"] = run
    p.open_import("sup")
    _check_saved(env, [x for x in g["res"]["changes"] if x[0] == "suppliers"])
    assert not any(s.get("name") == "ABC정밀" for s in _all(env["data"], "suppliers").values())


def test_sup_import_all_off_writes_nothing(env):
    """'보이는 줄 모두' 를 빼면 아무것도 등록하지 않음."""
    p = _page(env)
    before = _all(env["data"], "suppliers")

    def run(dlg):
        dlg.paste.setPlainText(_paste(G["mi"][0]["c"]["rows"]))
        dlg.all_box.click()
        assert not dlg.all_box.isChecked() and dlg.st.off
        assert dlg.apply()
    UM.UI_DLG["imp"] = run
    p.open_import("sup")
    assert set(_all(env["data"], "suppliers")) == set(before)
    assert "신규 0건 · 갱신 0건" in p.status_msg.text()


def test_paste_few_rows_and_template(env):
    p = _page(env)

    def run(dlg):
        dlg.paste.setPlainText("협력사명\n")
        assert dlg.more.text() == MI.FEW and not dlg.table.isVisibleTo(dlg)
        assert not dlg.apply()
        dlg.template()
    UM.UI_DLG["imp"] = run
    h = _hash(env["data"])
    p.open_import("sup")
    assert _hash(env["data"]) == h
    assert env["boxes"][-1][2] == MI.NOTHING
    (n, b64), = [(n, b) for k, n, b in G["tpl"] if k == "sup"]
    assert env["saves"] == [n] and (env["tmp"] / n).read_bytes() == base64.b64decode(b64)


@pytest.mark.parametrize("kind", ["broken", "doctype", "big", "xls"])
def test_bad_files_write_nothing(env, kind):
    p = _page(env)
    path = env["tmp"] / ("x.xls" if kind == "xls" else "x.xlsx")
    if kind == "broken":
        path.write_bytes(b"PK\x03\x04 broken")
    elif kind == "doctype":
        zin = zipfile.ZipFile(io.BytesIO(X.xlsx_bytes([{"name": "S", "rows": [["협력사명"], ["가"]]}])))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for n in zin.namelist():
                d = zin.read(n)
                if n.endswith("sheet1.xml"):
                    d = d.replace(b"?>", b'?><!DOCTYPE x [<!ENTITY a "b">]>', 1)
                z.writestr(n, d)
        path.write_bytes(out.getvalue())
    elif kind == "big":
        with open(path, "wb") as f:
            f.truncate(X.MAX_FILE + 10)
    else:
        path.write_bytes(b"\xd0\xcf\x11\xe0")
    h = _hash(env["data"])

    def run(dlg):
        assert not dlg.load_path(str(path))
        assert not dlg.st.rows and not dlg.apply()
    UM.UI_DLG["imp"] = run
    p.open_import("part")
    assert _hash(env["data"]) == h
    assert any(k == "warning" and t == "파일 읽기 실패" for k, t, _ in env["boxes"])


def test_missing_key_column(env):
    p = _page(env)
    h = _hash(env["data"])

    def run(dlg):
        dlg.paste.setPlainText(_paste(G["mi"][0]["c"]["rows"]))
        dlg.combos["name"].setCurrentIndex(0)
        assert "name" not in dlg.st.map and dlg.view["lines"] == ["협력사명 (거래처명) 열을 고르세요."]
        assert not dlg.apply()
    UM.UI_DLG["imp"] = run
    p.open_import("sup")
    assert _hash(env["data"]) == h


def test_readonly(env):
    p = _page(env, writer=False)
    assert not p.btn_si.isEnabled() and not p.btn_pi.isEnabled() and not p.bom_card.btn_imp.isEnabled() and not p.bom_card.btn_clear.isEnabled()
    h = _hash(env["data"])
    dlg = UMI.MasterImportDialog(env["db"], "sup", None, parent=p)
    assert not dlg.ok_btn.isEnabled()
    dlg.paste.setPlainText(_paste(G["mi"][0]["c"]["rows"]))
    assert not dlg.apply()
    b = UMI.BomImportDialog(env["db"], None, parent=p)
    b.paste.setPlainText(_paste(G["bi"][0]["c"]["rows"]))
    assert not b.ok_btn.isEnabled() and not b.apply()
    assert not p.bom_card.clear()
    assert _hash(env["data"]) == h


# ---- 부품 가져오기 ----
def _csv(tmp, rows) -> str:
    def cell(c):
        return '"' + c.replace('"', '""') + '"' if ("," in c or '"' in c) else c
    p = tmp / "품목.csv"
    p.write_bytes(("﻿" + "\r\n".join(",".join(cell(c) for c in r) for r in rows)).encode("utf-8"))
    return str(p)


def test_part_import_from_csv(env):
    g = G["mi"][14]
    _legacy(env["db"], g["legacy"])
    p = _page(env)
    path = _csv(env["tmp"], g["c"]["rows"])

    def run(dlg):
        assert dlg.load_path(path)
        assert dlg.buy.isVisibleTo(dlg) and dlg.buy.isChecked()
        assert [_ws(x) for x in dlg.view["lines"]] == g["view"]["ban"][1]
        dlg.now, dlg.ids = NOW, ids_of(g["res"]["uids"])
        assert dlg.apply()
    UM.UI_DLG["imp"] = run
    p.open_import("part")
    _check_saved(env, [x for x in g["res"]["changes"] if x[0] in ("suppliers", "parts")])
    assert g["res"]["toast"][0] in p.status_msg.text()
    old = {x["id"] for x in SETS["기준"]["records"] if x["coll"] == "suppliers"}
    new = [i for c, i, _ in g["res"]["changes"] if c == "suppliers" and i not in old]
    c = sqlite3.connect(str(env["data"] / "qis.db"))
    revs = {i: c.execute("SELECT rev FROM records WHERE coll='suppliers' AND id=?", (i,)).fetchone()[0] for i in new}
    c.close()
    assert revs and all(n == 1 for n in revs.values()), revs          # 새 협력사는 한 번만 씀 (두 번째 묶음에서 뺌)


def test_part_import_stops_if_new_supplier_rejected(env, monkeypatch):
    """새 협력사가 저장되지 않으면 부품은 저장하지 않음 (참조할 협력사가 없는 부품이 생기지 않게)."""
    p = _page(env)
    w = env["writer"]
    real = w.sync

    def sync(changes):
        if any(c["coll"] == "suppliers" for c in changes) and not any(c["coll"] == "parts" for c in changes):
            return {"seq": 0, "warnings": [], "results": [{"coll": c["coll"], "id": c["id"], "ok": False, "error": "invalid", "message": "거부 (시험)"}
                                                          for c in changes]}
        return real(changes)
    monkeypatch.setattr(w, "sync", sync)
    h = _hash(env["data"])

    def run(dlg):
        dlg.paste.setPlainText(_paste(G["mi"][14]["c"]["rows"]))
        assert not dlg.apply()
    UM.UI_DLG["imp"] = run
    dlg = p.open_import("part")
    assert dlg.saved                                     # 창을 닫음 (다시 열어 결과를 보게)
    assert _hash(env["data"]) == h
    assert env["boxes"][-1][0] == "critical" and "부품은 등록하지 않았습니다" in env["boxes"][-1][2]


def test_new_rows_reset_off_and_filter(env):
    """새 파일 · 붙여넣기를 읽으면 체크 뺀 줄 · 상태 보기를 처음으로 (v6 miSet)."""
    p = _page(env)

    def run(dlg):
        dlg.paste.setPlainText(_paste(G["mi"][0]["c"]["rows"]))
        dlg.chips["비슷함"].click()
        dlg.table.item(0, 0).setCheckState(Qt.Unchecked)
        assert dlg.st.off and dlg.st.filt == "비슷함"
        dlg.paste.setPlainText(_paste(G["mi"][13]["c"]["rows"]))
        assert not dlg.st.off and dlg.st.filt == "" and "제외" not in dlg.offinfo.text()
    UM.UI_DLG["imp"] = run
    p.open_import("sup")


def test_part_import_buy_only_toggle(env):
    p = _page(env)

    def run(dlg):
        dlg.paste.setPlainText(_paste(G["mi"][14]["c"]["rows"]))
        assert any("생산품 1줄 건너뜀" in x for x in dlg.view["lines"])
        dlg.buy.setChecked(False)
        assert not dlg.st.buy_only and not any("생산품" in x for x in dlg.view["lines"])
        dlg.combos["proc"].setCurrentIndex(0)
        assert not dlg.buy.isVisibleTo(dlg)
    UM.UI_DLG["imp"] = run
    p.open_import("part")


# ---- BOM ----
def test_bom_import_paste(env):
    g = G["bi"][0]
    p = _page(env)

    def run(dlg):
        assert dlg.paste.toPlainText() == B.BOM_HEAD + "\n"
        dlg.paste.setPlainText(_paste(g["c"]["rows"]))
        assert [_ws(x) for x in B.bi_view(dlg.st)["lines"]] == g["view"]["ban"][1]
        assert dlg.table.rowCount() == len(g["view"]["prev"])
        dlg.now = NOW
        assert dlg.apply()
    UM.UI_DLG["bom"] = run
    dlg = p.bom_card.open_import()
    assert dlg.saved
    assert _rec(env["data"], "doc", "bom") == g["res"]["bom"]
    assert p.bom_card.v.sel == g["res"]["sel"]
    assert g["res"]["toast"][0] in p.status_msg.text()
    p.show_view("bom")
    assert p.bom_card.left.rowCount() > 0 and p.bom_card.tree.isVisibleTo(p)


def test_bom_import_file_all_mode(env):
    g = G["bi"][4]
    p = _page(env)
    path = _xlsx(env["tmp"], "정전개.xlsx", g["c"]["rows"])

    def run(dlg):
        assert dlg.load_path(path)
        dlg.mode.setCurrentIndex(dlg.mode.findData("all"))
        assert dlg.st.mode == "all"
        dlg.now = NOW
        assert dlg.apply()
    UM.UI_DLG["bom"] = run
    p.bom_card.open_import()
    assert _rec(env["data"], "doc", "bom") == g["res"]["bom"]


def test_bom_import_nothing(env):
    p = _page(env)
    h = _hash(env["data"])

    def run(dlg):
        dlg.paste.setPlainText(_paste(G["bi"][0]["c"]["rows"]))
        dlg.combos["partNo"].setCurrentIndex(0)
        assert not dlg.apply()
    UM.UI_DLG["bom"] = run
    p.bom_card.open_import()
    assert _hash(env["data"]) == h and env["boxes"][-1][2] == B.NOTHING


@pytest.mark.parametrize("i", [0, 2, 4, 7, 8, 12, 13])
def test_bom_card_matches_golden(env, i):
    g = G["view"][i]
    c = g["c"]
    p = _page(env)
    p.show_view("bom")
    card = p.bom_card
    card.q.setText(c.get("q") or "")
    if c.get("sel"):
        card.select(c["sel"])
    for f, s in c.get("col") or []:
        card.v.sel = f
        card.toggle(s)
    if c.get("fold"):
        card.v.sel = c["fold"][0]
        card.fold(c["fold"][1])
    assert card.v.sel == g["sel"]
    assert _ws(card.help.text()) == g["help"]
    assert card.left_rows == [r["fg"] for r in g["left"] if r["fg"] is not None]
    assert [[x for x in r if x] for r in _texts(card.left)] == [[x[0] for x in r["cells"] if x[0]] for r in g["left"]]
    if g["tree"] is None:
        assert not card.tree.isVisibleTo(p)
        return
    rows = _texts(card.tree)
    assert [r[1:] for r in rows] == [[x[0] for x in r["cells"][1:]] for r in g["tree"]]
    assert [r[0].replace(" ", "") for r in rows] == [r["cells"][0][0].replace(" ", "") for r in g["tree"]]
    assert card.fold_close.isVisibleTo(p) == bool(g["fold"])
    assert _tree(B.bom_table(env["db"], card.v)["tree"]) == g["tree"]


def test_bom_card_click_toggle_and_search(env):
    p = _page(env)
    p.show_view("bom")
    card = p.bom_card
    card.select("FG-M1")
    r = next(i for i, x in enumerate(card.tree_rows) if x["can"])
    n0 = card.tree.rowCount()
    card._tree_clicked(r, 1)                                 # 레벨 칸 (첫 칸) 만 접음
    assert card.tree.rowCount() == n0
    card._tree_clicked(r, 0)
    assert card.tree.rowCount() < n0 and card.tree_rows[r]["toggle"] == "⊞"
    card._tree_clicked(r, 0)
    assert card.tree.rowCount() == n0
    card.fold(True)
    assert card.tree.rowCount() < n0
    card.fold(False)
    assert card.tree.rowCount() == n0
    card._left_clicked(0, 1)
    assert card.v.sel == card.left_rows[0]
    card.q.setText("없는말")
    assert card.left.rowCount() == 1 and not card.tree.isVisibleTo(p) and card.pick.text() == B.PICK


def test_part_bom_badge_goes_to_bom(env):
    p = _page(env)
    heads = p._part_heads()
    c = next(i for i, h in enumerate(heads) if h[0] == "bom")
    r = next(i for i, x in enumerate(p.part_list) if M.bom_use_n(env["db"], x) > 0)
    pn = p.part_list[r]["partNo"]
    p._part_clicked(r, c)
    assert p.view() == "bom" and p.bom_tog.isChecked()       # 그 세부 메뉴로 옮겨 감
    assert p.bom_card.v.q == pn and p.bom_card.q.text() == pn
    p.bom_card.go("")
    r2 = next(i for i, x in enumerate(p.part_list) if M.bom_use_n(env["db"], x) == 0)
    p._part_clicked(r2, c)
    p._part_clicked(r, 0)
    assert p.bom_card.v.q == ""


def test_bom_export_and_clear(env):
    p = _page(env)
    p.show_view("bom")
    card = p.bom_card
    assert card.btn_x.isVisibleTo(p) and card.btn_clear.isVisibleTo(p)
    assert card.export()
    (n, b64), = G["exp"]
    assert env["saves"] == [n] and (env["tmp"] / n).read_bytes() == base64.b64decode(b64)
    h = _hash(env["data"])
    env["answers"].append(False)
    assert not card.clear()
    assert _hash(env["data"]) == h
    assert env["asks"][-1][0] == "BOM을 모두 지울까요?"
    assert card.clear()
    b = _rec(env["data"], "doc", "bom")
    assert b["rows"] == [] and b["fg"] == {}
    assert not card.btn_x.isVisibleTo(p) and not card.body_w.isVisibleTo(p) and _ws(card.help.text()) == _ws(B.EMPTY)
    assert jj(env["db"].bom)["rows"] == []


@pytest.mark.parametrize("env", ["빈"], indirect=True)
def test_empty_bom_card(env):
    p = _page(env)
    p.show_view("bom")
    assert not p.bom_card.btn_x.isVisibleTo(p) and not p.bom_card.q.isVisibleTo(p)
    assert _ws(p.bom_card.help.text()) == _ws(B.EMPTY)


# ---- 검토 후속 (마1) ----
@pytest.mark.parametrize("name,code,want", [("AB-1: 새 협력사", "", "코드 'AB-1' 와 이름 '새 협력사' 로 나눕니다"),
                                            ("[S1]： 다른 이름", "", "같은 코드의 협력사 '협력사s1'"),
                                            ("AB-1: 새 협력사", "C9", None), ("A: 한 글자 코드", "", None)])
def test_save_sup_code_name_warns(env, name, code, want):
    """코드 칸이 비었고 이름이 'ABC-1: 이름' 꼴이면 저장은 v6 과 같게 하고 알림 (v6 은 다음에 열 때 나누거나 합침)."""
    p = _page(env)

    def run(dlg):
        dlg.ed["name"].setText(name)
        dlg.ed["code"].setText(code)
        assert dlg.save()
    UM.UI_DLG["sup"] = run
    dlg = p.edit_sup()
    rec = _rec(env["data"], "suppliers", dlg.saved_id)
    assert rec["name"] == name and rec.get("code", "") == code          # 저장 내용은 그대로 (나누지 않음)
    if want:
        assert env["boxes"][-1][0] == "information" and want in env["boxes"][-1][2] and want in p.status_msg.text()
    else:
        assert not any(t == "확인하세요" for _k, t, _x in env["boxes"])


def test_del_sup_shows_side_warnings(env, monkeypatch):
    p = _page(env)
    w = env["writer"]
    real = w.sync
    calls = []

    def sync(changes):
        out = real(changes)
        calls.append(len(changes))
        if len(calls) == 1:
            out["warnings"] = [*out["warnings"], "함께 맞추려던 기록 (시험) 거부"]
        return out
    monkeypatch.setattr(w, "sync", sync)
    assert p.del_sup("s1")
    assert len(calls) == 3 and "함께 맞추려던 기록 (시험) 거부" in p.status_msg.text()


def test_del_part_failure_refreshes(env, monkeypatch):
    p = _page(env)
    w = env["writer"]
    monkeypatch.setattr(w, "sync", lambda changes: {"seq": 0, "warnings": [], "results": [
        {"coll": c["coll"], "id": c["id"], "ok": False, "error": "invalid", "message": "거부 (시험)"} for c in changes]})
    n = []
    monkeypatch.setattr(p, "refresh", lambda: n.append(1))
    assert not p.del_part("p1")
    assert n == [1] and env["boxes"][-1][0] == "critical"
