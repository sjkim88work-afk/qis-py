"""대시보드 골든 — v6.1 (qis-desktop 6fe15b7) 대시보드의 윗줄 (영역 카드 셋 + 이번 달 발생), 메뉴 옆 숫자, '할 일' 표가
이 프로그램 (qis/domain/dash.py) 과 같은지. 무작위 기록 네 묶음 (기본 · 최근 + PPM · 적음 · 빈 DB), 기준월 네 개.

할 일 표: 줄마다 구분 배지 (색 · 글 · 풍선 도움말) · 대상 (글 · 누르면 하는 일) · 내용 글 · 내용 안의 링크 · 단추, 머리의 배지 · 건수 ·
'전체 N건 보기' · '외 N건', 모두 펼침과 줄여 보기 둘 다. 누르면 하는 일은 v6 onclick 글을 (함수, 인자…) 로 읽어 비교한다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import dash as D

pytestmark = pytest.mark.usefixtures("v61_rules")   # v6.1 과 같은지 보는 시험

GOLD = json.loads((Path(__file__).parent / "golden" / "dash_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in GOLD["sets"]}


def act(js: str):
    """v6 onclick 글 → (함수, 인자…). 정기검사 거르기 · editInsp(null,{partNo:"…"}) 도 읽음."""
    if not js:
        return None
    m = re.fullmatch(r"state\.ipf=\{status:'(\w+)',q:''\};go\('insp'\)", js)
    if m:
        return ("go", "insp", m.group(1))
    m = re.fullmatch(r"(\w+)\((.*)\)", js)
    assert m, js
    args = []
    rest = m.group(2)
    while rest:
        rest = rest.lstrip(",")
        if rest.startswith("'"):
            e = rest.index("'", 1)
            args.append(rest[1:e])
            rest = rest[e + 1:]
        elif rest.startswith("null"):
            args.append(None)
            rest = rest[4:]
        elif rest.startswith('"'):
            v, n = json.JSONDecoder().raw_decode(rest)
            args.append(v)
            rest = rest[n:]
        elif rest.startswith("{partNo:"):
            v, n = json.JSONDecoder().raw_decode(rest[8:])
            args.append({"partNo": v})
            rest = rest[8 + n + 1:]
        else:
            raise AssertionError(js)
    return (m.group(1), *args)


@pytest.fixture(scope="module", params=list(SETS))
def case(request):
    s = SETS[request.param]
    return s["name"], Db.from_records(s["records"], today=GOLD["today"]), s["out"]


def test_nav_counts(case):
    name, db, out = case
    assert D.nav_counts(db) == out["nav"], name


def test_top(case):
    name, db, out = case
    for g in out["kp"]:
        assert g["top"] == f"{db.settings.get('company') or '품질정보시스템'} · {db.today}"
        mine = D.top(db, g["m"])
        assert [x["h"] for x in mine] == [x["h"] for x in g["groups"]], (name, g["m"])
        for a, b in zip(mine, g["groups"]):
            assert [(k["l"], k["s"], k["v"], k["cls"], k["go"]) for k in a["kpis"]] == \
                   [(k["l"], k["s"], k["v"], k["cls"], act(k["go"])) for k in b["kpis"]], (name, g["m"], a["h"])
            assert [(x["t"], x["go"]) for x in a["btns"]] == [(x["t"], act(x["go"])) for x in b["btns"]], (name, a["h"])


def _row(r: D.Row) -> dict:
    return {"kind": r.kind, "who": r.who and {**r.who}, "text": r.text, "links": r.links, "btns": r.btns}


def _grow(r: dict) -> dict:
    return {"kind": r["kind"], "who": r["who"] and {"t": r["who"]["t"], "go": act(r["who"]["go"]), "tag": r["who"]["tag"]}, "text": r["text"],
            "links": [{"t": x["t"], "go": act(x["go"])} for x in r["links"]], "btns": [{"t": x["t"], "go": act(x["go"])} for x in r["btns"]]}


@pytest.mark.parametrize("all_", [True, False])
def test_todo(case, all_):
    name, db, out = case
    g = out["todo" if all_ else "short"]
    td = D.todo(db)
    mine = [_row(r) for r in td.shown(all_)]
    theirs = [_grow(r) for r in g["rows"]]
    for n, (a, b) in enumerate(zip(mine, theirs)):
        assert a == b, (name, n)
    assert len(mine) == len(theirs), name
    assert td.head() == g["head"] and td.cnt() == g["cnt"] and td.toggle(all_) == g["toggle"] and td.more(all_) == g["more"], name
    assert act(g["headGo"]) == (("dashGo", "late") if td.late_n else None)


def test_golden_covers():
    """골든에 할 일의 모든 종류가 들어 있는지 (빠지면 장면 · 데이터를 늘릴 것)."""
    kinds = {(r["kind"] or {}).get("t", "") for s in GOLD["sets"] for r in s["out"]["todo"]["rows"]}
    tags = {re.sub(r"^\d+일 정체$", "N일 정체", re.sub(r"에스컬레이션 \d+회", "에스컬레이션 N회", k)) for k in kinds}
    assert any(re.fullmatch(r"\d{4}-\d\d-\d\d (오늘|D-\d)", k) for k in kinds) and any(re.fullmatch(r"\d{4}-\d\d-\d\d D\+\d+", k) for k in kinds)
    need = {"격리 확인", "이슈 분류 대기", "이슈 종결 대기", "봉쇄 지연", "신속대응 지연", "정기검사 지연", "재검사 필요", "정기검사 도래",
            "RCA 독촉", "RCA 재확인", "조치 지연", "미통보", "통보 지연", "재발 · 재대책 필요", "D3 봉쇄 지연", "에스컬레이션 N회", "회신지연",
            "유효성지연", "유효성 임박", "FAR 회신 지연", "FAR 미요청", "귀책 판정 대기", "원인 불명 검토", "사내 대책 지연", "사내 대책 재발",
            "사내 유효성 지연", "FAR 지연", "RCA 권고", "NCR 권고", "정산 대기", "비용 미입력", "구상 미청구", "7일+ 미완료", "기록 없음",
            "PPM 초과 · SCAR 권고", "미회수 30일+", "N일 정체"}
    assert need <= tags, sorted(need - tags)


def test_stale_badge_and_short_view_rules():
    """v6.1 staleBadge (30일+ 빨강 · 14일+ 주황) 과 줄여 보기 (앞 6줄 + max(nAct, 6) 뒤의 정체 줄) — 골든에 없는 경계."""
    assert [D.stale_badge(n)["cls"] for n in (13, 14, 29, 30, 998)] == ["mut", "warn", "warn", "bad", "bad"]
    assert D.stale_badge(999) == D._bg("mut", "기록 없음") and D.stale_badge(30, "일 정체")["t"] == "30일 정체"
    rows = [D.Row(None, None, str(i), [], [], []) for i in range(12)]
    t = D.Todo(rows[:10], 3, 0, 0, 0, {})
    assert t.shown(False) == rows[:10] and t.more(False) == ""
    t = D.Todo(rows, 8, 0, 0, 0, {})
    assert t.shown(False) == rows[:6] + rows[8:] and t.more(False).startswith("외 2건")


def test_dash_go_targets():
    """v6.1 dashGo — 누른 숫자의 목록과 거르기."""
    m = "2026-02"
    assert D.dash_go("defM", m) == ("defect", {"from": "2026-02-01", "to": "2026-02-28"})
    assert D.dash_go("sevA", m) == ("defect", {"from": "2026-02-01", "to": "2026-02-28", "sev": "A"})
    assert D.dash_go("copq", m) == ("copq", {"year": "2026"})
    assert [D.dash_go(k, m) for k in ("ncrOpen", "replyLate", "verifyLate", "inv", "ncrRec", "late")] == [
        ("ncr", {"status": "open"}), ("ncr", {"status": "replyLate"}), ("ncr", {"status": "verifyLate"}), ("defect", {"status": "inv"}),
        ("defect", {"status": "ncrRec"}), ("prog", {"late": True})]
