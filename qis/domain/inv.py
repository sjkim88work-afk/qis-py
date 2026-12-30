"""귀책 조사(FAR) — 창의 칸 · 자동 채움 · 저장, 그리고 '귀책 조사 중' 목록.

v6.1 modules/defect/15c-far.js (invRows · renderInv · invTable · invSteps · invStageDefault · editInv · invVerdictI ·
invCausePart · saveInv), 15d-ica.js (invAuto), ncr/17d (FAR_PURPOSE · FAR_ITEMS · FAR_VERDICT · FAR_REVIEW) 에서 옮김.
결과가 v6.1 과 같은지는 tests/test_inv_golden.py 가 확인한다.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from . import rules as R
from .defect_form import Built, _after_save, _changed, _html_date, _html_num, _html_text, _HTML_NUM, _part_by_no, _Scratch, \
    _work_copy, choice_list, now_iso
from .far import current, far_from_inv, far_sync_all, inv_far_src, re_count, rounds
from .js import add_biz, diff_days, js_trim, locale_num, num, or_, s, truthy
from .model import Db
from .progress import sup_name

FAR_PURPOSE = ["귀책 판정", "고장 원인 규명", "재현 시험", "재질·성분 확인", "기타"]
FAR_ITEMS = ["외관 관찰", "치수 측정", "파단면·단면 분석", "재질·성분 분석", "기능·재현 시험", "공정·이력 추적"]
FAR_VERDICT = ["협력사 귀책 인정", "귀책 불인정", "원인 불명·재현 안 됨", "추가 분석 필요"]
FAR_REVIEW = ["수용", "재분석 요청", "반박 자료 준비"]
VERDICTS = R_VERDICTS = ["협력사", "사내", "공동", "원인 불명"]
VERDICT_RESP = {"협력사": "협력사", "사내": "사내", "공동": "공동", "원인 불명": "미정"}
INV_STG = {"req": "FAR 요청", "reply": "FAR 회신", "judge": "귀책 판정"}
# 창의 칸 (v6 FormData 순서): inv_ 칸 · 원인 품번 · 원인 협력사
FIELDS = ["farReq", "farDue", "farPurpose", "sample", "farShipDate", "farShipRef", "farRecv", "farVerdict", "farReview",
          "farResult", "farNote", "rca", "verdict", "verdictDate", "share", "basis"]
DATES = {"farReq", "farDue", "farShipDate", "farRecv", "verdictDate"}
SELECTS = {"farPurpose": FAR_PURPOSE, "farVerdict": FAR_VERDICT, "farReview": FAR_REVIEW, "verdict": VERDICTS}


def ntf_late(db: Db, d: dict) -> bool:
    return truthy(d.get("date")) and db.today > R.ntf_due(db, d)


# ---- 목록 ('귀책 조사 중' 보기) ----
def inv_all(db: Db) -> list[dict]:
    return [d for d in db.defects if d.get("resp") == "미정" or truthy(d.get("inv"))]


def inv_rows(db: Db, status: str = "open", q: str = "") -> list[dict]:
    """v6 invRows — status: open(조사 중) · late(기한 경과) · done(판정 완료) · all."""
    q = q.lower()
    out = []
    for d in inv_all(db):
        iv = d.get("inv") if truthy(d.get("inv")) else {}
        if status == "open" and not R.inv_open(db, d):
            continue
        if status == "late" and not (R.inv_open(db, d) and (R.inv_info(db, d).get("late") or ntf_late(db, d))):
            continue
        if status == "done" and not (truthy(d.get("inv")) and truthy(iv.get("verdict"))):
            continue
        if q:
            hay = " ".join("" if v is None else str(v) for v in (d.get("partNo"), d.get("partName"), d.get("fgNo"), d.get("fgName"),
                                                                  d.get("type"), d.get("desc"), sup_name(db, d.get("supplierId")),
                                                                  iv.get("verdict"))).lower()
            if q not in hay:
                continue
        out.append(d)
    out.sort(key=lambda d: s(or_(d.get("date"), "")), reverse=True)
    return out


def inv_kpis(db: Db) -> dict:
    """맨 위 숫자 칸과 보기 단추의 건수 (v6 renderInv)."""
    all_ = inv_all(db)
    opn = [d for d in all_ if R.inv_open(db, d)]
    m = db.today[:7]
    return {
        "open": len(opn),
        "pre": sum(1 for d in opn if R.inv_info(db, d)["k"] == "pre"),
        "late": sum(1 for d in opn if R.inv_info(db, d).get("late")),
        "judge": sum(1 for d in opn if R.inv_info(db, d)["k"] == "judge"),
        "ntf": sum(1 for d in opn if ntf_late(db, d)),
        "doneM": sum(1 for d in all_ if truthy(d.get("inv")) and truthy(d["inv"].get("verdict"))
                     and s(or_(d["inv"].get("verdictDate"), "")).startswith(m)),
        "chipLate": sum(1 for d in all_ if R.inv_open(db, d) and (R.inv_info(db, d).get("late") or ntf_late(db, d))),
        "chipDone": sum(1 for d in all_ if truthy(d.get("inv")) and truthy(d["inv"].get("verdict"))),
        "all": len(all_),
    }


def dday(db: Db, due, done: bool = False) -> tuple[str, str]:
    """v6 dday — (글, 색). 기한이 없으면 ('-', 'mut')."""
    if not truthy(due):
        return "-", ""
    if done:
        return str(due), ""
    x = diff_days(db.today, due)
    cls = "bad" if x < 0 else "warn" if x <= 2 else "mut"
    return f"{due} " + (f"D+{-x}" if x < 0 else "D-day" if x == 0 else f"D-{x}"), cls


def inv_stage_default(db: Db, d: dict, focus: str = "") -> str:
    if focus == "inv_farReq":
        return "req"
    if focus == "inv_verdict":
        return "judge"
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    if truthy(iv.get("verdict")):
        return "judge"
    k = R.inv_info(db, d)["k"]
    return "req" if k == "pre" else "reply" if k == "far" else "judge"


def inv_cells(db: Db, d: dict) -> dict:
    """목록 한 줄의 칸 글 — v6 invTable 의 칸 글과 같음 (줄바꿈 = <br>). status · next 는 색 · 권장 단계."""
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    cs = R.def_case(db, d)
    ii = R.inv_info(db, d)
    opn = R.inv_open(db, d)
    sv = R.sev_of(db, d)
    part = (f"{or_(d.get('partNo'), d.get('fgNo'), '-')} {or_(d.get('partName'), d.get('fgName'), '')}\n"
            f"{or_(d.get('type'), '')}{(' · ' + str(d['source'])) if truthy(d.get('source')) else ''} "
            f"{sv['grade']}{'*' if sv['overridden'] else ''}")
    if truthy(iv.get("verdict")):
        st = ("판정 완료", "ok")
    elif opn:
        st = (ii["label"], ii["cls"])
    else:
        st = ("조사 종료", "mut")
    req = s(iv["farReq"]) if truthy(iv.get("farReq")) else "-"
    if truthy(iv.get("farReq")) and not truthy(iv.get("farRecv")) and truthy(iv.get("farDue")):
        req += (f"\n재요청 {s(iv.get('farReReq'))}" if re_count(iv) else "") + "\n" + dday(db, iv["farDue"])[0]
    if cs:
        rca = f"RCA {or_(cs.get('CaseNo'), '')}\n{or_(cs.get('Stage'), '')}"
    else:
        rca = "메모" if js_trim(str(or_(iv.get("rca"), ""))) else "-"
    if truthy(iv.get("verdict")):
        sh = f" {_jsv(iv['share'])}%" if iv["verdict"] == "공동" and iv.get("share") not in ("", None) else ""
        ver = f"{iv['verdict']}{sh}\n{or_(iv.get('verdictDate'), '')}"
    else:
        ver = "-"
    ntf = dday(db, R.ntf_due(db, d))[0] if opn and truthy(d.get("date")) else "-"
    return {"cells": [s(d.get("date")), part, sup_name(db, d.get("supplierId")) or "미지정", locale_num(num(d.get("qty"))), st[0], req,
                      s(iv["farRecv"]) if truthy(iv.get("farRecv")) else "-", rca, ver, ntf],
            "cls": st[1], "next": inv_stage_default(db, d) if opn else ""}


def _jsv(v) -> str:
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


def inv_steps(db: Db, d: dict) -> list[dict]:
    """창 위쪽 단계 막대 (v6 invSteps): [{l 이름, d 날짜 · 글, done, late, cur}]."""
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    cs = R.def_case(db, d)
    t = db.today
    S = [
        {"l": "불량 등록", "d": d.get("date"), "done": True},
        {"l": "FAR 요청", "d": iv.get("farReq"), "done": truthy(iv.get("farReq"))},
        {"l": "FAR 재회신" if re_count(iv) else "FAR 회신", "d": or_(iv.get("farRecv"), iv.get("farDue")), "done": truthy(iv.get("farRecv")),
         "due": iv.get("farDue") if not truthy(iv.get("farRecv")) else None},
        {"l": "사내 분석", "d": cs.get("CaseNo") if cs else "", "done": bool(cs) or bool(js_trim(str(or_(iv.get("rca"), "")))), "txt": True},
        {"l": "귀책 판정", "d": or_(iv.get("verdictDate"), "" if truthy(iv.get("verdict")) else R.ntf_due(db, d)),
         "done": truthy(iv.get("verdict")), "due": R.ntf_due(db, d) if not truthy(iv.get("verdict")) and truthy(d.get("date")) else None},
    ]
    cur = next((i for i, x in enumerate(S) if not x["done"]), len(S))
    for i, x in enumerate(S):
        x["late"] = (not x["done"]) and truthy(x.get("due")) and t > s(x["due"])
        x["state"] = "past" if x["done"] or i < cur else "cur" if i == cur else ""
        v = x.get("d")
        if truthy(v):
            body = ("기한 " if truthy(x.get("due")) and not x["done"] else "") + (str(v) if x.get("txt") else str(v)[5:])
        else:
            body = "–"
        x["text"] = x["l"] + body + (" 초과" if x["late"] else "")
    return S


# ---- 창 ----
@dataclass
class InvForm:
    did: str
    stage: str
    values: dict
    items: list               # 요청 분석 항목 (체크한 것)
    cost_notice: bool
    cause_part: str
    cause_sup: str
    photo_excl: list = field(default_factory=list)
    docs: list = field(default_factory=list)      # 회신 첨부 (지금 회차 — 화면의 첨부 상자가 저장 직전에 채움)
    lists: dict = field(default_factory=dict)


def open_inv(db: Db, did: str, focus: str = "", stage: str = "") -> InvForm | None:
    d = db.by_id("defects", did)
    if not d:
        return None
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    stg = stage if stage in INV_STG else inv_stage_default(db, d, focus)
    v, lists = {}, {}
    for k in FIELDS:
        if k in DATES:
            v[k] = _html_date(iv.get(k))
        elif k == "share":
            v[k] = _html_num(iv.get(k))
        elif k in SELECTS:
            lists[k] = choice_list(SELECTS[k], or_(iv.get(k), "") if k != "verdict" else iv.get(k), blank=True)
            cur = "" if iv.get(k) is None else str(iv.get(k))
            v[k] = cur if cur in lists[k] else ""
        else:
            v[k] = _html_text(iv.get(k))
    sups = [""] + [str(x.get("id")) for x in sorted(db.c["suppliers"], key=lambda x: str(x.get("name") or ""))]
    lists["cause_sup"] = sups
    sid = "" if d.get("supplierId") is None else str(d.get("supplierId"))
    return InvForm(did=did, stage=stg, values=v, items=[x for x in FAR_ITEMS if x in (iv.get("farItems") or [])],
                   cost_notice=truthy(iv.get("costNotice")), cause_part=_html_text(d.get("partNo")),
                   cause_sup=sid if sid in sups else "", photo_excl=list(iv.get("photoExcl") or []), docs=list(iv.get("farDocs") or []), lists=lists)


def set_value(db: Db, f: InvForm, key: str, value: str) -> str:
    """칸 하나를 고침 + v6 의 자동 처리. 돌려줌: 안내 글 (없으면 '')."""
    if key == "cause_part":
        f.cause_part = value
        p = _part_by_no(db, js_trim(value))
        if p and truthy(p.get("supplierId")) and str(p["supplierId"]) in f.lists["cause_sup"]:
            f.cause_sup = str(p["supplierId"])
        return ""
    if key == "cause_sup":
        f.cause_sup = value
        return ""
    f.values[key] = value
    if key == "farReq" and value:                                    # invAuto (요청일을 넣으면 회신 기한)
        f.values["farDue"] = add_biz(value, num(db.settings.get("farDays")) or 5)
    if key == "verdict":                                             # invVerdictI
        if value and not f.values.get("verdictDate"):
            f.values["verdictDate"] = db.today
        if value == "협력사" and not js_trim(f.cause_part):
            return "협력사 귀책 — 원인 품번을 지정해야 NCR을 발행할 수 있습니다"
    return ""


RE_KEYS = {"due": "farDue", "recv": "farRecv", "verdict": "farVerdict", "review": "farReview", "result": "farResult", "note": "farNote",
           "docs": "farDocs"}                       # 회차마다 새로 적는 칸 (회차 → inv)
REPLY_KEYS = ("recv", "verdict", "review", "result", "note", "docs")


def re_block(db: Db, did: str, f: InvForm | None = None) -> str:
    """재요청할 수 없는 까닭 ('' = 할 수 있음)."""
    iv = (db.by_id("defects", did) or {}).get("inv") or {}
    v = f.values if f else iv
    if not truthy(v.get("farReq")):
        return "FAR 요청일이 없습니다. ‘요청’에서 FAR 요청을 먼저 입력하세요."
    if truthy(v.get("verdict")):
        return "귀책 판정이 끝난 건입니다. 다시 요청하려면 귀책 판정을 먼저 비우세요."
    return ""


def re_due(db: Db, date: str) -> str:
    """재요청의 회신 기한 처음 값 — 처음 요청과 같은 영업일."""
    return add_biz(date, num(db.settings.get("farDays")) or 5)


def _push_round(iv: dict, re: dict) -> str:
    """지금 회차를 지난 회차로 넘기고 새 회차를 엶. 돌려줌: 확인 문구 ('' = 됨)."""
    date, due, why = (js_trim(str(re.get(k) or "")) for k in ("date", "due", "why"))
    if not date:
        return "재요청일을 입력하세요"
    if not due:
        return "회신 기한을 입력하세요"
    if due < date:
        return "회신 기한이 재요청일보다 빠릅니다"
    if not why:
        return "재요청 사유를 입력하세요"
    last = rounds(iv)[-1]
    if date < max(last["req"], last["recv"]):
        return "재요청일이 지난 요청일이나 회신일보다 빠릅니다"
    iv["farRounds"] = [*rounds(iv)[:-1], last]
    for k in REPLY_KEYS:
        iv[RE_KEYS[k]] = [] if k == "docs" else ""
    iv.update(farReReq=date, farDue=due, farReWhy=why, farReDocs=list(re.get("docs") or []))
    return ""


def can_undo_re(iv: dict) -> bool:
    """마지막 재요청을 취소할 수 있는지 — 그 재요청에 회신을 아직 적지 않았을 때만."""
    c = rounds(iv)[-1]
    return re_count(iv) > 0 and not any(c[k] for k in REPLY_KEYS)


def _pop_round(iv: dict) -> None:
    """마지막 재요청을 없던 것으로 — 바로 앞 회차가 다시 지금 회차."""
    old = rounds(iv)[:-1]
    r = old.pop()
    for k, ik in RE_KEYS.items():
        iv[ik] = r.get(k) or ([] if k == "docs" else "")
    if old:
        iv.update(farRounds=old, farReReq=r.get("req") or "", farReWhy=r.get("why") or "", farReDocs=list(r.get("reqDocs") or []))
    else:
        for k in ("farRounds", "farReReq", "farReWhy", "farReDocs"):
            iv.pop(k, None)


def _reset_ncr_far(colls: dict, d: dict, now: str) -> None:
    """회차가 바뀌면 NCR 에 비춘 FAR 를 먼저 새 회차로 — 그냥 두면 far_align 이 NCR 의 지난 회신을 비운 칸에 다시 채움."""
    by = {x.get("id"): x for x in colls["defects"]}
    for n in colls["ncrs"]:
        if truthy(n.get("far")) and d["id"] in (n.get("defectIds") or []) and (inv_far_src(by.get, n["defectIds"]) or {}).get("id") == d["id"]:
            n["far"] = far_from_inv(d)
            n["updatedAt"] = now


def save_inv(db: Db, f: InvForm, now: str | None = None, re: dict | None = None, undo_re: bool = False) -> Built:
    """v6 saveInv — 저장할 묶음을 만든다 (db 는 바꾸지 않음).
    re {date, due, why, docs}: 창의 값을 저장하면서 재요청 — 지금까지의 회신은 지난 회차로. undo_re: 마지막 재요청 취소."""
    now = now or now_iso()
    today = db.today
    d0 = db.by_id("defects", f.did)
    if not d0:
        return Built(error="")
    o = {f"inv_{k}": js_trim(f.values.get(k, "")) for k in FIELDS}
    if f.cost_notice:
        o["inv_costNotice"] = "on"
    if f.items:
        o["inv_farItem"] = f.items[-1]
    o["cause_partNo"] = js_trim(f.cause_part)
    o["cause_sup"] = f.cause_sup
    if not _HTML_NUM.match(o["inv_share"]):
        o["inv_share"] = ""
    iv = dict(d0.get("inv") or {}) if truthy(d0.get("inv")) else {}
    for k, v in o.items():
        if k.startswith("inv_"):
            iv[k[4:]] = v
    iv["costNotice"] = bool(o.get("inv_costNotice"))
    iv.pop("farItem", None)
    iv["farItems"] = list(f.items)
    iv["photoExcl"] = list(f.photo_excl)
    if f.docs or "farDocs" in iv:
        iv["farDocs"] = list(f.docs)
    if iv.get("share") not in ("", None):
        iv["share"] = max(0, min(100, num(iv["share"])))
    if truthy(iv.get("farReq")) and not truthy(iv.get("farDue")):
        iv["farDue"] = add_biz(iv["farReq"], num(db.settings.get("farDays")) or 5)
    if iv.get("verdict") == "공동" and iv.get("share") in ("", None):
        return Built(error="공동 귀책은 협력사 부담 비율을 입력하세요")
    if re is not None:
        err = re_block(db, f.did, f) or _push_round(iv, re)
        if err:
            return Built(error=err)
    elif undo_re:
        if not can_undo_re(iv):
            return Built(error="회신을 적은 재요청은 취소할 수 없습니다")
        _pop_round(iv)
    d = copy.deepcopy(d0)
    cpn = js_trim(str(o["cause_partNo"]))
    if cpn != (d.get("partNo") or ""):
        p = _part_by_no(db, cpn)
        d["partNo"] = cpn
        if p:
            d["partName"] = or_(p.get("name"), d.get("partName"), "")
            if truthy(p.get("model")):
                d["model"] = p["model"]
    if o["cause_sup"] != (d.get("supplierId") or ""):
        d["supplierId"] = o["cause_sup"]
    prev = (d0.get("inv") or {}).get("verdict") if truthy(d0.get("inv")) else ""
    prev = prev or ""
    if truthy(iv.get("verdict")):
        if not truthy(iv.get("verdictDate")):
            iv["verdictDate"] = today
        d["resp"] = VERDICT_RESP.get(iv["verdict"]) or d.get("resp")
    else:
        iv["verdictDate"] = ""
        if prev and d.get("resp") != "미정":
            d["resp"] = "미정"
    d["inv"] = iv
    d["updatedAt"] = now
    if not truthy(d.get("createdAt")):
        d["createdAt"] = now
    colls = _work_copy(db)
    colls["defects"] = [d if x.get("id") == d["id"] else x for x in colls["defects"]]
    if re is not None or undo_re:
        _reset_ncr_far(colls, d, now)
    far_sync_all(colls, now)                 # saveInv 이 먼저 한 번 · save() 안에서 다시
    _after_save(db, colls, today, now)
    changes = _changed(db, colls)
    d = next(x for x in colls["defects"] if x.get("id") == f.did)
    v = iv.get("verdict")
    if re is not None:
        msg = f"FAR를 재요청했습니다 — 회신 기한 {iv['farDue']}"
    elif undo_re:
        msg = "재요청을 취소했습니다"
    elif truthy(v):
        nxt = {"협력사": "NCR 발행 단계", "사내": "사내 대책 단계", "공동": "분담·NCR 단계"}.get(v, "완료 처리")
        msg = f"귀책 판정: {v} → {nxt}"
    else:
        msg = "귀책 조사를 저장했습니다"
    return Built(changes=changes, record=d, message=msg)


def ncr_after_verdict(db: Db, d: dict, prev: str) -> str:
    """판정 뒤 'NCR 발행' 권고 문구 (v6 offerNcrAfterVerdict 의 안내) — 없으면 ''."""
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    v = iv.get("verdict") or ""
    if not v or v == prev or v not in ("협력사", "공동") or truthy(d.get("ncrId")):
        return ""
    g = R.sev_of(_Scratch(db), d)["grade"]
    head = "공동 귀책 — 협력사 몫의 " if v == "공동" else "협력사 귀책 — "
    return f"{head}원인과 재발 방지 대책은 NCR로 요구합니다 (심각도 {g}등급 → {R.RESP[g]})"
