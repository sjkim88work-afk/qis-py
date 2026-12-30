"""협력사 점검 대상 선정 (v6.1 에 없음 — 2026-12-30 사용자 요청) — 해마다 협력사를 점수와 조건으로 판정해, 방문할 곳 · 자체점검할 곳을 정한다.

기준은 사용자의 '2027 협력사 점검계획' 엑셀과 같다 (tests/test_supcheck.py 가 같은 판정이 나오는지 봄):
  점수 = Σ(항목 0~3점 × 배점) ÷ 3 + 제품안전 가산점.  보류 사유가 있으면 보류 → 필수 조건이 하나라도 있으면 필수 방문
  → 점수가 권장 기준보다 낮거나 현장 확인 필요가 기준 개수보다 적으면 자체점검 → 점수가 필수 기준 이상이면 필수 방문 → 방문 권장.
엑셀과 다른 점: 빈칸을 0점 (가장 좋음) 으로 셈하는 것은 같지만, 빈칸이 있고 채우면 판정이 바뀔 수 있으면 그렇다고 알린다 (Judge.worst).
자체점검에서 '방문 필요' 로 판단하면 필수 방문이 된다.

기록 한 건 (sapicks) = 협력사 한 곳의 한 해:
{id, year, supplierId, supplierName, pts: {항목: 0~3, 빈칸은 없음}, safe: 'Y'·'N'·'', must: [열쇠], site: [열쇠], hold: 보류 사유,
 month: 1~12 (없으면 0), trip: 출장 묶음, 글 (TEXTS), basis: [{date, text}] (저장할 때 QIS 에서 찾은 근거), basisDate,
 selfs: [자체점검 {month, reqDate, dueDate, recvDate, result, note, docs}]}
방문은 협력사 심사 (saudits) 의 계획으로 이어지고, 자체점검은 2자 심사가 아니므로 여기에만 두고 심사 건수 · 실시율에 넣지 않는다.
기준값은 해마다 설정 문서의 saPickCfg {연도: {…}} — 없는 해는 그 앞의 가까운 해를 따른다 (지난 해의 판정이 바뀌지 않게).
"""
from __future__ import annotations

import calendar
import copy
from dataclasses import dataclass, field
from datetime import date

from ..write import docno
from . import rules as R
from . import supaudit as SA
from .defect_form import Built, now_iso, uid
from .js import add_days, diff_days, js_trim, or_, s, truthy
from .model import Db
from .progress import def_label
from .progress import sup_name as _sup_name

COLL = "sapicks"
CFG_KEY = "saPickCfg"
# 열쇠 · 이름 · 처음 배점 · 0~3점의 뜻
ITEMS = [
    ("rep", "반복 품질 문제 (최근 6개월)", 25, ("없음", "1건", "2건", "3건 이상")),
    ("cust", "고객 요구 · 클레임", 20, ("없음", "고객에게 나갈 우려가 있음", "고객 클레임 접수", "고객이 개선이나 현장 확인을 요구")),
    ("proc", "사내 공정 영향", 20, ("없음", "수입검사에서 막음", "공정이나 사내 시험에서 발견", "기능 상실, 라인 정지, 완제품 폐기")),
    ("chg", "신규 · 변경", 10, ("없음", "일반 4M 변경", "신규 품번, 금형 수리, 공급처 변경", "신규 양산업체")),
    ("act", "대책 상태", 15, ("유효성 확인 완료", "대책서 접수, 검토 중", "대책서 없음, 지연, 접수 미확인", "대책이나 통보 뒤 재발, 원인 불명")),
    ("cert", "인증 · 점검 이력", 10, ("IATF 16949 인증, 1년 안에 점검", "IATF 16949 인증, 점검 1년 초과", "ISO 9001 인증만 있음", "인증 없음 또는 점검 이력 없음")),
]
MUST = [("cust", "고객 요구", "고객이 협력사의 공정 개선이나 현장 확인을 요구함 (메일 · 회의록 있음)"),
        ("sev", "중대 불량", "양산 공정이나 고객에서 안전 · 법규 · 기능 상실 불량이 나옴 (심각도 A등급)"),
        ("re", "재발", "대책서나 불량 통보 뒤에 같은 불량이 다시 나옴"),
        ("new", "신규 양산", "처음 양산하는 업체이고 점검 이력이 없음")]
SITE = [("real", "실물", "금형 · 설비 · 작업을 직접 봐야 원인을 알 수 있음"),
        ("doc", "자료 한계", "받은 자료로 원인이 밝혀지지 않거나 자료가 오지 않음"),
        ("rep", "반복", "같은 업체에서 품질 문제가 두 번 이상 나옴"),
        ("care", "관리 상태", "보관 · 포장 · 운반 · 라벨 같은 현장 관리가 원인 후보")]
SAFE = [("", "빈칸"), ("Y", "해당"), ("N", "해당 없음")]
TEXTS = [("reason", "한 줄 사유"), ("why", "방문하는 이유 / 자료로 되는 이유"), ("risk", "가지 않거나 미루면 생기는 일"),
         ("check", "확인할 것 / 받을 자료"), ("effect", "기대 효과"), ("change", "판정이 바뀌는 조건"), ("todo", "확인 필요")]
SELF_RES = ["", "적합", "방문 필요"]
SELF_DUE = 14                    # 자료 요청 뒤 제출 기한 (일)
CFG_NUM = [("must", "필수 방문 점수", 60), ("rec", "방문 권장 점수", 40), ("site", "현장 확인 필요 개수", 2), ("safe", "제품안전 · 법규 가산점", 10),
           ("self", "자체점검 반복 간격 (개월)", 6)]
VERDICT = {"must": ("필수 방문", "bad"), "rec": ("방문 권장", "warn"), "self": ("자체점검", "inf"), "hold": ("보류", "mut"), "none": ("입력 전", "mut")}
ORDER = ["must", "rec", "self", "none", "hold"]
VISIT = ("must", "rec")
WINDOW = 183                     # 최근 6개월
NCR_WINDOW = 365


def picks(db: Db, y: str) -> list[dict]:
    return [p for p in db.c.get(COLL, []) if p.get("year") == y]


def sup_name(db: Db, p: dict) -> str:
    return s(_sup_name(db, p.get("supplierId")) or p.get("supplierName") or "")


def years(db: Db) -> list[str]:
    now = int(db.today[:4])
    return sorted({str(now), str(now + 1)} | {s(p.get("year")) for p in db.c.get(COLL, []) if p.get("year")}, reverse=True)


def first_year(db: Db) -> str:
    """처음 보일 해 — 12월에는 다음 해 계획을 세움."""
    return str(int(db.today[:4]) + (db.today[5:7] == "12"))


# ---- 기준값 ----
def cfg(db: Db, y: str) -> dict:
    """{w: {항목: 배점}, must, rec, site, safe, self}"""
    box = db.settings.get(CFG_KEY)
    box = box if isinstance(box, dict) else {}
    near = max((k for k, v in box.items() if k <= y and isinstance(v, dict)), default="")
    x = box.get(near) or {}
    w = x.get("w") if isinstance(x.get("w"), dict) else {}
    return {"w": {k: w.get(k, n) for k, _t, n, _l in ITEMS}, **{k: x.get(k, n) for k, _t, n in CFG_NUM}}


def save_cfg(db: Db, y: str, v: dict) -> tuple[list, str]:
    """돌려줌: (저장할 것, 오류 글). 다른 해와 다른 설정은 그대로."""
    nums = [*v["w"].values(), *(v[k] for k, _t, _n in CFG_NUM)]
    if any(not isinstance(n, int) or n < 0 for n in nums):
        return [], "숫자를 모두 넣으세요"
    if sum(v["w"].values()) != 100:
        return [], f"배점 합계가 100이어야 합니다 (지금 {sum(v['w'].values())})"
    if v["rec"] > v["must"]:
        return [], "방문 권장 점수는 필수 방문 점수보다 클 수 없습니다"
    if v["self"] < 1:
        return [], "자체점검 반복 간격은 1개월 이상이어야 합니다"
    st = copy.deepcopy(db.settings)
    box = st.get(CFG_KEY)
    st[CFG_KEY] = {**(box if isinstance(box, dict) else {}), y: copy.deepcopy(v)}
    return [("doc", "settings", st)], ""


# ---- 판정 ----
@dataclass
class Judge:
    key: str                     # must · rec · self · hold · none
    score: float | None
    blanks: int = 0              # 비어 있는 점수 · 제품안전 칸
    worst: str = ""              # 빈칸이 가장 나쁜 값이면 바뀌는 판정 (안 바뀌면 '')
    why: str = ""

    @property
    def t(self) -> str:
        return VERDICT[self.key][0]

    @property
    def cls(self) -> str:
        return VERDICT[self.key][1]

    @property
    def score_t(self) -> str:
        return "" if self.score is None else f"{self.score:.1f}점"


def _pts(p: dict) -> dict:
    v = p.get("pts") if isinstance(p.get("pts"), dict) else {}
    return {k: v[k] for k, *_ in ITEMS if isinstance(v.get(k), int) and 0 <= v[k] <= 3}


def _score(c: dict, pts: dict, safe: bool) -> float:
    n = sum(pts.get(k, 0) * w for k, w in c["w"].items()) * 10 / 3 + (c["safe"] * 10 if safe else 0)
    return int(n + 0.5 + 1e-9) / 10                  # 엑셀 ROUND(…, 1)


def selfs(p: dict) -> list[dict]:
    return [x for x in p.get("selfs") or [] if isinstance(x, dict)]


def _verdict(c: dict, score: float, must: list, site: int) -> str:
    if must:
        return "must"
    if score < c["rec"] or site < c["site"]:
        return "self"
    return "must" if score >= c["must"] else "rec"


def judge(c: dict, p: dict) -> Judge:
    if js_trim(p.get("hold") or ""):
        return Judge("hold", None, why=js_trim(p["hold"]))
    pts, safe = _pts(p), p.get("safe") or ""
    must = [t for k, t, _d in MUST if k in (p.get("must") or [])]
    if any(x.get("result") == "방문 필요" for x in selfs(p)):
        must.append("자체점검에서 방문 필요")
    site = [t for k, t, _d in SITE if k in (p.get("site") or [])]
    blanks = len(ITEMS) - len(pts) + (not safe)
    if not pts and not must:
        return Judge("none", None, blanks, why="점수를 넣으세요")
    score = _score(c, pts, safe == "Y")
    key = _verdict(c, score, must, len(site))
    worst = _verdict(c, _score(c, {k: pts.get(k, 3) for k, *_ in ITEMS}, safe != "N"), must, len(site))
    if must:
        why = "필수 조건: " + " · ".join(must)
    elif key == "self":
        why = " · ".join(x for x in (f"점수가 {c['rec']}점보다 낮음" if score < c["rec"] else "",
                                     f"현장 확인 필요가 {len(site)}개 (기준 {c['site']}개)" if len(site) < c["site"] else "") if x)
    else:
        why = f"점수 {c['must'] if key == 'must' else c['rec']}점 이상 · 현장 확인 필요 {len(site)}개"
    return Judge(key, score, blanks, worst if worst != key else "", why)


def ranked(db: Db, y: str) -> list[tuple[dict, Judge]]:
    """판정 순서 → 점수 높은 순 → 이름."""
    c = cfg(db, y)
    return sorted(((p, judge(c, p)) for p in picks(db, y)), key=lambda x: (ORDER.index(x[1].key), -(x[1].score or 0), sup_name(db, x[0])))


# ---- QIS 에서 찾은 근거 ----
@dataclass
class Evidence:
    facts: list[dict] = field(default_factory=list)      # [{date, text}] 날짜 순
    pts: dict = field(default_factory=dict)              # 항목 → 제안 점수 (QIS 로 알 수 있는 것만)
    note: dict = field(default_factory=dict)             # 항목 → 제안한 까닭
    must: dict = field(default_factory=dict)             # 필수 조건 → 까닭
    site: dict = field(default_factory=dict)
    safe: str = ""                                       # 안전특성 부품이 있으면 그 글


def _again(db: Db, n: dict, ds: list[dict]) -> dict | None:
    """NCR 통보 뒤에 다시 나온 같은 불량 (같은 유형 · 같은 품번)."""
    day, ids = s(n.get("notifyDate") or ""), n.get("defectIds") or []
    if not day:
        return None
    olds = [x for x in (db.by_id("defects", i) for i in ids) if x and truthy(x.get("type"))]
    return next((d for d in ds if s(d["date"]) > day and d.get("id") not in ids and any(
        x["type"] == d.get("type") and (not truthy(d.get("partNo")) or x.get("partNo") == d.get("partNo")) for x in olds)), None)


def evidence(db: Db, sid: str) -> Evidence:
    """최근 6개월의 불량과 1년 안 (또는 끝나지 않은) NCR 에서. 제안일 뿐이고 점수는 사용자가 정함."""
    e = Evidence()
    if not sid:
        return e
    lo, lo_n = add_days(db.today, -WINDOW), add_days(db.today, -NCR_WINDOW)
    ds = sorted((d for d in db.defects if d.get("supplierId") == sid and or_(d.get("resp"), "협력사") in ("협력사", "공동")
                 and lo <= s(d.get("date") or "") <= db.today), key=lambda d: s(d["date"]))
    ns = sorted((n for n in db.ncrs if n.get("supplierId") == sid and (s(n.get("issueDate") or "") >= lo_n or R.ncr_status(n) != "종결")),
                key=lambda n: s(n.get("issueDate") or ""))
    e.pts["rep"], e.note["rep"] = min(3, len(ds)), f"6개월 안 불량 {len(ds)}건"
    if len(ds) >= 2:
        e.site["rep"] = f"6개월 안 불량 {len(ds)}건"
    sev, re_, cust, proc = [], [], 0, 0
    for d in ds:
        v, st = R.sev_of(db, d), R.stage_of(d.get("source"))
        imp = (v.get("f") or {}).get("impact") == 4
        sev += [d] if v["grade"] == "A" and st >= 2 else []
        re_ += [d] if (v.get("rp") or {}).get("re") else []
        cust += st == 4
        proc = max(proc, 3 if imp else 1 if st == 1 else 2 if st in (2, 3) else 0)
        e.facts.append({"date": s(d["date"]), "text": " · ".join(x for x in (
            f"불량 {def_label(d)[11:]}", s(d.get("type") or ""), s(d.get("source") or ""), f"심각도 {v['grade']}") if x)})
    e.pts["proc"], e.note["proc"] = proc, "불량이 발견된 단계와 영향도" if ds else "6개월 안 불량 없음"
    if cust:
        e.pts["cust"], e.note["cust"] = 2, f"고객에서 나온 불량 {cust}건"
    if sev:
        e.must["sev"] = f"{s(sev[-1]['date'])} 심각도 A등급 불량"
    need = [n for n in ns if n.get("reqType") != "단순 통보"]
    for n in ns:
        a = _again(db, n, ds)
        re_ += [a] if a else []
        e.facts.append({"date": s(n.get("issueDate") or ""), "text": " · ".join(x for x in (
            f"NCR {s(n.get('no') or '')}", s(n.get("title") or ""), R.ncr_label(n), "대책서 회신 지연" if R.ncr_no_reply(db, n) else "") if x)})
    late = [n for n in need if not truthy(n.get("replyDate"))]
    wait = [n for n in need if truthy(n.get("replyDate")) and R.ncr_status(n) != "종결"]
    if re_:
        d = max(re_, key=lambda x: s(x["date"]))
        e.must["re"] = f"{s(d['date'])} 통보나 대책 뒤에 같은 불량"
        e.pts["act"], e.note["act"] = 3, e.must["re"]
    elif late:
        e.pts["act"], e.note["act"] = 2, f"대책서를 받지 못한 NCR {len(late)}건"
    elif wait:
        e.pts["act"], e.note["act"] = 1, f"대책서를 받고 끝나지 않은 NCR {len(wait)}건"
    elif need:
        e.pts["act"], e.note["act"] = 0, f"NCR {len(need)}건 모두 종결"
    au = sorted((a for a in SA.audits(db) if a.get("supplierId") == sid and a.get("doneDate")), key=lambda a: s(a["doneDate"]))
    if au:
        e.note["cert"] = f"마지막 심사 {au[-1]['doneDate']}"
        e.facts.append({"date": s(au[-1]["doneDate"]), "text": f"협력사 심사 {s(au[-1].get('no') or '')} {s(au[-1].get('result') or '')}".strip()})
    sf = [p for p in db.c["parts"] if p.get("supplierId") == sid and truthy(p.get("safety")) and p.get("safety") != "해당없음"]
    if sf:
        e.safe = f"안전특성 부품 {len(sf)}개"
    e.facts.sort(key=lambda x: x["date"])
    return e


# ---- 방문 → 심사 계획 ----
def linked(db: Db, p: dict) -> list[dict]:
    """그 해 이 협력사의 심사 (앞 심사를 확인하러 가는 것은 뺌)."""
    if not p.get("supplierId"):
        return []
    return [a for a in SA.year_audits(db, s(p.get("year"))) if a.get("supplierId") == p["supplierId"] and a.get("kind") != "사후 확인 심사"]


def plan_day(y: str, m: int) -> str:
    """그 달의 마지막 평일 — 날짜를 정하기 전의 계획일 (달이 끝나기 전에 지연으로 보이지 않게)."""
    d = date(int(y), m, calendar.monthrange(int(y), m)[1])
    return add_days(d.isoformat(), -max(0, d.weekday() - 4))


def _month(p: dict) -> int:
    m = p.get("month")
    return m if isinstance(m, int) and 1 <= m <= 12 else 0


def to_plan(db: Db, y: str) -> tuple[list[tuple[dict, str]], list[tuple[dict, str]]]:
    """(계획을 만들 것 [(선정, 계획일)], 만들 수 없는 것 [(선정, 까닭)]). 이미 계획이 있는 방문은 넣지 않음."""
    ok, no = [], []
    for p, j in ranked(db, y):
        if j.key not in VISIT or linked(db, p):
            continue
        m = _month(p)
        day = plan_day(y, m) if m else ""
        if not db.by_id("suppliers", p.get("supplierId")):
            no.append((p, "기준정보에 없는 협력사"))
        elif not m:
            no.append((p, "점검할 달이 없음"))
        elif day < db.today:
            no.append((p, f"{m}월이 지남 — 달을 바꾸세요"))
        else:
            ok.append((p, day))
    return ok, no


def make_plans(db: Db, y: str, now: str | None = None) -> Built:
    made: list[dict] = []
    for p, day in to_plan(db, y)[0]:
        b = SA.save(db, None, {**SA.blank(db, p["supplierId"], day), "note": js_trim(p.get("reason") or "")}, now)
        if b.error:
            return Built(error=f"{sup_name(db, p)}: {b.error}")
        b.record["no"] = docno.next_no(SA.COLL, db.settings, SA.audits(db) + made, day)
        made.append(b.record)
    if not made:
        return Built(error="새로 만들 심사 계획이 없습니다")
    return Built(changes=[(SA.COLL, a["id"], a) for a in made], message=f"{y}년 심사 계획 {len(made)}건을 등록했습니다")


# ---- 자체점검 ----
def slots(c: dict, p: dict, key: str) -> list[int]:
    """자체점검할 달 — 정한 달부터 간격마다 (그 해 안). 이미 적은 달은 판정이 바뀌어도 남음."""
    ms = {x["month"] for x in selfs(p) if isinstance(x.get("month"), int)}
    if key == "self" and _month(p):
        ms |= set(range(_month(p), 13, c["self"]))
    return sorted(ms)


def self_rec(p: dict, m: int) -> dict:
    return next((x for x in selfs(p) if x.get("month") == m), {})


def self_state(db: Db, p: dict, m: int) -> SA.St:
    x, y = self_rec(p, m), s(p.get("year"))
    if x.get("result"):
        return SA.St(f"{m}월 {x['result']}", "ok" if x["result"] == "적합" else "bad", "", "done")
    if x.get("recvDate"):
        return SA.St(f"{m}월 자료 검토", "warn", "받은 자료를 확인하고 결과를 고르세요", "check")
    if x.get("reqDate"):
        n = max(0, diff_days(x["dueDate"], db.today)) if x.get("dueDate") else 0
        return SA.St(f"{m}월 자료 지연 {n}일" if n else f"{m}월 자료 대기", "bad" if n else "mut",
                     "협력사에 자료 제출을 다시 요청하세요. 계속 오지 않으면 방문으로 바꾸세요" if n else "협력사 자료를 기다립니다", "wait", n)
    end = f"{y}-{m:02d}-{calendar.monthrange(int(y), m)[1]:02d}"
    n = max(0, diff_days(end, db.today))
    if n:
        return SA.St(f"{m}월 요청 지연 {n}일", "bad", "자체점검 자료를 협력사에 요청하세요", "ask", n)
    if db.today[:7] == end[:7]:
        return SA.St(f"{m}월 요청 전", "warn", "자체점검 자료를 협력사에 요청하세요", "ask")
    return SA.St(f"{m}월 예정", "mut", "", "plan")


def state(db: Db, p: dict, j: Judge) -> SA.St:
    """선정 뒤 어디까지 왔는지."""
    au = linked(db, p)
    if j.key in VISIT:
        if au:
            a = next((x for x in au if not x.get("doneDate")), au[-1])
            st = SA.state(db, a)
            return SA.St(f"{s(a.get('no') or '')} {st.t}", st.cls, st.do, "plan", st.late)
        m = _month(p)
        if not m:
            return SA.St("달을 정하기 전", "warn", "점검할 달을 고르세요", "month")
        n = max(0, diff_days(plan_day(s(p["year"]), m), db.today))
        return SA.St(f"{m}월이 지남" if n else "심사 계획 없음", "bad" if n else "warn", "달을 바꾸고 심사 계획을 만드세요" if n else "심사 계획을 만드세요", "plan0", n)
    if any(not a.get("doneDate") for a in au):
        return SA.St("심사 계획이 남아 있음", "warn", "방문하지 않으면 심사 계획을 지우세요", "extra")
    if j.key == "self":
        ms = slots(cfg(db, s(p.get("year"))), p, j.key)
        if not ms:
            return SA.St("달을 정하기 전", "warn", "점검할 달을 고르세요", "month")
        return next((x for x in (self_state(db, p, m) for m in ms) if x.key != "done"), SA.St("자체점검 완료", "ok", "", "done"))
    return SA.St("", "mut", "" if j.key == "hold" else "점수를 넣으세요", j.key)


def late_n(db: Db) -> int:
    """늦은 것 — 자체점검 자료 · 달이 지난 방문 (등록된 심사의 지연은 supaudit.badge_n 이 셈)."""
    now, n = db.today[:4], 0
    for y in (str(int(now) - 1), now):               # 지난해는 끝나지 않은 자체점검만
        for p, j in ranked(db, y):
            st = state(db, p, j)
            n += bool(st.late) and st.key != "plan" and (y == now or st.key != "plan0")
    return n


def summary(db: Db, y: str) -> dict:
    rs = ranked(db, y)
    c = cfg(db, y)
    visit = [p for p, j in rs if j.key in VISIT]
    sl = [self_state(db, p, m) for p, j in rs for m in slots(c, p, j.key)]
    return {**{k: sum(1 for _p, j in rs if j.key == k) for k in ORDER}, "visit": len(visit), "planned": sum(1 for p in visit if linked(db, p)),
            "self_n": len(sl), "self_done": sum(1 for x in sl if x.key == "done"),
            "blank": sum(1 for _p, j in rs if j.blanks and j.key != "hold"), "worst": sum(1 for _p, j in rs if j.worst)}


def trip_warn(db: Db, y: str) -> list[str]:
    """같은 출장 묶음인데 달이 다른 것."""
    by: dict[str, set] = {}
    for p, j in ranked(db, y):
        if j.key in VISIT and p.get("trip") and _month(p):
            by.setdefault(p["trip"], set()).add(_month(p))
    return [f"출장 묶음 '{t}' 의 달이 서로 다릅니다 ({', '.join(f'{m}월' for m in sorted(ms))})" for t, ms in sorted(by.items()) if len(ms) > 1]


def trips(db: Db, y: str) -> dict[str, int]:
    """그 해에 쓴 출장 묶음 → 달."""
    return {p["trip"]: _month(p) for p in picks(db, y) if p.get("trip")}


# ---- 저장 ----
def blank(y: str, sid: str = "") -> dict:
    return {"year": y, "supplierId": sid, "pts": {}, "safe": "", "must": [], "site": [], "hold": "", "month": 0, "trip": "",
            **{k: "" for k, _t in TEXTS}, "selfs": []}


def free_sups(db: Db, y: str) -> list[dict]:
    """그 해에 아직 없는 협력사."""
    have = {p.get("supplierId") for p in picks(db, y)}
    return sorted((x for x in db.c["suppliers"] if x.get("id") not in have), key=lambda x: s(x.get("name") or ""))


def save(db: Db, rid: str | None, o: dict, now: str | None = None, new_id: str | None = None) -> Built:
    now = now or now_iso()
    old = db.by_id(COLL, rid) if rid else None
    if rid and old is None:
        return Built(error="이 기록을 찾을 수 없습니다")
    y, sid = s((old or o).get("year") or ""), s((old or o).get("supplierId") or "")       # 해와 협력사는 처음 저장할 때 정함
    if not old and not db.by_id("suppliers", sid):
        return Built(error="협력사를 고르세요")
    if not old and any(p.get("supplierId") == sid for p in picks(db, y)):
        return Built(error=f"이 협력사는 {y}년 점검 대상에 이미 있습니다")
    name = _sup_name(db, sid) or (old or {}).get("supplierName") or ""
    ev = evidence(db, sid) if db.by_id("suppliers", sid) else None
    r = {**copy.deepcopy(old or {"id": new_id or uid(), "year": y, "supplierId": sid, "selfs": [], "createdAt": now}),
         "supplierName": name, "pts": _pts(o), "safe": o.get("safe") if o.get("safe") in ("Y", "N") else "",
         "must": [k for k, *_ in MUST if k in (o.get("must") or [])], "site": [k for k, *_ in SITE if k in (o.get("site") or [])],
         "month": _month(o), **{k: js_trim(o.get(k) or "") for k in ("hold", "trip", *(k for k, _t in TEXTS))},
         **({"basis": ev.facts, "basisDate": db.today} if ev else {}), "updatedAt": now}
    j = judge(cfg(db, y), r)
    return Built(changes=[(COLL, r["id"], r)], record=r, message=f"{name} {y}년 점검 대상 저장됨 — {j.t}")


def save_self(db: Db, rid: str, m: int, v: dict, now: str | None = None) -> Built:
    """자체점검 한 번의 기록만 저장. 모두 비우면 그 달의 기록을 뺌."""
    old = db.by_id(COLL, rid)
    if old is None:
        return Built(error="이 기록을 찾을 수 없습니다")
    x = {"month": m, **{k: js_trim(v.get(k) or "") for k in ("reqDate", "dueDate", "recvDate", "result", "note")}, "docs": list(v.get("docs") or [])}
    if x["dueDate"] and not x["reqDate"]:
        return Built(error="자료 요청일을 입력하세요")
    if x["dueDate"] and x["dueDate"] < x["reqDate"]:
        return Built(error="제출 기한이 요청일보다 빠릅니다")
    if x["recvDate"] and x["reqDate"] and x["recvDate"] < x["reqDate"]:
        return Built(error="받은 날이 요청일보다 빠릅니다")
    if any(x[k] > db.today for k in ("reqDate", "recvDate")):
        return Built(error="요청일과 받은 날은 오늘 이후일 수 없습니다")
    if x["result"] == "적합" and not x["recvDate"]:
        return Built(error="적합으로 하려면 자료를 받은 날을 입력하세요")
    keep = [z for z in selfs(old) if z.get("month") != m]
    if any(val for k, val in x.items() if k != "month"):
        keep.append(x)
    r = {**copy.deepcopy(old), "selfs": sorted(keep, key=lambda z: z["month"]), "updatedAt": now or now_iso()}
    name = sup_name(db, r)
    j = judge(cfg(db, s(r.get("year"))), r)
    return Built(changes=[(COLL, rid, r)], record=r, message=f"{name} {m}월 자체점검 저장됨" + (" — 필수 방문으로 바뀝니다" if x["result"] == "방문 필요" and j.key == "must" else ""))


def delete_ask(db: Db, rid: str) -> tuple[str, str]:
    p = db.by_id(COLL, rid) or {}
    n = len(selfs(p))
    return "이 협력사를 점검 대상에서 뺄까요?", "\n".join(x for x in (
        f"{s(p.get('year'))}년 · {sup_name(db, p)}", f"자체점검 기록 {n}건도 함께 삭제" if n else "", "등록한 심사 계획은 그대로 둡니다" if linked(db, p) else "") if x)


def delete(db: Db, rid: str) -> Built:
    p = db.by_id(COLL, rid)
    if p is None:
        return Built(error="이 기록을 찾을 수 없습니다")
    return Built(changes=[(COLL, rid, None)], message=f"{sup_name(db, p)} 협력사를 {s(p.get('year'))}년 점검 대상에서 뺐습니다")
