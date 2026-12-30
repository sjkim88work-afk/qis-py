"""이미 등록한 불량을 골라 이슈 · 신속대응 · 정기검사에 연결 (v6.1 에는 없음 — 거기서는 그 창에서 새로 등록한 불량만 연결됨).

- 고르기 목록: 이 건에 연결된 불량이 먼저, 그다음 같은 품번, 그다음 발생일 최근 순. 다른 건에 연결된 불량은 나오지 않음
  (불량 하나는 이슈 · 신속대응 · 정기검사마다 한 건에만 이어짐). 정기검사는 같은 품번의 불량만, 하나만 고름.
- 저장: 새 불량을 등록할 때와 같은 칸 (이슈 defectIds ↔ 불량 issueId, 신속대응 defectIds ↔ 불량 qrqcId, 검사 defectId) 을 바꾸고,
  이슈 · 신속대응에는 '불량 연결' · '불량 연결 해제' 기록을 남김.
- 신속대응에 관련 이슈가 있으면 아직 이슈가 없는 불량은 그 이슈에도 연결 (새로 등록할 때와 같음). 신속대응에서 빼도 이슈 연결은 그대로.
"""
from __future__ import annotations

import copy

from . import issue_form as IF
from . import qrqc_form as QF
from .defect_form import Built, _after_save, _changed, _work_copy, now_iso
from .js import js_str, locale_num, num, or_, s, truthy
from .model import Db
from .progress import def_label, sup_name

KINDS = {"issue": "issues", "qrqc": "qrqcs", "insp": "inspections"}
HEAD = ["연결", "발생일", "품번 · 품명", "유형", "수량", "협력사", "NCR"]
MAX = 300


def _arr(v) -> list:
    return v if isinstance(v, list) else []


def _s(v) -> str:
    return js_str(v) if truthy(v) else ""


def current(db: Db, kind: str, rid: str) -> list[dict]:
    """이 건에 연결된 불량."""
    r = db.by_id(KINDS[kind], rid) or {}
    if kind == "issue":
        ids = _arr(r.get("defectIds"))
        return [d for d in db.defects if d.get("id") in ids or d.get("issueId") == rid]
    if kind == "qrqc":
        return QF.qq_defs(db, r)
    d = db.by_id("defects", r["defectId"]) if truthy(r.get("defectId")) else None
    return [d] if d else []


def _taken(db: Db, kind: str, rid: str) -> set:
    """이 종류의 다른 건에 이미 연결된 불량 id (지워진 건의 번호가 남은 것은 셈하지 않음)."""
    if kind == "insp":
        return {r.get("defectId") for r in db.c["inspections"] if r.get("id") != rid and truthy(r.get("defectId"))}
    key = "issueId" if kind == "issue" else "qrqcId"
    others = {r.get("id"): r for r in db.c[KINDS[kind]] if r.get("id") != rid}
    return {x for r in others.values() for x in _arr(r.get("defectIds"))} | {d.get("id") for d in db.defects if d.get(key) in others}


def choices(db: Db, kind: str, rid: str, q: str = "") -> dict:
    """고르기 목록 {rows: [{id, on, cells}], more: 넘친 수, title, help, one: 하나만 고르는지}."""
    r = db.by_id(KINDS[kind], rid) or {}
    on = [d.get("id") for d in current(db, kind, rid)]
    pn = _s(r.get("partNo"))
    out = _taken(db, kind, rid) - set(on)
    ds = [d for d in db.defects if d.get("id") not in out and (kind != "insp" or d.get("id") in on or _s(d.get("partNo")) == pn)]
    ncrs = {n.get("id"): n for n in db.ncrs}
    rows = []
    for d in ds:
        n = ncrs.get(d.get("ncrId")) if truthy(d.get("ncrId")) else None
        c = [_s(d.get("date")), " ".join(x for x in (_s(or_(d.get("partNo"), d.get("fgNo"))), _s(or_(d.get("partName"), d.get("fgName")))) if x) or "품번 미정",
             _s(d.get("type")), locale_num(num(d.get("qty"))), sup_name(db, d.get("supplierId")), _s(n.get("no")) if n else ""]
        rows.append({"id": d.get("id"), "on": d.get("id") in on, "same": bool(pn) and _s(d.get("partNo")) == pn, "cells": c,
                     "find": " ".join([*c, _s(d.get("desc")), _s(d.get("lot"))]).lower()})
    words = q.lower().split()
    rows = [x for x in rows if all(w in x["find"] for w in words)]
    rows.sort(key=lambda x: s(x["cells"][0]), reverse=True)
    rows.sort(key=lambda x: (not x["on"], not x["same"]))
    no = _s(r.get("no")) if kind != "insp" else f"{_s(r.get('partNo'))} {_s(r.get('date'))} 정기검사"
    hlp = ("같은 품번의 불량만 나옵니다. 하나를 고르세요." if kind == "insp" else
           "이 건에서 나온 불량에 표시하세요. 표시를 빼면 연결이 풀리고, 불량 기록은 지워지지 않습니다.")
    what = {"issue": "이슈", "qrqc": "신속대응", "insp": "정기검사"}[kind]
    return {"rows": rows[:MAX], "more": max(0, len(rows) - MAX), "title": f"{no} — 등록된 불량 연결", "one": kind == "insp",
            "help": f"{hlp} 다른 {what}에 연결된 불량은 나오지 않습니다."}


def set_links(db: Db, kind: str, rid: str, ids: list, now: str | None = None, now_min: str | None = None) -> Built:
    """연결된 불량을 ids 로 맞춤. 바뀐 것이 없으면 changes 가 빔."""
    now, now_min = now or now_iso(), now_min or db.now_min()
    if not db.by_id(KINDS[kind], rid):
        return Built(error="이 건을 찾을 수 없습니다 (다른 곳에서 삭제됨)")
    old = [d.get("id") for d in current(db, kind, rid)]
    ids = [i for i in dict.fromkeys(ids) if db.by_id("defects", i)]
    add, cut = [i for i in ids if i not in old], [i for i in old if i not in ids]
    if not add and not cut:
        return Built()
    if set(add) & _taken(db, kind, rid):
        return Built(error="고른 불량이 그사이 다른 건에 연결되었습니다. 창을 닫고 다시 고르세요.")
    if kind == "insp" and len(ids) > 1:
        return Built(error="정기검사에는 불량 하나만 연결할 수 있습니다")
    colls = _work_copy(db)
    for k in ("issues", "qrqcs", "inspections"):
        colls[k] = copy.deepcopy(db.c[k])
    r = next(x for x in colls[KINDS[kind]] if x.get("id") == rid)
    ds = {d.get("id"): d for d in colls["defects"]}
    if kind == "insp":
        r["defectId"] = ids[0] if ids else ""
    else:
        key = "issueId" if kind == "issue" else "qrqcId"
        log = (lambda t: IF.iss_log(r, "분류", t, IF.me(db), now, now_min)) if kind == "issue" else \
            (lambda t: QF.qq_log(r, "연결", t, QF.me(db), now, now_min))
        for i in cut:
            if ds[i].get(key) == rid:
                ds[i].pop(key)
                IF._touch(ds[i], now)
            log(f"불량 연결 해제 — {def_label(ds[i])}")
        for i in add:
            ds[i][key] = rid
            IF._touch(ds[i], now)
            log(f"불량 연결 — {def_label(ds[i])}")
        r["defectIds"] = [i for i in _arr(r.get("defectIds")) if i not in cut and i not in add] + add
        if kind == "qrqc":
            _to_issue(db, colls, r, [ds[i] for i in add], now, now_min)
    IF._touch(r, now)
    _after_save(db, colls, db.today, now)
    msg = " · ".join(x for x in (f"불량 {len(add)}건을 연결했습니다" if add else "", f"불량 {len(cut)}건의 연결을 풀었습니다" if cut else "") if x)
    return Built(changes=_changed(db, colls), record=r, message=msg)


def _to_issue(db: Db, colls: dict, r: dict, ds: list[dict], now: str, now_min: str) -> None:
    """신속대응의 관련 이슈에도 — 아직 (살아 있는) 이슈가 없는 불량만."""
    i = next((x for x in colls["issues"] if x.get("id") == r.get("issueId")), None) if truthy(r.get("issueId")) else None
    if not i:
        return
    live = {x.get("id") for x in colls["issues"]}
    owned = {x for y in colls["issues"] for x in _arr(y.get("defectIds"))}
    new = [d for d in ds if d.get("issueId") not in live and d.get("id") not in owned]
    for d in new:
        d["issueId"] = i["id"]
        IF.iss_log(i, "분류", f"불량 연결 — {def_label(d)}", IF.me(db), now, now_min)
    if new:
        i["defectIds"] = _arr(i.get("defectIds")) + [d["id"] for d in new]
        IF._touch(i, now)


