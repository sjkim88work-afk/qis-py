"""협력사 품질 골든 — v6.1 의 협력사별 품질 현황 (supStats · renderSup · 정렬 msSort), 월별 입고수량 현황 (rcvOverview),
협력사 품질 이력 카드 (supDetail), 연락처 카드 (contactCard) 가 이 프로그램 (qis/domain/sup.py) 과 같은지.

골든: tools/make_sup_golden.py 가 qis-desktop 6fe15b7 을 크롬에서 돌려 적은 tests/golden/sup_v61.json (묶음 셋: 기본 · 협력사 · 빈).
목록은 기간 · 정렬마다 모든 칸 글 · 배지 · 줄 순서 · 제목 줄 · 도움말, 입고 현황은 연도 · 정렬마다 모든 칸 · 흐린 칸 · 합계 줄,
이력 카드는 연락처 · 그림표에 넘기는 값 · 불량 · NCR 이력, 연락처 카드는 줄 순서 · 종료 표시 · 전화 · 메일 주소 · 변경 이력을 비교.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import sup as SU

GOLD = json.loads((Path(__file__).parent / "golden" / "sup_v61.json").read_text(encoding="utf-8"))
NOW = GOLD["now"]
SETS = {s["name"]: s for s in GOLD["sets"]}


def _ws(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def db_of(name: str) -> Db:
    return Db.from_records(SETS[name]["records"], today=GOLD["today"], now=NOW)


def _rows(rs: list[dict]) -> list[dict]:
    return [{"cells": [_ws(c) for c in r["cells"]], "badges": r["badges"], "cs": r["cs"], "op": r["op"]} for r in rs]


def _cases(kind):
    return [pytest.param(n, i, id=f"{n}-{kind}{i}") for n, s in SETS.items() for i in range(len(s["out"][kind]))]


# ---- 협력사별 품질 현황 ----
def list_out(db: Db, g: dict) -> dict:
    f = SU.SupFilter(frm=g["from"], to=g["to"], k=g["k"], d=g["d"])
    xs = SU.rows(db, f)
    rows = []
    for x in xs:
        cs = SU.cells(db, x)
        rows.append({"cells": [_ws(f"{c['t']} {c.get('sub', '')}") for c in cs],
                     "badges": [[[c["cls"], _ws(c["t"])]] if c["cls"] else [] for c in cs], "cs": None, "op": ""})
    if not rows:
        rows = [{"cells": [SU.EMPTY], "badges": [[]], "cs": "19", "op": ""}]
    ths = [[f"{lab}{'▲' if f.k == k and f.d > 0 else '▼' if f.k == k else '↕'}", (f"{tip} · " if tip else "") + "클릭해서 정렬",
            f"srt {'n' if n else ''}{' on' if f.k == k else ''}"] for k, lab, n, tip in SU.HEAD]
    return {"help": SU.help_text(db), "sum": SU.summary(len(xs)), "ths": ths, "rows": rows, "ids": [x["s"]["id"] for x in xs]}


@pytest.mark.parametrize("name,i", _cases("lists"))
def test_list(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["lists"][i]
    got = list_out(db, g)
    assert got["help"] == g["help"]
    assert got["sum"] == g["sum"]
    assert got["ths"] == g["ths"]
    assert got["ids"] == g["ids"]
    assert got["rows"] == _rows(g["rows"])


# ---- 월별 입고수량 현황 ----
@pytest.mark.parametrize("name,i", _cases("rcv"))
def test_rcv(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["rcv"][i]
    o = SU.rcv_overview(db, g["y"], g["k"], g["d"])
    ys = SU.rcv_years(db)
    # 고른 연도가 목록에 없으면 (기록 없는 연도) 브라우저는 첫 항목을 고른 것으로 보임
    assert [[y, y == o["y"] or (o["y"] not in ys and j == 0)] for j, y in enumerate(ys)] == g["years"]
    assert [f"{lab}{'▲' if g['k'] == k and g['d'] > 0 else '▼' if g['k'] == k else '↕'}" for k, lab in SU.rcv_head()] == g["ths"]
    rows, grey, months = [], [], []
    for x in o["rows"]:
        rows.append({"cells": [_ws(x["s"].get("name"))] + [SU.locale_num(q) if q else "-" for q in x["row"]] + [SU.locale_num(x["tot"])],
                     "badges": [[]] * 14, "cs": None, "op": ""})
        grey += [not q for q in x["row"]]
        months += o["months"]
    if not o["rows"]:
        rows.append({"cells": [SU.RCV_EMPTY], "badges": [[]], "cs": "14", "op": ""})
    rows.append({"cells": ["합계"] + [SU.locale_num(q) if q else "" for q in o["col"]] + [SU.locale_num(o["total"])],
                 "badges": [[]] * 14, "cs": None, "op": "background:#f7f8fa;font-weight:bold"})
    assert rows == _rows(g["rows"])
    assert grey[:40] == g["grey"]
    assert months[:13] == g["months"]


# ---- 연락처 표 ----
def contact_out(rs: list[dict]) -> list[dict]:
    return [{"cells": [_ws(c["role"]), _ws(f"{c['name']} {c['ended']}"), _ws(c["dept"]), _ws(c["phone"]), _ws(c["mobile"]), _ws(c["email"]),
                       _ws(c["note"])],
             "badges": [[], [["mut", c["ended"]]] if c["ended"] else [], [], [], [], [], []], "cs": None,
             "op": "opacity:.55" if c["ended"] else ""} for c in rs]


def hrefs(rs: list[dict]) -> list[str]:
    return [h for c in rs for h in (c["tel"], c["tel2"], c["mail"]) if h]


# ---- 품질 이력 카드 ----
@pytest.mark.parametrize("name,i", _cases("detail"))
def test_detail(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["detail"][i]
    o = SU.detail(db, g["id"], g["from"], g["to"])
    assert o["title"] == g["title"]
    assert _ws(o["help"]) == g["help"]
    assert [o["def_sec"], o["ncr_sec"]] == g["secs"]
    if o["contacts"]:
        assert contact_out(o["contacts"]) == _rows(g["contacts"])
        assert g["noContact"] == ""
    else:
        assert g["contacts"] is None and g["noContact"] == "등록된 연락처 없음"
    assert [{"cells": [_ws(c) for c in r["cells"]], "badges": [[]] * 6, "cs": None, "op": ""} for r in o["defects"]] == _rows(g["defects"])
    assert [{"cells": [_ws(c) for c in r["cells"]] + [r["st"]], "badges": [[], [], [], [[r["cls"], r["st"]]]], "cs": None, "op": ""}
            for r in o["ncrs"]] == _rows(g["ncrs"])
    assert g["charts"] == [{"kind": "pareto", "map": [[k, v] for k, v in o["types"].items()], "unit": "개"},
                           {"kind": "bar", "labels": o["labels"], "series": [{"name": "불량수량", "values": o["values"], "color": "#007A78"}]}]
    assert g["foot"] == ["협력사 정보 수정", "닫기"]


# ---- 연락처 카드 ----
@pytest.mark.parametrize("name,i", _cases("contact"))
def test_contact(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["contact"][i]
    o = SU.contact_card(db, g["id"])
    assert o["title"] == g["title"]
    if o["contacts"]:
        assert contact_out(o["contacts"]) == _rows(g["contacts"])
        assert g["ths"] == SU.C_HEAD
    else:
        assert g["contacts"] is None and g["none"] == "등록된 연락처 없음"
    assert hrefs(o["contacts"]) == g["tels"]
    assert [_ws(f"{x['at']} {x['text']}" + (f" — {x['reason']}" if x["reason"] else "")) for x in o["log"]] == g["log"]
    assert g["logNone"] == ("" if o["log"] else "이력 없음")
    assert g["foot"] == ["수정", "닫기"]


def test_cover():
    """골든이 고른 경우를 다 담았는지 (빈 표 · 정렬 양방향 · 종료 연락처 · 옛 형식 연락처 · 이력 없음)."""
    o = SETS["협력사"]["out"]
    assert {(x["k"], x["d"]) for x in o["lists"]} >= {(k, d) for k, _, _, _ in SU.HEAD for d in (1, -1)}
    assert any(r["op"] for x in o["contact"] for r in (x["contacts"] or []))
    assert any(x["logNone"] for x in o["contact"]) and any(x["log"] for x in o["contact"])
    assert SETS["빈"]["out"]["lists"][0]["rows"][0]["cells"] == [SU.EMPTY]


def test_fixed1_like_js_tofixed():
    """평균 회신(일) 은 v6 toFixed(1) — 실제 2진 값에서 가까운 쪽, 딱 가운데면 큰 쪽 (파이썬 format 은 짝수 쪽)."""
    assert [SU._fixed1(x) for x in (0.25, 2.25, 1.05, 9.95, 3.0, 10 / 3)] == ["0.3", "2.3", "1.1", "9.9", "3.0", "3.3"]


def test_rcv_years_always_has_this_year():
    """입고 기록이 없어도 연도 목록에 올해가 있음 (v6 rcvOverview)."""
    db = db_of("빈")
    db.c["receipts"].clear()
    assert SU.rcv_years(db) == [GOLD["today"][:4]]


def test_avg_reply_cell_uses_tofixed():
    """평균 회신 칸은 v6 toFixed(1) 반올림 (딱 가운데는 큰 쪽)."""
    db = db_of("협력사")
    x = dict(SU.sup_stats(db, "2026-01-01", GOLD["today"])[0], avgReply=0.25)
    assert SU.cells(db, x)[11]["t"] == "0.3"
