"""기준정보 골든 2 — v6.1 의 엑셀 가져오기 (협력사 · 부품: 열 자동 연결 · 미리보기 · 비슷한 항목 · 제외 · 등록 · 연락처 이력) 와
BOM (구성현황 표 · 트리 · 접기 · 가져오기 (다단계 · 1단계 · 제품 목록) · 등록 방식 · 엑셀 · 전체 삭제) 이 이 프로그램
(qis/domain/master_imp.py · qis/domain/bom.py) 과 같은지.

골든: tools/make_master2_golden.py 가 qis-desktop 6fe15b7 을 크롬에서 돌려 적은 tests/golden/master2_v61.json (묶음 둘: 기준 · 빈).
v6 과 다른 점 (일부러): 되돌리기 안내 (offerUndo) 는 없음 — 비교하지 않음. 데이터가 2줄 미만이면 v6 은 전의 내용을 남기고 여기서는 비움 (시험의 경우는
처음 연 창이라 같음).
"""
from __future__ import annotations

import base64
import html
import json
import re
from datetime import timezone
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import bom as B
from qis.domain import dash_report as DR
from qis.domain import master as M
from qis.domain import master_imp as MI

GOLD = json.loads((Path(__file__).parent / "golden" / "master2_v61.json").read_text(encoding="utf-8"))
NOW = GOLD["now"]
TODAY = GOLD["today"]
SETS = {s["name"]: s for s in GOLD["sets"]}


@pytest.fixture(autouse=True)
def _utc(monkeypatch):
    monkeypatch.setattr(DR, "LOCAL_TZ", timezone.utc)


def _ws(t) -> str:
    return re.sub(r"\s+", " ", str(t if t is not None else "")).strip()


def _tags(t: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", t))


def jj(x):
    return json.loads(json.dumps(x, ensure_ascii=False))


def ids_of(uids):
    it = iter(uids)
    return lambda: next(it)


def db_of(name: str, legacy: dict | None = None) -> Db:
    """v6 은 읽을 때 옛 형식 협력사 (contacts 없음) 에 연락처를 만듦 (번호는 골든의 legacy) — 메모리에서만 똑같이 해 둠."""
    db = Db.from_records(SETS[name]["records"], today=TODAY, now=NOW)
    for sid, cids in (legacy or {}).items():
        sp = db.by_id("suppliers", sid)
        if sp is not None and not isinstance(sp.get("contacts"), list):
            it = iter(cids)
            M.ensure_contacts(sp, lambda: next(it))
    return db


def _cases(kind):
    return [pytest.param(n, i, id=f"{n}-{kind}{i}") for n, s in SETS.items() for i in range(len(s["out"][kind]))]


def check_changes(db: Db, got: list, want: list) -> None:
    w = {(c, i): d for c, i, d in want}
    g = {(c, i): jj(d) for c, i, d in got}
    for key, d in w.items():
        assert key in g, key
        assert g[key] == d, key
        assert json.dumps(g[key], sort_keys=True, ensure_ascii=False) == json.dumps(d, sort_keys=True, ensure_ascii=False), key   # 12 과 12.0 도 가름
    for key in set(g) - set(w):
        assert g[key] is not None and g[key] == jj(db.by_id(*key)), key


# ---- 도움 함수 ----
H = SETS["기준"]["out"]["help"]
HP = SETS["기준"]["plan"]["help"]


def test_help_cur():
    assert [MI.mi_cur(v) for v in HP["cur"]] == H["cur"]


def test_help_price():
    assert [jj(MI.mi_price(v, c)) for v, c in HP["price"]] == H["price"]


def test_help_safety_country_region_role():
    assert [MI.mi_safety(v) for v in HP["safety"]] == H["safety"]
    assert [MI.mi_country(v) for v in HP["country"]] == H["country"]
    assert [MI.mi_region(v) for v in HP["region"]] == H["region"]
    assert [MI.role_of_dept(v) for v in HP["role"]] == H["role"]


def test_help_keys():
    assert [MI.mk(v) for v in HP["keys"]] == H["mkey"]
    assert [MI.mname(v) for v in HP["keys"]] == H["mname"]
    assert [MI.mnear(a, b) for a, b in HP["near"]] == H["mnear"]


def test_help_bom_q():
    assert [B.bom_q(v) for v in HP["bomq"]] == H["bomq"]


def test_help_auto_maps():
    for h, ws, wp, wb in zip(HP["heads"], H["mapSup"], H["mapPart"], H["mapBom"]):
        assert MI.auto_map("sup", h) == ws, h
        assert MI.auto_map("part", h) == wp, h
        assert B.auto_map(h) == wb, h


# ---- 협력사 · 부품 가져오기 ----
def mi_sels(st: MI.MiState, v: dict) -> list:
    out = []
    for f, lab, req in MI.MIMP[st.kind]["F"]:
        i = st.map.get(f)
        out.append([_ws(lab + (" *" if req else "")), "" if i is None else str(i), ["(없음)"] + [_ws(h) for h in v["head"]]])
    return out


def mi_rows(t: dict) -> list:
    rows = []
    for r in t["rows"]:
        cells = []
        for c in r["cells"]:
            if c["kind"] == "first":
                cells.append([_ws(c["text"]), "", "", [x for x in (_ws(c["sim"]), _ws(c["extra"])) if x]])
            elif c["kind"] == "diff":
                cells.append([_ws(f"{c['o']} → {c['n']}"), "mich", c["title"], []])
            else:
                cells.append([_ws(c["text"]), "muted" if c["kind"] == "muted" else "", "", []])
        rows.append({"chk": not r["off"], "dim": "opacity:.45" if r["off"] else "", "badge": ["bg " + r["cls"], r["badge"]], "cells": cells})
    return rows


def check_mi_view(db: Db, st: MI.MiState, g: dict) -> None:
    if g["html0"] is not None:
        assert not st.rows and _ws(st.msg) == g["html0"]
        return
    v = MI.mi_view(db, st)
    assert "열 연결 확인 " + _ws(v["sec"]) == g["sec"]
    assert mi_sels(st, v) == g["sels"]
    assert ([MI.BUY_LABEL, st.buy_only] if v["buy"] else None) == g["buy"]
    assert ["help" if v["ok"] else "banner", [_ws(x) for x in v["lines"]]] == g["ban"]
    t = v["table"]
    if t is None:
        assert "rows" not in g
        return
    assert [[f"{lab} {n}", on] for _k, lab, n, on in t["chips"]] == g["chips"]
    assert t["offinfo"] == g["offinfo"]
    assert ["", "상태"] + t["cols"] == g["ths"]
    assert t["all"] == g["all"]
    assert mi_rows(t) == g["rows"]
    assert [x for x in (t["more"], t["foot"]) if x] == g["after"]


@pytest.mark.parametrize("name,i", _cases("mi"))
def test_master_import(name, i):
    g = SETS[name]["out"]["mi"][i]
    c = g["c"]
    db = db_of(name, g["legacy"])
    st = MI.mi_open(c["kind"])
    MI.mi_set(st, c["rows"], c.get("name") or "붙여넣기")
    if st.rows:
        assert {"hdr": st.hdr, "map": st.map} == g["auto"]
    for k, idx in c.get("set") or []:
        if idx is None:
            st.map.pop(k, None)
        else:
            st.map[k] = idx
    if c.get("buy") is False:
        st.buy_only = False
    for k in c.get("off") or []:
        MI.mi_off(st, k, True)
    if c.get("filt"):
        st.filt = c["filt"]
    if c.get("offall"):
        st.filt = c["offall"][0]
        MI.mi_off_all(db, st, c["offall"][1])
    assert sorted(st.off) == sorted(g["off"])
    check_mi_view(db, st, g["view"])
    if g["data"] is not None:
        L, skip = MI.mi_data(db, st)
        assert skip == g["data"]["skip"]
        got = [{"key": x["key"], "st": x["st"], "ex": x["ex"]["id"] if x["ex"] is not None else None, "diff": jj(x["diff"]),
                "sim": [p.get("id") for p in x["sim"]]} for x in L]
        assert got == g["data"]["L"]
    if not c.get("apply"):
        return
    r = g["res"]
    res = MI.mi_apply(db, st, NOW, ids_of(r["uids"]))
    b = res.built
    if b.error:
        assert r["toast"] == [b.error] and r["changes"] == []
        return
    assert r["toast"] == [b.message]
    check_changes(db, b.changes, r["changes"])
    want_new = [("suppliers", i_) for c_, i_, d in r["changes"] if c_ == "suppliers" and d is not None
                and not any(x.get("id") == i_ for x in db.c["suppliers"])]
    if c["kind"] == "part":
        assert res.new_sups == want_new


def test_master_import_offall_on():
    """miOffAll(true) — 보이는 줄을 다시 넣음."""
    db = db_of("기준")
    st = MI.mi_open("sup")
    MI.mi_set(st, SETS["기준"]["plan"]["mi"][0]["rows"], "x")
    MI.mi_off_all(db, st, False)
    assert st.off
    st.filt = "갱신"
    MI.mi_off_all(db, st, True)
    L, _ = MI.mi_data(db, st)
    assert st.off == {x["key"] for x in L if x["st"] != "갱신"}
    MI.mi_off(st, next(iter(st.off)), False)


# ---- BOM 가져오기 ----
def bi_sels(st: B.BiState, v: dict) -> list:
    out = []
    for k, lab, req in B.BOM_F:
        i = st.map.get(k)
        out.append([_ws(lab + (" *" if req else "")), "" if i is None else str(i), ["(없음)"] + [_ws(h) for h in v["head"]]])
    out.append(["등록 방식", st.mode, [lab for _, lab in B.MODES]])
    return out


@pytest.mark.parametrize("name,i", _cases("bi"))
def test_bom_import(name, i):
    g = SETS[name]["out"]["bi"][i]
    c = g["c"]
    db = db_of(name)
    assert g["ph"] == B.BOM_HEAD + "\n"
    st = B.BiState()
    B.bi_set(st, c["rows"], c.get("name") or "붙여넣기")
    if st.rows:
        assert {"hdr": st.hdr, "map": st.map} == g["auto"]
    for k, idx in c.get("set") or []:
        if idx is None:
            st.map.pop(k, None)
        else:
            st.map[k] = idx
    if c.get("mode"):
        st.mode = c["mode"]
    gv = g["view"]
    if gv["html0"] is not None:
        assert not st.rows and st.msg == gv["html0"]
    else:
        v = B.bi_view(st)
        assert "열 연결 확인 " + _ws(v["sec"]) == gv["sec"]
        assert bi_sels(st, v) == gv["sels"]
        assert ["help" if v["ok"] else "banner", [_ws(x) for x in v["lines"]]] == gv["ban"]
        assert ([] if not v["prev"] else ["제품", "레벨", "상위 품번", "품번", "품명", "유형", "조달", "U/S"]) == gv["ths"]
        assert [[[_ws(r["fgNo"]), ""], [_ws(r["level"]), f"padding-left:{6 + r['level'] * 10}px"], [_ws(r["parentNo"]), ""], [_ws(r["partNo"]), ""],
                 [_ws(r["partName"]), ""], [_ws(r["type"]), ""], [_ws(r["proc"]), ""], [r["qty"], ""]] for r in v["prev"]] == gv["prev"]
        assert ([v["more"]] if v["more"] else []) == gv["more"]
    if g["data"] is not None:
        D = B.bom_data(st)
        assert jj(D.rows) == g["data"]["rows"]
        assert jj(D.fg) == g["data"]["fg"]
        assert D.fg_keys() == g["data"]["keys"]
        assert D.no_root == g["data"]["noRoot"] and D.meta_only == g["data"]["metaOnly"]
    if not c.get("apply"):
        return
    r = g["res"]
    ch, msg, sel = B.bi_apply(db, st, NOW)
    assert [msg] == r["toast"]
    if not ch:
        return
    assert len(ch) == 1 and ch[0][:2] == ("doc", "bom")
    assert jj(ch[0][2]) == r["bom"]
    if sel is not None:
        assert sel == r["sel"]


# ---- BOM 구성현황 ----
def _left(t: dict) -> list:
    out = []
    if not t["left"]:
        return [{"fg": None, "on": False, "cells": [[B.NO_HIT, None, ""]]}]
    for x in t["left"]:
        cells = ([[_ws(x["group"]), str(x["span"]), ""]] if x["group"] is not None else []) + \
            [[_ws(x["fg"]), None, ""], [_ws(x["name"]), None, x["name"]], [_ws(x["date"]), None, ""], [str(x["n"]), None, ""]]
        out.append({"fg": x["fg"], "on": x["on"], "cells": cells})
    return out


def _head(tr: dict) -> list:
    out = [["B", "", _ws(tr["fg"])], ["SPAN", "", _ws(tr["name"])]]
    if tr["model"]:
        out.append(["SPAN", "bg inf", _ws(tr["model"])])
    if tr["type"]:
        out.append(["SPAN", "bg mut", _ws(tr["type"])])
    out.append(["SPAN", "sp", ""])
    out.append(["SPAN", "muted", f"구성 {tr['n']}줄" + (" · 모두 접기 · 모두 펼치기" if tr["fold"] else "")])
    return out


def _tree(tr: dict) -> list:
    out = []
    for r in tr["rows"]:
        lv = B.lv_text(r["lv"])
        cells = [[_ws(r["toggle"] + lv), ""], [_ws(r["type"]), ""], [_ws(r["proc"]), ""], [_ws(r["model"]), ""], [_ws(r["partNo"]), ""],
                 [_ws(r["name"]), ""], [_ws(r["sup"]) or "-", ""], [_ws(r["unit"]), ""], [r["qty"], r["title"]]]
        tog = ["SPAN", "⊟", None] if r["root"] else (["A", r["toggle"], f'bomToggle({json.dumps(tr["fg"], ensure_ascii=False)},{r["seq"]})'] if r["can"]
                                                    else ["SPAN", "", None])
        cls = "broot" if r["root"] else (" bhit" if r["hit"] else "")
        lvn = r["lv"]
        out.append({"cls": cls, "cells": cells, "pad": f"{8 + lvn * 16:g}px" if lvn == lvn else "NaNpx", "tog": tog})
    return out


@pytest.mark.parametrize("name,i", _cases("view"))
def test_bom_view(name, i):
    g = SETS[name]["out"]["view"][i]
    c = g["c"]
    db = db_of(name)
    v = B.BomView(q=c.get("q") or "", sel=c.get("sel") or "")
    for f, s in c.get("col") or []:
        B.bom_toggle(v, f, s)
    if c.get("fold"):
        B.bom_fold(db, v, c["fold"][0], c["fold"][1])
    t = B.bom_table(db, v)
    if t is None:
        assert g["empty"] == _ws(B.EMPTY)
        return
    assert v.sel == g["sel"]
    assert _ws(t["help"]) == g["help"]
    assert _left(t) == g["left"]
    tr = t["tree"]
    if tr is None:
        assert g["pick"] == B.PICK and g["tree"] is None
        return
    assert _head(tr) == g["head"]
    assert [x[0] for x in g["fold"]] == (["모두 접기", "모두 펼치기"] if tr["fold"] else [])
    assert _tree(tr) == g["tree"]


def test_bom_go():
    v = B.BomView()
    B.bom_go(v, "QP-1")
    assert v.q == "QP-1"


# ---- BOM 엑셀 · 양식 · 전체 삭제 ----
@pytest.mark.parametrize("name", list(SETS))
def test_export_bom(name):
    (n, b64), = SETS[name]["out"]["exp"]
    fn, data = B.export_bom(db_of(name))
    assert fn == n and data == base64.b64decode(b64)


@pytest.mark.parametrize("name", list(SETS))
def test_templates(name):
    for k, n, b64 in SETS[name]["out"]["tpl"]:
        fn, data = MI.mi_template(k)
        assert fn == n and data == base64.b64decode(b64)


@pytest.mark.parametrize("name,i", _cases("clear"))
def test_bom_clear(name, i):
    g = SETS[name]["out"]["clear"][i]
    db = db_of(name)
    a = B.clear_ask(db)
    assert [{"title": a["title"], "msg": a["msg"], "items": [], "ok": a["ok"], "note": ""}] == g["asked"]
    if not g["ans"]:
        assert g["bom"] == jj(db.bom) and g["offers"] == []
        return
    ch = B.bom_clear(db, NOW)
    assert jj(ch[0][2]) == g["bom"]
