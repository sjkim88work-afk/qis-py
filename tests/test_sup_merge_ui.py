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


class _Refuse:
    """Writer 감싸기 — 정한 기록 (coll, id) 은 쓰지 않고 거부한 것처럼 돌려줌 (규칙 거부 · 잠김 등)."""

    def __init__(self, w, refuse):
        self.w, self.refuse = w, set(refuse)

    def sync(self, payload):
        keep = [p for p in payload if (p["coll"], p["id"]) not in self.refuse]
        res = self.w.sync(keep) if keep else {"results": []}
        it = iter(res["results"])
        return {**res, "results": [next(it) if (p["coll"], p["id"]) not in self.refuse else {"ok": False, "message": "거부"} for p in payload]}

    def __getattr__(self, k):
        return getattr(self.w, k)


def test_merged_supplier_kept_until_all_pointing_records_saved(env):
    """검토 (6단계-자): 합친 협력사를 가리키던 기록 (부품 p1) 이 거부되면 협력사 b 를 지우지 않고 다음 저장 때 다시.
    (전에는 b 를 지우고 p1 은 저장된 그대로 'b' 를 가리킨 채 남음.)"""
    w = Writer(env, rules_mode="off", today=TODAY, backup=False)
    store = Store(db_path(env))
    db = Db.from_store(store, today=TODAY)
    f = UD.DefectForm(db, _Refuse(w, {("parts", "p1")}), None)
    f._set("partNo", "QP-1")
    f._set("type", "치수")
    f._set("qty", "1")
    assert f.save()                                                            # 고친 불량은 저장됨 (p1 거부는 알림)
    got = _dump(env)
    assert got[("parts", "p1")][1]["supplierId"] == "b"
    assert got[("suppliers", "b")][0] == 0                                     # b 는 남음 — 가리키는 기록이 있으니
    assert got[("defects", "d1")][1]["supplierId"] == "a"                      # 다른 기록은 옮겨 저장
    assert "b" in db.stored["suppliers"] and ("suppliers", "b", None) in UD.F.changed(db)   # 다음 저장 때 다시
    f2 = UD.DefectForm(db, w, None)                                            # 다음 저장 (거부 없음): p1 을 옮기고 b 를 지움
    f2._set("partNo", "QP-1")
    f2._set("type", "치수")
    f2._set("qty", "2")
    assert f2.save()
    got = _dump(env)
    assert got[("parts", "p1")][1]["supplierId"] == "a" and got[("suppliers", "b")][0] == 1
    assert "b" not in db.stored["suppliers"] and not UD.F.changed(db)
    w.close()
    store.close()


def test_merged_supplier_drop_refused_is_retried(env):
    """협력사 지우기 자체가 거부되면 메모리 · qis.db 모두 그대로 두고 다음 저장 때 다시 보냄."""
    w = Writer(env, rules_mode="off", today=TODAY, backup=False)
    store = Store(db_path(env))
    db = Db.from_store(store, today=TODAY)
    f = UD.DefectForm(db, _Refuse(w, {("suppliers", "b")}), None)
    f._set("partNo", "QP-1")
    f._set("type", "치수")
    f._set("qty", "1")
    assert f.save()
    got = _dump(env)
    assert got[("suppliers", "b")][0] == 0 and got[("parts", "p1")][1]["supplierId"] == "a"
    assert [c for c in UD.F.changed(db)] == [("suppliers", "b", None)]
    w.close()
    store.close()
