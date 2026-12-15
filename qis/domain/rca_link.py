"""RCA 건 창의 연결 불량 · NCR, 귀책 판정, 이력 탭 — v6.1 (qis-desktop 6fe15b7)
27c-rca-views.js 의 czLinkHTML · czVerdictBox · czApplyVerdict · czHistRows · czHistHTML,
27e 의 data-act linkDef · unlinkDef · linkNcr · unlinkNcr · issueNcr, 27d 의 czAttach, 15c-far.js 의 offerNcrAfterVerdict (물음 글).

보이는 것은 화면 글 그대로 (공백은 한 칸으로 — 화면에 보이는 대로). 하는 일은 rca_case 와 같은 묶음 (사본 → v6 save() 의 맞춤 → 바뀐 기록만).
결과가 v6.1 과 같은지는 tests/test_rca_link_golden.py.
"""
from __future__ import annotations

import re
from functools import cmp_to_key

from . import Db
from . import rules as R
from .cost import outstanding
from .dash_report import loc
from .defect_list import cost_total, won
from .inv import VERDICT_RESP
from .issue_form import _sev_badge
from .js import has, js_str, js_trim, locale_num, num, or_, truthy
from .ncr_list import FAR_CLS
from .ncr_list import ST_CLS as NCR_ST_CLS
from .progress import def_label, sup_name
from .rca_case import Done, _Ctx, _s
from .rca_sync import cz_sync_case

LINK_HEAD = "연결된 불량 · NCR 비용·구상은 불량 기록에서, 대책서 회신·평가는 NCR에서 관리합니다"
NO_DEFS = "연결된 불량 없음"
VERDICT_HEAD = "귀책 판정 반영 — 원인분석 결론으로 연결된 불량의 귀책을 판정합니다 (귀책 조사 종료)"
NEED_CAUSE = "아래 발생 원인을 먼저 입력하세요. 원인이 판정 근거로 기록됩니다."
VERDICTS = ["사내", "협력사", "공동", "원인 불명"]
VERDICT_NEXT = {"협력사": "원인 부품 기준으로 NCR을 발행합니다", "사내": "이 RCA로 사내 대책을 진행합니다",
                "원인 불명": "불량은 완료 처리되고, 재발하면 다시 조사합니다"}
HIST_BAR = "단계 진행 · 되돌림 · 다시 열기 · 조치 완료 · 귀책 판정이 자동으로 남습니다. 지우거나 고칠 수 없습니다."
HIST_EMPTY = "기록이 없습니다."
HIST_EST = "(이력 기록 도입 전 — 날짜로 추정)"
HIST_CLS = {"생성": "t0", "단계": "t1", "종결": "st-done", "되돌림": "t3", "다시 열기": "t3", "상태": "t2", "조치 완료": "st-done", "조치": "t0",
            "귀책 판정": "t2", "연결": "t0", "NCR": "t1", "불량": "t0"}
NO_NCR_DEF = "NCR이 없는 연결 불량이 없습니다."
PICK_ONE = "판정할 불량을 선택하세요"
NEED_SHARE = "공동 귀책은 협력사 부담 비율(%)을 입력하세요"
_NUM = re.compile(r"^\s*[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?\s*$")


def W(t: str) -> str:
    """화면에 보이는 글 (공백 · 줄바꿈은 한 칸, 앞뒤 공백 없음)."""
    return re.sub(r"\s+", " ", t or "").strip()


def _t(v) -> str:
    """JS 템플릿의 `${v}` (esc 없이) — undefined · null 도 글자로."""
    if v is None:
        return "undefined"
    return js_str(v)


def _n(v) -> str:
    """JS num(v) 를 글로."""
    return js_str(num(v))


def linked_defects(db, c: dict) -> list[dict]:
    return [d for d in (db.by_id("defects", i) for i in (c.get("DefectIds") or [])) if d]


def ncr_of(db, c: dict):
    return next((x for x in db.c["ncrs"] if x.get("id") == c.get("NcrId")), None) if truthy(c.get("NcrId")) else None


def _desc(L: list[dict], k: str) -> list[dict]:
    """(b[k] || '').localeCompare(a[k] || '') — 내림차순, 같으면 원래 순서."""
    return sorted(L, key=lambda x: _s(or_(x.get(k), "")), reverse=True)


# ---- 연결된 불량 · NCR (기본 탭 위) ----
def link_box(db: Db, c: dict) -> dict:
    """v6 czLinkHTML — ncr (연결된 NCR) 또는 candN (연결할 수 있는 NCR) · issue ('연결 불량으로 NCR 발행'),
    defs (연결 불량 줄) · sum · none, candD (더 연결할 수 있는 불량 — 없으면 None)."""
    ds = linked_defects(db, c)
    n = ncr_of(db, c)
    sid = c.get("SupplierId")
    o: dict = {"head": LINK_HEAD}
    if n:
        st = R.ncr_status(n)
        info = f"{_s(or_(n.get('reqType'), ''))} · 회신 기한 {_s(or_(n.get('dueDate'), '-'))}"
        if truthy(n.get("replyDate")):
            info += " · 회신 " + _s(n["replyDate"])
        if truthy(n.get("evalVerdict")):
            info += f" · 평가 {_t(n.get('evalScore'))}점 {_s(n['evalVerdict'])}"
        fs = R.far_state(db, n)
        far = n.get("far") if truthy(n.get("far")) else {}
        o["ncr"] = {"id": c.get("NcrId"), "no": W(_s(n.get("no"))), "st": W(st), "stCls": "bg " + NCR_ST_CLS.get(st, "mut"), "info": W(info),
                    "far": f"FAR {fs}" if fs else "", "farCls": f"bg {FAR_CLS[fs]}" if fs else "",
                    "farVerdict": W(f"FAR 판정: {_s(far['verdict'])}") if truthy(far.get("reqDate")) and truthy(far.get("verdict")) else "", "unlink": True}
    else:
        cand = [x for x in db.c["ncrs"] if not truthy(x.get("caseId")) and (not truthy(sid) or x.get("supplierId") == sid)]
        o["candN"] = [[_s(x.get("id")), W(f"{_s(x.get('no'))} · {_s(x.get('issueDate'))} · {_s(x.get('title'))}")] for x in _desc(cand, "issueDate")[:80]]
        o["issue"] = bool(ds)
    rows = []
    for d in ds:
        st, v, _vd = _stage(db, d)
        ct = cost_total(d)
        rows.append({"id": d.get("id"), "cells": [W(_s(d.get("date"))), W(f"{_s(d.get('partNo'))} {_s(d.get('partName'))}"), W(_s(d.get("type"))),
                                                  f"{locale_num(num(d.get('qty')))}개", _sev_badge(db, d)[0], W(st["label"] + (" " + v["label"] if v else "")),
                                                  f"{won(ct)}원" if truthy(ct) else ""],
                     "sevCls": "bg " + _sev_badge(db, d)[1], "stCls": ["bg " + st["cls"]] + (["bg " + v["cls"]] if v else [])})
    o["defs"] = rows
    if ds:
        cost = sum((cost_total(d) for d in ds), 0)
        os_ = sum((outstanding(d) for d in ds), 0)
        o["sum"] = (f"불량 {len(ds)}건 · 수량 {locale_num(sum((num(d.get('qty')) for d in ds), 0))}개" + (f" · 실패비용 {won(cost)}원" if truthy(cost) else "")
                    + (f" · 구상 미회수 {won(os_)}원" if truthy(os_) else ""))
        o["sumRed"] = truthy(os_)
        o["none"] = ""
    else:
        o["sum"], o["sumRed"], o["none"] = "", False, NO_DEFS
    cand = [d for d in db.c["defects"] if not truthy(d.get("caseId")) and (not truthy(sid) or d.get("supplierId") == sid)]
    cand = _desc(cand, "date")[:80]
    o["candD"] = ([["", W(f"— 불량 추가 연결{' (같은 협력사)' if truthy(sid) else ''} —")]]
                  + [[_s(d.get("id")), W(f"{_s(d.get('date'))} · {_s(d.get('partNo'))} {_s(d.get('partName'))} · {_s(d.get('type'))} · {_n(d.get('qty'))}개")]
                     for d in cand]) if cand else None
    return o


def _stage(db: Db, d: dict):
    from .defect_list import stage_badges
    return stage_badges(db, d)


# ---- 귀책 판정 반영 (원인분석 탭 위) ----
def cause_sum(c: dict) -> str:
    """v6 czCauseSum."""
    L = []
    if truthy(c.get("CauseOccur")):
        L.append("발생: " + js_trim(js_str(c["CauseOccur"])))
    if truthy(c.get("CauseEscape")):
        L.append("유출: " + js_trim(js_str(c["CauseEscape"])))
    return " / ".join(x for x in L if x)


def _pend(d: dict) -> bool:
    iv = d.get("inv")
    return not (truthy(iv) and truthy(iv.get("verdict"))) and (d.get("resp") == "미정" or truthy(iv))


def verdict_box(db: Db, c: dict) -> dict | None:
    """v6 czVerdictBox — 판정할 불량이 없으면 None. rows: 고를 줄 (on = 처음에 고름)."""
    ds = linked_defects(db, c)
    if not ds or not any(_pend(d) or (truthy(d.get("inv")) and truthy(d["inv"].get("verdict"))) for d in ds):
        return None
    sm = cause_sum(c)
    rows = []
    for d in ds:
        if not (d.get("resp") == "미정" or truthy(d.get("inv"))):
            continue
        iv = d.get("inv") if truthy(d.get("inv")) else {}
        rows.append({"id": d.get("id"), "on": _pend(d), "label": W(def_label(d)), "sup": W(sup_name(db, d.get("supplierId")) or "협력사 미지정"),
                     "badge": W(f"판정: {_s(iv['verdict'])}" if truthy(iv.get("verdict")) else R.inv_info(db, d)["label"]),
                     "cls": "badge " + ("st-done" if truthy(iv.get("verdict")) else "st-hold")})
    done = not any(_pend(d) for d in ds)
    return {"open": not done, "summary": VERDICT_HEAD + (" 판정 완료" if done else ""), "done": done, "rows": rows,
            "sum": W(f"판정 근거 RCA {_s(c.get('CaseNo'))} — {sm[:160] + '…' if len(sm) > 160 else sm}") if sm else NEED_CAUSE,
            "noCause": not js_trim(_s(or_(c.get("CauseOccur"), "")))}


def _share(text) -> object:
    """공동 귀책의 협력사 부담 % (v6 input type=number → 0~100). 비었거나 숫자가 아니면 ''."""
    t = "" if text is None else str(text)
    if t == "" or not _NUM.match(t):
        return ""
    return max(0, min(100, num(t)))


def verdict_ask(db: Db, cid: str, ids: list[str], v: str, share_text="") -> dict:
    """판정 전에 물을 것 (v6 czApplyVerdict 의 askConfirm) — {error} 또는 {title, items, msg, note, ok, share}."""
    c = db.by_id("cases", cid)
    if not c:
        return {"error": ""}
    if not ids:
        return {"error": PICK_ONE}
    share = ""
    if v == "공동":
        share = _share(share_text)
        if share == "":
            return {"error": NEED_SHARE}
    ds = [d for d in (db.by_id("defects", i) for i in ids) if d]
    sm = cause_sum(c)
    basis = f"RCA {_s(c.get('CaseNo'))} 원인분석 결론{' — ' + sm if sm else ''}"[:300]
    nxt = f"협력사 {js_str(share)}% 분담 · NCR 발행과 사내 대책을 함께 진행합니다" if v == "공동" else VERDICT_NEXT[v]
    items = [W(def_label(d) + (f" (기존 판정 {_s(d['inv']['verdict'])} → {v})" if truthy(d.get("inv")) and truthy(d["inv"].get("verdict")) else ""))
             for d in ds]
    return {"title": f"귀책을 ‘{v}’(으)로 판정할까요?", "items": items, "msg": W(f"판정 근거: {basis}"), "note": f"다음 단계 — {nxt}", "ok": "판정",
            "share": share, "basis": basis}


def apply_verdict(db: Db, cid: str, ids: list[str], v: str, share_text="", now: str | None = None) -> Done:
    """귀책 판정 (v6 czApplyVerdict, 물음에 '판정' 을 누른 뒤) — 고른 불량의 귀책 조사를 끝냄. ret = (불량 번호들, 판정) — 이어서 NCR 발행을 물음."""
    q = verdict_ask(db, cid, ids, v, share_text)
    if "error" in q:
        return Done(toast=q["error"])
    x = _Ctx(db, cid, now, None)
    c = x.c
    ds = [d for d in (next((y for y in x.colls["defects"] if y.get("id") == i), None) for i in ids) if d]
    share = q["share"]
    for d in ds:
        iv = dict(d["inv"]) if isinstance(d.get("inv"), dict) else {}
        iv.update(verdict=v, verdictDate=db.today, basis=q["basis"])
        if v == "공동":
            iv["share"] = share
        d["inv"] = iv
        d["resp"] = VERDICT_RESP.get(v) or d.get("resp")
        x.touch(d)
    x.log("귀책 판정", f"{v}{f' (협력사 {js_str(share)}%)' if v == '공동' else ''} — 불량 {len(ds)}건")
    x.touch(c)
    no_part = v not in ("사내", "원인 불명") and any(not truthy(d.get("partNo")) for d in ds)
    return x.finish(Done(toast=f"불량 {len(ds)}건 귀책 판정: {v}" + (" — 원인 품번이 없는 불량은 지정 후 NCR을 발행하세요" if no_part else ""),
                         ret=([d.get("id") for d in ds], v)))


def ncr_offer(db: Db, ids: list[str], v: str) -> dict | None:
    """판정 뒤 '이어서 NCR을 발행할까요?' (v6 offerNcrAfterVerdict) — 없으면 None. first · extra: 발행할 불량 (한 NCR 로 묶음)."""
    if v not in ("협력사", "공동"):
        return None
    ds = [d for d in (db.by_id("defects", i) for i in ids) if d and not truthy(d.get("ncrId"))]
    if not ds:
        return None
    sid = ds[0].get("supplierId")
    same = [d for d in ds if d.get("supplierId") == sid]
    rest = len(ds) - len(same)
    g = sorted(R.sev_of(db, d)["grade"] for d in same)[0]
    far = any(truthy(d.get("inv")) and truthy(d["inv"].get("farReq")) for d in same)
    items = [f"{sup_name(db, sid) or '협력사 미지정'} · 불량 {len(same)}건{' (한 NCR로 묶음)' if len(same) > 1 else ''}",
             f"심각도 {g}등급 → 회신 유형 {R.RESP[g]}{' (대책서 없이 통보 · 반복되면 등급 상승)' if g == 'C' else ''}"]
    if far:
        items.append("FAR 결과는 NCR 창 위쪽에 요약으로 표시됩니다")
    if rest:
        items.append(f"다른 협력사 불량 {rest}건은 각 불량 화면에서 따로 발행하세요")
    return {"title": "이어서 NCR을 발행할까요?", "msg": f"{'공동 귀책 — 협력사 몫의 ' if v == '공동' else '협력사 귀책 — '}원인과 재발 방지 대책은 NCR로 요구합니다.",
            "items": [W(i) for i in items], "note": "나중에 발행하려면 불량 목록의 ‘NCR 발행 필요’ 또는 대시보드의 NCR 권고에서 할 수 있습니다.",
            "ok": "이어서 NCR 발행", "first": same[0].get("id"), "extra": [d.get("id") for d in same[1:]]}


# ---- 연결 · 해제 ----
def _attach(x: _Ctx, ds: list[dict], n: dict | None) -> None:
    """v6 czAttach — 불량 · NCR 에 RCA 번호를 적고 사건을 맞춤."""
    c = x.c
    for d in ds:
        d["caseId"] = c.get("id")
        x.touch(d)
    if n:
        n["caseId"] = c.get("id")
        x.touch(n)
    dby = {d.get("id"): d for d in reversed(x.colls["defects"])}
    nby = {m.get("id"): m for m in reversed(x.colls["ncrs"])}
    cz_sync_case(c, dby.get, nby.get, x.db.today, x.now)


def _find(x: _Ctx, coll: str, rid):
    return next((y for y in x.colls[coll] if y.get("id") == rid), None)


def _add_ids(c: dict, rid) -> None:
    ids = list(c.get("DefectIds") or [])
    if rid not in ids:
        ids.append(rid)
    c["DefectIds"] = list(dict.fromkeys(ids))


def link_def(db: Db, cid: str, did: str, now: str | None = None) -> Done:
    """불량 추가 연결 (v6 'linkDef') — 그 불량의 NCR 이 아무 RCA 에도 없고 이 RCA 에 NCR 이 없으면 NCR 도 연결."""
    x = _Ctx(db, cid, now, None)
    c, d = x.c, _find(x, "defects", did)
    if not c or not d:
        return Done()
    _add_ids(c, d.get("id"))
    _attach(x, [d], None)
    x.log("연결", f"불량 연결 — {def_label(d)}")
    if not truthy(c.get("NcrId")) and truthy(d.get("ncrId")):
        n = _find(x, "ncrs", d["ncrId"])
        if n and not truthy(n.get("caseId")):
            c["NcrId"] = n.get("id")
            _attach(x, [], n)
    x.touch(c)
    return x.finish(Done())


def unlink_def(db: Db, cid: str, did: str, now: str | None = None) -> Done:
    """불량 연결 해제 (v6 'unlinkDef')."""
    x = _Ctx(db, cid, now, None)
    c = x.c
    if not c:
        return Done()
    d = _find(x, "defects", did)
    c["DefectIds"] = [i for i in (c.get("DefectIds") or []) if i != did]
    if d and d.get("caseId") == c.get("id"):
        d["caseId"] = ""
        x.touch(d)
    x.log("연결", f"불량 연결 해제 — {def_label(d) if d else _s(did)}")
    x.touch(c)
    return x.finish(Done())


def link_ncr(db: Db, cid: str, nid: str, now: str | None = None) -> Done:
    """기존 NCR 연결 (v6 'linkNcr') — 그 NCR 의 불량 중 RCA 가 없는 것도 함께 연결."""
    x = _Ctx(db, cid, now, None)
    c, n = x.c, _find(x, "ncrs", nid)
    if not c or not n:
        return Done()
    c["NcrId"] = n.get("id")
    c.pop("_ncrSt", None)
    _attach(x, [], n)
    x.log("연결", f"NCR 연결 — {_s(n.get('no'))}")
    for i in n.get("defectIds") or []:
        d = _find(x, "defects", i)
        if d and not truthy(d.get("caseId")):
            _add_ids(c, d.get("id"))
            _attach(x, [d], None)
    x.touch(c)
    return x.finish(Done())


def unlink_ncr(db: Db, cid: str, now: str | None = None) -> Done:
    """NCR 연결 해제 (v6 'unlinkNcr')."""
    x = _Ctx(db, cid, now, None)
    c = x.c
    if not c:
        return Done()
    n = _find(x, "ncrs", c.get("NcrId"))
    if n and n.get("caseId") == c.get("id"):
        n["caseId"] = ""
        x.touch(n)
    if n:
        x.log("연결", f"NCR 연결 해제 — {_s(n.get('no'))}")
    c["NcrId"] = ""
    c.pop("_ncrSt", None)
    x.touch(c)
    return x.finish(Done())


def issue_target(db: Db, cid: str) -> Done:
    """'연결 불량으로 NCR 발행' (v6 'issueNcr') — NCR 이 없는 첫 연결 불량 (ret). 없으면 안내만. 발행은 불량에서 NCR 발행 창."""
    c = db.by_id("cases", cid)
    if not c:
        return Done()
    d = next((d for d in linked_defects(db, c) if not truthy(d.get("ncrId"))), None)
    return Done(ret=d.get("id")) if d else Done(toast=NO_NCR_DEF)


# ---- 이력 탭 ----
def hist_rows(db: Db, c: dict) -> list[dict]:
    """v6 czHistRows + czHistHTML 의 순서 (날짜 · 시각 내림차순). est: 이력 기록 도입 전 건을 날짜로 추정한 줄."""
    own = c.get("Log") if isinstance(c.get("Log"), list) else []
    L = [{"date": or_(x.get("date"), _s(or_(x.get("at"), ""))[:10]), "at": or_(x.get("at"), ""), "type": x.get("type"), "text": x.get("text"),
          "by": x.get("by"), "src": "RCA"} for x in own]
    if not any(x.get("type") == "생성" for x in own) and has(c.get("Created")):
        L.append({"date": c["Created"], "at": "", "type": "생성", "text": f"{_s(c.get('CaseNo'))} 등록", "src": "RCA", "est": True})
    if c.get("Status") == "종결" and has(c.get("CloseDate")) and not any(x.get("type") == "종결" for x in own):
        L.append({"date": c["CloseDate"], "at": "", "type": "종결", "text": "종결", "src": "RCA", "est": True})
    for a in db.c["actions"]:
        if a.get("CaseId") != c.get("id"):
            continue
        if a.get("ActionStatus") == "완료" and has(a.get("DoneDate")) \
                and not any(x.get("actId") == a.get("id") and x.get("type") == "조치 완료" for x in own):
            L.append({"date": a["DoneDate"], "at": "", "type": "조치 완료", "text": f"{_t(a.get('Category'))} — {_s(or_(a.get('Title'), ''))}", "src": "RCA",
                      "est": True})

    def cmp(a, b):
        x, y = _s(or_(b["date"], "")), _s(or_(a["date"], ""))
        if x != y:
            return -1 if x < y else 1
        p, q = js_str(b["at"]), js_str(a["at"])
        return 0 if p == q else (-1 if p < q else 1)
    L.sort(key=cmp_to_key(cmp))
    out = []
    for x in L:
        t = _s(x["type"])
        out.append({"est": bool(x.get("est")), "date": _s(x["date"]), "time": loc(x["at"])[11:16] if truthy(x["at"]) else "", "type": W(t),
                    "cls": "badge " + HIST_CLS.get(t, "t0"), "text": W(_s(x["text"]) + (" " + HIST_EST if x.get("est") else "")),
                    "src": W(x["src"] + (f" · {_s(x['by'])}" if truthy(x.get("by")) else ""))})
    return out
