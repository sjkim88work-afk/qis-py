"""협력사 심사 (내가 협력사에 가서 하는 2자 심사) (v6.1 에 없음 — 2026-12-30 사용자 요청) — 협력사별 심사 계획 · 실시 결과 · 보고서와 지적 사항.

지적 사항은 불량 NCR 과 섞지 않는다: 이 기록 (saudits) 안에만 있고 번호도 따로 (심사 번호-1, -2 …) 이며,
NCR 건수 · 회신율 · PPM · 협력사 F/U 는 이 묶음을 읽지 않는다.
기록 한 건 = 심사 한 번:
{id, no, supplierId, supplierName, kind, scope, planDate, auditor, doneDate, result, note, reportDocs: [첨부 id], findings: [지적]}
지적 = {id, seq, level, text, reqDate, dueDate, replyDate, action, docs: [첨부 id], okDate, okBy}
흐름: 계획 → 실시 → 보고서 첨부 → 지적마다 (개선 요청 → 개선 결과 회신 → 확인 · 종결) → 완료. 판정은 모두 날짜에서 계산한다.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

from ..write import docno
from .defect_form import Built, now_iso, uid
from .js import add_days, diff_days, js_trim, s
from .model import Db, type_days
from .progress import sup_name as _sup_name

COLL = "saudits"
KINDS = ["정기 심사", "특별 심사", "신규 등록 심사", "사후 확인 심사"]
SCOPES = ["공정", "제품", "시스템"]
RESULTS = ["", "적합", "조건부 적합", "부적합"]
LEVELS = ["중부적합", "경부적합", "관찰사항"]
SOON = 30                        # '30일 안 계획'
VIEWS = ("late", "soon", "find", "done")
STATUS_OPTS = [("", "전체 상태"), ("late", "지연"), ("soon", "30일 안 심사 계획"), ("find", "종결 안 된 지적"), ("done", "완료")]
FIELDS = ("supplierId", "kind", "scope", "planDate", "auditor", "doneDate", "result", "note")
F_FIELDS = ("level", "text", "reqDate", "dueDate", "replyDate", "action", "okDate", "okBy")


@dataclass
class St:
    """상태 한 가지 — 표의 글 · 색 · 지금 할 일."""
    t: str
    cls: str
    do: str
    key: str                     # 심사: plan · report · find · done / 지적: ask · wait · check · done
    late: int = 0                # 기한을 넘긴 날 수


def _arr(v) -> list:
    return v if isinstance(v, list) else []


def findings(a: dict) -> list[dict]:
    return [f for f in _arr(a.get("findings")) if isinstance(f, dict)]


def audits(db: Db) -> list[dict]:
    return db.c.get(COLL, [])


def sup_name(db: Db, a: dict) -> str:
    """협력사 이름. 기준정보에서 지운 협력사는 저장할 때 적어 둔 이름."""
    return s(_sup_name(db, a.get("supplierId")) or a.get("supplierName") or "")


def f_no(a: dict, f: dict) -> str:
    return f"{s(a.get('no') or '')}-{f.get('seq') or '?'}"


def _over(db: Db, d) -> int:
    """기한 d 를 넘긴 날 수 (안 넘겼거나 기한이 없으면 0)."""
    return max(0, diff_days(d, db.today)) if d else 0


def _dn(db: Db, d) -> str:
    k = diff_days(db.today, d)
    return "D-day" if k == 0 else f"D-{k}"


# ---- 판정 ----
def f_state(db: Db, f: dict) -> St:
    if f.get("okDate"):
        return St("종결", "ok", "", "done")
    if f.get("replyDate"):
        return St("확인 필요", "warn", "개선 결과를 확인하고 종결하세요", "check")
    if not f.get("reqDate"):
        return St("요청 전", "warn", "협력사에 개선을 요청하세요", "ask")
    n = _over(db, f.get("dueDate"))
    if n:
        return St(f"회신 지연 {n}일", "bad", "협력사에 개선 결과 회신을 요청하세요", "wait", n)
    return St(f"회신 대기 {_dn(db, f['dueDate'])}" if f.get("dueDate") else "회신 대기", "mut", "협력사 회신을 기다립니다", "wait")


def open_findings(a: dict) -> list[dict]:
    return [f for f in findings(a) if not f.get("okDate")]


def state(db: Db, a: dict) -> St:
    if not a.get("doneDate"):
        n = _over(db, a.get("planDate"))
        if n:
            return St(f"실시 지연 {n}일", "bad", "심사를 실시하고 결과를 적거나 계획일을 바꾸세요", "plan", n)
        return St(f"계획 {_dn(db, a['planDate'])}" if a.get("planDate") else "계획", "mut", "계획일에 심사를 실시합니다", "plan")
    if not _arr(a.get("reportDocs")):
        n = _over(db, a["doneDate"])
        return St(f"보고서 없음 {n}일" if n else "보고서 없음", "bad" if n else "warn", "심사 보고서를 첨부하세요", "report", n)
    op = open_findings(a)
    if op:
        sts = [f_state(db, f) for f in op]
        late = [x for x in sts if x.late]
        if late:
            top = max(late, key=lambda x: x.late)
            return St(f"회신 지연 {top.late}일", "bad", f"지적 {len(late)}건의 개선 결과 회신을 협력사에 요청하세요", "find", top.late)
        for k in ("ask", "check"):
            n = sum(1 for x in sts if x.key == k)
            if n:
                return St(f"지적 {len(op)}건 조치 중", "warn",
                          f"지적 {n}건의 개선을 협력사에 요청하세요" if k == "ask" else f"지적 {n}건의 개선 결과를 확인하세요", "find")
        return St(f"지적 {len(op)}건 조치 중", "mut", "협력사 회신을 기다립니다", "find")
    if not a.get("result"):
        return St("결과 없음", "warn", "심사 결과를 고르세요", "report")
    return St("완료", "ok", "", "done")


def _late(db: Db, a: dict) -> bool:
    """늦은 것이 하나라도 있으면 (보고서가 없어도 회신이 늦은 지적이 있으면 지연)."""
    return bool(state(db, a).late) or any(f_state(db, f).late for f in findings(a))


def in_view(db: Db, a: dict, view: str) -> bool:
    if view == "late":
        return _late(db, a)
    if view == "soon":
        return not a.get("doneDate") and bool(a.get("planDate")) and 0 <= diff_days(db.today, a["planDate"]) <= SOON
    if view == "find":
        return bool(open_findings(a))
    if view == "done":
        return state(db, a).key == "done"
    return True


# ---- 목록 ----
@dataclass
class Filter:
    view: str = ""
    sup: str = ""
    q: str = ""
    frm: str = ""
    to: str = ""


def day_of(a: dict) -> str:
    """심사한 날 (아직이면 계획일) — 기간 거르기 · 순서."""
    return s(a.get("doneDate") or a.get("planDate") or "")


def _hit(db: Db, a: dict, f: Filter) -> bool:
    if f.sup and a.get("supplierId") != f.sup:
        return False
    d = day_of(a)
    if (f.frm and d < f.frm) or (f.to and d > f.to):
        return False
    q = f.q.strip().lower()
    if q:
        words = [sup_name(db, a), *(a.get(k) for k in ("no", "kind", "scope", "auditor", "result", "note")),
                 *(x.get(k) for x in findings(a) for k in ("text", "action", "level"))]
        return q in " ".join(s(w or "") for w in words).lower()
    return True


def pick(db: Db, f: Filter) -> list[dict]:
    """늦은 것 → 끝나지 않은 것 (날짜 빠른 순) → 완료 (최근 순)."""
    rs = [a for a in audits(db) if _hit(db, a, f) and in_view(db, a, f.view)]
    done = sorted((a for a in rs if state(db, a).key == "done"), key=day_of, reverse=True)
    rest = sorted((a for a in rs if state(db, a).key != "done"), key=lambda a: (not _late(db, a), day_of(a)))
    return rest + done


def pick_findings(db: Db, f: Filter) -> list[tuple[dict, dict]]:
    """지적 목록 [(심사, 지적)] — 늦은 것 → 끝나지 않은 것 → 종결."""
    out = [(a, x) for a in audits(db) if _hit(db, a, f) for x in findings(a)]
    if f.view == "late":
        out = [p for p in out if f_state(db, p[1]).late]
    elif f.view == "done":
        out = [p for p in out if p[1].get("okDate")]
    elif f.view == "find":
        out = [p for p in out if not p[1].get("okDate")]
    elif f.view == "soon":
        out = [p for p in out if in_view(db, p[0], "soon")]

    def key(p):
        st = f_state(db, p[1])
        return (st.key == "done", -st.late, s(p[1].get("dueDate") or "9999"), f_no(*p))
    return sorted(out, key=key)


def kpis(db: Db) -> dict:
    A = audits(db)
    year = db.today[:4]
    late = [a for a in A if _late(db, a)]
    soon = [a for a in A if in_view(db, a, "soon")]
    fs = [f for a in A for f in open_findings(a)]
    plan = [a for a in A if s(a.get("planDate") or "")[:4] == year]
    done = [a for a in plan if a.get("doneDate")]
    fl = sum(1 for f in fs if f_state(db, f).late)
    return {
        "late": {"l": "지연", "v": len(late), "s": "실시 · 보고서 · 지적 회신", "cls": "bad" if late else ""},
        "soon": {"l": "30일 안 심사 계획", "v": len(soon), "s": f"다음 {min(a['planDate'] for a in soon)}" if soon else "계획 없음", "cls": ""},
        "find": {"l": "종결 안 된 지적", "v": len(fs), "s": f"회신 지연 {fl}건" if fl else "회신 지연 없음", "cls": "warn" if fs else ""},
        "done": {"l": "올해 계획 대비 실시", "v": f"{len(done)}/{len(plan)}", "s": f"{year}년 계획한 심사", "cls": ""},
    }


def badge_n(db: Db) -> int:
    """메뉴 옆 숫자 — 늦은 심사."""
    return sum(1 for a in audits(db) if _late(db, a))


# ---- 등록 · 수정 ----
def next_no(db: Db, day: str) -> str:
    return docno.next_no(COLL, db.settings, audits(db), day or db.today)


def blank(db: Db, supplier_id: str = "") -> dict:
    owners = db.settings.get("owners") or []
    return {"supplierId": supplier_id, "kind": KINDS[0], "scope": SCOPES[0], "planDate": "", "auditor": owners[0] if owners else "",
            "doneDate": "", "result": "", "note": "", "reportDocs": [], "findings": []}


def new_finding(a: dict) -> dict:
    seq = max((int(f.get("seq") or 0) for f in findings(a)), default=0) + 1
    return {"id": uid(), "seq": seq, "level": LEVELS[1], "text": "", "reqDate": "", "dueDate": "", "replyDate": "", "action": "", "docs": [],
            "okDate": "", "okBy": ""}


def due_for(db: Db, req: str) -> str:
    """개선 요청일의 회신 기한 — 설정의 8D 회신 일수를 같이 씀."""
    return add_days(req, type_days("8D 보고서", db.settings)) if req else ""


def check(db: Db, o: dict) -> str:
    """저장 전 확인 — 걸린 이유 (없으면 '')."""
    if not (o.get("supplierId") or o.get("supplierName")):
        return "협력사를 고르세요"
    if not o.get("planDate"):
        return "계획일을 입력하세요"
    if (o.get("doneDate") or "") > db.today:
        return "실시일은 오늘 이후일 수 없습니다"
    if o.get("result") and not o.get("doneDate"):
        return "결과를 적으려면 실시일을 입력하세요"
    if o.get("findings") and not o.get("doneDate"):
        return "지적 사항을 적으려면 실시일을 입력하세요"
    for f in _arr(o.get("findings")):
        n = f.get("seq")
        if not js_trim(f.get("text") or ""):
            return f"지적 {n}: 지적 내용을 입력하세요"
        if f.get("dueDate") and not f.get("reqDate"):
            return f"지적 {n}: 개선 요청일을 입력하세요"
        if f.get("reqDate") and f.get("dueDate") and f["dueDate"] < f["reqDate"]:
            return f"지적 {n}: 회신 기한이 개선 요청일보다 빠릅니다"
        if any((f.get(k) or "") > db.today for k in ("replyDate", "okDate")):
            return f"지적 {n}: 회신일과 종결일은 오늘 이후일 수 없습니다"
        if f.get("okDate") and not f.get("replyDate") and f.get("level") != "관찰사항":
            return f"지적 {n}: 종결하려면 개선 결과 회신일을 입력하세요"
        if f.get("okDate") and f.get("replyDate") and f["okDate"] < f["replyDate"]:
            return f"지적 {n}: 종결일이 회신일보다 빠릅니다"
    return ""


def save(db: Db, rid: str | None, o: dict, now: str | None = None, new_id: str | None = None) -> Built:
    """o = 창의 값 (FIELDS · reportDocs · findings). 번호는 처음 저장할 때 정하고 바꾸지 않음."""
    now = now or now_iso()
    old = db.by_id(COLL, rid) if rid else None
    if rid and old is None:
        return Built(error="이 심사 기록을 찾을 수 없습니다")
    o = {**{k: js_trim(o.get(k) or "") for k in FIELDS}, "reportDocs": list(_arr(o.get("reportDocs"))),
         "findings": [{**f, **{k: js_trim(f.get(k) or "") for k in F_FIELDS}} for f in copy.deepcopy(_arr(o.get("findings")))]}
    name = _sup_name(db, o["supplierId"]) or (old or {}).get("supplierName") or ""
    o["supplierName"] = name
    err = check(db, o)
    if err:
        return Built(error=err)
    if old is not None:
        r = {**copy.deepcopy(old), **o, "updatedAt": now}
    else:
        r = {"id": new_id or uid(), "no": next_no(db, o["planDate"]), **o, "createdAt": now, "updatedAt": now}
    return Built(changes=[(COLL, r["id"], r)], record=r, message=f"{name} 협력사 심사 {r['no']} 저장됨 — {state(db, r).t}")


# ---- 삭제 ----
def delete_ask(db: Db, rid: str) -> tuple[str, str]:
    a = db.by_id(COLL, rid) or {}
    n = len(_arr(a.get("reportDocs"))) + sum(len(_arr(f.get("docs"))) for f in findings(a))
    items = [f"{s(a.get('no') or '')} · {sup_name(db, a)} · {day_of(a)}", f"지적 사항 {len(findings(a))}건도 함께 삭제" if findings(a) else "",
             f"첨부 {n}개 — 파일은 지우지 않고 남겨 둡니다" if n else ""]
    return "이 심사 기록을 삭제할까요?", "\n".join(x for x in items if x)


def delete(db: Db, rid: str) -> Built:
    a = db.by_id(COLL, rid)
    if a is None:
        return Built(error="이 심사 기록을 찾을 수 없습니다")
    return Built(changes=[(COLL, rid, None)], message=f"협력사 심사 {s(a.get('no') or '')} 기록을 삭제했습니다")
