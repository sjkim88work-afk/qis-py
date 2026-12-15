"""RCA 목록 · 조치 목록 골든 — v6.1 czRender · czViewCases · czViewActions 의 단추 · 거르기 · 줄 · 칸 모양과 czCSV 의 CSV 글이
qis/domain/rca_list.py 와 같은지.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import rca_list as RL

GOLD = json.loads((Path(__file__).parent / "golden" / "rca_list_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in GOLD["sets"]}


def W(t) -> str:
    return re.sub(r"\s+", " ", t or "").strip()


@pytest.fixture(scope="module", params=list(SETS))
def case(request):
    s = SETS[request.param]
    return s["name"], Db.from_records(s["records"], today=GOLD["today"], now=GOLD["now"]), s["out"]


def cells(r: dict) -> list[str]:
    """화면 칸 글 (v6 textContent 를 공백 정리한 것)."""
    return [W(x) for x in (
        r["no"], r["title"], f"{r['part'][0]} {r['part'][1]}" if r["part"] else "-", r["sup"] or "-",
        (f"{r['ncr']} " if r["ncr"] else "") + (f"불량 {r['nd']}" if r["nd"] else ""), r["tier"], r["stage"], r["status"], r["ball"], r["next"],
        r["recheck"]["t"] + (" 2일 뒤 다시 보기" if r["bump"] else ""), r["target"]["t"] + (r["late"]["t"] if r["late"] else ""), r["days"])]


def test_cases(case):
    name, db, out = case
    seg = [{"v": v, "t": W(f"{t} {n}" if n else t), "on": v == "cases"} for v, t, n in RL.seg(db)]
    for g in out["cases"]:
        f = RL.RcaFilter(**{**RL.RcaFilter().__dict__, **g["f"]})
        assert g["seg"] == seg and g["h1"] == "RCA · 사내 8D" and g["sub"] == RL.SUB and g["head"] == RL.HEAD
        assert [s["opts"] for s in g["sel"]] == [[["", "상태 전체"]] + [[x, x] for x in RL.STATUS], [["", "단계 전체"]] + [[x, x] for x in RL.CZ_STAGES],
                                                 [["", "TIER 전체"]] + [[x, x] for x in RL.TIERS], [["", "공 전체"]] + [[x, x] for x in RL.BALL],
                                                 [["", "지연 전체"], ["1", "지연만"]]]
        assert [s["v"] for s in g["sel"]] == [f.status, f.stage, f.tier, f.ball, f.late] and g["q"] == f.q
        k = RL.cz_counts(db)
        assert g["todo"] == [{"t": f"내가 볼 것 {k['mine']}", "on": f.todo == "mine"}, {"t": f"독촉 {k['chase']}", "on": f.todo == "chase"}]
        assert g["start"] == (not db.c["cases"])
        rows = RL.case_rows(db, f)
        if not rows:
            assert g["rows"] == [{"empty": RL.EMPTY}], (name, g["f"])
            continue
        assert [r["id"] for r in rows] == [x["id"] for x in g["rows"]], (name, g["f"])
        for r, x in zip(rows, g["rows"]):
            assert cells(r) == x["cells"], (name, g["f"], r["id"])
            assert r["is_late"] == x["late"] and (r["part"] is None) == x["partMuted"] and (not r["sup"]) == x["supMuted"]
            assert (r["ncr"], f"불량 {r['nd']}" if r["nd"] else "") == (x["ncr"], x["nd"])
            assert x["tier"]["cls"] == f"badge {r['tier_cls']}" and x["st"]["cls"] == f"badge {r['st_cls']}" and x["ballMe"] == r["ball_me"]
            assert (r["recheck"]["cls"], r["recheck"]["t"]) == (x["recheck"]["cls"], W(x["recheck"]["t"])), (name, r["id"])
            assert (r["target"]["cls"], r["target"]["t"]) == (x["target"]["cls"], W(x["target"]["t"])), (name, r["id"])
            assert x["bump"] == (RL.BUMP_TIP if r["bump"] else None)
            assert x["lateBg"] == ({**r["late"], "t": W(r["late"]["t"])} if r["late"] else None)


def test_actions(case):
    name, db, out = case
    for g in out["acts"]:
        if g["owners"] == 0:
            db.settings["owners"] = []
        else:
            db.settings["owners"] = json.loads(json.dumps(next(r["data"] for r in SETS[name]["records"] if r["coll"] == "doc" and r["id"] == "settings")
                                                          .get("owners", []))) if SETS[name]["records"] else []
        assert g["h1"] == "조치" and g["sub"] == RL.ACT_SUB and g["head"] == RL.ACT_HEAD
        assert g["tabs"] == [{"v": v, "t": t, "on": v == g["v"]} for v, t in RL.ACT_FILTS]
        assert g["note"] == RL.act_note(db, g["v"]), (name, g["owners"], g["v"])
        rows = RL.act_rows(db, g["v"])
        if not rows:
            assert g["rows"] == [{"empty": RL.ACT_EMPTY}], (name, g["v"])
            continue
        got = [{"case": r["case"], "caseId": r["case_id"], "del": r["id"], "lateStyle": r["late"],
                **{k: r[k] for k in ("Title", "Assignee", "ExternalOwner", "DueDate", "DoneDate")},
                "Category": RL.opt_shown(RL.ACT_CAT, r["Category"]), "ActionStatus": RL.opt_shown(RL.ACT_STATUS, r["ActionStatus"])} for r in rows]
        want = [{**x, "case": W(x["case"])} for x in g["rows"]]
        assert got == want, (name, g["owners"], g["v"])
    db.settings.clear()


def test_csv(case):
    name, db, out = case
    for which, g in out["csv"].items():
        fn, text = RL.csv_text(db, which)
        assert fn == g["name"]
        assert text == g["text"], (name, which, next((i, a, b) for i, (a, b) in enumerate(zip(text.split("\r\n"), g["text"].split("\r\n"))) if a != b)
                                   if text != g["text"] else None)


def test_bump(case):
    from qis.domain import rca_case as C
    name, db, out = case
    for c in db.c["cases"][:2]:
        d = C.bump(db, c["id"], GOLD["now"])
        new = d.case
        assert new["RecheckDate"] == "2026-12-17" and new["updatedAt"] == GOLD["now"] and d.toast == "재확인일을 2026-12-17로 옮겼습니다. 목표 종결일은 그대로입니다."
        assert ("cases", c["id"], new) in d.changes and db.by_id("cases", c["id"]) is c      # 저장 전에는 메모리 그대로


def test_golden_covers():
    R = [x for s in GOLD["sets"] for g in s["out"]["cases"] for x in g["rows"] if "id" in x]
    assert {x["recheck"]["cls"] for x in R} >= {"late", "today", "", "muted"} and {x["target"]["cls"] for x in R} >= {"late", "", "muted"}
    assert any(x["bump"] for x in R) and any(x["lateBg"] for x in R) and any(x["partMuted"] for x in R) and any(not x["partMuted"] for x in R)
    assert any(x["ballMe"] for x in R) and any(x["ncr"] for x in R)
    A = [x for s in GOLD["sets"] for g in s["out"]["acts"] for x in g["rows"] if "del" in x]
    assert any(x["lateStyle"] for x in A) and any(x["Assignee"] for x in A)
    assert any('"' in s["out"]["csv"]["cases"]["text"] for s in GOLD["sets"])
    assert GOLD["source"] == "qis-desktop 6fe15b7"
