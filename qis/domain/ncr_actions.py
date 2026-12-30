"""NCR 목록 · 창의 빠른 처리 — 통보 완료 · 회신 접수 · 재회신 접수 · 독촉 기록 · 재대책 요청 · 삭제 · RCA 연결
(v6.1 ncr/17a ncrQuickNotify · ncrNotifyApply · ncrNudge · ncrQuickReply · ncrResubReceive, records/03-judgement ncrRework,
ncr/17f delNcr, rca/27d czFromNcr 의 '이미 있는 RCA 에 연결').

모두 저장할 묶음만 만들고 db 는 바꾸지 않는다. 결과가 v6.1 과 같은지는 tests/test_ncr_actions_golden.py.
"""
from __future__ import annotations

from . import progress as P
from . import rules as R
from .defect_form import Built, _after_save, _changed, _work_copy, now_iso, uid
from .ica import vf_archive
from .js import add_days, diff_days, js_trim, num, or_, truthy
from .model import Db, type_days
from .ncr_form import d3_default_due, latest_eval
from .ncr_list import nudge_logs
from .progress import cz_owns, sup_name

def _touch(x: dict, now: str) -> None:
    x["updatedAt"] = now
    if not truthy(x.get("createdAt")):
        x["createdAt"] = now


EVAL_NOW = "지금 평가하기"          # 회신 접수 · 재회신 접수 뒤 v6 offerAction 의 단추 — NCR 회신 화면을 엶


def _finish(db: Db, colls: dict, n: dict, now: str, msg: str, action: str = "") -> Built:
    _touch(n, now)
    _after_save(db, colls, db.today, now)
    n = next(x for x in colls["ncrs"] if x.get("id") == n["id"])
    return Built(changes=_changed(db, colls), record=n, message=msg, action=action)


def _open(db: Db, nid: str):
    colls = _work_copy(db)
    n = next((x for x in colls["ncrs"] if x.get("id") == nid), None)
    return colls, n


def notify_apply(db: Db, n: dict, date: str) -> None:
    """v6 ncrNotifyApply — 통보일을 넣고, 대책 요청일 · 회신 기한 · D3 기한을 통보일 기준으로 다시 잡음."""
    old = or_(n.get("requestDate"), "")
    n["notifyDate"] = date
    if n.get("reqType") != "단순 통보" and not truthy(n.get("replyDate")) and (not old or old == n.get("issueDate") or old < date):
        old_d3 = d3_default_due(db, old) if old else ""
        n["requestDate"] = date
        n["dueDate"] = add_days(date, type_days(n.get("reqType"), db.settings))
        if not truthy(n.get("d3Date")) and (not truthy(n.get("d3Due")) or n.get("d3Due") == old_d3):
            n["d3Due"] = d3_default_due(db, date)


def quick_notify(db: Db, nid: str, now: str | None = None) -> Built:
    now = now or now_iso()
    colls, n = _open(db, nid)
    if not n:
        return Built(error="")
    notify_apply(db, n, db.today)
    msg = (f"{n.get('no')} 통보 완료 ({n['notifyDate']})"
           + (f" — 대책서 회신 기한 {or_(n.get('dueDate'), '-')}" if n.get("reqType") != "단순 통보" else "")
           + " · 통보 방법은 발행 정보의 ‘③ 협력사 통보’ 탭에서 기록")
    return _finish(db, colls, n, now, msg)


def quick_reply(db: Db, nid: str, now: str | None = None) -> Built:
    """대책서 회신일만 오늘로 기록 (이미 회신이 있고 보완요청이면 재회신 접수)."""
    n0 = db.by_id("ncrs", nid)
    if not n0:
        return Built(error="")
    if truthy(n0.get("replyDate")):
        return resub_receive(db, nid, now) if R.ncr_status(n0) == "보완요청" else Built()
    now = now or now_iso()
    colls, n = _open(db, nid)
    n["replyDate"] = db.today
    msg = f"{n.get('no')} 회신 접수 ({n['replyDate']}) — 대책서 승인 기한 {add_days(n['replyDate'], or_(num(db.settings.get('approveDays')), 3))}"
    return _finish(db, colls, n, now, msg, EVAL_NOW)


def resub_receive(db: Db, nid: str, now: str | None = None) -> Built:
    """보완요청 뒤 협력사가 다시 낸 대책서의 접수일 — 상태가 '대책서 검토'로 돌아감."""
    now = now or now_iso()
    colls, n = _open(db, nid)
    if not n or R.ncr_status(n) != "보완요청":
        return Built()
    le = latest_eval(db, n)
    n["resubs"] = list(n.get("resubs") or []) + [{"date": db.today, "at": now}]
    if le:
        n["resubPending"] = {"date": db.today, "evalId": or_(le.get("id"), "")}
    else:
        n["validity"] = ""
        n.pop("resubPending", None)
    return _finish(db, colls, n, now, f"{n.get('no')} 보완 대책서 재회신 접수 ({db.today})", EVAL_NOW)


def contact(db: Db, n: dict) -> dict | None:
    """협력사 품질 담당 (v6 ncrContact). 예전 형식(contacts 없음)이면 담당자 · 메일 칸에서."""
    sp = next((x for x in db.c["suppliers"] if x.get("id") == n.get("supplierId")), None)
    if not sp:
        return None
    cs = sp.get("contacts")
    if not isinstance(cs, list):
        legacy = js_trim(str(sp.get("contact") or "")) or js_trim(str(sp.get("phone") or "")) or js_trim(str(sp.get("email") or ""))
        cs = [{"role": "품질 담당", "name": js_trim(str(sp.get("contact") or "")) or "(이름 미입력)", "email": sp.get("email") or "",
               "primary": True, "active": True}] if legacy else []
    a = [c for c in cs if isinstance(c, dict) and c.get("active") is not False]
    return (next((c for c in a if c.get("role") == "품질 담당" and c.get("primary")), None) or next((c for c in a if c.get("role") == "품질 담당"), None)
            or next((c for c in a if c.get("primary")), None) or (a[0] if a else None))


NUDGE_KO = {"reply": "대책서 회신", "d3": "D3 봉쇄 결과 회신", "resub": "보완 대책서 회신", "far": "FAR 분석 결과 회신"}


def nudge_kind(db: Db, n: dict | None) -> str:
    """협력사에 지금 독촉할 것: reply (대책서) · d3 (봉쇄 결과) · resub (보완 대책서) · far (분석 결과). 기한이 지난 것이 없으면 ''."""
    if not n or R.ncr_status(n) == "종결":
        return ""
    f = R.ncr_flags(db, n)
    if f["replyLate"]:
        return "reply"
    if not P.FU_RULES:
        return ""
    rd = R.resub_due(db, n)
    return "d3" if f["d3Late"] else "resub" if rd and db.today > rd else "far" if f["farLate"] else ""


def nudge_due(db: Db, n: dict, kind: str) -> str:
    return or_({"d3": n.get("d3Due"), "resub": R.resub_due(db, n), "far": (n.get("far") or {}).get("due")}.get(kind, n.get("dueDate")), "")


def nudges_of(n: dict, kind: str) -> list[dict]:
    """그 요청의 독촉 기록 (예전 기록은 모두 대책서 회신 독촉). 보완은 마지막 회신 뒤의 것만."""
    L = [x for x in nudge_logs(n) if (x.get("nudgeFor") or "reply") == kind]
    if kind == "resub":
        frm = max([str(n.get("replyDate") or "")] + [str(x.get("date") or "") for x in (n.get("resubs") or [])])
        L = [x for x in L if str(x.get("date") or "") >= frm]
    return L


def can_nudge(db: Db, nid: str) -> bool:
    """독촉 기록을 보일 NCR — v6 은 대시보드의 '회신지연' 줄에만 독촉 단추가 있다:
    종결 전 · 협력사 회신 지연 (nudge_kind — v6 은 대책서 회신만) · RCA 로 관리하지 않는 NCR (14-dashboard: replyLate.filter(own))."""
    n = db.by_id("ncrs", nid)
    return bool(n) and R.ncr_status(n) != "종결" and bool(nudge_kind(db, n)) and not cz_owns(db, n, "ncr")


def nudge_defaults(db: Db, nid: str) -> dict:
    """독촉 기록 창의 처음 값: 방법 · 상대 · 내용 · 메일 주소."""
    n = db.by_id("ncrs", nid) or {}
    ct = contact(db, n)
    em = (ct or {}).get("email") or ""
    kind = nudge_kind(db, n) or "reply"
    due = nudge_due(db, n, kind)
    k = diff_days(due, db.today) if due else 0
    cnt = len(nudges_of(n, kind))
    txt = (f"{NUDGE_KO[kind]} 독촉{f' ({cnt + 1}차)' if cnt else ''} — 회신 기한 {due or '-'}" + (f" · {k}일 경과" if k > 0 else ""))
    return {"method": "메일" if em else "전화", "party": or_(n.get("supAttn"), (ct or {}).get("name"), ""), "text": txt, "email": em,
            "contact": (ct or {}).get("name") or ""}


def nudge(db: Db, nid: str, method: str, party: str, text: str, now: str | None = None, new_id: str | None = None) -> Built:
    now = now or now_iso()
    t = js_trim(text)
    if not t:
        return Built(error="내용을 입력하세요")
    colls, n = _open(db, nid)
    if not n:
        return Built(error="")
    owners = db.settings.get("owners") or []
    kind = nudge_kind(db, n)
    n["logs"] = list(n.get("logs") or []) + [{"id": new_id or uid(), "date": db.today, "kind": "협력사 연락", "party": js_trim(party), "method": method,
                                              "text": t, "result": "", "photos": [], "by": owners[0] if owners else "", "at": now, "nudge": True,
                                              **({"nudgeFor": kind} if kind not in ("", "reply") else {})}]
    return _finish(db, colls, n, now, f"{n.get('no')} 독촉을 기록했습니다.")


def nudge_mail(db: Db, nid: str) -> tuple[str, str, str] | None:
    """저장 뒤 여는 메일 초안 (받는 사람, 제목, 본문) — 담당자 메일이 있을 때만."""
    n = db.by_id("ncrs", nid) or {}
    ct = contact(db, n) or {}
    em = ct.get("email") or ""
    if not em:
        return None
    S = db.settings
    kind = nudge_kind(db, n) or "reply"
    what = NUDGE_KO[kind].removesuffix(" 회신")
    sub = f"[{or_(S.get('company'), '품질')}] {n.get('no')} {what} 회신 요청"
    body = (f"{ct.get('name') or ''} 님\n\n{n.get('no')} ({or_(n.get('partNo'), '')} {or_(n.get('partName'), '')}) 부적합 건의 {what} 회신 기한"
            f"({nudge_due(db, n, kind) or '-'})이 지났습니다.\n빠른 회신 부탁드립니다.\n\n{or_(S.get('company'), '')} {or_(S.get('dept'), '')} {or_(n.get('owner'), '')}")
    return em, sub, body


def can_rework(db: Db, nid: str) -> bool:
    n = db.by_id("ncrs", nid)
    return bool(n) and R.vf_ng(n.get("verifyResult")) and not R.ncr_forced(n)


def rework(db: Db, nid: str, now: str | None = None) -> Built:
    """v6 ncrRework — 검증 무효(재발) → 재대책 요청. 이번 검증은 이력으로 남기고 대책서를 오늘 다시 요청한 상태로."""
    now = now or now_iso()
    colls, n = _open(db, nid)
    if not n or not R.vf_ng(n.get("verifyResult")) or R.ncr_forced(n):
        return Built(error="")
    vf_archive(n, {"approvedDate": or_(n.get("approvedDate"), ""), "replyDate": or_(n.get("replyDate"), "")}, db.today)
    n["validity"] = ""
    n.pop("approvedDate", None)
    n["replyDate"] = ""
    n["requestDate"] = db.today
    n["dueDate"] = add_days(n["requestDate"], type_days(n.get("reqType"), db.settings))
    n.pop("_vdAuto", None)
    return _finish(db, colls, n, now, f"{n.get('no')} 재대책 요청 — 회신 기한 {n['dueDate']}")


# ---- 강제 종결 (v6.1 에 없음, 2026-12-27 사용자 요청) ----
FORCE_REASONS = ["협력사 미회신", "대책 미흡 (보완 안 됨)", "협력사 거래 종료", "기타"]


def can_force(db: Db, nid: str) -> bool:
    """협력사에 통보했고 아직 종결하지 않은 NCR. 통보 전이면 대응이 안 된 것이 아니므로 뺌."""
    n = db.by_id("ncrs", nid)
    return bool(n) and R.ncr_notified(n) and R.ncr_status(n) != "종결"


def can_unforce(db: Db, nid: str) -> bool:
    n = db.by_id("ncrs", nid)
    return bool(n) and R.ncr_forced(n)


def force_info(db: Db, nid: str) -> dict:
    """강제 종결 창의 처음 값과 안내 줄."""
    n = db.by_id("ncrs", nid) or {}
    k = diff_days(n["dueDate"], db.today) if truthy(n.get("dueDate")) and not truthy(n.get("replyDate")) else 0
    facts = [f"상태 {R.ncr_label(n)}", f"통보 {or_(n.get('notifyDate'), '-')}",
             f"회신 {n['replyDate']}" if truthy(n.get("replyDate")) else "회신 없음" + (f" (기한 {k}일 지남)" if k > 0 else ""),
             f"독촉 {len(nudge_logs(n))}회"]
    if R.ncr_rejects(db, n):
        facts.append(f"보완요청 · 반려 {R.ncr_rejects(db, n)}회")
    return {"reason": FORCE_REASONS[1] if truthy(n.get("replyDate")) else FORCE_REASONS[0],
            "facts": f"{sup_name(db, n.get('supplierId'))} · " + " · ".join(facts), "defects": len(n.get("defectIds") or [])}


def force_close(db: Db, nid: str, reason: str, text: str = "", now: str | None = None) -> Built:
    """대책이 끝나지 않은 NCR 을 사유를 남기고 종결. 회신 · 승인 · 검증 칸은 그대로 두어 어디까지 대응했는지 집계에 남김."""
    from .ncr_form import _after_close
    now = now or now_iso()
    reason, text = js_trim(reason), js_trim(text)
    if not reason:
        return Built(error="강제 종결 사유를 고르세요")
    if reason == "기타" and not text:
        return Built(error="사유가 ‘기타’이면 내용을 입력하세요")
    if not can_force(db, nid):
        return Built(error="강제 종결은 협력사에 통보했고 아직 종결하지 않은 NCR 만 할 수 있습니다")
    colls, n = _open(db, nid)
    owners = db.settings.get("owners") or []
    n["forceClose"] = {"date": db.today, "reason": reason, "text": text, "from": R.ncr_status(n), "by": owners[0] if owners else "", "at": now}
    b = _finish(db, colls, n, now, "")
    left, _follow = _after_close(db, colls, b.record)      # 아직 안 끝난 연결 불량 (사내 몫) 이 있으면 알림
    b.message = f"{n.get('no')} 강제 종결 — {reason}" + (f" · {left}" if left else "")
    return b


def unforce(db: Db, nid: str, now: str | None = None) -> Built:
    """강제 종결 취소 — 원래 단계로 돌아감. 강제 종결했던 것은 이력(forceHist)에 남김."""
    now = now or now_iso()
    if not can_unforce(db, nid):
        return Built(error="")
    colls, n = _open(db, nid)
    n["forceHist"] = list(n.get("forceHist") or []) + [{**n.pop("forceClose"), "cancelDate": db.today, "cancelAt": now}]
    return _finish(db, colls, n, now, f"{n.get('no')} 강제 종결 취소 — 상태: {R.ncr_label(n)}")


def delete_info(db: Db, nid: str) -> list[str]:
    """삭제 확인에 보이는 줄 (v6 delNcr)."""
    from .ncr_form import D8
    n = db.by_id("ncrs", nid) or {}
    filled = sum(1 for k, _ in D8 if js_trim(str(n.get(k) or "")))
    return [f"{sup_name(db, n.get('supplierId'))} · {or_(n.get('partNo'), '')} {or_(n.get('partName'), '')}", f"{or_(n.get('title'), '')}",
            f"상태: {R.ncr_label(n)}" + (f" · 8D 작성 항목 {filled}개 함께 삭제" if filled else ""),
            f"연결된 불량 {len(n.get('defectIds') or [])}건은 유지 (연결만 해제)"]


def delete_ncr(db: Db, nid: str, now: str | None = None) -> Built:
    """v6 delNcr — 연결 불량의 NCR 연결을 풀고, RCA 사건의 NCR 연결을 풀고, NCR 을 지움.
    첨부 파일(통보서 · 대책서 · 특채 문서)은 지우지 않는다 (v6 은 지움 — 남아도 기록에는 영향 없음)."""
    now = now or now_iso()
    colls, n = _open(db, nid)
    if not n:
        return Built(error="")
    for d in colls["defects"]:
        if d.get("ncrId") == nid:
            d["ncrId"] = ""
            _touch(d, now)
    for c in colls.get("cases", []):
        if c.get("NcrId") == nid:
            c["NcrId"] = ""
            c.pop("_ncrSt", None)
            _touch(c, now)
    colls["ncrs"] = [x for x in colls["ncrs"] if x.get("id") != nid]
    _after_save(db, colls, db.today, now)
    out = _changed(db, colls) + [("ncrs", nid, None)]
    return Built(changes=out, message=f"{n.get('no')}을(를) 삭제했습니다")


def rca_target(db: Db, nid: str) -> dict:
    """RCA 단추가 할 일 (v6 czFromNcr): open (이미 연결된 사건) · link (연결 불량의 사건에 연결) · none (연결 불량 없음) · new (새 사건)."""
    n = db.by_id("ncrs", nid)
    if not n:
        return {"kind": ""}
    cases = {c.get("id"): c for c in db.c.get("cases", [])}
    if truthy(n.get("caseId")) and n["caseId"] in cases:
        return {"kind": "open", "case": cases[n["caseId"]]}
    ds = [d for d in (db.by_id("defects", i) for i in (n.get("defectIds") or [])) if d]
    ex = next((cases[d["caseId"]] for d in ds if truthy(d.get("caseId")) and d["caseId"] in cases), None)
    if ex:
        return {"kind": "link", "case": ex}
    if not ds:
        return {"kind": "none", "message": "연결된 불량이 없는 NCR입니다. NCR에 불량을 먼저 연결하거나 RCA를 직접 등록하세요."}
    return {"kind": "new"}


def rca_link(db: Db, nid: str, now: str | None = None) -> Built:
    """연결 불량이 묶인 RCA 사건에 이 NCR 을 연결 (v6 czFromNcr 의 exist 가지)."""
    now = now or now_iso()
    t = rca_target(db, nid)
    if t["kind"] != "link":
        return Built(error="")
    colls, n = _open(db, nid)
    c = next(x for x in colls["cases"] if x.get("id") == t["case"]["id"])
    c["NcrId"] = n["id"]
    n["caseId"] = c["id"]
    _touch(c, now)
    return _finish(db, colls, n, now, "")          # v6 은 안내 없이 그 RCA 를 엶


def rca_label(db: Db, nid: str) -> str:
    n = db.by_id("ncrs", nid) or {}
    return "RCA 열기" if truthy(n.get("caseId")) and any(c.get("id") == n["caseId"] for c in db.c.get("cases", [])) else "RCA 요청"


def question(db: Db, kind: str, nid: str) -> str:
    """처리 전에 묻는 말의 제목 (v6 askConfirm). '' 이면 묻지 않음."""
    n = db.by_id("ncrs", nid)
    if not n:
        return ""
    no, t = n.get("no"), db.today
    if kind == "notify":
        return "협력사에 통보했나요?"
    if kind == "reply":
        if truthy(n.get("replyDate")):
            return f"{no} 보완 대책서를 오늘({t}) 다시 접수할까요?" if R.ncr_status(n) == "보완요청" else ""
        return f"{no} 대책서 회신을 오늘({t}) 접수할까요?"
    if kind == "rework":
        return f"{no} 재대책을 요청할까요?" if R.vf_ng(n.get("verifyResult")) else ""
    if kind == "delete":
        return f"{no}을(를) 삭제할까요?"
    if kind == "rca":
        return f"{no}을(를) RCA를 요청할까요?" if rca_target(db, nid)["kind"] == "new" else ""
    return ""
