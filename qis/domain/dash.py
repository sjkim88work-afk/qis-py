"""오늘 챙길 일 (진행 현황) · 이번 달 발생 (KPI) · 메뉴 옆 숫자 — v6.1 대시보드 (qis-desktop 6fe15b7) 14a-home.js (dashAreaCards) · 14-dashboard.js (renderDash 의 윗줄 · 오늘 챙길 일 · dashGo) ·
13-progress.js (todoCard · todoCell) · 06-render.js (메뉴 옆 숫자) 와 그 안에서 부르는 항목들 (11-issue · 12-qrqc · 12a-insp ·
27e-rca-dash-report · 03-judgement routeOf) 에서 옮김.

할 일 표의 한 줄 = Row: 구분 배지 · 대상 · 내용 (글) · 내용 안의 링크 · 단추. 누르면 하는 일은 Act = (함수 이름, 인자…) 로 —
v6 의 onclick 과 같은 이름 · 인자 (tests/test_dash_golden.py 가 그대로 비교한다). 화면은 이 이름을 보고 창을 연다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from . import issue as I
from . import progress as P
from . import qrqc as Q
from . import rules as R
from .cost import outstanding
from .defect_list import claim_status, cost_total, inv_late_n, need_claim, need_cost, won
from .js import diff_days, has, js_round, js_str, locale_num, num, or_, s, truthy
from .logs import last_log
from .model import Db
from .ncr_list import nudge_logs
from .ppm import last_months, ppm_scar_recs, ppm_txt

Act = tuple       # (함수 이름, 인자 …) — v6 onclick 과 같음
INSP_ORD = {"late": 0, "ng": 1, "none": 2, "soon": 3, "ok": 4}
TODO_SHORT = 6    # 줄여 보기에서 앞에 보이는 오늘 챙길 일 · 기한 줄 수


def _e(v) -> str:
    """esc(v) — 없는 값은 빈 글."""
    return "" if v is None else js_str(v)


def _dd(a, b):
    """diffDays — 날짜가 아니면 None (v6 NaN)."""
    try:
        return diff_days(a, b)
    except (ValueError, TypeError):
        return None


def _ws(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip()


@dataclass
class Row:
    kind: dict | None            # {cls, t, title}
    who: dict | None             # {t, go: Act | None, tag: 'a' | 'b'}
    text: str                    # 내용 (글자만, 공백 정리)
    links: list = field(default_factory=list)   # 내용 안의 링크 [{t, go}]
    btns: list = field(default_factory=list)    # [{t, go}]
    ids: set = field(default_factory=set)       # v6 raw 의 '…' 인자 (같은 건 찾기)


def _bg(cls: str, t: str, title: str = "") -> dict:
    return {"cls": cls, "t": t, "title": title}


def _ids(*acts) -> set:
    """onclick 안의 '…' 로 감싼 인자 (정기검사는 JSON "…" 라 들지 않음)."""
    out = set()
    for a in acts:
        if a and a[0] not in ("inspHistory", "editInsp"):
            out.update(x for x in a[1:] if isinstance(x, str))
    return out


def _row(kind, who_t=None, who_go=None, parts=(), btns=(), tag="a") -> Row:
    """parts: 내용 — 글 또는 ('link', 글, act). v6 todoCell: 앞의 '—' · '·' 는 뗌."""
    lead = ""
    for p in parts:
        lead += p if isinstance(p, str) else "<"
    lead = lead.strip()
    strip = lead[:1] in ("—", "·")
    txt, links = "", []
    for p in parts:
        if isinstance(p, str):
            txt += p
        else:
            txt += p[1]
            links.append({"t": _ws(p[1]), "go": p[2]})
    txt = txt.strip()
    if strip:
        txt = re.sub(r"^(—|·)\s*", "", txt)
    who = {"t": _ws(who_t), "go": who_go, "tag": tag} if who_t is not None else None
    b = [{"t": t, "go": g} for t, g in btns]
    return Row(kind, who, _ws(txt), links, b, _ids(who_go, *[x["go"] for x in links], *[g for _, g in btns]))


def _more(n: int) -> Row:
    return Row(None, None, f"외 {n}건")


def _li(arr, fn) -> list[Row]:
    if not arr:
        return []
    out = [fn(x) for x in arr[:8]]
    if len(arr) > 8:
        out.append(_more(len(arr) - 8))
    return out


# ---- 항목 묶음 (v6 issDashItems · qqDashItems · inspDashItems · czDashItems) ----
def iss_items(db: Db) -> list[Row]:
    al = db.c["issues"]
    out = []
    lab = lambda i: f"{_e(i.get('no'))} {_e(i.get('title'))}"  # noqa: E731
    for i in al:
        if I.hot(i) and not truthy(i.get("contain")):
            out.append(_row(_bg("bad", "격리 확인"), lab(i), ("issOpen", i.get("id")),
                            [f" — {_e(i.get('urg'))}{' · 특별특성' if truthy(i.get('special')) else ''} 이슈에 즉시 조치(격리) 기록 없음"]))
    for i in al:
        if I.stale(db, i):
            d0 = (js_str(i.get("at")) if truthy(i.get("at")) else js_str(i.get("createdAt")) if truthy(i.get("createdAt")) else db.today)[:10]
            out.append(_row(_bg("warn", "이슈 분류 대기"), lab(i), ("issOpen", i.get("id")),
                            [f" — 발견 {I.iss_at(i.get('at'))[5:10]} · {diff_days(d0, db.today)}일째 처리 방향 미정"]))
    for i in al:
        if I.close_wait(db, i):
            out.append(_row(_bg("warn", "이슈 종결 대기"), lab(i), ("issOpen", i.get("id")), [" — 후속 건(불량 · NCR · RCA)이 모두 끝남"]))
    return out


def qq_items(db: Db) -> list[Row]:
    out = []
    for r in db.c["qrqcs"]:
        if Q.qq_done(r):
            continue
        ov = [c for c in Q.QQ_CRIT if Q.qq_over(db, r, c)]
        if not ov:
            continue
        cont = any(c["k"] == "cont" for c in ov)
        out.append(_row(_bg("bad", "봉쇄 지연" if cont else "신속대응 지연"), f"{_e(r.get('no'))} {or_(r.get('part'), '')}",
                        ("qqOpen", r.get("id"), ov[0]["k"]),
                        [" — " + ", ".join(f"{c['l']} {Q.qq_plan(r, c)[5:]}" for c in ov) + " 계획일 초과"
                         + (" · 담당 " + js_str(r["owner"]) if truthy(r.get("owner")) else "")]))
    return out


def insp_part_label(p: dict) -> str:
    return f"{js_str(p.get('partNo'))} {or_(p.get('name'), '')}".strip()


def insp_items(db: Db, ro: bool = False) -> list[Row]:
    T = [{"p": p, "st": P.insp_state(db, p), "due": P.insp_due(db, p)} for p in P.insp_targets(db)]
    T = [x for x in T if x["st"] != "ok"]
    T.sort(key=lambda x: (INSP_ORD[x["st"]], s(x["due"])))
    out = []
    for x in T[:8]:
        p, st, due = x["p"], x["st"], x["due"]
        last = P.insp_last(db, p)
        if st == "ng":
            when = f"{js_str(last.get('date'))} 불합격 — 재검사"
        else:
            when = f"예정 {due}" + (f" (D+{diff_days(due, db.today)})" if st == "late" else " · 검사 기록 없음" if st == "none" else "")
        tag = "정기검사 지연" if st == "late" else "재검사 필요" if st == "ng" else "정기검사 도래"
        out.append(_row(_bg(P.INSP_ST[st][0], tag), insp_part_label(p), ("inspHistory", p.get("partNo")),
                        [f" — {P.insp_model_label(db, p)} · {when} · 주기 {js_str(P.insp_cycle_of(db, p))}개월"],
                        [] if ro else [("검사 등록", ("editInsp", None, {"partNo": p.get("partNo")}))]))
    if len(T) > 8:
        out.append(Row(None, None, f"정기검사 외 {len(T) - 8}건 — 정기검사 화면", [{"t": "정기검사 화면", "go": ("go", "insp")}],
                       ids={"insp"}))
    return out


def cz_items(db: Db) -> list[Row]:
    t = db.today
    op = [c for c in db.c["cases"] if c.get("Status") in ("진행중", "보류")]
    out = []
    rc = sorted((c for c in op if has(c.get("RecheckDate")) and c["RecheckDate"] <= t), key=lambda c: c["RecheckDate"])
    for c in rc[:8]:
        me = c.get("Ball") == "나"
        out.append(_row(_bg("inf" if me else "warn", "RCA 재확인" if me else "RCA 독촉"), f"{_e(c.get('CaseNo'))} {_e(c.get('Title'))}",
                        ("czOpenCase", c.get("id")),
                        [f" — {_e(c.get('Stage'))} · {_e(or_(c.get('NextAction'), ''))} ({_e(c.get('RecheckDate'))})"]))
    acts = sorted((a for a in db.c["actions"] if a.get("ActionStatus") not in ("완료", "취소") and has(a.get("DueDate")) and a["DueDate"] < t
                   and P.cz_open(db.by_id("cases", a.get("CaseId")))), key=lambda a: a["DueDate"])
    for a in acts[:8]:
        c = db.by_id("cases", a.get("CaseId")) or {}
        out.append(_row(_bg("bad", "조치 지연"), or_(a.get("Title"), "(내용 없음)"), ("czOpenCase", a.get("CaseId"), "actions"),
                        [f" {_e(c.get('CaseNo'))} — 기한 {_e(a.get('DueDate'))}"]))
    return out


def cz_counts(db: Db) -> dict:
    t = db.today
    op = [c for c in db.c["cases"] if c.get("Status") in ("진행중", "보류")]
    return {"mine": sum(1 for c in op if c.get("Ball") == "나" and has(c.get("RecheckDate")) and c["RecheckDate"] <= t),
            "chase": sum(1 for c in op if c.get("Ball") != "나" and has(c.get("RecheckDate")) and c["RecheckDate"] <= t),
            "lateActs": sum(1 for a in db.c["actions"] if a.get("ActionStatus") not in ("완료", "취소") and has(a.get("DueDate"))
                            and a["DueDate"] < t and P.cz_open(db.by_id("cases", a.get("CaseId")))),
            "open": len(op)}


def cz_badge_n(db: Db) -> int:
    k = cz_counts(db)
    return k["mine"] + k["chase"] + k["lateActs"]


# ---- RCA 권고 (v6 routeOf 의 'RCA 요청' 단계만) ----
def rca_req(db: Db, d: dict) -> dict | None:
    """불량의 다음 단계 중 첫 'RCA 요청' 단계 {t, rec, done} — 없으면 None. (RCA 가 이미 있으면 'RCA 열기' 라 없음)"""
    g = R.sev_of(db, d)["grade"]
    st = R.stage_of(d.get("source"))
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    n = db.by_id("ncrs", d["ncrId"]) if truthy(d.get("ncrId")) else None
    if truthy(d.get("caseId")):
        c = db.by_id("cases", d["caseId"])
    else:
        c = db.by_id("cases", n["caseId"]) if n and truthy(n.get("caseId")) else None
    if c:
        return None
    big = g == "A" or st >= 4
    r = d.get("resp")
    if r == "협력사":
        ej = or_(d.get("escJudge"), "")
        if st >= 2 and truthy(ej) and ej != "샘플링 한계":
            return {"t": f"유출 원인 분석 (사내 RCA) — {ej}", "rec": g != "C", "done": False}
        return None
    if r == "사내":
        if R.ica_level(db, d) == R.ICA_NONE:
            return None
        return {"t": "큰 건은 RCA로 관리 (RCA 워크시트 · 조치 · 단계 게이트)", "rec": big, "done": False}
    if r in ("공동", "고객"):
        return None
    return {"t": "사내 RCA 요청 — 사내 공정 · 취급 원인 분석", "rec": g != "C", "done": bool(js_str(or_(iv.get("rca"), "")).strip())}


# ---- 오늘 챙길 일 (v6 renderDash 의 actions) ----
def today_items(db: Db, ro: bool = False, skip: set = frozenset()) -> list[Row]:
    """skip: 다른 화면 (협력사 F/U) 이 이미 보이는 NCR · 불량 id — 통보 · 회신 · 검증 · FAR · NCR 권고 줄에서 뺌. 비우면 v6.1 과 같음."""
    t = db.today
    sup = lambda sid: P.sup_name(db, sid)  # noqa: E731
    dl = P.def_label
    op = [n for n in db.ncrs if R.ncr_status(n) != "종결" and n.get("id") not in skip]
    fl = [(n, R.ncr_flags(db, n)) for n in op]
    own = lambda n: not P.cz_owns(db, n, "ncr")  # noqa: E731
    ownd = lambda d: not P.cz_owns(db, d, "defect")  # noqa: E731
    invs = [d for d in db.defects if R.inv_open(db, d) and d.get("id") not in skip]
    out = iss_items(db) + qq_items(db) + insp_items(db, ro) + cz_items(db)

    def notify(n):
        late = R.notify_late(db, n)
        return _row(_bg("bad" if late else "warn", "통보 지연" if late else "미통보"), _e(n.get("no")), ("editNcr", n.get("id"), None, "issue"),
                    [f" {sup(n.get('supplierId'))} — 발행 {_e(n.get('issueDate'))} · 협력사 통보 전 "],
                    [("오늘 통보 완료", ("ncrQuickNotify", n.get("id")))])
    out += _li(sorted((n for n in op if own(n) and R.ncr_status(n) == "미통보"), key=lambda n: s(or_(n.get("issueDate"), ""))), notify)
    out += _li([n for n in op if own(n) and R.ncr_status(n) == "검증 무효"],
               lambda n: _row(_bg("bad", "재발 · 재대책 필요"), _e(n.get("no")), ("editNcr", n.get("id"), None, "verify"),
                              [f" {sup(n.get('supplierId'))} — 검증 무효(재발): 재대책 요청 또는 특채·상위 보고 검토"]))
    out += _li([n for n, f in fl if f["d3Late"] and own(n)],
               lambda n: _row(_bg("bad", "D3 봉쇄 지연"), _e(n.get("no")), ("editNcr", n.get("id")),
                              [f" {sup(n.get('supplierId'))} — 봉쇄 회신 기한 {js_str(n.get('d3Due'))}"]))
    esc_n = num(db.settings.get("escCount")) or 2
    out += _li([n for n in db.ncrs if R.ncr_status(n) != "종결" and R.ncr_esc(db, n) and own(n)],      # F/U 에 없는 표시 — skip 과 상관없이
               lambda n: _row(_bg("bad", f"에스컬레이션 {R.ncr_rejects(db, n)}회", f"대책서 보완요청·반려 및 검증 무효 횟수 (기준 {js_str(esc_n)}회)"),
                              _e(n.get("no")), ("editNcr", n.get("id")), [f" {sup(n.get('supplierId'))} — 현장 감사·상위 보고 검토"]))

    def reply(n):
        nu = nudge_logs(n)
        return _row(_bg("bad", "회신지연"), _e(n.get("no")), ("editNcr", n.get("id")),
                    [f" {sup(n.get('supplierId'))} — 기한 {js_str(n.get('dueDate'))} (D+{diff_days(n['dueDate'], t)})"
                     + (f" · 독촉 {len(nu)}회, 최근 {_e(nu[-1].get('date'))}" if nu else "") + " "],
                    [("독촉", ("ncrNudge", n.get("id"))), ("회신 접수(오늘)", ("ncrQuickReply", n.get("id")))])
    out += _li([n for n, f in fl if f["replyLate"] and own(n)], reply)
    out += _li([n for n, f in fl if f["verifyLate"] and own(n)],
               lambda n: _row(_bg("bad", "유효성지연"), _e(n.get("no")), ("editNcr", n.get("id")),
                              [f" {sup(n.get('supplierId'))} — 기한 {js_str(n.get('verifyDue'))}"]))
    out += _li([n for n, f in fl if f["verifySoon"] and own(n)],
               lambda n: _row(_bg("warn", "유효성 임박"), _e(n.get("no")), ("editNcr", n.get("id")), [f" 기한 {js_str(n.get('verifyDue'))}"]))
    iv = lambda d: d.get("inv") or {}  # noqa: E731
    out += _li([d for d in invs if R.inv_info(db, d).get("late") and ownd(d)],
               lambda d: _row(_bg("bad", "FAR 회신 지연"), dl(d), ("editInv", d.get("id"), "", "reply"),
                              [f" {sup(d.get('supplierId'))} — 기한 {_e(iv(d).get('farDue'))}"]))
    out += _li([d for d in invs if R.inv_info(db, d)["k"] == "pre" and ownd(d)],
               lambda d: _row(_bg("warn", "FAR 미요청"), dl(d), ("editInv", d.get("id"), "", "req"), [f" {sup(d.get('supplierId'))} — 귀책 미정"]))
    out += _li([d for d in invs if R.inv_info(db, d)["k"] == "judge" and ownd(d)],
               lambda d: _row(_bg("inf", "귀책 판정 대기"), dl(d), ("editInv", d.get("id"), "", "judge"), [f" FAR 회신 {_e(iv(d).get('farRecv'))}"]))
    out += _li([d for d in db.defects if R.inv_open(db, d) and truthy(d.get("date")) and t > R.ntf_due(db, d) and ownd(d)],      # 〃
               lambda d: _row(_bg("warn", "원인 불명 검토"), dl(d), ("editInv", d.get("id"), "", "judge"),
                              [f" — 조사 기한 {R.ntf_due(db, d)} 경과 · 판정 또는 원인 불명 종결"]))
    ica = lambda d: d.get("ica") or {}  # noqa: E731
    icas = [d for d in db.defects if R.ica_need(db, d) and not truthy(ica(d).get("doneDate"))]
    out += _li([d for d in icas if truthy(ica(d).get("due")) and t > s(ica(d)["due"]) and ownd(d)],
               lambda d: _row(_bg("bad", "사내 대책 지연"), dl(d), ("editDefect", d.get("id")),
                              [f" {R.ica_level(db, d)} — 기한 {_e(ica(d).get('due'))}"]))

    def vk(d):
        v = R.ica_verify(db, d)
        return v["k"] if v else None
    out += _li([d for d in db.defects if not truthy(d.get("closed")) and not R.def_case(db, d) and d.get("resp") in ("사내", "공동")
                and vk(d) == "ng" and ownd(d)],
               lambda d: _row(_bg("bad", "사내 대책 재발"), dl(d), ("editIca", d.get("id")), [" — 검증 무효 · 재대책 필요"]))
    out += _li([d for d in db.defects if not truthy(d.get("ncrId")) and vk(d) == "late" and ownd(d)],
               lambda d: _row(_bg("bad", "사내 유효성 지연"), dl(d), ("editDefect", d.get("id")), [f" — 기한 {_e(ica(d).get('verifyDue'))}"]))
    out += _li([n for n, f in fl if f["farLate"] and own(n)],
               lambda n: _row(_bg("bad", "FAR 지연"), _e(n.get("no")), ("editNcr", n.get("id")),
                              [f" {sup(n.get('supplierId'))} — 분석 회신 기한 {js_str((n.get('far') or {}).get('due'))}"]))

    def rca_ok(d):
        if truthy(d.get("caseId")) or P.cz_owns(db, d, "defect") or not truthy(d.get("date")) or truthy(d.get("closed")):
            return False
        x = _dd(d["date"], t)
        if x is None or x > 90:
            return False
        r = rca_req(db, d)
        return bool(r and r["rec"] and not r["done"])

    def rca_row(d):
        r = rca_req(db, d)
        return _row(_bg("warn", "RCA 권고"), f"{js_str(d.get('date'))} {or_(d.get('partName'), d.get('partNo'))}", ("openLog", d.get("id")),
                    [f" {sup(d.get('supplierId'))} — {r['t'].split(' — ')[0]} · 심각도 {R.sev_of(db, d)['grade']} "],
                    [("RCA 요청", ("czFromDefect", d.get("id")))])
    out += _li([d for d in db.defects if rca_ok(d)], rca_row)
    lim = num(db.settings.get("ppmScar"))
    out += _li(ppm_scar_recs(db),
               lambda r: _row(_bg("warn", "PPM 초과 · SCAR 권고"), _e(r["s"].get("name")), None,
                              [" — " + " · ".join(f"{x['m'][5:]}월 {ppm_txt(x['ppm'])}" for x in r["rows"]) + f" PPM (기준 {locale_num(lim)}) "],
                              [("NCR(8D) 발행", ("ppmScarIssue", r["s"].get("id")))], tag="b"))

    def rec_ok(d):
        if d.get("id") in skip or truthy(d.get("ncrId")) or not truthy(d.get("date")):
            return False
        x = _dd(d["date"], t)
        return x is not None and x <= 90 and bool(R.ncr_reasons(db, d))
    out += _li([d for d in db.defects if rec_ok(d) and ownd(d)],
               lambda d: _row(_bg("warn", "NCR 권고"), dl(d), ("editDefect", d.get("id")),
                              [f" {sup(d.get('supplierId'))} — {', '.join(R.ncr_reasons(db, d))} "], [("NCR 발행", ("ncrFromDefect", d.get("id")))]))
    stl = [d for d in db.defects if d.get("resp") == "미정" and cost_total(d) > 0 and not truthy(d.get("closed"))]
    if stl:
        out.append(_row(_bg("warn", "정산 대기"), None, None,
                        [f" 귀책 미정 불량의 실패비용 {len(stl)}건 ({won(sum_js(cost_total(d) for d in stl))}원) — 귀책 판정 후 구상 · 분담"]))
    nc = [d for d in db.defects if need_cost(db, d)]
    if nc:
        out.append(_row(_bg("warn", "비용 미입력"), None, None, [f" 처리 완료된 불량 {len(nc)}건 — ", ("link", "COPQ에서 입력", ("go", "copq"))]))
    ncl = [d for d in db.defects if need_claim(d)]
    if ncl:
        out.append(_row(_bg("warn", "구상 미청구"), None, None,
                        [f" 협력사 귀책 비용 {len(ncl)}건 ({won(sum_js(cost_total(d) for d in ncl))}원) — ", ("link", "COPQ에서 확인", ("go", "copq"))]))

    def od_ok(d):
        c = d.get("claim") if truthy(d.get("claim")) else {}
        if not (outstanding(d) > 0 and truthy(c.get("reqDate"))):
            return False
        x = _dd(c["reqDate"], t)
        return x is not None and x > 30
    out += _li([d for d in db.defects if od_ok(d)],
               lambda d: _row(_bg("bad", "미회수 30일+"), f"{sup(d.get('supplierId'))} {dl(d)[11:]}", ("openCost", d.get("id")),
                              [f" 청구 {_e(d['claim'].get('reqDate'))} · 잔액 {won(outstanding(d))}원"]))

    def old_ok(d):
        if R.is_done(db, d) or truthy(d.get("ncrId")) or R.inv_open(db, d) or R.ica_need(db, d) or not truthy(d.get("date")):
            return False
        x = _dd(d["date"], t)
        return x is not None and x > 7

    def old_row(d):
        lg = last_log(d)
        if lg:
            tx = js_str(lg.get("text"))
            dd = _dd(lg.get("date"), t)
            lk = f"· 최근 기록 {_e(lg.get('date'))} ({'NaN' if dd is None else dd}일 전): {tx[:30]}{'…' if len(tx) > 30 else ''}"
        else:
            lk = "· 진행 기록 없음 — 기록 추가"
        return _row(_bg("mut", "7일+ 미완료"), dl(d), ("editDefect", d.get("id")), [f" {sup(d.get('supplierId'))} ", ("link", lk, ("openLog", d.get("id")))])
    out += _li([d for d in db.defects if old_ok(d) and ownd(d)], old_row)
    return out


def sum_js(xs):
    a = 0
    for x in xs:
        a = a + x
    return a


# ---- 할 일 표 (v6 todoCard) ----
def nx_badge(db: Db, dt) -> dict:
    if not truthy(dt):
        return _bg("mut", "일자 미정")
    x = diff_days(db.today, dt)
    return _bg("bad" if x < 0 else "warn" if x <= 2 else "mut", f"{dt} {'D+' + str(-x) if x < 0 else '오늘' if x == 0 else 'D-' + str(x)}")


def stale_badge(n: int, word: str = "일 전") -> dict:
    if n >= 999:
        return _bg("mut", "기록 없음")
    return _bg("bad" if n >= 30 else "warn" if n >= 14 else "mut", f"{n}{word}")


def case_title(c: dict) -> str:
    return js_str(c["title"]) if c.get("title") is not None else "undefined"


@dataclass
class Todo:
    rows: list[Row]
    n_act: int                    # 오늘 챙길 일 + 기한 줄 수 (정체 줄 앞)
    late_n: int
    soon_n: int
    stale_n: int
    kinds: dict                   # 미종결 건 수 {rca, ncr, defect, insp}

    def shown(self, all_: bool) -> list[Row]:
        if all_:
            return self.rows
        return self.rows[:TODO_SHORT] + self.rows[max(self.n_act, TODO_SHORT):]

    def head(self) -> list[dict]:
        h = []
        if self.late_n:
            h.append(_bg("bad", f"지연 {self.late_n}", "누르면 지연 건만 보기"))
        if self.soon_n:
            h.append(_bg("warn", f"3일 안에 기한 {self.soon_n}"))
        if self.stale_n:
            h.append(_bg("warn", f"14일+ 정체 {self.stale_n}"))
        return h

    def cnt(self) -> list[str]:
        out = [f"{len(self.rows)}건"] if self.rows else []
        k = self.kinds
        if sum(k.values()):
            out.append(f"미종결 — RCA {k['rca']} · NCR {k['ncr']} · 불량 {k['defect']}" + (f" · 정기검사 {k['insp']}" if k["insp"] else ""))
        return out

    def toggle(self, all_: bool) -> str:
        hid = len(self.rows) - len(self.shown(all_))
        if hid or all_:
            return "줄여 보기" if all_ else f"전체 {len(self.rows)}건 보기"
        return ""

    def more(self, all_: bool) -> str:
        if not self.rows:
            return "지연 · 임박 항목이 없습니다."
        hid = len(self.rows) - len(self.shown(all_))
        return f"외 {hid}건 — 모두 펼치기" if hid else ""


def todo(db: Db, ro: bool = False) -> Todo:
    C = P.prog_cases(db)
    t = db.today

    def near(c):
        if not c["next"]:
            return False
        x = _dd(t, c["next"].get("nextDate")) if truthy(c["next"].get("nextDate")) else None
        return x is not None and x <= 3
    due = sorted((c for c in C if near(c)), key=lambda c: s(c["next"]["nextDate"]))
    od = [c for c in due if s(c["next"]["nextDate"]) < t]
    st = sorted((c for c in C if c["stale"] >= 14), key=lambda c: -c["stale"])[:4]
    R_ = list(today_items(db, ro))

    def has_(i):
        return next((r for r in R_ if i in r.ids), None)

    def opn(c):
        return case_title(c), ("openCase", c["kind"], c["id"])
    for c in due[:6]:
        if not has_(c["id"]):
            wt, wg = opn(c)
            R_.append(Row(nx_badge(db, c["next"]["nextDate"]), {"t": _ws(wt), "go": wg, "tag": "a"},
                          _ws(f"{_e(c['next'].get('next'))} · {_e(c['sup'])}"), ids={c["id"]}))
    n_act = len(R_)
    for c in st:
        r = has_(c["id"])
        if r:
            r.text = _ws(r.text + " · 기록 " + ("없음" if c["stale"] >= 999 else f"{c['stale']}일 전"))
        else:
            wt, wg = opn(c)
            lm = c.get("lastM")
            tx = js_str(lm.get("text")) if lm else ""
            R_.append(Row(stale_badge(c["stale"], "일 정체"), {"t": _ws(wt), "go": wg, "tag": "a"},
                          _ws(f"{_e(c['sup'])} · " + ((tx[:30] + ("…" if len(tx) > 30 else "")) if lm else "직접 쓴 기록 없음")),
                          btns=[{"t": "기록", "go": wg}], ids={c["id"]}))
    kinds = {k: sum(1 for c in C if c["kind"] == k) for k in ("rca", "ncr", "defect", "insp")}
    return Todo(R_, n_act, sum(1 for c in C if c["late"]), len(due) - len(od), sum(1 for c in C if c["stale"] >= 14), kinds)


# ---- 메뉴 옆 숫자 · 메인 ----
def prog_late_n(db: Db) -> int:
    return sum(1 for c in P.prog_cases(db) if c["late"])


def insp_late_n(db: Db) -> int:
    return sum(1 for p in P.insp_targets(db) if P.insp_state(db, p) in ("late", "ng"))


def nav_counts(db: Db) -> dict:
    """메뉴 옆 빨간 숫자 (v6 renderInner)."""
    return {"case": cz_badge_n(db), "prog": prog_late_n(db), "defect": inv_late_n(db), "issue": I.wait_n(db), "qrqc": Q.qq_red_n(db),
            "insp": insp_late_n(db)}


# ---- 대시보드 윗줄 (v6 renderDash) ----
def fmt_short(v) -> str:
    if v >= 1e8:
        return str(Decimal(v / 1e8).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) + "억"
    if v >= 1e4:
        return locale_num(js_round(v / 1e4)) + "만"
    if v < 10 and v % 1:
        return str(Decimal(v).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    return locale_num(js_round(v))


def _sum_qty(ds) -> float:
    return sum_js(num(d.get("qty")) for d in ds)


def cost_in(d: dict, pre: str):
    return sum_js(num(c.get("amt")) for c in (d.get("costs") or []) if s(or_(c.get("date"), d.get("date"), "")).startswith(pre))


def recv_in(d: dict, pre: str):
    c = d.get("claim") if truthy(d.get("claim")) else {}
    rows = c.get("recvs") if isinstance(c.get("recvs"), list) else []
    if rows:
        return sum_js(num(x.get("amt")) for x in rows if s(or_(x.get("date"), "")).startswith(pre))
    dt = or_(c.get("recvDate"), c.get("agreeDate"), c.get("reqDate"), d.get("date"), "")
    return num(c.get("recvAmt")) if s(dt).startswith(pre) else 0


def _delta(a, b) -> str:
    if not truthy(b):
        return "전월 데이터 없음"
    return f"전월 {locale_num(b)} → {'▲' if a > b else '▼' if a < b else '－'} {locale_num(abs(a - b))}"


def top(db: Db, m: str, ro: bool = False) -> list[dict]:
    """윗줄 — 영역 카드 셋 (v6.1 dashAreaCards: 이슈 관리 · 부적합 관리 · 정기검사 관리) + '{m} 발생' (이번 달).
    [{h, kpis: [{l, s, v, cls, go}], btns: [{t, go}]}]. go = Act. 값이 0 이면 cls 'z' (약하게)."""
    pm = last_months(m, 2)[0]
    ds = [d for d in db.defects if s(or_(d.get("date"), "")).startswith(m)]
    gA = sum(1 for d in ds if R.sev_of(db, d)["grade"] == "A")
    gB = sum(1 for d in ds if R.sev_of(db, d)["grade"] == "B")
    pds = [d for d in db.defects if s(or_(d.get("date"), "")).startswith(pm)]
    qty, pqty = _sum_qty(ds), _sum_qty(pds)
    cost = sum_js(cost_in(d, m) for d in db.defects)
    rec = sum_js(recv_in(d, m) for d in db.defects)
    op = [n for n in db.ncrs if R.ncr_status(n) != "종결"]
    fl = [R.ncr_flags(db, n) for n in op]
    reply_late = sum(1 for f in fl if f["replyLate"])
    ver_late = sum(1 for f in fl if f["verifyLate"])
    t = db.today
    recs = 0
    for d in db.defects:
        if not truthy(d.get("ncrId")) and truthy(d.get("date")):
            x = _dd(d["date"], t)
            if x is not None and x <= 90 and R.ncr_reasons(db, d):
                recs += 1
    invs = [d for d in db.defects if R.inv_open(db, d)]
    far_late = sum(1 for d in invs if R.inv_info(db, d).get("late"))
    S = db.settings
    T = P.insp_targets(db)
    st = [P.insp_state(db, p) for p in T]
    nI = lambda *ks: sum(1 for x in st if x in ks)  # noqa: E731
    iss_open = [i for i in db.c["issues"] if not truthy(i.get("closedAt"))]
    wait = sum(1 for i in iss_open if I.wait(db, i))
    qq_open = [r for r in db.c["qrqcs"] if not Q.qq_done(r)]
    red = Q.qq_red_n(db)
    def_open = sum(1 for d in db.defects if not R.is_done(db, d))
    rca_open = sum(1 for c in db.c["cases"] if c.get("Status") in ("진행중", "보류"))

    def kp(label, v, sub, cls, go):           # 영역 카드 (v 가 0 이면 약하게)
        return {"l": label, "s": sub, "v": js_str(v), "cls": cls if v else "z", "go": go}

    def k(key, cls, label, v, sub, zero):     # 이번 달 발생
        return {"l": label, "s": sub, "v": v, "cls": "z" if zero else cls, "go": ("dashGo", key)}

    def B(t_, go):
        return {"t": t_, "go": go}
    return [
        {"h": "이슈 관리 접수 · 분류 · 신속대응",
         "kpis": [kp("진행 중 이슈", len(iss_open), f"분류 대기 {wait}", "on", ("go", "issue")),
                  kp("신속대응 진행 중", len(qq_open), f"계획일 초과 R {red}", "bad" if red else "on", ("go", "qrqc"))],
         "btns": [B("이슈", ("go", "issue")), B("신속대응", ("go", "qrqc"))]
         + ([] if ro else [B("+ 이슈 등록", ("editIssue",)), B("+ 신속대응 등록", ("editQrqc",))])},
        {"h": "부적합 관리 불량 · NCR / 8D · RCA",
         "kpis": [kp("미완료 불량", def_open, f"귀책 조사 중 {len(invs)} · FAR 지연 {far_late}", "bad" if far_late else "on", ("dashGo", "inv")),
                  kp("미종결 NCR", len(op), f"전체 {len(db.ncrs)}건", "on", ("dashGo", "ncrOpen")),
                  kp("대책서 회신 지연", reply_late,
                     f"회신 기한 (8D {js_str(num(S.get('reply8D')) or 7)}일 · 간이 {js_str(num(S.get('replySimple')) or 5)}일) 기준", "bad",
                     ("dashGo", "replyLate")),
                  kp("유효성 검증 지연", ver_late, f"승인 후 D+{js_str(S.get('verifyDays'))} 기준", "bad", ("dashGo", "verifyLate")),
                  kp("NCR 미발행 (A·B등급)", recs, "최근 90일", "on", ("dashGo", "ncrRec")),
                  kp("진행 중 RCA", rca_open, f"내가 챙길 {cz_badge_n(db)}", "on", ("go", "case"))],
         "btns": [B("불량 관리", ("go", "defect")), B("NCR / 8D", ("go", "ncr")), B("RCA", ("go", "case")), B("진행 현황", ("go", "prog"))]},
        {"h": "정기검사 관리 협력사 부품 정기검사",
         "kpis": [kp("대상 부품", len(T), "주기를 정한 부품", "on", ("go", "insp")),
                  kp("도래 · 미검사", nI("soon", "none"), f"예정일 {P.INSP_SOON}일 안", "warn", ("go", "insp", "due")),
                  kp("지연 · 재검사", nI("late", "ng"), "예정일이 지남 · 불합격", "bad", ("go", "insp", "late"))],
         "btns": [B("정기검사", ("go", "insp"))] + ([] if ro else [B("+ 검사 등록", ("editInsp",)), B("차종 주기 설정", ("inspModelCycles",))])},
        {"h": f"{m} 발생 이번 달", "btns": [], "kpis": [
            k("defM", "on", "불량 건수", locale_num(len(ds)), _delta(len(ds), len(pds)), not ds),
            k("defM", "on", "불량 수량", locale_num(qty), _delta(qty, pqty), not truthy(qty)),
            k("copq", "on", "실패비용 (COPQ)", fmt_short(cost), f"회수 {won(rec)}원 ({js_round(rec / cost * 100) if truthy(cost) else 0}%)",
              not truthy(cost)),
            k("sevA", "bad", "심각도 A", str(gA), f"B {gB} · C {len(ds) - gA - gB}", not gA)]},
    ]


# ---- dashGo: 숫자를 누르면 걸리는 거르기 (v6 dashGo) ----
def month_end(m: str) -> str:
    import calendar
    y, mo = (int(x) for x in m.split("-"))
    return f"{m}-{calendar.monthrange(y, mo)[1]:02d}"


def dash_go(key: str, m: str) -> tuple[str, dict]:
    """(화면, 거르기) — 불량 목록 · NCR 목록 · 진행 현황 · COPQ."""
    if key == "defM":
        return "defect", {"from": m + "-01", "to": month_end(m)}
    if key == "sevA":
        return "defect", {"from": m + "-01", "to": month_end(m), "sev": "A"}
    if key == "copq":
        return "copq", {"year": m[:4]}
    if key in ("ncrOpen", "replyLate", "verifyLate"):
        return "ncr", {"status": {"ncrOpen": "open"}.get(key, key)}
    if key in ("inv", "ncrRec"):
        return "defect", {"status": key}
    if key == "late":
        return "prog", {"late": True}
    return "", {}
