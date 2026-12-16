"""입고 가져오기 · 입력 · 내보내기 골든 — v6.1 의 파일 읽기 (readXlsx · parseCSV · decodeText · parseRows), 입고 내역 가져오기
(rlSet · rlRender · rlApply), 월별 입고수량 가져오기 (riSet · riRenderMap · riPreview · riCommit), 직접 입력 · 수정 (editReceipts),
입고 내역 표 (rcvLinesCard), 엑셀 내보내기 (exportSupCSV · exportRcvLinesCSV · 양식) 가 이 프로그램 (qis/domain/rcv.py · xlsx.py) 과 같은지.

골든: tools/make_rcv_golden.py 가 qis-desktop 6fe15b7 을 크롬에서 돌려 적은 tests/golden/rcv_v61.json (묶음 셋: 입고 · 많음 · 빈).
견본 파일 바이트도 골든에 있어 같은 바이트를 읽는다. 저장은 서버로 보내는 묶음 (협력사 · 입고 기록) 을, 내보내기는 xlsx 바이트를 비교.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import rcv as R
from qis.domain import xlsx as X

GOLD = json.loads((Path(__file__).parent / "golden" / "rcv_v61.json").read_text(encoding="utf-8"))
NOW = GOLD["now"]
SETS = {s["name"]: s for s in GOLD["sets"]}
FILES = {k: base64.b64decode(v) for k, v in GOLD["files"].items()}


def _ws(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def db_of(name: str) -> Db:
    return Db.from_records(SETS[name]["records"], today=GOLD["today"], now=NOW)


def jj(x):
    return json.loads(json.dumps(x, ensure_ascii=False))


def ids_of(uids):
    it = iter(uids)
    return lambda: next(it)


def got_changes(changes) -> dict:
    return {(c, i): jj(d) for c, i, d in changes if c in ("suppliers", "receipts")}


def want_changes(ch) -> dict:
    return {(c, i): d for c, i, d in ch}


def cell_of(v):
    return ["n", X.js_num(v)] if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def load(name: str):
    """sheetFile 처럼 — (시트들, 고른 시트 이름, 행, 오류 글)."""
    try:
        sh, rows = X.read_file(name, FILES[name])
    except X.XlsxError as e:
        return None, "", None, "파일 읽기 실패: " + str(e)
    if sh is None:
        return None, "", rows, ""
    cur = X.first_sheet(sh)
    return sh, cur, sh[cur], ""


# ---- 파일 읽기 ----
@pytest.mark.parametrize("w", SETS["입고"]["out"]["read"], ids=lambda w: w["name"])
def test_read_same_as_v6(w):
    n, buf = w["name"], FILES[w["name"]]
    if w.get("err"):
        with pytest.raises(X.XlsxError) as e:
            X.read_file(n, buf)
        if w["err"] != "xls":
            assert str(e.value) == w["err"]
        else:
            assert "구버전 .xls" in str(e.value)
        return
    if n.lower().endswith(".xlsx"):
        sh = X.read_xlsx(buf)
        assert [[k, [[cell_of(c) for c in r] for r in rows]] for k, rows in sh.items()] == w["sheets"]
        assert (X.first_sheet(sh) or None) == w["first"]
    else:
        t = X.decode_text(buf)
        assert t == w["text"]
        assert X.parse_csv(t) == w["csv"]
        assert X.parse_rows(t) == w["rows"]


# ---- 입고 내역 가져오기 ----
def rl_run(db: Db, c: dict):
    st, toast = R.RlState(), []
    sheets = cur = None
    if c.get("file"):
        sheets, cur, rows, err = load(c["file"])
        if err:
            toast.append(err)
        else:
            R.rl_set(st, rows, c["file"])
            loaded = True
    loaded = bool(c.get("file")) and not toast
    if c.get("sheet"):
        R.rl_set(st, sheets[c["sheet"]], c["file"])
    if c.get("paste") is not None:
        R.rl_set(st, X.parse_rows(c["paste"]), "붙여넣기")
        loaded = True
    for k, v in c.get("map") or []:
        if v is None:
            st.map.pop(k, None)
        else:
            st.map[k] = v
    st.add_sup = bool(c.get("addSup"))
    return st, toast, sheets, cur, loaded


def rl_view_of(db, st, sheets, cur, loaded) -> dict:
    names = list(sheets) if sheets else []
    so = [[n, n == cur] for n in names] if len(names) > 1 else []
    base = {"rl": {"hdr": st.hdr, "map": st.map, "name": st.name, "n": len(st.rows)}, "sheet": _ws("시트 " + "".join(names)) if so else "",
            "sheetOpts": so}
    if not st.rows:
        return {**base, "head": [], "sels": [], "cls": "", "lines": [R.RL_EMPTY] if loaded else [], "cols": [], "rows": [], "more": ""}
    v = R.rl_view(db, st)
    h = v["head"]
    sels = [str(st.map[k]) if st.map.get(k) is not None and 0 <= st.map[k] < len(h) else "" for k, _, _ in R.RL_F]
    rows = []
    for r in v["rows"]:
        tds = [[r["st"], [[r["cls"], r["st"]]], ""]]
        for (f, (t, cls)) in zip([f for f, l, _ in R.RL_F if l in v["cols"]], r["cells"]):
            if f == "verdict":
                tds.append([_ws(t), [[cls, _ws(t)]], ""])
            else:
                tds.append([_ws(t), [], "bad" if cls == "bad" else ""])
        rows.append(tds)
    return {**base, "head": h, "sels": sels, "cls": "help" if v["ok"] else "banner", "lines": [_ws(x) for x in v["lines"]],
            "cols": (["상태"] + v["cols"]) if v["rows"] else [], "rows": rows, "more": v["more"]}


@pytest.mark.parametrize("name", list(SETS))
def test_rl_same_as_v6(name):
    for w in SETS[name]["out"]["rl"]:
        c = w["c"]
        db = db_of(name)
        st, toast, sheets, cur, loaded = rl_run(db, c)
        got = rl_view_of(db, st, sheets, cur, loaded)
        want = w["view"]
        want = {**want, "rl": {**want["rl"]}}
        if want["lines"] == [R.RL_EMPTY]:     # v6 은 전의 내용을 남겨 둠 (안내와 다른 내용이 등록될 수 있음) — 여기서는 비움
            want["rl"] = {"hdr": 0, "map": {}, "name": "", "n": 0}
        assert got == want, c
        assert toast == w["toast0"], c
        if c.get("apply"):
            b = R.rl_apply(db, st, NOW, ids_of(w["ap"]["uids"]))
            if b.error:
                assert w["ap"]["toast"] == [b.error] and not w["ap"]["changes"], c
                continue
            assert [b.message] == w["ap"]["toast"], c
            assert [["되돌리기", b.offer]] == w["ap"]["offers"], c
            assert got_changes(b.changes) == want_changes(w["ap"]["changes"]), c


# ---- 월별 입고수량 가져오기 ----
FIELD_OPTS = [["", "무시"]] + [[k, lab] for k, lab, _ in R.RCV_FIELDS]


def ri_run(db: Db, c: dict):
    st, toast = R.ri_open(db), []
    sheets = cur = None
    if c.get("year"):
        st.year = c["year"]
    if c.get("defMonth") is not None:
        st.def_month = c["defMonth"]
    if c.get("mode"):
        st.mode = c["mode"]
    st.add_sup = bool(c.get("addSup"))
    pv = None

    def put(rows, nm):
        nonlocal pv
        if R.ri_set(db, st, rows, nm):
            pv = R.ri_preview(db, st)
            return True
        toast.append(R.RI_FEW)
        return False

    loaded_name = ""
    if c.get("file"):
        sheets, cur, rows, err = load(c["file"])
        if err:
            toast.append(err)
        elif put(rows, c["file"]):
            loaded_name = c["file"]
    if c.get("sheet") and put(sheets[c["sheet"]], c["file"]):
        loaded_name = c["file"]
    if c.get("paste") is not None and put(X.parse_csv(c["paste"]), "붙여넣기"):
        loaded_name = "붙여넣기"
    for i, v in c.get("map") or []:
        st.map[i] = v
    if c.get("map"):
        pv = R.ri_preview(db, st)
    return st, toast, sheets, cur, pv, loaded_name


def ri_view_of(db, st, sheets, cur, pv, nm) -> dict:
    names = list(sheets) if sheets else []
    so = [[n, n == cur] for n in names] if len(names) > 1 else []
    cols = []
    for x in R.ri_columns(st):
        opts = FIELD_OPTS + ([list(x["extra"])] if x["extra"] else [])
        cols.append([x["head"], x["value"], opts])
    rows, badges, banner, src = [], [], "", ""
    btn = ["반영", True]
    if pv is not None:
        banner = pv["msg"]
        btn = [pv["button"], not pv["n"]]
        if not pv["msg"]:
            badges = [list(b) for b in pv["badges"]]
            src = pv["src"]
            for r in pv["rows"]:
                rows.append([[_ws(r["label"]), r["m"], r["qty"] + (f" ({r['rows']}행 합산)" if r["rows"] > 1 else ""), r["cur"], r["after"], r["st"]],
                             "opacity:.55" if r["dim"] else "", [[r["cls"], r["st"]]]])
            if not rows:
                rows = [[["반영할 데이터가 없습니다."], "", []]]
    head = ""
    if st.rows:
        head = "열 연결 확인 " + ("가로형(월별 열)으로 인식했습니다" if R.ri_wide(st) else "자동 인식 결과 · 틀린 열만 바꾸세요")
    return {"ri": {"hdr": st.hdr, "map": st.map, "name": st.name, "year": st.year, "n": len(st.rows)},
            "name": f"{st.name} · 데이터 {R.ri_data_rows(st)}행" if st.rows else "", "sheet": _ws("시트 " + "".join(names)) if so else "",
            "sheetOpts": so, "mapHead": head, "cols": cols, "banner": banner, "badges": badges, "src": src, "rows": rows, "btn": btn,
            "defMonth": st.def_month, "years": R.ri_years(db)}


@pytest.mark.parametrize("name", list(SETS))
def test_ri_same_as_v6(name):
    for w in SETS[name]["out"]["ri"]:
        c = w["c"]
        db = db_of(name)
        st, toast, sheets, cur, pv, nm = ri_run(db, c)
        got = ri_view_of(db, st, sheets, cur, pv, nm)
        want = dict(w["view"])
        want["rows"] = [[[_ws(t) for t in tds], sty, bg] for tds, sty, bg in want["rows"]]
        got["cols"] = [[_ws(h), v, o] for h, v, o in got["cols"]]
        want["cols"] = [[_ws(h), v, o] for h, v, o in want["cols"]]
        assert got == want, c
        assert toast == w["toast0"], c
        if c.get("commit"):
            cm = w["cm"]
            ans = list(c.get("ans") or [])
            asked = []
            q = R.ri_confirm(db, st) if st.built else None
            ok = True
            if q:
                asked.append({"title": q["title"], "msg": "", "items": q["items"], "ok": q["ok"], "note": ""})
                ok = ans.pop(0) if ans else True
            assert asked == cm["asked"], c
            if not ok or not st.built:
                assert not cm["changes"] and not cm["offers"], c
                continue
            b = R.ri_commit(db, st, NOW, ids_of(cm["uids"]))
            assert [["되돌리기", b.offer]] == cm["offers"], c
            assert got_changes(b.changes) == want_changes(cm["changes"]), c


# ---- 직접 입력 · 수정 ----
LINE_TIP = "입고 내역(거래명세서)으로 계산 — 협력사 품질 탭의 입고 내역에서 확인"


@pytest.mark.parametrize("name", list(SETS))
def test_edit_same_as_v6(name):
    for w in SETS[name]["out"]["edit"]:
        c = w["c"]
        db = db_of(name)
        f = R.receipts_form(db, c["month"])
        rows = []
        for r in f["rows"]:
            if r["lines"]:
                rows.append({"cells": [_ws(r["name"]), _ws(r["items"]), f"{r['value']} 내역"], "input": None, "badges": [["inf", "내역"]], "tip": LINE_TIP})
            else:
                rows.append({"cells": [_ws(r["name"]), _ws(r["items"]), ""], "input": ["r_" + r["id"], r["value"]], "badges": [], "tip": ""})
        if not rows:
            rows = [{"empty": "협력사가 없습니다."}]
        assert f["month"] == w["month"]
        assert rows == w["rows"], c
        assert w["title"] == "월별 입고수량"
        if not c.get("save"):
            continue
        vals = {r["id"]: r["value"] for r in f["rows"] if not r["lines"]}
        vals.update(c.get("vals") or {})
        month = c["setMonth"] if c.get("setMonth") is not None else f["month"]
        sv = w["sv"]
        if not month:
            assert sv["toast"] == ["대상월을 선택하세요"] and not sv["changes"]
            continue
        q = R.receipts_confirm(db, month, vals)
        asked = [{"title": q["title"], "msg": q["msg"], "items": q["items"], "ok": "", "note": q["note"]}] if q else []
        assert asked == sv["asked"], c
        ans = list(c.get("ans") or [])
        if q and not (ans.pop(0) if ans else True):
            assert not sv["changes"]
            continue
        b = R.save_receipts(db, month, vals, NOW, ids_of(sv["uids"]))
        assert [b.message] == sv["toast"], c
        assert got_changes(b.changes) == want_changes(sv["changes"]), c


# ---- 입고 내역 표 ----
@pytest.mark.parametrize("name", list(SETS))
def test_card_same_as_v6(name):
    for w in SETS[name]["out"]["card"]:
        db = db_of(name)
        f = R.RlFilter(**(w["f"] or {}))
        v = R.lines_card(db, f)
        if v is None:
            assert w["muted"] == _ws(R.RL_CARD_EMPTY) and not w["rows"]
            continue
        assert {"m": f.m, "sup": f.sup, "v": f.v, "q": f.q} == w["st"]
        assert _ws("입고 내역 (거래명세서 · 수입검사) " + v["summary"]) == w["sum"]
        sup_ids = [i for i, _ in v["sups"]]
        sels = [{"v": f.m, "opts": [["all", "전체 기간"]] + [[m, m] for m in v["months"]]},
                {"v": f.sup if f.sup in sup_ids else "", "opts": [["", "전체 협력사"]] + [[i, _ws(n)] for i, n in v["sups"]]},
                {"v": f.v, "opts": [["", "전체 판정"], ["합격", "합격"], ["불합격", "불합격"], ["특채", "특채"]]}]
        assert sels == w["sels"]
        assert w["ph"] == R.RL_SEARCH
        assert w["head"] == R.RL_HEAD + [""]
        rows = []
        for r in v["rows"]:
            act = (f"불량 {r['dcnt']} " if r["dcnt"] else "") + "불량 등록"
            bg = [[r["vcls"], r["cells"][8]]] + ([["warn", f"불량 {r['dcnt']}"]] if r["dcnt"] else [])
            rows.append({"ng": r["ng"], "cells": [_ws(x) for x in r["cells"]] + [act], "badges": bg, "link": f"불량 {r['dcnt']}" if r["dcnt"] else ""})
        if not rows:
            rows = [{"ng": False, "cells": [R.RL_NONE], "badges": [], "link": ""}]
        assert rows == w["rows"]
        assert v["more"] == w["more"]


# ---- 엑셀 내보내기 ----
@pytest.mark.parametrize("name", list(SETS))
def test_export_same_bytes_as_v6(name):
    for w in SETS[name]["out"]["exp"]:
        e = w["e"]
        db = db_of(name)
        if e["kind"] == "sup":
            fn, b = R.export_sup(db, e["from"], e["to"])
        elif e["kind"] == "lines":
            fn, b = R.export_lines(db)
        else:
            fn, b = R.export_template()
        assert [[fn, base64.b64encode(b).decode()]] == w["files"], e


# ---- 읽기 도움 (날짜 · 월 · 제목 · 수량 · 판정 · 협력사 찾기 · 열 자동 연결) ----
FN = SETS["입고"]["out"]["fn"]


def test_helpers_same_as_v6():
    db, t = db_of("입고"), GOLD["today"]
    sid = lambda s: s["id"] if s else None  # noqa: E731
    for v, w in FN["dates"]:
        assert R.parse_date_any(v, t) == w, v
    for v, y, w in FN["months"]:
        assert R.parse_month_any(v, y, t) == w, (v, y)
    for v, w in FN["normh"]:
        assert R.norm_h(v) == w, v
    for v, w in FN["numc"]:
        assert cell_of(R.num_c(v)) == w, v
    for v, w in FN["verdict"]:
        assert R.rl_verdict(v) == w, v
    for v, w in FN["unit"]:
        assert R.rl_unit(v) == w, v
    for v, w in FN["code"]:
        assert R.rl_code(v) == w, v
    for v, w in FN["supfind"]:
        assert sid(R.sup_find(db, v)) == w, v
    for n, c, w in FN["findsup"]:
        assert sid(R.find_supplier(db, n, c)) == w, (n, c)
    for h, y, w in FN["automap"]:
        assert R.rcv_auto_map(h, y, t) == w, h
    for h, w in FN["rlmap"]:
        assert R.rl_auto_map(h) == w, h
