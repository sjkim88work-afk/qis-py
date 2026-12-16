"""RCA 원인분석 도구 화면 (6단계-가3) — 실제 qis.db 파일로.
창이 qis/domain/rca_ana.py 의 칸 · 계산을 그대로 그리는지, 칸 · 단추가 규칙을 따로 돌린 결과와 같게 저장되는지.
"""
from __future__ import annotations

import copy
import sqlite3

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QLineEdit, QPushButton
from test_dash_ui import boxes  # noqa: F401  (시험 준비를 같이 씀)
from test_rca_ana_golden import RECS, TODAY
from test_rca_case_ui import _click, _count_sync, _rec, _settle, _show, _strip
from test_write_golden import base_db

from qis.db import Store
from qis.domain import Db
from qis.domain import rca_ana as A
from qis.paths import db_path
from qis.ui.pages import issue_form as IF
from qis.ui.pages import rca_case as UC
from qis.write import Writer


def _load(tmp_path):
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))
    for t in ("records", "record_versions", "defects", "ncrs", "ncr_defects", "parts", "receipts", "suppliers", "files"):
        c.execute(f"DELETE FROM {t}")
    c.commit()
    c.close()
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in RECS["분석"]])
    assert all(x.get("ok") for x in r["results"])
    w0.close()
    return data


@pytest.fixture
def env(tmp_path, boxes):  # noqa: F811
    data = _load(tmp_path)
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    asks, ans = [], []
    IF.UI_ASK.clear()
    IF.UI_ASK["confirm"] = lambda t, b: asks.append((t, b)) or (ans.pop(0) if ans else True)
    yield {"data": data, "db": db, "writer": w, "boxes": boxes, "store": store, "asks": asks, "ans": ans}
    IF.UI_ASK.clear()
    w.close()
    store.close()


def _twin(env):
    return Db.from_store(Store(db_path(env["data"])), today=TODAY, lock=True)


def _same(env, d):
    """창이 저장한 기록 = 규칙을 따로 돌린 결과 (시각 빼고)."""
    assert d.changes
    for coll, rid, rec in d.changes:
        got = _rec(env["data"], coll, rid)
        assert got is not None and _ana(_strip(got)) == _ana(_strip(rec)), (coll, rid)


def _ana(r):
    for a in r.get("Analyses") or []:
        if isinstance(a, dict):
            a.pop("updatedAt", None)
    return r


def _val(w):
    if isinstance(w, QCheckBox):
        return w.isChecked()
    if isinstance(w, QComboBox):
        return w.currentData()
    if isinstance(w, QLineEdit):
        return w.text()
    return w.toPlainText()


def _case(db, tool, drawn=True, ok=lambda w: True):
    """그 도구의 워크시트가 (펼쳐져) 보이는 RCA 와 워크시트 (ok: 더 고를 조건)."""
    for c in db.c["cases"]:
        t = A.cause_tools(db, c)
        if not t:
            continue
        for w in t["ws"]:
            if w["tool"] == tool and (not drawn or not w["collapsed"]) and ok(w):
                return c["id"], w
    raise AssertionError(tool)


def _w(dlg, aid, p):
    return dlg.w[f"ana:{aid}:{p}"]


def _btn(box, text):
    return next(b for b in box.findChildren(QPushButton) if b.text() == text)


def test_draws_tools_and_worksheets(env):
    """도구 고르기 (상황 8 · 도구 9 · 권장) 와 워크시트의 칸 · 계산을 규칙의 값 그대로."""
    db = env["db"]
    n = 0
    for c in db.c["cases"][:26]:
        t = A.cause_tools(db, c)
        dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
        if t is None:
            assert not [b for b in dlg.body_box.findChildren(QPushButton) if b.property("tool")]
            dlg.close()
            continue
        tools = [b for b in dlg.body_box.findChildren(QPushButton) if b.property("tool")]
        assert [b.property("tool") for b in tools] == A.TOOL_KEYS
        assert [b.text().startswith("[권장]") for b in tools] == [x["rec"] for x in t["tools"]]
        assert list(dlg.ws_boxes) == [w["id"] for w in t["ws"]]
        for w in t["ws"]:
            if w["collapsed"]:
                assert not [k for k in dlg.w if k.startswith(f"ana:{w['id']}:")]
                continue
            for c_ in A.controls(w["body"]) + w["concl"]:
                got = _val(_w(dlg, w["id"], c_["p"]))
                assert got == (c_["ck"] if "ck" in c_ else c_["v"]), (c["id"], w["id"], c_["p"])
                n += 1
            labels = [x.text() for x in dlg.ws_boxes[w["id"]].findChildren(QLabel)]
            if w["tool"] == "fta":
                assert any(w["body"]["p"] in x for x in labels)
            if w["tool"] == "cem":
                assert all(any(f"<b>{x['tot']}</b>" == y for y in labels) for x in w["body"]["xs"])
            if w["tool"] == "eta":
                for p in w["body"]["paths"]:
                    assert all(any(f">{t_}<" in y for y in labels) for t_ in p["t"])
        dlg.close()
    assert n > 300


def test_add_worksheet(env):
    db, data = env["db"], env["data"]
    cid, _ = _case(db, "5why")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    n0 = len(db.by_id("cases", cid)["Analyses"])
    tw = _twin(env)
    b = next(b for b in dlg.body_box.findChildren(QPushButton) if b.property("tool") == "cem")
    b.click()
    got = _rec(data, "cases", cid)
    a = got["Analyses"][-1]
    exp = A.add(tw, cid, "cem", new_id=lambda: a["id"])
    _same(env, exp)
    assert len(got["Analyses"]) == n0 + 1 and a["tool"] == "cem" and "C&E Matrix" in got["AnalysisTools"]
    assert dlg.msg.text() == "C&E Matrix 워크시트를 추가했습니다." and a["id"] in dlg.ws_boxes
    guide = next(b for b in dlg.body_box.findChildren(QPushButton) if b.text().startswith("왜 못 걸렀나"))
    guide.click()
    assert _rec(data, "cases", cid)["Analyses"][-1]["tool"] == "eta"


@pytest.mark.parametrize("tool, path, val", [("5why", "occ.0", "금형 마모"), ("isnot", "rows.what.is", "A 라인"), ("eta", "pie", "3"), ("fishbone", "effect", "작동력")])
def test_set_text_saves(env, tool, path, val):
    db = env["db"]
    cid, w = _case(db, tool)
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    tw = _twin(env)
    e = _w(dlg, w["id"], path)
    e.setFocus()
    e.setText(val)
    e.setModified(True)
    e.editingFinished.emit()
    _settle()
    _same(env, A.set_path(tw, cid, w["id"], path, val))
    calls = _count_sync(env)
    e = _w(dlg, w["id"], path)
    e.setModified(True)
    e.editingFinished.emit()                         # 그대로 벗어나면 저장하지 않음
    assert calls == []


def test_concl_area_saves(env):
    db = env["db"]
    cid, w = _case(db, "fta")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    tw = _twin(env)
    a = _w(dlg, w["id"], "concl")
    a.setPlainText("AND 게이트 원인")
    a.left.emit()
    _settle()
    _same(env, A.set_path(tw, cid, w["id"], "concl", "AND 게이트 원인"))


def test_select_and_check_save(env):
    db, data = env["db"], env["data"]
    cid, w = _case(db, "cem")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    tw = _twin(env)
    cb = _w(dlg, w["id"], "xs.0.s.0")
    i = next(j for j in range(cb.count()) if cb.itemData(j) != cb.currentData() and cb.itemData(j) == "9")
    cb.setCurrentIndex(i)
    cb.activated.emit(i)
    _settle()
    _same(env, A.set_path(tw, cid, w["id"], "xs.0.s.0", "9"))
    t = A.cause_tools(db, db.by_id("cases", cid))
    x0 = next(x for x in t["ws"] if x["id"] == w["id"])["body"]["xs"][0]
    assert any(lb.text() == f"<b>{x0['tot']}</b>" for lb in dlg.ws_boxes[w["id"]].findChildren(QLabel))         # 총점이 바뀜
    cid, w = _case(db, "logic")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    ck = _w(dlg, w["id"], "mece2")
    before = ck.isChecked()
    ck.click()
    _settle()
    a = next(a for a in _rec(data, "cases", cid)["Analyses"] if str(a["id"]) == w["id"])
    assert a["mece2"] is (not before)


def test_tree_add_and_delete(env):
    db, data = env["db"], env["data"]
    cid, w = _case(db, "fta")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    aid = w["id"]
    box = dlg.ws_boxes[aid]
    tw = _twin(env)
    _btn(box, "+ Top 아래 원인 추가").click()
    _same(env, A.add_item(tw, cid, aid, "node", "TOP"))
    tree = next(x for x in A.cause_tools(db, db.by_id("cases", cid))["ws"] if x["id"] == aid)["body"]["tree"]
    first = tree[0]
    tw = _twin(env)
    sub = [b for b in dlg.ws_boxes[aid].findChildren(QPushButton) if b.text() == "+ 하위"][0]
    sub.click()
    _same(env, A.add_item(tw, cid, aid, "node", first["id"]))
    tw = _twin(env)
    n0 = len(next(a for a in _rec(data, "cases", cid)["Analyses"] if str(a["id"]) == aid)["nodes"])
    dels = [b for b in dlg.ws_boxes[aid].findChildren(QPushButton) if b.text() == "✕"]
    dels[0].click()                                   # 첫 가지 — 아래 가지까지
    _same(env, A.del_item(tw, cid, aid, "nodes", first["i"]))
    assert len(next(a for a in _rec(data, "cases", cid)["Analyses"] if str(a["id"]) == aid)["nodes"]) < n0 - 1


@pytest.mark.parametrize("tool, kind, text", [("isnot", "cand", "+ 후보 추가"), ("timeline", "tlc", "+ 변화점 추가"), ("change", "chg", "+ 자재"),
                                              ("cem", "x", "+ 원인 후보"), ("eta", "sf", "+ 방어 단계"), ("fishbone", "fb", "+ 원인")])
def test_add_rows(env, tool, kind, text):
    db = env["db"]
    cid, w = _case(db, tool)
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    tw = _twin(env)
    b = _btn(dlg.ws_boxes[w["id"]], text)
    b.click()
    cat = {"chg": "자재", "fb": "사람"}.get(kind, "")
    _same(env, A.add_item(tw, cid, w["id"], kind, "", cat))


def test_cem_delete_y_and_row(env):
    db = env["db"]
    cid, w = _case(db, "cem", ok=lambda w: len(w["body"]["ys"]) > 1 and w["body"]["xs"])
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    tw = _twin(env)
    [b for b in dlg.ws_boxes[w["id"]].findChildren(QPushButton) if b.text() == "✕"][0].click()          # 첫 결과 항목 (Y) — 원인 후보의 그 점수도
    _same(env, A.del_item(tw, cid, w["id"], "ys", 0))
    tw = _twin(env)
    [b for b in dlg.ws_boxes[w["id"]].findChildren(QPushButton) if b.text() == "✕"][-1].click()         # 마지막 원인 후보
    _same(env, A.del_item(tw, cid, w["id"], "xs", len(w["body"]["xs"]) - 1))


def test_apply_conclusion(env):
    db, data = env["db"], env["data"]
    cid, w = next((c["id"], x) for c in db.c["cases"] for x in (A.cause_tools(db, c) or {}).get("ws", [])
                  if x["tool"] != "5why" and not x["collapsed"] and A.has(x["concl"][0]["v"]) and x["concl"][0]["v"].strip() not in (c.get("CauseSystem") or ""))
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    tw = _twin(env)
    _btn(dlg.ws_boxes[w["id"]], "→ 시스템 원인에 추가").click()
    _same(env, A.apply(tw, cid, w["id"], "concl", "CauseSystem"))
    assert dlg.msg.text() == A.APPLIED and w["concl"][0]["v"].strip() in _rec(data, "cases", cid)["CauseSystem"]
    calls = _count_sync(env)
    _btn(dlg.ws_boxes[w["id"]], "→ 시스템 원인에 추가").click()
    assert dlg.msg.text() == A.ALREADY and calls == []
    cid, w = _case(db, "5why", ok=lambda w: not any(A.has(r["c"][0]["v"]) for r in w["body"]["esc"]))
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    _btn(dlg.ws_boxes[w["id"]], "유출 줄기 마지막 답 → 유출 원인").click()
    assert dlg.msg.text() == A.NOTHING and calls == []


def test_delete_and_undo(env):
    db, data = env["db"], env["data"]
    cid, w = _case(db, "fta")
    before = copy.deepcopy(_rec(data, "cases", cid)["Analyses"])
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    calls = _count_sync(env)
    env["ans"][:] = [False]
    assert not dlg.ana_del(w["id"]) and calls == [] and env["asks"][-1] == ("FTA 고장나무 워크시트를 삭제할까요?", "삭제 후 10초 안에 되돌릴 수 있습니다.")
    tw = _twin(env)
    _btn(dlg.ws_boxes[w["id"]], "삭제").click()
    _same(env, A.delete(tw, cid, w["id"]))
    assert w["id"] not in dlg.ws_boxes and not dlg.b_undo.isHidden() and dlg.msg.text() == A.DELETED
    dlg.b_undo.click()
    assert [_ana(a) for a in copy.deepcopy(_rec(data, "cases", cid)["Analyses"])] == [_ana(a) for a in copy.deepcopy(before)]
    assert w["id"] in dlg.ws_boxes and dlg.b_undo.isHidden()


def test_undo_timer_restarts_for_second_delete(env, monkeypatch):
    """검토 (PR #28): 워크시트 A 를 지우고 10초 안에 B 를 지우면, A 의 시간이 B 의 '되돌리기' 를 일찍 숨기지 않음 (시간은 하나 — 다시 셈).
    검토 (PR #29): 실제 시간을 기다리지 않음 — 시간이 하나뿐인지, 두 번째 삭제에서 다시 셈하는지, 끝나면 숨기는지를 직접 봄."""
    late = []
    monkeypatch.setattr(UC.QTimer, "singleShot", lambda *a: late.append(a))     # 따로 거는 시간 (예전 방식) 이 있으면 잡음
    db = env["db"]
    cid = next(c["id"] for c in db.c["cases"] if (A.cause_tools(db, c) or {}).get("ws") and len(A.cause_tools(db, c)["ws"]) >= 2)
    ws = A.cause_tools(db, db.by_id("cases", cid))["ws"]
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    t = dlg.undo_timer
    starts = []
    monkeypatch.setattr(t, "start", lambda *a: (starts.append(1), UC.QTimer.start(t, *a)))
    env["ans"][:] = [True, True]
    assert dlg.ana_del(ws[0]["id"]) and t.isActive() and starts == [1]
    assert dlg.ana_del(ws[1]["id"]) and not dlg.b_undo.isHidden() and starts == [1, 1]
    assert t.isSingleShot() and t.interval() == UC.UNDO_MS and t.remainingTime() > UC.UNDO_MS - 1000   # 두 번째 삭제에서 처음부터 다시 셈
    active = [x for x in dlg.findChildren(UC.QTimer) if x.isActive() and x is not t]
    assert not late and not any(x.interval() == UC.UNDO_MS for x in active)                             # A 의 시간이 따로 남아 있지 않음
    assert dlg._undo[0]["id"] == ws[1]["id"]
    t.timeout.emit()                                          # 시간이 다 됨 → B 의 '되돌리기' 숨김
    assert dlg.b_undo.isHidden() and dlg._undo is None and not t.isActive()


def test_toggles(env):
    db, data = env["db"], env["data"]
    cid, w = _case(db, "timeline")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    aid = w["id"]
    _btn(dlg.ws_boxes[aid], "접기").click()
    assert _rec(data, "cases", cid)["Analyses"] and not [k for k in dlg.w if k.startswith(f"ana:{aid}:")]
    _btn(dlg.ws_boxes[aid], "펼치기").click()
    assert [k for k in dlg.w if k.startswith(f"ana:{aid}:")]
    label = "작성 방법 보기" if w["hideHow"] else "작성 방법 접기"
    _btn(dlg.ws_boxes[aid], label).click()
    a = next(a for a in _rec(data, "cases", cid)["Analyses"] if str(a["id"]) == aid)
    assert a["hideHow"] is (not w["hideHow"])


def test_skip_scope_hides_tools(env):
    db = env["db"]
    c = next(c for c in db.c["cases"] if c.get("RcaScope") == "없음")
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    assert not [b for b in dlg.body_box.findChildren(QPushButton) if b.property("tool")]
    assert any(x.text().startswith("사내 분석 대상이 ‘없음’") for x in dlg.body_box.findChildren(QLabel))


def test_readonly(env):
    db = env["db"]
    cid, w = _case(db, "change")
    dlg = UC.CaseDialog(db, None, cid, tab="cause")
    box = dlg.ws_boxes[w["id"]]
    assert all(not b.isEnabled() for b in dlg.body_box.findChildren(QPushButton) if b.property("tool"))
    assert all(b.isHidden() for b in box.findChildren(QPushButton) if b.text() in ("✕", "+ 사람", "→ 발생 원인에 추가"))
    assert not [b for b in box.findChildren(QPushButton) if b.text() == "삭제"]
    assert all(e.isReadOnly() for e in box.findChildren(QLineEdit))
    assert not dlg.ana_add("5why") and not dlg.ana_set(w["id"], "items.0.item", "x") and not dlg.ana_del(w["id"])


def test_refused_save_keeps_file(env, monkeypatch):
    db, data = env["db"], env["data"]
    cid, w = _case(db, "eta")
    before, mem = _rec(data, "cases", cid), copy.deepcopy(db.by_id("cases", cid))
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    monkeypatch.setattr(env["writer"], "sync", lambda payload: {"results": [{"ok": False, "message": "다른 사람이 먼저 고쳤습니다"} for _ in payload]})
    _btn(dlg.ws_boxes[w["id"]], "+ 방어 단계").click()
    assert env["boxes"][-1][:2] == ("warning", "저장하지 못했습니다")
    assert _rec(data, "cases", cid) == before and db.by_id("cases", cid) == mem


def test_click_next_cell_keeps_focus(env):
    """워크시트 칸에 쓰고 다음 칸을 누르면 저장되고, 다시 그린 뒤에도 다음 칸에 포커스 · 쓰던 글 (RCA 창의 다른 칸과 같음)."""
    db, data = env["db"], env["data"]
    cid, w = _case(db, "5why")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    _show(dlg)
    aid = w["id"]
    a, b = _w(dlg, aid, "occ.0"), _w(dlg, aid, "occ.1")
    dlg.scroll.ensureWidgetVisible(a)
    _settle()
    _click(a)
    QTest.keyClicks(a, "AB")
    _click(b)
    QTest.keyClicks(QApplication.focusWidget(), "cd")
    _settle()
    x = next(x for x in _rec(data, "cases", cid)["Analyses"] if str(x["id"]) == aid)
    assert x["occ"][0].endswith("AB")
    assert QApplication.focusWidget() is _w(dlg, aid, "occ.1") and _w(dlg, aid, "occ.1").text().endswith("cd")
    q = [lb.text() for lb in dlg.ws_boxes[aid].findChildren(QLabel)]
    assert any(t.startswith("왜 「") and t.endswith("AB」인가?") for t in q)          # 다음 질문이 앞 답을 받음
    dlg.close()


def test_tree_delete_later_node(env):
    """가지 줄의 ✕ 는 그 줄 (아래 가지까지) — 첫 줄이 아닌 것도."""
    db = env["db"]
    cid, w = _case(db, "fta", ok=lambda w: len(w["body"]["tree"]) >= 3)
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    last = w["body"]["tree"][-1]
    tw = _twin(env)
    [b for b in dlg.ws_boxes[w["id"]].findChildren(QPushButton) if b.text() == "✕"][-1].click()
    _same(env, A.del_item(tw, cid, w["id"], "nodes", last["i"]))


def test_cell_redraw_waits_for_mouse_release(env, monkeypatch):
    """워크시트 칸을 벗어나며 저장해도, 다음 칸을 누르고 있는 동안은 다시 그리지 않음 (RCA 창의 다른 칸과 같음)."""
    db = env["db"]
    cid, w = _case(db, "5why")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    _show(dlg)
    aid = w["id"]
    calls = _count_sync(env)
    n, real = [], dlg.refresh
    monkeypatch.setattr(dlg, "refresh", lambda: n.append(1) or real())
    dlg.later.fn = dlg.refresh
    a, b = _w(dlg, aid, "occ.0"), _w(dlg, aid, "occ.1")
    dlg.scroll.ensureWidgetVisible(a)
    _settle()
    _click(a)
    QTest.keyClicks(a, "AB")
    QTest.mousePress(b, Qt.LeftButton, pos=b.rect().center())
    _settle()
    assert len(calls) == 1 and n == [] and _w(dlg, aid, "occ.1") is b
    QTest.mouseRelease(b, Qt.LeftButton, pos=b.rect().center())
    _settle()
    assert len(n) == 1 and QApplication.focusWidget() is _w(dlg, aid, "occ.1")
    dlg.close()


def test_no_save_while_drawing(env):
    db = env["db"]
    cid, w = _case(db, "eta")
    dlg = UC.CaseDialog(db, env["writer"], cid, tab="cause")
    calls = _count_sync(env)
    dlg._drawing = True
    assert not dlg.ana_set(w["id"], "pie", "7") and not dlg.ana_add("5why") and not dlg.ana_add_item(w["id"], "sf")
    assert calls == []


def _y(dlg, wid):
    return wid.mapTo(dlg.body_box, wid.rect().topLeft()).y()


def test_notes_below_tool_picker(env):
    """'아직 작성한 워크시트가 없습니다' 는 도구 고르기 아래, '분석 대상 없음' 은 분석 대상 칸 아래 (v6 causeHTML 순서)."""
    db = env["db"]
    c = next(c for c in db.c["cases"] if any(n.startswith("아직 작성한") for n in UC.C.body(db, c, "cause", False)["notes"]))
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    _show(dlg)
    note = next(x for x in dlg.body_box.findChildren(QLabel) if x.text().startswith("아직 작성한 워크시트가 없습니다"))
    tool = next(b for b in dlg.body_box.findChildren(QPushButton) if b.property("tool"))
    assert _y(dlg, note) > _y(dlg, tool)
    dlg.close()
    c = next(c for c in db.c["cases"] if c.get("RcaScope") == "없음")
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    _show(dlg)
    note = next(x for x in dlg.body_box.findChildren(QLabel) if x.text().startswith("사내 분석 대상이 ‘없음’"))
    assert _y(dlg, note) > _y(dlg, dlg.w["RcaScope"])
    dlg.close()
