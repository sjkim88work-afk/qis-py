"""이슈 목록 골든 — v6.1 화면이 읽은 직후 그린 이슈 목록 · 윗줄 숫자 · 상태 · 후속 건 · '오늘 챙길 일' 과
이 프로그램(qis/domain/issue.py)이 같은지.

거르기 16가지(상태 · 발견 위치 · 긴급 · 검색)의 결과 · 순서, 줄마다 칸 글 9개 · 배지 색 · 늦은 줄, 윗줄 네 칸,
이슈마다 상태 · 안 끝난 후속 건 · 후속 건 수 · 분류 대기 · 2일 넘음 · 긴급 · 종결 대기, 대시보드 '오늘 챙길 일' 의 이슈 줄.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import issue as I

G = json.loads((Path(__file__).parent / "golden" / "issuelist_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in G["sets"]}


def db_of(name) -> Db:
    return Db.from_records(SETS[name]["records"], today=G["today"], now=G["now"])


def _flt(f: dict) -> I.IssueFilter:
    return I.IssueFilter(status=f.get("status", ""), src=f.get("src", ""), hot=bool(f.get("hot")), q=f.get("q", ""))


@pytest.mark.parametrize("name", list(SETS))
def test_list_same_as_v6(name):
    db, out, errs = db_of(name), SETS[name]["out"], []
    for w in out["filt"]:
        got = [i["id"] for i in I.filter_issues(db, _flt(w["f"]))]
        if got != w["ids"]:
            errs.append(f"거르기 {w['f']}: v6 {w['ids'][:8]}… ({len(w['ids'])}) py {got[:8]}… ({len(got)})")
        if not got and w["empty"] != I.EMPTY:
            errs.append(f"빈 목록 글: {w['empty']!r}")
    rows = I.filter_issues(db, I.IssueFilter(status=""))
    assert [i["id"] for i in rows] == [r["id"] for r in out["rows"]]
    for i, w in zip(rows, out["rows"]):
        c = I.cells(db, i)
        got = {"cells": [I.cell_text(x) for x in c["cells"]], "badges": [I.cell_badges(x) for x in c["cells"]], "late": c["late"]}
        for k in got:
            if got[k] != w[k]:
                if k in ("cells", "badges"):
                    errs += [f"{i['id']} 칸 {I.HEAD[n]}: v6={a!r} py={b!r}" for n, (a, b) in enumerate(zip(w[k], got[k])) if a != b]
                else:
                    errs.append(f"{i['id']} {k}: v6={w[k]!r} py={got[k]!r}")
    got_k = [{"l": k["l"], "v": str(k["v"]), "s": k["s"], "cls": k["cls"]} for k in I.kpis(db)]
    if got_k != out["kpis"]:
        errs.append(f"윗줄: v6={out['kpis']} py={got_k}")
    assert not errs, f"{len(errs)}건 다름 (앞 25건):\n" + "\n".join(errs[:25])


@pytest.mark.parametrize("name", list(SETS))
def test_status_and_follow_same_as_v6(name):
    db, out, errs = db_of(name), SETS[name]["out"], []
    for w in out["per"]:
        i = db.by_id("issues", w["id"])
        L = I.links(db, i)
        got = {"id": w["id"], "st": I.status(db, i), "follow": I.open_follow(db, i), "n": [len(L["ds"]), len(L["ns"]), len(L["cs"]), len(L["qs"])],
               "wait": I.wait(db, i), "stale": I.stale(db, i), "hot": I.hot(i), "closeWait": I.close_wait(db, i)}
        if got != w:
            errs.append(f"v6={json.dumps(w, ensure_ascii=False)}\n py={json.dumps(got, ensure_ascii=False)}")
    got_d = [{"tag": x["tag"], "cls": x["cls"], "id": x["id"], "link": x["link"], "text": " — " + x["text"]} for x in I.dash_items(db)]   # v6: 링크 — 설명
    if got_d != out["dash"]:
        errs.append(f"오늘 챙길 일: v6={out['dash'][:3]} py={got_d[:3]} ({len(out['dash'])}/{len(got_d)})")
    if I.wait_n(db) != out["waitN"]:
        errs.append(f"메뉴 숫자 v6={out['waitN']} py={I.wait_n(db)}")
    assert not errs, f"{len(errs)}건 다름 (앞 10건):\n" + "\n".join(errs[:10])


def test_golden_covers():
    per = [p for s in G["sets"] for p in s["out"]["per"]]
    assert {p["st"] for p in per} == {"접수", "조사 중", "분류 완료", "종결 대기", "종결"}
    assert all(any(p[k] for p in per) for k in ("wait", "stale", "hot", "closeWait"))
    assert any(p["n"][0] > p["n"][1] > 0 for p in per)              # 같은 NCR 의 불량 두 건
    assert any(p["n"][1] for p in per) and any(p["n"][2] for p in per) and any(p["n"][3] for p in per)
    assert any(any(x.endswith("신속대응 진행 중") for x in p["follow"]) for p in per)
    rows = [r for s in G["sets"] for r in s["out"]["rows"]]
    blob = "\n".join("\n".join(r["cells"]) for r in rows)
    for word in ("접수 · 분류 대기", "종결 · 이상 없음", "품목 미정", "CC/SC", "1,200EA", "12,345EA", "3.5EA", "신속대응 1", "오전", "야간", "NaN"):
        assert (word in blob) == (word != "NaN"), word
    assert any(r["late"] for r in rows)
    assert {d["tag"] for s in G["sets"] for d in s["out"]["dash"]} == {"격리 확인", "이슈 분류 대기", "이슈 종결 대기"}
    assert any(not w["ids"] for s in G["sets"] for w in s["out"]["filt"])
