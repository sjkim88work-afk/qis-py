"""'공정 감사' 로 발행한 NCR 을 협력사 심사 · 평가로 옮김 (v6.1 에 없음 — 2026-12-30 사용자 요청).

- 같은 협력사 · 감사일 · 감사 구분 · 감사 번호의 NCR 은 심사 한 건으로 묶고, NCR 하나가 지적 하나가 된다 (감사일이 없으면 따로).
- 원래 NCR 은 통째로 지적의 ncr 에 넣어 둔다 — 대책서 · 평가 · 진행 기록 · 첨부 · 번호가 모두 남고, 보기 전용으로 열 수 있다.
- 모르는 것은 채우지 않는다: 계획일 (계획 대비 실적에 넣지 않음) · 심사 결과 · 보고서는 빈칸, 지적 등급은 '미정'.
- 불량이나 RCA 와 이어진 NCR, 협력사가 빈 NCR 은 옮기지 않고 까닭을 알린다.
순서 (화면): 백업 → 심사 저장 → NCR 삭제. 심사가 모두 저장된 뒤에만 NCR 을 지운다.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from . import rules as R
from . import supaudit as SA
from ..write import docno
from .defect_form import now_iso, uid
from .js import js_trim, s, truthy
from .model import Db
from .ncr_form import D8

BASIS = "공정 감사"
LEVEL = "미정"
KINDS = {"특별 감사": ("특별 심사", "공정"), "제품 감사": ("정기 심사", "제품"), "시스템 감사": ("정기 심사", "시스템")}


@dataclass
class Plan:
    """옮길 것 — news: 새 심사 기록, moved: [(NCR, 심사 번호)], left: [(NCR, 옮기지 않는 까닭)]."""
    news: list[dict] = field(default_factory=list)
    moved: list[tuple[dict, str]] = field(default_factory=list)
    left: list[tuple[dict, str]] = field(default_factory=list)


def _t(v) -> str:
    return js_trim(s(v)) if truthy(v) else ""


def targets(db: Db) -> list[dict]:
    return [n for n in db.ncrs if n.get("basis") == BASIS]


def why_not(db: Db, n: dict) -> str:
    nid = n.get("id")
    ds = {d.get("id") for d in db.defects if d.get("ncrId") == nid} | {i for i in n.get("defectIds") or [] if db.by_id("defects", i)}
    if ds:
        return f"불량 {len(ds)}건과 연결됨"
    if (truthy(n.get("caseId")) and db.by_id("cases", n["caseId"])) or any(c.get("NcrId") == nid for c in db.c.get("cases", [])):
        return "RCA 와 연결됨"
    if not db.by_id("suppliers", n.get("supplierId")):
        return "협력사가 비어 있음"
    return ""


def day_of(db: Db, n: dict) -> str:
    """심사한 날 — 감사일, 없으면 발행일 (오늘을 넘지 않게)."""
    return min(_t(n.get("auditDate")) or _t(n.get("issueDate")) or db.today, db.today)


def _finding(db: Db, n: dict, seq: int) -> dict:
    st, told = R.ncr_status(n), R.ncr_notified(n)
    info = n.get("reqType") == "단순 통보"
    req = (_t(n.get("notifyDate") if info else n.get("requestDate")) or _t(n.get("notifyDate")) or _t(n.get("issueDate"))) if told or st == "종결" else ""
    due = "" if info or not req else _t(n.get("dueDate"))
    text = "\n".join(dict.fromkeys(x for x in (_t(n.get("title")), _t(n.get("finding")) or _t(n.get("defectDesc"))) if x))
    act = [f"{lab}: {_t(n.get(k))}" for k, lab in D8 if k in ("d3", "d4", "d5", "d6", "d7") and _t(n.get(k))]
    if _t(n.get("verifyDate")):
        act.append(f"유효성 검증: {_t(n.get('verifyResult')) or '-'} ({_t(n['verifyDate'])})")
    if R.ncr_forced(n):
        act.append(f"{R.FORCED}: {_t(n['forceClose'].get('reason')) or '-'}")
    done = st == "종결"
    return {"id": uid(), "seq": seq, "level": LEVEL, "text": text or s(n.get("no") or ""), "reqDate": req, "dueDate": due if due >= req else "",
            "replyDate": "" if st == "보완요청" else _t(n.get("replyDate")),           # 보완을 기다리는 중 — 아직 회신 전
            "action": "\n".join(act), "docs": [i for k in ("noticeDocs", "replyDocs", "concDocs") for i in n.get(k) or []],
            "okDate": (R.ncr_close_date(n) or _t(n.get("updatedAt"))[:10] or db.today) if done else "", "okBy": _t(n.get("owner")) if done else "",
            "ncrNo": s(n.get("no") or ""), "ncr": copy.deepcopy(n)}


def plan(db: Db, now: str | None = None) -> Plan:
    now = now or now_iso()
    out, groups = Plan(), {}
    for n in sorted(targets(db), key=lambda n: (day_of(db, n), s(n.get("no") or ""))):
        why = why_not(db, n)
        if why:
            out.left.append((n, why))
            continue
        key = (n["supplierId"], _t(n["auditDate"]), _t(n.get("auditType")), _t(n.get("auditRef"))) if _t(n.get("auditDate")) else n["id"]
        groups.setdefault(key, []).append(n)
    for ns in groups.values():
        n, day = ns[0], day_of(db, ns[0])
        kind, scope = KINDS.get(n.get("auditType"), ("정기 심사", "공정"))
        no = docno.next_no(SA.COLL, db.settings, SA.audits(db) + out.news, day)
        note = " · ".join(x for x in (_t(n.get("auditType")), _t(n.get("auditRef")), f"NCR 에서 옮김 ({db.today})") if x)
        pn = {_t(x.get("partNo")) for x in ns}               # 대표 제품 — 묶은 NCR 의 품번이 모두 같을 때만
        one = pn.pop() if len(pn) == 1 and SA.has_product(scope) else ""
        fill = SA.part_fill(db, one) or {}
        prod = {"partNo": one, "partName": _t(n.get("partName")) or fill.get("partName", "") if one else "", "model": fill.get("model", "")}
        out.news.append({"id": uid(), "no": no, "supplierId": n["supplierId"], "supplierName": s(db.by_id("suppliers", n["supplierId"]).get("name") or ""),
                         "kind": kind, "scope": scope, **prod, "planDate": "", "auditor": _t(n.get("owner")), "doneDate": day, "result": "", "note": note,
                         "reportDocs": [], "findings": [_finding(db, x, i) for i, x in enumerate(ns, 1)], "fromNcr": True, "createdAt": now, "updatedAt": now})
        out.moved += [(x, no) for x in ns]
    return out


def old_view(db: Db, a: dict, f: dict) -> Db:
    """옮긴 NCR 이 다시 들어 있는 사본 — 원래 NCR 창을 보기 전용으로 여는 데만 씀 (db 는 그대로)."""
    v = copy.copy(db)
    n = {**copy.deepcopy(f["ncr"]), "supplierId": a.get("supplierId") or f["ncr"].get("supplierId")}
    v.c = {**db.c, "ncrs": [*(x for x in db.ncrs if x.get("id") != n["id"]), n]}
    v._by_id, v._memo, v.listeners = {}, {}, []
    return v
