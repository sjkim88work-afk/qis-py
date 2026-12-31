"""불량 목록의 거르기 · '진행 · 다음 할 일' 칸 · 상태 칸 · 비용 — v6.1 defect/15a-defect-list.js · 15d-ica.js · 15c-far.js ·
core/01-util.js 에서 옮김 (HTML 은 빼고 내용만).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import rules as R
from .js import diff_days, js_round, locale_num, num, number, or_, s, truthy
from .model import Db
from .ppm import share_of
from .progress import sup_name

STATUS_OPTS = [
    ("", "전체 단계"), ("open", "미완료 전체"), ("처리 대기", "처리 대기"), ("inv", "귀책 조사 중 (FAR·RCA)"),
    ("NCR 발행 필요", "NCR 발행 필요"), ("ica", "사내 대책 진행"), ("ncrRec", "NCR 권고 · 미발행 (90일)"),
    ("공동 귀책 — 분담 협의", "공동 귀책 — 분담 협의"), ("처리 중", "처리 중"), ("대책서 대기", "대책서 대기"),
    ("대책서 검토", "대책서 검토"), ("대책서 보완", "대책서 보완"), ("done", "완료 전체"), ("vwait", "완료 · 검증 대기"),
]


# ---- 비용 · 구상 ----
def cost_total(d: dict):
    a = 0
    for c in d.get("costs") or []:
        a = a + num(c.get("amt"))
    return a


def need_cost(db: Db, d: dict) -> bool:
    """완료됐는데 비용이 하나도 없고 '비용 없음' 표시도 없음."""
    return R.is_done(db, d) and not (d.get("costs") or []) and not truthy(d.get("noCost"))


def claim_status(d: dict) -> str:
    c = d.get("claim")
    if not truthy(c):
        return ""
    if truthy(c.get("waive")):
        return "포기"
    rq, ag, rv = num(c.get("reqAmt")), num(c.get("agreeAmt")), num(c.get("recvAmt"))
    tgt = or_(ag, rq)
    if rv > 0 and (not truthy(tgt) or rv >= tgt):
        return "회수완료"
    if rv > 0:
        return "일부회수"
    if truthy(c.get("dispute")):
        return "이의"
    if truthy(ag):
        return "합의"
    if truthy(rq):
        return "청구"
    return ""


CLAIM_CLS = {"청구": "inf", "합의": "inf", "이의": "warn", "일부회수": "warn", "회수완료": "ok", "포기": "mut"}


def need_claim(d: dict) -> bool:
    r = d.get("resp")
    return (r == "협력사" or (r == "공동" and share_of(d) > 0)) and cost_total(d) > 0 and not claim_status(d)


def won(n) -> str:
    """Math.round(n || 0).toLocaleString('ko-KR') — 글자 금액도 숫자로 ('50000' → 50,000), 숫자가 아니면 NaN."""
    x = number(n) if truthy(n) else 0
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "NaN"
    if isinstance(x, float) and math.isinf(x):
        return "∞" if x > 0 else "-∞"
    r = js_round(x)
    if r == 0 and (x < 0 or math.copysign(1, x) < 0):    # Math.round(-0.4) · Math.round('-0') 는 -0 → toLocaleString '-0' (v6 과 같음)
        return "-0"
    return locale_num(r)


# ---- 거르기 ----
@dataclass
class DefectFilter:
    frm: str = ""
    to: str = ""
    sup: str = ""
    status: str = ""
    type: str = ""
    sev: str = ""
    q: str = ""


def _hay(db: Db, d: dict) -> str:
    iv = d.get("inv") if isinstance(d.get("inv"), dict) else {}
    parts = [d.get("partNo"), d.get("partName"), d.get("fgNo"), d.get("fgName"), d.get("model"), d.get("lot"), d.get("delivDate"),
             d.get("desc"), iv.get("farResult"), iv.get("rca"), *[l.get("text") for l in (d.get("logs") or [])],
             sup_name(db, d.get("supplierId")), d.get("owner"), d.get("source")]
    return " ".join("" if v is None else (str(v) if not isinstance(v, bool) else ("true" if v else "false")) for v in parts).lower()


def _status_ok(db: Db, d: dict, st: str) -> bool:
    if not st:
        return True
    if st == "open":
        return not R.is_done(db, d)
    if st == "done":
        return R.is_done(db, d)
    if st == "vwait":
        if not R.is_done(db, d):
            return False
        v = R.verify_info(db, R._ncr_of(db, d)) if truthy(d.get("ncrId")) else R.ica_verify(db, d)
        return bool(v) and v["k"] in ("wait", "late")
    if st == "inv":
        return R.inv_open(db, d)
    if st == "ica":
        ic = d.get("ica") if truthy(d.get("ica")) else {}
        return R.ica_need(db, d) and not truthy(ic.get("doneDate"))
    if st == "ncrRec":
        return (not truthy(d.get("ncrId")) and truthy(d.get("date")) and diff_days(d["date"], db.today) <= 90
                and len(R.ncr_reasons(db, d)) > 0)
    return R.def_stage(db, d)["label"] == st


def filter_defects(db: Db, f: DefectFilter) -> list[dict]:
    q = f.q.lower()
    out = []
    for d in db.defects:
        ds = d.get("date")
        if f.frm and not (isinstance(ds, str) and ds >= f.frm):
            continue
        if f.to and not (isinstance(ds, str) and ds <= f.to):
            continue
        if f.sup and d.get("supplierId") != f.sup:
            continue
        if not _status_ok(db, d, f.status):
            continue
        if f.type and d.get("type") != f.type:
            continue
        if f.sev and R.sev_of(db, d)["grade"] != f.sev:
            continue
        if q and q not in _hay(db, d):
            continue
        out.append(d)
    out.sort(key=lambda d: s(or_(d.get("createdAt"), "")), reverse=True)
    out.sort(key=lambda d: s(or_(d.get("date"), "")), reverse=True)
    return out


# ---- '진행 · 다음 할 일' 칸 ----
@dataclass
class ActLine:
    key: str        # 이슈 · FAR · NCR · 대책 · RCA
    text: str
    cls: str        # ok · inf · warn · bad · mut
    target: tuple   # 열 화면: ("issue", id) · ("far", 불량 id) · ("ncr", id) · ("ica", 불량 id) · ("rca", id)


@dataclass
class ActTodo:
    label: str
    title: str
    hot: bool
    action: tuple   # ("far", id) · ("ncr_new", 불량 id) · ("ica", id) · ("rca_new", id) · ("cost", id)


@dataclass
class ActCell:
    lines: list[ActLine] = field(default_factory=list)
    todos: list[ActTodo] = field(default_factory=list)   # 권장(hot) 먼저. 첫째가 버튼, 나머지는 '⋯' 안
    note: str = ""                                       # 할 일이 없을 때의 글


def ica_chip(db: Db, d: dict) -> tuple[str, str] | None:
    """사내 대책 표시 (글, 색). 시작 전이면 None."""
    c = d.get("ica") if truthy(d.get("ica")) else {}
    vi = R.ica_verify(db, d)
    if truthy(c.get("doneDate")):
        return (vi["label"] if vi else "완료", "bad" if vi and vi["k"] == "ng" else "ok")
    if R.ica_started(c):
        late = truthy(c.get("due")) and db.today > s(c["due"])
        return (f"{R.ica_level(db, d)} 작성 중{' · 기한 초과' if late else ''}", "bad" if late else "inf")
    return None


def act_cell(db: Db, d: dict) -> ActCell:
    A = ActCell()
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    r = or_(d.get("resp"), "협력사")
    done = R.is_done(db, d)
    c = R.def_case(db, d)
    n = R._ncr_of(db, d)
    did = d.get("id")
    iss = db.by_id("issues", d["issueId"]) if truthy(d.get("issueId")) else None
    if iss:
        A.lines.append(ActLine("이슈", s(iss.get("no")), "mut", ("issue", iss.get("id"))))
    if truthy(iv.get("farReq")):
        if truthy(iv.get("verdict")):
            A.lines.append(ActLine("FAR", f"판정 {iv['verdict']}", "ok", ("far", did)))
        else:
            ii = R.inv_info(db, d)
            A.lines.append(ActLine("FAR", ii["label"].replace("FAR ", "", 1), ii["cls"], ("far", did)))
    elif r == "미정" and not done:
        A.todos.append(ActTodo("FAR 요청", "귀책 조사 요청", True, ("far", did)))
    if n:
        A.lines.append(ActLine("NCR", f"{s(n.get('no'))} {R.ncr_label(n)}", "inf", ("ncr", n.get("id"))))
    elif r in ("협력사", "공동") and not done:
        rs = R.ncr_reasons(db, d)
        A.todos.append(ActTodo("NCR 발행", " / ".join(rs) or "협력사에 대책서 요청", len(rs) > 0, ("ncr_new", did)))
    if not c and r in ("사내", "공동"):
        ch = ica_chip(db, d)
        if ch:
            A.lines.append(ActLine("대책", ch[0], ch[1], ("ica", did)))
        elif not done:
            lv = R.ica_level(db, d)
            A.todos.append(ActTodo("사내 대책", "권장 수준: " + lv, lv != R.ICA_NONE, ("ica", did)))
    if c:
        A.lines.append(ActLine("RCA", f"{s(c.get('CaseNo'))} {s(or_(c.get('Stage'), ''))}", "inf", ("rca", c.get("id"))))
    else:
        ic = d.get("ica")
        started = truthy(ic) and (R.ica_started(ic) or truthy(ic.get("doneDate")))
        if not done and not started and (r in ("사내", "공동", "미정") or (
                r == "협력사" and R.stage_of(d.get("source")) >= 2 and d.get("escJudge") != "샘플링 한계")):
            A.todos.append(ActTodo("유출 RCA" if r == "협력사" else "RCA 요청",
                                   "수입검사에서 왜 못 걸렀는지 사내 유출 원인 분석" if r == "협력사" else "사내 원인분석 요청",
                                   False, ("rca_new", did)))
    if need_claim(d):
        A.todos.append(ActTodo("구상 청구", f"실패비용 {won(cost_total(d))}원 — 협력사에 청구", done, ("cost", did)))
    A.todos.sort(key=lambda t: 0 if t.hot else 1)
    if not A.todos:
        if r == "고객" and not A.lines:
            A.note = "고객 귀책"
        else:
            A.note = "할 일 없음" if done else ("진행 중" if A.lines else "할 일 없음")
    return A


# ---- 상태 칸 ----
def stage_badges(db: Db, d: dict) -> tuple[dict, dict | None, str]:
    """(단계, 완료 뒤 유효성 검증 표시 또는 None, 검증 기한)."""
    st = R.def_stage(db, d)
    n = R._ncr_of(db, d)
    v = (R.verify_info(db, n) if n else R.ica_verify(db, d)) if st.get("done") else None
    ic = d.get("ica") if truthy(d.get("ica")) else {}
    vd = n.get("verifyDue") if n else ic.get("verifyDue")
    return st, v, s(or_(vd, "-"))


# ---- 목록의 탭: 할 일 · 진행 중 · 끝난 건 (2026-12-31 사용성 점검 — 열면 지금 할 불량이 위에 모이게) ----
WORK = (("todo", "할 일"), ("wait", "진행 중"), ("done", "끝난 건"), ("", "전체"))


def work_of(db: Db, d: dict) -> str:
    """todo: 내가 지금 할 일이 있음 (▶) · done: 끝났고 할 일 없음 · wait: 그 밖 (협력사 회신 · 검증 등을 기다림)."""
    if act_cell(db, d).todos:
        return "todo"
    return "done" if R.def_stage(db, d).get("done") else "wait"


def urgency(db: Db, d: dict) -> int:
    """급한 순 (작을수록 먼저): 0 기한이 지남 (회신 · 검증 · 대책 지연), 1 상태가 빨간 표시, 2 먼저 할 일 (hot), 3 그 밖."""
    c = act_cell(db, d)
    st, v, _ = stage_badges(db, d)
    if (v or {}).get("cls") == "bad" or any(x.cls == "bad" for x in c.lines):
        return 0
    if st.get("cls") == "bad":
        return 1
    return 2 if any(t.hot for t in c.todos) else 3


def work_rows(db: Db, rows: list[dict], work: str) -> list[dict]:
    """탭에 맞는 줄. 할 일 · 진행 중은 급한 순 (같으면 발생일 최근 순 — rows 의 순서), 나머지는 rows 의 순서 그대로."""
    if not work:
        return rows
    out = [d for d in rows if work_of(db, d) == work]
    if work != "done":
        out.sort(key=lambda d: urgency(db, d))
    return out


def work_counts(db: Db, rows: list[dict]) -> dict[str, int]:
    n = {"todo": 0, "wait": 0, "done": 0, "": len(rows)}
    for d in rows:
        n[work_of(db, d)] += 1
    return n


def inv_late_n(db: Db) -> int:
    """귀책 조사 중 지연 (FAR 회신 지연 또는 통보 기한 지남)."""
    return sum(1 for d in db.defects if R.inv_open(db, d) and (R.inv_info(db, d).get("late")
                                                               or (truthy(d.get("date")) and db.today > R.ntf_due(db, d))))
