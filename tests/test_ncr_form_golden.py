"""NCR 발행 · 수정 창 골든 — v6.1 NCR 창(editNcr · ncrFromDefect · saveNcr)에 같은 조작을 한 결과와 이 프로그램(qis/domain/ncr_form.py)이 같은지.

비교: 창을 연 직후의 칸 값 · 꺼진 칸 · 처음 화면 · 저장 때 모으는 칸, 발행 전 물음, 저장 안내 · 늦게 뜨는 안내,
서버로 보내는 묶음 (빈 값끼리의 차이는 v6 저장과 같이 뺌), 진행 기록을 바로 저장할 때의 묶음, 문서 번호.
새 NCR · 새 기록의 번호는 매번 달라서 'NEW' 로 바꿔 비교한다.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ncrform_cases import CASES, DOCNO
from qis.domain import Db
from qis.domain import logs as G_
from qis.domain import ncr_eval as E
from qis.domain import ncr_form as F
from qis.domain import rules as R
from qis.write.writer import diff

G = json.loads((Path(__file__).parent / "golden" / "ncrform_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in G["cases"]}
BASE = {(r["coll"], r["id"]): r["data"] for r in G["base"]}


def db0() -> Db:
    return Db.from_records(G["base"], today=G["today"], now=G["now"])


def _norm(coll, rid, data, new_id):
    t = json.dumps(data, ensure_ascii=False)
    if new_id:
        t = t.replace(json.dumps(new_id)[1:-1], "NEW")
    d = json.loads(t)
    known = {x.get("id") for x in ((BASE.get((coll, rid)) or {}).get("logs") or [])}
    for x in d.get("logs") or []:
        if isinstance(x, dict) and x.get("id") not in known:
            x["id"] = "NEW"
    known_ev = {x.get("id") for x in ((BASE.get((coll, rid)) or {}).get("evals") or [])}
    for x in d.get("evals") or []:
        if isinstance(x, dict) and x.get("id") not in known_ev:
            x["id"] = "NEW"
    return ("NEW" if rid == new_id else rid), d


def real(chs, new_id=None, base=None):
    base = BASE if base is None else base
    out = {}
    for c, i, d in chs:
        if base.get((c, i)) is None or diff(base[(c, i)], d):
            rid, dd = _norm(c, i, d, new_id)
            out[(c, rid)] = dd
    return out


def run(case):
    """장면을 이 프로그램으로 돌림. 돌려줌: 비교할 값들."""
    db = db0()
    f, out, pending = None, {"asked": None, "open": None}, None
    for op in case["ops"]:
        k = op[0]
        if k == "open":
            f = F.open_ncr(db, op[1], mode=op[2])
            out["open"] = snap(f)
        elif k == "preset":
            f = F.open_ncr(db, None, op[1])
            out["open"] = snap(f)
        elif k == "fromDefect":
            did, extra, ans = op[1], op[2], list(op[3])
            chk = F.from_defect_check(db, did)
            asked, go = [], True
            for kind, title, _ok in F.from_defect_questions(chk):
                asked.append(title)
                r = ans.pop(0) if ans else True
                if not r:
                    go = False
                    break
                if kind == "open" and r != "alt":
                    f = F.open_with_defect(db, chk["open"][0]["id"], did)
                    break
            out["asked"] = asked
            if not go:
                break
            if f is None:
                f = F.open_ncr(db, None, F.from_defect_preset(db, did, extra))
            out["open"] = snap(f)
        elif k == "set":
            F.set_value(db, f, op[1], op[2])
        elif k == "stock":
            f.stock[:] = json.loads(json.dumps(op[1]))
        elif k == "link":
            F.add_link(f, op[1])
        elif k == "unlink":
            F.unlink(f, op[1])
        elif k == "fillReq":
            F.fill_req(db, f)
        elif k == "draft":
            pending = {**G_.draft_defaults(db), "text": op[1], **({"date": op[2]} if len(op) > 2 else {})}
        elif k == "draftv":
            pending = {**G_.draft_defaults(db), **op[1]}
        elif k == "evAdd":
            E.add_eval(db, f, new_id="NEW")
        elif k == "evClick":
            E.set_ev(f, op[1], R.EV_LV[op[2]][0])
        elif k == "evIdx":
            E.pick(f, op[1])
        elif k == "evCm":
            E.set_comment(f, op[1], op[2])
        elif k == "evSet":
            E.set_field(f, op[1], op[2])
        elif k == "evDel":
            out["evAsked"] = [E.del_question(f)]
            if op[1]:
                E.del_eval(f)
        elif k == "evView":
            out.setdefault("evViews", []).append(ev_view(db, f))
        elif k == "cancel":
            pass                                  # 창 닫기 — 저장하지 않음
        elif k == "log":
            b = f.book if f.nid is None else G_.open_book(db, "ncr", f.nid)
            got = G_.add_log(db, b, **{**G_.draft_defaults(db), "text": op[1]}, now=G["now"], new_id="NEW")
            out["logChanges"], out["logToast"] = got.changes, got.message
            for c, i, d in got.changes:          # 저장된 것으로 (화면의 save_changes 와 같음)
                db.put(c, d, i)
        elif k == "save":
            r = F.save_ncr(db, f, now=G["now"], new_id="NEW", draft=pending, log_id="NEW")
            out["save"] = r
    return db, f, out


def ev_view(db, f):
    """v6 화면에서 읽는 것과 같은 모양으로 (줄마다 고른 값 · 점수 · 안내 글 · 의견 · 필수)."""
    v = E.view(db, f)
    if "msg" in v:
        return {"msg": v["msg"], "start": bool(v.get("start"))}
    return {"tabs": v["tabs"], "cur": v["cur"], "date": v["date"], "by": v["by"], "total": v["total"], "foot": v["foot"], "note": v["note"],
            "rule": v["rule"], "rows": [{"t": r["t"] + ("필수" if r["must"] else ""), "w": str(r["w"]), "c": "".join("· " + c for c in r["c"]), "on": r["on"], "score": r["score"], "ph": r["ph"], "cm": r["cm"], "must": r["must"]} for r in v["rows"]]}


def snap(f):
    return {"raw": {k: v for k, v in f.values.items() if k not in f.disabled}, "disabled": sorted(f.disabled), "mode": f.mode,
            "keys": list(F.gather(f)), "links": list(f.links)}


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_ncr_form_same_as_v6(case):
    want = BY[case["name"]]
    db, f, got = run(case)
    if "asked" in want:
        assert got["asked"] == want["asked"]
    if want.get("open") is None:
        assert got["open"] is None
        return
    w = dict(want["open"])
    w["disabled"] = sorted(w["disabled"])
    assert got["open"] == w
    assert got.get("evViews") == want.get("evViews")
    assert got.get("evAsked") == want.get("evAsked")
    if "logChanges" in want and want["logChanges"] is not None:
        assert got["logToast"] == want["logToast"]
        wl, gl = real([(c["coll"], c["id"], c["data"]) for c in want["logChanges"]]), real(got["logChanges"])
        assert sorted(gl) == sorted(wl)
        for k in wl:
            assert gl[k] == wl[k], k
        if ("ncrs", "e1") in wl:
            assert wl[("ncrs", "e1")]["title"] == BASE[("ncrs", "e1")]["title"]      # 기록만 저장 — 고치던 제목은 그대로
    if want.get("cancelChanges") is not None:
        assert real([(c["coll"], c["id"], c["data"]) for c in want["cancelChanges"]]) == {}     # 닫으면 아무것도 저장 안 됨
    if "ret" not in want:
        return
    r = got["save"]
    if want["ret"] is None:
        assert r.error == want["toast"] and not r.changes
        return
    assert not r.error, r.error
    assert r.message == want["toast"]
    assert r.notes == want["notes"]
    new_id = want["ret"] if want["ret"] not in {x[1] for x in BASE} else None
    w = real([(c["coll"], c["id"], c["data"]) for c in want["changes"]], new_id)
    g = real(r.changes, "NEW" if new_id else None)
    assert sorted(g) == sorted(w)
    for k in w:
        assert g[k] == w[k], k


def test_doc_numbers_same_as_v6():
    db = db0()
    got = []
    for fmt, rs, date in DOCNO:
        db.settings["ncrFormat"], db.settings["ncrReset"] = fmt, rs
        got.append(F.gen_ncr_no(db, date))
    assert got == G["docno"]


def test_golden_covers():
    names = {c["name"]: c for c in G["cases"]}
    assert sum(1 for c in names.values() if c.get("ret")) >= 20 and sum(1 for c in names.values() if "ret" in c and c["ret"] is None) >= 8
    assert any(c.get("notes") for c in names.values()) and any(c.get("asked") for c in names.values())
