"""진행 현황 골든 — v6.1 (qis-desktop 6fe15b7) 진행 현황 화면 (renderProg) 의 왼쪽 목록 (거르기 단추 · 고르기 상자 · 줄 · 기한 칸 ·
도움말) 과 오른쪽 건별 전체 이력 (progHistHTML: 제목 · 흐름 · 보기 단추 · 이력 줄 · 자동 기록 빼기), progOpen 이
qis/domain/prog.py 와 같은지. 기록 묶음은 대시보드 골든과 같고 RCA · 불량 · NCR 기록과 이슈 연결을 더함.
"""
from __future__ import annotations

import json
import re
from datetime import timezone
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import dash_report as DR
from qis.domain import prog as PG
from test_dash_golden import act

pytestmark = pytest.mark.usefixtures("v61_rules")   # v6.1 과 같은지 보는 시험

GOLD = json.loads((Path(__file__).parent / "golden" / "prog_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in GOLD["sets"]}


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setattr(DR, "LOCAL_TZ", timezone.utc)


def W(t) -> str:
    """textContent 를 공백 정리한 것 (골든의 T())."""
    return re.sub(r"\s+", " ", t or "").strip()


def filt(f: dict) -> PG.ProgFilter:
    sel = f.get("sel")
    return PG.ProgFilter(kind=f.get("kind", ""), owner=f.get("owner", ""), stale=f.get("stale", ""), sup=f.get("sup", ""), late=f.get("late", ""),
                         q=f.get("q", ""), sel=(sel["kind"], sel["id"]) if sel else None, hk=f.get("hk", ""), done=bool(f.get("done")),
                         hauto=f.get("hauto", True) is not False)


@pytest.fixture(scope="module", params=list(SETS))
def case(request):
    s = SETS[request.param]
    return s["name"], Db.from_records(s["records"], today=GOLD["today"], now=GOLD["now"]), s["out"]


def test_list(case):
    name, db, out = case
    sups = [["", "전체 협력사"]] + [list(x) for x in PG.sup_options(db)]
    for g in out["lists"]:
        f = filt(g["f"])
        L = PG.prog_list(db, f)
        assert [{"t": W(f"{a} {b}"), "on": on} for a, b, on in L.chips] == g["chips"], (name, g["f"])
        assert g["kind"] == f.kind and g["q"] == f.q
        assert g["sup"] == (f.sup if any(v == f.sup for v, _ in sups) else "")      # 없는 협력사면 고르기 상자는 비어 있는 첫 칸
        assert sups == g["sups"], name
        assert ["전체 담당"] + L.owners == g["owners"], (name, g["f"])
        assert g["owner"] == (f.owner if f.owner in L.owners else "")
        assert g["head"] == ["건", "협력사", "지금 단계", "끝난 날" if f.done else "기한"]
        assert W(L.help) == g["help"], (name, g["f"])
        if not L.rows:
            assert g["rows"] == [{"empty": L.empty}], (name, g["f"])
            continue
        assert len(L.rows) == len(g["rows"]), (name, g["f"])
        for c, r in zip(L.rows, g["rows"]):
            x = PG.row_cells(db, c)
            assert act(r["go"]) == ("progSel", c["kind"], c["id"]), (name, g["f"], r)
            got = {"name": W(x["name"]), "sup": W(x["sup"]), "st": W(x["st"]), "title": x["title"], "dueTitle": x["due_title"],
                   "due": {**x["due"], "t": W(x["due"]["t"])}}
            want = {k: r[k] for k in ("name", "sup", "st", "title", "dueTitle", "due")}
            assert got == want, (name, g["f"], c["kind"], c["id"])
            assert r["sel"] == bool(L.sel and L.sel["id"] == c["id"])


def test_hist(case):
    name, db, out = case
    for g in out["hists"]:
        f = filt(g["f"])
        L = PG.prog_list(db, f)
        if "none" in g:
            assert L.sel is None and g["none"] == PG.NO_SEL, (name, g["f"])
            continue
        c = L.sel
        H = PG.hist(db, c, f)
        assert W(H.h) == g["h"] and W(H.sub) == g["sub"], (name, g["f"])
        assert [{"t": "이력 출력", "go": "progPrint()"}, {"t": H.open_t, "go": f"openCase('{c['kind']}','{c['id']}')"},
                {"t": "닫기", "go": f"progSel('{c['kind']}','{c['id']}')"}] == g["btns"]
        assert [{"cls": "done" if done else "on", "k": k, "st": "끝남" if done else "진행 중", "t": W(t), "title": t} for k, done, t in H.flow] == g["flow"], \
            (name, g["f"])
        assert [{"t": k or "전체", "on": (f.hk or "") == k, "go": f"state.pf.hk='{k}';render()"} for k in H.kinds] == g["kinds"], (name, g["f"])
        assert g["auto"] == f.hauto and W(PG.HIST_HELP) == g["help"]
        if not H.events:
            assert g["rows"] == [{"empty": "조건에 맞는 기록이 없습니다."}], (name, g["f"])
            continue
        assert len(H.events) == len(g["rows"]), (name, g["f"])
        for e, r in zip(H.events, g["rows"]):
            x = PG.event_cells(e)
            got = {"date": W(x["date"]), "kind": x["kind"], "text": W(x["text"] + (f" {x['att']}" if x["att"] else "")), "src": W(x["src"]), "by": W(x["by"])}
            assert got == {k: r[k] for k in got}, (name, g["f"], e)
            assert act(r["go"]) == e["open"], (name, r)


def test_prog_open(case):
    name, db, out = case
    for o in out["opens"]:
        f0 = PG.ProgFilter(late="1", q="x", owner="y", hk="NCR", hauto=False)
        f = PG.prog_open(db, f0, o["kind"], o["id"])
        pf = o["pf"]
        assert (f.late, f.stale, f.q, f.sup, f.owner, f.kind, f.hk, f.done, f.hauto) == \
               (pf["late"], pf["stale"], pf["q"], pf["sup"], pf["owner"], pf["kind"], pf["hk"], pf["done"], pf["hauto"])
        assert f.sel == (pf["sel"]["kind"], pf["sel"]["id"])


def test_golden_covers():
    """경우가 고루 있는지: 끝난 건 · 300건 넘음 없음 확인 · 이슈 · 정기검사 · FAR · RCA 추정 줄 · 시각 · 첨부 · 자동 기록 · 목록에 없는 건 · 없는 건."""
    H = [h for s in GOLD["sets"] for h in s["out"]["hists"]]
    kinds = {r.get("kind") for h in H for r in h.get("rows") or []}
    assert {"이슈", "불량", "FAR", "NCR", "RCA", "정기검사"} <= kinds
    assert any(h.get("none") for h in H) and any(not h["f"].get("done") and h["f"]["sel"]["kind"] in ("rca", "ncr", "defect") and
                                                  "끝남" in [x["st"] for x in h.get("flow", [])] for h in H)
    assert any(re.search(r"\d\d-\d\d \d\d:\d\d", r.get("date", "")) for h in H for r in h.get("rows") or [])
    assert any(r.get("by") == "자동" for h in H for r in h.get("rows") or []) and any(h.get("auto") is False for h in H)
    assert any(f["t"].startswith("끝난 건 ") for s in GOLD["sets"] for g in s["out"]["lists"] for f in g["chips"])
    assert any(o["pf"]["done"] for s in GOLD["sets"] for o in s["out"]["opens"])
    assert GOLD["source"] == "qis-desktop 6fe15b7"


def test_list_max_boundary(monkeypatch):
    """300건 경계 (골든에는 300건 넘는 묶음이 없어 줄 수를 줄여 봄): 꼭 맞으면 안내 없음, 하나 넘으면 '최근 N건만'."""
    s = SETS["적음"]
    db = Db.from_records(s["records"], today=GOLD["today"], now=GOLD["now"])
    n = len(PG.prog_list(db, PG.ProgFilter()).rows)
    monkeypatch.setattr(PG, "LIST_MAX", n)
    L = PG.prog_list(db, PG.ProgFilter())
    assert len(L.rows) == n and L.help == PG.HELP
    monkeypatch.setattr(PG, "LIST_MAX", n - 1)
    L = PG.prog_list(db, PG.ProgFilter())
    assert len(L.rows) == n - 1 and L.total == n and L.help == f"최근 {n - 1}건만 보입니다 (전체 {n}건) — 검색으로 좁히세요. " + PG.HELP
