"""대시보드 아래쪽 · 보고 — v6.1 (qis-desktop 6fe15b7) 이 만드는 글자를 그대로 만든다.

- 그림표: core/04-chart.js barSvg · paretoSvg · chartBox, 대시보드 그림표 카드 (14-dashboard.js renderDash 아래쪽).
- 월간 특이사항 · 검토 의견: report/09-monthly-review.js getReview · onReview · autoSummary · reviewCard 의 '저장됨' 글.
- 보고: report/08-weekly-report.js weekReport, core/07-print.js dashReport (reportFrame 을 씌운 HTML · 파일 이름).
결과가 v6.1 과 같은지는 tests/test_dashrep_golden.py. PDF 로 바꾸는 일은 화면 쪽 (qis/ui/report_pdf.py — 3단계-다3 과 같은 방법).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from . import progress as P
from . import rules as R
from .cost import outstanding
from .dash import cost_in, fmt_short, month_end, recv_in, sum_js
from .defect_list import cost_total, won
from .js import add_days, diff_days, js_round, js_str, locale_num, num, or_, s, truthy
from .model import Db
from .ncr_list import nudge_logs
from .ncr_print import esc, nl, report_frame
from .ppm import last_months, ppm_counts, ppm_qty, rcv_sum_range

LOCAL_TZ = None          # loc() 의 시간대 (None = 이 PC). 시험에서 UTC 로 고정


# ---- JavaScript 흉내 ----
def _u16(t: str) -> int:
    return len(t.encode("utf-16-le")) // 2


def _u16_slice(t: str, n: int) -> str:
    return t.encode("utf-16-le")[:2 * n].decode("utf-16-le", errors="ignore")


_IDX = re.compile(r"0|[1-9]\d*")


def js_entries(m: dict) -> list[tuple[str, object]]:
    """Object.entries 순서 — 배열 번호 같은 키 (0, 1, 2 …) 가 먼저 (작은 순), 나머지는 넣은 순서."""
    idx = sorted((k for k in m if _IDX.fullmatch(k) and int(k) < 2 ** 32 - 1), key=int)
    return [(k, m[k]) for k in idx] + [(k, v) for k, v in m.items() if k not in set(idx)]


def _tpl(o: dict, k: str) -> str:
    """`${o.k}` — 없는 키는 'undefined', null 은 'null'."""
    if k not in o:
        return "undefined"
    v = o[k]
    return "null" if v is None else js_str(v)


def _or_tpl(o: dict, *ks) -> str:
    """`${o.a || o.b}` — 모두 거짓이면 마지막 값."""
    for k in ks:
        if truthy(o.get(k)):
            return js_str(o[k])
    return _tpl(o, ks[-1])


def _sum(arr, k) -> float:
    a = 0
    for r in arr:
        a = a + num(k(r) if callable(k) else r.get(k))
    return a


def _starts(v, pre: str) -> bool:
    return isinstance(v, str) and v.startswith(pre)


def _in(v, f: str, t: str) -> bool:
    """JS: d.date >= from && d.date <= to (글자가 아니면 거짓)."""
    return isinstance(v, str) and f <= v <= t


def loc(iso, n: int = 16) -> str:
    """v6 loc — ISO(UTC) 시각을 이 PC 시간대의 'YYYY-MM-DD HH:MM' 로 (앞 n 글자)."""
    if not truthy(iso):
        return ""
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.now().astimezone().tzinfo if LOCAL_TZ is None else LOCAL_TZ)
        d = d.astimezone(LOCAL_TZ)
    except ValueError:
        return str(iso)[:n].replace("T", " ", 1)
    return d.strftime("%Y-%m-%d %H:%M")[:n]


def sup_label(db: Db, sid) -> str:
    return P.sup_name(db, sid)


# ---- 그림표 (core/04-chart.js) ----
def bar_svg(labels: list[str], series: list[dict], h: int = 230, W=620, fmt=locale_num) -> str:
    H, pl, pr, pt = h, 58, 10, 20
    pb = 50 if len(series) > 1 else 34
    mx = max([1] + [v for sr in series for v in sr["values"]])
    gw = (W - pl - pr) / len(labels)
    bw = min(30, (gw - 6) / len(series))
    J = js_str
    g = []
    for i in range(5):
        v = (mx * i) / 4
        y = pt + (H - pt - pb) * (1 - i / 4)
        g.append(f'<line x1="{pl}" x2="{J(W - pr)}" y1="{J(y)}" y2="{J(y)}" stroke="#e6ebef"/><text x="{pl - 6}" y="{J(y + 4)}" '
                 f'text-anchor="end" font-size="11.5" fill="#5b6875">{fmt_short(v)}</text>')
    for i, lb in enumerate(labels):
        cx = pl + gw * i + gw / 2
        for j, sr in enumerate(series):
            v = sr["values"][i] if i < len(sr["values"]) and truthy(sr["values"][i]) else 0
            bh = ((H - pt - pb) * v) / mx
            x = cx - (bw * len(series)) / 2 + bw * j
            y = H - pb - bh
            g.append(f'<rect x="{J(x)}" y="{J(y)}" width="{J(max(1, bw - 2))}" height="{J(bh)}" fill="{sr["color"]}" rx="2">'
                     f'<title>{esc(lb)} {esc(sr["name"])}: {fmt(v)}</title></rect>')
            if len(series) == 1 and truthy(v):
                g.append(f'<text x="{J(x + (bw - 2) / 2)}" y="{J(y - 4)}" text-anchor="middle" font-size="11.5" fill="#16202a">{fmt_short(v)}</text>')
        g.append(f'<text x="{J(cx)}" y="{H - pb + 14}" text-anchor="middle" font-size="11.5" fill="#5b6875">{esc(lb)}</text>')
    if len(series) > 1:
        lx = pl
        for sr in series:
            g.append(f'<rect x="{J(lx)}" y="{H - 16}" width="10" height="10" fill="{sr["color"]}"/><text x="{J(lx + 14)}" y="{H - 7}" '
                     f'font-size="12" fill="#16202a">{esc(sr["name"])}</text>')
            lx += 14 + _u16(sr["name"]) * 13 + 24
    return f'<svg viewBox="0 0 {J(W)} {H}" width="{J(W)}" height="{H}">{"".join(g)}</svg>'


EMPTY = '<div class="muted" style="padding:40px;text-align:center">해당 기간 데이터 없음</div>'


def pareto_svg(m: dict, unit: str = "", W=620) -> str:
    items = sorted(({"k": k, "v": v} for k, v in js_entries(m) if v > 0), key=lambda i: -i["v"])
    if not items:
        return EMPTY
    tot = 0
    for it in items:
        tot = tot + it["v"]
    top = items[:8]
    H, pl, pr, pt, pb = 250, 48, 40, 18, 52
    mx = top[0]["v"]
    gw = (W - pl - pr) / len(top)
    ih = H - pt - pb
    J = js_str
    g, cum, pts = [], 0, []
    for i in range(5):
        y = pt + ih * (1 - i / 4)
        g.append(f'<line x1="{pl}" x2="{J(W - pr)}" y1="{J(y)}" y2="{J(y)}" stroke="#e6ebef"/><text x="{pl - 6}" y="{J(y + 4)}" '
                 f'text-anchor="end" font-size="11.5" fill="#5b6875">{fmt_short((mx * i) / 4)}</text><text x="{J(W - pr + 6)}" y="{J(y + 4)}" '
                 f'font-size="11.5" fill="#c0392b">{i * 25}%</text>')
    for i, it in enumerate(top):
        x = pl + gw * i
        bh = (ih * it["v"]) / mx
        bw = min(46, gw - 10)
        g.append(f'<rect x="{J(x + (gw - bw) / 2)}" y="{J(pt + ih - bh)}" width="{J(bw)}" height="{J(bh)}" fill="#3a4252" rx="2">'
                 f'<title>{esc(it["k"])}: {locale_num(it["v"])}{unit}</title></rect>')
        g.append(f'<text x="{J(x + gw / 2)}" y="{J(pt + ih - bh - 4)}" text-anchor="middle" font-size="11.5" fill="#16202a">{fmt_short(it["v"])}</text>')
        lb = _u16_slice(it["k"], 7) + "…" if _u16(it["k"]) > 7 else it["k"]
        g.append(f'<text x="{J(x + gw / 2)}" y="{H - pb + 15}" text-anchor="middle" font-size="11.5" fill="#16202a">{esc(lb)}</text>')
        cum = cum + it["v"]
        pts.append((x + gw / 2, pt + ih * (1 - cum / tot), js_round((cum / tot) * 100)))
    g.append(f'<polyline points="{" ".join(J(p[0]) + "," + J(p[1]) for p in pts)}" fill="none" stroke="#c0392b" stroke-width="2"/>')
    for p in pts:
        g.append(f'<circle cx="{J(p[0])}" cy="{J(p[1])}" r="3" fill="#c0392b"/><text x="{J(p[0] + 7)}" y="{J(p[1] + 4)}" text-anchor="start" '
                 f'font-size="10.5" font-weight="600" fill="#c0392b" stroke="#fff" stroke-width="3" paint-order="stroke">{p[2]}%</text>')
    if len(items) > 8:
        g.append(f'<text x="{J(W - pr)}" y="{H - 6}" text-anchor="end" font-size="11.5" fill="#5b6875">외 {len(items) - 8}개 항목 (누적%는 전체 기준)</text>')
    return f'<svg viewBox="0 0 {J(W)} {H}" width="{J(W)}" height="{H}">{"".join(g)}</svg>'


def has_data(m: dict) -> bool:
    return any(v > 0 for v in m.values())


class Charts:
    """chartBox 흉내 — 보고서 HTML 안의 그림표 칸 (data-ch 번호는 v6 처럼 하나씩 늘어남)."""

    def __init__(self):
        self.n = 0

    def box(self, svg: str) -> str:
        self.n += 1
        return f'<div class="chart" data-ch="ch{self.n}" data-w="620">{svg}</div>'

    def bar(self, labels, series, h=230) -> str:
        return self.box(bar_svg(labels, series, h, 620))

    def pareto(self, m: dict, unit: str = "") -> str:
        if not has_data(m):
            return EMPTY
        return self.box(pareto_svg(m, unit, 620))


# ---- 대시보드 그림표 카드 ----
def _month_defects(db: Db, m: str) -> list[dict]:
    return [d for d in db.defects if s(or_(d.get("date"), "")).startswith(m)]


def _maps(db: Db, ds: list[dict]) -> tuple[dict, dict]:
    sup, typ = {}, {}
    for d in ds:
        k = or_(P.sup_name(db, d.get("supplierId")), "(미지정)")
        sup[k] = sup.get(k, 0) + num(d.get("qty"))
        t = or_(d.get("type"), "(미지정)")
        typ[t] = typ.get(t, 0) + 1
    return sup, typ


def chart_cards(db: Db, m: str) -> list[dict]:
    """[{h, kind: 'bar' | 'pareto', ...그릴 자료, btn}] — v6 renderDash 의 grid g2 카드 순서."""
    ms = last_months(m, 12)
    lbl = [x[2:].replace("-", ".", 1) for x in ms]
    by_m = [_month_defects(db, x) for x in ms]
    ds = _month_defects(db, m)
    sup, typ = _maps(db, ds)
    out = [{"h": "월별 불량 건수 (최근 12개월)", "kind": "bar", "labels": lbl, "series": [{"name": "건수", "values": [len(a) for a in by_m], "color": "#3a4252"}]},
           {"h": "월별 불량 수량", "kind": "bar", "labels": lbl, "series": [{"name": "수량", "values": [_sum(a, "qty") for a in by_m], "color": "#3a4252"}]},
           {"h": f"{m} 협력사별 불량 수량 (파레토 · 귀책 무관 전체)", "kind": "pareto", "map": sup, "unit": "개",
            "btn": {"t": "협력사 품질", "go": ("go", "sup", {"from": m + "-01", "to": month_end(m)})}},
           {"h": f"{m} 불량유형별 건수 (파레토)", "kind": "pareto", "map": typ, "unit": "건"}]
    if any(truthy(d.get("fgNo")) or truthy(d.get("fgName")) for d in ds):
        fm, cm = {}, {}
        for d in ds:
            if truthy(d.get("fgNo")) or truthy(d.get("fgName")):
                k = js_str(or_(d.get("fgName"), d.get("fgNo")))
                fm[k] = fm.get(k, 0) + 1
                c = js_str(or_(d.get("partName"), d.get("partNo"), "(조사 중)"))
                cm[c] = cm.get(c, 0) + 1
        out += [{"h": f"{m} 발견 품목(완성품)별 건수", "kind": "pareto", "map": fm, "unit": "건"},
                {"h": f"{m} 완성품 불량의 원인 부품", "kind": "pareto", "map": cm, "unit": "건"}]
    return out


def card_svg(c: dict, W=620) -> str:
    """카드의 그림 (빈 파레토는 '해당 기간 데이터 없음' 칸)."""
    if c["kind"] == "bar":
        return bar_svg(c["labels"], c["series"], 230, W, c.get("fmt", locale_num))
    return pareto_svg(c["map"], c["unit"], W) if has_data(c["map"]) else EMPTY


# ---- 월간 특이사항 · 검토 의견 ----
def get_review(db: Db, m: str) -> dict | None:
    return next((r for r in db.c["reviews"] if r.get("month") == m), None)


def review_saved_text(r: dict | None) -> str:
    r = r or {}
    return "저장됨 " + loc(r.get("updatedAt"))[5:] if truthy(r.get("updatedAt")) else "입력하면 자동 저장"


def review_author(db: Db, r: dict | None) -> str:
    owners = db.settings.get("owners") or []
    return js_str(or_((r or {}).get("author"), owners[0] if owners else "", ""))


def review_change(db: Db, m: str, vals: dict, new_id: str, now: str) -> tuple[str, dict]:
    """v6 onReview — 그 달의 기록을 (없으면 만들어: 작성자 = 담당자 목록 첫 사람) 고친 사본. vals: {issues · opinion · author: 글}.
    돌려줌: (id, 저장할 내용)."""
    import copy
    r = get_review(db, m)
    if r is None:
        owners = db.settings.get("owners") or []
        r = {"id": new_id, "month": m, "issues": "", "opinion": "", "author": owners[0] if owners and truthy(owners[0]) else ""}
    else:
        r = copy.deepcopy(r)
    r.update(vals)
    r["updatedAt"] = now
    if not truthy(r.get("createdAt")):
        r["createdAt"] = now
    return r["id"], r


def summary_append(old: str, m_text: str) -> str:
    """fillSummary — 쓴 특이사항이 있으면 그 아래에 붙임."""
    t = (old or "").strip()
    return (t + "\n\n" if t else "") + m_text


def auto_summary(db: Db, m: str) -> str:
    pm = last_months(m, 2)[0]
    ds, pds = _month_defects(db, m), _month_defects(db, pm)
    L = []

    def sg(a, b):
        return "전월 동일" if a == b else f"전월 대비 {'+' if a > b else ''}{locale_num(a - b)}"
    q, pq = _sum(ds, "qty"), _sum(pds, "qty")
    L.append(f"• 불량 {len(ds)}건 / {locale_num(q)}개 ({sg(len(ds), len(pds))}건, {sg(q, pq)}개)")
    g = {"A": 0, "B": 0, "C": 0}
    for d in ds:
        g[R.sev_of(db, d)["grade"]] += 1
    L.append(f"• 심각도: A {g['A']}건 (8D) · B {g['B']}건 (간이 대책서) · C {g['C']}건 (단순 통보)")
    sm = {}
    for d in ds:
        k = or_(P.sup_name(db, d.get("supplierId")), "(미지정)")
        sm[k] = sm.get(k, 0) + num(d.get("qty"))
    ts = sorted(js_entries(sm), key=lambda x: -x[1])
    if ts:
        L.append("• 협력사별: " + ", ".join(f"{k} {locale_num(v)}개({js_round((v / q) * 100) if truthy(q) else 0}%)" for k, v in ts[:3]))
    tm = {}
    for d in ds:
        t = or_(d.get("type"), "(미지정)")
        tm[t] = tm.get(t, 0) + 1
    tt = sorted(js_entries(tm), key=lambda x: -x[1])
    if tt:
        L.append("• 주요 유형: " + ", ".join(f"{k} {v}건" for k, v in tt[:3]))
    big = sorted(ds, key=lambda d: -num(d.get("qty")))[:1]
    if big and num(big[0].get("qty")) >= num(db.settings.get("ncrQty")):
        b = big[0]
        L.append(f"• 다량 불량: {_tpl(b, 'date')} {P.sup_name(db, b.get('supplierId'))} {_or_tpl(b, 'partName', 'partNo')} {_tpl(b, 'type')} "
                 f"{js_str(num(b.get('qty')))}개")
    ext = [d for d in ds if R.stage_of(d.get("source")) == 4]
    if ext:
        L.append(f"• 고객 클레임 {len(ext)}건 (비용 {won(_sum(ext, cost_total))}원)")
    cost = sum_js(cost_in(d, m) for d in db.defects)
    rec = sum_js(recv_in(d, m) for d in db.defects)
    os_ = sum_js(outstanding(d) for d in db.defects)
    if truthy(os_):
        L.append(f"• 구상 미회수 잔액 {won(os_)}원")
    if truthy(cost):
        L.append(f"• 실패비용(당월 발생) {won(cost)}원, 구상 회수 {won(rec)}원 ({js_round((rec / cost) * 100)}%)")
    opn = [n for n in db.ncrs if R.ncr_status(n) != "종결"]
    rl = [n for n in opn if R.ncr_flags(db, n).get("replyLate")]
    vl = [n for n in opn if R.ncr_flags(db, n).get("verifyLate")]
    names = list(dict.fromkeys(P.sup_name(db, n.get("supplierId")) for n in rl))
    L.append(f"• 미종결 NCR {len(opn)}건" + (f" — 회신 지연 {len(rl)}건({', '.join(names)})" if rl else "")
             + (f", 유효성 검증 지연 {len(vl)}건" if vl else ""))
    recs = _recs(db)
    if recs:
        L.append(f"• NCR 발행 권고 미처리 {len(recs)}건 (최근 90일)")
    return "\n".join(L)


def _recs(db: Db) -> list[dict]:
    return [d for d in db.defects if not truthy(d.get("ncrId")) and truthy(d.get("date")) and diff_days(d["date"], db.today) <= 90
            and R.ncr_reasons(db, d)]


# ---- 보고 공통 ----
def prog_kind(k: str) -> str:
    return "NCR" if k == "ncr" else "RCA" if k == "rca" else "정기검사" if k == "insp" else "불량"


def late_txt(L: list[dict]) -> str:
    return " · ".join(f"{x['l']} {js_str(x['d'])} (D+{x['n']})" for x in L)


def _head(db: Db) -> str:
    S = db.settings
    return f'<img src="{js_str(S.get("logo"))}">' if truthy(S.get("logo")) else ""


SIGN = '<table class="sign"><tr><th>작성</th><th>검토</th><th>승인</th></tr><tr><td></td><td></td><td></td></tr></table></div>'


def _rows_table(h: list[str], rows: list, empty: str, top: int = 20) -> str:
    if not rows:
        return f"<div>{empty}</div>"
    return ("<table><tr>" + "".join(f"<th>{x}</th>" for x in h) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in r) + "</tr>" for r in rows[:top])
            + (f'<tr><td colspan="{len(h)}">외 {len(rows) - top}건</td></tr>' if len(rows) > top else "") + "</table>")


def link_sections(db: Db, frm: str, to: str, now_tag: str = "") -> str:
    """보고서 끝의 '7. 이슈 · 신속대응' 과 '8. 협력사 심사' — frm ~ to 에 바뀐 것과, 지금 끝나지 않은 수 (v6.1 에는 없음)."""
    if not P.LINKS:
        return ""
    from . import issue as I
    from . import qrqc as Q
    from . import supaudit as SA

    def day(v) -> str:
        return js_str(v)[:10] if truthy(v) else ""

    def hit(v) -> bool:
        return bool(day(v)) and frm <= day(v) <= to
    iss, qs = db.c["issues"], db.c["qrqcs"]
    rows = []
    for i in iss:
        t = [i.get("no"), i.get("title")]
        rows += [(day(i.get(k)), ["이슈", w, *t, day(i.get(k)), I.status_label(db, i)]) for k, w in (("at", "등록"), ("closedAt", "종결")) if hit(i.get(k))]
    for r in qs:
        t, st = [r.get("no"), Q.qq_title(r)], {"G": "완료", "R": "계획일 초과", "Y": "진행 중"}[Q.qq_overall(db, r)]
        rows += [(day(r.get(k)), ["신속대응", w, *t, day(r.get(k)), st]) for k, w in (("date", "발견"), ("ac", "완료")) if hit(r.get(k))]
    rows.sort(key=lambda x: x[0])
    op_i = [i for i in iss if not truthy(i.get("closedAt"))]
    op_q = [r for r in qs if not Q.qq_done(r)]
    red = sum(1 for r in op_q if Q.qq_overall(db, r) == "R")
    s7 = (f"<div>현재 진행 중{now_tag}: 이슈 {len(op_i)}건 (분류 대기 {sum(1 for i in op_i if I.wait(db, i))}건) · "
          f"신속대응 {len(op_q)}건 (계획일 초과 {red}건)</div>"
          + _rows_table(["구분", "변동", "번호", "내용", "일자", "상태"], [x for _, x in rows], "이 기간의 이슈 · 신속대응 변동 없음"))
    rows = []
    A = SA.audits(db)
    for a in A:
        kind = " · ".join(js_str(a[k]) for k in ("kind", "scope") if truthy(a.get(k)))
        who = SA.sup_name(db, a)
        if hit(a.get("doneDate")):
            rows.append((day(a["doneDate"]), ["심사 실시", a.get("no"), who, " · ".join(x for x in (kind, js_str(or_(a.get("result"), ""))) if x),
                                              day(a["doneDate"]), SA.state(db, a).t]))
        elif not truthy(a.get("doneDate")) and hit(a.get("planDate")):
            rows.append((day(a["planDate"]), ["심사 계획", a.get("no"), who, kind, day(a["planDate"]), SA.state(db, a).t]))
        for f in SA.findings(a):
            for k, w in (("reqDate", "개선 요청"), ("replyDate", "개선 회신"), ("okDate", "지적 종결")):
                if hit(f.get(k)):
                    rows.append((day(f[k]), [w, SA.f_no(a, f), who, f.get("text"), day(f[k]), SA.f_state(db, f).t]))
    rows.sort(key=lambda x: x[0])
    fs = [f for a in A for f in SA.open_findings(a)]
    s8 = (f"<div>현재{now_tag}: 지연된 심사 {SA.badge_n(db)}건 · 종결 안 된 지적 {len(fs)}건 "
          f"(회신 지연 {sum(1 for f in fs if SA.f_state(db, f).late)}건)</div>"
          + _rows_table(["구분", "번호", "협력사", "내용", "일자", "상태"], [x for _, x in rows], "이 기간의 협력사 심사 변동 없음"))
    return (f'  <div class="sec"><h2>7. 이슈 · 신속대응</h2>{s7}</div>\n'
            f'  <div class="sec"><h2>8. 협력사 심사</h2>{s8}</div>\n')


def week_report(db: Db, memo: dict | None = None) -> dict:
    """v6 weekReport — 오늘까지 최근 7일. 돌려줌: {html, fname, margin_mm}.
    memo: 점선 칸에 넣을 글 {memo: 이번 주 특이사항, plan: 다음 주 계획} (v6 은 인쇄 직전에 그 칸에 바로 씀 — 저장하지 않음). 비우면 빈 칸."""
    memo = memo or {}
    S, to = db.settings, db.today
    frm, nx7 = add_days(to, -6), add_days(to, 7)

    def in_r(d):
        return truthy(d) and isinstance(d, str) and frm <= d <= to
    ds = sorted((d for d in db.defects if in_r(d.get("date"))), key=lambda d: s(or_(d.get("date"), "")))
    n_new = [n for n in db.ncrs if in_r(n.get("issueDate"))]
    n_rep = [n for n in db.ncrs if in_r(n.get("replyDate"))]
    n_ok = [n for n in db.ncrs if in_r(n.get("approvedDate"))]
    n_close = [n for n in db.ncrs if in_r(R.ncr_close_date(n))]
    cases = db.c["cases"]
    c_new = [c for c in cases if in_r(c.get("Created"))]
    c_close = [c for c in cases if c.get("Status") == "종결" and in_r(c.get("CloseDate"))]
    PC = P.prog_cases(db)
    late = sorted((c for c in PC if c["late"]), key=lambda c: -c["late"][0]["n"])
    nxt = sorted((c for c in PC if c["next"] and s(c["next"]["nextDate"]) > to and s(c["next"]["nextDate"]) <= nx7),
                 key=lambda c: s(c["next"]["nextDate"]))
    nudges = [(n, l) for n in db.ncrs for l in nudge_logs(n) if in_r(l.get("date"))]
    g = {"A": 0, "B": 0, "C": 0}
    for d in ds:
        g[R.sev_of(db, d)["grade"]] += 1

    def tb(h, rows, empty):
        if not rows:
            return f'<div class="em">{empty}</div>'
        return ("<table><tr>" + "".join(f"<th>{x}</th>" for x in h) + "</tr>"
                + "".join("<tr>" + "".join(f"<td>{v}</td>" for v in r) + "</tr>" for r in rows) + "</table>")
    sup = lambda sid: P.sup_name(db, sid)  # noqa: E731
    sec2 = tb(["발생일", "발생처", "심각도", "협력사", "부품", "유형", "수량", "진행"],
              [[esc(d.get("date")), esc(d.get("source")), R.sev_of(db, d)["grade"], esc(sup(d.get("supplierId"))),
                f"{esc(d.get('partNo'))} {esc(d.get('partName'))}", esc(d.get("type")), locale_num(num(d.get("qty"))),
                esc(R.def_stage(db, d)["label"])] for d in ds], "이번 주 등록된 불량 없음")
    nrows = ([("발행", n, n.get("issueDate")) for n in n_new] + [("대책서 회신", n, n.get("replyDate")) for n in n_rep]
             + [("대책서 승인", n, n.get("approvedDate")) for n in n_ok] + [("종결", n, R.ncr_close_date(n)) for n in n_close]
             + [("독촉", n, l.get("date")) for n, l in nudges])
    sec3 = tb(["구분", "NCR", "협력사", "부품", "일자", "상태"],
              [[k, esc(n.get("no")), esc(sup(n.get("supplierId"))), f"{esc(or_(n.get('partNo'), ''))} {esc(or_(n.get('partName'), ''))}",
                esc(d), esc(R.ncr_label(n))] for k, n, d in nrows], "이번 주 NCR 변동 없음")
    crows = [("등록", c, c.get("Created")) for c in c_new] + [("종결", c, c.get("CloseDate")) for c in c_close]
    sec4 = tb(["구분", "RCA", "제목", "TIER", "일자", "단계"],
              [[k, esc(c.get("CaseNo")), esc(c.get("Title")), esc(or_(c.get("Tier"), "")), esc(d), esc(c.get("Stage"))] for k, c, d in crows],
              "이번 주 RCA 등록 · 종결 없음")
    sec5 = tb(["구분", "건", "협력사", "지연 내용", "담당"],
              [[prog_kind(c["kind"]), esc(c["title"]), esc(c["sup"]), esc(late_txt(c["late"])), esc(c["owner"])] for c in late], "지연 건 없음")
    sec6 = tb(["기한", "구분", "건", "협력사", "내용"],
              [[esc(c["next"]["nextDate"]), prog_kind(c["kind"]), esc(c["title"]), esc(c["sup"]), esc(c["next"]["next"])] for c in nxt],
              "다음 7일 안에 돌아오는 기한 없음")
    html = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>주간품질보고_{frm}_{to}</title><style>\n' + WEEK_CSS
            + f'  </style></head><body>\n  <div class="hd">{_head(db)}<div class="t"><h1>주간 품질 현황 보고</h1>\n'
            f'    <div class="s">{frm} ~ {to} (최근 7일) · {esc(or_(S.get("company"), ""))}{" · " + esc(S.get("dept")) if truthy(S.get("dept")) else ""} · 출력일 {db.today}</div></div>\n'
            f'  {SIGN}\n  <div class="kp">\n'
            f'    <div><span>신규 불량</span><b>{len(ds)}건</b><span>{locale_num(_sum(ds, "qty"))}개 · A {g["A"]} / B {g["B"]} / C {g["C"]}</span></div>\n'
            f'    <div><span>NCR 발행 / 회신 / 승인 / 종결</span><b>{len(n_new)} / {len(n_rep)} / {len(n_ok)} / {len(n_close)}</b><span>독촉 {len(nudges)}회</span></div>\n'
            f'    <div><span>RCA 등록 / 종결</span><b>{len(c_new)} / {len(c_close)}</b><span>진행 중 {sum(1 for c in cases if P.cz_open(c))}건</span></div>\n'
            f'    <div class="{"r" if late else ""}"><span>지연 중인 건 ({to})</span><b>{len(late)}</b><span>다음 7일 기한 {len(nxt)}건</span></div></div>\n'
            '  <div class="sec"><h2>1. 이번 주 특이사항</h2>\n'
            '    <div class="scr" style="color:#007A78;margin-bottom:4px">✎ 점선 칸은 인쇄 직전에 바로 쓸 수 있습니다 (저장되지 않음)</div><table class="memo">\n'
            f'    <tr><th style="width:17%">특이사항</th><td class="ed" contenteditable>{nl(memo.get("memo") or "")}</td>\n'
            f'      </tr><tr><th>다음 주 계획</th><td class="ed" contenteditable>{nl(memo.get("plan") or "")}</td></tr></table></div>\n'
            f'  <div class="sec"><h2>2. 신규 불량 ({len(ds)}건)</h2>{sec2}</div>\n'
            f'  <div class="sec"><h2>3. NCR 진행</h2>{sec3}</div>\n'
            f'  <div class="sec"><h2>4. RCA 진행</h2>{sec4}</div>\n'
            f'  <div class="sec"><h2>5. 지연 중인 건 ({len(late)}건)</h2>{sec5}</div>\n'
            f'  <div class="sec"><h2>6. 다음 7일 기한 ({len(nxt)}건)</h2>{sec6}</div>\n'
            + link_sections(db, frm, to) + '  </body></html>')
    return {"html": report_frame(html), "fname": f"주간품질보고_{to}.html", "margin_mm": 11}


WEEK_CSS = """  body{font-family:'Malgun Gothic','맑은 고딕',sans-serif;font-size:11px;color:#111;margin:24px}
  .hd{display:flex;align-items:center;gap:14px;border-bottom:2.5px solid #0B4F4D;padding-bottom:8px}.hd img{max-height:46px;max-width:170px;object-fit:contain}.hd .t{flex:1}.hd h1{font-size:19px;margin:0}.hd .s{color:#555;margin-top:3px}
  table{border-collapse:collapse;width:100%}th,td{border:1px solid #888;padding:4px 6px;text-align:left;vertical-align:top}th{background:#eef1f5;white-space:nowrap}
  .sign{width:auto}.sign th{text-align:center;width:62px;font-weight:normal}.sign td{height:42px}
  h2{font-size:13px;margin:16px 0 6px;padding-left:7px;border-left:4px solid #007A78}.sec{break-inside:avoid}.em{color:#666;padding:4px 0}
  .kp{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:12px}.kp div{border:1px solid #bbb;border-radius:5px;padding:7px}.kp b{display:block;font-size:17px;margin-top:2px}.kp span{color:#555;font-size:10px}.kp .r b{color:#c0392b}
  .memo td{height:60px;line-height:1.6}@media print{.scr{display:none}}@media screen{.ed{outline:1px dashed #9db4dc;background:#fbfdff}.ed:focus{outline:2px solid #007A78;background:#fff}}
"""

MONTH_CSS = """  body{font-family:'Malgun Gothic','맑은 고딕',sans-serif;font-size:11px;color:#111;margin:24px}
  .hd{display:flex;align-items:center;gap:14px;border-bottom:2.5px solid #0B4F4D;padding-bottom:8px}
  .hd img{max-height:46px;max-width:170px;object-fit:contain}.hd .t{flex:1}.hd h1{font-size:19px;margin:0}.hd .s{color:#555;margin-top:3px}
  table{border-collapse:collapse;width:100%}th,td{border:1px solid #888;padding:4px 6px;text-align:left;vertical-align:top}th{background:#eef1f5;white-space:nowrap}td.n,th.n{text-align:right}
  .sign{width:auto}.sign th{text-align:center;width:62px;font-weight:normal}.sign td{height:42px}
  h2{font-size:13px;margin:16px 0 6px;padding-left:7px;border-left:4px solid #007A78}
  .kp{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:12px}.kp div{border:1px solid #bbb;border-radius:5px;padding:7px}.kp b{display:block;font-size:17px;margin-top:2px}.kp span{color:#555;font-size:10px}.kp .r b{color:#c0392b}.kp .w b{color:#b7791f}
  .g{display:grid;grid-template-columns:1fr 1fr;gap:8px}.g>div{border:1px solid #ccc;border-radius:5px;padding:6px}.g h3{font-size:11px;margin:0 0 4px}
  svg{width:100%;height:auto;display:block}.sec{break-inside:avoid}.memo td{height:70px;line-height:1.6}@media print{.scr{display:none}}@media screen{.ed{outline:1px dashed #9db4dc;background:#fbfdff}.ed:focus{outline:2px solid #007A78;background:#fff}}
"""


def sup_stats(db: Db, frm: str, to: str) -> list[dict]:
    """v6 supStats 중 월간 보고가 쓰는 값 (협력사 · 건수 · A등급 · 수량 · 입고 · PPM · 등급 · NCR · 미종결 · COPQ · 회수)."""
    S = db.settings
    ds = [d for d in db.defects if _in(d.get("date"), frm, to)]
    mf, mt = frm[:7], to[:7]
    out = []
    for sp in db.c["suppliers"]:
        sid = sp.get("id")
        my = [d for d in ds if d.get("supplierId") == sid]
        sq = [d for d in my if ppm_counts(d)]
        qty = 0
        for d in sq:
            qty = qty + ppm_qty(db, d)
        rcv = rcv_sum_range(db, sid, mf, mt)
        ppm = (qty / rcv) * 1e6 if truthy(rcv) else None
        ns = [n for n in db.ncrs if n.get("supplierId") == sid and _in(n.get("issueDate"), frm, to)]
        grade = "-" if ppm is None else "A" if ppm <= num(S.get("gradeA")) else "B" if ppm <= num(S.get("gradeB")) else \
            "C" if ppm <= num(S.get("gradeC")) else "D"
        mine = [d for d in db.defects if d.get("supplierId") == sid]
        cost = 0
        rec = 0
        for d in mine:
            cost = cost + sum_js(num(c.get("amt")) for c in (d.get("costs") or []) if _in(s(or_(c.get("date"), d.get("date"), "")), frm, to))
            c = d.get("claim") if truthy(d.get("claim")) else {}
            rd = s(or_(c.get("recvDate"), c.get("agreeDate"), c.get("reqDate"), d.get("date"), ""))
            rec = rec + (num(c.get("recvAmt")) if frm <= rd <= to else 0)
        out.append({"s": sp, "cnt": len(sq), "nA": sum(1 for d in sq if R.sev_of(db, d)["grade"] == "A"), "qty": qty, "rcv": rcv, "ppm": ppm,
                    "grade": grade, "ncr": len(ns), "open": sum(1 for n in ns if R.ncr_status(n) != "종결"), "cost": cost, "rec": rec})
    out.sort(key=lambda x: (-x["qty"], -x["cnt"], js_str(x["s"].get("name")).casefold(), js_str(x["s"].get("name"))))
    return out


def month_report(db: Db, m: str) -> dict:
    """v6 dashReport — 기준월의 월간 품질 현황 보고. 돌려줌: {html, fname, margin_mm}."""
    S = db.settings
    pm = last_months(m, 2)[0]
    ds, pds = _month_defects(db, m), _month_defects(db, pm)
    cost = sum_js(cost_in(d, m) for d in db.defects)
    pcost = sum_js(cost_in(d, pm) for d in db.defects)
    rec = sum_js(recv_in(d, m) for d in db.defects)
    prec = sum_js(recv_in(d, pm) for d in db.defects)
    n_new = sum(1 for n in db.ncrs if s(or_(n.get("issueDate"), "")).startswith(m))
    pn_new = sum(1 for n in db.ncrs if s(or_(n.get("issueDate"), "")).startswith(pm))
    n_close = sum(1 for n in db.ncrs if R.ncr_close_date(n).startswith(m))
    pn_close = sum(1 for n in db.ncrs if R.ncr_close_date(n).startswith(pm))
    opn = [n for n in db.ncrs if R.ncr_status(n) != "종결"]
    fl = [(n, R.ncr_flags(db, n)) for n in opn]
    reply_late = [n for n, f in fl if f.get("replyLate")]
    ver_late = [n for n, f in fl if f.get("verifyLate")]
    recs = _recs(db)

    def dl(a, b, f=locale_num):
        d = a - b
        return "－" if d == 0 else ("▲ " if d > 0 else "▼ ") + f(abs(d))
    ms = last_months(m, 12)
    by_m = [_month_defects(db, x) for x in ms]
    sup, typ = _maps(db, ds)
    st = [x for x in sup_stats(db, m + "-01", m + "-31") if x["cnt"] or x["open"]][:10]
    top = sorted(ds, key=lambda d: -num(d.get("qty")))[:10]
    now_tag = " (출력일 현재)" if m < db.today[:7] else ""
    acts = ([("회신 지연", n.get("no"), P.sup_name(db, n.get("supplierId")), f"기한 {_tpl(n, 'dueDate')}") for n in reply_late]
            + [("유효성 지연", n.get("no"), P.sup_name(db, n.get("supplierId")), f"기한 {_tpl(n, 'verifyDue')}") for n in ver_late]
            + [("기한 지연", f"{prog_kind(c['kind'])} {js_str(or_(c['title'], ''))}".strip(), or_(c["sup"], ""),
                ", ".join(f"{x['l']} D+{x['n']}" for x in c["late"])) for c in P.prog_cases(db) if c["kind"] != "ncr" and c["late"]]
            + [("NCR 권고", f"{_tpl(d, 'date')} {_or_tpl(d, 'partName', 'partNo')}", P.sup_name(db, d.get("supplierId")),
                ", ".join(R.ncr_reasons(db, d))) for d in recs])
    lbl = [x[2:].replace("-", ".", 1) for x in ms]
    rv = get_review(db, m) or {}
    ch = Charts()
    q, pq = _sum(ds, "qty"), _sum(pds, "qty")
    sign = ("" if not truthy(rv.get("author")) else
            f'<div style="text-align:right;margin-top:4px;color:#555">작성: {esc(rv.get("author"))}'
            f'{" (" + loc(rv.get("updatedAt"), 10) + ")" if truthy(rv.get("updatedAt")) else ""}</div>')
    if st:
        sec4 = ('<table><tr><th>협력사</th><th class="n">건수</th><th class="n">A등급</th><th class="n">불량수량</th><th class="n">입고수량</th>\n'
                '        <th class="n">PPM</th><th>등급</th><th class="n">NCR(미종결)</th><th class="n">COPQ(전체 귀책, 원)</th><th class="n">회수(원)</th></tr>\n    '
                + "".join(f'<tr><td>{esc(x["s"].get("name"))}</td><td class="n">{x["cnt"]}</td><td class="n">{x["nA"] or ""}</td>\n'
                          f'            <td class="n">{locale_num(x["qty"])}</td><td class="n">{locale_num(x["rcv"]) if truthy(x["rcv"]) else "-"}</td><td class="n">'
                          f'{"-" if x["ppm"] is None else locale_num(js_round(x["ppm"]))}</td><td>{x["grade"]}</td><td class="n">{x["ncr"]}'
                          f'{" (" + str(x["open"]) + ")" if x["open"] else ""}</td>\n'
                          f'            <td class="n">{won(x["cost"])}</td><td class="n">{won(x["rec"])}</td></tr>' for x in st)
                + "</table>")
    else:
        sec4 = "<div>해당 월 불량 없음</div>"
    if top:
        ncr_no = {n.get("id"): n.get("no") for n in reversed(db.ncrs)}
        sec5 = ('<table><tr><th>발생일</th><th>발생처</th><th>협력사</th><th>부품</th><th>유형</th><th class="n">수량</th><th>처리</th><th>NCR</th></tr>\n    '
                + "".join(f'<tr><td>{esc(d.get("date"))}</td><td>{esc(d.get("source"))}</td><td>{esc(P.sup_name(db, d.get("supplierId")))}</td>'
                          f'<td>{esc(d.get("partNo"))} {esc(d.get("partName"))}</td>\n'
                          f'            <td>{esc(d.get("type"))}</td><td class="n">{locale_num(num(d.get("qty")))}</td><td>{esc(d.get("disposition"))}</td>'
                          f'<td>{esc(or_(ncr_no.get(d.get("ncrId")) if d.get("ncrId") in ncr_no else None, ""))}</td></tr>' for d in top)
                + "</table>")
    else:
        sec5 = "<div>해당 월 불량 없음</div>"
    if acts:
        sec6 = ('<table><tr><th>구분</th><th>대상</th><th>협력사</th><th>내용</th></tr>'
                + "".join(f"<tr><td>{esc(a[0])}</td><td>{esc(a[1])}</td><td>{esc(a[2])}</td><td>{esc(a[3])}</td></tr>" for a in acts[:20])
                + (f'<tr><td colspan="4">외 {len(acts) - 20}건</td></tr>' if len(acts) > 20 else "") + "</table>")
    else:
        sec6 = "<div>지연·권고 항목 없음</div>"
    reply8d = num(S.get("reply8D")) if truthy(num(S.get("reply8D"))) else 7
    reply_s = num(S.get("replySimple")) if truthy(num(S.get("replySimple"))) else 5
    html = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>품질현황보고_{m}</title><style>\n' + MONTH_CSS
            + f'  </style></head><body>\n  <div class="hd">{_head(db)}<div class="t"><h1>월간 품질 현황 보고 ({m.replace("-", "년 ", 1)}월)</h1>\n'
            f'    <div class="s">{esc(S.get("company"))}{" · " + esc(S.get("dept")) if truthy(S.get("dept")) else ""} · 출력일 {db.today}</div></div>\n'
            f'  {SIGN}\n  <div class="kp">\n'
            f'    <div><span>불량 건수</span><b>{len(ds)}</b><span>전월 {len(pds)} / {dl(len(ds), len(pds))}</span></div>\n'
            f'    <div><span>불량 수량</span><b>{locale_num(q)}</b><span>전월 {locale_num(pq)} / {dl(q, pq)}</span></div>\n'
            f'    <div><span>실패비용(COPQ)</span><b>{won(cost)}원</b><span>회수 {won(rec)}원 ({js_round((rec / cost) * 100) if truthy(cost) else 0}%)</span></div>\n'
            f'    <div class="{"w" if opn else ""}"><span>미종결 NCR{now_tag}</span><b>{len(opn)}</b><span>당월 발행 {n_new} / 종결 {n_close}</span></div>\n'
            f'    <div class="{"r" if reply_late else ""}"><span>대책서 회신 지연{now_tag}</span><b>{len(reply_late)}</b><span>회신 기한 (8D {js_str(reply8d)}일 · 간이 {js_str(reply_s)}일) 기준</span></div>\n'
            f'    <div class="{"r" if ver_late else ""}"><span>유효성 검증 지연{now_tag}</span><b>{len(ver_late)}</b><span>승인 후 D+{_tpl(S, "verifyDays")}</span></div>\n'
            f'    <div class="{"w" if recs else ""}"><span>NCR 권고 미발행</span><b>{len(recs)}</b><span>최근 90일</span></div>\n'
            f'    <div><span>순손실 (COPQ−회수)</span><b>{won(cost - rec)}원</b><span>전월 {won(pcost - prec)}원</span></div>\n'
            '  </div>\n'
            '  <div class="sec"><h2>1. 특이사항 및 검토 의견</h2>\n'
            '    <div class="scr" style="color:#007A78;margin-bottom:4px">✎ 점선 칸은 인쇄 직전에 바로 고칠 수 있습니다. (이 창에서 고친 내용은 저장되지 않으니, 계속 남길 내용은 대시보드에서 입력하세요)</div><table class="memo">\n'
            f'    <tr><th style="width:17%">특이사항</th><td class="ed" contenteditable="true">{nl(rv.get("issues"))}</td></tr>\n'
            f'      <tr><th>검토 의견 · 향후 조치</th><td class="ed" contenteditable="true">{nl(rv.get("opinion"))}</td></tr></table>{sign}</div>\n'
            f'  <div class="sec"><h2>2. 주요 지표 (전월 대비)</h2><table><tr><th>항목</th><th class="n">{pm}</th><th class="n">{m}</th><th class="n">증감</th></tr>\n'
            f'    <tr><td>불량 건수</td><td class="n">{len(pds)}</td><td class="n">{len(ds)}</td><td class="n">{dl(len(ds), len(pds))}</td></tr>\n'
            f'    <tr><td>불량 수량</td><td class="n">{locale_num(pq)}</td>\n'
            f'      <td class="n">{locale_num(q)}</td><td class="n">{dl(q, pq)}</td></tr>\n'
            f'    <tr><td>실패비용 (원)</td><td class="n">{won(pcost)}</td><td class="n">{won(cost)}</td><td class="n">{dl(cost, pcost, won)}</td></tr>\n'
            f'    <tr><td>구상 회수 (원)</td><td class="n">{won(prec)}</td><td class="n">{won(rec)}</td><td class="n">{dl(rec, prec, won)}</td></tr>\n'
            f'    <tr><td>NCR 발행 / 종결</td><td class="n">{pn_new} / {pn_close}</td><td class="n">{n_new} / {n_close}</td><td class="n">-</td></tr></table></div>\n'
            '  <div class="sec"><h2>3. 추이 및 파레토</h2><div class="g">\n'
            f'    <div><h3>월별 불량 건수 (12개월)</h3>{ch.bar(lbl, [{"name": "건수", "values": [len(a) for a in by_m], "color": "#007A78"}], 200)}</div>\n'
            f'    <div><h3>월별 불량 수량 (12개월)</h3>{ch.bar(lbl, [{"name": "수량", "values": [_sum(a, "qty") for a in by_m], "color": "#5b8def"}], 200)}</div>\n'
            f'    <div><h3>협력사별 불량 수량 (귀책 무관 전체)</h3>{ch.pareto(sup, "개")}</div>\n'
            f'    <div><h3>불량유형별 건수</h3>{ch.pareto(typ, "건")}</div></div></div>\n'
            f'  <div class="sec"><h2>4. 협력사별 현황 ({m})</h2>{sec4}</div>\n'
            f'  <div class="sec"><h2>5. 주요 불량 (수량 상위)</h2>{sec5}</div>\n'
            f'  <div class="sec"><h2>6. 조치 필요 항목{now_tag}</h2>{sec6}</div>\n'
            + link_sections(db, m + "-01", m + "-31", now_tag) + '  </body></html>')
    return {"html": report_frame(html), "fname": f"품질현황보고_{m}.html", "margin_mm": 11}
