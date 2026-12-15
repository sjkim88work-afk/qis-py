"""NCR 빠른 처리 골든 — v6.1 의 통보 완료 · 회신 접수 · 재회신 접수 · 독촉 · 재대책 요청 · 삭제 · RCA 요청과 이 프로그램(qis/domain/ncr_actions.py)이 같은지.

비교: 묻는 말, 안내, 독촉 창의 처음 값, 서버로 보내는 묶음 (빈 값끼리의 차이는 뺌, 지운 기록은 None).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ncractions_cases import CASES
from qis.domain import Db
from qis.domain import ncr_actions as A
from qis.write.writer import diff

G = json.loads((Path(__file__).parent / "golden" / "ncractions_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in G["cases"]}
BASE = {(r["coll"], r["id"]): r["data"] for r in G["base"]}


def db0() -> Db:
    return Db.from_records(G["base"], today=G["today"], now=G["now"])


def real(chs):
    out = {}
    for c, i, d in chs:
        if d is None:
            out[(c, i)] = None
            continue
        if BASE.get((c, i)) is None or diff(BASE[(c, i)], d):
            dd = json.loads(json.dumps(d, ensure_ascii=False))
            known = {x.get("id") for x in ((BASE.get((c, i)) or {}).get("logs") or [])}
            for x in dd.get("logs") or []:
                if x.get("id") not in known:
                    x["id"] = "NEW"
            out[(c, i)] = dd
    return out


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_ncr_action_same_as_v6(case):
    want, db = BY[case["name"]], db0()
    k, nid = case["op"][0], case["op"][1]
    q = A.question(db, k, nid)
    if k == "nudge":
        d = A.nudge_defaults(db, nid)
        assert {"method": d["method"], "party": d["party"], "text": d["text"], "mail": bool(d["email"])} == want["form"]
        v = {**d, **case["op"][2]}
        r = A.nudge(db, nid, v["method"], v["party"], v["text"], now=G["now"], new_id="NEW")
        msgs = want["toasts"]
    elif k == "rca":
        assert want["asked"] == ([q] if q else [])
        t = A.rca_target(db, nid)
        r = A.rca_link(db, nid, now=G["now"]) if t["kind"] == "link" else None
        assert want["toasts"] == ([t["message"]] if t["kind"] == "none" else [])
        got = real(r.changes) if r else {}
        assert got == real([(c["coll"], c["id"], c["data"]) for c in want["changes"]])
        return
    else:
        assert want["asked"] == ([q] if q else [])
        fn = {"notify": A.quick_notify, "reply": A.quick_reply, "rework": A.rework, "delete": A.delete_ncr}[k]
        r = fn(db, nid, now=G["now"]) if q else None
        msgs = want["toasts"] + want["offers"]
    if r is None or not (r.changes or r.message or r.error):
        assert msgs == [] and real([(c["coll"], c["id"], c["data"]) for c in want["changes"]]) == {}
        return
    assert [r.error or r.message] == msgs
    w = real([(c["coll"], c["id"], c["data"]) for c in want["changes"]])
    g = real(r.changes)
    assert sorted(g) == sorted(w)
    for key in w:
        assert g[key] == w[key], key


def test_golden_covers():
    assert sum(1 for c in G["cases"] if c["changes"]) >= 12
    assert any(c["data"] is None for x in G["cases"] for c in x["changes"])
