"""사내 대책 창 골든 — v6.1 의 사내 대책 창(editIca · saveIca · icaRework)과 이 프로그램이 같은지.

같은 입력 → 창이 처음 보이는 값, 확인 문구 · 안내 글, 서버로 보내는 묶음 (빈 값끼리의 차이는 v6 저장과 같이 뺌).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ica_cases import CASES
from qis.domain import Db
from qis.domain import ica as I
from qis.domain.contain import SD_DOCS
from qis.domain.defect_form import Built
from qis.write.writer import diff

G = json.loads((Path(__file__).parent / "golden" / "ica_v61.json").read_text(encoding="utf-8"))
BY = {c["name"]: c for c in G["cases"]}


def db0() -> Db:
    return Db.from_records(G["base"], today=G["today"], now=G["now"])


def fill(f: I.IcaForm, case: dict) -> None:
    for k, v in case["set"]:
        k = k[4:]
        if k == "level":
            f.values["level"] = v
            f.level_touched = True
        elif k.startswith("doc_"):
            _, doc, part = k.split("_")
            f.docs[doc][part] = v
        else:
            f.values[k] = v
    if case.get("vlots") is not None:
        f.vlots = json.loads(json.dumps(case["vlots"]))


def run_case(case: dict, db: Db | None = None) -> tuple[Built, I.IcaForm | None]:
    db = db or db0()
    if case.get("rework"):
        return I.rework(db, case["id"], now=G["now"]), None
    f = I.open_ica(db, case["id"])
    shown = {"level": f.values["level"], "verifyResult": f.values["verifyResult"], "d4": f.values["d4"], "due": f.values["due"],
             "docs": [f.docs[k]["st"] for k, _ in SD_DOCS], "vlots": json.loads(json.dumps(f.vlots)), "auto": f.auto}
    fill(f, case)
    b = I.save_ica(db, f, now=G["now"])
    b.shown = shown
    return b, f


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_save_same_as_v6(case):
    want = BY[case["name"]]
    base = {(r["coll"], r["id"]): r["data"] for r in G["base"]}
    got, _ = run_case(case)
    if "shown" in want:
        assert got.shown == want["shown"]
    if not want["ret"]:
        assert got.error == want["toast"] and not got.changes
        return
    assert not got.error, got.error
    assert got.message == want["toast"]

    def real(chs):
        return {(c, i): d for c, i, d in chs if base.get((c, i)) is None or diff(base[(c, i)], d)}
    w = real([(c["coll"], c["id"], c["data"]) for c in want["changes"]])
    g = real(got.changes)
    assert sorted(g) == sorted(w)
    for k in w:
        assert json.loads(json.dumps(g[k], ensure_ascii=False)) == w[k], k


def test_cases_cover_paths():
    toasts = {c["toast"].split(" — ")[0].split(" (")[0] for c in G["cases"]}
    assert {"사내 대책을 저장했습니다", "사내 대책 완료", "사내 대책을 다시 시작했습니다", "대책 완료일을 먼저 입력하세요",
            "유효성 검증일이 대책 완료일", "사내 대책 완료 전에"} <= toasts
    assert sum(1 for c in G["cases"] if not c["ret"]) >= 6 and len(G["cases"]) == len(CASES)


def test_vlot_verdict_and_note():
    db = db0()
    rows = [{"lot": "a", "insp": "100", "ng": "0"}, {"insp": "1,000 EA", "ng": "3개"}, {"insp": "", "ng": ""}, {"insp": 5, "ng": ""},
            {"insp": "", "ng": "0"}]
    assert [I.vlot_verdict(r) for r in rows] == ["합격", "불합격", "", "합격", ""]
    assert I.vlot_note(db, rows) == "합격 2 LOT · 불합격 1 LOT — 검증 결과 ‘무효(재발)’ 검토"
    ok3 = [{"insp": "1", "ng": ""}] * 3
    assert I.vlot_note(db, ok3) == "합격 3 LOT · 3 LOT 무불량 충족 — 검증일·결과 ‘유효’를 입력하면 종결됩니다"
    assert I.vf_valid_msg(ok3[:2], 3) == "검증 LOT 합격이 2개입니다 — 3개 이상이어야 ‘유효’로 종결합니다 (설정에서 변경)"
    assert [k for k, _ in I.shown_keys("간이 대책")] == ["d4", "d5", "d6"] and I.shown_keys("불필요(기록만)") == []
