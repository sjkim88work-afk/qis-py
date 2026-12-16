"""KPI 골든 — v6.1 의 renderKpi (연도 · 단추 · 안내 · 숨긴 KPI · 종합 점수 · KPI 칸 · 추이 그림 · 실적 표) · kpiRows · kpiChart ·
exportKpiCSV 가 이 프로그램 (qis/domain/kpi.py) 과 같은지.

골든: tools/make_kpi_golden.py 가 qis-desktop 6fe15b7 을 크롬에서 돌려 적은 tests/golden/kpi_v61.json
(묶음: 기본 · 설정 · 달성 · 이상1~3 · 빈). 달 · 누계 · 분기 · 연간 · 목표 · 달성률은 같은 숫자 (소수까지), 그림은 SVG 글자 그대로,
엑셀은 파일 이름 · 바이트를 비교.
"""
from __future__ import annotations

import base64
import copy
import json
import re
import sys
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import kpi as K

NAN = "<NaN>"        # 골든의 숫자 NaN (크롬이 넘긴 NaN 을 json 이 NaN 으로 적음) — 글 안의 'NaN' 과 가름
GOLD = json.loads((Path(__file__).parent / "golden" / "kpi_v61.json").read_text(encoding="utf-8"),
                  parse_constant=lambda c: NAN if c == "NaN" else float(c.replace("Infinity", "inf")))
NOW = GOLD["now"]
SETS = {s["name"]: s for s in GOLD["sets"]}
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import make_kpi_golden as MK  # noqa: E402


def _ws(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def records(name: str) -> list[dict]:
    return MK.records(copy.deepcopy(GOLD["base"]), SETS[name]["plan"])


def db_of(name: str) -> Db:
    return Db.from_records(records(name), today=GOLD["today"], now=NOW)


def _nan(x):
    """숫자 NaN 만 골든과 같은 표시로 (글 안의 'NaN' 은 그대로)."""
    if isinstance(x, float) and x != x:
        return NAN
    if isinstance(x, dict):
        return {k: _nan(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_nan(v) for v in x]
    return x


def jj(x):
    return json.loads(json.dumps(_nan(x), ensure_ascii=False))


def _cases(kind):
    return [pytest.param(n, i, id=f"{n}-{kind}{i}") for n, s in SETS.items() for i in range(len(s["out"][kind]))]


def test_plan_matches_tool():
    """골든을 만든 계획과 지금 도구의 계획이 같음 (도구를 고치고 골든을 다시 만들지 않은 경우를 잡음)."""
    assert [(n, jj(o)) for n, o in MK.sets()] == [(s["name"], s["plan"]) for s in GOLD["sets"]]


@pytest.mark.parametrize("name,i", _cases("rows"))
def test_rows(name, i):
    g = SETS[name]["out"]["rows"][i]
    db = db_of(name)
    rows = K.kpi_rows(db, g["y"])
    got = [{"key": r["key"], "name": r["name"], "auto": r["auto"], "unit": r["unit"], "dir": r["dir"], "kind": r["kind"], "agg": r["agg"],
            "group": r["group"], "weight": r["weight"], "period": r["period"], "hide": r["hide"], "months": r["months"], "cum": r["cum"],
            "quarters": r["quarters"], "year": r["year"], "target": r["target"], "rate": K.kpi_rate(r)} for r in rows]
    assert jj(got) == g["rows"]
    assert K.kpi_years(db) == g["years"]


def view_out(db: Db, y: str, sel) -> dict:
    """골든의 한 화면과 같은 모양으로."""
    v = K.view(db, y, sel)
    tiles = []
    if v["score"]:
        t = v["score"]
        tiles.append({"cls": "kpi " + t["cls"], "l": t["l"], "v": t["v"], "s": t["s"], "red": t["red"], "title": t["title"], "key": None})
    for t in v["tiles"]:
        tiles.append({"cls": f"kpi go {t['cls']} {'on' if t['on'] else ''}", "l": _ws(t["l"]), "v": _ws(t["v"]), "s": _ws(t["s"]), "red": "",
                      "title": t["title"], "key": t["key"]})
    ch = None
    if v["chart"]:
        r = v["row"]
        ch = {"h3": _ws(v["chart"]["h3"] + " 수정"), "edit": [["수정", r["key"]]], "note": _ws(v["chart"]["note"]),
              "svg": [[K.kpi_chart_svg(r, 620), K.kpi_chart_svg(r, 1000), 230]]}
    ths = ([["구분", ""], ["KPI", ""], ["가중치", "n"], ["주기", ""], ["단위", ""], ["연간 목표", "n"]] + [[f"{i + 1}월", "n"] for i in range(12)]
           + [["연간", "n"], ["달성률", "n"], ["점수", "n"], ["", "noprint"]])
    trs = []
    for t in v["trs"]:
        tds = []
        if t["span"]:
            tds.append([t["group"] or "-", "kgrp", str(t["span"]), "", "", None, None, []])
        tds.append([_ws(t["name"] + (" 직접 입력" if t["custom"] else "")), "", "", "", "bg mut" if t["custom"] else "", [t["key"], t["tip"]], None, []])
        tds += [[t["weight"], "n", "", "", "", None, None, []], [t["period"], "", "", "", "", None, None, []], [t["unit"], "", "", "", "", None, None, []],
                [t["target"], "n", "", "", "", None, None, []]]
        for c in t["cells"]:
            cum = [c["cum"]["t"], "kcum " + {"ok": "kok", "bad": "kbad"}.get(c["cum"]["hit"], "")] if c["cum"] else None
            tds.append([_ws(c["v"] + (c["cum"]["t"] if c["cum"] else "")), "n", "", "3" if c["span"] == 3 else "",
                        {"ok": "kok", "bad": "kbad"}.get(c["hit"], ""), None, cum, []])
        tds += [[t["year"], "n", "", "", "", None, None, []],
                [t["rate"], "n", "", "", ("bg ok" if t["rate_ok"] else "bg bad") if t["rate"] else "", None, None, []],
                [t["pts"], "n", "", "", "", None, None, []], ["수정", "noprint", "", "", "", None, None, [["수정", t["key"]]]]]
        trs.append({"cls": "ksel" if t["sel"] else "", "tds": tds})
    btns = ([["설정표 예시 넣기", "b"]] if v["preset"] else []) + [["KPI 추가", "b p"], ["엑셀", "b"]]
    return {"years": [[y_, i == v["year_ix"]] for i, y_ in enumerate(v["years"])], "btns": btns,
            "help": K.HELP + (("숨긴 자동 KPI: " + " · ".join(n for n, _ in v["hid"])) if v["hid"] else ""),
            "hid": [list(x) for x in v["hid"]], "h3": v["h3"], "tiles": tiles, "chart": ch, "ths": ths, "trs": trs}


@pytest.mark.parametrize("name,i", _cases("views"))
def test_view(name, i):
    g = SETS[name]["out"]["views"][i]
    got = view_out(db_of(name), g["y"], g["sel"])
    for k in ("years", "btns", "help", "hid", "h3", "tiles", "ths"):
        assert jj(got[k]) == g[k], k
    if g["chart"] is None:
        assert got["chart"] is None
    else:
        for k in ("h3", "edit", "note"):
            assert got["chart"][k] == g["chart"][k], k
        assert got["chart"]["svg"] == g["chart"]["svg"]
    assert len(got["trs"]) == len(g["trs"])
    for a, b in zip(jj(got["trs"]), g["trs"]):
        assert a == b, b["tds"][0]


@pytest.mark.parametrize("name,i", _cases("exp"))
def test_export(name, i):
    g = SETS[name]["out"]["exp"][i]
    n, b = K.export_kpi(db_of(name), g["y"])
    assert [[n, base64.b64encode(b).decode()]] == g["files"]


def test_reads_without_changing_settings():
    """v6 kpiCfg 는 settings.kpi 를 고쳐 두지만 여기서는 읽기만 함 (저장은 추가 · 수정에서)."""
    for name in ("이상1", "이상2", "빈"):
        db = db_of(name)
        before = json.dumps(db.settings, ensure_ascii=False, sort_keys=True)
        K.view(db, None, None)
        K.export_kpi(db, None)
        assert json.dumps(db.settings, ensure_ascii=False, sort_keys=True) == before
