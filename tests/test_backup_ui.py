"""설정 › 데이터 · 백업 탭 (6단계-사2a, offscreen, 실제 qis.db).

- 묶음 셋 (v6 srvPanel) · 단추 (지금 백업 · 백업 폴더 열기 · 복원 · 서버판 가져오기 — 나머지는 사2b 안내로 꺼 둠).
- 지금 백업: 파일이 생기고 기록은 그대로. 복원: 확인한 뒤 qis.db · 메모리 · 화면이 백업 내용으로, 지금 DB 는 restore_before_… 에.
- 복원 중 어디서 실패하든 qis.db · 메모리 (같은 Db) · 화면 모두 그대로이고 저장도 계속 됨.
- 거부 (DB 아님) · 취소 · 서버판 폴더 (원본 폴더는 바꾸지 않음 · 첨부 채움) · 보기 전용 · 매일 자동 백업.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis import backup as B
from qis.db import Store
from qis.paths import db_path
from qis.ui.main_window import AUTO_EVERY_MS, MainWindow
from qis.ui.pages import data_tab as DT
from qis.ui.pages import settings as US
from qis.write import Writer
from test_backup import MG, tree
from test_settings_ui import _hash, _load, _settings, put

TODAY = "2026-12-15"


@pytest.fixture
def env(tmp_path, qapp, monkeypatch):
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    asks = []
    monkeypatch.setattr(DT, "ASK", [lambda parent, title, text: asks.append((title, text)) or True])
    opened = []
    monkeypatch.setattr(DT, "OPEN", [lambda p: opened.append(Path(p))])
    data = _load(tmp_path, "기본")
    w = Writer(data, backup=False)
    store = Store(db_path(data))
    win = MainWindow(store, w, data_dir=data)
    yield {"data": data, "win": win, "writer": w, "store": store, "boxes": boxes, "asks": asks, "opened": opened, "tmp": tmp_path}
    win.close()
    w.close()
    store.close()


def pane(env) -> DT.DataPane:
    win = env["win"]
    win.go("data")
    page = win.stack.currentWidget()
    page.go_tab("backup")
    return page.pane


def test_groups_and_buttons(env):
    p = pane(env)
    page = env["win"].stack.currentWidget()
    assert page.title.text() == "<h2>데이터 · 백업</h2>" and not page.ctl
    from PySide6.QtWidgets import QLabel
    heads = [lb.text() for lb in p.findChildren(QLabel) if lb.text().startswith("<b>")]
    assert heads == ["<b>이 PC (QIS 프로그램)</b>", "<b>백업 · 변경 이력</b>", "<b>내보내기</b>"]
    on = {k: b.isEnabled() for k, b in p.btn.items()}
    assert on == {"folder": True, "backup": True, "bfolder": True, "restore": True, "server": True, "json": True, "audit": True,
                  "sql": True}
    assert p.btn["sql"].toolTip() == "" and p.btn["audit"].toolTip() == ""
    assert any("마지막 백업: 없음" in lb.text() for lb in p.findChildren(QLabel))
    p.btn["folder"].click()
    p.btn["bfolder"].click()
    assert env["opened"] == [env["data"], env["data"] / "backup"]


def test_backup_now(env):
    h0 = _hash(env["data"])
    p = pane(env)
    p.btn["backup"].click()
    kind, _, text = env["boxes"][-1]
    assert kind == "information" and text.startswith("백업했습니다.")
    files = list((env["data"] / "backup" / "db").glob("qis_*.sqlite"))
    assert len(files) == 1 and files[0].name in text
    assert B.records_text(files[0]) == B.records_text(env["writer"].db.conn)
    assert _hash(env["data"]) == h0
    from PySide6.QtWidgets import QLabel
    p = env["win"].stack.currentWidget().pane                     # 다시 그림 — 마지막 백업이 보임
    assert any(f"· {files[0].name}" in lb.text() for lb in p.findChildren(QLabel))


def test_backup_failure_tells(env, monkeypatch):
    p = pane(env)
    monkeypatch.setattr(B, "_integrity", lambda con: "손상 (시험)")
    p.btn["backup"].click()
    assert env["boxes"][-1][0] == "warning" and env["boxes"][-1][2].startswith("백업 실패:")


def _backup_then_change(env) -> tuple[Path, dict]:
    """백업을 하나 만든 뒤 설정 화면에서 회사 이름을 바꿈. 돌려줌: (백업 파일, 백업 때의 설정)."""
    win = env["win"]
    info = B.run(env["writer"], "manual")
    src = Path(info["dir"]) / "db" / info["db"]
    old = _settings(env["data"])
    win.go("data")
    page = win.stack.currentWidget()
    page.go_tab("general")
    put(page, "setS('company'", "백업 뒤 회사")
    assert _settings(env["data"])["company"] == "백업 뒤 회사" == win.db.settings["company"]
    return src, old


def test_restore(env, monkeypatch):
    win = env["win"]
    src, old = _backup_then_change(env)
    (env["data"] / "backup" / "files" / "ff").mkdir(parents=True)          # 백업 폴더에만 있는 첨부 → 채움
    (env["data"] / "backup" / "files" / "ff" / "ff1.json").write_text('{"id":"ff1"}', encoding="utf-8")
    db0, now_text = win.db, B.records_text(env["writer"].db.conn)
    picked = []
    monkeypatch.setattr(DT, "PICK_FILE", [lambda parent, title, folder, filt: picked.append((title, folder, filt)) or str(src)])
    p = pane(env)
    p.btn["restore"].click()
    assert picked == [("백업에서 복원", str(env["data"] / "backup" / "db"), "QIS 백업 DB (*.sqlite)")]
    title, text = env["asks"][-1]
    assert title == "QIS — 복원" and text.startswith(f"{src.name}\n기록: actions 12, cases 7, defects 41") and "restore_before_날짜" in text
    kind, _, msg = env["boxes"][-1]
    assert kind == "information" and msg.startswith("복원했습니다.\n\n이전 DB 보관: ")
    keep = Path(msg.split("이전 DB 보관: ")[1])
    assert (env["data"] / "files" / "ff" / "ff1.json").read_text(encoding="utf-8") == '{"id":"ff1"}'
    assert B.records_text(keep / "qis.db") == now_text                          # 지금 DB 는 보관 폴더에
    assert _settings(env["data"]) == old and win.db is not db0                  # qis.db · 메모리 모두 백업 내용
    assert win.db.settings["company"] == old.get("company", "") != "백업 뒤 회사"
    page = win.stack.currentWidget()
    assert isinstance(page, US.SettingsPage) and page.tab == "backup" and page.db is win.db     # 화면도 새로 (새 기록)
    assert all(getattr(win.stack.widget(i), "db", win.db) is win.db for i in win.index.values())
    page.go_tab("general")
    put(page, "setS('company'", "복원 뒤 회사")                               # 같은 Writer 로 새 qis.db 에 저장됨
    assert _settings(env["data"])["company"] == "복원 뒤 회사"


@pytest.mark.parametrize("where", ["stage", "replace", "reopen", "load"])
def test_restore_failure_keeps_everything(env, monkeypatch, where):
    win = env["win"]
    src, _ = _backup_then_change(env)
    db0, mem0, h0 = win.db, json.dumps(win.db.settings, sort_keys=True), _hash(env["data"])
    pages0 = {k: win.stack.widget(i) for k, i in win.index.items()}
    if where == "stage":
        monkeypatch.setattr(B, "copy_db", lambda s, d: Path(d).write_bytes(b"half"))
    if where == "replace":
        real = os.replace
        monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("시험")) if str(a).endswith(".restoring") else real(a, b))
    if where == "reopen":
        n = {"i": 0}
        real_reopen = Writer.reopen

        def reopen(self):
            n["i"] += 1
            if n["i"] == 1:
                self.close()
                raise RuntimeError("다시 열기 실패 (시험)")
            real_reopen(self)
        monkeypatch.setattr(Writer, "reopen", reopen)
    if where == "load":
        monkeypatch.setattr(win, "_load_db", lambda: (_ for _ in ()).throw(ValueError("읽기 실패 (시험)")))
    monkeypatch.setattr(DT, "PICK_FILE", [lambda *a: str(src)])
    p = pane(env)
    pages0["data"] = win.stack.currentWidget()
    p.btn["restore"].click()
    kind, _, msg = env["boxes"][-1]
    assert kind == "warning" and msg.startswith("하지 못했습니다:")
    assert _hash(env["data"]) == h0 and _settings(env["data"])["company"] == "백업 뒤 회사"
    assert win.db is db0 and json.dumps(win.db.settings, sort_keys=True) == mem0
    assert {k: win.stack.widget(i) for k, i in win.index.items()} == pages0          # 화면도 그대로
    assert not (env["data"] / "qis.db.restoring").exists()
    assert not [x for x in env["data"].iterdir() if x.name.startswith("restore_before_")]
    page = win.stack.currentWidget()
    page.go_tab("general")
    put(page, "setS('company'", "실패 뒤 회사")                                # 다시 열려 저장됨
    assert _settings(env["data"])["company"] == "실패 뒤 회사"


def test_restore_refused_or_cancelled(env, monkeypatch):
    h0 = _hash(env["data"])
    bad = env["tmp"] / "bad.sqlite"
    bad.write_bytes(b"x" * 5000)
    pick = [str(bad)]
    monkeypatch.setattr(DT, "PICK_FILE", [lambda *a: pick[0]])
    p = pane(env)
    p.btn["restore"].click()
    assert env["boxes"][-1][0] == "warning" and env["boxes"][-1][2].startswith("복원할 수 없습니다: QIS 백업 DB가 아닙니다")
    assert not env["asks"]
    src = Path(B.run(env["writer"], "manual")["dir"]) / "db"
    pick[0] = str(next(src.glob("qis_*.sqlite")))
    monkeypatch.setattr(DT, "ASK", [lambda *a: False])
    n = len(env["boxes"])
    p.btn["restore"].click()
    pick[0] = ""
    p.btn["restore"].click()
    assert len(env["boxes"]) == n and _hash(env["data"]) == h0
    assert not [x for x in env["data"].iterdir() if x.name.startswith("restore_before_")]


def test_import_server_folder(env, monkeypatch):
    win = env["win"]
    srv = env["tmp"] / "server"
    MG.make(srv / "data", "extra")
    (srv / "data" / "files" / "zz").mkdir(parents=True)
    (srv / "data" / "files" / "zz" / "zz1.json").write_text('{"id":"zz1"}', encoding="utf-8")
    t0 = tree(srv)
    h0 = _hash(env["data"])
    pick = [str(env["tmp"] / "empty")]
    (env["tmp"] / "empty").mkdir()
    monkeypatch.setattr(DT, "PICK_DIR", [lambda *a: pick[0]])
    p = pane(env)
    p.btn["server"].click()
    assert env["boxes"][-1][2].startswith("이 폴더에서 qis.db 를 찾지 못했습니다")
    pick[0] = str(env["data"])
    p.btn["server"].click()
    assert env["boxes"][-1][2] == "지금 쓰고 있는 데이터 폴더입니다" and _hash(env["data"]) == h0
    pick[0] = str(srv)
    p.btn["server"].click()
    title, text = env["asks"][-1]
    assert title == "QIS — 서버판 데이터 가져오기" and text.startswith(f"{srv / 'data' / 'qis.db'}\n기록: defects 6, doc 2")
    kind, _, msg = env["boxes"][-1]
    assert kind == "information" and msg.startswith("가져왔습니다: defects 6, doc 2, foo 1, issues 1") and "· 첨부 1개" in msg
    assert win.db.by_id("suppliers", "sx_new")["name"] == "새 협력사 <&>"
    assert (env["data"] / "files" / "zz" / "zz1.json").read_text(encoding="utf-8") == '{"id":"zz1"}'
    assert tree(srv) == t0                                                  # 원본 폴더는 그대로


def test_server_folder_refused(env, monkeypatch):
    srv = env["tmp"] / "old"
    MG.make(srv, "base")
    c = sqlite3.connect(str(srv / "qis.db"))
    c.execute("UPDATE meta SET v='3' WHERE k='schema'")
    c.commit()
    c.close()
    h0 = _hash(env["data"])
    monkeypatch.setattr(DT, "PICK_DIR", [lambda *a: str(srv)])
    pane(env).btn["server"].click()
    assert env["boxes"][-1][2].startswith("가져올 수 없습니다: 이 백업은 스키마 3") and _hash(env["data"]) == h0 and not env["asks"]


def test_readonly(env, qapp):
    data = env["data"]
    store = Store(db_path(data))
    try:
        win = MainWindow(store, None, "보기 전용 (시험)", data_dir=data)
        win.go("data")
        page = win.stack.currentWidget()
        page.go_tab("backup")
        p = page.pane
        keep = ("folder", "audit")                    # 데이터 폴더 열기 · 변경 이력 보기는 보기 전용에서도 됨 (읽기만)
        assert {k: b.isEnabled() for k, b in p.btn.items() if k not in keep} == {k: False for k in p.btn if k not in keep}
        assert p.btn["audit"].isEnabled()
        p.backup_now()
        p.restore()
        p.import_server()
        p.open_backup()
        assert not (data / "backup").exists() and not env["boxes"]
        with pytest.raises(B.RestoreError):
            win.swap_db(data / "qis.db")
        win.close()
    finally:
        store.close()


def test_auto_backup(env, monkeypatch):
    win = env["win"]
    assert win.auto_timer is None
    monkeypatch.setattr(B, "due", lambda w: False)
    assert win.auto_backup() is None and not (env["data"] / "backup").exists()
    monkeypatch.setattr(B, "due", lambda w: True)
    info = win.auto_backup()
    assert info["reason"] == "auto" and (env["data"] / "backup" / "db" / info["db"]).exists()
    monkeypatch.setattr(B, "_integrity", lambda con: "손상 (시험)")
    assert win.auto_backup() is None
    assert "손상 (시험)" in json.loads(env["writer"].db.get_meta("last_backup_error"))["error"]
    w2 = MainWindow(env["store"], env["writer"], data_dir=env["data"], auto_backup=True)
    assert w2.auto_timer.interval() == AUTO_EVERY_MS and w2.auto_timer.isActive()
    w2.auto_timer.stop()
    w2.close()
    shutil.rmtree(env["data"] / "backup")


def test_restore_page_failure_never_keeps_old_db(env, monkeypatch):
    """파일을 바꾼 뒤 화면 하나를 만들지 못해도 복원은 성공 — 그 화면은 오류 안내로, 옛 기록을 쥔 화면은 남지 않음, 저장은 새 기록으로만."""
    from qis.ui import main_window as MW
    win = env["win"]
    src, old = _backup_then_change(env)
    db0 = win.db
    old_pages = [win.stack.widget(i) for i in win.index.values()]
    real = MW.PAGES["kpi"]
    monkeypatch.setitem(MW.PAGES, "kpi", lambda s, w: (_ for _ in ()).throw(RuntimeError("그리기 실패 (시험)")))
    monkeypatch.setattr(DT, "PICK_FILE", [lambda *a: str(src)])
    pane(env).btn["restore"].click()
    kind, _, msg = env["boxes"][-1]
    assert kind == "information" and msg.startswith("복원했습니다. (화면 KPI 를 그리지 못함")
    assert win.db is not db0
    pages = {k: win.stack.widget(i) for k, i in win.index.items()}
    assert not set(pages.values()) & set(old_pages)
    assert isinstance(pages["kpi"], MW.Placeholder)
    assert all(p.db is win.db for k, p in pages.items() if k in MW.PAGES and k != "kpi")
    monkeypatch.setitem(MW.PAGES, "kpi", real)
    page = pages["data"]
    page.go_tab("general")
    put(page, "setS('dept'", "새 부서")
    s = _settings(env["data"])
    assert s["dept"] == "새 부서" and s.get("company", "") == old.get("company", "") != "백업 뒤 회사"   # 옛 설정이 쓰이지 않음


def test_restore_broken_goes_readonly(env, monkeypatch):
    """되돌린 뒤 DB 를 다시 열지 못하면 메모리는 그대로 두고 보기 전용으로 (닫힌 Writer 로 저장하지 않게)."""
    win = env["win"]
    src, _ = _backup_then_change(env)
    db0, mem0 = win.db, json.dumps(win.db.settings, sort_keys=True)
    monkeypatch.setattr(win, "_load_db", lambda: (_ for _ in ()).throw(ValueError("읽기 실패 (시험)")))
    n = {"i": 0}
    real_reopen = Writer.reopen

    def reopen(self):
        n["i"] += 1
        if n["i"] == 2:
            raise RuntimeError("다시 열기 실패 (시험)")
        real_reopen(self)
    monkeypatch.setattr(Writer, "reopen", reopen)
    monkeypatch.setattr(DT, "PICK_FILE", [lambda *a: str(src)])
    pane(env).btn["restore"].click()
    kind, _, msg = env["boxes"][-1]
    assert kind == "warning" and "다시 켜세요" in msg
    assert win.writer is None and "보기 전용" in win.readonly_reason and win.db is db0
    assert json.dumps(win.db.settings, sort_keys=True) == mem0
    page = win.stack.widget(win.index["data"])
    assert page.writer is None and page.ro
    assert _settings(env["data"])["company"] == "백업 뒤 회사"                 # qis.db 는 원래 것


def test_restore_back_fails_goes_readonly(env, monkeypatch):
    """복원도 되돌리기도 실패하면 ('되돌리지도 못했습니다') 보기 전용으로 — 메모리는 그대로, 닫힌 Writer 로 저장하지 않음."""
    win = env["win"]
    src, _ = _backup_then_change(env)
    db0 = win.db
    monkeypatch.setattr(win, "_load_db", lambda: (_ for _ in ()).throw(ValueError("읽기 실패 (시험)")))
    monkeypatch.setattr(B, "_back", lambda *a, **k: (_ for _ in ()).throw(OSError("되돌리기 실패 (시험)")))
    monkeypatch.setattr(DT, "PICK_FILE", [lambda *a: str(src)])
    pane(env).btn["restore"].click()
    kind, _, msg = env["boxes"][-1]
    assert kind == "warning" and "되돌리지도 못했습니다" in msg and "restore_before_" in msg
    assert win.writer is None and "보기 전용" in win.readonly_reason and win.db is db0
    page = win.stack.widget(win.index["data"])
    assert page.writer is None and page.ro and not pane(env).btn["restore"].isEnabled()
