"""이슈 — 등록 · 수정 창, 상세 창의 처리 방향 · 종결 · 다시 열기 · 삭제, 불량 등록과 연결 (v6.1 issue/11-issue.js
editIssue · saveIssue · issDetailHTML · issRoute · issAfterDefect · issReopen · delIssue · issLog, ncr/17f ncrAfterClose 의 이슈 안내).

창은 칸 값(글자)만 다루고, 저장할 묶음은 여기서 만든다 (db 는 바꾸지 않음 — 저장한 뒤 Db.put). 결과가 v6.1 과 같은지는
tests/test_issue_form_golden.py.
아직 없는 것: 사진 붙이기 (있던 사진은 그대로 둠), '신속대응' (4단계-다). 처리 방향의 'RCA 요청' 은 qis/domain/rca_new.py (6단계-가4).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from . import issue as I
from . import rules as R
from .defect_form import _HTML_NUM, Built, _after_save, _changed, _html_date, _html_text, _work_copy, choice_list, now_iso, uid
from .js import js_str, js_trim, locale_num, num, or_, truthy
from .logs import dtp, now_local_min
from .model import TBANDS, Db
from .ncr_form import gen_doc_no
from .ncr_list import ST_CLS as NCR_ST_CLS
from .progress import sup_name

TEXT = ["title", "loc", "owner", "desc", "partNo", "containText", "shareTo"]
URG_MSG = ("즉시 조치(격리) 없이 저장할까요?", "긴급 · 특별특성 건입니다. 재고 · 재공 · 이송 중 물량을 막았는지 확인하세요 (IATF 8.7.1).")
ROUTES = [
    {"k": "defect", "l": "불량 등록", "w": "불량으로 확인됐을 때", "cta": "불량 등록 창 열기",
     "m": ["불량 등록 창 — 이슈의 품목 · 수량 · 현상 · 사진 · 격리 내용이 채워짐 (불량 유형 · 귀책 · 처리는 직접)",
           "저장하면 이 이슈의 후속 건으로 연결",
           "FAR 요청 · NCR 발행은 불량을 등록한 뒤 불량의 ‘다음 단계’에서 진행 (귀책 미정 → FAR 요청, 협력사 → NCR 발행)"]},
    {"k": "qrqc", "l": "신속대응", "w": "공정 문제를 봉쇄 → 교훈 반영까지 추적할 때", "cta": "신속대응 등록 창 열기",
     "m": ["신속대응 등록 창 — 이슈의 품목 · 발견 장소 · 현상이 채워짐", "저장하면 이 이슈의 후속 건으로 연결 · 신속대응에서 불량 등록도 이어서"]},
    {"k": "rca", "l": "RCA 요청", "w": "사내 원인이거나 큰 건일 때", "cta": "RCA 만들기",
     "m": ["RCA 1건 — 제목 · 현상 · 격리 내용 · 우선순위 복사, 이슈 기록은 이력에서 볼 수 있음", "불량이 따로 필요하면 ‘불량 등록’도 이어서"]},
    {"k": "close", "l": "종결", "w": "이상 없음 · 관찰만 필요할 때", "cta": "이슈 종결", "m": ["후속 건 없이 종결 — 사유가 기록에 남음 (다시 열 수 있음)"]},
]
ROUTE_BY = {r["k"]: r for r in ROUTES}


def me(db: Db) -> str:
    """v6 czMe — 설정의 첫 담당자."""
    o = db.settings.get("owners") or []
    return o[0] if o else ""


def _arr(v) -> list:
    return v if isinstance(v, list) else []


# ---- 기록 (프로그램이 남김) ----
def iss_log(i: dict, kind: str, text, by: str, now: str, now_min: str, new_id: str | None = None, at: str = "", band=None, who: str = "") -> None:
    """v6 issLog — 이슈에 기록 한 건 (등록 · 분류 · 종결 · 다시 열기 때)."""
    a = js_str(at) if truthy(at) else now_min
    x = {"id": new_id or uid(), "date": a[:10], "time": a[11:16], "band": "" if len(a) > 10 else (band if band in TBANDS else ""), "kind": kind,
         "party": who or "", "method": "", "text": js_str(text) if truthy(text) else "", "result": "", "photos": [], "by": by, "at": now}
    if kind in I.ISS_SYS:
        x["sys"] = True
    if not isinstance(i.get("logs"), list):
        i["logs"] = []
    i["logs"].append(x)


def _touch(r: dict, now: str) -> None:
    r["updatedAt"] = now
    if not truthy(r.get("createdAt")):
        r["createdAt"] = now


# ---- 등록 · 수정 창 ----
@dataclass
class IssueForm:
    iid: str | None
    values: dict                     # 칸 이름 → 보이는 글 (date · band · time · source · urg 포함)
    special: bool = False
    contain: bool = False
    lists: dict = field(default_factory=dict)


def open_form(db: Db, iid: str | None = None, now_min: str | None = None) -> IssueForm:
    """v6 editIssue — 새 이슈면 기본값 (지금 · 공정 · 높음 · 나), 아니면 기록에서."""
    S = db.settings
    src = S.get("sources") or []
    if iid:
        i = copy.deepcopy(db.by_id("issues", iid) or {})
    else:
        i = {"at": now_min or db.now_min(), "source": next((x for x in src if "공정" in str(x)), src[0] if src else ""), "urg": "높음",
             "owner": me(db), "special": False, "contain": False}
    lists = {"source": choice_list(src, i.get("source")), "urg": choice_list(I.ISS_URG, i.get("urg"))}
    at = _html_text(i.get("at"))
    t = at[11:16]
    v = {k: _html_text(i.get(k)) for k in TEXT if k != "shareTo"}
    v["shareTo"] = ""
    for k in ("title", "loc", "owner", "partNo", "containText"):       # 한 줄 칸 (input): 줄바꿈은 보이지 않음
        v[k] = v[k].replace("\r", "").replace("\n", "")
    v["qty"] = _html_text(i.get("qty")) if _HTML_NUM.match(_html_text(i.get("qty"))) else ""
    v["date"] = _html_date(at[:10])
    v["band"] = "" if t else (i.get("band") if i.get("band") in TBANDS else "?")
    v["time"] = t
    for k in ("source", "urg"):
        a, x = lists[k], i.get(k)
        v[k] = str(x) if x is not None and str(x) in a else (a[0] if a else "")
    return IssueForm(iid=iid or None, values=v, special=truthy(i.get("special")), contain=truthy(i.get("contain")), lists=lists)


def check_issue(db: Db, f: IssueForm) -> str:
    """저장 전 확인 (v6 saveIssue 의 toast 순서). 물음(needs_confirm)은 이 다음."""
    if not js_trim(f.values.get("title", "")):
        return "무엇이 (제목)을 입력하세요"
    at, _ = dtp(f.values.get("date", ""), f.values.get("band", ""), f.values.get("time", ""))
    if not at:
        return "언제(날짜)를 입력하세요"
    if at[:10] > db.today:
        return "발견 날짜는 오늘 이후일 수 없습니다"
    return ""


def set_band(f: IssueForm, band: str, now_min: str | None = None) -> None:
    """v6 dtpBand — 시간대를 고르면 시각을 비우고, '시각 입력'으로 돌아오면 시각이 비었을 때 지금 시각을 넣음."""
    f.values["band"] = band
    if band:
        f.values["time"] = ""
    elif not f.values.get("time"):
        f.values["time"] = (now_min or now_local_min())[11:16]


def needs_confirm(f: IssueForm) -> bool:
    """긴급 · 특별특성인데 즉시 조치(격리) 안 함 → 저장 전에 물음."""
    return (f.special or f.values.get("urg") == "긴급") and not f.contain


def save_issue(db: Db, f: IssueForm, now: str | None = None, now_min: str | None = None, ids: list[str] | None = None,
               photos: list | None = None) -> Built:
    """v6 saveIssue (물음은 needs_confirm 으로 먼저). ids: 새 기록 · 기록의 번호 (시험용). photos: 사진 칸의 첨부 id (None 이면 그대로)."""
    now, now_min = now or now_iso(), now_min or db.now_min()
    ids = list(ids or [])
    nid = lambda: ids.pop(0) if ids else uid()  # noqa: E731
    g = {k: js_trim(f.values.get(k, "")) for k in TEXT}
    at, band = dtp(f.values.get("date", ""), f.values.get("band", ""), f.values.get("time", ""))
    q = js_trim(f.values.get("qty", ""))
    o = {"title": g["title"], "source": f.values.get("source", ""), "loc": g["loc"], "at": at, "band": band, "owner": g["owner"],
         "desc": g["desc"], "partNo": g["partNo"], "qty": "" if q == "" or not _HTML_NUM.match(q) else num(q),
         "urg": f.values.get("urg") or "보통", "special": bool(f.special), "contain": bool(f.contain), "containText": g["containText"]}
    err = check_issue(db, f)
    if err:
        return Built(error=err)
    colls = _work_copy(db)
    colls["issues"] = copy.deepcopy(db.c["issues"])
    by = me(db)
    if f.iid:
        i = next((x for x in colls["issues"] if x.get("id") == f.iid), None)
        if not i:
            return Built(error="이 이슈를 찾을 수 없습니다")
        i.update(o)
    else:
        no = gen_doc_no(db, "iss", o["at"][:10], [(x.get("no"), (js_str(x.get("at")) if truthy(x.get("at")) else "")[:10]) for x in db.c["issues"]])
        i = {"id": nid(), "no": no, **o, "photos": [], "logs": [], "defectIds": [], "caseIds": [], "createdAt": now}
        qty = f"{locale_num(num(o['qty']))}EA" if truthy(o["qty"]) else ""
        iss_log(i, "발견", " · ".join(x for x in (o["desc"] or o["title"], qty) if x), by, now, now_min, nid(), at=o["at"], band=o["band"])
        if o["contain"]:
            iss_log(i, "격리", o["containText"] or "격리 · 보류함", by, now, now_min, nid(), at=o["at"], band=o["band"])
        if g["shareTo"]:
            iss_log(i, "공유", f"{o['title']} — 현상 · 사진 · 즉시 조치 공유", by, now, now_min, nid(), who=g["shareTo"])
        colls["issues"].append(i)
    i["photos"] = list(photos) if photos is not None else list(_arr(i.get("photos")))
    _touch(i, now)
    _after_save(db, colls, db.today, now)
    changes = _changed(db, colls)
    owners = list(db.settings.get("owners") or [])
    if o["owner"] and o["owner"] not in owners:
        st = copy.deepcopy(db.settings)
        st["owners"] = owners + [o["owner"]]
        changes.append(("doc", "settings", st))
    return Built(changes=changes, record=i, message="" if f.iid else f"{i['no']} 등록 — 처리 방향은 이슈 화면에서 정합니다")


# ---- 상세 창 ----
def detail(db: Db, iid: str) -> dict:
    """상세 창 윗부분 · 후속 건 · 안내 (v6 issDetailHTML)."""
    i = db.by_id("issues", iid)
    if not i:
        return {}
    st, L = I.status(db, i), I.links(db, i)
    pn = js_trim(js_str(i.get("partNo"))) if truthy(i.get("partNo")) else ""
    p = next((x for x in db.c["parts"] if x.get("partNo") == (i.get("partNo") or "")), None) if truthy(i.get("partNo")) else None
    qty = i.get("qty")
    kv = [("발견", I.iss_at(i.get("at"), i.get("band")), " · ".join(x for x in (I._str(i.get("source")), I._str(i.get("loc"))) if x), ""),
          ("품목 (추정)", I._esc(or_(i.get("partNo"), "미정")), f"{I._esc(p.get('name'))} · {sup_name(db, p.get('supplierId')) or '협력사 미지정'}" if p else "", ""),
          ("수량", f"{locale_num(num(qty))} EA" if qty not in ("", None) else "미정", "", ""),
          ("즉시 조치 (격리)", "했음" if truthy(i.get("contain")) else "기록 없음" if I.hot(i) else "—", I._esc(i.get("containText") or ""),
           "ok" if truthy(i.get("contain")) else "bad" if I.hot(i) else ""),
          ("담당", I._esc(i.get("owner") or "-"), "", "")]
    fol = ([{"tag": ("불량", "mut"), "id": d.get("id"), "kind": "defect",
             "text": f"{I._esc(d.get('date'))} {I._esc(d.get('source') or '')} · {I._esc(d.get('partNo') or '품번 미정')} {locale_num(num(d.get('qty')))}EA",
             "badges": [_sev_badge(db, d), (R.def_stage(db, d)["label"], R.def_stage(db, d)["cls"])]}
            for d in L["ds"]]
           + [{"tag": ("NCR", "inf"), "id": n.get("id"), "kind": "ncr", "text": f"{I._esc(n.get('no'))} · {I._esc(n.get('reqType') or '8D 보고서')}",
               "badges": [(R.ncr_label(n), NCR_ST_CLS.get(R.ncr_label(n), "mut"))] + ([(f"회신 기한 {js_str(n['dueDate'])[5:]}", "bad" if R.ncr_flags(db, n)["replyLate"] else "warn")]
                                                    if truthy(n.get("dueDate")) and not truthy(n.get("replyDate")) and n.get("reqType") != "단순 통보" else [])}
              for n in L["ns"]]
           + [{"tag": ("RCA", "warn"), "id": c.get("id"), "kind": "case", "text": f"{I._esc(c.get('CaseNo'))} · {I._esc(c.get('Title') or '')}",
               "badges": [(I._esc(c.get("Stage")), "inf")]} for c in L["cs"]]
           + [{"tag": ("신속대응", "inf"), "id": r.get("id"), "kind": "qrqc", "text": f"{I._esc(r.get('no'))} · {_one_line(r.get('issue'))}",
               "badges": [_qq_badge(db, r)]} for r in L["qs"]])
    of = I.open_follow(db, i, L)
    if truthy(i.get("closedAt")):
        note = f"종결 {I._esc(i.get('closedAt'))} — {I._esc(i.get('closeReason') or '')}"
    elif fol:
        note = f"진행 중 {len(of)}건 — 모두 끝나면 이슈를 종결하세요" if of else "후속 건이 모두 끝났습니다 — ‘종결’로 이슈를 닫으세요"
    else:
        note = ""
    return {"no": I._esc(i.get("no")), "urg": (I._esc(i.get("urg") or "보통"), I.ISS_UCLS.get(i.get("urg"), "mut") if isinstance(i.get("urg"), str) else "mut"),
            "special": truthy(i.get("special")), "status": (st, I.ISS_SCLS[st]), "title": I._esc(i.get("title")), "kv": kv,
            "desc": I._esc(i.get("desc")) if truthy(i.get("desc")) else "", "follow": fol, "open": of, "note": note, "closed": truthy(i.get("closedAt")),
            "pn": pn}


def _sev_badge(db: Db, d: dict) -> tuple[str, str]:
    """v6 sevBadge: '등급 점수' (수동 조정이면 끝에 *)."""
    v = R.sev_of(db, d)
    return f"{v['grade']} {js_str(v['score'])}{'*' if v['overridden'] else ''}", "sv" + v["grade"]


def _qq_badge(db: Db, r: dict) -> tuple[str, str]:
    from .qrqc import QQ_SCLS, qq_overall
    s = qq_overall(db, r)
    return ("N/A" if s == "NA" else s), QQ_SCLS[s]


def _one_line(t) -> str:
    from .qrqc import qq_one_line
    return qq_one_line(t)


def first_route(db: Db, iid: str, cur: str = "") -> str:
    """v6 issOpen — 후속 건이 다 끝났으면 '종결'을 먼저 보임, 아니면 보던 것(처음엔 불량 등록)."""
    i = db.by_id("issues", iid)
    return "close" if i and I.close_wait(db, i) else (cur or "defect")


def close_question(db: Db, iid: str) -> dict:
    """종결 물음 (v6 issRoute 'close' 의 askConfirm)."""
    i = db.by_id("issues", iid) or {}
    of = I.open_follow(db, i)
    return {"title": f"{js_str(i.get('no'))} 이슈를 종결할까요?", "msg": "진행 중인 후속 건이 있습니다 — 후속 건은 각자 화면에서 계속 진행됩니다." if of else "",
            "items": of, "ph": "예: 후속 건으로 이관 완료" if I.links(db, i)["n"] else "예: 한도견본 이내 · 재발 시 재조사"}


def _one(db: Db, iid: str, now: str, fn) -> Built:
    colls = _work_copy(db)
    colls["issues"] = copy.deepcopy(db.c["issues"])
    i = next((x for x in colls["issues"] if x.get("id") == iid), None)
    if not i:
        return Built(error="이 이슈를 찾을 수 없습니다")
    msg = fn(i)
    _touch(i, now)
    _after_save(db, colls, db.today, now)
    return Built(changes=_changed(db, colls), record=i, message=msg)


def close_issue(db: Db, iid: str, reason: str, now: str | None = None, now_min: str | None = None, new_id: str | None = None) -> Built:
    """종결 — 사유가 기록에 남음 (빈 사유면 아무것도 안 함: v6 askConfirm 의 입력은 비우면 닫히지 않음)."""
    now, now_min = now or now_iso(), now_min or db.now_min()
    r = js_trim(reason)
    if not r:
        return Built(error="종결 사유를 입력하세요")

    def fn(i):
        i["closedAt"] = db.today
        i["closeReason"] = r
        iss_log(i, "종결", r, me(db), now, now_min, new_id)
        return f"{js_str(i.get('no'))} 종결"
    return _one(db, iid, now, fn)


def reopen_issue(db: Db, iid: str, reason: str, now: str | None = None, now_min: str | None = None, new_id: str | None = None) -> Built:
    now, now_min = now or now_iso(), now_min or db.now_min()
    r = js_trim(reason)
    if not r:
        return Built(error="다시 여는 사유를 입력하세요")

    def fn(i):
        iss_log(i, "다시 열기", f"{r} (종결 {js_str(i.get('closedAt'))} 취소)", me(db), now, now_min, new_id)
        i["closedAt"] = ""
        i["closeReason"] = ""
        return ""
    return _one(db, iid, now, fn)


def delete_info(db: Db, iid: str) -> dict:
    """삭제 물음의 줄 (v6 delIssue)."""
    i = db.by_id("issues", iid) or {}
    L = I.links(db, i)
    ph = len(_arr(i.get("photos"))) + sum(len(_arr(l.get("photos"))) + sum(len(_arr(h.get("photos"))) for h in _arr(l.get("hist")) if isinstance(h, dict))
                                          for l in _arr(i.get("logs")) if isinstance(l, dict))
    nl = len(I.logs_live(i))
    return {"title": f"{js_str(i.get('no'))}을(를) 삭제할까요?",
            "items": [I._esc(i.get("title")), f"기록 {nl}건" + (f" · 사진 {ph}장" if ph else "") + " 함께 삭제"],
            "note": f"이 이슈에서 만든 후속 건 {L['n']}건(불량 · NCR · RCA)은 지우지 않습니다 — 이슈 연결만 끊깁니다." if L["n"] else ""}


def delete_issue(db: Db, iid: str, now: str | None = None) -> Built:
    """이슈 삭제 — 불량 · RCA · 신속대응의 이슈 연결을 끊음. 사진 · 첨부 파일은 남겨 둠 (첨부 저장소는 읽기만)."""
    now = now or now_iso()
    i = db.by_id("issues", iid)
    if not i:
        return Built(error="이 이슈를 찾을 수 없습니다")
    colls = _work_copy(db)
    colls["qrqcs"] = copy.deepcopy(db.c["qrqcs"])
    for d in colls["defects"]:
        if d.get("issueId") == iid:
            del d["issueId"]
            _touch(d, now)
    for c in colls["cases"]:
        if c.get("IssueId") == iid:
            c["IssueId"] = ""
            _touch(c, now)
    for r in colls["qrqcs"]:
        if r.get("issueId") == iid:
            r["issueId"] = ""
            _touch(r, now)
    colls["issues"] = [x for x in db.c["issues"] if x.get("id") != iid]
    _after_save(db, colls, db.today, now)
    return Built(changes=_changed(db, colls) + [("issues", iid, None)], message=f"{js_str(i.get('no'))}을(를) 삭제했습니다")


# ---- 처리 방향: 불량 등록 ----
def defect_preset(db: Db, iid: str) -> dict:
    """불량 등록 창에 채울 값 (v6 issRoute 의 preset)."""
    i = db.by_id("issues", iid) or {}
    pn = js_trim(js_str(i.get("partNo"))) if truthy(i.get("partNo")) else ""
    p = next((x for x in db.c["parts"] if x.get("partNo") == pn), None) if pn else None
    date = (js_str(i.get("at")) if truthy(i.get("at")) else "")[:10] or db.today
    src = I._str(i.get("source"))
    S = db.settings.get("sources") or []
    return {"date": date, "source": i.get("source") if truthy(i.get("source")) else (S[0] if S else ""),
            "partNo": p.get("partNo") if p else or_(i.get("partNo"), ""), "partName": p.get("name") if p else "",
            "supplierId": or_(p.get("supplierId"), "") if p else "", "model": or_(p.get("model"), "") if p else "",
            "qty": i.get("qty") if i.get("qty") is not None else "",
            "desc": " — ".join(x for x in (I._str(i.get("title")), f"위치 {js_str(i['loc'])}" if truthy(i.get("loc")) else "", I._str(i.get("desc"))) if x),
            "containment": (I._str(i.get("containText")) or "격리 · 보류함") if truthy(i.get("contain")) else "",
            "owner": or_(i.get("owner"), me(db)), "resp": "협력사" if "수입" in src else "미정",
            "sev": {"special": truthy(i.get("special"))}, "issueId": iid}


def link_defect(db: Db, b: Built, iid: str, now: str | None = None, now_min: str | None = None, new_id: str | None = None) -> Built:
    """새 불량을 저장하는 묶음에 이슈 연결을 더함 (v6 issAfterDefect: 불량에 issueId, 이슈에 defectIds · '분류' 기록).
    돌려줌: 묶음과, 귀책 미정이면 'FAR 요청' 안내 (b.action = 'FAR 요청')."""
    now, now_min = now or now_iso(), now_min or db.now_min()
    i0 = db.by_id("issues", iid)
    if not i0 or b.error or not b.record:
        return b
    d = copy.deepcopy(b.record)
    d["issueId"] = iid
    _touch(d, now)
    ch = [(c, k, d if (c, k) == ("defects", d["id"]) else x) for c, k, x in b.changes]
    i = i0
    if d.get("id") not in _arr(i0.get("defectIds")):      # 이미 연결돼 있으면 (앞서 일부만 저장된 뒤 다시 저장) 이슈는 그대로
        i = copy.deepcopy(i0)
        i["defectIds"] = _arr(i.get("defectIds")) + [d["id"]]
        iss_log(i, "분류", f"불량 등록 — {d.get('partNo') or '품번 미정'} {locale_num(num(d.get('qty')))}EA · 귀책 {d.get('resp') or '-'}", me(db), now, now_min, new_id)
        _touch(i, now)
        ch.append(("issues", iid, i))
    order = ["suppliers", "parts", "defects", "ncrs", "receipts", "reviews", "cases", "actions", "issues", "qrqcs", "inspections", "saudits", "sapicks", "doc"]
    ch.sort(key=lambda x: order.index(x[0]) if x[0] in order else 99)
    offer = act = ""
    from .defect_form import _Scratch
    view = _Scratch(db, colls={**db.c, "defects": [d if x.get("id") == d["id"] else x for x in db.c["defects"]] + ([] if db.by_id("defects", d["id"]) else [d])})
    if R.inv_open(view, d):
        offer, act = f"{js_str(i.get('no'))} → 불량 등록 완료 · 귀책 미정 — 다음 단계: FAR 요청", "FAR 요청"
    return Built(changes=ch, record=d, message=b.message, action=act, offer=offer)


# ---- NCR 종결 뒤 ----
def issue_after_close(db: Db, colls: dict, n: dict) -> dict | None:
    """v6 ncrAfterClose 의 둘째 안내 — 연결 불량이 모두 끝났고, 그 불량이 나온 이슈의 후속 건이 다 끝났으면 '이슈 종결'."""
    from .defect_form import _Scratch
    view = _Scratch(db, colls=colls)
    ds = [d for d in colls["defects"] if d.get("ncrId") == n["id"] or d.get("id") in _arr(n.get("defectIds"))]
    for i in colls.get("issues", db.c["issues"]):
        if I.close_wait(view, i) and any(d.get("issueId") == i.get("id") or d.get("id") in _arr(i.get("defectIds")) for d in ds):
            return {"message": f"{js_str(n.get('no'))} 종결 · {js_str(i.get('no'))} 이슈의 후속 건이 모두 끝남", "label": "이슈 종결", "iid": i.get("id")}
    return None
