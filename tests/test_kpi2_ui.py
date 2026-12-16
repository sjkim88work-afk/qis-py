"""KPI 추가 · 수정 · 삭제 · 예시 화면 시험 (offscreen, 실제 qis.db) — 6단계-바2.

- 'KPI 추가' · 숨긴 KPI 이름 · 그림의 '수정' · 줄마다 '수정' → 창 (제목 · 칸 · 값이 v6 골든과 같음 · 주기를 바꾸면 달 칸 ↔ 분기 칸).
- 창에 골든과 같은 값을 넣고 '저장' → qis.db 와 메모리의 settings.kpi 가 v6 골든과 같음 (다른 설정 칸은 그대로), 안내 · 고른 KPI.
- 이름이 없으면 경고만 (qis.db 그대로). '삭제' · '설정표 예시 넣기' — 묻고, 취소하면 qis.db 그대로.
- 저장이 거부되면 qis.db · 메모리 모두 그대로 (창은 열린 채). 보기 전용이면 쓰는 단추가 없고, 불러도 아무것도 하지 않음.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton

from qis.db import Store
from qis.domain import Db
from qis.domain import kpi as K
from qis.paths import db_path
from qis.ui.pages import issue_form as UI
from qis.ui import undo as UN
from qis.ui.pages import kpi as UK
from qis.write import Writer
from test_kpi2_golden import GOLD, SETS, form_out, ids_of, records, strict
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
    boxes, asks, answers = [], [], []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    UI.UI_ASK["confirm"] = lambda title, body: asks.append((title, body)) or (answers.pop(0) if answers else True)
    name = getattr(request, "param", "설정")
    data = _load(tmp_path, name)
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    yield {"name": name, "data": data, "db": db, "writer": w, "store": store, "boxes": boxes, "asks": asks, "answers": answers}
    UI.UI_ASK.clear()
    UK.UI_DLG.clear()
    w.close()
    store.close()


def _hash(data) -> str:
    c = sqlite3.connect(str(data / "qis.db"))
    rows = c.execute("SELECT coll, id, rev, data FROM records ORDER BY coll, id").fetchall()
    n = c.execute("SELECT COUNT(*) FROM record_versions").fetchone()[0]
    c.close()
    return hashlib.sha1(repr((rows, n)).encode()).hexdigest()


def _settings(data) -> dict:
    c = sqlite3.connect(str(data / "qis.db"))
    row = c.execute("SELECT data FROM records WHERE coll='doc' AND id='settings'").fetchone()
    c.close()
    return json.loads(row[0]) if row else {}


def _page(env, ids=None, ro=False):
    p = UK.KpiPage(env["db"], None if ro else env["writer"], "보기 전용 (시험)" if ro else "")
    p.ids = ids
    return p


def dlg_out(d: UK.KpiEditDialog) -> dict:
    """창에 보이는 칸 · 값을 edit_form 모양으로 다시 모음 (form_out 으로 골든과 견줌)."""
    fm = dict(d.fm)
    vals = {k: e.text() for k, e in d.ed.items()}
    vals.update({k: c.currentData() for k, c in d.cb.items()})
    vals["hide"] = bool(d.hide_box and d.hide_box.isChecked())
    fm["vals"] = vals
    fm["can_del"] = d.b_del is not None
    return fm


def fill(d: UK.KpiEditDialog, g: dict) -> None:
    """골든이 브라우저에 넣은 값 그대로 (고르는 칸 · 숫자 · 글 · 숨김)."""
    for k in ("group", "period", "dir", "agg"):
        if k in g["vals"]:
            c = d.cb[k]
            c.setCurrentIndex(c.findData(g["vals"][k]))
    for k, v in g["typed"]:
        if k == "hide":
            d.hide_box.setChecked(bool(v))
        else:
            d.ed[k].setText(v)


def open_and(p, key, fn):
    """창을 열고 (exec 전에) fn(창) — 창을 돌려줌."""
    UK.UI_DLG["edit"] = fn
    return p.open_edit(key)


def _saves(name):
    return [pytest.param(name, i, id=f"{name}-{i}") for i in range(len(SETS[name]["out"]["saves"]))]


ALL_SAVES = [c for n in SETS for c in _saves(n)]


@pytest.mark.parametrize("env,i", [pytest.param(c.values[0], c.values[1], id=c.id) for c in ALL_SAVES], indirect=["env"])
def test_save_writes_golden_kpi(env, i):
    name = env["name"]
    g = SETS[name]["out"]["saves"][i]
    h0 = _hash(env["data"])
    before = json.loads(json.dumps(env["db"].settings))      # 메모리의 설정 (읽을 때 채운 기본값 포함 — v6 도 이것을 통째로 저장)
    p = _page(env, ids_of(g["uids"]))
    p.year = g["y"]
    p.refresh()
    seen = {}

    def act(d):
        assert form_out(dlg_out(d)) == form_out(K.edit_form(env["db"], g["key"], g["y"]))
        fill(d, g)
        if d.mbox is not None:
            seen["shown"] = ["none" if not d.mbox.isVisibleTo(d) else "", "none" if not d.qbox.isVisibleTo(d) else ""]
        d.b_save.click()
    d = open_and(p, g["key"], act)
    if d.mbox is not None:
        assert seen["shown"] == g["shown"]                          # v6 kpiPerSw 와 같은 칸이 보임
    if not g["closed"]:                                             # 이름 없음 — 경고만
        assert env["boxes"][-1] == ("warning", "확인하세요", g["toasts"][0]) and not d.saved
        assert _hash(env["data"]) == h0
        return
    assert d.saved and p.status_msg.text() == g["toasts"][0] and p.sel == g["sel"]
    assert p.view == K.view(env["db"], g["y"], g["sel"])                # 숨긴 KPI 를 골랐으면 v6 처럼 다른 KPI 를 보임
    after = _settings(env["data"])
    assert strict(after["kpi"]) == strict(g["kpi"]) and strict(env["db"].settings["kpi"]) == strict(g["kpi"])
    assert {k: v for k, v in after.items() if k != "kpi"} == {k: v for k, v in before.items() if k != "kpi"}
    assert not env["boxes"]


def test_add_button_hidden_link_chart_and_row_buttons_open_dialog(env):
    p = _page(env)
    keys = []
    UK.UI_DLG["edit"] = lambda d: keys.append(d.key)
    p.btn_add.click()
    assert keys == [None]
    hid = p.view["hid"]
    assert hid and "<a href=" in p.help.text()
    p.help.linkActivated.emit(hid[0][1])
    assert keys[-1] == hid[0][1]
    p.chart_edit.click()
    assert keys[-1] == p.view["sel"]
    t = p.table
    for r in range(t.rowCount()):
        b = t.cellWidget(r, 21)
        assert isinstance(b, QPushButton) and b.text() == "수정"
        b.click()
        assert keys[-1] == t.item(r, 1).data(UK.ID_ROLE)


def test_period_switch_toggles_month_and_quarter(env):
    p = _page(env)

    def act(d):
        assert d.mbox.isVisibleTo(d) and not d.qbox.isVisibleTo(d)
        d.cb["period"].setCurrentIndex(d.cb["period"].findData("q"))
        assert not d.mbox.isVisibleTo(d) and d.qbox.isVisibleTo(d)
        d.cb["period"].setCurrentIndex(d.cb["period"].findData("mc"))
        assert d.mbox.isVisibleTo(d) and not d.qbox.isVisibleTo(d)
    open_and(p, None, act)


@pytest.mark.parametrize("env", ["설정"], indirect=True)
@pytest.mark.parametrize("j", range(5))
def test_delete(env, j):
    g = SETS["설정"]["out"]["dels"][j]
    h0 = _hash(env["data"])
    before = json.loads(json.dumps(env["db"].settings))      # 메모리의 설정 (읽을 때 채운 기본값 포함 — v6 도 이것을 통째로 저장)
    env["answers"].append(g["ans"])
    p = _page(env)
    fm = K.edit_form(env["db"], g["id"], p.year)
    if fm is None or not fm["can_del"]:                             # 자동 KPI · 없는 KPI — 삭제 단추가 없음
        d = open_and(p, g["id"], lambda d: None)
        assert (d is None or d.b_del is None) and g["asks"] == [] and _hash(env["data"]) == h0
        return
    d = open_and(p, g["id"], lambda d: d.b_del.click())
    assert [[t, b] for t, b in env["asks"]] == [a[:2] for a in g["asks"]]
    if not g["ans"]:
        assert not d.saved and _hash(env["data"]) == h0
        return
    assert d.deleted and p.status_msg.text() == g["toasts"][0]
    ids = [p.table.item(r, 1).data(UK.ID_ROLE) for r in range(p.table.rowCount())]
    assert g["id"] not in ids and p.view == K.view(env["db"], p.year, p.sel)     # 다시 그림
    after = _settings(env["data"])
    assert strict(after["kpi"]) == strict(g["kpi"]) and strict(env["db"].settings["kpi"]) == strict(g["kpi"])
    assert {k: v for k, v in after.items() if k != "kpi"} == {k: v for k, v in before.items() if k != "kpi"}


@pytest.mark.parametrize("env", ["기본", "설정", "이상1", "이상2"], indirect=True)
def test_preset(env):
    name = env["name"]
    for g in SETS[name]["out"]["presets"]:
        h0 = _hash(env["data"])
        env["answers"].append(g["ans"])
        env["asks"].clear()
        p = _page(env, ids_of(g["uids"]))
        before = json.loads(json.dumps(env["db"].settings))      # 메모리의 설정 (읽을 때 채운 기본값 포함 — v6 도 이것을 통째로 저장)
        assert p.preset() is g["ans"]
        assert [[t, b] for t, b in env["asks"]] == [a[:2] for a in g["asks"]]
        if not g["ans"]:
            assert _hash(env["data"]) == h0
            continue
        after = _settings(env["data"])
        assert strict(after["kpi"]) == strict(g["kpi"]) and strict(env["db"].settings["kpi"]) == strict(g["kpi"])
        assert {k: v for k, v in after.items() if k != "kpi"} == {k: v for k, v in before.items() if k != "kpi"}
        assert p.status_msg.text() == g["toasts"][0] and not p.btn_preset.isVisibleTo(p)   # 가중치가 생겨 예시 단추가 사라짐
        u = UN.LAST[0]                                              # v6 offerUndo — 10초 안에 되돌리기 (검토 6단계-자)
        assert u.msg == "KPI 설정표 예시를 넣었습니다"
        s0 = _settings(env["data"])
        assert u.run() == (True, "")
        back = _settings(env["data"])
        assert back != s0 and back == before                       # 넣기 전 설정으로 (v6 처럼 읽을 때 채운 기본값을 포함한 메모리의 설정)
        assert env["db"].settings == before
        return                                                      # 넣은 뒤에는 같은 DB 로 다음 경우를 볼 수 없음


@pytest.mark.parametrize("env", ["기본"], indirect=True)
def test_preset_button_visible_and_enabled(env):
    p = _page(env)
    assert p.btn_preset.isVisibleTo(p) and p.btn_preset.isEnabled() and p.btn_add.isEnabled()


def _refuse(env, monkeypatch):
    w = env["writer"]
    monkeypatch.setattr(w, "sync", lambda changes: {"results": [{"coll": c["coll"], "id": c["id"], "ok": False, "message": "거부 (시험)"} for c in changes]})


def test_refused_save_keeps_file_and_memory(env, monkeypatch):
    g = SETS["설정"]["out"]["saves"][3]                                  # c_b 고치기
    h0 = _hash(env["data"])
    mem = json.dumps(env["db"].settings, sort_keys=True)
    _refuse(env, monkeypatch)
    p = _page(env)

    def act(d):
        fill(d, g)
        assert d.save() is False
    d = open_and(p, g["key"], act)
    assert not d.saved and env["boxes"][-1][:2] == ("critical", "저장하지 못했습니다") and "거부 (시험)" in env["boxes"][-1][2]
    assert _hash(env["data"]) == h0 and json.dumps(env["db"].settings, sort_keys=True) == mem


def test_refused_delete_and_preset_keep_file_and_memory(env, monkeypatch):
    h0 = _hash(env["data"])
    mem = json.dumps(env["db"].settings, sort_keys=True)
    _refuse(env, monkeypatch)
    p = _page(env, ids_of(["mxoh0o000hr6qm0"]))
    d = open_and(p, "c_a", lambda d: d.delete())
    assert not d.saved and env["boxes"][-1][:2] == ("critical", "저장하지 못했습니다")
    assert p.preset() is False and env["boxes"][-1][:2] == ("critical", "저장하지 못했습니다")
    assert _hash(env["data"]) == h0 and json.dumps(env["db"].settings, sort_keys=True) == mem


def test_cancel_writes_nothing(env):
    h0 = _hash(env["data"])
    p = _page(env)
    d = open_and(p, "c_b", lambda d: (d.ed["name"].setText("바꿈"), d.reject()))
    assert not d.saved and _hash(env["data"]) == h0


def test_readonly(env):
    h0 = _hash(env["data"])
    p = _page(env, ro=True)
    assert not p.btn_add.isVisibleTo(p) and not p.btn_preset.isVisibleTo(p) and not p.chart_edit.isVisibleTo(p)
    assert all(p.table.cellWidget(r, 21) is None for r in range(p.table.rowCount()))
    assert "<a " not in p.help.text()
    UK.UI_DLG["edit"] = lambda d: pytest.fail("보기 전용인데 창이 열림")
    assert p.open_edit("c_b") is None and p.open_edit(None) is None and p.preset() is False
    assert _hash(env["data"]) == h0 and not env["asks"]


def test_number_fields_take_only_html_numbers(env):
    """숫자 칸은 브라우저의 type=number 처럼 — '0x10' · '+3' · '5.' 은 빈 칸 (v6 에서는 칸이 그런 값을 받지 않음)."""
    p = _page(env)

    def act(d):
        d.ed["target"].setText("0x10")
        d.ed["weight"].setText("+3")
        d.ed["m01"].setText("5.")
        d.ed["m02"].setText(" 7 ")
        d.b_save.click()
    open_and(p, "c_b", act)
    k = _settings(env["data"])["kpi"]
    assert "c_b" not in k["targets"]["2026"] and k["meta"]["c_b"]["weight"] == 0
    assert "2026-01" not in k["vals"]["c_b"] and k["vals"]["c_b"]["2026-02"] == 7


def test_custom_without_id_has_no_edit_button(qapp):
    """번호 (id) 없는 직접 입력 KPI (망가진 기록) — 줄의 '수정' 이 없음 (v6 은 'undefined' 로 덮어씀 — 계획 문서의 다른 점)."""
    recs = records("설정")
    for r in recs:
        if r["coll"] == "doc" and r["id"] == "settings":
            r["data"] = {**r["data"], "kpi": {"custom": [{"name": "번호 없음", "unit": "건"}], "meta": {}, "targets": {}, "vals": {}}}
    db = Db.from_records(recs, today=TODAY)
    p = UK.KpiPage(db, object(), "")
    t = p.table
    rows = [r for r in range(t.rowCount()) if t.item(r, 1).data(UK.ID_ROLE) is None]
    assert rows and all(t.cellWidget(r, 21) is None for r in rows)
    assert all(isinstance(t.cellWidget(r, 21), QPushButton) for r in range(t.rowCount()) if r not in rows)
