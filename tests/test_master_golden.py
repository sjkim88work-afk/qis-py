"""기준정보 골든 — v6.1 의 협력사 · 부품 표 (msSupTable · msPartTable · 검색 · 거르기 · 정렬), 화면 윗줄 · 거르기 목록 (renderMaster),
협력사 창 (editSup — 칸 · 연락처 · 주담당 · 해제 · 복귀 · 삭제 · 담당자 교체 · 변경 이력 · saveSup), 협력사 삭제 (delSup),
부품 창 (editPart — 칸 · 환율 안내 · 저장), 부품 삭제 (delPart), 연락망 엑셀 (exportContactsCSV) 이 이 프로그램 (qis/domain/master.py) 과 같은지.

골든: tools/make_master_golden.py 가 qis-desktop 6fe15b7 을 크롬에서 돌려 적은 tests/golden/master_v61.json (묶음 셋: 기본 · 기준 · 빈).
v6 과 다른 점 (일부러): 협력사 창 저장 때 v6 은 주담당 단추 값 (ctPrim: 'on') 을 협력사 기록에 넣음 — 이 프로그램은 넣지 않음 (비교에서 뺌).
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
from qis.domain import dash_report as DR
from qis.domain import master as M
from qis.domain import sup as SU

GOLD = json.loads((Path(__file__).parent / "golden" / "master_v61.json").read_text(encoding="utf-8"))
NOW = GOLD["now"]
TODAY = GOLD["today"]
SETS = {s["name"]: s for s in GOLD["sets"]}


@pytest.fixture(autouse=True)
def _utc(monkeypatch):
    monkeypatch.setattr(DR, "LOCAL_TZ", timezone.utc)      # 골든은 UTC 로 그림 (변경 이력의 기록 시각)


def _ws(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def _lines(t) -> str:
    return "\n".join(x for x in (_ws(s) for s in str(t or "").split("\n")) if x)


def _tags(t: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", t))


def db_of(name: str) -> Db:
    return Db.from_records(SETS[name]["records"], today=TODAY, now=NOW)


def jj(x):
    return json.loads(json.dumps(x, ensure_ascii=False))


def ids_of(uids):
    it = iter(uids)
    return lambda: next(it)


def _cases(kind):
    return [pytest.param(n, i, id=f"{n}-{kind}{i}") for n, s in SETS.items() for i in range(len(s["out"][kind]))]


def _arrow(on: bool, d: int) -> str:
    return ("▲" if d > 0 else "▼") if on else "↕"


# ---- 협력사 표 ----
def sup_out(db: Db, q: str, k: str, d: int) -> dict:
    L = M.sup_rows(db, q, k, d)
    rows = []
    for sp in L:
        c = M.sup_cells(db, sp)
        prim = f"{c['primary'][0]} {c['primary'][1]}" if c["primary"] else "-"
        cells = [c["code"], " ".join(x for x in (c["name"], c["short"], c["country"][0] if c["country"] else "") if x), c["items"], str(c["np"]),
                 prim + (f" 외 {c['more']}명" if c["more"] else ""), c["tel"], c["mail"], "수정 삭제"]
        badges = [[], [["inf", c["country"][0], c["country"][1]]] if c["country"] else [], [], [], [["inf", f"외 {c['more']}명", ""]] if c["more"] else [],
                  [], [], []]
        links = ([[str(c["np"]), f"msState.psup='{c['id']}';msState.pq='';msRefreshPart(true)"]] if c["np"] else []) + \
            ([[f"외 {c['more']}명", f"contactCard('{c['id']}')"]] if c["more"] else [])
        p = M.primary_of(sp)
        hrefs = ([SU.tel_href(M.or_(p.get("mobile"), p.get("phone")))] if p and M.truthy(M.or_(p.get("mobile"), p.get("phone"))) else []) + \
            ([f"mailto:{M._js(p['email'])}"] if p and M.truthy(p.get("email")) else [])
        muted = ([[c["short"], ""]] if c["short"] else []) + ([] if c["np"] else [["0", ""]]) + \
            ([[_ws(c["primary"][1]), ""]] if c["primary"] else [["-", ""]])
        rows.append({"cells": [_ws(x) for x in cells], "badges": badges, "cs": None, "links": links, "hrefs": hrefs, "muted": muted})
    if not rows:
        rows = [{"cells": [M.sup_empty(db)], "badges": [[]], "cs": "8", "links": [], "hrefs": [], "muted": []}]
    ths = [[f"{lab}{_arrow(k == kk, d)}" if kk else lab, "클릭해서 정렬" if kk else ""] for kk, lab, _n in M.SUP_HEAD] + [["", ""]]
    return {"n": M.sup_count(db, L), "ths": ths, "rows": rows}


def _gsup(r: dict) -> dict:
    return {**r, "cells": [_ws(c) for c in r["cells"]], "muted": [[_ws(a), b] for a, b in r["muted"]]}


@pytest.mark.parametrize("name,i", _cases("sup"))
def test_sup_table(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["sup"][i]
    got = sup_out(db, g["q"], g["k"], g["d"])
    assert got["n"] == g["n"] and got["ths"] == g["ths"]
    assert got["rows"] == [_gsup(r) for r in g["rows"]]


# ---- 부품 표 ----
def part_out(db: Db, f: M.PartFilter) -> dict:
    L = M.part_rows(db, f)
    hb = M.has_bom(db)
    rows = []
    for p in L:
        c = M.part_cells(db, p)
        m = c["models"]
        badges = [[], [["bad", c["safety"], ""]] if c["safety"] else []]
        muted = []
        if "text" in m:
            mt = m["text"]
            badges.append([])
        else:
            mt = " ".join([f"공용 {m['co']}"] + [M._js(x) for x in m["models"]] + ([] if m["models"] else ["쓰는 차종 없음"]))
            badges.append([["inf", f"공용 {m['co']}", "여러 차종에 들어가는 공용(캐리오버) 부품"]] + [["mut", M._js(x), ""] for x in m["models"]])
            if not m["models"]:
                muted.append(["쓰는 차종 없음", ""])
        if c["short"]:
            muted.append([c["short"], ""])
        if c["price_sub"]:
            muted.append([c["price_sub"], ""])
        cells = [c["partNo"], " ".join(x for x in (c["name"], c["safety"]) if x), mt, c["supCode"], " ".join(x for x in (c["sup"], c["short"]) if x),
                 "\n".join(x for x in (c["price"], c["price_sub"]) if x)]
        badges += [[], [], []]
        links = []
        if hb:
            bc = c["bom"]
            if bc[0][0] == "none":
                cells.append("없음")
                badges.append([])
                muted.append(["없음", bc[0][2]])
            else:
                cells.append(" ".join(x[1] for x in bc))
                badges.append([[x[0], x[1], x[2]] for x in bc])
                links = [x[1] for x in bc]
        cells.append("수정 삭제")
        badges.append([])
        rows.append({"cells": [_lines(x) for x in cells], "badges": badges, "cs": None, "links": links, "muted": muted})
    if not rows:
        rows = [{"cells": [M.part_empty(db)], "badges": [[]], "cs": "8" if hb else "7", "links": [], "muted": []}]
    heads = [h for h in M.PART_HEAD if h[0] != "bom" or hb]
    ths = [[f"{lab}{_arrow(f.k == k, f.d)}", (tip + " · " if tip else "") + "클릭해서 정렬"] for k, lab, _n, tip in heads] + [["", ""]]
    return {"n": M.part_count(db, L), "ths": ths, "rows": rows}


def _gpart(r: dict) -> dict:
    return {"cells": [_lines(c) for c in r["cells"]], "badges": r["badges"], "cs": r["cs"], "links": [t for t, _o in r["links"]],
            "muted": [[_ws(a), b] for a, b in r["muted"]]}


@pytest.mark.parametrize("name,i", _cases("part"))
def test_part_table(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["part"][i]
    got = part_out(db, M.PartFilter(q=g["q"], sup=g["psup"], model=g["pmodel"], bom=g["pbom"], k=g["k"], d=g["d"]))
    assert got["n"] == g["n"] and got["ths"] == g["ths"]
    assert got["rows"] == [_gpart(r) for r in g["rows"]]
    for r, gr in zip(M.part_rows(db, M.PartFilter(q=g["q"], sup=g["psup"], model=g["pmodel"], bom=g["pbom"], k=g["k"], d=g["d"])), g["rows"]):
        bl = [o for t, o in gr["links"]]
        assert all(o.startswith("bomGo(") for o in bl)


# ---- 화면 윗줄 · 거르기 목록 ----
def _sel(opts: list, v) -> list:
    out = [[a, b, a == v] for a, b in opts]
    if not any(x[2] for x in out):
        out[0][2] = True
    return out


@pytest.mark.parametrize("name,i", _cases("page"))
def test_page(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["page"][i]
    psup = g["psup"] if db.by_id("suppliers", g["psup"]) else ""
    assert g["after"] == psup
    assert [h[1] for h in g["h3"][:2]] == [["연락망 엑셀", "엑셀 가져오기", "+ 추가"], ["엑셀 가져오기", "+ 추가"]]
    assert g["h3"][0][0].startswith(f"협력사 ({len(db.c['suppliers'])})") and g["h3"][1][0].startswith(f"부품 ({len(db.c['parts'])})")
    assert g["ph"] == [M.SUP_SEARCH, M.PART_SEARCH]
    sels = [_sel([["", "전체 협력사"]] + [list(x) for x in M.sup_opts(db)], psup), _sel([["", "전체 차종"]] + [[_ws(m), m] for m in M.models(db)], g["pmodel"])]
    if M.has_bom(db):
        sels.append(_sel([["", "BOM 전체"], ["y", "BOM에 있음"], ["n", "BOM에 없음"]], g["pbom"]))
    assert g["sels"][:len(sels)] == sels
    assert g["clear"] == bool(psup or g["pmodel"] or g["q"] or g["pbom"])


# ---- 협력사 창 ----
def ct_rows(f: M.SupForm) -> list[dict]:
    cv = M.contact_view(f)
    rows = []
    emp = {"n": 1, "radio": None, "role": None, "inp": [], "op": "", "btns": [], "bg": []}
    shown = cv["active"] + (cv["inactive"] if cv["show"] else [])
    last = max((k for k, (_i, c) in enumerate(cv["active"]) if M.truthy(c.get("primary"))), default=None)   # 같은 이름 단추는 마지막 것만 눌림
    for k, (_i, c) in enumerate(shown):
        act = c.get("active") is not False
        rv = c.get("role")
        roles = M.ROLES + ([rv] if M.truthy(rv) and rv not in M.ROLES else [])
        rows.append({"n": 9, "radio": (k == last) if act else None, "role": [rv if rv in roles else roles[0], roles],
                     "inp": [M._js(c.get(x)).replace("\n", "").replace("\r", "") for x in ("name", "dept", "phone", "mobile", "email", "note")],
                     "op": "" if act else "opacity:.6", "btns": ["해제", "삭제"] if act else ["복귀", "삭제"],
                     "bg": [] if act else [["mut", _ws(f"{M._t(c.get('until'))} 종료"), ""]]})
    na = len(cv["active"])
    if not na:
        rows.insert(0, dict(emp))
        na = 1
    if cv["inactive"]:
        rows.insert(na, dict(emp))
    return rows


def _gct(rows: list) -> list:
    return [{k: r[k] for k in ("n", "radio", "role", "inp", "op", "btns", "bg")} for r in rows]


def check_view(db: Db, f: M.SupForm, v: dict, first: bool) -> None:
    if first:
        assert v["title"] == f.title
        assert v["secs"][1:] == ([f"연락처 변경 이력 ({len(f.log)})"] if f.sid else [])
        if f.sid and f.log:
            assert v["log"] == [[_ws(a), _ws(b.replace("\n", "")), _ws(c), _ws(d)] for a, b, c, d in f.log]
        elif f.sid:
            assert v["log"] is None and v["logNone"] == M.LOG_EMPTY
    vals = dict(v["vals"])
    for k in M.SUP_FIELDS + ["chgReason"]:
        want = f.vals[k] if k == "note" else f.vals[k].replace("\n", "").replace("\r", "")
        assert vals[k] == want, k
    rv = f.vals["region"]
    assert v["region"] == [[x, x == rv] for x in M.REGIONS + ([rv] if rv and rv not in M.REGIONS else [])]
    assert jj(f.contacts) == v["cur"]
    assert [{"at": e["at"], "text": e["text"], "ids": e["ids"]} for e in f.events] == v["ev"]
    assert ct_rows(f) == _gct(v["ct"])


def _strip_prim(ch):
    out = {}
    for c, i, d in ch:
        if c == "suppliers" and d is not None:
            d = {k: x for k, x in d.items() if k != "ctPrim"}
        out[(c, i)] = d
    return out


def check_changes(db: Db, got: list, want: list) -> None:
    """v6 은 바뀐 기록만 (읽은 뒤 기준). 이 프로그램의 묶음은 읽을 때 정리 · 동기화로 바뀌었지만 아직 저장하지 않은 기록도 포함 — 그것은 메모리와 같아야 함."""
    w = _strip_prim(want)
    g = {(c, i): jj(d) for c, i, d in got}
    for key, d in w.items():
        assert key in g, key
        assert g[key] == d, key
    for key in set(g) - set(w):
        assert g[key] is not None and g[key] == jj(db.by_id(*key)), key


def _ask(a: dict | None) -> dict:
    a = a or {}
    return {"title": a.get("title", ""), "msg": a.get("msg", ""), "items": a.get("items", []), "ok": a.get("ok", ""), "note": a.get("note", "")}


def _cmp_ask(mine: dict | None, g: dict) -> None:
    m = _ask(mine)
    assert m["title"] == g["title"] and m["msg"] == _tags(g["msg"]) and m["items"] == [_tags(x) for x in g["items"]] and m["note"] == g["note"]
    if g["ok"]:
        assert m["ok"] == g["ok"]


@pytest.mark.parametrize("name,i", _cases("edit"))
def test_edit_sup(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["edit"][i]
    c = g["c"]
    ids = ids_of(([g["legacy"]] if g["legacy"] else []) + g["uids"])
    f = M.open_sup(db, c["id"], ids)
    check_view(db, f, g["v0"], True)
    answers = list(c.get("ans") or [])
    asked = []
    for a, st in zip(c["acts"], g["steps"]):
        toasts = []
        k = a[0]
        if k == "add":
            M.add_contact(db, f, ids)
        elif k == "set":
            f.contacts[a[1]][a[2]] = a[3]
        elif k == "prim":
            M.set_primary(f, a[1])
        elif k == "deact":
            asked.append(M.deactivate_ask(f, a[1]))
            if answers.pop(0) if answers else True:
                M.deactivate(db, f, a[1])
        elif k == "react":
            M.reactivate(f, a[1])
        elif k == "remove":
            q = M.remove_ask(f, a[1])
            if q:
                asked.append(q)
            if not q or (answers.pop(0) if answers else True):
                M.remove_contact(f, a[1])
        elif k == "inactive":
            f.show_inactive = not f.show_inactive
        elif k == "field":
            f.vals[a[1]] = a[2]
        elif k == "country":
            f.vals["country"] = a[1]
            if not f.region_touched:
                f.vals["region"] = M.country_region(a[1])
        elif k == "region":
            f.vals["region"] = a[1]
            f.region_touched = True
        elif k == "replace":
            ch, pi = M.replace_choices(f)
            if not ch:
                toasts.append(M.REPLACE_NONE)
                assert st["rp"] is None
            else:
                assert st["rp"]["opts"] == [[str(x), t, x == pi] for x, t in ch] and st["rp"]["date"] == TODAY
                o = a[1]
                old = o["old"] if o.get("old") is not None else pi
                err, msg = M.apply_replace(db, f, old, o.get("name", ""), o.get("date", TODAY), o.get("dept", ""), o.get("phone", ""),
                                           o.get("mobile", ""), o.get("email", ""), bool(o.get("keep")), ids)
                toasts.append(err or msg)
                assert st["rp"]["open"] == bool(err)
        assert toasts == st["toast"], a
        assert jj(f.contacts) == st["cur"], a
        assert [{"at": e["at"], "text": e["text"], "ids": e["ids"]} for e in f.events] == st["ev"], a
    check_view(db, f, g["v1"], False)
    assert len(asked) == len(g["asked"])
    for m, ga in zip(asked, g["asked"]):
        _cmp_ask(m, ga)
    if not c["save"]:
        return
    b = M.save_sup(db, f, now=NOW, ids=ids)
    if b.error:
        assert g["toast"] == [b.error] and g["open"] and not g["changes"]
        return
    assert g["toast"] == ([b.message] if b.message else []) and not g["open"]
    check_changes(db, b.changes, g["changes"])
    assert b.record.get("id") in {i for c_, i, _d in g["changes"] if c_ == "suppliers"}
    assert "ctPrim" not in b.record


# ---- 협력사 삭제 ----
@pytest.mark.parametrize("name,i", _cases("del"))
def test_del_sup(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["del"][i]
    a = M.del_sup_ask(db, g["id"])
    if a is None:
        assert g["asked"] == [] and g["changes"] == []
        return
    assert len(g["asked"]) == 1
    _cmp_ask(a, g["asked"][0])
    if not g["ans"]:
        assert g["changes"] == [] and g["offers"] == []
        return
    first, mains, rcv, sup, msg = M.del_sup(db, g["id"], now=NOW)
    assert g["offers"] == [msg]
    assert set(mains) == {(c, i) for c, i, d in g["changes"] if d is not None and c in ("defects", "parts", "ncrs")}
    assert rcv == [x for x in rcv if x[0] == "receipts"] and sup == [("suppliers", g["id"], None)]
    check_changes(db, first + rcv + sup, g["changes"])


# ---- 부품 창 ----
def _pview(db: Db, f: M.PartForm, vals: dict | None = None) -> dict:
    v = dict(f.vals) if vals is None else vals
    sids = {s.get("id") for s in db.c["suppliers"]}
    sup_v = v["supplierId"] if v["supplierId"] in sids else ""
    sels = [["supplierId", _sel([["", "-"]] + [list(x) for x in M.sup_opts(db)], sup_v)],
            ["currency", _sel([[x, x] for x in M.CURS], v["currency"])],
            ["safety", _sel([[x, x] for x in M.safety_opts(f)], v["safety"])]]
    shown = {**v, "supplierId": sup_v, "currency": v["currency"] if v["currency"] in M.CURS else "KRW",
             "price": M._html_num(v["price"]), "inspCycle": M._html_num(v["inspCycle"])}
    return {"vals": [[k, shown[k]] for k in M.PART_FIELDS], "sels": sels, "fx": M.part_fx_hint(db, shown["currency"], shown["price"])}


@pytest.mark.parametrize("name,i", _cases("pedit"))
def test_edit_part(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["pedit"][i]
    c = g["c"]
    f = M.open_part(db, c["id"])
    assert g["v0"] == {"title": f.title, **_pview(db, f)}
    assert [[k, f.vals[k]] for k in M.PART_FIELDS] == g["v0"]["vals"]          # 창이 보이는 값 그대로 (목록에 없는 통화 · 이상한 주기도)
    vals = dict(f.vals)
    for k, val in c.get("set") or []:
        vals[k] = val
    v1 = _pview(db, f, vals)
    assert g["v1"] == v1
    if not c["save"]:
        return
    f.vals = vals                     # 쓴 그대로 — 숫자 칸 정리 (숫자 모양이 아니면 빈 값) 는 save_part 가 함
    b = M.save_part(db, f, now=NOW, ids=ids_of(g["uids"]))
    assert g["toast"] == [x for x in (b.offer, b.error) if x]
    if b.error:
        assert g["open"] and g["changes"] == []
        return
    assert not g["open"]
    check_changes(db, b.changes, g["changes"])


@pytest.mark.parametrize("name,i", _cases("pdel"))
def test_del_part(name, i):
    db = db_of(name)
    g = SETS[name]["out"]["pdel"][i]
    a = M.del_part_ask(db, g["id"])
    if a is None:
        assert g["asked"] == [] and g["changes"] == []
        return
    _cmp_ask(a, g["asked"][0])
    if not g["ans"]:
        assert g["changes"] == [] and g["offers"] == []
        return
    ch, msg = M.del_part(db, g["id"], now=NOW)
    assert g["offers"] == [msg]
    check_changes(db, ch, g["changes"])


# ---- 연락망 엑셀 ----
@pytest.mark.parametrize("name", list(SETS))
def test_export_contacts(name):
    db = db_of(name)
    g = SETS[name]["out"]["exp"]
    n, data = M.export_contacts(db)
    assert [[n, base64.b64encode(data).decode()]] == g


# ---- 따로 ----
def test_ko_num_rounds_shortest_decimal():
    """toLocaleString (ICU) 은 가장 짧은 10진 표기를 반올림 (2.00005 의 실제 값은 2.0000499… 이지만 2.0001 — 골든 UP-7 과 같음)."""
    assert M._ko_num(2.00005, 4) == "2.0001" and M._ko_num(0.00005, 4) == "0.0001" and M._ko_num(1234.56789, 4) == "1,234.5679"
    assert M._ko_num(-0.00001, 4) == "-0" and M._ko_num(1500000, 3) == "1,500,000"
