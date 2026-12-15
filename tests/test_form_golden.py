"""불량 등록 · 수정 창 골든 — v6.1 화면에 같은 입력을 넣고 저장한 결과와 이 프로그램의 결과가 같은지.

비교하는 것: 저장 전 확인 문구, 저장 뒤 안내 문구, 서버로 보내는 기록 묶음 (저장에서 실제로 바뀌는 것만 —
v6 저장도 '빈 값끼리'의 차이는 바뀐 것으로 보지 않으므로 qis.write.writer.diff 로 같은 기준을 씀).
새 불량의 번호는 매번 달라서 v6 번호를 이 프로그램의 번호로 바꿔 비교한다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from form_cases import CASES, DELETES
from qis.domain import Db
from qis.domain import defect_form as F
from qis.write.writer import diff

G = json.loads((Path(__file__).parent / "golden" / "form_v61.json").read_text(encoding="utf-8"))
BY_NAME = {c["name"]: c for c in G["cases"]}
UID = re.compile(r"^[0-9a-z]{12,16}$")   # v6 uid(): 시각(36진) + 무작위 7자


def run_case(case: dict, db: Db | None = None) -> F.Built:
    db = db or Db.from_records(G["base"], today=G["today"], now=G["now"])
    f = F.open_form(db, case["id"])
    for k, v in case["set"]:
        F.set_value(db, f, k, v)
    if case.get("rcv"):
        F.pick_receipt(db, f, case["rcv"])
    if case.get("contain") is not None:
        from qis.domain.contain import ct_row
        f.contain = [ct_row(r) for r in case["contain"]]
    if case.get("closed"):
        f.closed = True
    for k, v in (case.get("sev") or {}).items():
        F.set_sev(f, k, v)
    return F.build(db, f, now=G["now"], new_id="NEWID")


def real_changes(changes, base) -> dict:
    out = {}
    for coll, rid, data in changes:
        old = base.get((coll, rid))
        if old is None or diff(old, data):
            out[(coll, rid)] = data
    return out


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_same_as_v6(case):
    want = BY_NAME[case["name"]]
    base = {(r["coll"], r["id"]): r["data"] for r in G["base"]}
    got = run_case(case)
    if want["ret"] is None:
        assert got.error == want["toast"]
        return
    assert not got.error, got.error
    assert got.message == want["toast"]
    w = real_changes([(c["coll"], c["id"], c["data"]) for c in want["changes"]], base)
    new_ids = [k[1] for k in w if k[0] == "defects" and k not in base]
    assert len(new_ids) == (0 if case["id"] else 1)
    if new_ids:
        assert UID.match(new_ids[0])
        d = w.pop(("defects", new_ids[0]))
        w[("defects", "NEWID")] = {**d, "id": "NEWID"}
    g = real_changes(got.changes, base)
    assert sorted(g) == sorted(w)
    for k in w:
        assert json.loads(json.dumps(g[k], ensure_ascii=False)) == w[k], k


def test_uid_and_now_format():
    assert UID.match(F.uid())
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$", F.now_iso())


def test_new_defect_defaults():
    db = Db.from_records(G["base"], today=G["today"], now=G["now"])
    f = F.open_form(db)
    assert f.values["date"] == G["today"] and f.values["source"] == "수입검사" and f.values["resp"] == "협력사"
    assert f.values["owner"] == "홍길동" and f.values["type"] == db.settings["defectTypes"][0] and f.values["disposition"] == ""
    F.set_value(db, f, "source", "공정")
    assert f.values["resp"] == "미정"                 # 귀책을 고치기 전에는 발생처를 따라감
    F.set_value(db, f, "resp", "사내")
    F.set_value(db, f, "source", "수입검사")
    assert f.values["resp"] == "사내"                 # 직접 고친 뒤에는 그대로


@pytest.mark.parametrize("case", DELETES, ids=[c["name"] for c in DELETES])
def test_delete_same_as_v6(case):
    want = next(c for c in G["deletes"] if c["name"] == case["name"])
    base = {(r["coll"], r["id"]): r["data"] for r in G["base"]}
    db = Db.from_records(G["base"], today=G["today"], now=G["now"])
    n_cases = len(F.links(db, db.by_id("defects", case["id"]))["cases"])
    got = F.delete_changes(db, case["id"], del_ncr=bool(case.get("ncr")), del_cases=[bool(case.get("cases"))] * n_cases, now=G["now"])

    def real(chs):
        return {(c, i): d for c, i, d in chs if d is None or diff(base.get((c, i)), d)}
    w = real([(c["coll"], c["id"], c["data"]) for c in want["changes"]])
    g = real(got)
    assert sorted(g) == sorted(w)
    for k in w:
        assert json.loads(json.dumps(g[k], ensure_ascii=False)) == w[k], k


def test_read_cleanup_same_as_v6():
    """v6 이 읽을 때 고친 내용(migrate: 예전 비용 칸 · 회수액 · LOT 날짜)과 이 프로그램의 읽기 정리가 같은지.
    base 는 v6 이 고친 뒤 저장한 것, 원본은 tests/fixtures/form_extra.json."""
    raw = json.loads((Path(__file__).parent / "fixtures" / "form_extra.json").read_text(encoding="utf-8"))["records"]
    mine = {d["id"]: d for d in Db.from_records(raw, today=G["today"]).defects}
    base = {(r["coll"], r["id"]): r["data"] for r in G["base"]}
    for rid in ("d21", "d22"):
        v6, me = base[("defects", rid)], mine[rid]
        strip = lambda cs: [{k: v for k, v in c.items() if k != "id"} for c in cs]  # noqa: E731  비용 줄 번호는 매번 새로 만듦
        assert strip(me["costs"]) == strip(v6["costs"]), rid
        assert me.get("claim") == v6.get("claim") and me.get("delivDate") == v6.get("delivDate"), rid
        assert not any(k.startswith("c_") or k == "recovered" for k in me), rid
