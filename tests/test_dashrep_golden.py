"""대시보드 아래쪽 · 보고 골든 — v6.1 (qis-desktop 6fe15b7) 의 그림표 카드 (월별 막대 · 파레토 · 완성품, 너비 620 · 900),
월간 특이사항 카드 ('저장됨' 글 · 내용 · 작성자), 자동 요약 초안, 월간 보고 (dashReport) · 주간 보고 (weekReport) HTML 이
qis/domain/dash_report.py 와 글자 그대로 같은지. 기록 묶음은 대시보드 골든과 같고 검토 기록 · 완성품 · 회사 · 로고를 더함.

v6 의 620 너비 그림은 화면에 붙은 뒤 읽은 것이라 브라우저가 다시 쓴 모양 (<line …></line>) 이다 — 그 차이만 맞춰 비교한다.
보고서 안의 그림표 칸 번호 (data-ch="chN") 는 v6 이 여태 그린 그림 수에 따라 달라서 번호만 지우고 비교한다.
"""
from __future__ import annotations

import json
import re
from datetime import timezone
from pathlib import Path

import pytest

from qis.domain import Db
from qis.domain import dash_report as DR

pytestmark = pytest.mark.usefixtures("v61_rules")   # v6.1 과 같은지 보는 시험

GOLD = json.loads((Path(__file__).parent / "golden" / "dashrep_v61.json").read_text(encoding="utf-8"))
SETS = {s["name"]: s for s in GOLD["sets"]}


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setattr(DR, "LOCAL_TZ", timezone.utc)      # 골든은 UTC 로 그림


def dom(svg: str) -> str:
    """innerHTML 로 읽은 모양으로: <x …/> → <x …></x>, 글 안의 &#39; · &quot; → ' · \"."""
    svg = re.sub(r"<(\w+)([^<>]*?)/>", r"<\1\2></\1>", svg)
    return svg.replace("&#39;", "'").replace("&quot;", '"')


def no_ch(html: str) -> str:
    return re.sub(r'data-ch="ch\d+"', 'data-ch="ch"', html)


@pytest.fixture(scope="module", params=list(SETS))
def case(request):
    s = SETS[request.param]
    return s["name"], Db.from_records(s["records"], today=GOLD["today"], now=GOLD["now"]), s["out"]


def test_chart_cards(case):
    name, db, out = case
    for mo in out["months"]:
        m = mo["m"]
        cards = DR.chart_cards(db, m)
        assert [c["h"] for c in cards] == [c["h"] for c in mo["charts"]], (name, m)
        for c, g in zip(cards, mo["charts"]):
            if g["btn"]:
                assert c["btn"]["t"] == g["btn"]["t"] and g["btn"]["go"] == f"state.supFrom='{m}-01';state.supTo=monthEnd('{m}');go('sup')"
            else:
                assert not c.get("btn")
            if g["empty"]:
                assert DR.card_svg(c) == g["empty"], (name, m, c["h"])
                continue
            assert dom(DR.card_svg(c, 620)) == g["svg"], (name, m, c["h"])
            assert DR.card_svg(c, 900) == g["svg900"], (name, m, c["h"])


def test_review_card_and_summary(case):
    name, db, out = case
    for mo in out["months"]:
        m, rv = mo["m"], mo["rev"]
        r = DR.get_review(db, m)
        assert rv["h"] == f"월간 특이사항 · 검토 의견 ({m})" and not rv["open"] and rv["openAfter"]
        assert DR.review_saved_text(r) == rv["saved"], (name, m)
        assert ((r or {}).get("issues") or "") == rv["issues"] and ((r or {}).get("opinion") or "") == rv["opinion"]
        assert DR.review_author(db, r) == rv["author"], (name, m)
        assert [b["t"] for b in rv["btns"]] == ["자동 요약 초안", "보고서로 출력"]
        assert DR.auto_summary(db, m) == mo["summary"], (name, m)


def _diff(a: str, b: str) -> str:
    i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
    return f"\n  py: …{a[max(0, i - 150):i + 150]}\n  v6: …{b[max(0, i - 150):i + 150]}"


def test_month_report(case):
    name, db, out = case
    for mo in out["months"]:
        r = DR.month_report(db, mo["m"])
        assert r["fname"] == mo["report"]["fname"]
        a, b = no_ch(r["html"]), no_ch(mo["report"]["html"])
        assert a == b, (name, mo["m"], _diff(a, b))


def test_week_report(case):
    name, db, out = case
    r = DR.week_report(db)
    assert r["fname"] == out["week"]["fname"]
    assert r["html"] == out["week"]["html"], (name, _diff(r["html"], out["week"]["html"]))


def test_chart_shapes_not_on_dashboard():
    """막대 두 묶음 (범례) · 숫자 이름 (Object.entries 순서) · 긴 이름 · 9개 넘는 항목 · 소수 값 — v6 barSvg · paretoSvg 를 직접 부른 것과 같음."""
    for s in GOLD["sets"]:
        e = s["out"]["extra"]
        assert DR.bar_svg(["1월", "2월", "3월"], [{"name": "건수", "values": [3, 0, 5.5], "color": "#111"},
                                                {"name": "수량 <합>", "values": [10, 2, 0], "color": "#222"}], 200, 500) == e["bar"]
        assert DR.pareto_svg({"b": 5, "10": 3, "a": 1, "2": 3, "아주긴협력사이름입니다": 7, "c": 1, "d": 1, "e": 1, "f": 1, "g": 0.5}, "개", 700) == e["pareto"]


def test_golden_covers():
    """골든이 경우를 고루 담는지: 빈 파레토 · 완성품 카드 · 외 N개 항목 · 로고 · 검토 기록 있음 / 없음 · 조치 20건 넘음 · 지연 표."""
    allc = [c for s in GOLD["sets"] for mo in s["out"]["months"] for c in mo["charts"]]
    assert any(c["empty"] for c in allc) and any("완성품" in c["h"] for c in allc)
    assert any(c["svg900"] and "외 " in c["svg900"] for c in allc)
    reps = [mo["report"]["html"] for s in GOLD["sets"] for mo in s["out"]["months"]]
    assert any("<img src=\"data:image/png" in h for h in reps) and any("작성: " in h for h in reps)
    assert any("(출력일 현재)" in h for h in reps) and any("외 " in h and "colspan=\"4\"" in h for h in reps)
    assert any("지연 건 없음" in s["out"]["week"]["html"] for s in GOLD["sets"])
    assert any("지연 건 없음" not in s["out"]["week"]["html"] for s in GOLD["sets"])
    hand = SETS["손"]["out"]
    assert "RCA-H3" in hand["week"]["html"] and "2026-12-22" in hand["week"]["html"]      # 다음 7일의 마지막 날
    assert "<td>C</td>" in hand["months"][0]["report"]["html"]                           # PPM = 등급 C 기준
    assert GOLD["source"] == "qis-desktop 6fe15b7"


def test_js_helpers():
    assert [k for k, _ in DR.js_entries({"b": 1, "10": 2, "a": 3, "2": 4, "02": 5})] == ["2", "10", "b", "a", "02"]
    assert DR.loc("2026-12-14T23:45:00.000Z") == "2026-12-14 23:45" and DR.loc("2026-12-14T23:45:00.000Z", 10) == "2026-12-14"
    assert DR.loc("엉터리T값", 4) == "엉터리 " and DR.loc("") == ""
    assert DR.summary_append("  있던 글 \n", "• 요약") == "있던 글\n\n• 요약" and DR.summary_append("", "• 요약") == "• 요약"
