"""SQLite 내보내기 (6단계-사2b) — qis/domain/sqlite_export.py · 설정 › 데이터 · 백업 'SQL로 조회 (QIS.sqlite)'.

- v6 골든 (tools/make_sqlite_golden.py — v6.1 buildSqlite 가 sql.js 로 만든 파일): 표 · 조회의 CREATE 글, 표마다 모든 줄 (값 · typeof),
  조회 결과가 같음. about 의 시각 · 판 번호만 뺌.
- 임시 파일에 다 만든 뒤 os.replace — 만들다 실패하면 고른 자리의 파일은 그대로, 임시 파일도 남지 않음.
- 읽기 전용이면 버튼이 꺼짐 (v6 exportSqlite 도 RO 면 하지 않음). qis.db 는 바뀌지 않음.
"""
from __future__ import annotations

import json
import math
import sqlite3
import sys
from pathlib import Path

import pytest

from qis import __version__
from qis.domain import sqlite_export as SE
from qis.domain.model import Db

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import make_sqlite_golden as MG  # noqa: E402

GOLD = json.loads((Path(__file__).parent / "golden" / "sqlite_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in GOLD["sets"]}


def _db(name) -> Db:
    return Db.from_records(SETS[name]["records"], today=GOLD["today"], now=GOLD["now"])


def _norm(o):
    """JSON 으로 적은 골든과 비교하려고 (튜플 → 목록)."""
    return json.loads(json.dumps(o, ensure_ascii=False))


@pytest.mark.parametrize("name", list(SETS))
def test_same_as_v6(tmp_path, name):
    db = _db(name)
    f = tmp_path / "QIS.sqlite"
    r = SE.export(db, f, "7.0.0", GOLD["now"])
    assert r["n"] == SETS[name]["n"]
    got = _norm(MG.dump(f))
    want = SETS[name]["out"]
    assert [m[:3] for m in got["master"]] == [m[:3] for m in want["master"]]
    for g, w in zip(got["master"], want["master"]):
        assert g[3] == w[3], g[1]                                   # CREATE 글이 같음
    assert list(got["tables"]) == list(want["tables"])
    for t in want["tables"]:
        assert got["tables"][t] == want["tables"][t], t
    assert got["views"] == want["views"]
    c = sqlite3.connect(str(f))
    about = dict(c.execute("SELECT key,value FROM about"))
    c.close()
    assert about["app_version"] == "7.0.0" and about["exported_at"] == GOLD["now"] and about["app"] == "QIS"
    assert not list(tmp_path.glob(".*tmp"))


def test_tool_records_match():
    base = MG.golden_data.make(seed=7, n_def=60, n_ncr=25, n_case=8)
    assert _norm(MG.enrich(base)) == SETS["기본"]["records"] and _norm(MG.empty(base)) == SETS["빈"]["records"]


def cols(create: str) -> list[str]:
    return [c.strip().split('" ')[0].strip('"') for c in create[create.index("(") + 1:-1].split(", ")]


def test_golden_has_edges():
    """골든이 이상한 경우를 실제로 담고 있는지 (열 이름 바꿈 · 숫자 이름 칸 · PRIMARY KEY 없음 · 로고 · 서명 뺌 · REAL · TEXT)."""
    w = SETS["기본"]["out"]
    sql = {m[1]: m[3] for m in w["master"]}
    assert '"a_b_c" REAL' in sql["suppliers"] and '"emoji__" TEXT' in sql["suppliers"] and '"한글_열" TEXT' in sql["suppliers"]
    sup = {r[0][1]: dict(zip(cols(sql["suppliers"]), r)) for r in w["tables"]["suppliers"]}
    assert sup["s2"]["obj"] == ["text", '{"10":[1,2.5,null],"b":1,"a":"글"}'] and sup["s2"]["big"] == ["real", 3000000000.0]
    assert [sup[k]["mix"][1] for k in ("s1", "s2", "s3", "s4", "s5")] == ["글", "3000000000.0", "5", "0.5", "1.0e-07"]
    assert sup["s2"]["x_phone"] == ["text", "010-4"] and sup["s1"]["x_phone"] == ["text", "02-111"]
    part = {r[0][1]: dict(zip(cols(sql["parts"]), r)) for r in w["tables"]["parts"]}
    assert part["P-FG"]["x_is_bom_product"] == ["real", 1.0]
    st = {r[0][1]: r[1] for r in w["tables"]["settings"]}
    assert st["bigS"] == ["text", "3000000000.0"] and st["negS"] == ["text", "-7"] and st["flag"] == ["text", "1"]
    assert "_private" not in sql["suppliers"] and '"id" TEXT PRIMARY KEY' in sql["suppliers"]
    assert "PRIMARY KEY" not in sql["reviews"]
    assert {r[0][1] for r in w["tables"]["settings"]} >= {"company", "fx", "2025"} and not {"logo", "signs"} & {r[0][1] for r in w["tables"]["settings"]}
    assert "v_monthly" in w["views"] and "v_monthly" not in SETS["빈"]["out"]["views"]


@pytest.mark.parametrize("v, want", [
    (0.1 + 0.2, "0.30000000000000004"), (1e-7, "1e-7"), (1e-6, "0.000001"), (1.5e-5, "0.000015"), (1e21, "1e+21"), (1e20, "100000000000000000000"),
    (123.456, "123.456"), (-2.5, "-2.5"), (5.0, "5"), (-0.0, "0"), (2 ** 53 + 2, "9007199254740994"), (1.2345e25, "1.2345e+25"), (3, "3"),
    (float("nan"), "NaN"), (float("inf"), "Infinity")])
def test_js_num(v, want):
    assert SE.js_num(v) == want


def test_js_json_and_sql_val():
    assert SE.js_json({"b": 1, "10": [1, 2.5, None, float("nan")], "2": "글\n\"", "a": {"x": True}}) == \
        '{"2":"글\\n\\"","10":[1,2.5,null,null],"b":1,"a":{"x":true}}'
    assert [SE.sql_val(v) for v in (None, "", True, False, 3, 3.0, 2 ** 31, -2 ** 31, 0.5, float("inf"), [1], "x")] == \
        [None, None, 1, 0, 3, 3, float(2 ** 31), -2 ** 31, 0.5, None, "[1]", "x"]
    assert isinstance(SE.sql_val(2 ** 31), float) and SE.sql_id('a-b"c😀한') == '"a_b_c__한"'


def test_failure_keeps_old_file(tmp_path, monkeypatch):
    f = tmp_path / "QIS.sqlite"
    f.write_bytes(b"old")
    db = _db("기본")
    monkeypatch.setattr(SE, "bom_ix", lambda db: (_ for _ in ()).throw(RuntimeError("시험")))
    with pytest.raises(RuntimeError):
        SE.export(db, f, "7", "now")
    assert f.read_bytes() == b"old" and sorted(p.name for p in tmp_path.iterdir()) == ["QIS.sqlite"]


def test_stale_tmp(tmp_path):
    """전에 꺼진 채 남은 임시 파일이 있어도 새로 만듦."""
    f = tmp_path / "QIS.sqlite"
    SE.export(_db("빈"), tmp_path / f".QIS.sqlite.{__import__('os').getpid()}.tmp", "7", "now")
    SE.export(_db("빈"), f, "7", "now")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["QIS.sqlite"]


def test_replaces_existing(tmp_path):
    f = tmp_path / "QIS.sqlite"
    f.write_bytes(b"old")
    r = SE.export(_db("빈"), f, "7", "now")
    assert r["size"] == f.stat().st_size and f.read_bytes()[:15] == b"SQLite format 3"
    assert SE.done_text("QIS.sqlite", {"n": {"defects": 1, "ncrs": 2, "parts": 3, "receipts": 4}, "size": 1572864}) == \
        "저장했습니다: QIS.sqlite — 불량 1 · NCR 2 · 부품 3 · 입고 4 (1.5MB)"
    assert not math.isnan(r["size"])


# ---------------------------------------------------------------- 화면
import hashlib  # noqa: E402

from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402
from test_write_golden import base_db  # noqa: E402

from qis.write import Writer  # noqa: E402


def dbhash(p: Path) -> str:
    """모든 표의 모든 줄 (WAL 포함)."""
    c = sqlite3.connect(str(p))
    tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    rows = [(t, sorted(map(repr, c.execute(f'SELECT * FROM "{t}"').fetchall()))) for t in tabs]
    c.close()
    return hashlib.sha1(repr(rows).encode()).hexdigest()


def full(tmp_path) -> Path:
    """기록이 있는 데이터 폴더 (첨부 하나 포함)."""
    data = tmp_path / "data"
    base_db(data)
    f = data / "files" / "ph" / "ph_old.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"id": "ph_old", "name": "예전.png", "data": "data:image/png;base64,QUJD"}, ensure_ascii=False,
                            separators=(",", ":")), encoding="utf-8")
    return data


@pytest.fixture
def win(tmp_path, qapp, monkeypatch):
    boxes = []
    for k in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, k, staticmethod(lambda parent, title, text, *a, k=k: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    data = full(tmp_path)
    w = Writer(data, backup=False)
    store = Store(db_path(data))
    m = MainWindow(store, w, data_dir=data)
    m.boxes, m.data = boxes, data
    yield m
    m.close()
    w.close()
    store.close()


def _pane(m):
    m.go("data")
    page = m.stack.currentWidget()
    page.go_tab("backup")
    return page.pane

from qis.db import Store  # noqa: E402
from qis.paths import db_path  # noqa: E402
from qis.ui.main_window import MainWindow  # noqa: E402
from qis.ui.pages import data_tab as DT  # noqa: E402


def test_ui_export(win, tmp_path, monkeypatch):
    p = _pane(win)
    assert p.btn["sql"].isEnabled() and p.btn["sql"].toolTip() == ""
    dest = tmp_path / "out" / "내보내기.sqlite"
    dest.parent.mkdir()
    asked = []
    monkeypatch.setattr(DT, "PICK_SAVE", [lambda *a: (asked.append(a), str(dest))[1]])
    h0 = dbhash(win.data / "qis.db")
    p.btn["sql"].click()
    assert asked and asked[0][2].endswith("QIS.sqlite")
    kind, _, msg = win.boxes[-1]
    assert kind == "information" and msg.startswith("저장했습니다: 내보내기.sqlite — 불량 5 · NCR 2 · 부품 1 · 입고 3 (")
    c = sqlite3.connect(str(dest))
    assert c.execute("SELECT COUNT(*) FROM defects").fetchone()[0] == len(win.db.defects) == 5
    assert c.execute("SELECT value FROM about WHERE key='app_version'").fetchone()[0] == __version__
    c.close()
    assert dbhash(win.data / "qis.db") == h0 and sorted(x.name for x in dest.parent.iterdir()) == ["내보내기.sqlite"]
    monkeypatch.setattr(DT, "PICK_SAVE", [lambda *a: ""])                # 취소 — 아무것도 하지 않음
    k = len(win.boxes)
    p.btn["sql"].click()
    assert len(win.boxes) == k


def test_ui_export_error(win, tmp_path, monkeypatch):
    p = _pane(win)
    monkeypatch.setattr(DT, "PICK_SAVE", [lambda *a: str(tmp_path / "없는 폴더" / "QIS.sqlite")])
    p.btn["sql"].click()
    assert win.boxes[-1][0] == "warning" and win.boxes[-1][2].startswith("SQLite 만들기 실패: ")


def test_ui_readonly(tmp_path, qapp):
    data = full(tmp_path)
    store = Store(db_path(data))
    try:
        m = MainWindow(store, None, "보기 전용 (시험)", data_dir=data)
        p = _pane(m)
        assert not p.btn["sql"].isEnabled()
        p.export_sqlite()
        m.close()
    finally:
        store.close()


@pytest.mark.parametrize("name", ["qis.db", "qis.db-wal", "qis.db-shm", "qis.db.restoring", "backup/db/x.sqlite", "files/QIS.sqlite", "QIS.sqlite"])
def test_ui_refuses_data_folder(win, monkeypatch, name):
    """데이터 폴더 안 (qis.db · -wal · -shm · .restoring · 백업 · 첨부 · 그 밖) 에는 만들지 않음 — 지금 DB 를 덮어쓰지 않게."""
    p = _pane(win)
    t = win.data / name
    t.parent.mkdir(parents=True, exist_ok=True)
    before = {x: x.read_bytes() for x in win.data.rglob("*") if x.is_file()}
    h0 = dbhash(win.data / "qis.db")
    monkeypatch.setattr(DT, "PICK_SAVE", [lambda *a: str(t)])
    p.btn["sql"].click()
    kind, _, msg = win.boxes[-1]
    assert kind == "warning" and "데이터 폴더" in msg
    assert dbhash(win.data / "qis.db") == h0 and {x: x.read_bytes() for x in win.data.rglob("*") if x.is_file()} == before
