"""신속대응 (QRQC) 규칙 — v6.1 issue/12-qrqc.js 의 판정 부분 (QQ_CRIT · qqS · qqFin · qqPlan · qqOver · qqDone · qqOverall).

이슈 목록은 후속 건(신속대응)이 끝났는지를 여기로 본다. 신속대응 화면은 4단계 뒤의 PR 에서.
"""
from __future__ import annotations

from .js import add_days, js_str, js_trim, truthy
from .model import Db

# Exit Criteria 9개 항목: 열쇠 · 계획일(발견일 + d) · 묶음 · 이름
QQ_CRIT = [
    {"k": "cont", "d": 1, "g": "24HR", "l": "봉쇄조치"},
    {"k": "rca", "d": 2, "g": "2D", "l": "원인분석"},
    {"k": "act", "d": 7, "g": "7D", "l": "개선조치 실행"},
    {"k": "ep", "d": 7, "g": "7D", "l": "실수방지 검출"},
    {"k": "lpa", "d": 7, "g": "7D", "l": "계층적 공정감사"},
    {"k": "ver", "d": 9, "g": "9D", "l": "개선조치 검증"},
    {"k": "pfmea", "d": 10, "g": "10D", "l": "PFMEA / CP"},
    {"k": "sw", "d": 10, "g": "10D", "l": "표준작업 · 훈련"},
    {"k": "ll", "d": 14, "g": "14D", "l": "교훈 반영"},
]
QQ_ST = ["R", "Y", "G", "NA"]
QQ_SL = {"R": "미착수", "Y": "실행 중", "G": "완료", "NA": "해당 없음"}
QQ_SCLS = {"R": "bad", "Y": "warn", "G": "ok", "NA": "mut"}


def qq_c(r: dict, k: str) -> dict:
    c = r.get("crit")
    x = c.get(k) if isinstance(c, dict) else None
    return x if isinstance(x, dict) else {}


def qq_s(r: dict, k: str) -> str:
    v = qq_c(r, k).get("s")
    return v if isinstance(v, str) and v in QQ_ST else "R"


def qq_fin(r: dict, k: str) -> bool:
    return qq_s(r, k) in ("G", "NA")


def qq_plan(r: dict, c: dict) -> str:
    return add_days(r.get("date"), c["d"]) if truthy(r.get("date")) else ""


def qq_over(db: Db, r: dict, c: dict) -> bool:
    p = qq_plan(r, c)
    return not qq_fin(r, c["k"]) and bool(p) and p < db.today


def qq_done(r: dict) -> bool:
    return truthy(r.get("ac")) or all(qq_fin(r, c["k"]) for c in QQ_CRIT)


def qq_overall(db: Db, r: dict) -> str:
    return "G" if qq_done(r) else "R" if any(qq_over(db, r, c) for c in QQ_CRIT) else "Y"


def qq_one_line(t) -> str:
    """여러 줄 글을 한 줄로 (' / ')."""
    return " / ".join(x for x in (js_trim(y) for y in (js_str(t) if truthy(t) else "").split("\n")) if x)
