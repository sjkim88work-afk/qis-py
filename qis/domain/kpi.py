"""KPI (6단계-바) — v6.1 19a-kpi.js 의 계산 · 보기 · 엑셀.

- 자동 KPI 열 개 (KPI_AUTO): QIS 기록으로 계산. 달마다 {a, b} 를 내고, 분기 · 누적 · 연간은 그 기간의 a · b 를 더해 계산 (달별 비율의 평균이 아님).
- 직접 입력 KPI (settings.kpi.custom): 실적을 손으로 넣음 (월간이면 달마다, 분기면 분기마다). 연간 값은 합계 · 평균 · 마지막 값.
- KPI 마다 구분 · 가중치 · 주기 (월간 · 월간 · 누적 · 분기) · 숨김 (settings.kpi.meta), 연도별 목표 (settings.kpi.targets).
- 종합 점수 = Σ 가중치 × 달성률 (상한 100%). 가중치가 있는데 목표 · 실적이 없으면 0점으로 셈.
글 · 숫자 · 순서 · 그림 (SVG) · 엑셀은 v6.1 과 같음 (tests/test_kpi_golden.py).
이 모듈은 읽기만 함 — v6 kpiCfg 는 settings.kpi 의 모양을 고쳐 두지만 여기서는 고친 사본을 씀 (저장은 6단계-바2 의 추가 · 수정에서).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from . import xlsx as X
from .copq import cost_sum_in, is_ext, recv_of
from .dash import fmt_short
from .defect_list import cost_total, won
from .js import diff_days, js_round, js_str, locale_num, num, number, or_, s, truthy
from .model import Db
from .ncr_print import esc
from .ppm import share_of, sup_month_ppm
from .rules import ncr_close_date

KPI_DIR = {"down": "낮을수록 좋음", "up": "높을수록 좋음"}
KPI_AGG = {"sum": "합계", "avg": "평균", "last": "마지막 값"}
KPI_PER = {"m": "월간", "mc": "월간 · 누적", "q": "분기"}
KPI_GRP = ["고유업무", "전략과제"]
HELP = ("자동 KPI는 QIS에 넣은 불량 · NCR · 입고 · 정기검사 기록으로 계산합니다. 직접 입력 KPI는 실적을 손으로 넣습니다. "
        "KPI마다 \"수정\"에서 구분 · 가중치 · 주기 · 그 연도의 목표를 정하세요. 건수 · 금액처럼 합계로 모으는 KPI는 연간 목표를 "
        "달(12분의 1) · 분기(4분의 1)로 나눠 비교합니다.")
SCORE_TIP = "Σ 가중치 × 달성률 (달성률 상한 100%)"
NAN = float("nan")


def _obj(v) -> bool:
    return isinstance(v, dict)


def kpi_cfg(db: Db) -> dict:
    """v6 kpiCfg — settings.kpi 를 {targets, meta, custom, vals} 모양으로 (고친 사본 · 원본은 그대로)."""
    k = db.settings.get("kpi")
    k = dict(k) if _obj(k) else {}
    for n in ("targets", "meta", "vals"):
        if not _obj(k.get(n)):
            k[n] = {}
    if not isinstance(k.get("custom"), list):
        k["custom"] = []
    return k


def kpi_meta(cfg: dict, key) -> dict:
    m = cfg["meta"].get(key) if isinstance(key, str) else None
    m = m if _obj(m) else {}
    return {"group": m.get("group") if m.get("group") in KPI_GRP else "", "weight": num(m.get("weight")),
            "period": m.get("period") if m.get("period") in KPI_PER else "m", "hide": truthy(m.get("hide"))}


def _in_m(v, m: str) -> bool:
    return s(or_(v, "")).startswith(m)


def _sup_resp(d: dict) -> bool:
    return d.get("resp") in ("협력사", "공동")


def _days(a, b):
    try:
        return diff_days(a, b)
    except (TypeError, ValueError):
        return NAN


# ---- 자동 KPI (달마다 {a, b}) ----
def _ppm(db: Db, m: str) -> tuple:
    a = b = 0
    for sp in db.c["suppliers"]:
        r = sup_month_ppm(db, sp.get("id"), m)
        a = a + r["q"]
        b = b + r["rcv"]
    return a, b


def _sup_claim(db: Db, m: str) -> tuple:
    return sum(1 for d in db.defects if is_ext(d) and _sup_resp(d) and _in_m(d.get("date"), m)), 1


def _recovery(db: Db, m: str) -> tuple:
    a = b = 0
    for d in db.defects:
        if not _sup_resp(d) or not _in_m(d.get("date"), m):
            continue
        a = a + recv_of(d)
        b = b + cost_total(d) * share_of(d)
    return a, b


def _ncr8d(db: Db, m: str) -> tuple:
    t = db.today
    L = [n for n in db.ncrs if n.get("reqType") != "단순 통보" and _in_m(n.get("verifyDue"), m) and s(n.get("verifyDue")) <= t]

    def ok(n):
        c = ncr_close_date(n)
        return truthy(c) and s(c) <= s(n.get("verifyDue"))
    return sum(1 for n in L if ok(n)), len(L)


def _claim(db: Db, m: str) -> tuple:
    return sum(1 for d in db.defects if is_ext(d) and _in_m(d.get("date"), m)), 1


def _defect(db: Db, m: str) -> tuple:
    return sum(1 for d in db.defects if _in_m(d.get("date"), m)), 1


def _copq(db: Db, m: str) -> tuple:
    a = 0
    for d in db.defects:
        a = a + cost_sum_in(d, m)
    return a, 1


def _ncr_days(db: Db, m: str) -> tuple:
    a = b = 0
    for n in db.ncrs:
        c = ncr_close_date(n)
        if not _in_m(c, m) or not truthy(n.get("issueDate")):
            continue
        x = _days(n["issueDate"], c)
        a = a + (NAN if math.isnan(x) else max(0, x))
        b += 1
    return a, b


def _ncr_reply(db: Db, m: str) -> tuple:
    L = [n for n in db.ncrs if _in_m(n.get("replyDate"), m) and truthy(n.get("dueDate"))]
    return sum(1 for n in L if s(n["replyDate"]) <= s(n["dueDate"])), len(L)


def _insp_pass(db: Db, m: str) -> tuple:
    L = [r for r in db.c.get("inspections", []) if _in_m(r.get("date"), m)]
    return sum(1 for r in L if r.get("result") == "합격"), len(L)


def _auto(key, name, unit, dir_, kind, note, part, k=None) -> dict:
    return {"key": key, "name": name, "unit": unit, "dir": dir_, "kind": kind, "k": k, "note": note, "part": part}


KPI_AUTO = [
    _auto("ppm", "협력사 입고불량 PPM", "PPM", "down", "ratio", "협력사 · 공동 귀책 불량수량 ÷ 입고수량 (협력사 품질과 같은 기준)", _ppm, 1e6),
    _auto("supClaim", "협력사 귀책 고객 클레임", "건", "down", "sum",
          "발생처가 고객이고 귀책이 협력사 · 공동인 불량의 건수 (불량 발생일 기준 · 귀책 미정은 뺌)", _sup_claim),
    _auto("recovery", "협력사 귀책 비용 회수율", "%", "up", "ratio",
          "그 기간에 발생한 협력사 · 공동 귀책 불량의 회수액 ÷ 협력사 몫 비용 (공동 귀책은 분담 비율만큼). 불량 발생일 기준", _recovery, 100),
    _auto("ncr8d", "8D 기한 내 종결률", "%", "up", "ratio",
          "검증 기한이 그 기간에 든 NCR 중 기한 안에 종결한 비율 (오늘 이후의 기한은 뺌 · 단순 통보는 뺌)", _ncr8d, 100),
    _auto("claim", "고객 클레임 (전체)", "건", "down", "sum", "발생처가 고객인 모든 불량의 건수 (불량 발생일 기준)", _claim),
    _auto("defect", "불량 발생", "건", "down", "sum", "모든 발생처의 불량 건수 (불량 발생일 기준)", _defect),
    _auto("copq", "실패비용", "원", "down", "sum", "불량 비용의 합계 (비용 발생일 기준 — COPQ 화면과 같음)", _copq),
    _auto("ncrDays", "NCR 평균 종결 일수", "일", "down", "ratio", "그 기간에 종결한 NCR 의 발행일부터 종결일까지의 평균 일수", _ncr_days, 1),
    _auto("ncrReply", "대책서 기한 내 회신율", "%", "up", "ratio", "그 기간에 회신받은 NCR 대책서 중 회신 기한 안에 받은 비율", _ncr_reply, 100),
    _auto("inspPass", "정기검사 합격률", "%", "up", "ratio", "그 기간에 한 정기검사 중 합격한 비율", _insp_pass, 100),
]
AUTO_KEYS = [k["key"] for k in KPI_AUTO]


def kpi_num(v):
    """v6 kpiNum — 빈 값 · 숫자가 아니면 None."""
    if v == "" or v is None:
        return None
    x = number(v)
    if x is None or not math.isfinite(x):
        return None
    return x


def kpi_aggr(xs: list, agg: str):
    g = [x for x in xs if x is not None]
    if not g:
        return None
    if agg == "avg":
        a = 0
        for x in g:
            a = a + x
        return a / len(g)
    if agg == "last":
        return g[-1]
    a = 0
    for x in g:
        a = a + x
    return a


def _months(y) -> list[str]:
    return [f"{y}-{i + 1:02d}" for i in range(12)]


def _bad(x) -> bool:
    return isinstance(x, float) and math.isnan(x)


def kpi_row(db: Db, cfg: dict, src: dict, y: str) -> dict:
    """v6 kpiRow — months(12) · cum(12) · quarters(4) · year · target. 아직 안 온 달 · 분기는 None."""
    cur = db.today[:7]
    ms = _months(y)
    r = {**src, **kpi_meta(cfg, src["key"])}
    if src["auto"]:
        p = [None if m > cur else src["part"](db, m) for m in ms]

        def val(A, B):
            if src["kind"] == "sum":
                return A
            return (A / B) * src["k"] if truthy(B) and not _bad(B) else None

        def over(L):
            g = [x for x in L if x is not None]
            if not g:
                return None
            A = B = 0
            for x in g:
                A = A + x[0]
            for x in g:
                B = B + x[1]
            return val(A, B)
        r["months"] = [val(*x) if x is not None else None for x in p]
        r["cum"] = [over(p[:i + 1]) if x is not None else None for i, x in enumerate(p)]
        r["quarters"] = [over(p[q * 3:q * 3 + 3]) for q in range(4)]
        r["year"] = over(p)
    else:
        v = cfg["vals"].get(src["key"]) if isinstance(src["key"], str) else None
        v = v if _obj(v) else {}
        if r["period"] == "q":
            r["quarters"] = [kpi_num(v.get(f"{y}-Q{q}")) for q in range(1, 5)]
            r["months"] = [None] * 12
            r["cum"] = [None] * 12
        else:
            r["months"] = [kpi_num(v.get(m)) for m in ms]
            r["cum"] = [None if x is None else kpi_aggr(r["months"][:i + 1], src["agg"]) for i, x in enumerate(r["months"])]
            r["quarters"] = [kpi_aggr(r["months"][q * 3:q * 3 + 3], src["agg"]) for q in range(4)]
        r["year"] = kpi_aggr(r["quarters"] if r["period"] == "q" else r["months"], src["agg"])
    t = cfg["targets"].get(y)
    r["target"] = kpi_num(t.get(src["key"]) if _obj(t) and isinstance(src["key"], str) else None)
    return r


def custom_src(c) -> dict:
    c = c if _obj(c) else {}
    return {"key": c.get("id"), "name": c.get("name"), "unit": c.get("unit") if truthy(c.get("unit")) else "",
            "dir": "up" if c.get("dir") == "up" else "down", "agg": c.get("agg") if c.get("agg") in KPI_AGG else "sum", "auto": False,
            "kind": None, "note": None}


def kpi_rows(db: Db, y: str, cfg: dict | None = None) -> list[dict]:
    """v6 kpiRows — 자동 KPI · 직접 입력 KPI, 구분 (고유업무 → 전략과제 → 없음) 순 (같은 구분은 원래 순서)."""
    cfg = cfg or kpi_cfg(db)
    srcs = [{**K, "auto": True, "agg": None} for K in KPI_AUTO] + [custom_src(c) for c in cfg["custom"]]
    rows = [kpi_row(db, cfg, x, y) for x in srcs]

    def go(r):
        return KPI_GRP.index(r["group"]) if r["group"] else 9
    return [r for _, r in sorted(enumerate(rows), key=lambda x: (go(x[1]), x[0]))]


# ---- 목표 · 달성 ----
def sum_like(r: dict) -> bool:
    return r["kind"] == "sum" if r["auto"] else r["agg"] == "sum"


def kpi_tgt(r: dict, part: float):
    if r["target"] is None:
        return None
    return r["target"] * part if sum_like(r) else r["target"]


def kpi_hit_v(r: dict, v, t) -> str:
    if t is None or v is None:
        return ""
    return "ok" if (v >= t if r["dir"] == "up" else v <= t) else "bad"


def kpi_hit(r: dict, v) -> str:
    return kpi_hit_v(r, v, r["target"])


def kpi_rate(r: dict):
    """연간 달성률 (0~1, 상한 1). 낮을수록 좋은 KPI 는 목표 ÷ 실적."""
    v, t = r["year"], r["target"]
    if v is None or t is None:
        return None
    if _bad(v):
        return NAN
    if r["dir"] == "up":
        return 1 if t <= 0 else max(0, min(1, v / t))
    if v <= t:
        return 1
    return 1 if v <= 0 else max(0, min(1, t / v))


def _to_fixed(v, d: int) -> str:
    return f"{Decimal(v).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP):f}"


def kpi_fmt(r: dict, v) -> str:
    """v6 kpiFmt — 원은 won, % 와 100 미만 소수는 소수 한 자리, 나머지는 정수 (천 단위 쉼표)."""
    if v is None:
        return "-"
    if r["unit"] == "원":
        return won(v)
    if _bad(v):
        return "NaN"
    d = 1 if r["unit"] == "%" or (abs(v) < 100 and math.fmod(v, 1)) else 0
    t = _to_fixed(v, d)
    if Decimal(t) == 0:
        return "-0" if t.startswith("-") else "0"
    return locale_num(t)


def pct(x) -> str:
    if x is None:
        return "-"
    if _bad(x):
        return "NaN%"
    return js_str(js_round(x * 1000) / 10) + "%"


_Y4 = re.compile(r"^[0-9]{4}\Z")
_YM = re.compile(r"^[0-9]{4}-")


def kpi_years(db: Db, cfg: dict | None = None) -> list[str]:
    """올해 · 목표가 있는 해 · 실적이 있는 해 · 불량이 있는 해 (최근 해부터)."""
    cfg = cfg or kpi_cfg(db)
    out = {db.today[:4]}
    out.update(y for y in cfg["targets"] if _Y4.match(y))
    for v in cfg["vals"].values():
        if _obj(v):
            out.update(m[:4] for m in v if _YM.match(m))
    for d in db.defects:
        if truthy(d.get("date")):
            out.add(s(d["date"])[:4])
    return sorted(out, reverse=True)


@dataclass
class Score:
    W: list
    wsum: float
    pts: float
    miss: list


def kpi_score(rows: list[dict]) -> Score:
    W = [r for r in rows if r["weight"] > 0]
    wsum = pts = 0
    for r in W:
        wsum = wsum + r["weight"]
    for r in W:
        rt = kpi_rate(r)
        pts = pts + r["weight"] * (rt if truthy(rt) else 0)
    return Score(W, wsum, pts, [r for r in W if kpi_rate(r) is None])


# ---- 화면 한 벌 (v6 renderKpi) ----
def _r1(x) -> str:
    """Math.round(x * 10) / 10 — NaN 이면 'NaN' (발행일이 날짜가 아닌 NCR 의 평균 종결 일수)."""
    if _bad(x):
        return "NaN"
    return js_str(js_round(x * 10) / 10)


def _fs(v) -> str:
    """fmtShort — NaN 이면 'NaN' (v6 은 Math.round(NaN).toLocaleString())."""
    return "NaN" if _bad(v) else fmt_short(v)


def score_tile(S: Score) -> dict | None:
    if not S.W:
        return None
    cls = "warn" if S.miss else "ok" if S.pts >= S.wsum else ""
    red = f"가중치 합 {js_str(S.wsum)}%" if S.wsum != 100 else ""
    sub = (red or "가중치 합 100%") + (f" · 목표 · 실적 없음 {len(S.miss)}개 (0점)" if S.miss else "")
    return {"cls": cls, "l": "종합 점수", "v": f"{_r1(S.pts)} / {js_str(S.wsum)}", "s": sub, "red": red, "title": SCORE_TIP, "key": None}


def tile(r: dict, sel_key) -> dict:
    rt = kpi_rate(r)
    return {"cls": kpi_hit(r, r["year"]), "on": r["key"] == sel_key, "l": _name(r) + (f" {js_str(r['weight'])}%" if r["weight"] else ""),
            "name": _name(r), "weight": f"{js_str(r['weight'])}%" if r["weight"] else "",
            "v": kpi_fmt(r, r["year"]) + " " + r["unit"], "num": kpi_fmt(r, r["year"]), "unit": r["unit"],
            "s": "목표 없음" if r["target"] is None else f"목표 {kpi_fmt(r, r['target'])} {r['unit']} · 달성률 {pct(rt)}",
            "title": r["note"] or "", "key": r["key"]}


def _name(r: dict) -> str:
    return "" if r["name"] is None else js_str(r["name"])


def table_row(r: dict) -> dict:
    """실적 표 한 줄 — 칸마다 글 · 판정 (ok · bad · '') · 누계 (월간 · 누적)."""
    if r["period"] == "q":
        cells = [{"v": "" if v is None else kpi_fmt(r, v), "hit": kpi_hit_v(r, v, kpi_tgt(r, 1 / 4)), "span": 3, "cum": None} for v in r["quarters"]]
    else:
        cells = []
        for i, v in enumerate(r["months"]):
            c = r["cum"][i]
            cum = None
            if r["period"] == "mc" and c is not None:
                cum = {"t": "누계 " + kpi_fmt(r, c), "hit": kpi_hit_v(r, c, kpi_tgt(r, (i + 1) / 12))}
            cells.append({"v": "" if v is None else kpi_fmt(r, v), "hit": kpi_hit_v(r, v, kpi_tgt(r, 1 / 12)), "span": 1, "cum": cum})
    rt = kpi_rate(r)
    return {"key": r["key"], "group": r["group"], "name": _name(r), "custom": not r["auto"],
            "tip": KPI_DIR[r["dir"]] + (" · " + r["note"] if r["note"] else ""), "weight": f"{js_str(r['weight'])}%" if r["weight"] else "",
            "period": KPI_PER[r["period"]], "unit": r["unit"], "target": "" if r["target"] is None else kpi_fmt(r, r["target"]), "cells": cells,
            "year": kpi_fmt(r, r["year"]), "rate": "" if rt is None else pct(rt), "rate_ok": rt is not None and rt >= 1,
            "pts": _r1(r["weight"] * rt) if truthy(r["weight"]) and rt is not None else ""}


def view(db: Db, y: str | None, sel) -> dict:
    """v6 renderKpi — 연도 · 안내 · 숨긴 KPI · 종합 점수 · 칸 · 고른 KPI · 표. y 가 None 이면 올해."""
    y = y or db.today[:4]
    cfg = kpi_cfg(db)
    rows_all = kpi_rows(db, y, cfg)
    rows = [r for r in rows_all if not r["hide"]]
    hid = [r for r in rows_all if r["hide"]]
    sr = next((r for r in rows if r["key"] == sel), rows[0] if rows else None)
    S = kpi_score(rows)
    groups: dict = {}
    for r in rows:
        groups[r["group"]] = groups.get(r["group"], 0) + 1
    trs, last = [], None
    for r in rows:
        t = table_row(r)
        t["span"] = groups[r["group"]] if r["group"] != last else 0
        last = r["group"]
        t["sel"] = r["key"] == sel
        trs.append(t)
    ys = kpi_years(db, cfg)
    return {"y": y, "years": ys, "year_ix": ys.index(y) if y in ys else 0, "preset": not S.W, "hid": [(_name(r), r["key"]) for r in hid], "h3": f"{y} 달성 현황",
            "score": score_tile(S), "tiles": [tile(r, sr["key"] if sr else None) for r in rows],
            "sel": sr["key"] if sr else None, "row": sr,
            "chart": {"h3": f"{_name(sr)} — {KPI_PER[sr['period']]} 추이", "note": sr["note"] or ""} if sr else None, "trs": trs}


# ---- 추이 그림 (v6 kpiChart) ----
def kpi_chart_svg(r: dict, W=620) -> str:
    """막대 (기간 목표 달성 = 초록 · 미달 = 빨강 · 목표 없음 = 기본색) + 목표 점선 + (월간 · 누적이고 합계가 아니면) 누계 선."""
    J = js_str
    q = r["period"] == "q"
    labels = ["1분기", "2분기", "3분기", "4분기"] if q else [f"{i + 1}월" for i in range(12)]
    vals = r["quarters"] if q else r["months"]
    tg = kpi_tgt(r, 1 / 4 if q else 1 / 12)
    cum = r["cum"] if r["period"] == "mc" else None
    H, pl, pr, pt, pb = 230, 58, 10, 20, 34
    n = len(labels)
    mx = _jmax([1e-9] + [or_(v, 0) for v in vals] + [or_(v, 0) for v in (cum or [])] + [or_(tg, 0)]) * 1.1     # JS v || 0 (NaN 도 0)
    gw = (W - pl - pr) / n
    bw = min(60 if q else 34, gw - 8)

    def Y(v):
        return pt + (H - pt - pb) * (1 - v / mx)

    def lab(v):
        return _fs(v) if r["unit"] == "원" else kpi_fmt(r, v)
    g = []
    for i in range(5):
        v = (mx * i) / 4
        g.append(f'<line x1="{pl}" x2="{J(W - pr)}" y1="{J(Y(v))}" y2="{J(Y(v))}" stroke="#e6ebef"/><text x="{pl - 6}" y="{J(Y(v) + 4)}" '
                 f'text-anchor="end" font-size="11.5" fill="#5b6875">{_fs(v)}</text>')
    for i, v in enumerate(vals):
        cx = pl + gw * i + gw / 2
        h = kpi_hit_v(r, v, tg)
        c = "#1a8f5a" if h == "ok" else "#c0392b" if h == "bad" else "#007A78"
        if v is not None:
            g.append(f'<rect x="{J(cx - bw / 2)}" y="{J(Y(v))}" width="{J(bw)}" height="{J(_jmax([0, H - pb - Y(v)]))}" fill="{c}" rx="2">'
                     f'<title>{labels[i]}: {kpi_fmt(r, v)} {esc(r["unit"])}</title></rect>')
            g.append(f'<text x="{J(cx)}" y="{J(Y(v) - 4)}" text-anchor="middle" font-size="11" fill="#16202a">{lab(v)}</text>')
        g.append(f'<text x="{J(cx)}" y="{H - pb + 14}" text-anchor="middle" font-size="11.5" fill="#5b6875">{labels[i]}</text>')
    if cum and sum_like(r) is False:
        pts = [f"{J(pl + gw * i + gw / 2)},{J(Y(v))}" for i, v in enumerate(cum) if v is not None]
        if pts:
            g.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="#34495e" stroke-width="2"/>')
            g.append("".join(f'<circle cx="{p.split(",")[0]}" cy="{p.split(",")[1]}" r="3" fill="#34495e"/>' for p in pts))
            g.append(f'<text x="{pl + 4}" y="{pt - 6}" font-size="11.5" fill="#34495e">— 누계</text>')
    if tg is not None:
        ty = Y(tg)
        g.append(f'<line x1="{pl}" x2="{J(W - pr)}" y1="{J(ty)}" y2="{J(ty)}" stroke="#d68910" stroke-width="1.5" stroke-dasharray="6 4"/>')
        g.append(f'<text x="{J(W - pr)}" y="{J(ty - 5)}" text-anchor="end" font-size="11.5" fill="#b9770e">'
                 f'{("분기 목표" if q else "월 목표") if sum_like(r) else "목표"} {kpi_fmt(r, tg)}</text>')
    return f'<svg viewBox="0 0 {J(W)} {H}" width="{J(W)}" height="{H}">{"".join(g)}</svg>'


def _jmax(xs: list):
    """Math.max — NaN 이 하나라도 있으면 NaN."""
    if any(_bad(x) for x in xs):
        return NAN
    return max(xs)


# ---- 엑셀 (v6 exportKpiCSV) ----
def _raw(v):
    if v is None:
        return ""
    if _bad(v):
        return NAN
    x = js_round(v * 100) / 100
    return int(x) if x == int(x) else x


def export_kpi(db: Db, y: str | None) -> tuple[str, bytes]:
    y = y or db.today[:4]
    rows = [r for r in kpi_rows(db, y) if not r["hide"]]
    head = (["구분", "KPI", "계산", "단위", "방향", "주기", "가중치(%)", "연간 목표"] + [f"{i + 1}월" for i in range(12)]
            + [f"{i + 1}월 누계" for i in range(12)] + ["1분기", "2분기", "3분기", "4분기", "연간", "달성률(%)", "점수"])
    out = [head]
    for r in rows:
        rt = kpi_rate(r)
        out.append([r["group"], r["name"], "자동" if r["auto"] else "직접 입력", r["unit"], KPI_DIR[r["dir"]], KPI_PER[r["period"]],
                    r["weight"] if truthy(r["weight"]) else "", _raw(r["target"]), *map(_raw, r["months"]), *map(_raw, r["cum"]),
                    *map(_raw, r["quarters"]), _raw(r["year"]), "" if rt is None else _raw(rt * 100),
                    _raw(r["weight"] * rt) if truthy(r["weight"]) and rt is not None else ""])
    return X.download_xlsx(f"KPI_{y}.csv", out)

