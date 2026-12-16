"""RCA 만들기 · 삭제 · 보고서 골든 — v6.1 czFromDefect · czFromNcr · issRoute(…, 'rca') · czNewCaseModal '등록' · czDelCase · czReport
(anaReport 포함) 의 물음 · 알림 · 저장 묶음 · 보고서 HTML 이 qis/domain/rca_new.py 와 같은지 (tests/golden/rca_new_v61.json,
tools/make_rca_new_golden.py).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import ncr_actions as NA
from qis.domain import rca_new as N

GOLD = json.loads((Path(__file__).parent / "golden" / "rca_new_v61.json").read_text(encoding="utf-8"))
LIST = json.loads((Path(__file__).parent / "golden" / "rca_list_v61.json").read_text(encoding="utf-8"))
RECS = {s["name"]: s["records"] for s in LIST["sets"]} | {s["name"]: s["records"] for s in GOLD["sets"] if "records" in s}
SETS = {s["name"]: s["out"] for s in GOLD["sets"]}
NOW, TODAY = GOLD["now"], GOLD["today"]
NOW_MIN = NOW[:16]                                   # v6 nowMin() — 골든은 UTC 로 그림
KEYS = ("cases", "defects", "ncrs", "actions", "issues")
V6_DEL_NOTE = "기록을 남기려면 상태를 ‘취소’로 바꾸는 편이 낫습니다. 삭제 후 10초 안에 되돌릴 수 있습니다."


def mkdb(name):
    return Db.from_records(RECS[name], today=TODAY, now=NOW)


def _w(t: str) -> str:
    return " ".join(str(t).split())


def _ask(a: dict) -> dict:
    """물음을 화면 글로 (v6 은 HTML 을 글자로 읽고 공백을 하나로)."""
    return {"title": _w(a["title"]), "msg": _w(a.get("msg") or ""), "items": [_w(x) for x in a.get("items") or []], "ok": a.get("ok") or ""}


def _ids(op):
    it = iter(op["uids"])
    return lambda: next(it)


def _post(db: Db, d) -> dict:
    m = {k: {x["id"]: x for x in db.c.get(k, [])} for k in KEYS}
    for k, i, v in d.changes:
        if k in m:
            if v is None:
                m[k].pop(i, None)
            else:
                m[k][i] = v
    return m


def run_op(db: Db, op: dict, seq0=0):
    """하는 일 → (Done 또는 None, 물음들, 연 RCA, 알림)."""
    o, ans = op["op"], list(op.get("ans") or [True])
    asked, opened, toast, d = [], None, "", None
    new_id = _ids(op)
    if o == "fromDefect":
        p = N.defect_plan(db, op["id"])
        if p["kind"] == "open":
            opened = p["case"]["id"]
        elif p["kind"] == "attach":
            d = N.from_defect(db, op["id"], NOW, new_id, seq0)
        elif p["kind"] == "new":
            asked.append(p["ask"])
            if ans.pop(0):
                d = N.from_defect(db, op["id"], NOW, new_id, seq0)
    elif o == "fromNcr":
        t = NA.rca_target(db, op["id"])
        k = t.get("kind")
        if k == "open":
            opened = t["case"]["id"]
        elif k == "link":
            b = NA.rca_link(db, op["id"], NOW)
            d = N.Done(changes=b.changes, ret=t["case"]["id"])
        elif k == "none":
            toast = t["message"]
        elif k == "new":
            asked.append(N.ncr_ask(db, op["id"]))
            if ans.pop(0):
                d = N.from_ncr(db, op["id"], NOW, new_id, seq0)
    elif o == "fromIssue":
        q = N.issue_ask(db, op["id"])
        if q:
            asked.append(q)
            if ans.pop(0):
                d = N.from_issue(db, op["id"], NOW, NOW_MIN, new_id, seq0)
    elif o == "newCase":
        chk = N.new_check(db, op["form"])
        if "error" in chk:
            toast = chk["error"]
        else:
            if "ask" in chk:
                asked.append(chk["ask"])
            if "ask" not in chk or ans.pop(0):
                d = N.new_case(db, op["form"], NOW, new_id, seq0)
    elif o == "delCase":
        q = N.del_ask(db, op["id"])
        if q:
            assert q["note"] == N.DEL_NOTE
            asked.append({**q, "note": V6_DEL_NOTE})
            if ans.pop(0):
                d = N.delete_case(db, op["id"], NOW)
    if d is not None:
        toast = d.toast or toast
        if d.ret and o != "delCase":
            opened = d.ret
    return d, asked, opened, toast


def check(name, db, op, tag, seq0=0):
    pre = {k: {x["id"]: copy.deepcopy(x) for x in db.c.get(k, [])} for k in KEYS}
    d, asked, opened, toast = run_op(db, op, seq0)
    assert {k: {x["id"]: x for x in db.c.get(k, [])} for k in KEYS} == pre, tag          # 하는 일은 사본에서만
    assert [_ask(a) for a in asked] == [_ask(a) for a in op["asked"]], tag
    assert [a.get("note") or "" for a in asked] == [a["note"] for a in op["asked"]], tag
    assert toast == op["toast"], tag
    assert opened == (op["opened"][0] if op["opened"] else None), tag
    seq = d.seq if d is not None and d.seq else seq0
    assert seq == op["seq"], tag
    post = _post(db, d) if d is not None else pre
    got = sorted([k, i, post[k].get(i)] for k in pre for i in set(pre[k]) | set(post[k]) if pre[k].get(i) != post[k].get(i))
    want = sorted(op["changes"])
    assert [x[:2] for x in got] == [x[:2] for x in want], tag
    for g, w in zip(got, want):
        assert g[2] == w[2], (tag, g[:2])
    return d


@pytest.fixture(scope="module", params=list(SETS))
def gset(request):
    return request.param, SETS[request.param]


def test_ops(gset):
    name, out = gset
    for op in out["ops"]:
        if op["op"] == "chain":
            continue
        check(name, mkdb(name), op, (name, op["op"], op.get("id"), json.dumps(op.get("form"), ensure_ascii=False), op.get("ans")))


def _apply(recs: list, d) -> list:
    """저장한 뒤의 기록 — 묶음을 골든 기록에 넣음."""
    ch = {(k, i): v for k, i, v in d.changes}
    out = [{**r, "data": ch[(r["coll"], r["id"])]} if (r["coll"], r["id"]) in ch else r for r in recs if ch.get((r["coll"], r["id"]), 0) is not None]
    have = {(r["coll"], r["id"]) for r in recs}
    return out + [{"coll": k, "id": i, "data": v} for (k, i), v in ch.items() if v is not None and (k, i) not in have]


def test_chain_does_not_reuse_deleted_number(gset):
    """한 세션에서 만들기 → 지우기 → 만들기: 지운 번호를 다시 쓰지 않음 (v6 db.meta.caseSeq)."""
    name, out = gset
    ch = next(x for x in out["ops"] if x["op"] == "chain")
    recs, seq = RECS[name], 0
    for i, st in enumerate(ch["steps"]):
        d = check(name, Db.from_records(recs, today=TODAY, now=NOW), {**st, "ans": [True]}, (name, "chain", i), seq)
        seq = max(seq, d.seq)
        recs = _apply(recs, d)
    nos = [s["toast"].split()[0] for s in ch["steps"]]
    if name == "번호":                                # 연 단위 초기화 — v6 도 지운 번호를 다시 씀
        assert nos[3] == nos[0]
    else:
        assert nos[0] == nos[1] and len(set(nos[1:])) == 3


def test_reports(gset):
    name, out = gset
    db = mkdb(name)
    for r in out["reports"]:
        got = N.report_html(db, r["id"])
        if r["html"] is None:
            assert got is None, (name, r["id"])
            continue
        assert got["fname"] == r["fname"], (name, r["id"])
        assert got["html"] == r["html"], (name, r["id"])


def test_golden_covers():
    assert "6fe15b7" in GOLD["source"]
    ops = [x for s in SETS.values() for x in s["ops"] if x["op"] != "chain"]
    kinds = {(x["op"], bool(x["changes"]), bool(x["asked"]), bool(x["opened"])) for x in ops}
    for k in [("fromDefect", True, True, True), ("fromDefect", True, False, True), ("fromDefect", False, False, True), ("fromDefect", False, True, False),
              ("fromNcr", True, True, True), ("fromNcr", True, False, True), ("fromNcr", False, False, True), ("fromNcr", False, True, False),
              ("fromIssue", True, True, True), ("fromIssue", False, True, False), ("newCase", True, False, True), ("newCase", True, True, True),
              ("newCase", False, True, False), ("delCase", True, True, False), ("delCase", False, True, False)]:
        assert k in kinds, k
    assert any(x["op"] == "fromNcr" and x["toast"] == N.NO_DEFECT for x in ops)
    assert any(x["op"] == "newCase" and x["toast"] == N.NEED_TITLE for x in ops)
    assert any(len(x["asked"][0]["items"]) == 3 for x in ops if x["op"] == "fromDefect" and x["asked"])            # 등급 하한 사유
    assert any(len(x["asked"][0]["items"]) == 2 for x in ops if x["op"] == "fromDefect" and x["asked"])
    made = [c for x in ops for k, _, c in x["changes"] if k == "cases" and c and c.get("Log") and c["Log"][0]["type"] == "생성"]
    assert {c["CaseNo"][:3] for c in made} >= {"RCA", "I8D", "R26"}
    assert {c.get("RcaScope") for c in made} >= {"발생+유출", "발생", "유출", "없음"}
    assert any(c.get("CauseOccur") for c in made) and any(c.get("TierReason") for c in made) and any(c.get("ContainScope") for c in made)
    dels = [x for x in ops if x["op"] == "delCase" and x["changes"]]
    assert any(any(k == "actions" and v is None for k, _, v in x["changes"]) for x in dels)
    assert any(any(k == "ncrs" for k, *_ in x["changes"]) for x in dels) and any(any(k == "defects" for k, *_ in x["changes"]) for x in dels)
    reps = [r for s in SETS.values() for r in s["reports"] if r["html"]]
    assert any('<td class="pre">문제: ' in r["html"] for r in reps) and any("(결론 미작성)" in r["html"] for r in reps)
    assert any("TIER 조정사유" in r["html"] for r in reps) and any("등록된 조치 없음" in r["html"] for r in reps)
    assert any("<th style=\"width:auto\">발생일</th>" in r["html"] for r in reps)


def test_quantity_edges_covered():
    """영향도 I 의 경계 (1000) 와 천 단위 쉼표 · 소수 수량이 골든에 있음."""
    ops = SETS["수량"]["ops"]
    items = [i for x in ops if x["op"] != "chain" for a in x["asked"] for i in a["items"]]
    assert any("S " in i and "× I 5" in i for i in items) and any("1,235개" in i for i in items), items
