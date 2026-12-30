"""신속대응 — 등록 · 기본 정보 수정, 상세 창 (Exit Criteria 항목 적기 · 삭제), 불량 등록과 연결, 이슈에서 신속대응 등록
(v6.1 issue/12-qrqc.js editQrqc · saveQrqc · qqDetailHTML · qqSet · qqCritSave · delQrqc · qqToDefect · qqAfterDefect · qqLog,
11-issue.js issRoute 'qrqc').

창은 칸 값(글자)만 다루고, 저장할 묶음은 여기서 만든다 (db 는 바꾸지 않음 — 저장한 뒤 Db.put). 결과가 v6.1 과 같은지는
tests/test_qrqc_golden.py.
아직 없는 것: 항목 첨부 올리기 · 빼기 (첨부 저장소는 읽기만 — 있던 첨부는 그대로 둠).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from . import issue_form as IF
from . import qrqc_rca as QR
from .defect_form import Built, _after_save, _changed, _html_date, _html_text, _work_copy, now_iso, uid
from .js import diff_days, js_str, js_trim, or_, truthy
from .model import Db
from .ncr_form import gen_doc_no
from .progress import def_label, sup_name
from .qrqc import (QQ_CK, QQ_CRIT, QQ_SYS, _e, _t, qq_base, qq_c, qq_done, qq_fin, qq_log_n, qq_norm, qq_one_line, qq_over, qq_overall, qq_plan,
                   qq_s, qq_shown, qq_sn, qq_file_ids, qq_title)

TEXT = ["partNo", "part", "model", "line", "dept", "owner", "issue", "action"]
LINE1 = ["partNo", "part", "model", "line", "dept", "owner"]          # 한 줄 칸 (input): 줄바꿈은 보이지 않음
DATES = ["date", "fc", "ac", "cc"]
RECUR = ["일시", "재발"]


def me(db: Db) -> str:
    return IF.me(db)


def _arr(v) -> list:
    return v if isinstance(v, list) else []


def qq_log(r: dict, kind: str, text, by: str, now: str, now_min: str, new_id: str | None = None) -> None:
    """v6 qqLog — 프로그램이 남기는 기록 (등록 · 상태 변경 · 종결 · 다시 열기 · 연결)."""
    x = {"id": new_id or uid(), "date": now_min[:10], "time": now_min[11:16], "band": "", "kind": kind, "party": "", "method": "",
         "text": js_str(text) if truthy(text) else "", "result": "", "photos": [], "by": by, "at": now}
    if kind in QQ_SYS:
        x["sys"] = True
    if not isinstance(r.get("logs"), list):
        r["logs"] = []
    r["logs"].append(x)


def _touch(r: dict, now: str) -> None:
    r["updatedAt"] = now
    if not truthy(r.get("createdAt")):
        r["createdAt"] = now


def qq_defs(db: Db, r: dict) -> list[dict]:
    ids = _arr(r.get("defectIds"))
    return [d for d in db.c["defects"] if d.get("qrqcId") == r.get("id") or d.get("id") in ids]


# ---- 등록 · 기본 정보 수정 창 ----
@dataclass
class QqForm:
    rid: str | None
    values: dict                                   # 칸 이름 → 보이는 글
    lists: dict = field(default_factory=dict)      # recur · lines · depts · issues [(id, 글)]


def open_form(db: Db, rid: str | None = None, pre: dict | None = None) -> QqForm:
    """v6 editQrqc — 새 건이면 기본값 (오늘 · 일시 · 나 + pre), 아니면 기록에서."""
    if rid:
        r = copy.deepcopy(db.by_id("qrqcs", rid) or {})
    else:
        r = {"date": db.today, "recur": "일시", "owner": me(db), **(pre or {})}
    v = {k: _html_text(r.get(k)) for k in TEXT}
    for k in LINE1:
        v[k] = v[k].replace("\r", "").replace("\n", "")
    for k in DATES:
        v[k] = _html_date(r.get(k))
    rc = r.get("recur") if truthy(r.get("recur")) else "일시"
    recur = RECUR + ([js_str(rc)] if js_str(rc) not in RECUR else [])
    v["recur"] = js_str(rc)
    al = db.c["qrqcs"]
    iss = [i for i in db.c["issues"] if not truthy(i.get("closedAt")) or i.get("id") == r.get("issueId")]
    v["issueId"] = r.get("issueId") if any(i.get("id") == r.get("issueId") for i in iss) else ""
    return QqForm(rid=rid or None, values=v, lists={
        "recur": recur,
        "lines": list(dict.fromkeys(js_str(x.get("line")) for x in al if truthy(x.get("line")))),
        "depts": list(dict.fromkeys(js_str(x.get("dept")) for x in al if truthy(x.get("dept")))),
        "issues": [("", "없음")] + [(i.get("id"), f"{_e(i.get('no'))} · {_t(i.get('title'))}") for i in iss]})


def part_fill(db: Db, f: QqForm) -> None:
    """품번을 고르면 비어 있는 품명 · 차종을 기준정보에서 채움 (v6 qqPartFill)."""
    pn = js_trim(f.values.get("partNo", ""))
    p = next((x for x in db.c["parts"] if x.get("partNo") == pn), None) if pn else None
    if not p:
        return
    if not js_trim(f.values.get("part", "")):
        f.values["part"] = _t(p.get("name"))
    if not js_trim(f.values.get("model", "")):
        f.values["model"] = _t(p.get("model"))


def _vals(f: QqForm) -> dict:
    g = {k: js_trim(f.values.get(k, "") or "") for k in (*TEXT, *DATES, "recur", "issueId")}
    return {"date": g["date"], "partNo": g["partNo"], "part": g["part"], "model": g["model"], "line": g["line"],
            "recur": "재발" if g["recur"] == "재발" else "일시", "dept": g["dept"], "owner": g["owner"], "issue": g["issue"],
            "action": g["action"], "fc": g["fc"], "ac": g["ac"], "cc": g["cc"], "issueId": g["issueId"]}


def check(db: Db, f: QqForm) -> str:
    """저장 전 확인 (v6 saveQrqc 의 toast 순서)."""
    o = _vals(f)
    if not o["date"]:
        return "발견일자를 입력하세요"
    if o["date"] > db.today:
        return "발견일자는 오늘 이후일 수 없습니다"
    if not o["part"]:
        return "품명을 입력하세요"
    if not o["line"]:
        return "발견장소를 입력하세요"
    if not o["issue"]:
        return "문제내용을 입력하세요"
    if o["ac"] and o["ac"] > db.today:
        return "실제 완료일자는 오늘 이후일 수 없습니다"
    return ""


def save_qrqc(db: Db, f: QqForm, now: str | None = None, now_min: str | None = None, ids: list[str] | None = None,
              pin: dict | None = None) -> Built:
    """v6 saveQrqc. ids: 새 기록 · 기록의 번호 (시험용).
    pin = {id, no}: 새 등록이 일부만 저장된 뒤 다시 저장할 때 — 같은 번호 · 같은 기록을 고쳐 쓰고, 빠진 연결 · 기록만 더함."""
    now, now_min = now or now_iso(), now_min or db.now_min()
    ids = list(ids or [])
    nid = lambda: ids.pop(0) if ids else uid()  # noqa: E731
    err = check(db, f)
    if err:
        return Built(error=err)
    o = _vals(f)
    by = me(db)
    colls = _work_copy(db)
    colls["qrqcs"] = copy.deepcopy(db.c["qrqcs"])
    colls["issues"] = copy.deepcopy(db.c["issues"])
    if f.rid:
        r = next((x for x in colls["qrqcs"] if x.get("id") == f.rid), None)
        if not r:
            return Built(error="이 건을 찾을 수 없습니다")
        was = r.get("ac")
        r.update(o)
        if not truthy(was) and o["ac"]:
            qq_log(r, "종결", f"실제 완료일자 {o['ac']}", by, now, now_min, nid())
        elif truthy(was) and not o["ac"]:
            qq_log(r, "다시 열기", "실제 완료일자 삭제", by, now, now_min, nid())
    else:
        pin = pin or {}
        ex = next((x for x in colls["qrqcs"] if x.get("id") == pin.get("id")), None) if pin.get("id") else None
        if ex:                                      # 앞서 저장된 새 기록 — 같은 기록을 고쳐 씀 ('등록' 기록은 이미 있음)
            r, was = ex, ex.get("ac")
            r.update(o)
            no = r.get("no")
        else:
            no = pin.get("no") or gen_doc_no(db, "qrqc", o["date"], [(x.get("no"), (js_str(x.get("date")) if truthy(x.get("date")) else "")[:10])
                                                                    for x in db.c["qrqcs"]])
            r = {"id": pin.get("id") or nid(), "no": no, **o, "crit": {}, "logs": [], "createdAt": now}
            qq_norm(r)
            qq_log(r, "등록", f"발견 {o['date']} · {o['line']} · {qq_one_line(o['issue'])}", by, now, now_min, nid())
            was = ""
        iss = next((i for i in colls["issues"] if i.get("id") == o["issueId"]), None) if o["issueId"] else None
        t_iss = f"신속대응 등록 — {no}"
        if iss and not any(isinstance(lg, dict) and lg.get("kind") == "분류" and lg.get("text") == t_iss and not truthy(lg.get("void"))
                           for lg in (iss.get("logs") or [])):
            IF.iss_log(iss, "분류", t_iss, by, now, now_min, nid())
            _touch(iss, now)
        if o["ac"] and not truthy(was):
            qq_log(r, "종결", f"실제 완료일자 {o['ac']}", by, now, now_min, nid())
        if not ex:
            colls["qrqcs"].append(r)
    _touch(r, now)
    _after_save(db, colls, db.today, now)
    changes = _changed(db, colls)
    owners = list(db.settings.get("owners") or [])
    if o["owner"] and o["owner"] not in owners:
        st = copy.deepcopy(db.settings)
        st["owners"] = owners + [o["owner"]]
        changes.append(("doc", "settings", st))
    return Built(changes=changes, record=r, message="" if f.rid else f"{r['no']} 등록 — Exit Criteria 항목과 조치 · 진행 기록을 남기세요")


# ---- 상세 창 ----
def detail(db: Db, rid: str, order: list[str] | None = None) -> dict:
    """상세 창 (v6 qqShow 의 제목 · qqDetailHTML)."""
    r = db.by_id("qrqcs", rid)
    if not r:
        return {}
    pn = _t(r.get("partNo"))
    p = next((x for x in db.c["parts"] if x.get("partNo") == pn), None)
    iss = db.by_id("issues", r.get("issueId")) if truthy(r.get("issueId")) else None
    ds = qq_defs(db, r)
    order = order or []
    pos = order.index(rid) if rid in order else -1
    kv = [("발견", _t(r.get("date")) or "-", _t(r.get("line")), ""),
          ("품목", _t(r.get("partNo")) or "품번 없음", " · ".join(x for x in (_t(r.get("model")), sup_name(db, p.get("supplierId")) if p else "") if x), ""),
          ("주관부서 · 담당", " · ".join(x for x in (_t(r.get("dept")), _t(r.get("owner"))) if x) or "-", "", ""),
          ("완료일자", f"{_e(r.get('ac'))} 완료" if truthy(r.get("ac")) else f"예상 {_t(r.get('fc')) or '-'}",
           ("고객 " + js_str(r["cc"])) if truthy(r.get("cc")) else "", "ok" if truthy(r.get("ac")) else "")]
    if iss:
        kv.append(("관련 이슈", _e(iss.get("no")), _t(iss.get("title")), "issue:" + str(iss.get("id"))))
    cs = QR.case_of(db, r)
    if cs:
        kv.append(("RCA", _e(cs.get("CaseNo")), QR.case_text(cs), "case:" + str(cs.get("id"))))
    linked = QR.keys_of(db, r)
    acts = [a for a in db.c["actions"] if a.get("CaseId") == cs.get("id")] if cs else []
    cards = []
    for c in QQ_CRIT:
        x = qq_c(r, c["k"])
        meta = " · ".join(y for y in (("확인 " + js_str(x["checker"])) if truthy(x.get("checker")) else "",
                                      f"첨부 {len(x['photos'])}" if _arr(x.get("photos")) else "") if y)
        cards.append({"k": c["k"], "title": f"{c['g']} · {c['l']}", "name": c["l"], "s": qq_shown(db, r, c), "plan": qq_plan(r, c)[5:], "base": qq_base(r, c)[5:], "over": qq_over(db, r, c),
                      "done": _t(x.get("done"))[5:], "meta": meta,
                      "note": QR.crit_note(cs, acts, c["k"]) if c["k"] in linked else qq_one_line(x.get("note")), "rca": c["k"] in linked})
    left = [c for c in sorted(QQ_CRIT, key=lambda c: (qq_plan(r, c), c["d"])) if not qq_fin(r, c["k"])] if not qq_done(r) and truthy(r.get("date")) else []
    late = [c for c in left if qq_over(db, r, c)]
    now = None                                     # 맨 위 안내: 가장 늦은 항목, 없으면 다음 항목 (v6 에 없음)
    if left:
        c = left[0]
        now = {"k": c["k"], "l": c["l"], "plan": qq_plan(r, c)[5:], "days": diff_days(db.today, qq_plan(r, c)), "more": max(0, len(late) - 1), "rca": c["k"] in linked}
    ov = qq_overall(db, r)
    return {"now": now, "title": f"{_e(r.get('no'))} 신속대응" + (f" ({pos + 1} / {len(order)})" if pos >= 0 else ""), "no": _e(r.get("no")), "ov": ov,
            "recur": r.get("recur") == "재발", "part": _t(r.get("part")), "kv": kv,
            "defects": [(d.get("id"), def_label(d)) for d in ds], "issue": _t(r.get("issue")), "action": _t(r.get("action")),
            "cards": cards, "prev": order[pos - 1] if pos > 0 else None, "next": order[pos + 1] if 0 <= pos < len(order) - 1 else None,
            "done": qq_done(r), "case": {"id": cs.get("id"), "no": _e(cs.get("CaseNo"))} if cs else None}


# ---- Exit Criteria 한 항목 적기 ----
@dataclass
class CritDraft:
    rid: str
    k: str
    s: str
    done: str
    checker: str
    note: str
    photos: list
    dirty: bool = False
    due: str = ""


CRIT_LOG = True      # 항목을 저장할 때 바뀐 내용을 진행 기록에 모두 남김 (2026-12-31 사용자). v6.1 은 상태가 바뀔 때만 — 골든 시험은 v61_rules 에서 끔


def crit_draft(db: Db, rid: str, k: str) -> CritDraft:
    """v6 qqDraftOf — 항목을 열었을 때의 칸 값."""
    r = db.by_id("qrqcs", rid) or {}
    x = qq_c(r, k)
    return CritDraft(rid=rid, k=k, s=qq_s(r, k), done=_t(x.get("done")), checker=_t(x.get("checker")), note=_t(x.get("note")),
                     photos=list(_arr(x.get("photos"))), due=qq_plan(r, QQ_CK[k]))


def crit_set(db: Db, d: CritDraft, key: str, v) -> None:
    """v6 qqSet — 완료(G)로 바꾸면 비어 있는 완료일자 · 확인자를 채움."""
    setattr(d, key, v)
    d.dirty = True
    if key == "s" and v == "G":
        if not d.done:
            d.done = db.today
        if not d.checker:
            d.checker = me(db)


def crit_edit(db: Db, d: CritDraft, key: str, v) -> None:
    """팝업에서 칸을 바꿈 — crit_set 에 더해 완료일자와 완료를 서로 맞춤 (v6 에 없음): 완료일자를 넣으면 완료, 미착수 · 실행 중으로 되돌리면 완료일자를 비움."""
    crit_set(db, d, key, v)
    if key == "done" and v and d.s != "G":
        crit_set(db, d, "s", "G")
    elif key == "s" and v in ("R", "Y"):
        d.done = ""


def _crit_log(c: dict, old: dict, new: dict, was: str, due0: str, due1: str) -> tuple[str, str]:
    """항목 저장의 진행 기록 (종류, 글) — 바뀐 것만. 바뀐 것이 없으면 ('', '')."""
    st = was != new["s"]
    head = f"{c['g']} {c['l']}"
    if st:
        head += f": {qq_sn(was)} → {qq_sn(new['s'])}{f' (완료일 {new['done']})' if new['s'] == 'G' and new['done'] else ''}"
    out = []
    if due0 != due1:
        out.append(f"기한 {due0 or '-'} → {due1 or '-'}")
    if _t(old.get("done")) != new["done"] and not (st and new["s"] == "G"):
        out.append(f"완료일 {_t(old.get('done')) or '-'} → {new['done'] or '-'}")
    if _t(old.get("checker")) != new["checker"]:
        out.append(f"확인자 {new['checker'] or '-'}")
    if _t(old.get("note")) != new["note"]:
        out.append(f"상세내용: {new['note'] or '-'}")
    a, b = _arr(old.get("photos")), new["photos"]
    add, rm = sum(1 for x in b if x not in a), sum(1 for x in a if x not in b)
    if add:
        out.append(f"첨부 {add}개 추가")
    if rm:
        out.append(f"첨부 {rm}개 뺌")
    if not st and not out:
        return "", ""
    return "상태 변경" if st else "항목 기록", "\n".join([head, *out])


def crit_save(db: Db, d: CritDraft, now: str | None = None, now_min: str | None = None, new_id: str | None = None) -> Built:
    """v6 qqCritSave — 상태가 바뀌면 기록에 '상태 변경'."""
    now, now_min = now or now_iso(), now_min or db.now_min()
    c = QQ_CK[d.k]
    if d.done and d.done > db.today:
        return Built(error="완료일자는 오늘 이후일 수 없습니다")
    colls = _work_copy(db)
    colls["qrqcs"] = copy.deepcopy(db.c["qrqcs"])
    r = next((x for x in colls["qrqcs"] if x.get("id") == d.rid), None)
    if not r:
        return Built(error="이 건을 찾을 수 없습니다")
    if d.k in QR.keys_of(db, r):
        return Built(error="이 항목은 RCA에서 적습니다")
    old, old_c, due0 = qq_s(r, d.k), copy.deepcopy(qq_c(r, d.k)), qq_plan(r, c)
    if not isinstance(r.get("crit"), dict):
        r["crit"] = {}
    r["crit"][d.k] = {"s": d.s, "done": d.done or "", "checker": js_trim(d.checker or ""), "note": js_trim(d.note or ""), "photos": list(d.photos)}
    if d.due and d.due != qq_base(r, c):         # 따로 정한 기한만 적음 — 같으면 발견일을 따라감
        r["crit"][d.k]["due"] = d.due
    if CRIT_LOG:
        kind, text = _crit_log(c, old_c, r["crit"][d.k], old, due0, qq_plan(r, c))
        if kind:
            qq_log(r, kind, text, me(db), now, now_min, new_id)
    elif old != d.s:
        qq_log(r, "상태 변경", f"{c['g']} {c['l']}: {qq_sn(old)} → {qq_sn(d.s)}{f' (완료일 {d.done})' if d.s == 'G' and d.done else ''}",
               me(db), now, now_min, new_id)
    _touch(r, now)
    _after_save(db, colls, db.today, now)
    return Built(changes=_changed(db, colls), record=r, message=f"{c['g']} {c['l']} 저장했습니다")


# ---- 삭제 ----
def delete_info(db: Db, rid: str) -> dict:
    r = db.by_id("qrqcs", rid) or {}
    ph = len(qq_file_ids(r))
    return {"title": f"{_e(r.get('no'))}을(를) 삭제할까요?",
            "items": [qq_title(r), f"Exit Criteria 9개 항목 · 기록 {qq_log_n(r)}건{f' · 첨부 {ph}개' if ph else ''} 함께 삭제"]}


def delete_qrqc(db: Db, rid: str, now: str | None = None) -> Built:
    """신속대응 삭제 (v6 delQrqc). 연결된 불량 · 이슈는 그대로 둠 (v6 도 같음). 첨부 파일은 남겨 둠 (첨부 저장소는 읽기만)."""
    now = now or now_iso()
    r = db.by_id("qrqcs", rid)
    if not r:
        return Built(error="이 건을 찾을 수 없습니다")
    colls = _work_copy(db)
    colls["qrqcs"] = [x for x in db.c["qrqcs"] if x.get("id") != rid]
    _after_save(db, colls, db.today, now)
    return Built(changes=_changed(db, colls) + [("qrqcs", rid, None)], message=f"{_e(r.get('no'))}을(를) 삭제했습니다")


# ---- 불량 등록 ----
def defect_preset(db: Db, rid: str) -> dict:
    """불량 등록 창에 채울 값 (v6 qqToDefect)."""
    import re
    r = db.by_id("qrqcs", rid) or {}
    p = next((x for x in db.c["parts"] if x.get("partNo") == or_(r.get("partNo"), "")), None)
    S = db.settings.get("sources") or []
    cont = qq_c(r, "cont")
    return {"date": r.get("date"), "source": next((x for x in S if re.search("공정|라인|조립", str(x))), S[0] if S else None),
            "partNo": or_(r.get("partNo"), ""), "partName": or_(r.get("part"), or_(p.get("name"), "") if p else ""),
            "supplierId": or_(p.get("supplierId"), "") if p else "", "model": or_(r.get("model"), or_(p.get("model"), "") if p else ""),
            "desc": " — ".join(x for x in (_t(r.get("issue")), f"발견 장소 {js_str(r['line'])}" if truthy(r.get("line")) else "") if x),
            "containment": or_(cont.get("note"), ""), "owner": or_(r.get("owner"), me(db)), "resp": "미정"}


def link_defect(db: Db, b: Built, rid: str, now: str | None = None, now_min: str | None = None, new_ids: list[str] | None = None) -> Built:
    """새 불량을 저장하는 묶음에 신속대응 연결을 더함 (v6 qqAfterDefect: 불량에 qrqcId, 신속대응에 defectIds · '연결' 기록).
    신속대응에 관련 이슈가 있으면 이슈에도 연결 (v6 issPend → issAfterDefect). 안내에 '· 신속대응 {번호}에 연결'."""
    now, now_min = now or now_iso(), now_min or db.now_min()
    ids = list(new_ids or [])
    r0 = db.by_id("qrqcs", rid)
    if not r0 or b.error or not b.record:
        return b
    d = copy.deepcopy(b.record)
    d["qrqcId"] = rid
    _touch(d, now)
    r = copy.deepcopy(r0)
    lid = ids.pop(0) if ids else None
    if d["id"] in _arr(r0.get("defectIds")):     # 이미 연결돼 있으면 (앞서 일부만 저장된 뒤 다시 저장) 신속대응은 그대로
        ch = [(c, k, d if (c, k) == ("defects", d["id"]) else x) for c, k, x in b.changes]
    else:
        r["defectIds"] = list(dict.fromkeys([*_arr(r.get("defectIds")), d["id"]]))
        qq_log(r, "연결", f"불량 등록 — {def_label(d)}", me(db), now, now_min, lid)
        _touch(r, now)
        ch = [(c, k, d if (c, k) == ("defects", d["id"]) else x) for c, k, x in b.changes if (c, k) != ("qrqcs", rid)]
        ch.append(("qrqcs", rid, r))
    order = ["suppliers", "parts", "defects", "ncrs", "receipts", "reviews", "cases", "actions", "issues", "qrqcs", "inspections", "saudits", "sapicks", "doc"]
    ch.sort(key=lambda x: order.index(x[0]) if x[0] in order else 99)
    msg = b.message + f" · 신속대응 {js_str(r.get('no'))}에 연결" if b.message else f"저장됨 · 신속대응 {js_str(r.get('no'))}에 연결"
    out = Built(changes=ch, record=d, message=msg, action=b.action, offer=b.offer)
    iid = r.get("issueId")
    if truthy(iid) and db.by_id("issues", iid):
        out = IF.link_defect(db, out, iid, now=now, now_min=now_min, new_id=ids.pop(0) if ids else None)
    return out


# ---- 이슈에서 신속대응 등록 ----
def issue_preset(db: Db, iid: str) -> dict:
    """이슈 처리 방향 '신속대응' 이 채우는 값 (v6 issRoute 'qrqc')."""
    i = db.by_id("issues", iid) or {}
    pn = js_trim(js_str(i.get("partNo"))) if truthy(i.get("partNo")) else ""
    p = next((x for x in db.c["parts"] if x.get("partNo") == pn), None) if pn else None
    date = (js_str(i.get("at")) if truthy(i.get("at")) else "")[:10] or db.today
    return {"issueId": i.get("id"), "date": db.today if date > db.today else date,
            "partNo": p.get("partNo") if p else or_(i.get("partNo"), ""), "part": or_(p.get("name"), "") if p else "",
            "model": or_(p.get("model"), "") if p else "", "line": or_(i.get("loc"), ""),
            "issue": " — ".join(x for x in (_t(i.get("title")), _t(i.get("desc"))) if x), "owner": or_(i.get("owner"), me(db))}


