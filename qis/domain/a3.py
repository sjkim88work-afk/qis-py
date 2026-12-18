"""A3 보고서 (경영진 보고용 한 장) · 진행 현황 이력 출력 — v6.1 (qis-desktop 6fe15b7) 28-a3-report.js a3Ctx · a3Report,
03-judgement.js a3Ready, 13-progress.js progHistHTML · progPrint 가 만드는 HTML 을 글자 그대로 만든다.

A3: 불량 · NCR · RCA 중 어디서 열어도 연결된 기록을 모아 한 장 (A3 가로) — 1 배경 · 2 현상 · 3 목표 · 4 원인 | 5 대책 · 6 효과 · 7 표준화 · 비용 · 경과.
이력 출력: v6 은 진행 현황 화면을 인쇄 CSS (body.pgprint — 목록 · 조건 줄을 뺌) 로 인쇄한다. 여기서는 같은 전체 이력 HTML (progHistHTML) 을
v6 화면 CSS 와 함께 한 문서로 만든다.
결과가 v6.1 과 같은지는 tests/test_a3_golden.py. PDF 로 바꾸는 일은 화면 쪽 (qis/ui/report_pdf.py).
"""
from __future__ import annotations

import json
import re
from decimal import ROUND_HALF_UP, Decimal

from . import contain as K
from . import progress as P
from . import rules as R
from .cost import outstanding
from .dash_report import _tpl, _u16, _u16_slice, js_entries
from .defect_list import cost_total, won
from .js import has, js_str, js_trim, locale_num, num, or_, truthy
from .logs import case_entries
from .model import Db
from .ncr_form import latest_eval, lot_of
from .ncr_print import REPORT_CLOSE, esc, nl
from .ppm import last_months
from .prog import Hist, hist, prog_bundle, prog_events, prog_name
from .dash_report import prog_kind

A3_MARGIN_MM = 9            # @page{size:A3 landscape;margin:9mm}
HIST_MARGIN_MM = 10         # v6 화면 CSS 의 @page{size:A4;margin:10mm}
ICA_STD = [("fmea", "FMEA"), ("cp", "관리계획서(CP)"), ("ws", "작업표준"), ("insp", "검사기준")]
NO_DEF = "보고서로 만들 불량 기록이 없습니다"
CLIP = ('<svg aria-hidden="true" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
        'stroke-linejoin="round"><path d="M21 11.5l-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l8.6-8.6a3.7 3.7 0 0 1 5.2 5.2l-8.5 8.5a1.8 1.8 0 0 1-2.6-2.6l7.8-7.8"/></svg>')


def _o(v) -> str:
    """`${v || ''}` 의 글."""
    return js_str(v) if truthy(v) else ""


def _t(o: dict | None, k: str) -> str:
    return "undefined" if o is None else _tpl(o, k)


def _T(*a) -> str:
    """v6 T(...): String(x || '').trim() 중 빈 것 빼고 줄바꿈으로."""
    return "\n".join(x for x in (js_trim(_o(v)) for v in a) if x)


def _fixed2(x: float) -> str:
    """Number.prototype.toFixed(2)."""
    return str(Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _num_s(x) -> str:
    return js_str(x)


# ---- 출력할 수 있는지 (v6 a3Ready) ----
def a3_ready(db: Db, B: dict) -> str:
    """'' = 출력 가능, 아니면 이유. 건이 종결된 뒤에만 (가장 위의 기록 기준: RCA → NCR → 불량)."""
    if B["rca"]:
        return "" if B["rca"].get("Status") == "종결" else "RCA 종결 뒤에 출력할 수 있습니다"
    if B["ncr"]:
        if R.ncr_status(B["ncr"]) != "종결":
            return "NCR 종결 뒤에 출력할 수 있습니다"
        return "" if all(R.is_done(db, d) for d in B["defs"]) else "연결된 불량의 처리가 끝난 뒤에 출력할 수 있습니다"
    return "" if B["defs"] and all(R.is_done(db, d) for d in B["defs"]) else "불량 처리가 완료된 뒤에 출력할 수 있습니다"


def a3_kind(kind: str) -> str:
    """진행 현황의 종류 → a3Report 의 종류 (rca → case)."""
    return "case" if kind == "rca" else kind


# ---- 모으기 (v6 a3Ctx) ----
def _case(db: Db, cid):
    return next((x for x in db.c["cases"] if x.get("id") == cid), None)


def _def(db: Db, i):
    return next((x for x in db.defects if x.get("id") == i), None)


def a3_ctx(db: Db, kind: str, rid) -> dict:
    ds: list[dict] = []
    n = c = None
    if kind == "case":
        c = _case(db, rid)
        ds = [d for d in (_def(db, i) for i in ((c or {}).get("DefectIds") or [])) if d] if c and c.get("DefectIds") else []
        n = next((x for x in db.ncrs if x.get("id") == c["NcrId"]), None) if c and truthy(c.get("NcrId")) else None
    elif kind == "ncr":
        n = next((x for x in db.ncrs if x.get("id") == rid), None)
        ds = [d for d in (_def(db, i) for i in (n.get("defectIds") or [])) if d] if n and n.get("defectIds") else []
    else:
        d = _def(db, rid)
        if d:
            ds = [d]
        n = next((x for x in db.ncrs if x.get("id") == d["ncrId"]), None) if d and truthy(d.get("ncrId")) else None
    if not c:
        cid = (n.get("caseId") if n and truthy(n.get("caseId")) else None) or next((d["caseId"] for d in ds if truthy(d.get("caseId"))), None)
        c = _case(db, cid) if truthy(cid) else None
    if not n and c and truthy(c.get("NcrId")):
        n = next((x for x in db.ncrs if x.get("id") == c["NcrId"]), None)
    if c:
        for i in c.get("DefectIds") or []:
            if not any(d.get("id") == i for d in ds):
                d = _def(db, i)
                if d:
                    ds.append(d)
    ds = sorted(ds, key=lambda d: js_str(or_(d.get("date"), "")))
    return {"ds": ds, "n": n, "c": c, "d": ds[0] if ds else None}


# ---- A3 보고서 (v6 a3Report) ----
def a3_html(db: Db, kind: str, rid, photos) -> dict:
    """돌려줌: {html, fname, toast, margin_mm}. 만들 것이 없으면 html None · toast."""
    X = a3_ctx(db, kind, rid)
    ds, n, c, d = X["ds"], X["n"], X["c"], X["d"]
    S = db.settings
    if not d and not c:
        return {"html": None, "fname": None, "toast": NO_DEF, "margin_mm": A3_MARGIN_MM}
    today = db.today
    qty = 0
    for x in ds:
        qty = qty + num(x.get("qty"))
    fgq = cost = os_ = recv = req = 0
    for x in ds:
        fgq = fgq + num(x.get("fgQty"))
    for x in ds:
        cost = cost + cost_total(x)
    for x in ds:
        os_ = os_ + outstanding(x)
    for x in ds:
        recv = recv + num((x.get("claim") or {}).get("recvAmt") if truthy(x.get("claim")) else x.get("claim"))
    for x in ds:
        req = req + num((x.get("claim") or {}).get("reqAmt") if truthy(x.get("claim")) else x.get("claim"))
    svs = [R.sev_of(db, x) for x in ds]
    sev = sorted(svs, key=lambda v: ("ABC".find(v["grade"]), -v["score"]))[0] if svs else None
    sup = P.sup_name(db, or_(d.get("supplierId") if d else None, n.get("supplierId") if n else None, c.get("SupplierId") if c else None)) or ""
    iv = (d.get("inv") if d and truthy(d.get("inv")) else None) or {}
    ic = (d.get("ica") if d and truthy(d.get("ica")) else None) or {}
    le = latest_eval(db, n) if n else None
    resp = js_str(or_(d.get("resp"), "미정")) if d else ""
    if c:
        st = f"RCA {_t(c, 'CaseNo')} · {_t(c, 'Stage')} · {_t(c, 'Status')}"
    elif n:
        st = f"{_t(n, 'no')} · {R.ncr_status(n)}"
    else:
        st = R.def_stage(db, d)["label"] if d else ""
    title = or_(c.get("Title") if c else None, n.get("title") if n else None,
                f"{_o(d.get('type'))} — {_o(or_(d.get('fgName'), d.get('partName'), d.get('partNo'), ''))}" if d else "")
    # 1 배경
    bg = _T(
        d and (f"{_t(d, 'date')} {_o(d.get('source'))}에서 발견"
               + (f" — 완성품 {' '.join(js_str(v) for v in (d.get('fgNo'), d.get('fgName')) if truthy(v))}"
                  + (f" {locale_num(fgq)}대 영향" if fgq else "") if truthy(d.get("fgNo")) or truthy(d.get("fgName")) else "")),
        f"고객사 {js_str(c['Customer'])}" + (" · 클레임 " + js_str(c["CustomerClaimNo"]) if truthy(c.get("CustomerClaimNo")) else "")
        if c and truthy(c.get("Customer")) else "",
        (f"심각도 {sev['grade']} ({_num_s(sev['score'])}점" + (" · " + ", ".join(sev["forced"]) if sev.get("forced") else "") + ")"
         + (f" · {js_str(c['Tier'])}" if c and truthy(c.get("Tier")) else "")) if sev else "",
        f"동일 문제 {len(ds)}건 ({_t(ds[0], 'date')} ~ {_t(ds[-1], 'date')})" if len(ds) > 1 else "",
        (f"실패비용 {won(cost)}원" + (f" · 구상 미회수 {won(os_)}원" if os_ else "")) if cost else "",
    )
    # 2 현상
    ct = K.def_contain_text(db, d) if d else ""
    cz_ct = K.ct_sum_text(K.cz_ct_all(db, c)) if c else ""
    descs = " / ".join([js_str(x["desc"]) for x in ds if truthy(x.get("desc"))][:2])
    cur = _T(
        d and (f"불량: {_o(d.get('type'))} {locale_num(qty)}개"
               + (f" / 로트 {locale_num(num(d['inspQty']))}개 ({_fixed2((qty / num(d['inspQty'])) * 100)}%)" if truthy(d.get("inspQty")) else "")),
        d and (f"부품: {js_str(or_(d.get('partNo'), '(조사 중)'))} {_o(d.get('partName'))}" + (" · " + sup if sup else "")
               + (" · LOT " + js_str(lot_of(d)) if truthy(lot_of(d)) else "")),
        descs or (c.get("Description") if c and truthy(c.get("Description")) else "") or "",
        _T(
            d and ct and f"임시조치: {ct.replace(chr(10), ' / ')}",
            f"격리: {cz_ct}" if c and cz_ct else "",
            f"처리: {js_str(d['disposition'])}" if d and truthy(d.get("disposition")) else "",
        ),
    )
    # 3 목표
    vdue = or_(c.get("VerifyEnd") if c else None, n.get("verifyDue") if n else None, ic.get("verifyDue"), "")
    goal = _T(
        "동일 불량 재발 0건" + (f" (검증 기한 {js_str(vdue)})" if truthy(vdue) else ""),
        f"불량률 {js_str(c['RateBefore'])} → {js_str(c['RateAfter']) if has(c.get('RateAfter')) else '목표 0'}" if c and has(c.get("RateBefore")) else "",
        "고객 유출 0건 · 재고 전량 선별 완료",
    )
    # 4 원인
    occ = or_(c.get("CauseOccur") if c else None, n.get("d4") if n else None, ic.get("d4"), iv.get("rca"), "")
    esc2 = or_(c.get("CauseEscape") if c else None, "")
    sys_ = or_(c.get("CauseSystem") if c else None, "")
    why = next((a for a in (c.get("Analyses") or []) if a.get("tool") == "5why"), None) if c else None
    why_txt = ""
    if why:
        parts = ["발생: " + " → ".join(js_str(x) for x in why["occ"] if has(x)),
                 ("유출: " + " → ".join(js_str(x) for x in why["esc"] if has(x))) if any(has(x) for x in why["esc"]) else ""]
        why_txt = "\n".join(x for x in parts if _u16(x) > 4)
    far = ""
    if truthy(iv.get("farReq")):
        far = f"FAR: 요청 {js_str(iv['farReq'])}" + (f" · 회신 {js_str(iv['farRecv'])}" if truthy(iv.get("farRecv")) else " · 회신 대기") \
            + (" — " + js_str(iv["farResult"]) if truthy(iv.get("farResult")) else "")
    elif n and truthy(n.get("far")) and truthy(n["far"].get("reqDate")):
        f_ = n["far"]
        far = f"FAR: 요청 {js_str(f_['reqDate'])}" + (" · 회신 " + js_str(f_["replyDate"]) if truthy(f_.get("replyDate")) else "") \
            + (" — " + js_str(f_["summary"]) if truthy(f_.get("summary")) else "")
    resp_txt = _T(
        f"귀책: {resp}" + (f" (판정 {_o(iv.get('verdictDate'))}" + (" — " + js_str(iv["basis"]) if truthy(iv.get("basis")) else "") + ")"
                         if truthy(iv.get("verdict")) else "")
        + (f" · 협력사 {js_str(iv['share'])}%" if resp == "공동" and has(iv.get("share")) else ""),
        far,
        f"분석 도구: {', '.join(js_str(x) for x in c['AnalysisTools'])}" if c and (c.get("AnalysisTools") or []) else "",
    )
    # 5 대책
    acts = []
    if c:
        for a in P.cz_acts(db, c):
            if a.get("ActionStatus") != "취소":
                acts.append({"t": a.get("Title"), "k": a.get("Category"), "o": or_(a.get("Assignee"), a.get("ExternalOwner")), "due": a.get("DueDate"),
                             "done": a.get("DoneDate"), "st": a.get("ActionStatus")})
    if n and (truthy(n.get("d5")) or truthy(n.get("d6"))):
        acts.append({"t": _T(n.get("d5"), n.get("d6")).replace("\n", " / "), "k": "협력사 대책", "o": sup, "due": n.get("dueDate"),
                     "done": or_(n.get("approvedDate"), ""), "st": "승인" if n.get("validity") == "적정" else R.ncr_status(n)})
    if not c and (truthy(ic.get("d5")) or truthy(ic.get("d6"))):
        acts.append({"t": _T(ic.get("d5"), ic.get("d6")).replace("\n", " / "), "k": f"사내 대책 ({R.ica_level(db, d)})", "o": d.get("owner"),
                     "due": ic.get("due"), "done": ic.get("doneDate"), "st": "완료" if truthy(ic.get("doneDate")) else "진행"})
    if c and truthy(c.get("PokaYoke")):
        acts.append({"t": f"실수방지: {js_str(c['PokaYoke'])}" + (" · " + js_str(c["PokaYokeType"]) if truthy(c.get("PokaYokeType")) else "")
                     + (" — " + js_str(c["PokaYokeReason"]) if truthy(c.get("PokaYokeReason")) else ""),
                     "k": "실수방지", "o": "", "due": "", "done": "", "st": c["PokaYoke"]})
    # 6 효과 확인
    vi = R.verify_info(db, n) if n else (R.ica_verify(db, d) if d else None)
    if n and truthy(n.get("verifyDate")):
        ncr_v = f"NCR 유효성 검증 {js_str(n['verifyDate'])} — {_o(n.get('verifyResult'))}"
    elif n and n.get("reqType") == "단순 통보":
        ncr_v = f"NCR 단순 통보 {_o(n.get('notifyDate'))} — 유효성 검증 대상 아님" if R.ncr_notified(n) else ""
    elif n:
        ncr_v = f"NCR 유효성 검증 기한 {js_str(or_(n.get('verifyDue'), '-'))}" + (" · " + js_str(vi["label"]) if vi else "")
    else:
        ncr_v = ""
    if not c and truthy(ic.get("verifyDate")):
        ica_v = f"사내 대책 검증 {js_str(ic['verifyDate'])} — {_o(ic.get('verifyResult'))}"
    elif not c and truthy(ic.get("verifyDue")):
        ica_v = f"사내 대책 검증 기한 {js_str(ic['verifyDue'])}"
    else:
        ica_v = ""
    le_t = ""
    if le:
        sc = le.get("score") if le.get("score") is not None else R.eval_score(le)
        le_t = f"협력사 대책서 평가 {js_str(sc)}점 {js_str(or_(le.get('verdict'), R.eval_verdict(db, le)))}"
    eff = _T(
        f"검증 기간 {_o(c.get('VerifyStart'))} ~ {_o(c.get('VerifyEnd'))}" if c and (truthy(c.get("VerifyStart")) or truthy(c.get("VerifyEnd"))) else "",
        f"불량률 개선 전 {js_str(c['RateBefore'])} → 후 {js_str(c['RateAfter']) if has(c.get('RateAfter')) else '-'}" if c and has(c.get("RateBefore")) else "",
        f"재발: {js_str(c['Recurred'])}" if c and truthy(c.get("Recurred")) else "",
        f"판정: {js_str(c['VerifyResult'])}" if c and truthy(c.get("VerifyResult")) and c.get("VerifyResult") != "미검증" else "",
        ncr_v, ica_v, le_t,
    ) or "검증 전"
    # 7 표준화 · 후속
    std = ic.get("std") if truthy(ic.get("std")) else None
    std_ica = [lab for k, lab in ICA_STD if truthy(std.get(k))] if std else []
    fol = _T(
        (f"공정 FMEA: {js_str(or_(c.get('FMEAUpdate'), '미판정'))}" + (f" ({js_str(c['FMEARev'])})" if truthy(c.get("FMEARev")) else "")
         + f" · 관리계획서: {js_str(or_(c.get('CPUpdate'), '미판정'))}" + (f" ({js_str(c['CPRev'])})" if truthy(c.get("CPRev")) else "")) if c else "",
        f"수평전개: {js_str(c['Yokoten'])}" if c and truthy(c.get("Yokoten")) else "",
        f"해당없음 사유: {js_str(c['DocNAReason'])}" if c and truthy(c.get("DocNAReason")) else "",
        f"표준화 반영: {', '.join(std_ica)}" if std_ica else "",
        f"협력사 재발방지: {js_str(n['d7'])}" if n and truthy(n.get("d7")) else "",
        (f"종결 {js_str(c['CloseDate'])}" + (" · 승인 " + js_str(c["CloseApprover"]) if truthy(c.get("CloseApprover")) else ""))
        if c and truthy(c.get("CloseDate")) else "",
    ) or "미정"
    # 비용
    cats: dict = {}
    for x in ds:
        for k in x.get("costs") or []:
            key = js_str(or_(k.get("cat"), "기타"))
            cats[key] = (cats[key] if truthy(cats.get(key)) else 0) + num(k.get("amt"))
    if cost:
        cost_txt = (" · ".join(f"{k} {won(v)}" for k, v in js_entries(cats)) + f" = <b>{won(cost)}원</b>"
                    + ((f"<br>구상 청구 {won(req)}원 · 회수 {won(recv)}원" + (f' · <span style="color:#b42318">미회수 {won(os_)}원</span>' if os_ else ""))
                       if req else "<br>귀책 미정 — 정산 대기" if resp == "미정" else ""))
    else:
        cost_txt = "비용 미입력"
    # 경과
    ev = [e for x in ds for e in case_entries(db, "defect", x)] + (list(n.get("logs") or []) if n else [])
    ev = [e for e in ev if truthy(e.get("date")) and not truthy(e.get("void"))]
    ev.sort(key=lambda e: js_str(e["date"]))
    seen: set = set()
    evs = []
    for e in ev:
        k = js_str(e["date"]) + _t(e, "text")
        if k in seen:
            continue
        seen.add(k)
        evs.append(e)
    sel = evs[:3] + evs[-6:] if len(evs) > 9 else evs
    tl = "".join(
        f"<tr><td>{esc(js_str(e['date'])[5:])}</td><td>{esc(_u16_slice(js_str(e['text']), 70))}{'…' if _u16(js_str(e['text'])) > 70 else ''}"
        f"{' → ' + esc(_u16_slice(js_str(e['result']), 40)) if truthy(e.get('result')) else ''}</td></tr>" for e in sel)
    # 추세
    pn = d.get("partNo") if d else None
    ms = last_months(today[:7], 6)
    tr = []
    for m in ms:
        t = 0
        for x in db.defects:
            if truthy(pn) and x.get("partNo") == pn and js_str(or_(x.get("date"), "")).startswith(m):
                t = t + num(x.get("qty"))
        tr.append(t)
    mx = max([1] + tr)
    spark = ""
    if truthy(pn):
        spark = '<svg viewBox="0 0 240 70" style="width:100%;height:70px">' + "".join(
            f'<rect x="{i * 40 + 8}" y="{js_str(56 - (v / mx) * 46)}" width="24" height="{js_str((v / mx) * 46)}" fill="{"#c0392b" if i == 5 else "#9bb3d4"}"/>'
            f'<text x="{i * 40 + 20}" y="68" font-size="8" text-anchor="middle" fill="#555">{ms[i][5:]}월</text>'
            f'<text x="{i * 40 + 20}" y="{js_str(52 - (v / mx) * 46)}" font-size="8" text-anchor="middle">{js_str(v) if v else ""}</text>'
            for i, v in enumerate(tr)) + "</svg>"
    phs = photos([p for x in ds for p in (x.get("photos") or [])])[:3]

    def sec(no, t, body, cls=""):
        return f'<div class="sx {cls}"><div class="sh"><span>{no}</span>{t}</div><div class="sb" contenteditable="true">{body}</div></div>'

    def pre(t):
        return nl(t)
    sg = S.get("signs") or {}

    def sign(r, nm):
        return (f'<td><div class="r">{r}</div><div class="nm" contenteditable="true">'
                + (f'<img src="{js_str(sg[nm])}">' if truthy(nm) and truthy(sg.get(js_str(nm))) else esc(nm if truthy(nm) else "")) + "</div></td>")
    owners = S.get("owners") or []
    owner0 = owners[0] if owners else None
    who = or_(c.get("Owner") if c else None, d.get("owner") if d else None, owner0)
    no_t = or_(c.get("CaseNo") if c else None, n.get("no") if n else None, d.get("date") if d else None, "")
    meta = " · ".join(js_str(x) for x in [or_(c.get("CaseNo") if c else None, ""), n.get("no") if n else "",
                                          js_trim(f"{_o(d.get('fgNo'))} {_o(d.get('partNo'))}") if d else "", sup, d.get("model") if d else None]
                      if truthy(x))
    vd_ok = ["완료", "승인", "적용완료"]
    act_rows = "".join(
        f'<tr><td>{esc(a["k"])}</td><td>{esc(a["t"])}</td><td>{esc(or_(a["o"], ""))}</td>\n'
        f'                  <td>{esc(or_(a["due"], ""))}</td><td>{esc(or_(a["done"], ""))}</td><td class="'
        f'{"ok" if a["st"] in vd_ok else "ng" if truthy(a["due"]) and not truthy(a["done"]) and js_str(a["due"]) < today else ""}'
        f'">{esc(or_(a["st"], ""))}</td></tr>' for a in acts)
    css = A3_CSS
    html = (
        f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>A3_{esc(no_t)}</title><style>{css}</style></head><body>\n'
        f'  <div class="bar"><span style="flex:1">A3 보고서 — 글자를 눌러 바로 고친 뒤 인쇄하세요 (A3 가로 · 고친 내용은 앱에 저장되지 않음)</span>'
        f'<button class="pp" onclick="window.print()">인쇄 / PDF 저장</button><button onclick="{REPORT_CLOSE}">닫기</button></div>\n'
        f'  <div class="pg">\n'
        f'  <div class="hd">' + (f'<img class="lg" src="{js_str(S["logo"])}">' if truthy(S.get("logo")) else f'<b>{esc(or_(S.get("company"), ""))}</b>') + '\n'
        f'    <div><h1 contenteditable="true">{esc(title)}</h1><div class="meta">{esc(meta)} · 작성 {today} · {esc(or_(who, ""))}</div></div>\n'
        f'    <table class="sgn"><tr>{sign("Prepared by", who)}{sign("Quality Manager", or_(S.get("approver"), ""))}{sign("CFO", "")}{sign("CEO", "")}</tr></table></div>\n'
        f'  <div class="kp"><div>상태<b>{esc(st)}</b></div>\n'
        f'    <div class="{"bad" if sev and sev["grade"] == "A" else ""}">심각도<b>{sev["grade"] if sev else "-"}</b></div><div>불량<b>{locale_num(qty)}개</b>'
        + (f" · 완성품 {locale_num(fgq)}대" if fgq else "")
        + f'</div><div>귀책<b>{esc(resp or "-")}</b></div><div class="{"bad" if os_ else ""}">실패비용<b>{won(cost) + "원" if cost else "-"}</b></div>'
        + (f"<div>검증 기한<b>{esc(vdue)}</b></div>" if truthy(vdue) else "") + "</div>\n"
        + '  <div class="cols"><div class="col">\n'
        + f'    {sec(1, "배경 · 문제 (Background)", pre(bg))}\n'
        + "    " + sec(2, "현상 파악 (Current condition)",
                       f'<div class="two"><div>{pre(cur)}</div><div>'
                       + (f'<div style="font-size:10px;color:#555">같은 부품 월별 불량 수량 (최근 6개월)</div>{spark}' if spark else "") + "</div></div>"
                       + ('<div class="ph">' + "".join(f'<img src="{js_str(or_(p.get("thumb"), p.get("data")))}" title="{esc(or_(p.get("caption"), ""))}">'
                                                        for p in phs) + "</div>" if phs else "")) + "\n"
        + f'    {sec(3, "목표 (Target)", pre(goal))}\n'
        + "    " + sec(4, "원인 분석 (Root cause)",
                       (f"<b>발생 원인</b> {pre(occ)}<br>" if truthy(occ) else "") + (f"<b>유출 원인</b> {pre(esc2)}<br>" if truthy(esc2) else "")
                       + (f"<b>시스템 원인</b> {pre(sys_)}<br>" if truthy(sys_) else "")
                       + (f'<div style="margin-top:4px;color:#333">{pre(why_txt)}</div>' if why_txt else "")
                       + ('<span class="ng">원인 분석 중</span><br>' if not truthy(occ) and not truthy(esc2) else "")
                       + f'<div style="margin-top:4px;color:#444">{pre(resp_txt)}</div>') + "\n"
        + '  </div><div class="col">\n'
        + "    " + sec(5, "대책 (Countermeasures)",
                       f'<table class="at"><tr><th>구분</th><th>대책</th><th>담당</th><th>기한</th><th>완료</th><th>상태</th></tr>{act_rows}</table>'
                       if acts else '<span class="ng">대책 수립 전</span>') + "\n"
        + f'    {sec(6, "효과 확인 (Effect check)", pre(eff))}\n'
        + f'    {sec(7, "표준화 · 후속 (Follow-up)", pre(fol))}\n'
        + f'    <div class="two">{sec("₩", "실패비용 · 구상", cost_txt)}{sec("⏱", "주요 경과", "<table class=" + chr(34) + "tl" + chr(34) + f">{tl}</table>" if tl else "기록 없음")}</div>\n'
        + "  </div></div>\n"
        + f'  <div class="ft"><span>{esc(or_(S.get("company"), ""))} {esc(or_(S.get("dept"), ""))} · QIS 자동 작성</span><span>불량 {len(ds)}건 기준'
        + (" · " + esc(n.get("no")) if n else "") + (" · " + esc(c.get("CaseNo")) if c else "") + "</span></div>\n"
        + "  </div></body></html>")
    fname = f"A3보고서_{js_str(or_(c.get('CaseNo') if c else None, n.get('no') if n else None, d.get('date') if d else None, today))}.html"
    return {"html": html, "fname": fname, "toast": "", "margin_mm": A3_MARGIN_MM, "page": "A3", "landscape": True}


A3_CSS = """
  @page{size:A3 landscape;margin:9mm}*{box-sizing:border-box}
  body{font-family:'Malgun Gothic','맑은 고딕',sans-serif;font-size:11.5px;color:#111;margin:0;background:#e9edf2}
  .bar{position:sticky;top:0;z-index:5;background:#0B4F4D;color:#fff;padding:8px 14px;display:flex;gap:10px;align-items:center;font-size:13px}.bar button{font:inherit;padding:5px 14px;border:0;border-radius:5px;cursor:pointer}.bar .pp{background:#fff;color:#0B4F4D;font-weight:bold}
  .pg{width:400mm;min-height:277mm;margin:12px auto;background:#fff;padding:9mm 10mm;box-shadow:0 2px 12px rgba(0,0,0,.15)}
  .hd{display:grid;grid-template-columns:auto 1fr auto;gap:14px;align-items:center;border-bottom:3px solid #0B4F4D;padding-bottom:6px}
  .hd img.lg{max-height:40px;max-width:160px}.hd h1{font-size:21px;margin:0}.hd .meta{color:#444;font-size:11.5px;margin-top:3px}
  .sgn{border-collapse:collapse}.sgn td{border:1px solid #444;width:24mm;text-align:center;padding:0}.sgn .r{background:#eef1f5;font-size:9.5px;border-bottom:1px solid #444;padding:2px 3px;white-space:nowrap;font-weight:600}.sgn .nm{height:13mm;display:flex;align-items:center;justify-content:center}.sgn img{max-height:11mm;max-width:18mm}
  .kp{display:flex;gap:8px;margin:7px 0 8px;flex-wrap:wrap}.kp div{border:1px solid #cfd6df;border-radius:5px;padding:4px 10px;background:#f7f9fb}.kp b{font-size:14px;margin-left:4px}.kp .bad b{color:#b42318}
  .cols{display:grid;grid-template-columns:1fr 1fr;gap:10px}.col{display:flex;flex-direction:column;gap:8px}
  .sx{border:1.5px solid #0B4F4D;border-radius:4px;break-inside:avoid}.sh{background:#0B4F4D;color:#fff;font-weight:bold;padding:4px 8px;font-size:12.5px;display:flex;gap:7px;align-items:center}
  .sh span{background:#fff;color:#0B4F4D;border-radius:50%;width:18px;height:18px;display:inline-flex;align-items:center;justify-content:center;font-size:11px}
  .sb{padding:6px 9px;line-height:1.55;min-height:16mm;outline:none}.sb:focus{background:#fffbe6}
  .two{display:grid;grid-template-columns:1.25fr 1fr;gap:8px}.ph{display:flex;gap:5px;margin-top:5px}.ph img{height:34mm;max-width:33%;object-fit:cover;border:1px solid #ccc}
  table.at{width:100%;border-collapse:collapse;font-size:11px}table.at th,table.at td{border:1px solid #9aa4b1;padding:3px 5px;text-align:left;vertical-align:top}table.at th{background:#eef1f5;white-space:nowrap}
  .ok{color:#1a7f4b;font-weight:bold}.ng{color:#b42318;font-weight:bold}
  table.tl{width:100%;border-collapse:collapse;font-size:10.5px}table.tl td{border-bottom:1px dotted #bbb;padding:2px 4px;vertical-align:top}table.tl td:first-child{width:38px;color:#555;white-space:nowrap}
  .ft{margin-top:6px;color:#666;font-size:10px;display:flex;justify-content:space-between}
  @media print{body{background:#fff}.bar{display:none}.pg{margin:0;box-shadow:none;width:auto;min-height:0;padding:0}.sb:focus{background:none}}
  """


# ---- 진행 현황 이력 출력 (v6 progHistHTML · progPrint) ----
def jsq(v) -> str:
    """v6 jsq: esc(JSON.stringify(String(s ?? '')))."""
    return esc(json.dumps("" if v is None else js_str(v), ensure_ascii=False))


def open_js(o: tuple) -> str:
    """이력 줄의 (함수, 인자) → v6 onclick 글."""
    fn, a = o[0], o[1]
    if fn == "inspHistory":
        return f"inspHistory({jsq(a)})"
    return f"{fn}('{'undefined' if a is None else js_str(a)}')"


def prog_hist_html(db: Db, c: dict, f) -> str:
    """진행 현황 오른쪽 칸 (v6 progHistHTML) 글자 그대로."""
    H: Hist = hist(db, c, f)
    B = prog_bundle(db, c["kind"], c["id"])
    why = a3_ready(db, B)
    k_, i_ = c["kind"], js_str(c["id"])
    kb = lambda k, lab: (f'<button type="button" class="b s{" on" if (f.hk or "") == k else ""}" onclick="state.pf.hk=\'{k}\';render()">{lab}</button>')  # noqa: E731
    rows = "".join(
        f'<tr><td class="mono">{esc(js_str(e["date"])[5:])}' + (f' <span class="muted">{esc(e["time"])}</span>' if truthy(e["time"]) else "")
        + f'</td><td><b>{e["kind"]}</b></td><td>{esc(e["text"])}' + (f' <span class="muted">{CLIP} {e["att"]}</span>' if e["att"] else "")
        + f'</td><td><a class="lk" onclick="{open_js(e["open"])}" title="누르면 열림">{esc(e["src"])}</a></td>'
        f'<td class="muted">{esc(or_(e["by"], "자동" if e["auto"] else ""))}</td></tr>' for e in H.events)
    return (
        f'<div class="pgh"><h3>{esc(prog_name(c))}</h3><span class="muted">{esc(or_(c.get("sup"), ""))} · 전체 이력 {H.total}건</span><span style="flex:1"></span>'
        f'<button type="button" class="b s noprint" {"disabled" if why else ""} title="{esc(why or "경영진 보고용 한 장 (A3 가로)")}" '
        f'onclick="a3Report(\'{a3_kind(k_)}\',\'{i_}\')">A3 보고서</button>'
        + (f'<span class="muted noprint" style="font-size:12px">{esc(why)}</span>' if why else "")
        + f'<button type="button" class="b s noprint" onclick="progPrint()">이력 출력</button><button type="button" class="b s noprint" '
        f'onclick="openCase(\'{k_}\',\'{i_}\')">{prog_kind(k_)} 열기</button><button type="button" class="b s noprint" '
        f'onclick="progSel(\'{k_}\',\'{i_}\')">닫기</button></div>\n'
        + '    <div class="pgflow">' + "".join(
            f'<div class="{"done" if done else "on"}"><b>{k}</b> <span>{"끝남" if done else "진행 중"}</span><small title="{esc(t)}">{esc(t)}</small></div>'
            for k, done, t in H.flow) + "</div>\n"
        + f'    <div class="pgf noprint"><span class="muted">보기</span>{kb("", "전체")}' + "".join(kb(k, k) for k in H.kinds[1:])
        + f'<span style="flex:1"></span><label><input type="checkbox" {"checked" if f.hauto else ""} onchange="state.pf.hauto=this.checked;render()"> 자동 기록 포함</label></div>\n'
        + '    <div class="tw"><table class="pght"><thead><tr><th>일자</th><th>구분</th><th>내용</th><th>출처</th><th>기록자</th></tr></thead><tbody>'
        + (rows or '<tr><td colspan="5" class="muted" style="text-align:center;padding:24px">조건에 맞는 기록이 없습니다.</td></tr>')
        + "</tbody></table></div>\n"
        + '    <div class="help" style="margin:8px 12px">여기서는 보기만 합니다. 기록은 출처의 창 (불량 진행 · NCR · RCA · 이슈) 에서 씁니다.</div>')


def hist_print_html(db: Db, c: dict, f) -> dict:
    """이력 출력 (v6 progPrint): 전체 이력만 — v6 화면 CSS + body.pgprint (목록 · 조건 줄 · 보기 단추는 인쇄에서 빠짐)."""
    from .v6_css import CSS
    name = prog_name(c)
    nm = js_str(name) if name is not None else ""
    html = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>전체 이력 — {esc(nm)}</title><style>\n{CSS}</style>\n</head>\n'
            f'<body class="pgprint"><div class="pl pg"><div class="pgw"><div class="pgr">{prog_hist_html(db, c, f)}</div></div></div></body></html>\n')
    return {"html": html, "fname": f"전체이력_{nm or js_str(c['id'])}_{db.today}.html", "margin_mm": HIST_MARGIN_MM}


# ---- 미리보기 · 사진 자료 (v7 에서 더함 — v6.1 에는 없음. 위 a3_html 은 v6.1 과 글자 그대로 두고, 그 결과에 덧붙임) ----
PH_DEFAULT = 3              # 처음에 고른 사진 수 (v6 처럼 불량 사진 앞 3장)
PH_SIZES = {"small": 38, "mid": 55, "large": 80}     # 사진 높이 (mm)
A3_PH_CSS = (
    "#a3ph.off{display:none}#a3ph .pgrid{display:flex;flex-wrap:wrap;gap:6px}"
    "#a3ph figure{margin:0;display:flex;flex-direction:column;align-items:center;max-width:100%}#a3ph figure.off{display:none}"
    "#a3ph img{height:var(--ph,55mm);max-width:100%;object-fit:contain;border:1px solid #ccc;background:#fafafa}"
    "#a3ph figcaption{font-size:10px;color:#444;margin-top:2px;min-height:12px;outline:none;text-align:center}"
    "#a3ph figcaption:focus{background:#fffbe6}"
)
_PH_RE = re.compile(r'<div class="ph">.*?</div>', re.S)
_LEFT_END = '  </div><div class="col">\n'


def a3_photos(db: Db, kind: str, rid, photos) -> list[dict]:
    """A3 에 넣을 수 있는 사진 (그림 파일만, 같은 것은 한 번): 불량 사진 → 불량 진행 기록 → NCR 진행 기록 → RCA 기록 순.
    돌려줌: [{id, src(data URL), caption, where}] — where = '불량 사진' · '불량 기록 10-29' 처럼 어디서 왔는지."""
    X = a3_ctx(db, kind, rid)
    want: list[tuple[str, str]] = []
    for d in X["ds"]:
        want += [(i, "불량 사진") for i in d.get("photos") or []]
    for d in X["ds"]:
        for e in d.get("logs") or []:
            if isinstance(e, dict) and not truthy(e.get("void")):
                want += [(i, f"불량 기록 {js_str(e.get('date') or '')[5:]}") for i in e.get("photos") or []]
    if X["n"]:
        for e in X["n"].get("logs") or []:
            if isinstance(e, dict) and not truthy(e.get("void")):
                want += [(i, f"NCR 기록 {js_str(e.get('date') or '')[5:]}") for i in e.get("photos") or []]
    if X["c"]:
        for e in X["c"].get("logs") or []:
            if isinstance(e, dict) and not truthy(e.get("void")):
                want += [(i, f"RCA 기록 {js_str(e.get('date') or '')[5:]}") for i in e.get("photos") or []]
    seen: set = set()
    ids, where = [], {}
    for i, w in want:
        if isinstance(i, str) and i not in seen:
            seen.add(i)
            ids.append(i)
            where[i] = w
    out = []
    for p in photos(ids):
        src = js_str(or_(p.get("data"), p.get("thumb"), ""))
        if not src.startswith("data:image/"):
            continue
        out.append({"id": js_str(p.get("id")), "src": src, "caption": js_str(or_(p.get("caption"), "")), "where": where.get(p.get("id"), "")})
    return out


def a3_default_pick(items: list[dict]) -> list[str]:
    """처음 고른 사진: 불량 사진 앞 3장 (v6 A3 와 같은 사진). 불량 사진이 없으면 기록 사진 앞 3장."""
    first = [p["id"] for p in items if p["where"] == "불량 사진"][:PH_DEFAULT]
    return first or [p["id"] for p in items][:PH_DEFAULT]


def a3_with_photos(html: str, items: list[dict], pick: list[str], size: str = "mid") -> str:
    """a3_html 의 HTML 에 '사진 자료' 칸을 더함 (왼쪽 칸 맨 아래). 2 현상 칸의 작은 사진 줄은 뺌 (같은 사진이 두 번 나오지 않게).
    모든 사진을 넣어 두고 고르지 않은 것은 숨김 — 미리보기에서 다시 그리지 않고 켜고 끌 수 있게 (고친 글이 사라지지 않음)."""
    on = set(pick)
    figs = "".join(
        f'<figure data-pid="{esc(p["id"])}" class="{"" if p["id"] in on else "off"}"><img src="{esc(p["src"])}">'
        f'<figcaption contenteditable="true">{esc(p["caption"])}</figcaption></figure>' for p in items)
    sec = (f'    <div class="sx{"" if on & {p["id"] for p in items} else " off"}" id="a3ph" style="--ph:{PH_SIZES.get(size, 55)}mm">'
           f'<div class="sh"><span>8</span>사진 자료</div><div class="sb"><div class="pgrid">{figs}</div></div></div>\n')
    html = _PH_RE.sub("", html, count=1)
    html = html.replace("</style>", A3_PH_CSS + "</style>", 1)
    return html.replace(_LEFT_END, sec + _LEFT_END, 1) if _LEFT_END in html else html


__all__ = ["a3_photos", "a3_default_pick", "a3_with_photos", "a3_ready", "a3_ctx", "a3_html", "prog_hist_html", "hist_print_html", "open_js", "prog_events"]
