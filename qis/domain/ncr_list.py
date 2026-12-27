"""NCR 목록 — 거르기 · 순서 · 칸 글 · 단계 막대 (v6.1 ncr/17a-ncr-list.js filteredNcrs · ncrTable · ncrNotifyCell · ncrModels,
records/03-judgement.js ncrSteps · dday, ncr/17d ncrModeDefault).

칸은 글(여러 줄)과 색 이름으로 돌려준다 — 화면(Qt)이 그대로 그린다.
색 이름: ok · warn · bad · inf · mut = v6 의 배지(bg …), dim = 흐린 글(muted), "" = 보통 글. 결과가 v6.1 과 같은지는 tests/test_ncr_list_golden.py.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import progress as P
from . import rules as R
from .js import add_days, diff_days, num, or_, s, truthy
from .model import Db

NCR_ST_ORD = ["미통보", "발행", "대책요청", "대책서 검토", "보완요청", "승인(검증대기)", "검증 무효", "종결"]
REQ_TYPES = ["8D 보고서", "간이 대책서", "단순 통보"]
ST_CLS = {"미통보": "warn", "발행": "mut", "대책요청": "inf", "보완요청": "warn", "대책서 검토": "inf", "승인(검증대기)": "ok",
          "검증 무효": "bad", "종결": "ok", R.FORCED: "mut"}
FAR_CLS = {"요청": "inf", "지연": "bad", "회신": "ok", "재분석 요청": "warn"}
VD_CLS = {"승인": "ok", "보완요청": "warn", "반려": "bad"}
STATUS_OPTS = [("open", "미종결"), ("late", "지연 항목"), ("replyLate", "대책서 회신 지연"), ("verifyLate", "유효성 검증 지연"), ("", "전체"),
               ("미통보", "미통보"), ("발행", "발행"), ("대책요청", "대책요청"), ("대책서 검토", "대책서 검토"), ("보완요청", "보완요청"),
               ("승인(검증대기)", "승인 · 검증 대기"), ("검증 무효", "검증 무효"), ("종결", "종결"),
               ("force", R.FORCED), ("noReply", "대책서 미회신 (강제 종결 포함)")]
HEAD = ["NCR 번호", "발행일", "협력사", "부품", "차종", "제목", "상태", "통보", "회신 기한", "회신일", "유효성 기한", "연결 불량", "담당"]


def _t(v) -> str:
    return "" if v is None else (str(int(v)) if isinstance(v, float) and v == int(v) else str(v))


def ncr_models(db: Db, n: dict) -> list[str]:
    """NCR 차종 — 연결 불량의 차종, 없으면 부품이 들어가는 차종 (기준정보 + BOM)."""
    ms = []
    for i in n.get("defectIds") or []:
        m = (db.by_id("defects", i) or {}).get("model")
        if truthy(m) and m not in ms:
            ms.append(m)
    if ms:
        return sorted(ms, key=P._natkey)
    if not truthy(n.get("partNo")):
        return []
    p = next((x for x in db.c["parts"] if x.get("partNo") == n["partNo"]), None)
    return P.insp_models_of(db, p) if p else []


@dataclass
class NcrFilter:
    status: str = "open"
    q: str = ""
    sup: str = ""
    type: str = ""
    frm: str = ""
    to: str = ""


def filter_ncrs(db: Db, f: NcrFilter) -> list[dict]:
    q = f.q.lower()
    out = []
    for n in db.ncrs:
        st, fl = R.ncr_status(n), R.ncr_flags(db, n)
        if f.sup and n.get("supplierId") != f.sup:
            continue
        if f.type and or_(n.get("reqType"), "8D 보고서") != f.type:
            continue
        if f.frm and s(or_(n.get("issueDate"), "")) < f.frm:
            continue
        if f.to and s(or_(n.get("issueDate"), "")) > f.to:
            continue
        if f.status == "open" and st == "종결":
            continue
        if f.status == "late" and not (fl["replyLate"] or fl["verifyLate"] or fl["requestLate"] or fl["d3Late"]):
            continue
        if f.status == "replyLate" and not fl["replyLate"]:
            continue
        if f.status == "verifyLate" and not fl["verifyLate"]:
            continue
        if f.status == "force" and not R.ncr_forced(n):
            continue
        if f.status == "noReply" and not R.ncr_no_reply(db, n):
            continue
        if f.status and f.status not in ("open", "late", "replyLate", "verifyLate", "force", "noReply") and st != f.status:
            continue
        if q:
            hay = " ".join(_t(v) for v in [n.get("no"), n.get("title"), n.get("partNo"), n.get("partName"), P.sup_name(db, n.get("supplierId")),
                                           n.get("owner"), *ncr_models(db, n)]).lower()
            if q not in hay:
                continue
        out.append(n)
    out.sort(key=lambda n: s(or_(n.get("no"), "")), reverse=True)
    out.sort(key=lambda n: s(or_(n.get("issueDate"), "")), reverse=True)
    return out


def dday(db: Db, due, done: bool) -> list[tuple[str, str]]:
    """기한과 남은 날 — [(글, 색), …]."""
    if not truthy(due):
        return [("-", "dim")]
    if done:
        return [(_t(due), "dim")]
    d = diff_days(db.today, due)
    return [(_t(due), ""), ("D+" + str(-d) if d < 0 else "D-day" if d == 0 else "D-" + str(d), "bad" if d < 0 else "warn" if d <= 2 else "mut")]


def nudge_logs(n: dict) -> list[dict]:
    return sorted((l for l in (n.get("logs") or []) if isinstance(l, dict) and truthy(l.get("nudge")) and not truthy(l.get("void"))),
                  key=lambda l: s(or_(l.get("date"), "")))


def ncr_steps(db: Db, n: dict) -> dict:
    """단계 막대: 발행 → 협력사 통보 → (D3 봉쇄 → 대책서 회신 → 대책 승인 → 유효성 검증) → 종결."""
    t, info, st = db.today, n.get("reqType") == "단순 통보", R.ncr_status(n)
    closed, notified = st == "종결", R.ncr_notified(n)
    S = [{"l": "발행", "d": n.get("issueDate"), "done": True},
         {"l": "협력사 통보", "d": or_(n.get("notifyDate"), "" if notified else add_days(or_(n.get("issueDate"), t), R.NOTIFY_GRACE)),
          "done": notified or closed, "due": add_days(n["issueDate"], R.NOTIFY_GRACE) if not notified and truthy(n.get("issueDate")) else ""}]
    if not info:
        S.append({"l": "D3 봉쇄", "d": or_(n.get("d3Date"), n.get("d3Due")), "done": truthy(n.get("d3Date")) or truthy(n.get("replyDate")),
                  "due": n.get("d3Due") if not truthy(n.get("d3Date")) else False, "skip": not truthy(n.get("d3Date")) and not truthy(n.get("d3Due"))})
        S.append({"l": "대책서 회신", "d": or_(n.get("replyDate"), n.get("dueDate")), "done": truthy(n.get("replyDate")),
                  "due": n.get("dueDate") if not truthy(n.get("replyDate")) else False})
        ad = add_days(n["replyDate"], num(db.settings.get("approveDays")) or 3) if truthy(n.get("replyDate")) and not truthy(n.get("validity")) else ""
        S.append({"l": "대책 승인", "d": or_(n.get("approvedDate"), ad), "done": n.get("validity") == "적정",
                  "due": "" if n.get("validity") == "적정" else ad})
        S.append({"l": "유효성 검증", "d": or_(n.get("verifyDate"), n.get("verifyDue")),
                  "done": truthy(n.get("verifyDate")) and n.get("verifyResult") == "유효",
                  "due": n.get("verifyDue") if not truthy(n.get("verifyDate")) else False})
    S.append({"l": "종결", "d": R.ncr_close_date(n), "done": closed})
    if R.ncr_forced(n):                  # 하지 않은 단계는 비워 둠 (지난 것처럼 보이지 않게) · 기한도 보지 않음
        for x in S:
            x.update(state="past" if x["done"] else "", late=False, due="", d=x["d"] if x["done"] else "")
        return {"S": S, "cur": len(S), "closed": True, "bad": False, "forced": True}
    cur = next((i for i, x in enumerate(S) if not x["done"] and not x.get("skip")), len(S))
    for i, x in enumerate(S):
        x["state"] = "past" if i < cur or x["done"] else "cur" if i == cur else ""
        x["late"] = (not x["done"]) and truthy(x.get("due")) and t > s(x["due"])
    return {"S": S, "cur": cur, "closed": closed, "bad": st == "검증 무효"}


def mini(db: Db, n: dict) -> list[bool]:
    """단계 점 (v6 ncrMini) — 발행 뒤의 단계마다 지났는지."""
    r = ncr_steps(db, n)
    if r.get("forced"):
        return [bool(x["done"]) for x in r["S"][1:]]
    return [bool(i + 1 < r["cur"] or x["done"]) for i, x in enumerate(r["S"][1:])]


def step_text(db: Db, x: dict) -> str:
    """단계 한 칸의 아랫줄 (v6 ncrTrack): 날짜(월-일) · 기한 · 남은 날."""
    if not truthy(x.get("d")):
        body = "–"
    else:
        body = ("기한 " if truthy(x.get("due")) and not x["done"] else "") + _t(x["d"])[5:]
    if x["state"] == "cur" and truthy(x.get("due")) and not x["done"]:
        k = diff_days(db.today, x["due"])
        body += f" · D+{-k} 초과" if k < 0 else " · 오늘" if k == 0 else f" · D-{k}"
    elif x["late"]:
        body += " 초과"
    return body


def mode_default(n: dict) -> str:
    """NCR 창을 열 때의 화면: issue(발행 정보) · reply(회신) · verify(검증)."""
    st = R.ncr_status(n)
    if st in ("대책요청", "대책서 검토", "보완요청"):
        return "reply"
    if n.get("reqType") == "단순 통보" and not truthy(n.get("verifyDate")):
        return "issue"
    return "verify" if st in ("승인(검증대기)", "검증 무효", "종결") else "issue"


def cells(db: Db, n: dict) -> dict:
    """한 줄: cells = 칸마다 [(글, 색), …] 의 줄 목록, buttons = 줄의 단추 글, late = 지연 줄."""
    st, fl = R.ncr_status(n), R.ncr_flags(db, n)
    rt = or_(n.get("reqType"), "8D 보고서")
    info = n.get("reqType") == "단순 통보"
    one = lambda v, cls="": [[(_t(v), cls)]]  # noqa: E731
    buttons: list[str] = []
    # 제목
    tags = [(rt, "inf" if rt == "8D 보고서" else "mut")]
    if truthy(n.get("basis")):
        tags.append((_t(n["basis"]), "inf"))
    if truthy(n.get("repeatOf")):
        tags.append(("재발", "bad"))
    if n.get("siteAudit") == "요청":
        tags.append(("현장 감사", "inf"))
    title = [[(_t(n.get("title")), "")], tags]
    # 상태
    line = [(R.ncr_label(n), ST_CLS.get(R.ncr_label(n), "mut"))]
    fs = R.far_state(db, n)
    if fs:
        line.append((f"FAR {fs}", FAR_CLS[fs]))
    status = [line]
    if R.ncr_esc(db, n):
        status.append([(f"에스컬레이션 {R.ncr_rejects(db, n)}회", "bad")])
    # 통보
    if truthy(n.get("notifyDate")):
        ln = [(_t(n["notifyDate"]), "")]
        if n.get("noticeDocs"):
            ln.append((str(len(n["noticeDocs"])), "inf"))
        notify = [ln]
        if truthy(n.get("notifyMethod")):
            notify.append([(_t(n["notifyMethod"]), "dim")])
        if truthy(n.get("requestDate")) and n["requestDate"] != n["notifyDate"] and not info:
            notify.append([(f"대책 요청 {n['requestDate']}", "dim")])
    elif R.ncr_notified(n):
        notify = [[("통보", "ok"), ("(일자 미기록)", "dim")]]
    else:
        late = R.notify_late(db, n)
        notify = [[("통보 지연" if late else "미통보", "bad" if late else "warn")]]
        buttons.append("통보 완료")
    # 회신 기한
    due = [dday(db, n.get("dueDate"), truthy(n.get("replyDate")) or R.ncr_forced(n))]
    if fl["d3Late"]:
        due.append([("D3 봉쇄 지연", "bad")])
    # 회신일
    if truthy(n.get("replyDate")):
        ln = [(_t(n["replyDate"]), "")]
    elif st == "대책요청" and not info:
        ln = []
        buttons.append("회신 접수")
    else:
        ln = [("-", "dim")]
    reply = [ln]
    rs = n.get("resubs") or []
    if rs:
        last = _t((rs[-1] or {}).get("date"))[5:]
        reply.append([(f"재회신 {last}" + (f" ({len(rs)}회)" if len(rs) > 1 else ""), "dim")])
    if st == "보완요청":
        buttons.append("재회신 접수")
        reply.append([])                       # v6: 단추가 한 줄을 차지함 — 뒤의 표시는 그 줄에 이어짐
    tail = []
    if not truthy(n.get("replyDate")) and nudge_logs(n):
        reply.append([(f"독촉 {len(nudge_logs(n))}회", "dim")])
    if n.get("replyDocs"):
        tail.append((str(len(n["replyDocs"])), "inf"))
    if truthy(n.get("replyDate")) and truthy(n.get("dueDate")) and s(n["replyDate"]) > s(n["dueDate"]):
        tail.append(("지연접수", "warn"))
    reply[-1] = reply[-1] + tail
    if truthy(n.get("evalVerdict")):
        reply.append([(f"{_t(n.get('evalScore'))}점 {n['evalVerdict']}", VD_CLS.get(n["evalVerdict"], "mut"))])
    buttons += ["발행 정보"] + ([] if info else ["회신"]) + ["검증"]
    return {"cells": [one(n.get("no")), one(n.get("issueDate")), one(P.sup_name(db, n.get("supplierId"))),
                      [[(_t(n.get("partNo")), "")], [(_t(n.get("partName")), "dim")]], [[(m, "")] for m in ncr_models(db, n)], title, status,
                      notify, due, reply, [dday(db, n.get("verifyDue"), st == "종결")], one(len(n.get("defectIds") or [])), one(n.get("owner"))],
            "buttons": buttons, "late": bool(P.late_info(db, "ncr", n)), "mode": mode_default(n)}


BADGES = ("ok", "warn", "bad", "inf", "mut")


def cell_badges(lines) -> list[list[str]]:
    """칸의 배지 [[색, 글], …] — v6 의 span.bg 와 같음."""
    return [[cls, " ".join(t.split())] for ln in lines for t, cls in ln if cls in BADGES]


def cell_text(lines) -> str:
    """칸의 글 (줄마다 조각을 빈칸으로 이음, 빈 줄은 뺌) — 골든 비교 · 검색 · 정렬에 씀."""
    out = []
    for ln in lines:
        t = " ".join(" ".join(x[0].split()) for x in ln if x[0].strip())
        if t:
            out.append(t)
    return "\n".join(out)
