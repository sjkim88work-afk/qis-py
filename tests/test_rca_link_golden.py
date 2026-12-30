"""RCA 건 창의 연결 불량 · NCR, 귀책 판정, 이력 탭 골든 — v6.1 czLinkHTML · czVerdictBox · czHistHTML 과
연결 · 해제 · 'NCR 발행' · 귀책 판정 (뒤의 'NCR 발행' 물음 포함) 의 결과가 qis/domain/rca_link.py 와 같은지
(tests/golden/rca_link_v61.json, tools/make_rca_link_golden.py).
"""
from __future__ import annotations

import copy
import json
from datetime import timezone
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import dash_report as DR
from qis.domain import rca_link as L

GOLD = json.loads((Path(__file__).parent / "golden" / "rca_link_v61.json").read_text(encoding="utf-8")
                  .replace("또는 대시보드의 NCR 권고에서", "또는 협력사 F/U에서"))      # v7 에서 대시보드를 없애며 고친 글
LIST = json.loads((Path(__file__).parent / "golden" / "rca_list_v61.json").read_text(encoding="utf-8"))
RECS = {s["name"]: s["records"] for s in LIST["sets"]} | {s["name"]: s["records"] for s in GOLD["sets"] if "records" in s}
SETS = {s["name"]: s["out"] for s in GOLD["sets"]}
NOW, TODAY = GOLD["now"], GOLD["today"]


@pytest.fixture(autouse=True)
def _utc(monkeypatch):
    monkeypatch.setattr(DR, "LOCAL_TZ", timezone.utc)        # 골든은 UTC 로 그림 (이력의 시각)


def mkdb(name):
    return Db.from_records(RECS[name], today=TODAY, now=NOW)


@pytest.fixture(scope="module", params=list(SETS))
def gset(request):
    return request.param, SETS[request.param]


def test_views(gset):
    name, out = gset
    db = mkdb(name)
    assert out["views"]
    for v in out["views"]:
        c = db.by_id("cases", v["id"])
        assert L.link_box(db, c) == v["link"], (name, v["id"])
        assert L.verdict_box(db, c) == v["verdict"], (name, v["id"])
        h = L.hist_rows(db, c)
        assert v["hist"]["bar"] == L.HIST_BAR
        want = v["hist"]["rows"]
        if not h:
            assert want == [{"empty": L.HIST_EMPTY}], (name, v["id"])
            continue
        assert [{"est": x["est"], "date": x["date"] + x["time"], "type": x["type"], "cls": x["cls"], "text": x["text"], "src": x["src"]} for x in h] == want, \
            (name, v["id"])


def _post(db: Db, d) -> dict:
    """하는 일 뒤의 기록 (메모리 + 저장할 묶음)."""
    m = {k: {x["id"]: x for x in db.c[k]} for k in ("cases", "defects", "ncrs", "actions")}
    for k, i, v in d.changes:
        if k in m:
            if v is None:
                m[k].pop(i, None)
            else:
                m[k][i] = v
    return m


def run_op(name: str, db: Db, op: dict):
    """하는 일 → (Done, 물음들, 발행할 불량)."""
    o, cid = op["op"], op["id"]
    asked, issued = [], None
    if o == "linkDef":
        d = L.link_def(db, cid, op["did"], NOW)
    elif o == "unlinkDef":
        d = L.unlink_def(db, cid, op["did"], NOW)
    elif o == "linkNcr":
        d = L.link_ncr(db, cid, op["nid"], NOW)
    elif o == "unlinkNcr":
        d = L.unlink_ncr(db, cid, NOW)
    elif o == "issueNcr":
        d = L.issue_target(db, cid)
        if d.ret:
            issued, d.ret = [d.ret, None], None
    else:
        q = L.verdict_ask(db, cid, op["pick"], op["v"], op["share"])
        if "error" not in q:
            asked.append({k: q[k] for k in ("title", "items", "msg", "note", "ok")})
        d = L.apply_verdict(db, cid, op["pick"], op["v"], op["share"], NOW)
        if d.ret:
            ids, v = d.ret
            d.ret = None
            off = L.ncr_offer(_with(name, db, d), ids, v)        # 저장한 뒤에 물음
            if off:
                asked.append({k: off[k] for k in ("title", "items", "msg", "note", "ok")})
                issued = [off["first"], off["extra"]]
    return d, asked, issued


def _with(name: str, db: Db, d) -> Db:
    """저장한 뒤의 Db — 골든 기록에 묶음을 넣어 다시 읽음."""
    ch = {(k, i): v for k, i, v in d.changes}
    recs = [{**r, "data": ch[(r["coll"], r["id"])]} if (r["coll"], r["id"]) in ch else r for r in RECS[name]
            if ch.get((r["coll"], r["id"]), 0) is not None]
    return Db.from_records(recs, today=TODAY, now=NOW)


def test_ops(gset):
    name, out = gset
    assert out["ops"]
    kinds = set()
    for op in out["ops"]:
        kinds.add(op["op"])
        db = mkdb(name)
        pre = {k: {x["id"]: copy.deepcopy(x) for x in db.c[k]} for k in ("cases", "defects", "ncrs", "actions")}
        tag = (name, op["id"], op["op"], op.get("did"), op.get("nid"), op.get("v"), op.get("pick"), op.get("share"))
        d, asked, issued = run_op(name, db, op)
        assert {k: {x["id"]: x for x in db.c[k]} for k in pre} == pre, tag          # 하는 일은 사본에서만
        assert (d.toast, d.ret) == (op["toast"], op["ret"]), tag
        assert asked == [{k: a[k] for k in ("title", "items", "msg", "note", "ok")} for a in op["asked"]], tag
        if op["op"] == "verdict":
            assert issued == op["issued"] or (issued is None and op["issued"] is None), tag
        else:
            assert issued == (None if op["issued"] is None else [op["issued"][0], op["issued"][1]]), tag
        post = _post(db, d)
        got = sorted([k, i, post[k].get(i)] for k in pre for i in set(pre[k]) | set(post[k]) if pre[k].get(i) != post[k].get(i))
        want = sorted(op["changes"])
        assert [x[:2] for x in got] == [x[:2] for x in want], tag
        for g, w in zip(got, want):
            assert g[2] == w[2], (tag, g[:2])
    assert kinds >= {"linkDef", "unlinkDef", "linkNcr", "unlinkNcr", "issueNcr", "verdict"} or name == "손"


def test_golden_covers():
    o = SETS["기본"]
    assert any(x["op"] == "verdict" and x["issued"] and x["issued"][1] for x in SETS["묶음"]["ops"])          # 여러 불량을 한 NCR 로
    assert "6fe15b7" in GOLD["source"]
    ops = o["ops"]
    assert any(x["op"] == "verdict" and x["changes"] for x in ops) and any(x["op"] == "verdict" and x["toast"] == L.PICK_ONE for x in ops)
    assert any(x["op"] == "verdict" and x["toast"] == L.NEED_SHARE for x in ops)
    assert any(x["op"] == "verdict" and len(x["asked"]) == 2 and x["issued"] for x in ops)          # 판정 뒤 이어서 NCR 발행
    assert any(x["op"] == "linkDef" and any(k == "ncrs" for k, *_ in x["changes"]) for x in ops)   # 불량의 NCR 도 함께 연결
    assert any(x["op"] == "issueNcr" and x["issued"] for x in ops) and any(x["op"] == "issueNcr" and x["toast"] for x in ops)
    v = o["views"]
    assert any(x["link"].get("ncr") for x in v) and any("candN" in x["link"] for x in v) and any(x["link"]["none"] for x in v)
    assert any(x["verdict"] and x["verdict"]["done"] for x in v) and any(x["verdict"] and not x["verdict"]["done"] for x in v)
    assert any(r["est"] for x in v for r in x["hist"]["rows"] if "est" in r)


def test_link_ncr_keeps_defect_of_other_case():
    """v6 linkNcr: NCR 의 불량 중 RCA 가 없는 것만 함께 연결 (d && !d.caseId) — 다른 RCA 에 연결된 불량은 그대로 (골든 기록에는 없는 경우)."""
    db = mkdb("기본")
    c0, c1 = db.by_id("cases", "c0"), db.by_id("cases", "c1")
    nid = L.link_box(db, c0)["candN"][0][0]
    n = db.by_id("ncrs", nid)
    other = c1["DefectIds"][0]
    db.by_id("defects", other)["caseId"] = "c1"
    own = list(n.get("defectIds") or [])
    assert own
    n["defectIds"] = own + [other]
    d = L.link_ncr(db, "c0", nid, now=NOW)
    post = _post(db, d)
    assert other not in post["cases"]["c0"]["DefectIds"] and post["defects"][other]["caseId"] == "c1"
    assert all(i in post["cases"]["c0"]["DefectIds"] and post["defects"][i]["caseId"] == "c0" for i in own if not db.by_id("defects", i).get("caseId"))
