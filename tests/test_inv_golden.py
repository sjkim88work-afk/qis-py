"""귀책 조사(FAR) 골든 — v6.1 의 FAR 창 저장 · '귀책 조사 중' 목록과 이 프로그램이 같은지.

저장: 같은 입력 → 확인 문구 · 안내 글 · 서버로 보내는 묶음 (빈 값끼리의 차이는 v6 저장과 같이 뺌).
목록: 보기 4가지 × 검색어 4가지의 줄 순서 · 칸 글 · 상태 색 · 권장 단계, 맨 위 숫자, 단계 막대.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from inv_cases import CASES, VIEWS
from qis.domain import Db
from qis.domain import inv as V
from qis.domain.defect_form import Built
from qis.write.writer import diff

G = json.loads((Path(__file__).parent / "golden" / "inv_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in G["cases"]}


def db0() -> Db:
    return Db.from_records(G["base"], today=G["today"], now=G["now"])


def run_case(case: dict, db: Db | None = None) -> Built:
    db = db or db0()
    f = V.open_inv(db, case["id"], stage=case["stage"])
    assert f.stage == case["stage"]
    for k, v in case["set"]:
        if k == "inv_farItem":
            f.items = [x for x in V.FAR_ITEMS if x in v]
        elif k == "inv_costNotice":
            f.cost_notice = bool(v)
        elif k == "cause_partNo":
            V.set_value(db, f, "cause_part", v)
        elif k == "cause_sup":
            V.set_value(db, f, "cause_sup", v)
        else:
            V.set_value(db, f, k[4:], v)
    return V.save_inv(db, f, now=G["now"])


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_save_same_as_v6(case):
    want = BY[case["name"]]
    base = {(r["coll"], r["id"]): r["data"] for r in G["base"]}
    got = run_case(case)
    if not want["ret"]:
        assert got.error == want["toast"]
        return
    assert not got.error, got.error
    assert got.message == want["toast"]

    def real(chs):
        return {(c, i): d for c, i, d in chs if base.get((c, i)) is None or diff(base[(c, i)], d)}
    w = real([(c["coll"], c["id"], c["data"]) for c in want["changes"]])
    g = real(got.changes)
    assert sorted(g) == sorted(w)
    for k in w:
        assert json.loads(json.dumps(g[k], ensure_ascii=False)) == w[k], k


def test_list_same_as_v6():
    db = db0()
    errs = []
    for wv in G["list"]["views"]:
        rows = V.inv_rows(db, wv["status"], wv["q"])
        got = [{"id": d["id"], **V.inv_cells(db, d)} for d in rows]
        if [r["id"] for r in got] != [r["id"] for r in wv["rows"]]:
            errs.append(f"{wv['status']} '{wv['q']}': 줄 순서 v6 {[r['id'] for r in wv['rows']]} py {[r['id'] for r in got]}")
            continue
        for w, g in zip(wv["rows"], got):
            if w["cells"] != g["cells"] or w["cls"] != g["cls"] or w["next"] != g["next"]:
                errs.append(f"{wv['status']} '{wv['q']}' {w['id']}: v6 {w} py {g}")
    k = dict(G["list"]["kpis"])
    late_n = k.pop("lateN")
    assert V.inv_kpis(db) == k
    from qis.domain.defect_list import inv_late_n
    assert inv_late_n(db) == late_n
    for w in G["list"]["steps"]:
        st = V.inv_steps(db, db.by_id("defects", w["id"]))
        got = [{"cls": (x["state"] + (" late" if x["late"] else "")).strip(), "text": x["text"]} for x in st]
        want = [{"cls": x["cls"].strip(), "text": x["text"]} for x in w["steps"]]
        if got != want:
            errs.append(f"단계 막대 {w['id']}: v6 {want} py {got}")
    assert not errs, "\n".join(errs[:20])


def test_views_cover_cases():
    vs = {(v["status"], v["q"]): v for v in G["list"]["views"]}
    assert len(vs) == len(VIEWS)
    assert all(vs[(st, "")]["rows"] for st in ("open", "late", "done", "all"))
    assert {r["next"] for v in G["list"]["views"] for r in v["rows"]} >= {"req", "reply", "judge"}
