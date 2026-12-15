"""비용 · 구상 창과 진행 기록 창 골든 — v6.1 화면(openCost · openLog)에 같은 조작을 한 결과와 이 프로그램이 같은지.

비교: 안내 글, 창에 보이는 합계 · 구상 상태, 서버로 보내는 묶음 (빈 값끼리의 차이는 v6 저장과 같이 뺌),
기록 목록의 순서 · 글 · 표시, 마지막 직접 기록(lastM), 미회수 금액 · 부품 원화 단가.
새 비용 줄 · 새 기록의 번호는 매번 달라서 'NEW' 로 바꿔 비교한다.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from costlog_cases import COST, LOGS
from qis.domain import Db
from qis.domain import cost as C
from qis.domain import defect_list as DL
from qis.domain import logs as G_
from qis.domain import progress as P
from qis.domain.defect_form import Built, _part_by_no
from qis.domain.js import js_trim
from qis.write.writer import diff

G = json.loads((Path(__file__).parent / "golden" / "costlog_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in G["cases"]}
BASE = {(r["coll"], r["id"]): r["data"] for r in G["base"]}


def db0() -> Db:
    return Db.from_records(G["base"], today=G["today"], now=G["now"])


def _norm_ids(coll, rid, data):
    """새로 만든 비용 줄 · 기록의 번호 → 'NEW'."""
    d = json.loads(json.dumps(data, ensure_ascii=False))
    old = BASE.get((coll, rid)) or {}
    for key in ("costs", "logs"):
        known = {x.get("id") for x in (old.get(key) or [])}
        for x in d.get(key) or []:
            if x.get("id") not in known:
                x["id"] = "NEW"
    return d


def same_changes(want, got):
    def real(chs):
        return {(c, i): _norm_ids(c, i, d) for c, i, d in chs if BASE.get((c, i)) is None or diff(BASE[(c, i)], d)}
    w = real([(c["coll"], c["id"], c["data"]) for c in want])
    g = real(got)
    assert sorted(g) == sorted(w)
    for k in w:
        assert g[k] == w[k], k


def _badge(db, f) -> str:
    st, o = C.claim_badge(db, f)
    return (st + (f" 미회수 {DL.won(o)}원" if o else "")) if st else "미청구"


def _shown(db, f) -> dict:
    return {"tot": DL.won(C.cost_sum(f)), "amt": DL.won(C.base_qty(f) * C.base_price(db, f)), "badge": _badge(db, f)}


def run_cost(case, db=None):
    db = db or db0()
    f = C.open_cost(db, case["id"])
    first = {**_shown(db, f), "cat": C.default_cat(f), "recvs": json.loads(json.dumps(f.claim.get("recvs") or []))}
    toasts = []
    for op in case["ops"]:
        k, m = op[0], ""
        if k == "row":
            C.set_row(f, op[1], op[2], op[3])
        elif k == "add":
            m = C.add_cost(db, f, {})
        elif k == "base":
            f.base[op[1]] = op[2]
        elif k == "addBase":
            m = C.add_base_cost(db, f, op[1])
        elif k == "labor":
            m = C.add_labor(db, f, op[1], op[2])
        elif k == "del":
            f.costs.pop(op[1])
        elif k == "claim":
            f.claim[op[1]] = op[2]
        elif k == "addRecv":
            C.add_recv(db, f)
        elif k == "recv":
            f.claim["recvs"][op[1]][op[2]] = op[3]
        elif k == "delRecv":
            f.claim["recvs"].pop(op[1])
        elif k == "reqCosts":
            C.req_from_costs(f)
        elif k == "reqBase":
            C.req_from_base(db, f)
        if m:
            toasts.append(m)
    return C.save_cost(db, f, now=G["now"]), first, _shown(db, f), toasts


@pytest.mark.parametrize("case", COST, ids=[c["name"] for c in COST])
def test_cost_same_as_v6(case):
    want = BY[case["name"]]
    got, first, last, toasts = run_cost(case)
    wf = {k: want["first"][k] for k in first}
    assert first == wf and last == want["last"] and toasts == want["toasts"]
    assert got.message == want["toast"]
    same_changes(want["changes"], got.changes)


def run_log(case, db=None) -> Built:
    db = db or db0()
    b = G_.open_book(db, "defect", case["id"])
    keys = ("date", "band", "time", "kind", "party", "method", "text", "result")
    op = case["op"]
    if op == "add":
        v = {**G_.draft_defaults(db), **{k: case[k] for k in keys if k in case}}
        return G_.add_log(db, b, **v, now=G["now"], new_id="NEW")
    if op == "edit":
        v = {**G_.edit_defaults(b.own[case["i"]]), **{k: case[k] for k in keys if k in case}}
        return G_.edit_log(db, b, case["i"], **v, reason=case.get("reason", ""), now=G["now"])
    if op == "void":
        return G_.void_log(db, b, case["i"], case.get("reason", ""), now=G["now"])
    if op == "del":
        return G_.del_log(db, b, case["i"], now=G["now"])
    return G_.move_log(db, b, case["i"], case["dir"], now=G["now"])


@pytest.mark.parametrize("case", LOGS, ids=[c["name"] for c in LOGS])
def test_log_same_as_v6(case):
    want = BY[case["name"]]
    got = run_log(case)
    if not want["ret"]:
        assert (got.error or got.message) == want["toast"] and not got.changes
        return
    assert not got.error, got.error
    assert got.message == want["toast"]
    same_changes(want["changes"], got.changes)


def _row(x: dict) -> dict:
    return {"i": x.get("_i"), "date": x.get("date") or "", "when": G_.lg_when(x), "kind": x.get("kind"), "text": x.get("text"),
            "src": x.get("src") or "", "auto": bool(x.get("auto")), "ro": bool(x.get("ro")), "void": bool(x.get("void")),
            "late": G_.is_late(x), "hist": len(x.get("hist") or []), "sys": bool(x.get("sys"))}


def test_log_list_same_as_v6():
    db = db0()
    for w in G["view"]["lists"]:
        b = G_.open_book(db, "defect", w["id"])
        assert [_row(x) for x in G_.entries(db, b)] == w["all"], w["id"]
        b.hide_auto = True
        assert [_row(x) for x in G_.entries(db, b)] == w["manual"], w["id"]
        assert [list(G_.can_move(b, i)) for i in range(len(b.own))] == w["moves"], w["id"]


def test_last_manual_and_money_same_as_v6():
    db = db0()

    def lm(kind, o):
        m = G_.case_last_manual(db, kind, o)
        ll = G_.last_log(o) if kind == "defect" else None
        return {"id": o["id"], "last": P.case_last(db, kind, o),
                "lastM": {"date": m.get("date"), "text": m.get("text"), "src": m.get("src") or ""} if m else None,
                "lastLog": ll.get("id") if ll else None}
    by = lambda rows: {r["id"]: r for r in rows}  # noqa: E731  (v6 화면과 목록 순서가 다를 수 있어 번호로 맞춤)
    assert by(lm("defect", d) for d in db.defects) == by(G["view"]["defects"])
    assert by(lm("ncr", n) for n in db.ncrs) == by(G["view"]["ncrs"])
    prog = [{"kind": c["kind"], "id": c["id"],
             "lastM": {"date": c["lastM"].get("date"), "text": c["lastM"].get("text"), "src": c["lastM"].get("src") or ""} if c["lastM"] else None}
            for c in P.prog_cases(db, True) if c["kind"] in ("ncr", "defect")]
    key = lambda r: (r["kind"], r["id"])  # noqa: E731
    assert sorted(prog, key=key) == sorted(G["view"]["prog"], key=key) and any(r["lastM"] for r in prog)
    money = [{"id": d["id"], "out": C.outstanding(d), "part": C.part_krw(db, _part_by_no(db, js_trim(str(d.get("partNo") or ""))))}
             for d in db.defects]
    assert by(money) == by(G["view"]["cost"]) and any(r["out"] for r in money) and any(r["part"] == 3500 for r in money)


def test_issue_logs_normalized_on_read():
    """예전 형식 이슈 기록(at · who · rec · edits)을 읽을 때 v6 과 같은 구조로 바꿈 (base 는 v6 이 바꿔 저장한 것)."""
    raw = json.loads((Path(__file__).parent / "fixtures" / "costlog_extra.json").read_text(encoding="utf-8"))["records"]
    mine = Db.from_records(raw, today=G["today"], sync=False).by_id("issues", "iK")["logs"]
    assert mine == BASE[("issues", "iK")]["logs"] and mine[1]["sys"] is True and mine[0]["hist"][0]["band"] == "오전"


def test_scenes_cover_paths():
    toasts = {c["toast"] for c in G["cases"]} | {t for c in G["cases"] for t in c.get("toasts", [])}
    assert {"같은 내용의 비용이 이미 있습니다", "작업시간을 입력하세요", "불량 발생수량을 입력하세요", "단가를 입력하세요", "기록을 저장했습니다",
            "기록을 수정했습니다", "기록을 취소 처리했습니다", "기록을 삭제했습니다", "순서를 바꿨습니다", "수정 사유를 입력하세요",
            "취소 사유를 입력하세요", "실행 내용을 입력하세요"} <= toasts
