"""A3 보고서 · 이력 출력 골든 — v6.1 a3Report 가 만든 HTML · 파일 이름 · 안내, progHistHTML (이력 출력이 인쇄하는 칸) 이
qis/domain/a3.py 의 것과 글자 그대로 같은지. 사진은 v6 첨부 저장소 모양으로 두고 qis/files.py 로 읽는다.
"""
from __future__ import annotations

import difflib
import json
from datetime import timezone
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import a3 as A
from qis.domain import dash_report as DR
from qis.files import Files
from test_prog_golden import filt

pytestmark = pytest.mark.usefixtures("v61_rules")   # v6.1 과 같은지 보는 시험
GOLD = json.loads((Path(__file__).parent / "golden" / "a3_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in GOLD["sets"]}


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setattr(DR, "LOCAL_TZ", timezone.utc)


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    for f in GOLD["files"]:
        p = d / "files" / f["id"][:2] / f"{f['id']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(f, ensure_ascii=False), encoding="utf-8")
    return Files(d)


def _diff(a: str, b: str) -> str:
    return "\n".join(list(difflib.unified_diff(a.split("\n"), b.split("\n"), "v6", "py", lineterm="", n=1))[:40])


@pytest.fixture(scope="module", params=list(SETS))
def case(request):
    s = SETS[request.param]
    return s["name"], Db.from_records(s["records"], today=GOLD["today"], now=GOLD["now"]), s["out"]


def test_a3_same_as_v6(case, files):
    name, db, out = case
    for g in out["a3"]:
        r = A.a3_html(db, g["kind"], g["id"], files.get_many)
        assert ([r["toast"]] if r["toast"] else []) == g["toasts"], (name, g["kind"], g["id"])
        assert r["fname"] == g["fname"]
        assert r["html"] == g["html"], (name, g["kind"], g["id"], _diff(g["html"] or "", r["html"] or ""))


def test_hist_same_as_v6(case):
    name, db, out = case
    from qis.domain import prog as PG
    for g in out["hists"]:
        f = filt(g["f"])
        c = PG.prog_list(db, f).sel
        h = A.prog_hist_html(db, c, f)
        assert h == g["html"], (name, g["f"], _diff(g["html"], h))


def test_ready_same_as_v6(case):
    """A3 를 낼 수 있는지 (v6 a3Ready) — 모든 RCA · NCR · 불량 · 정기검사 부품."""
    from qis.domain import prog as PG
    name, db, out = case
    for k, rid, want in out["ready"]:
        assert A.a3_ready(db, PG.prog_bundle(db, k, rid)) == want, (name, k, rid)


def test_golden_covers():
    A3 = [x for s in GOLD["sets"] for x in s["out"]["a3"] if x["html"]]
    hs = [x["html"] for x in A3]
    assert {x["kind"] for x in A3} >= {"case", "ncr", "defect"}
    for t in ('<div class="ph">', "<svg viewBox", '<img src="data:', "원인 분석 중", "대책 수립 전", "발생: ", "유출: ", "FAR: 요청", "실수방지: ",
              "구상 청구", "미회수", "귀책 미정 — 정산 대기", "비용 미입력", "기록 없음", "…", "검증 전", "표준화 반영", "NCR 유효성 검증 ",
              "사내 대책 검증", "협력사 대책서 평가", "/ 로트", "LOT ", "완성품 ", '<td class="ng">', '<td class="ok">', "격리: ", "임시조치: "):
        assert any(t in h for h in hs), t
    assert any("(0.13%)" in h for h in hs)                 # toFixed 반올림 (0.125)
    R = {r[2] for s in GOLD["sets"] for r in s["out"]["ready"]}
    assert R == {"", "RCA 종결 뒤에 출력할 수 있습니다", "NCR 종결 뒤에 출력할 수 있습니다", "연결된 불량의 처리가 끝난 뒤에 출력할 수 있습니다",
                 "불량 처리가 완료된 뒤에 출력할 수 있습니다"}
    H = [x["html"] for s in GOLD["sets"] for x in s["out"]["hists"]]
    assert any(" disabled " in h for h in H) and any('class="b s noprint"  title' in h for h in H)
    assert GOLD["source"] == "qis-desktop 6fe15b7"
