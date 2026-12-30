"""신속대응 (QRQC) 규칙 · 목록 — v6.1 issue/12-qrqc.js 의 판정 (QQ_CRIT · qqS · qqFin · qqPlan · qqOver · qqShown · qqDone · qqOverall ·
qqContWait · qqNext), 읽을 때의 정리 (qqNorm), 목록 (qqList · renderQrqc 의 칸 · 윗줄), 회의록 (qqMinutes), '오늘 챙길 일' (qqDashItems).

이슈 목록은 후속 건(신속대응)이 끝났는지를 여기로 본다. 등록 · 상세 창의 저장은 qrqc_form.py.
결과가 v6.1 과 같은지는 tests/test_qrqc_golden.py.
"""
from __future__ import annotations

from dataclasses import dataclass

from .js import add_days, js_str, js_trim, truthy
from .model import Db, log_norm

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
QQ_CK = {c["k"]: c for c in QQ_CRIT}
QQ_SYS = ["등록", "상태 변경", "종결", "다시 열기", "연결", "항목 기록"]      # 프로그램이 남긴 기록 — 수정 · 취소 불가
STATUS_OPTS = [("open", "진행 중"), ("cont", "봉쇄 미완료"), ("", "전체"), ("closed", "종결")]
OV_OPTS = [("", "진행현황 전체"), ("R", "R — 계획일 초과"), ("Y", "Y — 진행 중"), ("G", "G — 완료")]
HEAD = ["진행", "번호", "발견일", "품목", "발견장소", "문제내용", *[f"{c['g']}\n{c['l']}" for c in QQ_CRIT], "담당", "조치사항", "예상 완료"]


def qq_sn(st: str) -> str:
    return "N/A" if st == "NA" else st


def _t(v) -> str:
    """`${v || ''}`."""
    return js_str(v) if truthy(v) else ""


def _e(v) -> str:
    """esc(v) — undefined · null 은 ''."""
    return "" if v is None else js_str(v)


def qq_c(r: dict, k: str) -> dict:
    c = r.get("crit")
    x = c.get(k) if isinstance(c, dict) else None
    return x if isinstance(x, dict) else {}


def qq_s(r: dict, k: str) -> str:
    v = qq_c(r, k).get("s")
    return v if isinstance(v, str) and v in QQ_ST else "R"


def qq_fin(r: dict, k: str) -> bool:
    return qq_s(r, k) in ("G", "NA")


def qq_base(r: dict, c: dict) -> str:
    """정해진 기한 — 발견일 + 날수 (v6 qqPlan)."""
    return add_days(r.get("date"), c["d"]) if truthy(r.get("date")) else ""


def qq_plan(r: dict, c: dict) -> str:
    """항목의 기한 — 따로 정한 기한 (crit[k].due, v6 에 없음) 이 있으면 그것, 없으면 정해진 기한."""
    return _t(qq_c(r, c["k"]).get("due")) or qq_base(r, c)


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


def qq_shown(db: Db, r: dict, c: dict) -> str:
    """화면에 보이는 상태 — 계획일을 넘긴 미완료는 R."""
    return "R" if qq_over(db, r, c) else qq_s(r, c["k"])


def qq_cont_wait(r: dict) -> bool:
    return not qq_done(r) and not qq_fin(r, "cont")


def qq_next(r: dict) -> str:
    """다음 계획일 (끝나지 않은 항목 중 가장 이른) — 없으면 예상 완료일."""
    ps = sorted(p for p in (qq_plan(r, c) for c in QQ_CRIT if not qq_fin(r, c["k"])) if p)
    return ps[0] if ps else _t(r.get("fc"))


def qq_red_n(db: Db) -> int:
    """메뉴 옆 숫자."""
    return sum(1 for r in db.c["qrqcs"] if qq_overall(db, r) == "R")


def _logs(r: dict) -> list[dict]:
    L = r.get("logs")
    return [l for l in L if isinstance(l, dict)] if isinstance(L, list) else []


def qq_log_n(r: dict) -> int:
    return sum(1 for l in _logs(r) if not truthy(l.get("void")) and not truthy(l.get("sys")))


def qq_title(r: dict) -> str:
    return " — ".join(x for x in (_t(r.get("part")), qq_one_line(r.get("issue"))) if x)


def qq_file_ids(r: dict) -> list:
    out = []
    for c in QQ_CRIT:
        p = qq_c(r, c["k"]).get("photos")
        out += p if isinstance(p, list) else []
    for l in _logs(r):
        out += l.get("photos") if isinstance(l.get("photos"), list) else []
        for h in l.get("hist") if isinstance(l.get("hist"), list) else []:
            if isinstance(h, dict) and isinstance(h.get("photos"), list):
                out += h["photos"]
    return out


def qq_norm(r) -> None:
    """읽을 때의 정리 (v6 qqNorm): Exit Criteria 9개 항목을 모두 채우고, 기록을 공통 구조로. r 을 바꿈."""
    if not isinstance(r, dict):
        return
    if not isinstance(r.get("crit"), dict):
        r["crit"] = {}
    for c in QQ_CRIT:
        x = r["crit"].get(c["k"])
        # JS: `!x || typeof x !== 'object'` — 빈 {} · [] 도 참인 객체라 그대로 둠. 배열에 붙인 photos 는 JSON 에 남지 않으므로 배열은 손대지 않음
        if not isinstance(x, (dict, list)):
            r["crit"][c["k"]] = {"s": "R", "done": "", "checker": "", "note": "", "photos": []}
        elif isinstance(x, dict) and not isinstance(x.get("photos"), list):
            x["photos"] = []
    r["logs"] = [log_norm(l) for l in r["logs"]] if isinstance(r.get("logs"), list) else []


# ---- 목록 ----
@dataclass
class QqFilter:
    status: str = "open"       # open · cont · '' · closed
    ov: str = ""               # '' · R · Y · G
    q: str = ""


def _join(vals) -> str:
    """[...].join(' ') — undefined · null 은 빈 칸."""
    return " ".join("" if v is None else js_str(v) for v in vals)


def filter_qrqcs(db: Db, f: QqFilter) -> list[dict]:
    """v6 qqList — 거르기 · 순서 (진행현황 R → Y → G, 발견일 최근 순, 번호 큰 순)."""
    L = list(db.c["qrqcs"])
    if f.status == "open":
        L = [r for r in L if not qq_done(r)]
    elif f.status == "closed":
        L = [r for r in L if qq_done(r)]
    elif f.status == "cont":
        L = [r for r in L if qq_cont_wait(r)]
    if f.ov:
        L = [r for r in L if qq_overall(db, r) == f.ov]
    if f.q:
        q = f.q.lower()
        L = [r for r in L if q in _join([r.get(k) for k in ("no", "part", "partNo", "model", "line", "issue", "owner", "dept", "action")]
                                        + [l.get("text") for l in _logs(r)]).lower()]
    rank = {"R": 0, "Y": 1, "G": 2}
    L.sort(key=lambda r: _t(r.get("no")), reverse=True)
    L.sort(key=lambda r: _t(r.get("date")), reverse=True)
    L.sort(key=lambda r: rank[qq_overall(db, r)])
    return L


def kpis(db: Db) -> list[dict]:
    """윗줄 네 칸: 글 · 숫자 · 설명 · 색 · 누르면 바뀌는 거르기."""
    al = db.c["qrqcs"]
    op = [r for r in al if not qq_done(r)]
    red = [r for r in op if qq_overall(db, r) == "R"]
    cont = [r for r in op if qq_cont_wait(r)]
    m = db.today[:7]
    wk = add_days(db.today, -7)
    return [
        {"l": "진행 중", "v": len(op), "s": f"최근 7일 신규 {sum(1 for r in al if _t(r.get('date')) >= wk)}건", "cls": "warn" if op else "ok",
         "go": {"status": "open", "ov": ""}},
        {"l": "진행현황 R", "v": len(red), "s": "계획일을 넘긴 항목이 있는 건", "cls": "bad" if red else "ok", "go": {"status": "open", "ov": "R"}},
        {"l": "24HR 봉쇄 미완료", "v": len(cont), "s": "봉쇄조치가 G 가 아닌 건", "cls": "bad" if cont else "ok", "go": {"status": "cont", "ov": ""}},
        {"l": f"{m} 종결", "v": sum(1 for r in al if qq_done(r) and _t(r.get("ac")).startswith(m)), "s": "실제 완료일자 기준", "cls": "ok",
         "go": {"status": "closed", "ov": ""}},
    ]


def cell(db: Db, r: dict, c: dict) -> dict:
    """Exit Criteria 칸 하나: 상태 · 아래 날짜 (완료면 완료일, 아니면 계획일 — 월-일) · 늦음 · 풍선 도움말."""
    st, p, x, ov = qq_shown(db, r, c), qq_plan(r, c), qq_c(r, c["k"]), qq_over(db, r, c)
    done = _t(x.get("done"))
    return {"s": st, "date": (done if st == "G" and done else p)[5:], "late": ov,
            "tip": f"{c['g']} {c['l']} — {QQ_SL[st]}{' · 계획일 초과' if ov else ''}{' · 완료 ' + done if done else ''}"}


def row(db: Db, r: dict) -> dict:
    """목록 한 줄 (v6 renderQrqc 의 tr)."""
    ov = qq_overall(db, r)
    n = qq_log_n(r)
    return {"ov": ov, "ov_tip": "계획일을 넘긴 항목이 있음" if ov == "R" else "종결" if ov == "G" else "진행 중",
            "no": _e(r.get("no")), "recur": r.get("recur") == "재발", "date": _t(r.get("date")),
            "part": _t(r.get("part")), "sub": " · ".join(x for x in (_t(r.get("partNo")), _t(r.get("model"))) if x),
            "line": _t(r.get("line")), "issue": _t(r.get("issue")), "cells": [cell(db, r, c) for c in QQ_CRIT],
            "owner": _t(r.get("owner")), "dept": _t(r.get("dept")), "action": _t(r.get("action")), "logs": n,
            "fc": (_e(r.get("ac")) + " 완료") if truthy(r.get("ac")) else _t(r.get("fc")), "late": ov == "R", "rca": _rca_text(db, r)}


def _rca_text(db: Db, r: dict) -> str:
    """RCA 로 넘긴 건: 'RCA 번호 · 지금 단계' (아니면 '')."""
    from .qrqc_rca import case_of, case_text
    c = case_of(db, r)
    return f"{_e(c.get('CaseNo'))} · {case_text(c)}" if c else ""


def empty_text(db: Db, ro: bool) -> str:
    return "조건에 맞는 신속대응 건이 없습니다." + ("" if ro or db.c["qrqcs"] else " 위의 ‘+ 신속대응 등록’ 으로 첫 건을 등록하세요.")


# ---- 회의록 · 오늘 챙길 일 ----
def minutes(db: Db) -> str:
    """회의록 — 진행 현황 · 신규 · R 항목(지연 항목) · 오늘 남긴 기록 (v6 qqMinutes 가 복사하는 글)."""
    T = db.today
    al = db.c["qrqcs"]
    op = [r for r in al if not qq_done(r)]

    def who(r):
        return ", ".join(x for x in (_t(r.get("line")), ("담당 " + js_str(r["owner"])) if truthy(r.get("owner")) else "") if x)
    neu = sorted((r for r in op if _t(r.get("date")) >= add_days(T, -2)), key=lambda r: _t(r.get("date")))
    red = sorted((r for r in op if qq_overall(db, r) == "R"), key=qq_next)

    def late(r):
        return ", ".join(f"{c['l']}({qq_plan(r, c)[5:]})" for c in QQ_CRIT if qq_over(db, r, c))
    logs = [(r, l) for r in al for l in _logs(r) if not truthy(l.get("void")) and not truthy(l.get("sys")) and l.get("date") == T]

    def lst(a, fn):
        return [f"{i + 1}. {fn(x)}" for i, x in enumerate(a)] if a else ["(없음)"]

    def lg(x):
        r, l = x
        return (f"{_e(r.get('no'))} {_e(r.get('part'))} — [{_e(l.get('kind'))}] {qq_one_line(l.get('text'))}"
                f"{' → ' + qq_one_line(l.get('result')) if truthy(l.get('result')) else ''}{' (' + js_str(l['party']) + ')' if truthy(l.get('party')) else ''}")
    return "\n".join([
        f"[공정품질 신속대응회의] {T}",
        f"- 진행 중 {len(op)}건 · 진행현황 R {len(red)}건 · 24HR 봉쇄 미완료 {sum(1 for r in op if qq_cont_wait(r))}건",
        "",
        "■ 신규 (최근 2일)",
        *lst(neu, lambda r: f"{_e(r.get('no'))} {_e(r.get('part'))} — {qq_one_line(r.get('issue'))} ({who(r)})"),
        "",
        "■ R 항목 · 계획일 초과",
        *lst(red, lambda r: f"{_e(r.get('no'))} {_e(r.get('part'))} — 지연: {late(r)} · {who(r)}"),
        "",
        "■ 오늘 조치 · 진행 기록",
        *lst(logs, lg),
    ])


def dash_items(db: Db) -> list[dict]:
    """대시보드 '오늘 챙길 일' — 봉쇄조치가 계획일을 넘긴 건 · 그 밖의 항목이 계획일을 넘긴 건 (화면에 붙이는 것은 5단계)."""
    out = []
    for r in db.c["qrqcs"]:
        if qq_done(r):
            continue
        ov = [c for c in QQ_CRIT if qq_over(db, r, c)]
        if not ov:
            continue
        cont = any(c["k"] == "cont" for c in ov)
        out.append({"tag": "봉쇄 지연" if cont else "신속대응 지연", "id": r.get("id"), "k": ov[0]["k"],
                    "link": f"{_e(r.get('no'))} {_t(r.get('part'))}",
                    "text": " — " + ", ".join(f"{c['l']} {qq_plan(r, c)[5:]}" for c in ov) + " 계획일 초과"
                    + (" · 담당 " + js_str(r["owner"]) if truthy(r.get("owner")) else "")})
    return out
