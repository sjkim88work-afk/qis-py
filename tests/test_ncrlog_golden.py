"""NCR 진행 기록 골든 — v6.1 의 NCR 창 안 '조사 · 진행 기록'에 같은 조작을 한 결과와 이 프로그램(qis/domain/logs.py, kind='ncr')이 같은지.

비교: 안내 글, 바로 저장할 때 서버로 보내는 묶음(빈 값끼리의 차이는 v6 저장과 같이 뺌), 기록 목록의 순서 · 글 · 표시 · 순서 단추.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ncrlog_cases import LOGS
from qis.domain import Db
from qis.domain import logs as G_
from qis.write.writer import diff

G = json.loads((Path(__file__).parent / "golden" / "ncrlog_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in G["cases"]}
BASE = {(r["coll"], r["id"]): r["data"] for r in G["base"]}
KEYS = ("date", "band", "time", "kind", "party", "method", "text", "result")


def db0() -> Db:
    return Db.from_records(G["base"], today=G["today"], now=G["now"])


def _norm(coll, rid, data):
    d = json.loads(json.dumps(data, ensure_ascii=False))
    known = {x.get("id") for x in ((BASE.get((coll, rid)) or {}).get("logs") or [])}
    for x in d.get("logs") or []:
        if x.get("id") not in known:
            x["id"] = "NEW"
    return d


def real(chs):
    return {(c, i): _norm(c, i, d) for c, i, d in chs if BASE.get((c, i)) is None or diff(BASE[(c, i)], d)}


def run(case, db=None):
    db = db or db0()
    b = G_.open_book(db, "ncr", case["id"])
    op = case["op"]
    if op == "add":
        return G_.add_log(db, b, **{**G_.draft_defaults(db), **{k: case[k] for k in KEYS if k in case}}, now=G["now"], new_id="NEW")
    if op == "edit":
        v = {**G_.edit_defaults(b.own[case["i"]]), **{k: case[k] for k in KEYS if k in case}}
        return G_.edit_log(db, b, case["i"], **v, reason=case.get("reason", ""), now=G["now"])
    if op == "void":
        return G_.void_log(db, b, case["i"], case.get("reason", ""), now=G["now"])
    if op == "del":
        return G_.del_log(db, b, case["i"], now=G["now"])
    return G_.move_log(db, b, case["i"], case["dir"], now=G["now"])


@pytest.mark.parametrize("case", LOGS, ids=[c["name"] for c in LOGS])
def test_ncr_log_same_as_v6(case):
    want, got = BY[case["name"]], run(case)
    if not want["ret"]:
        assert (got.error or got.message) == want["toast"] and not got.changes
        return
    assert not got.error, got.error
    assert got.message == want["toast"]
    w, g = real([(c["coll"], c["id"], c["data"]) for c in want["changes"]]), real(got.changes)
    assert sorted(g) == sorted(w)
    for k in w:
        assert g[k] == w[k], k
    assert ("ncrs", case["id"]) in g


def _row(x: dict) -> dict:
    return {"i": x.get("_i"), "date": x.get("date") or "", "when": G_.lg_when(x), "kind": x.get("kind"), "text": x.get("text"),
            "src": x.get("src") or "", "auto": bool(x.get("auto")), "ro": bool(x.get("ro")), "void": bool(x.get("void")),
            "late": G_.is_late(x), "hist": len(x.get("hist") or []), "sys": bool(x.get("sys"))}


def test_ncr_log_list_same_as_v6():
    db = db0()
    for w in G["lists"]:
        b = G_.open_book(db, "ncr", w["id"])
        assert [_row(x) for x in G_.entries(db, b)] == w["all"], w["id"]
        b.hide_auto = True
        assert [_row(x) for x in G_.entries(db, b)] == w["manual"], w["id"]
        assert [list(G_.can_move(b, i)) for i in range(len(b.own))] == w["moves"], w["id"]
    rows = [x for w in G["lists"] for x in w["all"]]
    assert any(x["auto"] for x in rows) and any(x["void"] for x in rows) and any(x["hist"] for x in rows) and any(x["ro"] for x in rows)
    assert sum(1 for c in G["cases"] if c["ret"]) >= 10
