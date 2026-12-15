"""RCA 분석 도구 골든 — v6.1 27b (도구 고르기 · 워크시트 9가지 · 계산 · 단추) 와 워크시트에서 하는 일 (추가 · 접기 · 삭제 · 줄 추가 /
지우기 · 칸 고치기 · 결론 옮기기) 의 결과가 qis/domain/rca_ana.py 와 같은지 (tests/golden/rca_ana_v61.json, tools/make_rca_ana_golden.py).
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import rca_ana as A

GOLD = json.loads((Path(__file__).parent / "golden" / "rca_ana_v61.json").read_text(encoding="utf-8"))
LIST = json.loads((Path(__file__).parent / "golden" / "rca_list_v61.json").read_text(encoding="utf-8"))
_L = {s["name"]: s["records"] for s in LIST["sets"]}


def _recs(s: dict) -> list:
    if "records" not in s:
        return _L[s["name"]]
    mine = {r["id"]: r for r in s["records"]}
    return [mine.get(r["id"], r) if r["coll"] == "cases" else r for r in _L["기본"]]


RECS = {s["name"]: _recs(s) for s in GOLD["sets"]}
SETS = {s["name"]: s["out"] for s in GOLD["sets"]}
NOW, TODAY = GOLD["now"], GOLD["today"]


def mkdb(name):
    return Db.from_records(RECS[name], today=TODAY, now=NOW)


def N(t: str) -> str:
    """화면 글 (공백은 한 칸, 앞뒤 공백 없음)."""
    return re.sub(r"\s+", " ", t).strip()


@pytest.fixture(scope="module", params=list(SETS))
def gset(request):
    return request.param, SETS[request.param]


def _body(tool, b: dict) -> dict:
    """규칙의 워크시트 칸을 골든 모양으로."""
    b = copy.deepcopy(b)
    if tool == "5why":
        for k in ("occ", "esc"):
            for r in b[k]:
                r["q"] = N(r["q"])
    elif tool == "fishbone":
        b["cats"] = [{"h": f"{x['cat']} {x['n']}", "rows": x["rows"]} for x in b["cats"]]
    elif tool in ("fta", "logic"):
        b["tree"] = [{"d": x["d"], "leaf": x["leaf"], "c": x["c"]} for x in b["tree"]]
    elif tool == "eta":
        b.pop("ok")
        b["sec"] = N(b["sec"])
        for p in b["paths"]:
            p["t"] = [N(t) for t in p["t"]]
    elif tool == "change":
        for x in b["items"]:
            x["cat"] = N(x["cat"])
    return b


def _ws(w: dict | None) -> dict | None:
    if w is None:
        return None
    o = {"id": w["id"], "name": N(w["name"]), "sub": N(w["sub"]), "head": [b[:8] + [N(b[8])] for b in w["head"]]}
    if w["collapsed"]:
        return o
    o.update(how=w["how"], concl=w["concl"], btns=[b[:8] + [N(b[8])] for b in w["btns"]], body=_body(w["tool"], w["body"]))
    return o


def view(db: Db, c: dict) -> dict:
    t = A.cause_tools(db, c)
    if t is None:
        return {"id": c["id"], "secs": [], "guide": None, "tools": None, "ws": [None] * len(c.get("Analyses") or [])}
    return {"id": c["id"], "secs": [N(f"{t['head']} {t['hint']}")] + ([t["ws_head"]] if t["ws_head"] else []) + [N(f"{t['concl_head']} {t['concl_hint']}")],
            "guide": [[N(f"{s} → {n}"), k] for s, k, n in t["guide"]],
            "tools": [{"key": x["key"], "rec": x["rec"], "nm": x["name"], "lv": x["lv"], "wh": x["when"]} for x in t["tools"]],
            "ws": [_ws(w) for w in t["ws"]]}


def test_views(gset):
    name, out = gset
    db = mkdb(name)
    assert out["views"]
    for v in out["views"]:
        c = db.by_id("cases", v["id"])
        got = view(db, c)
        for k in ("secs", "guide", "tools"):
            assert got[k] == v[k], (name, v["id"], k)
        assert len(got["ws"]) == len(v["ws"]), (name, v["id"])
        for g, w in zip(got["ws"], v["ws"]):
            if w is None or g is None:
                assert g == w, (name, v["id"])
                continue
            for k in w:
                assert g.get(k) == w[k], (name, v["id"], w["id"], k)
            assert set(g) == set(w), (name, v["id"], w["id"])


def _post(db: Db, d) -> dict:
    m = {k: {x["id"]: x for x in db.c[k]} for k in ("cases", "defects", "ncrs", "actions")}
    for k, i, v in d.changes:
        if k in m:
            if v is None:
                m[k].pop(i, None)
            else:
                m[k][i] = v
    return m


def run_op(db: Db, op: dict):
    o, cid, aid = op["op"], op["id"], op.get("aid")
    asked = []
    if o == "addAna":
        rec = next((v for k, i, v in op["changes"] if k == "cases" and i == cid), None)
        nid = rec["Analyses"][-1]["id"] if rec else "x"
        d = A.add(db, cid, op["tool"], NOW, new_id=lambda: nid)
    elif o == "anaToggle":
        d = A.toggle(db, cid, aid, op["k"], NOW)
    elif o == "anaDelWs":
        q = A.del_ask(db, cid, aid)
        if q:
            asked.append(q)
        d = A.delete(db, cid, aid, NOW) if q and op["answer"] else A.Done()
        d.ret = None
    elif o == "anaAdd":
        ds = op.get("ds") or {"kind": op.get("kind")}
        d = A.add_item(db, cid, aid, ds.get("kind", ""), ds.get("parent", ""), ds.get("cat", ""), NOW)
    elif o == "anaDel":
        d = A.del_item(db, cid, aid, op["ds"]["list"], int(op["ds"]["i"]), NOW)
    elif o == "anaApply":
        d = A.apply(db, cid, aid, op["ds"]["src"], op["ds"]["to"], NOW)
    else:
        d = A.set_path(db, cid, aid, op["path"], op["check"] if "check" in op else op["value"], NOW)
    return d, asked


def _far(db, op) -> bool:
    c = db.by_id("cases", op["id"]) or {}
    a = next((x for x in c.get("Analyses") or [] if A._S(x, "id") == op.get("aid")), None)
    return bool(a) and A.too_far(a, op["path"].split("."))


def test_ops(gset):
    name, out = gset
    assert out["ops"]
    kinds, far = set(), []
    for op in out["ops"]:
        kinds.add(op["op"])
        db = mkdb(name)
        pre = {k: {x["id"]: copy.deepcopy(x) for x in db.c[k]} for k in ("cases", "defects", "ncrs", "actions")}
        tag = (name, op["id"], op["op"], op.get("aid"), op.get("ds"), op.get("path"), op.get("k"), op.get("tool"))
        d, asked = run_op(db, op)
        assert {k: {x["id"]: x for x in db.c[k]} for k in pre} == pre, tag          # 하는 일은 사본에서만
        assert d.toast == op["toast"], tag
        assert asked == op["asked"], tag
        post = _post(db, d)
        got = sorted([k, i, post[k].get(i)] for k in pre for i in set(pre[k]) | set(post[k]) if pre[k].get(i) != post[k].get(i))
        want = sorted(op["changes"])
        if op["op"] == "set" and _far(db, op):
            far.append(op["path"])         # v6 은 목록을 그 번호까지 늘림 — 이 프로그램은 받지 않음 (검토 PR #28): 아무것도 바뀌지 않음
            assert not d.changes and not got and want, tag
            continue
        assert [x[:2] for x in got] == [x[:2] for x in want], tag
        for g, w in zip(got, want):
            assert g[2] == w[2], (tag, g[:2])
    assert kinds >= {"addAna", "anaToggle", "anaDelWs", "anaAdd", "set"}
    assert set(far) <= {"occ.7", "xs.0.s.4", "sfs.5.name"}, far          # 목록 끝을 넘는 번호는 골든에 덧붙인 경로 (화면에 없는 칸) 에만


def test_golden_covers():
    assert "6fe15b7" in GOLD["source"]
    v = SETS["분석"]["views"]
    ws = [w for x in v for w in x["ws"] if w]
    tools = {next(a["tool"] for c in RECS["분석"] if c["coll"] == "cases" for a in (c["data"].get("Analyses") or []) if str(a.get("id")) == w["id"]) for w in ws}
    assert tools >= set(A.TOOL_KEYS)
    assert any("body" not in w for w in ws) and any(w.get("how") is None and "body" in w for w in ws)          # 접은 것 · 작성 방법 접은 것
    fta = [w["body"] for w in ws if "body" in w and "p" in w["body"]]
    assert any(b["p"] not in ("-", "0%") for b in fta) and any(b["p"] == "-" for b in fta)
    assert any(len({x["d"] for x in b["tree"]}) > 2 for b in fta)
    cem = [w["body"] for w in ws if "body" in w and "xs" in w["body"]]
    assert any(x["one"] for b in cem for x in b["xs"]) and any(x["rank"] == "" for b in cem for x in b["xs"])
    eta = [w["body"] for w in ws if "body" in w and "paths" in w["body"]]
    assert any(p["t"][1] != "-" for b in eta for p in b["paths"]) and any(p["t"][1] == "-" for b in eta for p in b["paths"])
    ops = SETS["분석"]["ops"]
    assert any(o["toast"] == A.NOTHING for o in ops) and any(o["toast"] == A.ALREADY for o in ops) and any(o["toast"] == A.APPLIED for o in ops)
    assert any(o["op"] == "anaDel" and o["ds"]["list"] == "nodes" and o["changes"] for o in ops)
    assert any(o["op"] == "anaDel" and o["ds"]["list"] == "ys" and o["changes"] for o in ops)
    assert any(o["op"] == "anaDelWs" and o["changes"] for o in ops) and any(o["op"] == "anaDelWs" and not o["changes"] for o in ops)


def test_huge_index_is_refused():
    """검토 (PR #28): 아주 큰 번호 (rows.99999999.t 등) 로 목록을 그만큼 늘리지 않음. 끝 바로 뒤 (덧붙임) 와 평가표 점수 (기준 수까지) 는 됨."""
    db = mkdb("분석")
    seen = set()
    for c in db.c["cases"]:
        for a in c.get("Analyses") or []:
            aid, tool = A._S(a, "id"), a.get("tool")
            for p in ("rows.99999999.t", "occ.99999999", "xs.0.s.99999999", "nodes.99999999.label", "newlist.99999999", "newlist.3"):
                h = p.split(".")[0]
                if h in a and not isinstance(a[h], list) or (h == "xs" and not a.get("xs")):
                    continue                                                    # 목록이 아닌 칸 (작업 분석의 rows 는 이름 → 값)
                d = A.set_path(db, c["id"], aid, p, "x", NOW)
                assert not d.changes, (tool, p)
            for lst in ("occ", "rows", "nodes", "xs"):
                L = a.get(lst)
                if isinstance(L, list):
                    d = A.set_path(db, c["id"], aid, f"{lst}.{len(L)}", "x", NOW) if lst == "occ" else \
                        A.set_path(db, c["id"], aid, f"{lst}.{len(L)}.t", "x", NOW)
                    w = next(x for x in d.case["Analyses"] if A._S(x, "id") == aid)
                    assert len(w[lst]) == len(L) + 1, (tool, lst)                    # 끝 바로 뒤는 덧붙임
                    seen.add(lst)
            if tool == "cem" and a.get("xs") and len(a.get("ys") or []) >= 2:
                j = len(a["ys"]) - 1
                d = A.set_path(db, c["id"], aid, f"xs.0.s.{j}", "7", NOW)
                w = next(x for x in d.case["Analyses"] if A._S(x, "id") == aid)
                assert w["xs"][0]["s"][j] == "7"
                assert not A.set_path(db, c["id"], aid, f"xs.0.s.{len(a['ys']) + 1}", "7", NOW).changes
                seen.add("cem")
    assert seen >= {"occ", "rows", "nodes", "xs", "cem"}, seen
