"""읽을 때 '코드: 이름' 협력사 합치기 (v6 migrate) — 실제 qis.db 에서.

- 읽기만 해서는 qis.db 를 바꾸지 않음 (메모리에서만 합침).
- 다음 저장 때 v6 처럼 함께 저장: 합친 협력사는 지우고, 그 협력사를 가리키던 기록은 진짜 협력사로, 나눈 협력사는 코드 · 이름으로.
- 보기 전용 DB 는 아무것도 쓰지 않음.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox
from test_write_golden import base_db

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui.pages import defect_form as UD
from qis.write import Writer

TODAY = "2026-12-15"
RECS = [
    {"coll": "suppliers", "id": "a", "data": {"id": "a", "code": "DS100", "name": "대성"}},
    {"coll": "suppliers", "id": "b", "data": {"id": "b", "code": "", "name": "DS100: 대성정밀"}},
    {"coll": "suppliers", "id": "c", "data": {"id": "c", "name": "HI-2: 한일"}},
    {"coll": "parts", "id": "p1", "data": {"id": "p1", "partNo": "QP-1", "name": "부품", "supplierId": "b"}},
    {"coll": "defects", "id": "d1", "data": {"id": "d1", "date": "2026-12-01", "source": "공정", "partNo": "QP-1", "supplierId": "zz",
                                             "causeSupplierId": "b", "causePartNo": "QP-1", "qty": 1, "type": "치수"}},
]


def _dump(data):
    c = sqlite3.connect(str(data / "qis.db"))
    rows = c.execute("SELECT coll, id, deleted, data FROM records ORDER BY coll, id").fetchall()
    c.close()
    return {(k, i): (d, json.loads(x)) for k, i, d, x in rows}


def _hash(data) -> str:
    c = sqlite3.connect(str(data / "qis.db"))
    rows = c.execute("SELECT coll, id, rev, deleted, data FROM records ORDER BY coll, id").fetchall()
    n = c.execute("SELECT COUNT(*) FROM record_versions").fetchone()[0]
    c.close()
    return hashlib.sha1(repr((rows, n)).encode()).hexdigest()


@pytest.fixture
def env(tmp_path, qapp, monkeypatch):
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    data = tmp_path / "data"
    base_db(data)
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    assert all(x.get("ok") for x in w0.sync(RECS)["results"])
    w0.close()
    return data


def test_read_merges_in_memory_only(env):
    h0 = _hash(env)
    store = Store(db_path(env))
    db = Db.from_store(store, today=TODAY, lock=False)
    store.close()
    assert [(s["id"], s.get("code"), s.get("name")) for s in db.c["suppliers"] if s["id"] in "abc"] == [("a", "DS100", "대성"), ("c", "HI-2", "한일")]
    assert db.by_id("parts", "p1")["supplierId"] == "a"
    d = db.by_id("defects", "d1")
    assert d["supplierId"] == "a" and "causeSupplierId" not in d          # 예전 원인 협력사 칸도 바꾼 뒤 옮김 (v6 순서)
    assert db.read_drops == [("suppliers", "b")]
    assert _hash(env) == h0


@pytest.mark.parametrize("mode", ["warn", "enforce"])
def test_next_save_stores_merge(env, mode):
    w = Writer(env, rules_mode=mode, today=TODAY, backup=False)
    store = Store(db_path(env))
    db = Db.from_store(store, today=TODAY)
    f = UD.DefectForm(db, w, None)
    f._set("partNo", "QP-1")
    f._set("type", "치수")
    f._set("qty", "1")
    assert f.save()
    got = _dump(env)
    assert got[("suppliers", "b")][0] == 1                                     # 합친 협력사는 지움
    assert got[("suppliers", "c")][1]["code"] == "HI-2" and got[("suppliers", "c")][1]["name"] == "한일"
    assert got[("parts", "p1")][1]["supplierId"] == "a"
    assert got[("defects", "d1")][1]["supplierId"] == "a" and "causeSupplierId" not in got[("defects", "d1")][1]
    assert got[("defects", f.saved_id)][1]["supplierId"] == "a"
    assert "b" not in db.stored["suppliers"] and [s["id"] for s in db.c["suppliers"] if s["id"] in "abc"] == ["a", "c"]
    h = _hash(env)
    f2 = UD.DefectForm(db, w, None)                                              # 다음 저장에는 다시 보내지 않음
    assert not any(k == "suppliers" for k, _i, _d in UD.F.changed(db))
    f2.close()
    w.close()
    store.close()
    s2 = Store(db_path(env))
    db2 = Db.from_store(s2, today=TODAY)
    s2.close()
    assert db2.read_drops == [] and _hash(env) == h


def test_readonly_writes_nothing(env):
    h0 = _hash(env)
    store = Store(db_path(env))
    db = Db.from_store(store, today=TODAY, lock=False)
    f = UD.DefectForm(db, None, None)
    f._set("partNo", "QP-1")
    assert not f.save()
    store.close()
    assert _hash(env) == h0
