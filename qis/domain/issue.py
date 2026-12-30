"""이슈 — 상태 · 후속 건 · 목록 (v6.1 issue/11-issue.js issLinks · issStatus · issOpenFollow · issWait · issStale · issHot ·
issCloseWait · renderIssue · issDashItems).

이슈 = 원인 · 처리 방향이 정해지기 전의 이상 건. 상태는 기록과 후속 건(불량 · NCR · RCA · 신속대응)에서 저절로 정해진다:
접수 → 조사 중 (인터뷰 · 회의 · 조사 기록) → 분류 완료 (후속 건 있음) → 종결 대기 (후속 건이 다 끝남) → 종결.
칸은 [(글, 색), …] 줄의 목록으로 돌려준다 (ncr_list 와 같은 모양). 결과가 v6.1 과 같은지는 tests/test_issue_list_golden.py.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import rules as R
from .js import diff_days, js_str, locale_num, num, s, truthy
from .model import Db
from .progress import cz_open, def_label
from .qrqc import qq_done

ISS_URG = ["긴급", "높음", "보통"]
ISS_UCLS = {"긴급": "bad", "높음": "warn", "보통": "mut"}
ISS_KINDS = ["발견", "격리", "공유", "인터뷰", "회의", "조사 · 측정", "기타"]
ISS_SCLS = {"접수": "warn", "조사 중": "warn", "분류 완료": "inf", "종결 대기": "warn", "종결": "ok"}
ISS_SYS = ["분류", "종결", "다시 열기"]            # 프로그램이 남긴 기록 — 고치거나 취소할 수 없음
TBANDS = ["오전", "오후", "야간"]
STATUS_OPTS = [("open", "열린 이슈"), ("wait", "분류 대기"), ("", "전체"), ("closed", "종결")]
HEAD = ["이슈 번호", "제목", "발견", "긴급도", "상태", "기록", "후속 건", "담당", "경과"]
EMPTY = "조건에 맞는 이슈가 없습니다."


def _str(v) -> str:
    """String(v || '')."""
    return js_str(v) if truthy(v) else ""


def _esc(v) -> str:
    """esc(v) 의 글 (String(v ?? ''))."""
    return "" if v is None else js_str(v)


def iss_at(v, band=None) -> str:
    """일시 표시 — 날짜는 필수, 시간은 선택. 시각이 없으면 시간대(오전 · 오후 · 야간), 그것도 없으면 날짜만."""
    t = _str(v)
    d, hm = t[:10], t[11:16]
    return d + (" " + hm if hm else " " + js_str(band) if truthy(band) else "")


def _arr(v) -> list:
    return v if isinstance(v, list) else []


def logs_live(i: dict) -> list[dict]:
    return [l for l in _arr(i.get("logs")) if isinstance(l, dict) and not truthy(l.get("void"))]


def links(db: Db, i: dict) -> dict:
    """후속 건: 불량(ds) · NCR(ns, 불량에서) · RCA(cs, 이슈 + 불량에서) · 신속대응(qs)."""
    ds = [d for d in (db.by_id("defects", x) for x in _arr(i.get("defectIds"))) if d]
    nids: list = []
    for d in ds:
        if truthy(d.get("ncrId")) and d["ncrId"] not in nids:
            nids.append(d["ncrId"])
    ns = [n for n in (db.by_id("ncrs", x) for x in nids) if n]
    cids: list = []
    for x in [*_arr(i.get("caseIds")), *(d.get("caseId") for d in ds if truthy(d.get("caseId")))]:
        if x not in cids:
            cids.append(x)
    cs = [c for c in (db.by_id("cases", x) for x in cids) if c]
    qs = [r for r in db.c["qrqcs"] if r.get("issueId") == i.get("id")]
    return {"ds": ds, "ns": ns, "cs": cs, "qs": qs, "n": len(ds) + len(cs) + len(qs)}


def open_follow(db: Db, i: dict, L: dict | None = None) -> list[str]:
    """아직 안 끝난 후속 건 — 불량 완료 · NCR 종결 · RCA 종결/취소 · 신속대응 완료가 아닌 것."""
    L = L or links(db, i)
    return ([f"불량 {def_label(d)} — {R.def_stage(db, d)['label']}" for d in L["ds"] if not R.is_done(db, d)]
            + [f"{js_str(n.get('no'))} — {R.ncr_status(n)}" for n in L["ns"] if R.ncr_status(n) != "종결"]
            + [f"{js_str(c.get('CaseNo'))} — {js_str(c.get('Stage'))}" for c in L["cs"] if cz_open(c)]
            + [f"{js_str(r.get('no'))} — 신속대응 진행 중" for r in L["qs"] if not qq_done(r)])


def status(db: Db, i: dict) -> str:
    if truthy(i.get("closedAt")):
        return "종결"
    if links(db, i)["n"]:
        return "분류 완료" if open_follow(db, i) else "종결 대기"
    # 사용자가 목록에 더한 구분도 '기타' 처럼 조사 중으로 봄 (목록에서 지운 뒤에도 같게 — 이름이 아니라 '처음부터 있는 것이 아님' 으로)
    early = ("발견", "격리", "공유", *ISS_SYS)
    return "조사 중" if any(truthy(l.get("kind")) and l["kind"] not in early for l in logs_live(i)) else "접수"


def close_wait(db: Db, i: dict) -> bool:
    return not truthy(i.get("closedAt")) and status(db, i) == "종결 대기"


def wait(db: Db, i: dict) -> bool:
    """분류 대기 — 처리 방향 미정 (후속 건 없음)."""
    return not truthy(i.get("closedAt")) and not links(db, i)["n"]


def _since(db: Db, i: dict) -> str:
    return (_str(i.get("at")) or _str(i.get("createdAt")))[:10] or db.today


def stale(db: Db, i: dict) -> bool:
    return wait(db, i) and diff_days(_since(db, i), db.today) > 2


def hot(i: dict) -> bool:
    return not truthy(i.get("closedAt")) and (i.get("urg") == "긴급" or truthy(i.get("special")))


def wait_n(db: Db) -> int:
    """메뉴 옆 숫자 (분류 대기)."""
    return sum(1 for i in db.c["issues"] if wait(db, i))


# ---- 목록 ----
@dataclass
class IssueFilter:
    status: str = "open"
    src: str = ""
    hot: bool = False
    q: str = ""


def _join(vals) -> str:
    """Array.join(' ') — null · undefined 는 빈 글."""
    return " ".join("" if v is None else js_str(v) for v in vals)


def filter_issues(db: Db, f: IssueFilter) -> list[dict]:
    L = list(db.c["issues"])
    if f.status == "open":
        L = [i for i in L if not truthy(i.get("closedAt"))]
    elif f.status == "wait":
        L = [i for i in L if wait(db, i)]
    elif f.status == "closed":
        L = [i for i in L if truthy(i.get("closedAt"))]
    if f.src:
        L = [i for i in L if i.get("source") == f.src]
    if f.hot:
        L = [i for i in L if hot(i)]
    if f.q:
        q = f.q.lower()
        L = [i for i in L if q in _join([i.get("no"), i.get("title"), i.get("desc"), i.get("partNo"), i.get("loc"),
                                         *(l.get("text") if isinstance(l, dict) else None for l in _arr(i.get("logs")))]).lower()]
    L.sort(key=lambda i: s(i.get("at") or ""), reverse=True)            # 발견 최근 순 …
    L.sort(key=lambda i: truthy(i.get("closedAt")))                     # … 열린 이슈 먼저 (안정 정렬)
    return L


def kpis(db: Db) -> list[dict]:
    """윗줄 네 칸: 글 · 숫자 · 설명 · 색 · 누르면 바뀌는 거르기."""
    al = db.c["issues"]
    m = db.today[:7]
    op = [i for i in al if not truthy(i.get("closedAt"))]
    wt = [i for i in al if wait(db, i)]
    ht = [i for i in al if hot(i)]
    st = [i for i in wt if stale(db, i)]
    op_w = [i for i in op if wait(db, i)]
    return [
        {"l": "열린 이슈", "v": len(op), "s": f"접수 · 조사 중 {len(op_w)} · 분류 완료 {len(op) - len(op_w)}", "cls": "warn" if op else "ok",
         "go": {"status": "open"}},
        {"l": "분류 대기 (처리 방향 미정)", "v": len(wt), "s": f"2일 넘은 건 {len(st)} — 오늘 챙길 일에 표시",
         "cls": "bad" if st else "warn" if wt else "ok", "go": {"status": "wait"}},
        {"l": "긴급 · 특별특성", "v": len(ht), "s": f"격리 기록 없음 {sum(1 for i in ht if not truthy(i.get('contain')))}",
         "cls": "bad" if ht else "ok", "go": {"status": "open", "hot": "toggle"}},
        {"l": f"{m} 종결", "v": sum(1 for i in al if _str(i.get("closedAt")).startswith(m)), "s": "후속 건 이관 · 이상 없음 포함", "cls": "ok",
         "go": {"status": "closed"}},
    ]


def follow_text(L: dict) -> str:
    out = [f"{k} {len(L[x])}" for k, x in (("불량", "ds"), ("NCR", "ns"), ("RCA", "cs"), ("신속대응", "qs")) if L[x]]
    return " · ".join(out)


def status_label(db: Db, i: dict, st: str | None = None) -> str:
    st = st or status(db, i)
    return "접수 · 분류 대기" if st == "접수" else "종결 · 이상 없음" if st == "종결" and not links(db, i)["n"] else st


def cells(db: Db, i: dict) -> dict:
    """한 줄: cells = 칸 9개 (줄마다 [(글, 색)]), late = 2일 넘게 분류 대기 (빨간 줄)."""
    st, L = status(db, i), links(db, i)
    qty = i.get("qty")
    sub = " · ".join(x for x in [_str(i.get("partNo")), (locale_num(num(qty)) + "EA") if truthy(qty) else ""] if x) or "품목 미정"
    urg = [(_esc(i.get("urg") or "보통"), ISS_UCLS.get(i.get("urg"), "mut") if isinstance(i.get("urg"), str) else "mut")]
    if truthy(i.get("special")):
        urg.append(("CC/SC", "svA"))
    age = "종결" if truthy(i.get("closedAt")) else f"{diff_days(_str(i.get('at'))[:10] or db.today, db.today)}일"
    fol = follow_text(L)
    return {
        "cells": [
            [[(_esc(i.get("no")), "")]],
            [[(_esc(i.get("title")), "")], [(sub, "dim")]],
            [[(iss_at(i.get("at"), i.get("band"))[5:], "")], [(" · ".join(x for x in (_str(i.get("source")), _str(i.get("loc"))) if x), "dim")]],
            [urg],
            [[(status_label(db, i, st), ISS_SCLS[st])]],
            [[(str(len(logs_live(i))), "")]],
            [[(fol, "")] if fol else [("—", "dim")]],
            [[(_esc(i.get("owner")), "")]],
            [[(age, "")]],
        ],
        "late": stale(db, i),
    }


def cell_text(lines) -> str:
    """칸의 글 (v6 화면 글과 비교하는 모양: 줄마다 조각을 빈칸으로 잇고 빈 줄은 뺌)."""
    out = []
    for ln in lines:
        t = " ".join(" ".join(x.split()) for x, _ in ln if x.strip())
        if t:
            out.append(t)
    return "\n".join(out)


def cell_badges(lines) -> list[list[str]]:
    return [[c, " ".join(t.split())] for ln in lines for t, c in ln if c and c != "dim"]


# ---- 대시보드 '오늘 챙길 일' ----
def dash_items(db: Db) -> list[dict]:
    """격리 확인 · 이슈 분류 대기 · 이슈 종결 대기 — [{tag, cls, id, link, text}]."""
    al = db.c["issues"]
    out = []
    for i in al:
        if hot(i) and not truthy(i.get("contain")):
            out.append({"tag": "격리 확인", "cls": "bad", "id": i.get("id"), "link": f"{_esc(i.get('no'))} {_esc(i.get('title'))}",
                        "text": f"{_esc(i.get('urg'))}{' · 특별특성' if truthy(i.get('special')) else ''} 이슈에 즉시 조치(격리) 기록 없음"})
    for i in al:
        if stale(db, i):
            out.append({"tag": "이슈 분류 대기", "cls": "warn", "id": i.get("id"), "link": f"{_esc(i.get('no'))} {_esc(i.get('title'))}",
                        "text": f"발견 {iss_at(i.get('at'))[5:10]} · {diff_days((_str(i.get('at')) or _str(i.get('createdAt')) or db.today)[:10], db.today)}일째 처리 방향 미정"})
    for i in al:
        if close_wait(db, i):
            out.append({"tag": "이슈 종결 대기", "cls": "warn", "id": i.get("id"), "link": f"{_esc(i.get('no'))} {_esc(i.get('title'))}",
                        "text": "후속 건(불량 · NCR · RCA)이 모두 끝남"})
    return out
