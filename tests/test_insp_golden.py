"""정기검사 골든 — v6.1 의 목록 (renderInsp), 이력 (inspHistory · inspFilesFill), 등록 · 수정 창 (editInsp · inspPartFill), 저장
(saveInsp · 불량 등록 물음 · inspToDefect · inspAfterDefect), 삭제 (delInsp), 차종 주기 (inspModelCycles · inspSaveModelCycles),
부품 예외 주기 (inspPartCycle · inspSavePartCycle) 가 이 프로그램 (qis/domain/insp.py) 과 같은지.

골든: tools/make_insp_golden.py 가 qis-desktop 6fe15b7 을 크롬에서 돌려 적은 tests/golden/insp_v61.json (묶음 셋: 기본 · 검사 · 빈).
목록은 거르기마다 묶음 줄 · 모든 칸 글 · 배지 · 풍선 도움말 · 단추, 윗줄 · 고르기 칸을 비교. 저장 · 삭제는 서버로 보내는 묶음
(정기검사 · 부품 기록, 설정에서 바뀐 값) 과 안내 · 물음 · 불량 창에 채우는 값을 비교. 새 기록의 id 는 골든의 id 를 그대로 씀.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import insp as I
from qis.domain.defect_form import Built

GOLD = json.loads((Path(__file__).parent / "golden" / "insp_v61.json").read_text(encoding="utf-8"))
NOW = GOLD["now"]
SETS = {s["name"]: s for s in GOLD["sets"]}
FILES = GOLD["files"]


def _ws(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def _lines(t) -> list[str]:
    return [x for x in (_ws(y) for y in str(t or "").split("\n")) if x]


def _cell(*parts) -> str:
    """칸 글 — 줄바꿈은 줄로, 꼬리표 사이는 띄어 씀 (골든의 txt 와 같게)."""
    return "\n".join(_lines(" ".join(p for p in parts if p is not None)))


def db_of(name: str) -> Db:
    return Db.from_records(SETS[name]["records"], today=GOLD["today"], now=NOW)


def jj(x):
    return json.loads(json.dumps(x, ensure_ascii=False))


# ---- 목록 ----
def list_rows(db: Db, f: I.IpFilter) -> list[dict]:
    out = []
    G = I.groups(db, f)
    for mdl, rs in G:
        h = I.group_head(db, mdl, rs)
        bg = ([["bad", f"지연 · 재검사 {h['late']}", ""]] if h["late"] else []) + ([["warn", f"도래 {h['due']}", ""]] if h["due"] else [])
        txt = f"{h['name']} {h['sub']}" + (f" · 지연 · 재검사 {h['late']}" if h["late"] else "") + (f" · 도래 {h['due']}" if h["due"] else "")
        out.append({"grp": _cell(txt), "badges": bg})
        for r in rs:
            w = I.row(db, r)
            last = w["last"]
            lt = _cell(last["date"], "불합격" if last["ng"] else "합격", last["inspector"]) if last else "검사 기록 없음"
            cells = [w["badge"][1], _cell(w["part"], "공용" if w["co"] else ""), "\n".join(_lines(w["name"]) + _lines(w["ms"])), _ws(w["sup"]),
                     _cell(f"{w['cycle']}개월", "예외" if w["exc"] else ""), lt, _cell(w["next_pre"] + w["next"]["t"])]
            badges = [[list(w["badge"]) + [""]], [["mut", "공용", I.CO_TIP]] if w["co"] else [], [], [], [],
                      [["bad", "불합격", ""] if last["ng"] else ["ok", "합격", ""]] if last else [],
                      [[w["next"]["cls"], w["next"]["t"], w["next"]["title"]]]]
            tips = [[], [I.CO_TIP] if w["co"] else [], [w["ms_tip"]] if w["co"] else [], [], [I.EXC_TIP] if w["exc"] else [], [], []]
            out.append({"part": w["part"], "late": w["late"], "cells": cells, "badges": badges, "tips": tips,
                        "btns": ["검사 등록", f"이력 {w['hist_n'] or ''}".strip() if w["hist_n"] else "이력", "예외 주기"]})
    if not G:
        out.append({"empty": I.empty_text(db)})
    return out


@pytest.mark.parametrize("name", list(SETS))
def test_list_same_as_v6(name):
    db = db_of(name)
    for w in SETS[name]["out"]["lists"]:
        f = I.IpFilter(**w["f"])
        got = list_rows(db, f)
        assert len(got) == len(w["rows"]), w["f"]
        for a, b in zip(got, w["rows"]):
            assert a == b, (w["f"], a, b)
        assert [{"l": k["l"], "v": str(k["v"]), "s": k["s"], "cls": k["cls"]} for k in I.kpis(db)] == w["kpis"]
        ms = I.models(db)
        assert w["sels"] == [{"opts": [["", "전체 차종"]] + [[m, m] for m in ms], "v": f.model if f.model in ms else ""},
                             {"opts": [list(x) for x in I.STATUS_OPTS], "v": f.status if f.status in dict(I.STATUS_OPTS) else ""}]
        assert w["hint"] == I.HINT and w["head"] == ["차종 주기 설정", "+ 검사 등록"]


# ---- 이력 ----
def hist_snap(db: Db, pn) -> dict:
    h = I.history(db, pn)
    if not h:
        return {"part": pn, "none": True}
    rows = []
    for r in h["rows"]:
        rec = db.by_id("inspections", r["id"])
        fg = I.file_groups(rec, FILES)
        ft = " ".join(f"{lab} " + " ".join(n for _, n in links) for lab, links in fg) if r["doc_n"] else ""
        if r["doc_n"] and not fg:
            ft = f"첨부 {r['doc_n']}개"
        res = I.mark(r["result"])
        items = " ".join(f"{lab} {I.mark(s_)[1]}" for lab, s_ in r["items"])
        rows.append({"cells": [_ws(r["date"]), _cell(res[1], items), _ws(r["inspector"]), "\n".join(_lines(r["note"])), _ws(ft),
                               _ws(r["defect"][1]) if r["defect"] else "불량 등록" if r["to_defect"] else "", "수정 삭제"],
                     "badges": [[], [list(res) + [""]] + [list(I.mark(s_)) + [""] for _, s_ in r["items"]], [], [], [], [], []],
                     "btns": [[], [], [], [], [], ["불량 등록"] if r["to_defect"] else [], ["수정", "삭제"]]})
    if not rows:
        rows = [{"empty": h["empty"]}]
    nx = h["next"]
    return {"part": pn, "title": h["title"], "head": _ws(f"{h['badge'][1]} {h['head']} {nx['t']}"),
            "headBadges": [list(h["badge"]) + [""], [nx["cls"], nx["t"], nx["title"]]], "rows": rows, "foot": ["닫기", "검사 등록"]}


@pytest.mark.parametrize("name", list(SETS))
def test_history_same_as_v6(name):
    db = db_of(name)
    for w in SETS[name]["out"]["hist"]:
        assert hist_snap(db, w["part"]) == w, w["part"]


# ---- 등록 · 수정 창 ----
@pytest.mark.parametrize("name", list(SETS))
def test_form_same_as_v6(name):
    db = db_of(name)
    for w in SETS[name]["out"]["forms"]:
        f = I.open_form(db, w["id"], w["pre"])
        if w.get("none"):
            assert f is None, w["id"]
            continue
        got = {k: f.values[k] for k in ("partNo", "date", "inspector", "note", "it_look", "it_mat", "it_hm")}
        got.update(max=GOLD["today"], info=_ws(f.info), title=f.title, selOpts=I.INSP_IS, foot=["취소", "저장"],
                   files={k: [I.draft_name(FILES.get(i)) for i in f.keep[k]] for k in ("look", "mat", "hm", "")})
        assert got == {k: w[k] for k in got}, w["id"]
    for w in SETS[name]["out"]["fills"]:
        assert _ws(I.part_info(db, w["pn"])) == w["info"], w["pn"]


# ---- 저장 ----
def apply(db: Db, changes, acc: dict) -> None:
    for c, i, d in changes:
        if c == "doc":
            old = db.settings
            for k in set(old) | set(d):
                if old.get(k) != d.get(k):
                    acc.setdefault(("settings", ""), {})[k] = d.get(k)
            db.put(c, d, i)
            continue
        if d is None:
            db.remove(c, i)
        else:
            db.put(c, d, i)
        acc[(c, i)] = d
    db.changed()


def want_changes(w, db: Db | None = None) -> dict:
    """골든이 적은 바뀐 것. db 를 주면 설정에서 값은 같고 순서만 바뀐 것 (v6 은 JSON 글로 견줌) 은 뺌."""
    out = {(c, i): d for c, i, d in w["changes"]}
    st = out.get(("settings", ""))
    if st is not None and db is not None and all(jj(db.settings.get(k)) == v for k, v in st.items()):
        del out[("settings", "")]
    return out


def got_changes(acc: dict) -> dict:
    """불량 기록은 빼고 비교 — 읽을 때의 등급 고정 · 동기화로 달라진 불량은 어느 저장에나 같이 감 (v6 은 읽을 때 이미 맞춰 둠).
    정기검사 저장이 불량을 바꾸지 않는 것은 test_save_touches_no_defect."""
    return {k: jj(v) for k, v in acc.items() if k[0] in ("inspections", "parts", "settings")}


@pytest.mark.parametrize("name", list(SETS))
def test_save_same_as_v6(name):
    for w in SETS[name]["out"]["saves"]:
        sc = w["s"]
        db, acc = db_of(name), {}
        f = I.open_form(db, sc["id"], sc["pre"])
        assert f is not None
        f.values.update(sc["form"])
        if sc.get("gone"):                      # 창을 연 뒤 기록이 없어짐 (골든은 이 지움도 바뀐 것으로 적음)
            db.remove("inspections", sc["id"])
            db.changed()
            acc[("inspections", sc["id"])] = None
        ans = list(sc.get("ans") or [])
        T, O, A, D = [], [], [], []
        after = pend = None
        b = I.save_insp(db, f, now=NOW, new_id=(w["uids"] or [None])[0])
        if b.error:
            T.append(b.error)
        else:
            apply(db, b.changes, acc)
            T.append(b.message)
            if b.action:
                O.append([b.action, b.offer])
            if b.ask:
                A.append(b.ask)
                if (ans.pop(0) if ans else True):
                    pre = I.defect_preset(db, b.record["id"])
                    D.append(pre)
                    pend = {"id": b.record["id"]} if pre is not None else None
                    if pend and sc.get("afterDef"):
                        lb = I.link_defect(db, Built(record={"id": sc["afterDef"]}, message="m"), pend["id"], now=NOW)
                        assert lb.message == "m · 정기검사 기록에 연결"
                        apply(db, lb.changes, acc)
                        after, pend = "정기검사 기록", None
        assert T == w["toast"], sc
        assert O == w["offers"], sc
        assert [{**a, "items": [html.unescape(x) for x in a["items"]]} for a in w["asked"]] == A, sc
        assert jj(D) == w["dpre"], sc
        assert {"after": after, "pend": pend} == w["ret"], sc
        assert got_changes(acc) == want_changes(w), sc


@pytest.mark.parametrize("name", list(SETS))
def test_to_defect_same_as_v6(name):
    db = db_of(name)
    for w in SETS[name]["out"]["toDef"]:
        pre = I.defect_preset(db, w["id"])
        assert jj([pre] if pre is not None else []) == w["dpre"], w["id"]
        assert (pre is not None) == (w["ret"] is not None)


@pytest.mark.parametrize("name", list(SETS))
def test_delete_same_as_v6(name):
    for w in SETS[name]["out"]["dels"]:
        db, acc = db_of(name), {}
        q = I.delete_info(db, w["id"])
        if q is None:
            assert w["asked"] == [] and w["changes"] == []
            continue
        assert [{"title": q["title"], "msg": "", "items": q["items"], "ok": ""}] == \
               [{**a, "items": [html.unescape(x) for x in a["items"]]} for a in w["asked"]], w["id"]
        assert q["files"] == len(w["dropped"]) or not w["ans"]
        if not w["ans"]:
            assert w["changes"] == []
            continue
        b = I.delete_insp(db, w["id"], now=NOW)
        apply(db, b.changes, acc)
        assert [["되돌리기", b.message]] == w["offers"]
        assert got_changes(acc) == want_changes(w), w["id"]


# ---- 차종 주기 · 부품 예외 주기 ----
@pytest.mark.parametrize("name", list(SETS))
def test_model_cycles_same_as_v6(name):
    for w in SETS[name]["out"]["mc"]:
        db, acc = db_of(name), {}
        rows = I.model_cycles(db)
        want = w["ret"]["rows"]
        if rows:
            assert [[r["model"], str(r["n"]), ["input", r["model"], r["value"], "없음"]] for r in rows] == want
        else:
            assert want == [[I.MC_EMPTY]]
        assert w["ret"]["help"] == I.MC_HELP and w["ret"]["title"] == "정기검사 차종별 기본 주기"
        if w["vals"] is None:
            continue
        vals = {r["model"]: w["vals"].get(r["model"], r["value"]) for r in rows}
        b = I.save_model_cycles(db, vals)
        want = want_changes(w, db)
        apply(db, b.changes, acc)
        assert [b.message] == w["toast"]
        assert got_changes(acc) == want


@pytest.mark.parametrize("name", list(SETS))
def test_part_cycle_same_as_v6(name):
    for w in SETS[name]["out"]["pc"]:
        db, acc = db_of(name), {}
        v = I.part_cycle_form(db, w["pn"])
        assert {"partNo": v["partNo"], "inspCycle": v["inspCycle"], "title": "부품 예외 주기"} == w["ret"]
        if w["vals"] is None:
            continue
        b = I.save_part_cycle(db, w["vals"][0], w["vals"][1], now=NOW)
        if b.error:
            assert [b.error] == w["toast"] and w["changes"] == []
            continue
        apply(db, b.changes, acc)
        assert [b.message] == w["toast"]
        assert got_changes(acc) == want_changes(w)


def test_save_touches_no_defect():
    """저장 · 삭제 · 주기 저장이 보내는 불량 기록은 읽을 때 맞춘 것뿐 (아무 것도 바꾸지 않은 저장과 같음)."""
    from qis.domain.defect_form import _after_save, _changed, _work_copy
    db = db_of("검사")
    colls = _work_copy(db)
    _after_save(db, colls, db.today, NOW)
    base = {(c, i): jj(d) for c, i, d in _changed(db, colls) if c == "defects"}
    f = I.open_form(db, None, {"partNo": "QP-92"})
    f.values["it_hm"] = "불합격"
    outs = [I.save_insp(db, f, now=NOW, new_id="n1"), I.delete_insp(db, "x2", now=NOW), I.save_part_cycle(db, "QP-1", "4", now=NOW)]
    for b in outs:
        assert {(c, i): jj(d) for c, i, d in b.changes if c == "defects"} == base


def test_golden_covers():
    """골든이 고루 들었는지 — 상태 다섯 가지 · 묶음 (공용 · 차종 미정 · 한글 차종) · 재검사 안내 · 불량 연결 · 첨부 이름."""
    o = SETS["검사"]["out"]
    sts = {r["cells"][0] for l in o["lists"] for r in l["rows"] if "cells" in r}
    assert sts == {"지연", "불합격 · 재검사", "미검사", "도래", "정상"}
    grps = {r["grp"].split(" —")[0] for l in o["lists"] for r in l["rows"] if "grp" in r}
    assert {"공용 (캐리오버)", "차종 미정", "가나9", "가나10"} <= grps
    assert any(s_["offers"] for s_ in o["saves"]) and any(s_["ret"]["after"] for s_ in o["saves"])
    assert any(any(c in ("settings", "parts") for c, _, _ in s_["changes"]) for s_ in o["saves"])
    assert any("PDF " in r["cells"][4] for h in o["hist"] for r in h.get("rows", []) if "cells" in r)
    assert any(d["dpre"] and "sev" in d["dpre"][0] for d in o["toDef"])
    assert any(l["rows"] and "empty" in l["rows"][0] for s_ in GOLD["sets"] for l in s_["out"]["lists"])
