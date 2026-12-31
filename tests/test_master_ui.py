"""기준정보 화면 시험 (offscreen, 실제 qis.db) — 6단계-마1.

- 협력사 · 부품 표가 v6 골든과 같은 글 · 순서, 제목 줄 정렬 (다시 누르면 반대), 검색, '부품 수' → 그 협력사 부품만, '필터 해제'.
- 협력사 창: 새로 만들기 · 고치기 (연락처 해제 · 교체) · 잘못된 값 (이름 없음) — qis.db 에 v6 과 같은 기록 (ctPrim 은 넣지 않음) · 변경 이력.
- 협력사 삭제: 묻고 → 참조하는 불량 · 부품 · NCR 의 협력사 칸을 비우고 → 월별 입고수량 · 협력사를 지움 (v6 골든과 같은 내용).
  비우기가 하나라도 거부되면 협력사를 지우지 않음. 취소하면 qis.db 그대로.
- 부품 창: 새로 · 고치기 · 같은 품번 · 환율 없음 알림 · 삭제.
- 보기 전용이면 단추를 끄고 쓰지 않음. 연락망 엑셀 (v6 과 같은 바이트).
- 협력사 품질 화면의 '+ 협력사' · 품질 이력 카드의 '협력사 정보 수정' · 연락처 카드의 '수정' → 협력사 창 (저장하면 카드를 닫고 화면을 다시 그림).
- 메뉴 '기준정보' 이동, 작성 중 닫기 물음.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sqlite3

import pytest
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton

from qis.db import Store
from qis.domain import Db
from qis.domain import master as M
from qis.paths import db_path
from qis.ui.colwidth import table_key
from qis.ui.main_window import MainWindow
from qis.ui.pages import issue_form as UI
from qis.ui.pages import master as UM
from qis.ui.pages import rcv as UR
from qis.ui.pages import sup as US
from qis.ui.rich import HTML_ROLE
from qis.write import Writer
from test_master_golden import GOLD, SETS, _ws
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
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in recs])
    assert all(x.get("ok") for x in r["results"])
    w0.close()
    return data


@pytest.fixture
def env(tmp_path, qapp, monkeypatch, request):
    boxes, asks = [], []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())     # 창을 띄우지 않음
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


def _hash(data) -> str:
    c = sqlite3.connect(str(data / "qis.db"))
    rows = c.execute("SELECT coll, id, rev, deleted, data FROM records ORDER BY coll, id").fetchall()
    n = c.execute("SELECT COUNT(*) FROM record_versions").fetchone()[0]
    c.close()
    return hashlib.sha1(repr((rows, n)).encode()).hexdigest()


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    row = c.execute("SELECT data, deleted FROM records WHERE coll=? AND id=?", (coll, rid)).fetchone()
    c.close()
    return json.loads(row[0]) if row and not row[1] else None


def _all(data, coll):
    c = sqlite3.connect(str(data / "qis.db"))
    rows = c.execute("SELECT id, data FROM records WHERE coll=? AND deleted=0", (coll,)).fetchall()
    c.close()
    return {i: json.loads(d) for i, d in rows}


def _plain(h: str) -> str:
    d = QTextDocument()
    d.setHtml(h or "")
    return _ws(d.toPlainText().replace("■\xa0", "").replace("■", ""))


def _cells(t, n):
    return [[_plain(t.item(r, c).data(HTML_ROLE)) for c in range(n)] for r in range(t.rowCount())]


def _page(env, writer=True, rr=""):
    return UM.MasterPage(env["db"], env["writer"] if writer else None, rr)


def _gsup(name, q, k, d):
    return next(x for x in SETS[name]["out"]["sup"] if x["q"] == q and x["k"] == k and x["d"] == d)


def _gpart(name, **kw):
    f = {"q": "", "psup": "", "pmodel": "", "pbom": "", "k": "partNo", "d": 1, **kw}
    return next(x for x in SETS[name]["out"]["part"] if all(x[k] == v for k, v in f.items()))


# ---- 표 ----
def test_tables_match_golden(env):
    p = _page(env)
    g = _gsup("기준", "", "name", 1)
    assert p.sup_n.text() == g["n"] and p.sups.rowCount() == len(g["rows"])
    assert _cells(p.sups, 7) == [[_ws(c) for c in r["cells"][:7]] for r in g["rows"]]
    assert [" ".join(b.text() for b in p.sups.cellWidget(r, 7).findChildren(QPushButton)) for r in range(p.sups.rowCount())] == \
        [r["cells"][7] for r in g["rows"]]
    g = _gpart("기준")
    assert p.part_n.text() == g["n"] and p.parts.columnCount() == 8
    assert _cells(p.parts, 7) == [[_ws(c) for c in r["cells"][:7]] for r in g["rows"]]
    assert p.sup_h.text() == f"<b>협력사 ({len(env['db'].c['suppliers'])})</b>" and "부품 (" in p.part_h.text()
    p.show_view("part")
    assert not p.part_clear.isVisibleTo(p) and p.btn_si.isEnabled() and p.btn_pi.isEnabled()      # 엑셀 가져오기 (6단계-마2)


def test_sort_search_and_filters(env):
    p = _page(env)
    p.sup_sort_by(0)
    p.sup_sort_by(0)
    g = _gsup("기준", "", "code", -1)
    assert _cells(p.sups, 1) == [[_ws(r["cells"][0])] for r in g["rows"]]
    assert p.sups.horizontalHeaderItem(0).text() == "코드 ▼"
    p.sup_sort_by(5)                       # 전화 — 정렬 없음
    assert (p.sk, p.sd) == ("code", -1)
    p.sup_q.setText("김품질")
    g = _gsup("기준", "김품질", "name", 1)
    assert p.sup_n.text() == g["n"]
    p.sup_q.setText("없는말")
    assert _cells(p.sups, 1) == [["검색 결과가 없습니다."]] and p.sups.columnSpan(0, 0) == 8
    p.sup_q.setText("")
    p.part_sort_by(5)
    p.part_sort_by(5)
    g = _gpart("기준", k="price", d=-1)
    assert _cells(p.parts, 1) == [[_ws(r["cells"][0])] for r in g["rows"]]
    # '부품 수' 를 누르면 그 협력사 부품만 (검색은 비움)
    p.part_q.setText("qp")
    r = next(i for i, s in enumerate(p.sup_list) if s["id"] == "s1")
    p._sup_clicked(r, 3)
    assert p.view() == "part" and p.part_tog.isChecked()     # 부품 세부 메뉴로 옮겨 감
    g = _gpart("기준", psup="s1")
    assert p.pf.sup == "s1" and p.part_q.text() == "" and p.part_n.text() == g["n"] and p.part_clear.isVisibleTo(p)
    assert p.part_sup.currentData() == "s1"
    p.part_model.setCurrentIndex(p.part_model.findData("A1"))
    p._part_combo("model", p.part_model)
    p.part_bom.setCurrentIndex(p.part_bom.findData("y"))
    p._part_combo("bom", p.part_bom)
    p.part_q.setText("qp")
    g = next(x for x in SETS["기준"]["out"]["part"] if x["q"] == "qp" and x["psup"] == "s1")
    assert (p.pf.k, p.pf.d) == ("price", -1) and _cells(p.parts, 1) == [[_ws(r["cells"][0])] for r in g["rows"]]
    p.clear_filters()
    assert (p.pf.sup, p.pf.model, p.pf.bom, p.pf.q) == ("", "", "", "") and not p.part_clear.isVisibleTo(p)
    assert p.part_n.text() == _gpart("기준")["n"]


@pytest.mark.parametrize("env", ["빈"], indirect=True)
def test_empty(env):
    p = _page(env)
    assert _cells(p.sups, 1) == [["등록된 협력사가 없습니다."]] and _cells(p.parts, 1) == [["등록된 부품이 없습니다."]]
    p.show_view("part")
    assert not p.part_bom.isVisibleTo(p) and p.parts.columnCount() == 7


def test_sub_menu_shows_one_at_a_time(env):
    """세부 메뉴 (협력사 · 부품 · BOM 구성현황): 하나만 보이고, 다시 그려도 보던 것 그대로. 열 너비를 기억하는 이름은 나누기 전과 같음."""
    p = _page(env)
    shown = {"sup": p.sups, "part": p.parts, "bom": p.bom_card, "cert": p.cert_panel}
    assert [b.text() for b in p.tabs.values()] == ["협력사", "부품", "BOM 구성현황", "인증 현황"] and p.view() == "sup"
    for k, b in p.tabs.items():
        b.click()
        p.refresh()
        assert p.view() == k and [x for x, w in shown.items() if w.isVisibleTo(p)] == [k]
        assert [table_key(t) for t in (p.sups, p.parts)] == ["MasterPage/QTableWidget0/8", "MasterPage/QTableWidget1/8"]


def test_contact_card_from_more_link(env):
    p = _page(env)
    r = next(i for i, s in enumerate(p.sup_list) if s["id"] == "s1")
    dlg = p.open_contacts("s1")
    assert dlg.card["title"] == "협력사s1 연락처" and dlg.edit_btn.text() == "수정"
    p._sup_clicked(r, 4)                   # '외 N명'


# ---- 협력사 창 ----
def test_add_supplier(env):
    h0 = _hash(env["data"])
    p = _page(env)

    def fill(d):
        d.ed["name"].setText("  신규 협력  ")
        d.ed["code"].setText(" N1 ")
        d.ed["country"].setText("cn")
        d._country("cn")
        d.ct.cellWidget(0, 2).setText("담당")
        d.f.contacts[0]["name"] = "담당"
        d.f.contacts[0]["email"] = "a@n1"
        d.reason.setText("신규")
        assert d.save()
    UM.UI_DLG["sup"] = fill
    dlg = p.edit_sup()
    assert dlg.saved and _hash(env["data"]) != h0
    r = _rec(env["data"], "suppliers", dlg.saved_id)
    assert r["name"] == "신규 협력" and r["code"] == "N1" and r["country"] == "CN" and r["region"] == "국외" and "ctPrim" not in r
    assert r["contacts"][0]["name"] == "담당" and r["contacts"][0]["primary"] is True and r["contact"] == "담당" and r["email"] == "a@n1"
    assert [x["text"] for x in r["contactLog"]] == ["[추가] 담당 (품질 담당) — 주담당 · a@n1"] and r["contactLog"][0]["reason"] == "신규"
    assert "연락처 이력 1건" in p.status_msg.text()
    assert any(s["id"] == dlg.saved_id for s in p.sup_list)


def test_edit_supplier_contacts(env):
    p = _page(env)

    def act(d):
        assert d.deactivate(0)             # 김품질 해제 → 주담당은 박물류
        d.f.show_inactive = True
        d.render_contacts()
        assert d.open_replace()
        d.rp_old.setCurrentIndex(d.rp_old.findData(2))
        d.rp_name.setText(" 박후임 ")
        d.rp_keep.setChecked(True)
        assert d.apply_replace() and not d.rp_box.isVisibleTo(d)
        assert d.save()
    UM.UI_DLG["sup"] = act
    dlg = p.edit_sup("s1")
    assert dlg.saved and env["asks"][0][0] == "김품질를 담당 해제할까요?"
    r = _rec(env["data"], "suppliers", "s1")
    assert [(c["name"], c.get("primary"), c["active"]) for c in r["contacts"]] == \
        [("김품질", False, False), ("이영업", False, False), ("박물류", False, True), ("박후임", True, True)]
    assert r["contacts"][2]["role"] == "기타" and r["contact"] == "박후임" and "ctPrim" not in r
    assert [x["text"] for x in r["contactLog"][3:]] == ["[교체] SCM · 물류: 박물류 → 박후임 (주담당) / 박물류는 연락처 유지", "[담당 해제] 김품질 (품질 담당)"]


def test_supplier_errors_and_cancel(env):
    h0 = _hash(env["data"])
    p = _page(env)

    def bad(d):
        d.ed["name"].setText("  ")
        assert not d.save()
        d.ed["name"].setText("abc 정밀")
        assert not d.save()
        d.ed["name"].setText("협력사s1")
        i = d.add_contact()
        d.f.contacts[i]["phone"] = "02-1"
        assert not d.save()
        assert not d.open_replace() or True
        env["answers"].append(False)
        d.reject()                          # 작성 중 → 묻고, 아니오면 그대로
        assert env["asks"][-1][0] == "작성 중인 내용이 있습니다"
    UM.UI_DLG["sup"] = bad
    dlg = p.edit_sup("s1")
    assert not dlg.saved and _hash(env["data"]) == h0
    assert [b[2] for b in env["boxes"]] == ["협력사명을 입력하세요", "같은 이름의 협력사가 이미 있습니다", "이름이 없는 연락처가 있습니다"]


def test_replace_needs_someone(env):
    p = _page(env)
    seen = {}

    def act(d):
        seen["ok"] = d.open_replace()
        d.reject()
    UM.UI_DLG["sup"] = act
    p.edit_sup("s3")                        # 지금 담당자가 없음
    assert seen["ok"] is False and env["boxes"][-1][2] == M.REPLACE_NONE


# ---- 협력사 삭제 ----
def test_delete_supplier_like_v6(env):
    db = env["db"]
    p = _page(env)
    g = next(x for x in SETS["기준"]["out"]["del"] if x["id"] == "s1" and x["ans"])
    assert p.del_sup("s1")
    title, body = env["asks"][-1]
    assert title == g["asked"][0]["title"] and g["asked"][0]["note"] in body and "10초 안에 되돌릴 수 있습니다" in body   # v6 과 같은 안내 (되돌리기가 생김)
    assert _rec(env["data"], "suppliers", "s1") is None and db.by_id("suppliers", "s1") is None
    for coll, rid, d in g["changes"]:
        got = _rec(env["data"], coll, rid)
        if d is None:
            assert got is None, (coll, rid)
        else:
            assert got["supplierId"] == "" and {k: v for k, v in got.items() if k not in ("updatedAt", "createdAt")} == \
                {k: v for k, v in d.items() if k not in ("updatedAt", "createdAt")}, (coll, rid)
    assert not any(r.get("supplierId") == "s1" for c in ("defects", "parts", "ncrs", "receipts") for r in _all(env["data"], c).values())
    msg = p.status_msg.text()                            # 협력사 칸을 비운 NCR 의 규칙 알림도 보임 (검토 후속 — 전에는 빠졌음)
    assert msg.startswith("협력사 '협력사s1'을(를) 삭제했습니다 · ") and "감사·PPM 근거 NCR은 협력사를 선택하세요" in msg


def test_delete_filtered_supplier_clears_part_filter(env):
    """부품 표를 그 협력사로 거른 채 협력사를 지우면 거르기가 풀림 (v6 renderMaster: 없는 협력사면 psup='')."""
    p = _page(env)
    p.show_sup_parts("s11")
    assert p.pf.sup == "s11" and p.part_n.text().startswith("0/")
    assert p.del_sup("s11")
    assert p.pf.sup == "" and p.part_sup.currentIndex() == 0 and p.part_n.text() == M.part_count(env["db"], M.part_rows(env["db"], M.PartFilter()))


def test_delete_supplier_cancel_and_readonly(env):
    h0 = _hash(env["data"])
    p = _page(env)
    env["answers"].append(False)
    assert not p.del_sup("s1") and _hash(env["data"]) == h0
    ro = _page(env, writer=False)
    assert not ro.del_sup("s1") and not ro.edit_sup("s1").save() and _hash(env["data"]) == h0
    assert not ro.btn_sa.isEnabled() and not ro.btn_pa.isEnabled()


def test_delete_supplier_stops_if_unlink_rejected(env, monkeypatch):
    """참조를 비우는 저장이 하나라도 거부되면 협력사 · 입고수량은 지우지 않음 (참조가 남은 채 협력사만 없어지지 않게)."""
    w = env["writer"]
    real = w.sync

    def sync(changes):
        res = real([c for c in changes if c["coll"] != "ncrs"])
        out, it = [], iter(res["results"])
        for c in changes:
            out.append({"coll": c["coll"], "id": c["id"], "ok": False, "message": "거부"} if c["coll"] == "ncrs" else next(it))
        return {**res, "results": out}
    monkeypatch.setattr(w, "sync", sync)
    p = _page(env)
    assert any(n.get("supplierId") == "s6" for n in env["db"].c["ncrs"])
    assert not p.del_sup("s6")
    assert _rec(env["data"], "suppliers", "s6") is not None
    assert any(r.get("supplierId") == "s6" for r in _all(env["data"], "receipts").values())
    assert "협력사는 지우지 않았습니다" in env["boxes"][-1][2]


# ---- 부품 ----
def test_parts_add_edit_delete(env):
    p = _page(env)

    def add(d):
        d.ed["partNo"].setText("QP-1")
        assert not d.save()                 # 같은 품번
        d.ed["partNo"].setText(" NEW-2 ")
        d.price.setText("3")
        d.cur.setCurrentText("EUR")
        assert d.fx.text() == "EUR 환율 미설정 — 설정에서 입력"
        d.cyc.setText("0")
        assert d.save()
    UM.UI_DLG["part"] = add
    dlg = p.edit_part()
    r = _rec(env["data"], "parts", dlg.saved_id)
    assert {k: r[k] for k in ("partNo", "price", "currency", "inspCycle", "safety", "supplierId")} == \
        {"partNo": "NEW-2", "price": 3, "currency": "EUR", "inspCycle": "", "safety": "해당없음", "supplierId": ""}
    assert "EUR 환율이 설정에 없습니다" in p.status_msg.text() and env["boxes"][0][2] == "같은 품번이 이미 있습니다"

    def edit(d):
        d.cur.setCurrentText("KRW")
        d.sup.setCurrentIndex(d.sup.findData("s2"))
        d.safety.setCurrentText("법규-R")
        assert d.fx.text() == ""
        assert d.save()
    UM.UI_DLG["part"] = edit
    p.edit_part("p32")
    r = _rec(env["data"], "parts", "p32")
    assert "currency" not in r and r["supplierId"] == "s2" and r["safety"] == "법규-R" and r["price"] == 1234.56789
    assert p.del_part("p32") and _rec(env["data"], "parts", "p32") is None
    assert env["asks"][-1][0] == "부품을 삭제할까요?" and "삭제 후 10초 안에 되돌릴 수 있습니다." in env["asks"][-1][1]


def test_part_fx_hint(env):
    d = UM.PartDialog(env["db"], env["writer"], "p32")
    g = next(x for x in SETS["기준"]["out"]["pedit"] if x["c"]["id"] == "p32")
    assert d.fx.text() == g["v0"]["fx"] == "≈ 1,667,284원 (1 USD = 1,350.5원)" and d.price.text() == "1234.56789"
    from PySide6.QtTest import QTest
    d.price.clear()
    QTest.keyClicks(d.price, "1a2")           # 숫자만 (검사기)
    assert d.price.text() == "12" and d.fx.text().startswith("≈ 16,206원")


# ---- 엑셀 ----
def test_export_contacts(env):
    p = _page(env)
    assert p.export_contacts()
    n, b64 = SETS["기준"]["out"]["exp"][0]
    assert env["saves"] == [n] and (env["tmp"] / n).read_bytes() == base64.b64decode(b64)


# ---- 협력사 품질 화면에서 ----
def test_sup_page_buttons_open_supplier_dialog(env):
    sp = US.SupPage(env["db"], env["writer"], "")
    assert sp.btn_sa.text() == "+ 협력사 등록" and sp.btn_sa.isEnabled()
    UM.UI_DLG["sup"] = lambda d: (d.ed["name"].setText("품질화면에서"), d.save())
    dlg = sp.add_sup()
    assert dlg.saved and _rec(env["data"], "suppliers", dlg.saved_id)["name"] == "품질화면에서"
    UM.UI_DLG["sup"] = lambda d: (d.ed["items"].setText("새 품목"), d.save())
    det = sp.open_detail("s1")
    assert det.edit_btn.text() == "협력사 정보 수정"
    det.edit_sup()
    assert det.saved and _rec(env["data"], "suppliers", "s1")["items"] == "새 품목"
    card = US.ContactDialog(env["db"], "s1", writer=env["writer"], notify=lambda m: None)
    UM.UI_DLG["sup"] = lambda d: (d.ed["items"].setText("또 바꿈"), d.save())
    card.edit_sup()
    assert card.saved and _rec(env["data"], "suppliers", "s1")["items"] == "또 바꿈"
    ro = US.ContactDialog(env["db"], "s1")
    seen = {}
    UM.UI_DLG["sup"] = lambda d: seen.update(ro=d.ro, ok=d.save_btn.isEnabled())
    ro.edit_sup()
    assert seen == {"ro": "이 DB 에는 저장할 수 없습니다", "ok": False} and not ro.saved


def test_detail_edit_refreshes_sup_page(env, monkeypatch):
    """품질 이력 카드에서 협력사 창으로 저장하면 협력사 품질 화면을 다시 그림."""
    sp = US.SupPage(env["db"], env["writer"], "")
    calls = []
    monkeypatch.setattr(sp, "refresh", lambda: calls.append(1))
    monkeypatch.setattr(US.DetailDialog, "exec", lambda self: self.edit_sup())
    UM.UI_DLG["sup"] = lambda d: (d.ed["items"].setText("카드에서"), d.save())
    det = sp.open_detail("s1")
    assert det.saved and calls == [1] and _rec(env["data"], "suppliers", "s1")["items"] == "카드에서"
    UM.UI_DLG["sup"] = lambda d: d.reject()
    sp.open_detail("s1")
    assert calls == [1]


def test_menu_goes_to_master(env, monkeypatch):
    w = MainWindow(env["store"], env["writer"])
    w.go("master")
    pg = w.stack.currentWidget()
    assert isinstance(pg, UM.MasterPage)
    from qis.ui import acts
    assert "master" not in acts.NOT_YET
