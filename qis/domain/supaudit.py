"""협력사 심사 (내가 협력사에 가서 하는 2자 심사) (v6.1 에 없음 — 2026-12-30 사용자 요청) — 협력사별 심사 계획 · 실시 결과 · 보고서와 지적 사항.

지적 사항은 불량 NCR 과 섞지 않는다: 이 기록 (saudits) 안에만 있고 번호도 따로 (심사 번호-1, -2 …) 이며,
NCR 건수 · 회신율 · PPM · 협력사 F/U 는 이 묶음을 읽지 않는다.
기록 한 건 = 심사 한 번:
{id, no, supplierId, supplierName, kind, scope, partNo, partName, model, planDate, auditor, doneDate, result, note, reportDocs: [첨부 id], findings: [지적]}
지적 = {id, seq, level, text, reqDate, dueDate, replyDate, action, docs: [첨부 id], okDate, okBy}
partNo · partName · model = 심사 대상이 공정 · 제품일 때의 대표 제품 (모두 비워도 됨).
planDate0 = 결재받은 계획의 계획일 — 그 해 계획서에 결재일이 있을 때 계획일을 바꾸면 남김 (계획 대비 실적은 이 날짜로 셈).
'공정 감사' NCR 에서 옮긴 심사 (fromNcr, qis/domain/ncr_move.py) 는 계획일이 없을 수 있고, 지적에 원래 번호 (ncrNo) 와 원래 NCR (ncr) 이 있음.
해마다의 계획서 (결재일 · 결재본 첨부 · 메모) 는 설정 문서의 saPlans {연도: {okDate, docs, note}}.
흐름: 계획 → 실시 → 보고서 첨부 → 지적마다 (개선 요청 → 개선 결과 회신 → 확인 · 종결) → 완료. 판정은 모두 날짜에서 계산한다.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

from ..write import docno
from .defect_form import Built, now_iso, uid
from .js import add_days, diff_days, js_trim, s
from .model import Db, type_days
from .progress import insp_models_of
from .progress import sup_name as _sup_name

COLL = "saudits"
KINDS = ["정기 심사", "특별 심사", "신규 등록 심사", "사후 확인 심사"]
SCOPES = ["공정", "제품", "시스템"]
RESULTS = ["", "적합", "조건부 적합", "부적합"]
NCR_FIELDS = ("noticeDocs", "replyDocs", "concDocs")
LEVELS = ["중부적합", "경부적합", "관찰사항"]
SOON = 30                        # '30일 안 계획'
VIEWS = ("late", "soon", "find", "done")
STATUS_OPTS = [("", "전체 상태"), ("late", "지연"), ("soon", "30일 안 심사 계획"), ("find", "종결 안 된 지적"), ("done", "완료")]
PRODUCT = ("partNo", "partName", "model")          # 대표 제품 — 품번 · 품명 · 차종
FIELDS = ("supplierId", "kind", "scope", *PRODUCT, "planDate", "auditor", "doneDate", "result", "note")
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


def has_product(scope) -> bool:
    """대표 제품을 정하는 심사 대상인지 (시스템 심사는 아님)."""
    return scope != "시스템"


def product(a: dict) -> str:
    """대표 제품 한 줄 — 품명 · 품번 · 차종."""
    return " · ".join(s(a[k]) for k in ("partName", "partNo", "model") if a.get(k))


def part_fill(db: Db, part_no: str) -> dict | None:
    """기준정보의 품번을 골랐을 때 채울 값 — {supplierId, partName, model}. 없는 품번이면 None."""
    p = next((x for x in db.c["parts"] if x.get("partNo") == part_no), None) if part_no else None
    return {"supplierId": s(p.get("supplierId") or ""), "partName": s(p.get("name") or ""), "model": ", ".join(insp_models_of(db, p))} if p else None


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
        words = [sup_name(db, a), *(a.get(k) for k in ("no", "kind", "scope", *PRODUCT, "auditor", "result", "note")),
                 *(x.get(k) for x in findings(a) for k in ("text", "action", "level", "ncrNo"))]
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
    plan = year_audits(db, year)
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


# ---- 연간 계획 · 실적 ----
PLAN_KEY = "saPlans"


def base_day(a: dict) -> str:
    """계획 대비 실적의 기준 — 결재받은 계획일 (바꾼 적이 없으면 지금 계획일)."""
    return s(a.get("planDate0") or a.get("planDate") or "")


def year_audits(db: Db, y: str) -> list[dict]:
    return sorted((a for a in audits(db) if base_day(a)[:4] == y), key=lambda a: (base_day(a), s(a.get("no") or "")))


def plan_years(db: Db) -> list[str]:
    """고를 연도 — 기록이 있는 해와 올해 · 내년 (내년 계획을 올해 말에 씀)."""
    now = int(db.today[:4])
    ys = {str(now), str(now + 1)} | {base_day(a)[:4] for a in audits(db)}
    return sorted((y for y in ys if len(y) == 4 and y.isdecimal()), reverse=True)


def plan_rec(db: Db, y: str) -> dict:
    """그 해 계획서 — {okDate: 결재일, docs: [첨부 id], note}."""
    box = db.settings.get(PLAN_KEY)
    x = box.get(y) if isinstance(box, dict) else None
    x = x if isinstance(x, dict) else {}
    return {"okDate": s(x.get("okDate") or ""), "docs": list(_arr(x.get("docs"))), "note": s(x.get("note") or "")}


def save_plan(db: Db, y: str, v: dict) -> tuple[list, str]:
    """돌려줌: (저장할 것, 오류 글). 다른 설정은 그대로."""
    if (v.get("okDate") or "") > db.today:
        return [], "결재일은 오늘 이후일 수 없습니다"
    st = copy.deepcopy(db.settings)
    box = st.get(PLAN_KEY)
    st[PLAN_KEY] = {**(box if isinstance(box, dict) else {}),
                    y: {"okDate": v.get("okDate") or "", "docs": list(_arr(v.get("docs"))), "note": js_trim(v.get("note") or "")}}
    return [("doc", "settings", st)], ""


@dataclass
class YearRow:
    """협력사 한 곳의 한 해 — 달 (1~12) 마다 계획한 심사와 실시한 (또는 실시가 늦은) 심사."""
    sid: str
    name: str
    items: list[dict]
    plan: dict[int, list[dict]]
    real: dict[int, list[dict]]

    @property
    def done(self) -> int:
        return sum(1 for a in self.items if a.get("doneDate"))


def _month_in(d: str, y: str) -> int:
    """그 해의 달. 다음 해로 넘어간 날은 12월, 앞선 해는 1월 칸에 (날짜를 모두 적음)."""
    return int(d[5:7]) if d[:4] == y else 12 if d[:4] > y else 1


def plan_late(db: Db, a: dict) -> bool:
    return not a.get("doneDate") and bool(_over(db, a.get("planDate")))


def year_rows(db: Db, y: str, every: bool = False) -> list[YearRow]:
    """every: 계획이 없는 협력사도 (화면에서 빈칸을 눌러 계획을 넣음)."""
    by: dict[tuple, list] = {(sp["id"], s(sp.get("name") or "")): [] for sp in db.c["suppliers"]} if every else {}
    for a in year_audits(db, y):
        by.setdefault((s(a.get("supplierId") or ""), sup_name(db, a)), []).append(a)
    out = []
    for (sid, name), items in by.items():
        r = YearRow(sid, name, items, {}, {})
        for a in items:
            r.plan.setdefault(int(base_day(a)[5:7]), []).append(a)
            if a.get("doneDate") or plan_late(db, a):
                r.real.setdefault(_month_in(a.get("doneDate") or a["planDate"], y), []).append(a)
        out.append(r)
    return sorted(out, key=lambda r: r.name)


def year_sum(db: Db, y: str) -> dict:
    """계획 · 실시 · 실시율 (%) · 계획한 달 안에 실시 · 지연 · 계획일 변경 · 지적 · 종결."""
    A = year_audits(db, y)
    done = [a for a in A if a.get("doneDate")]
    fs = [f for a in A for f in findings(a)]
    return {"plan": len(A), "done": len(done), "rate": rate(len(done), len(A)), "intime": sum(1 for a in done if a["doneDate"][:7] <= base_day(a)[:7]),
            "late": sum(1 for a in A if plan_late(db, a)), "moved": sum(1 for a in A if a.get("planDate0")),
            "find": len(fs), "closed": sum(1 for f in fs if f.get("okDate"))}


def rate(n: int, of: int) -> str:
    return f"{n * 100 // of}%" if of else "-"


def _md(d: str, y: str) -> str:
    """달 칸 안의 날짜 — 그 해면 '12/10', 다른 해면 '27-01-05'."""
    return f"{int(d[5:7])}/{int(d[8:10])}" if d[:4] == y else d[2:]


def plan_txt(a: dict, y: str) -> str:
    return f"○ {_md(base_day(a), y)}" + (f"\n→ {_md(a['planDate'], y)}" if a.get("planDate0") else "")


def real_txt(a: dict, y: str) -> str:
    return f"● {_md(a['doneDate'], y)}" if a.get("doneDate") else "지연"


# ---- 등록 · 수정 ----
def next_no(db: Db, day: str) -> str:
    return docno.next_no(COLL, db.settings, audits(db), day or db.today)


def blank(db: Db, supplier_id: str = "", plan: str = "") -> dict:
    owners = db.settings.get("owners") or []
    return {"supplierId": supplier_id, "kind": KINDS[0], "scope": SCOPES[0], **dict.fromkeys(PRODUCT, ""), "planDate": plan, "auditor": owners[0] if owners else "",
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
    if not o.get("planDate") and not (o.get("fromNcr") and o.get("doneDate")):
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
        if f.get("okDate") and not f.get("replyDate") and f.get("level") != "관찰사항" and not f.get("ncr"):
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
    if not has_product(o["scope"]):
        o.update(dict.fromkeys(PRODUCT, ""))
    name = _sup_name(db, o["supplierId"]) or (old or {}).get("supplierName") or ""
    o["supplierName"] = name
    if (old or {}).get("fromNcr"):
        o["fromNcr"] = True
    err = check(db, o)
    if err:
        return Built(error=err)
    if old is not None:
        r = {**copy.deepcopy(old), **o, "updatedAt": now}
        was = s(old.get("planDate") or "")
        first = r.pop("planDate0", "") or (was if was != o["planDate"] and plan_rec(db, was[:4])["okDate"] else "")
        if first and first != o["planDate"]:         # 결재받은 계획일은 남김 (제자리로 돌리면 지움)
            r["planDate0"] = first
    else:
        r = {"id": new_id or uid(), "no": next_no(db, o["planDate"]), **o, "createdAt": now, "updatedAt": now}
    return Built(changes=[(COLL, r["id"], r)], record=r, message=f"{name} 협력사 심사 {r['no']} 저장됨 — {state(db, r).t}")


R_FIELDS = ("action", "docs", "replyDate", "okDate", "okBy")         # 개선 결과 창의 칸 (지적 입력 칸과 따로)


def save_reply(db: Db, rid: str, fid: str, v: dict, now: str | None = None) -> Built:
    """지적 하나의 개선 결과만 저장 — 심사와 다른 지적은 그대로."""
    a = db.by_id(COLL, rid)
    if a is None or not any(f.get("id") == fid for f in findings(a)):
        return Built(error="이 지적을 찾을 수 없습니다")
    b = save(db, rid, {**a, "findings": [{**f, **{k: v[k] for k in R_FIELDS}} if f.get("id") == fid else f for f in findings(a)]}, now)
    if not b.error:
        f = next(x for x in findings(b.record) if x["id"] == fid)
        b.message = f"지적 {f_no(b.record, f)} 개선 결과 저장됨 — {f_state(db, f).t}"
    return b


# ---- NCR 에서 옮긴 지적 ----
def moved_nos(db: Db) -> list[tuple]:
    """옮긴 NCR 의 [(번호, 발행일)] — 새 NCR 이 그 번호를 다시 쓰지 않게."""
    return [(f.get("ncrNo"), f["ncr"].get("issueDate")) for a in audits(db) for f in findings(a) if isinstance(f.get("ncr"), dict)]


def kept_files(a: dict | None) -> set:
    """원래 NCR 이 가리키는 첨부 — 지적에서 빼도 파일은 지우지 않음 (원래 NCR 보기에 필요)."""
    return {i for f in findings(a or {}) if isinstance(f.get("ncr"), dict) for k in NCR_FIELDS for i in _arr(f["ncr"].get(k))}


# ---- 삭제 ----
def delete_ask(db: Db, rid: str) -> tuple[str, str]:
    a = db.by_id(COLL, rid) or {}
    n = len(_arr(a.get("reportDocs"))) + sum(len(_arr(f.get("docs"))) for f in findings(a))
    items = [f"{s(a.get('no') or '')} · {sup_name(db, a)} · {day_of(a)}", f"지적 사항 {len(findings(a))}건도 함께 삭제" if findings(a) else "",
             f"첨부 {n}개 — 파일은 지우지 않고 남겨 둡니다" if n else "",
             "옮겨 온 원래 NCR 기록도 함께 삭제" if any(f.get("ncr") for f in findings(a)) else ""]
    return "이 심사 기록을 삭제할까요?", "\n".join(x for x in items if x)


def delete(db: Db, rid: str) -> Built:
    a = db.by_id(COLL, rid)
    if a is None:
        return Built(error="이 심사 기록을 찾을 수 없습니다")
    return Built(changes=[(COLL, rid, None)], message=f"협력사 심사 {s(a.get('no') or '')} 기록을 삭제했습니다")
