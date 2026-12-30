"""NCR 빠른 처리 골든 — v6.1 의 통보 완료 · 회신 접수 · 재회신 접수 · 독촉 · 재대책 요청 · 삭제 · RCA 요청과 이 프로그램(qis/domain/ncr_actions.py)이 같은지.

비교: 묻는 말, 안내와 그 단추 글(지금 평가하기), 독촉 창의 처음 값, 서버로 보내는 묶음 (빈 값끼리의 차이는 뺌, 지운 기록은 None),
목록 차림표의 '독촉 기록' 조건 (v6 대시보드의 회신지연 줄과 같은 NCR).

예전 형식 협력사 (contact · phone · email 칸만, contacts 없음 — fixtures/ncractions_extra.json 의 s10 · s11):
v6 은 읽을 때(migrate) ensureContacts 로 contacts 를 만들어 다음 저장 때 협력사 기록도 저장한다. 그래서 골든의 base 에는 바뀐 모양이 있다.
이 프로그램은 협력사 기록을 바꾸지 않고 예전 모양 그대로 읽는다 — 그래서 여기서는 base 의 s10 · s11 을 예전 모양으로 되돌려 놓고 돌린다.
협력사 화면 단계에서 ensureContacts · syncLegacy · contactLog: [] 를 옮겨야 한다 (test_legacy_supplier_as_v6_converts 가 v6 의 모양을 적어 둠).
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
RAW = {(r["coll"], r["id"]): r["data"] for r in
       json.loads((Path(__file__).parent / "fixtures" / "ncractions_extra.json").read_text(encoding="utf-8"))["records"]}
LEGACY = [k for k in RAW if k[0] == "suppliers"]


pytestmark = pytest.mark.usefixtures("v61_rules")   # v6.1 과 같은지 보는 시험


def db0() -> Db:
    """골든의 base — 예전 형식 협력사는 v6 이 바꾸기 전 모양으로 (이 프로그램은 바꾸지 않고 읽음)."""
    recs = [{**r, "data": RAW[(r["coll"], r["id"])]} if (r["coll"], r["id"]) in LEGACY else r for r in G["base"]]
    return Db.from_records(recs, today=G["today"], now=G["now"])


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
        assert want["offerLabels"] == ([r.action] if r is not None and r.action else [])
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


def test_nudge_menu_same_as_v6_dashboard():
    """목록 차림표의 '독촉 기록' = v6 대시보드의 회신지연 줄 (종결 전 · 회신 지연 · RCA 로 관리하지 않음)."""
    db = db0()
    got = [n["id"] for n in db.c["ncrs"] if A.can_nudge(db, n["id"])]
    assert sorted(got) == sorted(G["nudgeIds"])                                # 차림표는 줄마다라 순서는 따지지 않음
    late = [n["id"] for n in db.c["ncrs"] if A.R.ncr_status(n) != "종결" and A.R.ncr_flags(db, n)["replyLate"]]
    assert set(late) - set(got) == {"e25"}                                   # RCA 로 관리 중인 회신 지연 건은 빠짐
    assert A.R.ncr_flags(db, db.by_id("ncrs", "e26"))["replyLate"] and "e26" not in got     # 회신일 없이 종결된 건도 빠짐


def test_legacy_supplier_as_v6_converts():
    """v6 ensureContacts 가 예전 형식 협력사에 만드는 모양 (협력사 화면 단계에서 옮길 것). 이 프로그램의 담당자 읽기와 같은 사람."""
    db = db0()
    for k in LEGACY:
        raw, conv = RAW[k], BASE[k]
        assert "contacts" not in raw and db.by_id("suppliers", k[1]) == raw                       # 이 프로그램은 바꾸지 않음
        assert {kk: v for kk, v in conv.items() if kk not in ("contacts", "contactLog")} == raw and conv["contactLog"] == []
        c = {kk: v for kk, v in conv["contacts"][0].items() if kk != "id"}
        assert c == {"role": "품질 담당", "name": raw["contact"].strip() or "(이름 미입력)", "dept": "", "phone": raw["phone"], "mobile": "",
                     "email": raw["email"], "primary": True, "active": True, "since": "", "until": "", "note": ""}
        n = next(x for x in db.c["ncrs"] if x.get("supplierId") == k[1])
        assert A.contact(db, n)["name"] == c["name"] and (A.contact(db, n).get("email") or "") == c["email"]
