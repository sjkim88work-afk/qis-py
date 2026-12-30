"""NCR 목록 골든 — v6.1 화면이 읽은 직후(migrate → lockSev → czSyncAll) 보이는 목록과, 이 프로그램이 읽은 직후(동기화 켬) 만드는 목록이 같은지.

거르기 24가지의 결과 · 순서, 줄마다 칸 글 13개 · 배지의 색 · 단추 · 지연 줄 · 여는 화면, 단계 막대(상태 · 지연 · 글), 차종.
읽은 직후의 판정(불량 등급 · 단계 · 등급 고정, NCR 의 FAR, RCA 의 NCR 흐름)도 비교한다.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import ncr_list as N
from qis.domain import rules as R

G = json.loads((Path(__file__).parent / "golden" / "ncrlist_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in G["sets"]}


pytestmark = pytest.mark.usefixtures("v61_rules")   # v6.1 과 같은지 보는 시험


def db_of(name) -> Db:
    return Db.from_records(SETS[name]["records"], today=G["today"], now=G["now"])     # 읽을 때의 동기화 켬 (v6 화면과 같게)


@pytest.mark.parametrize("name", list(SETS))
def test_list_same_as_v6(name):
    db, out, errs = db_of(name), SETS[name]["out"], []
    for w in out["filt"]:
        f = w["f"]
        got = [n["id"] for n in N.filter_ncrs(db, N.NcrFilter(status=f.get("status", ""), q=f.get("q", ""), sup=f.get("sup", ""),
                                                              type=f.get("type", ""), frm=f.get("from", ""), to=f.get("to", "")))]
        if got != w["ids"]:
            errs.append(f"거르기 {f}: v6 {len(w['ids'])}건 py {len(got)}건")
    rows = N.filter_ncrs(db, N.NcrFilter(status=""))
    assert [n["id"] for n in rows] == [r["id"] for r in out["rows"]]
    assert f"{len(rows)}/{len(db.ncrs)}건" == out["sum"]
    for n, w in zip(rows, out["rows"]):
        c = N.cells(db, n)
        got = {"cells": [N.cell_text(x) for x in c["cells"]], "badges": [N.cell_badges(x) for x in c["cells"]], "buttons": c["buttons"],
               "late": c["late"], "mode": c["mode"]}
        for k in got:
            if got[k] != w[k]:
                if k in ("cells", "badges"):
                    errs += [f"{n['id']} 칸 {N.HEAD[i]}: v6={a!r} py={b!r}" for i, (a, b) in enumerate(zip(w[k], got[k])) if a != b]
                else:
                    errs.append(f"{n['id']} {k}: v6={w[k]!r} py={got[k]!r}")
    for w in out["steps"]:
        n = db.by_id("ncrs", w["id"])
        r = N.ncr_steps(db, n)
        got = {"id": w["id"], "cur": r["cur"], "closed": r["closed"], "bad": r["bad"], "models": N.ncr_models(db, n), "mini": N.mini(db, n),
               "S": [{"l": x["l"], "state": x["state"], "late": bool(x["late"]), "skip": bool(x.get("skip")), "text": N.step_text(db, x)} for x in r["S"]]}
        if got != w:
            errs.append(f"단계 {w['id']}: v6={json.dumps(w, ensure_ascii=False)} py={json.dumps(got, ensure_ascii=False)}")
    assert not errs, f"{len(errs)}건 다름 (앞 25건):\n" + "\n".join(errs[:25])


@pytest.mark.parametrize("name", list(SETS))
def test_read_time_sync_same_as_v6(name):
    """읽은 직후: 등급 고정(lockSev) · FAR 맞춤 · RCA 동기화가 v6 화면과 같은지."""
    db, w = db_of(name), SETS[name]["out"]["read"]
    by = lambda rows: {r["id"]: r for r in rows}  # noqa: E731
    got_d = by({"id": d["id"], "grade": R.sev_of(db, d)["grade"], "stage": R.def_stage(db, d)["label"],
                "lock": d["sevLock"]["auto"] if d.get("sevLock") else None} for d in db.defects)
    assert got_d == by(w["defects"])
    assert by({"id": n["id"], "far": n.get("far") or None} for n in db.ncrs) == by(w["ncrs"])
    got_c = by({"id": c["id"], "st": c.get("_ncrSt") or None, "ball": c.get("Ball") or "", "next": c.get("NextAction") or "",
                "qty": c.get("DefectQty")} for c in db.c["cases"])
    assert got_c == by(w["cases"])
    assert any(r["lock"] for r in w["defects"]) and any(r["far"] for r in w["ncrs"]) and any(r["st"] for r in w["cases"])


def test_golden_covers_cells():
    rows = [r for s in G["sets"] for r in s["out"]["rows"]]
    blob = "\n".join("\n".join(r["cells"]) for r in rows)
    for word in ("FAR 지연", "FAR 재분석 요청", "에스컬레이션", "통보 지연", "미통보", "(일자 미기록)", "대책 요청 ", "D3 봉쇄 지연", "재회신 ", "독촉 ",
                 "지연접수", "점 반려", "재발", "현장 감사", "D-day", "D+"):
        assert word in blob, word
    assert "(2회)" in blob and "B2\nB10" in blob
    cls = {(b[0], b[1][:2]) for r in rows for c in (r["badges"][8], r["badges"][10]) for b in c}
    assert {("bad", "D+"), ("warn", "D-"), ("mut", "D-")} <= cls
    assert {b for r in rows for b in r["buttons"]} >= {"통보 완료", "회신 접수", "재회신 접수", "발행 정보", "회신", "검증"}
    assert {r["mode"] for r in rows} == {"issue", "reply", "verify"} and any(r["late"] for r in rows)
    steps = [x for s in G["sets"] for st in s["out"]["steps"] for x in st["S"]]
    assert any(x["skip"] for x in steps) and any(x["late"] for x in steps) and any("오늘" in x["text"] for x in steps)
