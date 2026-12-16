"""남은 기능 골든 (6단계-자) — v6.1 과 같은지.

- 입고 줄의 '불량 등록' (v6 rcvDefect): 창에 채워지는 칸 값 · 연결된 입고 건, 칸을 넣고 저장한 불량 기록 · 안내 글.
- 읽을 때 '코드: 이름' 협력사 합치기 (v6 migrate): 남는 협력사 (id · 코드 · 이름) · 모든 기록의 협력사 칸 · 뺀 협력사.
골든: tests/golden/rest_v61.json (tools/make_rest_golden.py)
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import defect_form as F
from qis.domain.model import COLLS

G = json.loads((Path(__file__).parent / "golden" / "rest_v61.json").read_text(encoding="utf-8"))
RCV = G["out"]["rcv"]
MIG = G["out"]["mig"]


def _recs(sources=None) -> list[dict]:
    recs = copy.deepcopy(G["records"])
    if sources is not None:
        st = next(r for r in recs if r["coll"] == "doc" and r["id"] == "settings")
        st["data"] = {**st["data"], "sources": sources}
    return recs


def _norm(v):
    return json.loads(json.dumps(v, ensure_ascii=False))


@pytest.mark.parametrize("o", RCV, ids=[f"{i}-{o['case']['id']}" for i, o in enumerate(RCV)])
def test_rcv_defect_same_as_v6(o):
    c = o["case"]
    db = Db.from_records(_recs(c.get("sources")), today=G["today"], now=G["now"])
    f = F.open_form(db)
    assert F.from_receipt(db, f, c["id"]) == o["open"]
    if not o["open"]:
        return
    want = dict(o["form"])
    crashed = want["partNo"] == "undefined"            # v6: 품번이 없는 입고 줄은 onPartNo 에서 멈춤 — 이 프로그램은 품번을 비워 둠
    if crashed:
        want["partNo"] = ""
    for k, v in f.values.items():
        if k in want and k not in ("lot",):
            assert v == want[k], (c["id"], k)
    assert f.rcv_id == o["rcvId"]
    for k, v in c["set"]:
        F.set_value(db, f, k, v)
    b = F.build(db, f, now=G["now"], new_id="NEWID")
    if o["ret"] is None:
        assert b.error == o["toast"][0]
        return
    assert not b.error and b.message == o["toast"][0]
    w = [x for x in o["changes"] if x[0] == "defects"]
    assert len(w) == 1 and w[0][1] == o["ret"]
    wd = {**w[0][2], "id": "NEWID"}
    if crashed:
        wd["partNo"] = ""
    got = [d for k, i, d in b.changes if (k, i) == ("defects", "NEWID")]
    assert len(got) == 1 and _norm(got[0]) == wd


@pytest.mark.parametrize("m", MIG, ids=[m["name"] for m in MIG])
def test_supplier_merge_same_as_v6(m):
    recs = [{"coll": k, "id": x["id"], "data": x} for k, v in m["raw"].items() for x in v] if "raw" in m else []
    db = Db.from_records(recs, today=G["today"], now=G["now"], sync=False)
    assert [[s["id"], s.get("code"), s.get("name")] for s in db.c["suppliers"]] == m["suppliers"]
    refs = {}
    for k in COLLS:
        for x in db.c[k]:
            v = {f: x[f] for f in ("supplierId", "SupplierId", "causeSupplierId") if f in x}
            if v:
                refs[f"{k}/{x['id']}"] = v
    assert refs == m["refs"]
    assert [i for _k, i in db.read_drops] == m["deleted"]
