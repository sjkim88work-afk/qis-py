"""RCA 건 창 골든 — v6.1 czCaseHTML (머리 · 단계 · 게이트 · 탭 · 칸 · 조치 탭) 과 창에서 하는 일의 결과가
qis/domain/rca_case.py 와 같은지 (tests/golden/rca_case_v61.json, tools/make_rca_case_golden.py).
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import rca_case as C

GOLD = json.loads((Path(__file__).parent / "golden" / "rca_case_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in GOLD["sets"]}
NOW, TODAY = GOLD["now"], GOLD["today"]


def W(t) -> str:
    return re.sub(r"\s+", " ", t or "").strip()


def mkdb(name):
    return Db.from_records(SETS[name]["records"], today=TODAY, now=NOW)


@pytest.fixture(scope="module", params=list(SETS))
def gset(request):
    return request.param, mkdb(request.param), SETS[request.param]["out"]


def g_field(f: dict, OT) -> dict:
    """도메인 칸 → 골든 모양."""
    o = {"label": W(f["label"]), "miss": f["miss"], "w": f["w"], "hint": W(f.get("hint")), "calc": W(f["calc"]) if f.get("calc") is not None else None}
    t = f.get("type")
    if t == "cttable":
        o.update(key="Contain", ct=f["ct"], linked=[W(f"연결된 표 — {x['title']} (보기만)") for x in f["linked"]],
                 linkedRows=[x["rows"] for x in f["linked"] if x["rows"]])
        return o
    if t == "sdtable":
        o.update(key="StdDocs", sd=f["sd"])
        return o
    for k, g in (("badge", "calcBadge"), ("calcHint", "calcHint"), ("span", "calcSpan")):
        if k in f:
            o[g] = W(f[k]) if g == "calcHint" else f[k]
    if t in ("text", "number", "date", "textarea", "select"):
        o.update(key=f["key"], type=t, value=f["value"])
        if t == "select":
            o["opts"] = [[v, W(t)] for v, t in f["opts"]]           # 화면 글은 앞뒤 공백 없이
        for k in ("list", "combo", "hintB"):
            if k in f:
                o[k] = f[k]
    return o


def gold_field(x: dict, OT) -> dict:
    x = dict(x)
    if "opts" in x:
        x["opts"] = OT[x["opts"]]
    x["hint"] = W(x.get("hint"))
    x["label"] = W(x["label"])
    if x.get("calcHint") is not None:
        x["calcHint"] = W(x["calcHint"])
    return x


def _head(h: dict) -> dict:
    return {k: h[k] for k in ("chips", "h2", "status", "btns", "lnk", "stages", "ball", "ballMiss", "next", "recheck", "gate", "tabs")}


def test_views(gset):
    name, db, out = gset
    OT = out["opts"]
    assert out["views"], name
    for v in out["views"]:
        c = db.by_id("cases", v["id"])
        for gate, g in ((False, v["head"]), (True, v["headGate"])):
            h = C.head(db, c, gate)
            want = {**g, "chips": [{**x, "t": W(x["t"])} for x in g["chips"]]}
            assert h["status_opts"] == OT[g["statusOpts"]], (name, v["id"])
            assert _head(h) == {k: want[k] for k in _head(h)}, (name, v["id"], gate)
        tabs = [t["id"] for t in C.tabs_of(db, c) if t["id"] != "hist"]
        assert tabs == list(v["tabs"]), (name, v["id"])
        for t, g in v["tabs"].items():
            b = C.body(db, c, t, True)
            assert [W(n) for n in b["notes"]] == g["notes"] and W(b["vf"]) == g["vf"] and b["vfCls"] == g["vfCls"], (name, v["id"], t)
            if t == "actions":
                assert b["intro"] == g["intro"]
                rows = [{**r, "catOpts": r["catOpts"], "stOpts": r["stOpts"]} if "id" in r else r for r in b["rows"]]
                want = [{**r, "catOpts": OT[r["catOpts"]], "stOpts": OT[r["stOpts"]]} if "id" in r else r for r in g["rows"]]
                assert rows == want, (name, v["id"])
                continue
            if t == "cause":
                assert b["escBtn"] == g["escBtn"]
            got = [g_field(f, OT) for f in b["fields"]]
            want = [gold_field(x, OT) for x in g["fields"]]
            for a, w in zip(got, want):
                assert a == w, (name, v["id"], t)
            assert len(got) == len(want), (name, v["id"], t)


# ---- 하는 일 ----
def _diff(a: dict, b: dict) -> dict:
    o = {"set": {}, "del": []}
    for k in b:
        if json.dumps(a.get(k, "\0missing"), ensure_ascii=False, sort_keys=True) != json.dumps(b[k], ensure_ascii=False, sort_keys=True):
            o["set"][k] = b[k]
    o["del"] = [k for k in a if k not in b]
    return o


def _norm(x, ids: list[str]):
    """새 조치 번호 (v6 은 시각 + 난수) 를 차례대로 #1, #2 … 로."""
    s = json.dumps(x, ensure_ascii=False, sort_keys=True)
    for i, nid in enumerate(ids):
        s = s.replace(json.dumps(nid), json.dumps(f"#{i + 1}"))
    return json.loads(s)


def run_op(db: Db, op: dict):
    cid = op["id"]
    seq = iter(f"n{i}" for i in range(1, 99))
    nid = lambda: next(seq)
    o = op["op"]
    c0 = db.by_id("cases", cid)
    if o == "next":
        d = C.stage_next(db, cid, NOW)
    elif o == "prev":
        d = C.stage_prev(db, cid, "원인 재분석", NOW)
    elif o == "reopen":
        if c0.get("Status") not in ("종결", "취소"):
            return C.Done(ret="open")
        d = C.reopen(db, cid, "재발", now=NOW)
        d.ret = "done"
    elif o == "set":
        d = C.set_field(db, cid, op["k"], op["v"], NOW)
        if d.reopen:
            d = C.reopen(db, cid, "고객 추가 요청", d.reopen, NOW)
            d.ret = False
    elif o == "addAct":
        d = C.add_act(db, cid, NOW, nid)
        d.ret = None
    elif o == "ghost":
        g = next((r for r in C.ghost_rows(db, c0) if r["ghost"] == op["cat"]), None)
        d = C.ghost_add(db, cid, op["cat"], op["cat"] + " 내용", g["due"] if g else "", NOW, nid)
        if d.ret != "dup":
            d.ret = g["due"] if g else None
    elif o == "esc":
        d = C.esc_acts(db, cid, NOW, nid)
    elif o == "act":
        d = C.act_set(db, op["aid"], op["f"], op["v"], NOW)
    elif o == "delAct":
        d = C.del_act(db, op["aid"], NOW)
    else:
        fn = {"add": C.ct_add, "set0": C.ct_set(0, "target", "12"), "set0act": C.ct_set(0, "act", "폐기"), "del0": C.ct_del(0)}[op["name"]]
        d = C.ct_edit(db, cid, fn, NOW)
    return d


def test_ops(gset):
    name, db, out = gset
    assert out["ops"]
    kinds = set()
    for op in out["ops"]:
        kinds.add(op["op"])
        cid = op["id"]
        c0 = copy.deepcopy(db.by_id("cases", cid))
        a0 = {a["id"]: copy.deepcopy(a) for a in db.c["actions"] if a.get("CaseId") == cid}
        d = run_op(db, op)
        assert db.by_id("cases", cid) == c0                           # 하는 일은 사본에서만 (저장하기 전에는 그대로)
        tag = (name, cid, op["op"], op.get("k"), op.get("v"), op.get("f"), op.get("name"), op.get("cat"))
        assert (d.toast, d.tab or "basic", bool(d.show_gate), d.ret) == (op["toast"], op["tab"], op["gate"], op["ret"]), tag
        case = d.case if d.case is not None else c0
        acts = d.acts if d.case is not None else list(a0.values())
        new = [a["id"] for a in acts if a["id"] not in a0]
        got_c = _norm(_diff(c0, case), new)
        gnew = [a["id"] for a in op["acts"]["put"] if a["id"] not in a0]
        assert got_c == _norm(op["case"], gnew), tag
        got_a = {"del": sorted(i for i in a0 if i not in {a["id"] for a in acts}),
                 "put": sorted((a for a in acts if a["id"] not in a0 or a != a0[a["id"]]), key=lambda a: a["id"])}
        want_a = {"del": sorted(op["acts"]["del"]), "put": sorted(op["acts"]["put"], key=lambda a: a["id"])}
        assert _norm(got_a["del"], new) == want_a["del"], tag
        assert sorted(json.dumps(x, sort_keys=True, ensure_ascii=False) for x in _norm(got_a["put"], new)) == \
            sorted(json.dumps(x, sort_keys=True, ensure_ascii=False) for x in _norm(want_a["put"], gnew)), tag
        if d.case is not None:                                       # 저장할 묶음에 사건 · 바뀐 조치 · 지운 조치가 들어감
            ch = {(k, i): v for k, i, v in d.changes}
            if got_c["set"] or got_c["del"]:
                assert ch[("cases", cid)] == case
            for i in got_a["del"]:
                assert ch[("actions", i)] is None
    assert kinds >= {"next", "prev", "reopen", "set", "esc", "addAct", "ghost", "act", "delAct", "ct"} or name in ("손", "적음")


def test_golden_covers():
    V = [v for s in GOLD["sets"] for v in s["out"]["views"]]
    O = [o for s in GOLD["sets"] for o in s["out"]["ops"]]
    H = [v["headGate"] for v in V]
    assert any(h["gate"] for h in H) and any(not h["gate"] for h in H)
    assert {s["cls"].split()[1] if len(s["cls"].split()) > 1 else "" for h in H for s in h["stages"]} >= {"done", "cur", "skip", "nx", "far"}
    assert any(o["op"] == "next" and o["case"]["set"].get("Stage") for o in O)                       # 실제로 넘어간 경우
    assert any(o["op"] == "next" and o["case"]["set"].get("Stage") == "종결" for o in O)
    assert any(o["op"] == "next" and o["gate"] for o in O)
    assert any(o["op"] == "set" and o["k"] == "Status" and o["v"] == "종결" and o["gate"] for o in O)
    assert any(o["op"] == "set" and o["k"] == "Status" and o["v"] == "종결" and not o["gate"] and o["case"]["set"].get("Stage") == "종결" for o in O)
    assert any(o["op"] == "reopen" and o["ret"] == "done" for o in O)
    assert any(o["op"] == "act" and o["case"]["set"].get("Log") for o in O)
    tabs = {t for v in V for t in v["tabs"]}
    assert tabs >= {"basic", "contain", "cause", "far", "verify", "actions", "close"}
    assert GOLD["source"] == "qis-desktop 6fe15b7"


def test_close_and_dup_rules():
    """골든에 드문 가지 — 종결로 넘어가면 공은 '나' (v6 czStageNext), 같은 구분 · 내용의 기본 항목은 두 번 등록하지 않음."""
    db = mkdb("채움")
    c = next(c for c in db.c["cases"] if C.next_stage(c) == "종결" and not C.gate(db, c, "종결"))
    c["Ball"] = "협력사"
    d = C.stage_next(db, c["id"], NOW)
    assert (d.case["Stage"], d.case["Status"], d.case["Ball"], d.case["NextAction"]) == ("종결", "종결", "나", "종결 완료")
    db = mkdb("기본")
    c = db.c["cases"][0]
    d = C.ghost_add(db, c["id"], "발생대책", "치구 보완", "", NOW)
    for k, i, v in d.changes:
        db.put(k, v, i)
    d2 = C.ghost_add(db, c["id"], "발생대책", "치구 보완", "", NOW)
    assert d2.ret == "dup" and not d2.changes and not C.ghost_add(db, c["id"], "발생대책", "  ", "", NOW).changes

