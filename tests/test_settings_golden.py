"""설정 화면 골든 — v6.1 renderData (옵션 탭 여덟) · setS · setFx · setImpact 가 이 프로그램 (qis/domain/settings.py) 과 같은지.

골든: tools/make_settings_golden.py 가 qis-desktop 6fe15b7 을 크롬에서 돌려 적은 tests/golden/settings_v61.json (묶음: 기본 · 설정 · 이상).
화면은 칸 묶음 · 줄 (제목 · 설명 글 그대로) · 칸 나무 (태그 · 속성 · 보이는 값 · 고른 항목) 를 견줌.
바꾸기는 그 칸 (onchange 글이 같은 칸) 에 브라우저가 받은 값을 넣고, 설정 전체를 JSON 글자까지 · 안내 글을 견줌.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import settings as ST

GOLD = json.loads((Path(__file__).parent / "golden" / "settings_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in GOLD["sets"]}
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import make_settings_golden as MS  # noqa: E402

MOVED = {   # v7 에서 대시보드를 없애며 고친 글 (2026-12-30) — v6.1 글 → 지금 글
    "상단 바, 대시보드 보고서": "상단 바, 주간·월간 보고서",
    "판정하지 못하면 대시보드에": "판정하지 못하면 협력사 F/U 내부 탭의 ‘오늘 챙길 일’에",
    "이상이면 대시보드와": "이상이면 협력사 F/U 내부 탭의 ‘오늘 챙길 일’과",
    "초과하면 대시보드에": "초과하면 협력사 F/U 내부 탭의 ‘오늘 챙길 일’에",
}


def moved(x):
    """골든 안의 v6.1 글을 지금 글로."""
    t = json.dumps(x, ensure_ascii=False)
    for a, b in MOVED.items():
        t = t.replace(a, b)
    return json.loads(t)


def records(name: str) -> list[dict]:
    return MS.records(SETS[name]["settings"])


def db_of(name: str) -> Db:
    return Db.from_records(records(name), today=GOLD["today"], now=GOLD["now"])


def strict(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def test_plan_matches_tool():
    assert GOLD["tabs"] == MS.TABS and GOLD["acts"] == json.loads(json.dumps(MS.ACTS))
    assert [(n, json.loads(json.dumps(s))) for n, s in MS.sets()] == [(s["name"], s["settings"]) for s in GOLD["sets"]]


@pytest.mark.parametrize("name,tab", [(n, t) for n in SETS for t in GOLD["tabs"]])
def test_view(name, tab):
    g = moved(next(v["view"] for v in SETS[name]["out"]["views"] if v["tab"] == tab))
    v = ST.view(db_of(name), tab)
    assert v["title"] == g["title"] and v["nav"] == g["nav"] and v["help"] == g["help"]
    assert len(v["groups"]) == len(g["groups"])
    for a, b in zip(v["groups"], g["groups"]):
        assert a["h"] == b["h"]
        assert len(a["rows"]) == len(b["rows"]), [r["t"] for r in a["rows"]]
        for x, y in zip(a["rows"], b["rows"]):
            assert x == y


def run_act(db: Db, tab: str, typed: list) -> tuple[list, list]:
    """골든의 걸음마다: 그 칸을 찾아 값을 넣고, 저장된 것처럼 메모리에 넣음. 돌려줌: (안내, 걸음마다 찾은 칸 글)."""
    toasts, found = [], []
    for t in typed:
        v = ST.view(db, tab)
        if t is None:
            found.append(None)
            continue
        node = ST.find(v, t[0])
        found.append(node["a"]["onchange"] if node else None)
        r = ST.apply(db, node, t[1])
        toasts += r.toasts
        for coll, rid, data in r.changes:
            db.put(coll, data, rid)
    return toasts, found


@pytest.mark.parametrize("name,i", [pytest.param(n, i, id=f"{n}-{i}") for n in SETS for i in range(len(GOLD["acts"]))])
def test_act(name, i):
    g = SETS[name]["out"]["acts"][i]
    db = db_of(name)
    before = copy.deepcopy(db.settings)
    # 골든에서 칸을 못 찾은 걸음은 여기서도 없어야 함
    for (needle, _), t in zip(g["steps"], g["typed"]):
        if t is None:
            assert ST.find(ST.view(db, g["tab"]), needle) is None
    toasts, found = run_act(db, g["tab"], g["typed"])
    assert found == [t[0] if t else None for t in g["typed"]]
    assert toasts == g["toasts"]
    assert strict(db.settings) == strict(g["settings"])
    if all(t is None for t in g["typed"]):
        assert db.settings == before


def test_settings_lists_use_js_string():
    """v6 migrate: 목록 설정은 .map(String) — 5.0 → '5', true → 'true' (node 로 확인한 값)."""
    from qis.domain.model import normalize_settings
    got = normalize_settings({"owners": [5.0, True, 1, [1, None, 2], {"a": 1}, "x", 1.5, -0.0, 1e21, None, ""]})["owners"]
    assert got == ["5", "true", "1", "1,,2", "[object Object]", "x", "1.5", "0", "1e+21"]


def test_impact_not_number_is_json_null():
    """v6 setImpact: +v 가 NaN 이면 JSON 에는 null (NaN 을 쓰면 v6 이 읽지 못하는 JSON 이 됨)."""
    db = db_of("기본")
    r = ST.set_impact(db, "치수", "abc")
    assert r.settings["impactMap"]["치수"] is None
    data = next(d for c, i, d in r.changes if c == "doc")
    json.dumps(data, allow_nan=False)
    assert ST.set_impact(db, "치수", "3").settings["impactMap"]["치수"] == 3
