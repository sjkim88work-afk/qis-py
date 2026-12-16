"""KPI 추가 · 수정 · 삭제 · 예시 골든 — v6.1 의 kpiEdit (창 제목 · 칸 · 값 · 단추) · kpiSave · kpiDel · kpiPreset 가
이 프로그램 (qis/domain/kpi.py) 과 같은지.

골든: tools/make_kpi2_golden.py 가 qis-desktop 6fe15b7 을 크롬에서 돌려 적은 tests/golden/kpi2_v61.json (묶음: 기본 · 설정 · 이상1 · 이상2).
저장은 settings.kpi 전체 (숫자 모양 — 12 와 12.0 — 까지) · 안내 · 고른 KPI, 그리고 설정의 다른 칸이 그대로인지 봄.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import kpi as K

GOLD = json.loads((Path(__file__).parent / "golden" / "kpi2_v61.json").read_text(encoding="utf-8"))
NOW = GOLD["now"]
SETS = {s["name"]: s for s in GOLD["sets"]}
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import make_kpi2_golden as MK2  # noqa: E402
import make_kpi_golden as MK  # noqa: E402
from test_kpi_golden import GOLD as GOLD1  # noqa: E402


def records(name: str) -> list[dict]:
    return MK.records(copy.deepcopy(GOLD1["base"]), SETS[name]["plan"])


def db_of(name: str) -> Db:
    return Db.from_records(records(name), today=GOLD["today"], now=NOW)


def ids_of(uids):
    it = iter(uids)
    return lambda: next(it)


def _cases(kind):
    return [pytest.param(n, i, id=f"{n}-{kind}{i}") for n, s in SETS.items() for i in range(len(s["out"][kind]))]


def strict(x) -> str:
    """JSON 글자 그대로 (키 순서 · 12 와 12.0 까지) — v6 이 저장하는 글과 같은지."""
    return json.dumps(x, ensure_ascii=False)


def test_plan_matches_tool():
    assert [(n, json.loads(json.dumps(o))) for n, o in MK2.sets()] == [(s["name"], s["plan"]) for s in GOLD["sets"]]


def form_out(fm: dict) -> dict:
    """골든의 창 한 벌과 같은 모양으로 (label 글 · input · select · 보이는 칸)."""
    v = fm["vals"]
    sel = lambda name, opts, cur: [name, [[k, t, k == cur] for k, t in opts]]  # noqa: E731
    grp = sel("group", K.GRP_OPTS, v["group"])
    per = sel("period", list(K.KPI_PER.items()), v["period"])
    common_l = ["구분" + "".join(t for _, t in K.GRP_OPTS), "가중치 (%) 종합 점수에 씀 · 비우면 0", "주기" + "".join(K.KPI_PER.values()),
                f"{fm['target_label']} {fm['target_hint']}"]
    common_i = [["weight", "number", v["weight"], ""], ["target", "number", v["target"], ""]]
    if fm["auto"]:
        return {"title": fm["title"], "btns": [["취소", ""], ["저장", "p"]], "help": fm["note"], "h4": "", "labels": common_l + ["이 KPI를 화면에서 숨기기"],
                "inputs": common_i + [["hide", "checkbox", v["hide"], ""]], "selects": [grp, per], "shown": [["kpiM", None], ["kpiQ", None]]}
    q = v["period"] == "q"
    return {"title": fm["title"], "btns": ([["삭제", "d"]] if fm["can_del"] else []) + [["취소", ""], ["저장", "p"]], "help": "",
            "h4": f"{fm['h4']} 비운 칸은 계산에서 뺍니다",
            "labels": ["KPI 이름 *", "단위", "방향" + "".join(K.KPI_DIR.values()), "연간 값 계산" + "".join(K.KPI_AGG.values())] + common_l
            + [f"{i}월" for i in range(1, 13)] + [f"{i}분기" for i in range(1, 5)],
            "inputs": [["name", "text", v["name"], "예: 협력사 방문 진단 / Level up"], ["unit", "text", v["unit"], "예: 건, %, 점"]] + common_i
            + [[k, "number", v[k], ""] for k in K.MONTH_KEYS + K.Q_KEYS],
            "selects": [sel("dir", list(K.KPI_DIR.items()), v["dir"]), sel("agg", list(K.KPI_AGG.items()), v["agg"]), grp, per],
            "shown": [["kpiM", "none" if q else ""], ["kpiQ", "" if q else "none"]]}


@pytest.mark.parametrize("name,i", _cases("edits"))
def test_edit_form(name, i):
    g = SETS[name]["out"]["edits"][i]
    fm = K.edit_form(db_of(name), g["key"], g["y"])
    assert (None if fm is None else form_out(fm)) == g["form"]


def typed(name, g) -> dict:
    """창을 연 값에 골든이 넣은 값 — 브라우저가 type=number 칸에 실제로 받은 글 (typed) 그대로."""
    fm = K.edit_form(db_of(name), g["key"], g["y"])
    f = dict(fm["vals"])
    for k, v in g["typed"]:
        f[k] = v
    for k in ("group", "period", "dir", "agg"):
        if k in g["vals"]:
            f[k] = g["vals"][k]
    return f


@pytest.mark.parametrize("name,i", _cases("saves"))
def test_save(name, i):
    g = SETS[name]["out"]["saves"][i]
    db = db_of(name)
    before = copy.deepcopy(db.settings)
    r = K.kpi_save(db, g["key"], typed(name, g), g["y"], ids_of(g["uids"]))
    if not r.changes:
        assert [r.error] == g["toasts"] and g["kpi"] == (before.get("kpi") if "kpi" in before else None) and g["closed"] == 0
        return
    [(coll, rid, st)] = r.changes
    assert (coll, rid) == ("doc", "settings") and [r.message] == g["toasts"] and r.sel == g["sel"]
    assert strict(st["kpi"]) == strict(g["kpi"])
    assert {k: v for k, v in st.items() if k != "kpi"} == {k: v for k, v in before.items() if k != "kpi"}
    assert db.settings == before                          # 저장 전에는 메모리를 바꾸지 않음


@pytest.mark.parametrize("name,i", _cases("dels"))
def test_delete(name, i):
    g = SETS[name]["out"]["dels"][i]
    db = db_of(name)
    a = K.del_ask(db, g["id"])
    assert ([[a["title"], a["msg"], a["ok"]]] if a else []) == g["asks"]
    if not a or not g["ans"]:
        assert g["kpi"] == db.settings.get("kpi") or not a
        return
    r = K.kpi_del(db, g["id"])
    assert strict(r.changes[0][2]["kpi"]) == strict(g["kpi"]) and [r.message] == g["toasts"]


@pytest.mark.parametrize("name,i", _cases("presets"))
def test_preset(name, i):
    g = SETS[name]["out"]["presets"][i]
    assert g["asks"] == [[K.PRESET_ASK["title"], K.PRESET_ASK["msg"], K.PRESET_ASK["ok"]]]
    if not g["ans"]:
        return
    r = K.kpi_preset(db_of(name), ids_of(g["uids"]))
    assert strict(r.changes[0][2]["kpi"]) == strict(g["kpi"]) and [r.message] == g["toasts"]


def test_save_odd_form_values():
    """창에서는 못 만드는 값 — v6 kpiSave 의 거르기 그대로: 목록에 없는 주기 → 'm' · 방향 → 'down' · 구분 → '' · 계산 → 'sum',
    'Infinity' 는 빈 칸 (isFinite), 직접 입력 KPI 의 숨김은 늘 false."""
    db = db_of("설정")
    f = dict(K.edit_form(db, "c_b", "2026")["vals"])
    f.update({"period": "x", "dir": "x", "group": "x", "agg": "x", "hide": True, "target": "Infinity", "m01": "-Infinity", "weight": "1e999"})
    r = K.kpi_save(db, "c_b", f, "2026", ids_of([]))
    k = r.changes[0][2]["kpi"]
    c = next(c for c in k["custom"] if c["id"] == "c_b")
    assert (c["dir"], c["agg"]) == ("down", "sum")
    assert k["meta"]["c_b"] == {"group": "", "weight": 0, "period": "m", "hide": False}
    assert "c_b" not in k["targets"]["2026"] and "2026-01" not in k["vals"]["c_b"]
    f = dict(K.edit_form(db, "ppm", "2026")["vals"], hide=True, period="q")
    assert K.kpi_save(db, "ppm", f, "2026").changes[0][2]["kpi"]["meta"]["ppm"]["hide"] is True
