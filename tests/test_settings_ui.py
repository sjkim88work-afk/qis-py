"""설정 화면 시험 (offscreen, 실제 qis.db) — 6단계-사1.

- 탭마다 줄 제목 · 설명 · 칸 값 · 고른 항목이 v6 골든과 같음 (묶음 셋).
- 골든의 바꾸기를 화면 칸으로 (글 칸: 고친 뒤 Enter · 여러 줄: 다른 칸으로 · 고르기: 고름) → qis.db 와 메모리의 설정이 골든과 JSON 글자까지 같고, 안내도 같음.
- 저장이 거부되면 qis.db · 메모리 모두 그대로, 칸은 예전 값으로. 숫자가 아니면 저장하지 않음.
- 보기 전용이면 모든 칸이 꺼지고 바꿔도 쓰지 않음. 메뉴 '설정 · 백업' 이 이 화면을 엶. 로고 · 서명 올리기는 6단계-사2b (꺼 둠 · 안내). '데이터 · 백업' 탭은 test_backup_ui.py.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from PySide6.QtWidgets import QComboBox, QDialog, QLineEdit, QMessageBox, QPushButton

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui import acts
from qis.ui.main_window import MainWindow
from qis.ui.pages import settings as US
from qis.write import Writer
from test_settings_golden import GOLD, SETS, moved, records, strict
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
    name = getattr(request, "param", "설정")
    data = _load(tmp_path, name)
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    yield {"name": name, "data": data, "db": db, "writer": w, "store": store, "boxes": boxes}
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
    return json.loads(row[0])


def _page(env, ro=False):
    return US.SettingsPage(env["db"], None if ro else env["writer"], "보기 전용 (시험)" if ro else "")


def _ctl_value(w):
    if isinstance(w, QLineEdit):
        return w.text()
    if isinstance(w, QComboBox):
        return w.currentData()
    return w.toPlainText()


def _ctls(nodes, out):
    for n in nodes:
        if isinstance(n, dict):
            on = n["a"].get("onchange")
            if on and n["a"].get("type") != "file":
                out.append((on, n["v"]))
            _ctls(n.get("k") or [], out)
    return out


@pytest.mark.parametrize("env", list(SETS), indirect=True)
def test_tabs_match_golden(env):
    p = _page(env)
    for tab in GOLD["tabs"]:
        p.nav_btns[tab].click()
        g = moved(next(v["view"] for v in SETS[env["name"]]["out"]["views"] if v["tab"] == tab))
        assert p.title.text() == f"<h2>{g['title']}</h2>" and p.nav_btns[tab].isChecked()
        assert p.view["groups"] == g["groups"]
        want = [c for gr in g["groups"] for r in gr["rows"] for c in _ctls(r["c"], [])]
        assert [(on, _ctl_value(p.ctl[on])) for on, _ in want] == want         # 칸마다 v6 과 같은 값 · 고른 항목
        assert all(w.isEnabled() for w in p.ctl.values())
        labels = [b for b in p.findChildren(QPushButton) if b.toolTip() == US.LATER]
        assert all(not b.isEnabled() for b in labels)


def _walk(nodes):
    for n in nodes:
        if isinstance(n, dict):
            yield n
            yield from _walk(n.get("k") or [])


def put(p: US.SettingsPage, on: str, value: str) -> None:
    """화면 칸에 값을 넣고 v6 change 처럼 알림."""
    on = next(k for k in p.ctl if on in k)
    w = p.ctl[on]
    if _ctl_value(w) == value:          # 골든은 같은 값이어도 change 를 보냄 (사람 손으로는 안 생김) — 그 칸의 할 일을 바로 부름
        node = next(n for g in p.view["groups"] for r in g["rows"] for n in _walk(r["c"]) if n["a"].get("onchange") == on)
        p.commit(node, value)
        return
    if isinstance(w, QLineEdit):
        w.setText(value)
        w.editingFinished.emit()
    elif isinstance(w, QComboBox):
        i = w.findData(value)
        w.setCurrentIndex(i)
        w.activated.emit(i)
    else:
        w.setPlainText(value)
        w.commit()


@pytest.mark.parametrize("env,i", [pytest.param(n, i, id=f"{n}-{i}") for n in SETS for i in range(len(GOLD["acts"]))], indirect=["env"])
def test_act_saves_golden_settings(env, i):
    g = SETS[env["name"]]["out"]["acts"][i]
    before, file0 = json.loads(json.dumps(env["db"].settings)), _settings(env["data"])
    p = _page(env)
    p.nav_btns[g["tab"]].click()
    toasts = []
    for t in g["typed"]:
        if t is None:
            assert p.find(g["steps"][0][0]) is None                 # v6 에도 없는 칸 (예: 원본 그대로면 사진 크기 칸 없음)
            continue
        p.note("")
        put(p, t[0], t[1])
        toasts += [x for x in p.status_msg.text().split(" · ") if x]
    assert toasts == g["toasts"]
    assert strict(env["db"].settings) == strict(g["settings"])
    if env["db"].settings != before:
        assert strict(_settings(env["data"])) == strict(g["settings"])                  # qis.db 에도 같은 설정
        assert p.saved_lb.text() == "✓ 저장됨"
    else:
        assert _settings(env["data"]) == file0
    assert not env["boxes"]


def _refuse(env, monkeypatch):
    w = env["writer"]
    monkeypatch.setattr(w, "sync", lambda changes: {"results": [{"coll": c["coll"], "id": c["id"], "ok": False, "message": "거부 (시험)"} for c in changes]})


def test_refused_save_keeps_file_memory_and_field(env, monkeypatch):
    h0 = _hash(env["data"])
    mem = json.dumps(env["db"].settings, sort_keys=True)
    _refuse(env, monkeypatch)
    p = _page(env)
    put(p, "setS('company'", "바꾼 회사")
    assert env["boxes"][-1][:2] == ("critical", "저장하지 못했습니다") and "거부 (시험)" in env["boxes"][-1][2]
    assert _hash(env["data"]) == h0 and json.dumps(env["db"].settings, sort_keys=True) == mem
    assert p.find("setS('company'").text() == env["db"].settings["company"]          # 칸도 예전 값으로
    p.nav_btns["sev"].click()
    put(p, "setImpact(", "1")
    assert _hash(env["data"]) == h0 and json.dumps(env["db"].settings, sort_keys=True) == mem


def test_bad_number_writes_nothing_and_restores(env):
    h0 = _hash(env["data"])
    p = _page(env)
    p.nav_btns["defect"].click()
    put(p, "setS('laborRate'", "abc")
    assert p.status_msg.text() == "숫자를 입력하세요 — 이전 값으로 되돌립니다" and _hash(env["data"]) == h0
    assert p.find("setS('laborRate'").text() == "12345.5"
    put(p, "setFx('USD'", "-3")
    assert p.status_msg.text() == "숫자를 입력하세요" and _hash(env["data"]) == h0


def test_same_value_does_not_save(env):
    p = _page(env)
    w = p.find("setS('company'")
    h0 = _hash(env["data"])
    w.editingFinished.emit()                                   # 그대로면 change 없음 (v6 과 같음)
    assert _hash(env["data"]) == h0


def test_readonly(env):
    h0 = _hash(env["data"])
    p = _page(env, ro=True)
    for tab in GOLD["tabs"]:
        p.nav_btns[tab].click()
        assert p.ctl and all(not w.isEnabled() for w in p.ctl.values())
    p.nav_btns["general"].click()
    node = next(n for g in p.view["groups"] for r in g["rows"] for n in r["c"] if n["a"].get("onchange", "").startswith("setS('company'"))
    assert p.commit(node, "바꿈") is False and _hash(env["data"]) == h0
    assert p.banner.isVisibleTo(p) and "보기 전용" in p.banner.text()


def test_backup_tab_note(env):
    p = _page(env)
    p.nav_btns["backup"].click()
    assert p.title.text() == "<h2>데이터 · 백업</h2>" and not p.ctl


@pytest.mark.parametrize("env", ["기본"], indirect=True)
def test_menu_opens_settings(env):
    assert "data" not in acts.NOT_YET
    win = MainWindow(env["store"], env["writer"])
    win.go("data")
    assert isinstance(win.stack.currentWidget(), US.SettingsPage)


def test_fields_take_only_html_values(env):
    """숫자 · 날짜 칸은 브라우저처럼 — '0x10' 은 숫자가 아님 (저장 안 함), 없는 날짜는 빈 칸으로 저장 (v6 에서 칸이 빈 값을 보냄)."""
    h0 = _hash(env["data"])
    p = _page(env)
    p.nav_btns["defect"].click()
    put(p, "setS('laborRate'", "0x10")
    assert p.status_msg.text() == "숫자를 입력하세요 — 이전 값으로 되돌립니다" and _hash(env["data"]) == h0
    put(p, "setS('fxDate'", "2026-02-30")
    assert env["db"].settings["fxDate"] == "" and _settings(env["data"])["fxDate"] == ""


def test_settings_save_also_writes_read_time_fixes(tmp_path, qapp):
    """v6 setS 는 lockSev 뒤 save() — 읽을 때 등급이 고정된 불량 (qis.db 에는 아직 sevLock 없음) 도 설정과 함께 qis.db 에 씀."""
    data = _load(tmp_path, "기본")
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    d = next(x["data"] for x in records("기본") if x["coll"] == "defects")
    d = {**d, "id": "d_lock", "status": "완료", "doneDate": TODAY}
    d.pop("sevLock", None)
    assert w0.sync([{"coll": "defects", "id": "d_lock", "data": d}])["results"][0]["ok"]
    w0.close()

    def stored(rid):
        c = sqlite3.connect(str(data / "qis.db"))
        row = c.execute("SELECT data FROM records WHERE coll='defects' AND id=?", (rid,)).fetchone()
        c.close()
        return json.loads(row[0])

    assert "sevLock" not in stored("d_lock")
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    try:
        db = Db.from_store(store, today=TODAY, lock=True)
        mem = next(x for x in db.c["defects"] if x["id"] == "d_lock")["sevLock"]       # 읽을 때 고정 (아직 저장 안 함)
        p = US.SettingsPage(db, w, "")
        put(p, "setS('company'", "묶음 시험 회사")
        assert _settings(data)["company"] == "묶음 시험 회사"
        assert stored("d_lock")["sevLock"] == mem and mem["at"] == TODAY
        assert next(x for x in db.c["defects"] if x["id"] == "d_lock") == stored("d_lock")
    finally:
        w.close()
        store.close()


def test_flash_even_when_nothing_changed(env):
    """v6 setFlash — 받아들인 값이면 바뀐 것이 없어도 '✓ 저장됨'. 거부한 값 (숫자 아님) 은 깜빡이지 않음."""
    p = _page(env)
    s0 = _settings(env["data"])
    put(p, "setS('company'", env["db"].settings["company"])          # (읽을 때 고친 기록은 v6 처럼 함께 저장될 수 있음)
    assert p.saved_lb.text() == "✓ 저장됨" and _settings(env["data"]) == s0
    p.saved_lb.setText("")
    h0 = _hash(env["data"])
    p.nav_btns["defect"].click()
    put(p, "setS('laborRate'", "abc")
    assert p.saved_lb.text() == "" and _hash(env["data"]) == h0
