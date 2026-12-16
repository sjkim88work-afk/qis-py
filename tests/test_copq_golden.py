"""COPQ 골든 — v6.1 의 renderCopq (연도 · 집계 기준 · 윗줄 일곱 칸 · 비용 미입력 · 구상 미청구 · 미회수 · 이의 관리 · 월별 막대 ·
월별 상세 · 파레토), markNoCost ('비용 없음'), exportCopqCSV · exportClaimCSV 가 이 프로그램 (qis/domain/copq.py) 과 같은지.

골든: tools/make_copq_golden.py 가 qis-desktop 6fe15b7 을 크롬에서 돌려 적은 tests/golden/copq_v61.json (묶음 셋: 기본 · 비용 · 빈).
연도 · 기준마다 모든 칸 글 · 배지 · 줄 순서 · 누르면 여는 불량, 그림표에 넘기는 값 (소수 금액까지 같은 값), '비용 없음' 의 저장 묶음 ·
안내, 엑셀 파일 이름 · 바이트를 비교.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import copq as CQ
from qis.domain.dash_report import js_entries

GOLD = json.loads((Path(__file__).parent / "golden" / "copq_v61.json").read_text(encoding="utf-8"))
NOW = GOLD["now"]
SETS = {s["name"]: s for s in GOLD["sets"]}


def _ws(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def db_of(name: str) -> Db:
    return Db.from_records(SETS[name]["records"], today=GOLD["today"], now=NOW)


def jj(x):
    return json.loads(json.dumps(x, ensure_ascii=False))


def _cases(kind):
    return [pytest.param(n, i, id=f"{n}-{kind}{i}") for n, s in SETS.items() for i in range(len(s["out"][kind]))]


def view_out(db: Db, y: str, basis: str) -> dict:
    """골든의 한 화면과 같은 모양으로."""
    o = CQ.compute(db, y, basis)
    ys = CQ.years(db)
    b = basis or "cost"
    kp = []
    for k in CQ.kpis(o):
        kp.append({"cls": ["kpi"] + ([k["cls"]] if k["cls"] else []), "l": k["l"], "v": k["v"], "s": _ws(k["s"] + k.get("link", "")),
                   "title": k.get("tip", ""), "link": [k["link"]] if k.get("link") else []})

    def lst(h, note, rows, xs, btns):
        if not (o.nc or o.ncl):
            return None
        return {"h3": f"{h} {len(xs)}{note}", "badges": [["warn", str(len(xs))]],
                "rows": [{"cells": [_ws(c) for c in r["cells"]] + [_ws(" ".join(btns))],
                          "ids": [[_ws(r["cells"][0]), r["id"]]] + [[t, r["id"]] for t in btns]} for r in rows] or None,
                "none": "" if xs else "없음"}

    oc = []
    for r in CQ.oc_rows(db, o):
        el = "-" if r["el"] is None else f"{r['el']}일"
        oc.append({"cells": [_ws(x) for x in (r["sup"], r["label"], r["req"], el, r["reqAmt"], r["agree"], r["recv"], r["os"], r["st"] + r["reason"], "관리")],
                   "badges": [[], [], [], [] if r["el"] is None else [[r["el_cls"], el]], [], [], [], [], [[r["st_cls"], r["st"]]], []],
                   "ids": [[_ws(r["label"]), r["id"]], ["관리", r["id"]]]})
    bar = CQ.bar_card(o)
    return {"years": [[x, x == y or (y not in ys and j == 0)] for j, x in enumerate(ys)],
            "bases": [[k, t, k == b] for k, t in CQ.BASES], "btns": ["비용 내역 엑셀", "구상 엑셀"], "help": CQ.help_text(basis), "kpis": kp,
            "nc": lst("비용 미입력", CQ.NC_NOTE, CQ.nc_rows(db, o), o.nc, ["입력", "비용 없음"]),
            "ncl": lst("구상 미청구", CQ.NCL_NOTE, CQ.ncl_rows(db, o), o.ncl, ["청구 입력"]),
            "oc": {"badges": [["bad" if o.os_tot else "mut", f"{CQ.won(o.os_tot)}원"]] + [["inf", f"{k} {CQ.won(v)}"] for k, v in o.os_sup],
                   "ths": CQ.OC_HEAD if oc else [], "rows": oc or None, "none": "" if oc else CQ.OC_EMPTY},
            "detail": {"ths": CQ.DETAIL_HEAD, "rows": CQ.detail_rows(o)},
            "charts": [{"kind": "bar", "labels": bar["labels"], "series": [{k: s[k] for k in ("name", "values", "color")} for s in bar["series"]]},
                       {"kind": "pareto", "map": [list(kv) for kv in js_entries(o.by_sup)], "unit": "원"},
                       {"kind": "pareto", "map": [list(kv) for kv in js_entries(o.by_type)], "unit": "원"}]}


def _gold_view(g: dict) -> dict:
    g = jj(g)
    for k in g["kpis"]:
        k["cls"] = k["cls"].split()
        k["link"] = [a[0] for a in k["link"]]
    for key in ("nc", "ncl"):
        if g[key]:
            g[key]["h3"] = _ws(g[key]["h3"])
            if g[key]["rows"] is not None:
                for r in g[key]["rows"]:
                    r.pop("badges")
    g["oc"].pop("h3")
    g["detail"]["rows"] = [r["cells"] for r in g["detail"]["rows"]]
    return g


@pytest.mark.parametrize("name,i", _cases("views"))
def test_view(name, i):
    db = db_of(name)
    g = _gold_view(SETS[name]["out"]["views"][i])
    got = view_out(db, g["y"], g["basis"])
    for k in ("years", "bases", "btns", "help", "kpis", "nc", "ncl", "oc", "detail", "charts"):
        assert jj(got[k]) == g[k], k


@pytest.mark.parametrize("name,i", _cases("marks"))
def test_mark(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["marks"][i]
    b = CQ.mark_no_cost(db, g["id"], now=NOW)
    assert ([b.message] if b.message else []) == g["toast"]
    assert len(g["changes"]) <= 1
    got = {(c, rid): jj(d) for c, rid, d in b.changes if c == "defects" and rid == g["id"]}
    assert got == {(c, rid): d for c, rid, d in g["changes"]}


@pytest.mark.parametrize("name,i", _cases("exp"))
def test_export(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["exp"][i]
    e = g["e"]
    fn, data = CQ.export_copq(db, e[1]) if e[0] == "copq" else CQ.export_claim(db)
    assert [[fn, base64.b64encode(data).decode()]] == g["files"]


def test_won_coerces_text():
    """v6 won = Math.round(n || 0).toLocaleString — 글자 금액도 숫자로, 숫자가 아니면 NaN (전에는 글자 금액에서 멈췄음)."""
    assert [CQ.won(x) for x in ("80000", "1234.5", "", None, 0, "x", 2.5, -2.5)] == ["80,000", "1,235", "0", "0", "0", "NaN", "3", "-2"]
    # 음수가 0 으로 반올림되면 -0 (Math.round(-0.4) · Math.round('-0')). -0 자체는 n || 0 에서 0 이 됨
    assert [CQ.won(x) for x in (-0.4, "-0", "-0.5", -0.0, -0.6, 0.4)] == ["-0", "-0", "-0", "0", "-1", "0"]
