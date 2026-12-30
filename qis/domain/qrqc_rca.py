"""신속대응 ↔ RCA 연결 (v6.1 에 없던 기능 — 2026-12-31).

· handover(): 신속대응에서 'RCA로 넘기기' — 적은 내용으로 새 RCA 를 만들거나, 같은 이슈 · 불량에서 이미 만든 RCA 에 잇는다 (빈 칸만 채움).
· 넘긴 뒤에는 KEYS 의 항목 (원인분석 · 개선조치 · 실수방지 · 검증 · PFMEA/CP · 표준작업) 을 RCA 에만 적고, 신속대응의 상태 · 완료일은 RCA 를 따른다
  (sync_all — 저장할 때와 읽을 때, rca_sync.cz_sync_all 끝에서). 봉쇄조치 · 계층적 공정감사 · 교훈 반영은 신속대응에 그대로 적는다.
· 넘길 때 이미 완료 · 해당 없음인 항목은 따르지 않는다 (끝낸 일이 다시 미착수로 바뀌지 않게). 그 내용도 RCA 에는 옮긴다.

연결은 신속대응 기록에만 적는다: caseId (RCA), rcaKeys (RCA 를 따르는 항목). RCA 가 지워지거나 취소되면 항목은 다시 신속대응에서 적는다.
"""
from __future__ import annotations

import copy
from collections.abc import Callable

from .js import has, js_trim, or_, truthy
from .model import Db
from .qrqc import QQ_CK, QQ_CRIT, _t, qq_c, qq_done, qq_fin, qq_one_line, qq_plan, qq_s, qq_title

KEYS = ("rca", "act", "ep", "ver", "pfmea", "sw")
TAB = {"rca": "cause", "act": "actions", "ep": "verify", "ver": "verify", "pfmea": "close", "sw": "close"}     # RCA 창에서 그 항목을 적는 탭
STAGE = {"rca": "원인분석", "act": "대책", "ep": "대책", "ver": "효과검증", "pfmea": "표준화", "sw": "표준화"}
FIX_CATS = ("발생대책", "유출대책", "시스템대책")


# ---- 연결 보기 ----
def case_of(db: Db, r: dict | None) -> dict | None:
    """이 신속대응이 따르는 RCA (없거나 지웠거나 취소했으면 None)."""
    c = db.by_id("cases", r["caseId"]) if r and truthy(r.get("caseId")) else None
    return c if c and c.get("Status") != "취소" else None


def keys_of(db: Db, r: dict | None) -> list[str]:
    """지금 RCA 를 따르는 항목."""
    ks = r.get("rcaKeys") if r and case_of(db, r) else None
    return [k for k in KEYS if k in ks] if isinstance(ks, list) else []


def qrqcs_of(db: Db, cid: str) -> list[dict]:
    """이 RCA 로 넘긴 신속대응."""
    return [r for r in db.c["qrqcs"] if truthy(cid) and r.get("caseId") == cid]


def case_text(c: dict) -> str:
    st = _t(c.get("Status"))
    return st if st in ("종결", "보류") else f"{_t(c.get('Stage'))} 단계"


# ---- RCA → 항목의 상태 ----
def _left(c: dict, stage: str) -> str:
    """그 단계를 마치고 넘어간 날 (이력의 마지막 것)."""
    from .rca_case import _ix
    L = [x for x in (c.get("Log") or []) if isinstance(x, dict) and x.get("from") == stage and _ix(x.get("to")) > _ix(stage)]
    return _t(L[-1].get("date")) if L else ""


def _docs(c: dict, docs: tuple[str, ...]) -> tuple[str, str]:
    from .contain import sd_of_case
    d = [sd_of_case(c)[k] for k in docs]
    st = [x["st"] for x in d]
    if all(x == "해당없음" for x in st):
        return "NA", ""
    if all(x in ("완료", "해당없음") for x in st):
        return "G", max(_t(x["date"]) for x in d)
    return ("Y" if any(truthy(x) for x in st) else "R"), ""


def crit_state(c: dict, acts: list[dict], k: str) -> tuple[str, str]:
    """RCA 로 본 항목 k 의 (상태, 완료일 — 모르면 '')."""
    from .rca_case import _ix, path
    past, on = _ix(c.get("Stage")) > _ix(STAGE[k]), STAGE[k] in path(c)
    live = [a for a in acts if a.get("ActionStatus") != "취소"]
    s, done = "R", ""
    if k == "rca":
        s = "G" if past and (on or has(c.get("CauseOccur"))) else "Y"           # 넘긴 때부터 원인분석은 진행 중
        done = _left(c, STAGE[k])
    elif k == "act":
        L = [a for a in live if a.get("Category") in FIX_CATS]
        cats = {a.get("Category") for a in L}
        if L:
            s = "G" if all(a.get("ActionStatus") == "완료" for a in L) and (past or {"발생대책", "유출대책"} <= cats) else "Y"
            done = max(_t(a.get("DoneDate")) for a in L)
        elif past and on:                                  # 협력사 대책서로 대책을 갈음한 건
            s, done = "G", _left(c, STAGE[k])
    elif k == "ep":
        pk = c.get("PokaYoke")
        s = {"적용완료": "G", "미적용": "NA" if has(c.get("PokaYokeReason")) else "Y", "검토중": "Y"}.get(pk, "R") if isinstance(pk, str) else "R"
    elif k == "ver":
        if c.get("VerifyResult") in ("합격", "조건부"):
            s, done = "G", _t(c.get("VerifyEnd"))
        elif c.get("VerifyResult") == "불합격" or has(c.get("VerifyStart")) or any(a.get("Category") == "효과검증" for a in live):
            s = "Y"
    elif k == "pfmea":
        s, done = _docs(c, ("fmea", "cp"))
    elif k == "sw":
        s, done = _docs(c, ("ws",))
        if s in ("G", "NA") and any(a.get("Category") == "교육" and a.get("ActionStatus") != "완료" for a in live):
            s = "Y"                                         # 훈련이 남음
    if s == "R" and c.get("Status") == "종결":              # 이 등급에서는 거치지 않는 단계
        s = "NA"
    return s, done if s == "G" else ""


def crit_note(c: dict, acts: list[dict], k: str) -> str:
    """항목 카드에 보일 RCA 내용 한 줄."""
    from .contain import sd_of_case
    if k == "rca":
        return qq_one_line(c.get("CauseOccur"))
    if k == "act":
        L = [a for a in acts if a.get("Category") in FIX_CATS and a.get("ActionStatus") != "취소"]
        return f"대책 {sum(1 for a in L if a.get('ActionStatus') == '완료')}/{len(L)}건 완료" if L else ""
    if k == "ep":
        return " · ".join(x for x in (_t(c.get("PokaYoke")), _t(c.get("PokaYokeType"))) if x)
    if k == "ver":
        return _t(c.get("VerifyResult"))
    sd = sd_of_case(c)
    lab = lambda x: _t(sd[x]["st"]) or "미정"  # noqa: E731
    return f"FMEA {lab('fmea')} · 관리계획서 {lab('cp')}" if k == "pfmea" else f"작업표준 {lab('ws')}"


def sync_all(colls: dict, today: str, now: str) -> None:
    """넘긴 신속대응의 항목 상태 · 완료일을 RCA 에 맞춤 (바뀐 기록만 새 사본으로). 상세내용 · 확인자 · 첨부는 그대로 둠."""
    Q = colls.get("qrqcs") or []
    if not any(truthy(r.get("caseId")) for r in Q):
        return
    cby = {c.get("id"): c for c in colls.get("cases", [])}
    aby: dict = {}
    for a in colls.get("actions", []):
        aby.setdefault(a.get("CaseId"), []).append(a)
    out, any_ch = [], False
    for r in Q:
        c = cby.get(r.get("caseId")) if truthy(r.get("caseId")) else None
        ks = r.get("rcaKeys")
        if c and c.get("Status") != "취소" and isinstance(ks, list):
            y = None
            for k in KEYS:
                if k not in ks:
                    continue
                s, done = crit_state(c, aby.get(c.get("id"), []), k)
                x = qq_c(r, k)
                if s == "G":
                    done = min(done or (_t(x.get("done")) if x.get("s") == "G" else "") or today, today)
                if x.get("s") != s or _t(x.get("done")) != done:
                    y = y or copy.deepcopy(r)
                    y["crit"][k] = {"checker": "", "note": "", "photos": [], **copy.deepcopy(x), "s": s, "done": done}
            if y:
                y["updatedAt"] = now
                r, any_ch = y, True
        out.append(r)
    if any_ch:
        colls["qrqcs"] = out


# ---- 넘기기 ----
def _defs(colls_or_db, r: dict) -> list[dict]:
    L = colls_or_db.c["defects"] if isinstance(colls_or_db, Db) else colls_or_db["defects"]
    ids = r.get("defectIds") if isinstance(r.get("defectIds"), list) else []
    return [d for d in L if d.get("qrqcId") == r.get("id") or d.get("id") in ids]


def _found(db: Db, r: dict) -> dict | None:
    """같은 불량 · 이슈에서 이미 만든, 끝나지 않은 RCA (다른 신속대응이 쓰는 것은 뺌)."""
    i = db.by_id("issues", r.get("issueId")) if truthy(r.get("issueId")) else None
    ids = [d.get("caseId") for d in _defs(db, r)] + (list(i["caseIds"]) if i and isinstance(i.get("caseIds"), list) else [])
    for cid in ids:
        c = db.by_id("cases", cid) if truthy(cid) else None
        if c and c.get("Status") not in ("종결", "취소") and not any(x.get("id") != r.get("id") for x in qrqcs_of(db, cid)):
            return c
    return None


def plan(db: Db, rid: str) -> dict:
    """할 일: '' (없거나 끝난 건) · open (이미 넘김) · attach (있는 RCA 에 이음) · new. attach · new 는 ask 를 물은 뒤 handover."""
    r = db.by_id("qrqcs", rid)
    if not r:
        return {"kind": ""}
    c = case_of(db, r)
    if c:
        return {"kind": "open", "case": c}
    if qq_done(r):
        return {"kind": ""}
    ks = [k for k in KEYS if not qq_fin(r, k)]
    items = [qq_title(r)]
    if ks:
        items.append("RCA에서 적을 항목: " + ", ".join(QQ_CK[k]["l"] for k in ks))
    items.append("신속대응에 계속 적을 항목: " + ", ".join(x["l"] for x in QQ_CRIT if x["k"] not in ks))
    c = _found(db, r)
    if c:
        return {"kind": "attach", "case": c, "ask": {
            "title": f"{_t(c.get('CaseNo'))} RCA로 넘길까요?", "msg": "같은 이슈 · 불량으로 만든 RCA가 이미 있습니다. 새로 만들지 않고 그 RCA의 빈 칸만 채워 연결합니다.",
            "items": items, "note": "", "ok": "RCA로 넘기기"}}
    return {"kind": "new", "ask": {"title": "RCA로 넘길까요?", "msg": "신속대응에 적은 내용으로 새 RCA를 만들고 연결합니다.",
                                   "items": items, "note": "첨부 파일은 신속대응에 그대로 있습니다.", "ok": "RCA로 넘기기"}}


def _fields(db: Db, r: dict, ds: list[dict]) -> dict:
    """신속대응에 적은 내용 → RCA 칸."""
    from .rca_case import me
    from .rca_new import build_from
    o: dict = {}
    if ds:
        b, _ = build_from(db, ds, None)
        o = {k: b[k] for k in ("DefectType", "DefectQty", "SevS", "ImpI", "Tier", "TierReason", "Response", "Disposition", "RcaScope", "SupplierId")}
        if "CauseOccur" in b:
            o["CauseOccur"] = b["CauseOccur"]
    p = next((x for x in db.c["parts"] if x.get("partNo") == js_trim(_t(r.get("partNo")))), None) if js_trim(_t(r.get("partNo"))) else None
    x = {k: qq_c(r, k) for k in QQ_CK}
    note = {k: js_trim(_t(x[k].get("note"))) for k in QQ_CK}
    st = {k: qq_s(r, k) for k in QQ_CK}
    o.update({
        "Title": qq_title(r), "Origin": "공정", "PartId": p.get("id") if p else "",
        "SupplierId": or_(o.get("SupplierId"), p.get("supplierId") if p else None, ""),
        "Description": "\n".join(y for y in (
            _t(r.get("issue")), f"[발견 장소] {_t(r.get('line'))}" if truthy(r.get("line")) else "",
            f"[봉쇄조치] {note['cont']}" if note["cont"] else "", f"[조치사항] {_t(r.get('action'))}" if truthy(r.get("action")) else "") if y),
        "Owner": or_(r.get("owner"), me(db)), "ContainDate": _t(x["cont"].get("done")) if st["cont"] == "G" else "",
        "ContainScope": qq_one_line(note["cont"]), "IssueId": _t(r.get("issueId"))})
    if note["rca"]:
        o["CauseOccur"] = note["rca"]
    if st["ep"] != "R":
        o["PokaYoke"] = {"G": "적용완료", "NA": "미적용"}.get(st["ep"], "검토중")
        if st["ep"] == "NA":
            o["PokaYokeReason"] = qq_one_line(note["ep"])
    na = []
    for k, cols in (("pfmea", (("FMEAUpdate", "FMEADate"), ("CPUpdate", "CPDate"))), ("sw", (("WSUpdate", "WSDate"),))):
        if st[k] == "R":
            continue
        for up, dt in cols:
            o[up] = {"G": "완료", "NA": "해당없음"}.get(st[k], "필요")
            if st[k] == "G":
                o[dt] = _t(x[k].get("done"))
        if st[k] == "NA" and note[k]:
            na.append(note[k])
    if na:
        o["DocNAReason"] = "\n".join(na)
    return o


# 적은 글을 RCA 조치 한 줄로: 항목 → 구분
ACT_CAT = {"act": "발생대책", "ep": "유출대책", "ver": "효과검증", "pfmea": "문서개정", "sw": "문서개정"}


def _acts(r: dict, me: str) -> list[dict]:
    out = []
    for k, cat in ACT_CAT.items():
        x, s = qq_c(r, k), qq_s(r, k)
        t = qq_one_line(x.get("note")) or (QQ_CK[k]["l"] if s == "Y" and k in ("act", "ver") else "")      # 진행 중인데 글이 없으면 항목 이름으로
        if not t or s == "NA":
            continue
        out.append({"Title": t, "Category": cat, "Assignee": or_(r.get("owner"), me), "ExternalOwner": "", "DueDate": qq_plan(r, QQ_CK[k]),
                    "DoneDate": _t(x.get("done")) if s == "G" else "", "ActionStatus": {"G": "완료", "Y": "진행"}.get(s, "대기")})
    return out


def handover(db: Db, rid: str, now: str | None = None, now_min: str | None = None, new_id: Callable[[], str] | None = None, seq0=0):
    """'RCA로 넘기기' 의 저장 묶음 (rca_case.Done, ret = 연 RCA). 물은 뒤에 부름."""
    from .defect_form import _work_copy, now_iso, uid
    from .issue_form import iss_log
    from .qrqc_form import qq_log
    from .rca_case import Done, me, tier_auto
    from .rca_new import _attach, _create, _done, _touch
    now, now_min, new_id = now or now_iso(), now_min or db.now_min(), new_id or uid
    pl = plan(db, rid)
    if pl["kind"] not in ("attach", "new"):
        return Done(ret=pl["case"]["id"] if pl["kind"] == "open" else None)
    colls = _work_copy(db)
    colls["qrqcs"] = copy.deepcopy(db.c["qrqcs"])
    colls["issues"] = copy.deepcopy(db.c["issues"])
    r = next(x for x in colls["qrqcs"] if x.get("id") == rid)
    ds = [d for d in _defs(colls, r) if not (truthy(d.get("caseId")) and db.by_id("cases", d["caseId"]))]
    o = _fields(db, r, ds)
    seq = seq0
    if pl["kind"] == "new":
        c, seq = _create(db, colls, {**o, "DefectIds": [d["id"] for d in ds]}, now, new_id, seq0)
    else:
        c = next(x for x in colls["cases"] if x.get("id") == pl["case"]["id"])
        blank = {"Disposition": "미정"}
        for k, v in o.items():
            if k in ("Tier", "TierReason"):                 # 등급은 S × I 로 다시 셈 (아래)
                continue
            if has(v) and (not has(c.get(k)) or c.get(k) == blank.get(k)):
                c[k] = v
        if not has(c.get("Tier")):
            c["Tier"] = tier_auto(c)
        c["DefectIds"] = list(dict.fromkeys([*(c.get("DefectIds") or []), *(d["id"] for d in ds)]))
    _attach(colls, c, ds, None, now)
    for a in _acts(r, me(db)):
        a = {**a, "id": new_id(), "CaseId": c["id"]}
        _touch(a, now)
        colls["actions"].append(a)
    if not isinstance(c.get("Log"), list):
        c["Log"] = []
    c["Log"].append({"at": now, "date": db.today, "by": me(db), "type": "연결", "text": f"신속대응 {_t(r.get('no'))}에서 넘겨받음"})
    _touch(c, now)
    r["caseId"], r["rcaKeys"] = c["id"], [k for k in KEYS if not qq_fin(r, k)]
    qq_log(r, "연결", f"RCA로 넘김 — {c['CaseNo']}", me(db), now, now_min, new_id())
    _touch(r, now)
    i = next((x for x in colls["issues"] if x.get("id") == r.get("issueId")), None) if truthy(r.get("issueId")) else None
    if i is not None and c["id"] not in (i.get("caseIds") or []):
        i["caseIds"] = [*(i.get("caseIds") or []), c["id"]]
        iss_log(i, "분류", f"RCA 요청 — {c['CaseNo']}", me(db), now, now_min, new_id())
        _touch(i, now)
    return _done(db, colls, now, f"{c['CaseNo']} RCA로 넘겼습니다", c["id"], seq)


def release(colls: dict, cid: str, touch: Callable[[dict], None]) -> None:
    """RCA 를 지울 때 — 연결을 풀어 항목을 다시 신속대응에서 적게 함 (상태는 마지막 값 그대로)."""
    if any(r.get("caseId") == cid for r in colls["qrqcs"]):
        colls["qrqcs"] = copy.deepcopy(colls["qrqcs"])
        for r in colls["qrqcs"]:
            if r.get("caseId") == cid:
                r["caseId"], r["rcaKeys"] = "", []
                touch(r)
