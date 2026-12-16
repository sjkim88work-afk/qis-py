"""읽기 전용 공유본 (6단계-아) — qis/share.py · 설정 › 데이터 · 백업 '읽기 전용 공유'.

- 실은 v6.1 앱 HTML (qis/resources/v61_app.html) 의 sha256 = qis-desktop 6fe15b7 webbuild 결과 (골든에 v6 쪽에서 계산한 값).
- 거기서 만든 APP_SRC 의 sha256 = v6 이 크롬에서 만든 APP_SRC.
- v6 골든 (tools/make_share_golden.py — v6.1 makeShareFile 이 만든 파일): 같은 백업을 가져온 qis.db 로 만든 파일이 바이트까지 같음
  (기준정보 뺌 · 포함 둘 다), 파일 이름 · 알림도 같음.
- 묶은 프로그램 (PyInstaller) 자리: QIS.spec 의 datas 가 qis/resources 로 넣고, 묶음 안에서는 sys._MEIPASS/qis/resources 를 봄.
- 파일은 임시 파일 → os.replace: 실패하면 고른 자리의 파일 그대로, 임시 파일 남지 않음. qis.db 는 바뀌지 않음. 보기 전용이면 꺼짐.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import pytest
from test_import import _pane, dbhash, empty, full
from test_import import win as win  # noqa: F401

from qis import share as SH
from qis.db import Store
from qis.domain.model import Db
from qis.files import Files
from qis.paths import db_path
from qis.ui.main_window import MainWindow
from qis.ui.pages import data_tab as DT
from qis.write import Writer
from qis.write import importer as IM

ROOT = Path(__file__).resolve().parent.parent
GOLD = json.loads((Path(__file__).parent / "golden" / "share_v61.json").read_text(encoding="utf-8"))


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def test_vendored_app_is_v61():
    raw = (ROOT / "qis" / "resources" / "v61_app.html").read_bytes()
    assert _sha(raw) == SH.APP_SHA256 == GOLD["index_sha256"] and len(raw.decode("utf-8")) == GOLD["index_len"]
    assert "6fe15b7" in GOLD["source"] or "6fe15b7" in SH.SOURCE
    src = SH.app_src()
    assert _sha(src.encode()) == SH.APP_SRC_SHA256 == GOLD["app_src_sha256"] and len(src) == GOLD["app_src_len"]


def test_bad_or_missing_app(tmp_path):
    assert not SH.check_app(tmp_path / "없음.html")["ok"] and "찾지 못했습니다" in SH.check_app(tmp_path / "없음.html")["error"]
    f = tmp_path / "v61_app.html"
    f.write_bytes((ROOT / "qis" / "resources" / "v61_app.html").read_bytes() + b" ")
    r = SH.check_app(f)
    assert not r["ok"] and "v6.1 과 다릅니다" in r["error"]
    assert SH.check_app()["ok"]


def test_frozen_layout(tmp_path, monkeypatch):
    """묶은 프로그램: QIS.spec 의 datas 가 놓는 자리 = resource_path 가 보는 자리."""
    spec = (ROOT / "packaging" / "QIS.spec").read_text(encoding="utf-8")
    m = re.search(r'\(str\(ROOT / "qis" / "resources" / "v61_app\.html"\), "([^"]+)"\)', spec)
    assert m and m.group(1) == "qis/resources"
    dest = tmp_path / "_internal" / m.group(1)
    dest.mkdir(parents=True)
    shutil.copy2(ROOT / "qis" / "resources" / "v61_app.html", dest / "v61_app.html")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "_internal"), raising=False)
    assert SH.resource_path() == dest / "v61_app.html" and SH.check_app()["ok"]
    (dest / "v61_app.html").unlink()
    assert not SH.check_app()["ok"]


def _golden_db(tmp_path):
    data = empty(tmp_path)
    for p in (data / "files").rglob("*.json"):
        p.unlink()                                             # 가져오기 골든의 미리 있던 첨부는 쓰지 않음 (v6 쪽도 없음)
    w = Writer(data, backup=False)
    IM.import_backup(w, copy.deepcopy(GOLD["backup"]))
    w.close()
    st = Store(db_path(data))
    return data, st, Db.from_store(st, today=GOLD["today"], now=GOLD["now"])


@pytest.mark.parametrize("i", [0, 1])
def test_same_as_v6(tmp_path, i):
    g = GOLD["share"][i]
    data, st, db = _golden_db(tmp_path)
    try:
        db.settings["shareNoMaster"] = g["mode"]
        r = SH.build(db, SH.photos(st.con, Files(data)), version=GOLD["ver"], now=GOLD["now"])
        h = r["html"]
        a = h.index('<script id="qmsShare" type="application/json">') + len('<script id="qmsShare" type="application/json">')
        assert h[:h.index('<script id="qmsShare"')] == g["head"]
        assert h[a:h.index("</script>", a)] == g["data"]
        assert _sha(h.encode()) == g["sha256"] and len(h) == g["len"]                 # 바이트까지 같음
        assert SH.file_name(GOLD["today"]) == g["name"] and SH.done_text(r) == g["toasts"][-1]
        assert r["no_master"] == bool(g["mode"])
    finally:
        st.close()


def test_golden_has_edges():
    d0, d1 = (json.loads(g["data"]) for g in GOLD["share"])
    assert [p["id"] for p in d0["photos"]] == ["ph1", "doc1", "ph_old", "ph_dupname", "doc_txt"]          # 정보만 · 자리표시 · 깨진 첨부는 뺌
    assert "s_unused" not in {s["id"] for s in d0["db"]["suppliers"]} and "s_part" in {s["id"] for s in d0["db"]["suppliers"]}
    assert {"p_byid", "p_case"} <= {p["id"] for p in d0["db"]["parts"]} and "p_unused" not in {p["id"] for p in d0["db"]["parts"]}
    assert d0["db"]["bom"] == {"updatedAt": "", "fg": {}, "rows": []} and d1["db"]["bom"]["rows"]
    assert "s_unused" in {s["id"] for s in d1["db"]["suppliers"]} and "<" not in GOLD["share"][0]["data"]


def test_write_keeps_old_file_on_failure(tmp_path, monkeypatch):
    f = tmp_path / "QIS_읽기전용.html"
    f.write_bytes(b"old")
    monkeypatch.setattr(SH.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("시험")))
    with pytest.raises(OSError):
        SH.write(f, "새 내용")
    assert f.read_bytes() == b"old" and sorted(p.name for p in tmp_path.iterdir()) == [f.name]
    monkeypatch.undo()
    assert SH.write(f, "새 내용") == len("새 내용".encode()) and f.read_text(encoding="utf-8") == "새 내용"


def test_ui_share(win, tmp_path, monkeypatch):
    p = _pane(win)
    assert p.btn["share"].isEnabled() and p.btn["share"].toolTip() == ""
    dest = tmp_path / "out" / "공유.html"
    dest.parent.mkdir()
    asked = []
    monkeypatch.setattr(DT, "PICK_SAVE", [lambda *a: (asked.append(a), str(dest))[1]])
    h0 = dbhash(win.data / "qis.db")
    p.btn["share"].click()
    assert Path(asked[0][2]).name == SH.file_name(win.db.today)
    kind, _, msg = win.boxes[-1]
    assert kind == "information" and msg.startswith("읽기 전용 공유 파일 ") and "(기준정보 제외)" in msg and str(dest) in msg
    html = dest.read_text(encoding="utf-8")
    src = SH.app_src()
    i = html.index("</script>", html.index('<script id="qmsShare"'))
    assert html[:html.index('\n<script id="qmsShare"')] + html[i + len("</script>"):] == src        # 앱 원본 + 데이터 한 줄
    a = html.index('type="application/json">') + len('type="application/json">')
    data = json.loads(html[a:html.index("</script>", a)])
    assert data["meta"]["noMaster"] is True and len(data["db"]["defects"]) == len(win.db.defects) == 5
    assert dbhash(win.data / "qis.db") == h0 and sorted(x.name for x in dest.parent.iterdir()) == ["공유.html"]
    monkeypatch.setattr(DT, "PICK_SAVE", [lambda *a: ""])
    n = len(win.boxes)
    p.btn["share"].click()
    assert len(win.boxes) == n


def test_ui_share_error(win, tmp_path, monkeypatch):
    p = _pane(win)
    monkeypatch.setattr(DT, "PICK_SAVE", [lambda *a: str(tmp_path / "없는 폴더" / "a.html")])
    p.btn["share"].click()
    assert win.boxes[-1][0] == "warning" and win.boxes[-1][2].startswith("공유 파일을 만들지 못했습니다: ")
    monkeypatch.setattr(SH, "resource_path", lambda name=SH.APP_FILE: tmp_path / "없음.html")
    monkeypatch.setattr(DT, "PICK_SAVE", [lambda *a: str(tmp_path / "a.html")])
    p.btn["share"].click()
    assert "찾지 못했습니다" in win.boxes[-1][2] and not (tmp_path / "a.html").exists()


def test_ui_readonly(tmp_path, qapp):
    data = full(tmp_path)
    store = Store(db_path(data))
    try:
        m = MainWindow(store, None, "보기 전용 (시험)", data_dir=data)
        p = _pane(m)
        assert not p.btn["share"].isEnabled()
        p.export_share()
        m.close()
    finally:
        store.close()


@pytest.mark.parametrize("name", ["qis.db", "qis.db-wal", "backup/x.html", "files/a.html", "공유.html"])
def test_ui_refuses_data_folder(win, monkeypatch, name):
    p = _pane(win)
    t = win.data / name
    t.parent.mkdir(parents=True, exist_ok=True)
    before = {x: x.read_bytes() for x in win.data.rglob("*") if x.is_file()}
    monkeypatch.setattr(DT, "PICK_SAVE", [lambda *a: str(t)])
    p.btn["share"].click()
    assert win.boxes[-1][0] == "warning" and "데이터 폴더" in win.boxes[-1][2]
    assert {x: x.read_bytes() for x in win.data.rglob("*") if x.is_file()} == before
