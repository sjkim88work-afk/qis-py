"""협력사 F/U (첫 화면, v6.1 에 없음 — 2026-12-30 사용자 요청) — 끝나지 않은 협력사 부적합마다
어디까지 진행되었나 · 일정 · 지금 할 일 · 빠진 것 · 누를 단추를 만든다.

탭 (2026-12-31 사용자 결정 — 진행 현황 메뉴를 없애고 여기로 합침): sup 협력사 · in 내부 · done 끝난 건.
협력사 탭의 한 줄 = 끝나지 않은 NCR, 또는 아직 NCR 이 없는 협력사 불량 (NCR 발행 필요 · 귀책 조사 중).
내부 탭의 한 줄 = 진행 현황에 있던 건 가운데 협력사 탭에 없는 것 (RCA · 정기검사 · 그 밖의 불량) — in_rows.
끝난 건 탭 = 진행 현황의 '끝난 건' (prog.prog_done_cases) — done_rows.
RCA 로 관리하는 NCR 도 협력사에 받을 것이 남아 있으므로 넣는다 (진행 현황 · 대시보드는 RCA 로만 보임).
who: sup = 협력사에 요청할 것 (기한이 지남) · me = 우리가 할 것 · wait = 기한 전이라 기다리는 것.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import contain as K
from . import ncr_actions as A
from . import ncr_list as N
from . import progress as P
from . import rules as R
from .far import re_count
from .ica import vlot_count
from .js import add_days, diff_days, js_trim, locale_num, num, or_, s, truthy
from .model import Db
from .ncr_form import latest_eval

STEPS = ["발행", "통보", "D3 봉쇄", "대책서", "승인", "검증", "종결"]
SOON = 7                         # '7일 안에 기한'
VIEWS = ("sup", "me", "soon", "miss")
OPEN = "열기"
TABS = [("sup", "협력사"), ("in", "내부"), ("done", "끝난 건")]
KIND_KO = {"rca": "RCA", "insp": "정기검사", "defect": "불량", "ncr": "NCR"}
DEF_STEPS = ["등록", "처리", "대책", "검증", "종결"]
INSP_STEPS = ["예정", "검사", "합격"]
DONE_MAX = 300                   # 끝난 건은 최근 것부터 이만큼


@dataclass
class Row:
    kind: str                    # ncr · defect
    id: str
    sup_id: str
    sup: str
    no: str
    part: str
    what: str                    # 유형 · 수량
    owner: str
    date: str                    # 발행일 (불량은 발생일)
    steps: list[dict]            # {l, t: 아랫줄 글, st: done · cur · late · todo · skip}
    who: str
    do: str                      # 지금 할 일
    detail: str = ""
    due: str = ""
    days: int | None = None      # 오늘 - 기한 (양수 = 지남)
    ask: bool = False            # 협력사에서 받을 것이 하나라도 기한을 넘김
    nudged: str = ""             # 독촉한 건 — '독촉 2회 · 12-31' (일정 칸에 따로 보임)
    nudged_today: bool = False   # 오늘 독촉함 — 단추를 옅게
    tag: str = ""                # 불량이 아닌 NCR — 감사 지적 · PPM 초과
    hot: bool = False            # 기한은 없지만 먼저 볼 것 (검증 무효)
    missing: list[str] = field(default_factory=list)
    btn: str = OPEN
    act: tuple = ()              # 단추 (acts.ActRunner)
    go: tuple = ()               # 줄을 눌렀을 때
    hist: tuple = ()             # (종류, id) — 전체 이력 창 (qis/ui/nav.py prog_open)
    done: bool = False           # 끝난 건
    end: str = ""                # 끝난 날

    @property
    def late(self) -> bool:
        return self.days is not None and self.days > 0

    @property
    def soon(self) -> bool:
        return self.days is not None and -SOON <= self.days <= 0


def _md(d) -> str:
    return s(d)[5:] if truthy(d) else "–"


def _dn(db: Db, due) -> str:
    k = diff_days(db.today, due)
    return f"D+{-k}" if k < 0 else "D-day" if k == 0 else f"D-{k}"


# ---- 단계 ----
def ncr_track(db: Db, n: dict) -> list[dict]:
    """NCR 의 일곱 단계. ncr_list.ncr_steps 와 같은 판정에, 보완요청이면 '대책서' 단계로 되돌려 보인다."""
    st = R.ncr_status(n)
    ko = {"협력사 통보": "통보", "대책서 회신": "대책서", "대책 승인": "승인", "유효성 검증": "검증"}
    src = {ko.get(x["l"], x["l"]): x for x in N.ncr_steps(db, n)["S"]}
    real = {"통보": n.get("notifyDate"), "D3 봉쇄": n.get("d3Date"), "대책서": R._last_resub(n) or n.get("replyDate"),
            "승인": n.get("approvedDate"), "검증": n.get("verifyDate")}
    out = []
    for lab in STEPS:
        x = src.get(lab)
        if x is None:                                 # 단순 통보 — 대책서 단계 없음
            out.append({"l": lab, "t": "–", "st": "skip"})
            continue
        due = x.get("due") or ""
        if lab == "승인" and st == "대책서 검토":
            due = R.review_due(db, n)
        if x["done"]:
            out.append({"l": lab, "t": _md(real.get(lab, x["d"])), "st": "done"})
        elif x.get("skip"):
            out.append({"l": lab, "t": "–", "st": "skip"})
        elif truthy(due) and db.today > s(due):
            out.append({"l": lab, "t": _dn(db, due), "st": "late"})
        elif x["state"] == "cur":
            out.append({"l": lab, "t": _dn(db, due) if truthy(due) else "–", "st": "cur"})
        else:
            out.append({"l": lab, "t": _md(due), "st": "todo"})
    if st == "보완요청":
        due = R.resub_due(db, n)
        out[3] = {"l": "대책서", "t": "재회신 " + _dn(db, due), "st": "late" if db.today > due else "cur"}
        out[4] = {"l": "승인", "t": "–", "st": "todo"}
    elif st == "검증 무효":
        out[5] = {"l": "검증", "t": "무효", "st": "late"}
    return out


# ---- NCR 한 건 ----
def _weak(db: Db, n: dict) -> list[str]:
    """마지막 평가에서 충족하지 못한 항목 (미흡 먼저)."""
    e = latest_eval(db, n)
    if not e:
        return []
    sc = R._sc(e)
    L = [(sc[it["k"]], i, it["t"]) for i, it in enumerate(R.ev_items(e)) if (sc.get(it["k"]) or 0) < 1]
    return [t for _, _, t in sorted(L)]


def _missing(db: Db, n: dict, st: str, kinds: set) -> list[str]:
    """지금 단계까지 있어야 하는데 없는 정보 · 자료."""
    m = []
    if "d3" in kinds:
        m.append("선별 결과")
    if "reply" in kinds:
        m.append("대책서")
    if st == "보완요청":
        m += _weak(db, n) or ["보완 대책서"]
    if "far" in kinds:
        m.append("FAR 분석 결과")
    if truthy(n.get("d3Date")) and not K.ct_clean(n.get("contain")):
        m.append("선별 수량")
    if truthy(n.get("replyDate")) and not n.get("replyDocs"):
        m.append("대책서 파일")
    if st == "승인(검증대기)":
        left = _lots_left(db, n)
        if left:
            m.append(f"검증 LOT {left}개")
        if not truthy(n.get("verifyDue")):
            m.append("검증 기한")
    if st == "대책요청" and not truthy(n.get("dueDate")):
        m.append("회신 기한")
    if not truthy(n.get("supplierId")):
        m.append("협력사")
    elif A.contact(db, n) is None:
        m.append("협력사 담당자")
    if not truthy(n.get("owner")):
        m.append("담당")
    return m


def _lots_left(db: Db, n: dict) -> int:
    return max(0, int(num(db.settings.get("verifyLots")) - vlot_count(n.get("vlots"))["ok"]))


def _late_kinds(db: Db, n: dict) -> set:
    f, rd = R.ncr_flags(db, n), R.resub_due(db, n)
    return {k for k, on in (("reply", f["replyLate"]), ("d3", f["d3Late"]), ("resub", bool(rd) and db.today > rd), ("far", f["farLate"])) if on}


ASK = {"reply": "대책서 회신을 요청하세요", "d3": "D3 봉쇄 결과를 요청하세요", "resub": "보완 대책서를 요청하세요", "far": "FAR 분석 결과를 요청하세요"}


def _nudged(n: dict, kind: str) -> str:
    L = A.nudges_of(n, kind)
    return f"독촉 {len(L)}회 ({_md(L[-1].get('date'))})" if L else "독촉 없음"


def ncr_row(db: Db, n: dict) -> Row:
    nid, st = n.get("id"), R.ncr_status(n)
    ds = [d for d in (db.by_id("defects", i) for i in (n.get("defectIds") or [])) if d]
    qty = sum(num(d.get("qty")) for d in ds)
    types = list(dict.fromkeys(s(d["type"]) for d in ds if truthy(d.get("type"))))
    kinds = _late_kinds(db, n)
    edit = lambda mode: ("editNcr", nid, None, mode)  # noqa: E731
    r = Row("ncr", nid, or_(n.get("supplierId"), ""), or_(P.sup_name(db, n.get("supplierId")), "협력사 미정"), s(or_(n.get("no"), "")),
            s(or_(n.get("partName"), n.get("partNo"), n.get("title"), "")),
            " · ".join(x for x in (types[0] if types else "", f"{locale_num(qty)}개" if qty else "") if x),
            s(or_(n.get("owner"), "")), s(or_(n.get("issueDate"), "")), ncr_track(db, n), "me", "", ask=bool(kinds),
            missing=_missing(db, n, st, kinds), go=edit(N.mode_default(n)), hist=("ncr", nid))
    r.tag = {"공정 감사": "감사 지적", "PPM 초과": "PPM 초과"}.get(n.get("basis"), "")
    r.act = r.go
    more: list[str] = []
    if st == "미통보":
        r.do, r.btn, r.act = "협력사에 통보하세요", "통보 완료", ("ncrQuickNotify", nid)
        r.due = add_days(n["issueDate"], R.NOTIFY_GRACE) if truthy(n.get("issueDate")) else ""
        more.append(f"통보 기한 {_md(r.due)}")
    elif st == "발행":
        r.do = "대책서를 요청하세요"
        more.append("통보했지만 대책 요청일이 없음")
    elif st == "대책요청":
        d3 = n.get("d3Due") if not truthy(n.get("d3Date")) else ""
        kind = A.nudge_kind(db, n)
        if kind in ("reply", "d3"):
            _ask(db, r, n, kind, more)
        elif truthy(d3) or truthy(n.get("dueDate")):
            first_d3 = truthy(d3) and (not truthy(n.get("dueDate")) or s(d3) <= s(n["dueDate"]))
            r.who, r.due = "wait", s(d3 if first_d3 else n["dueDate"])
            r.do = "D3 봉쇄 결과를 기다리는 중" if first_d3 else "대책서를 기다리는 중"
            more.append(f"회신 기한 {_md(r.due)}")
        else:
            r.do = "대책서 회신 기한을 정하세요"
    elif st == "보완요청":
        r.due = R.resub_due(db, n)
        if "resub" in kinds:
            _ask(db, r, n, "resub", more)
        else:
            r.who, r.do = "wait", "보완 대책서를 기다리는 중"
            more.append(f"재회신 기한 {_md(r.due)}")
        if truthy(n.get("evalVerdict")):
            more.append(f"평가 {locale_num(num(n.get('evalScore')))}점")
    elif st == "대책서 검토":
        r.do, r.btn, r.due = "받은 대책서를 평가하세요", "평가하기", R.review_due(db, n)
        more += [f"회신 {_md(R._last_resub(n) or n.get('replyDate'))}", f"검토 기한 {_md(r.due)}"]
    elif st == "승인(검증대기)":
        r.do, r.btn, r.due = "개선품의 유효성을 검증하세요", "검증 입력", s(or_(n.get("verifyDue"), ""))
        if r.due:
            more.append(f"검증 기한 {_md(r.due)}")
        need = int(num(db.settings.get("verifyLots")))
        if need:
            more.append(f"{need} LOT 중 {min(need, vlot_count(n.get('vlots'))['ok'])} 합격")
    elif st == "검증 무효":
        r.do, r.hot = "검증 무효 — 재대책을 요청하세요", True
    _days(db, r)
    if "far" in kinds:
        if r.late or r.hot:
            more.append(f"FAR 분석 회신도 {_dn(db, n['far']['due'])}")
        else:                                         # 다른 것은 급하지 않음 — FAR 부터 요청
            more = []
            _ask(db, r, n, "far", more)
            _days(db, r)
    if {"d3", "reply"} <= kinds:
        more.append("D3 봉쇄 결과도 없음")
    if P.cz_owns(db, n, "ncr"):
        more.append("RCA 진행 중")
    r.detail = " · ".join(more)
    return r


def _ask(db: Db, r: Row, n: dict, kind: str, more: list[str]) -> None:
    r.who, r.do, r.due = "sup", ASK[kind], s(A.nudge_due(db, n, kind))
    r.btn, r.act = "독촉", ("ncrNudge", r.id)
    more += [f"기한 {_md(r.due)}", _nudged(n, kind)]
    L = A.nudges_of(n, kind)
    if L:
        last = str(L[-1].get("date") or "")
        r.nudged, r.nudged_today = f"독촉 {len(L)}회 · {_md(last)}", last[:10] == db.today


def _days(db: Db, r: Row) -> None:
    r.days = diff_days(r.due, db.today) if r.due else None


# ---- 아직 NCR 이 없는 협력사 불량 ----
def defect_row(db: Db, d: dict) -> Row | None:
    if truthy(R._ncr_of(db, d)) or R.def_stage0(db, d).get("done"):
        return None
    inv = R.inv_open(db, d) and truthy(d.get("supplierId"))
    need = not inv and bool(R.ncr_reasons(db, d))
    if not (inv or need):
        return None
    did = d.get("id")
    r = Row("defect", did, or_(d.get("supplierId"), ""), or_(P.sup_name(db, d.get("supplierId")), "협력사 미정"), "NCR 없음",
            s(or_(d.get("partName"), d.get("partNo"), d.get("fgName"), d.get("fgNo"), "")),
            " · ".join(x for x in (s(or_(d.get("type"), "")), f"{locale_num(num(d.get('qty')))}개" if num(d.get("qty")) else "") if x),
            s(or_(d.get("owner"), "")), s(or_(d.get("date"), "")),
            [{"l": x, "t": "–", "st": "cur" if i == 0 else "todo"} for i, x in enumerate(STEPS)], "me", "",
            detail=f"발생 {_md(d.get('date'))}", hist=("defect", did))
    if need:
        r.do, r.btn, r.act = "NCR을 발행하세요", "NCR 발행", ("ncrFromDefect", did)
        r.go = ("editDefect", did)
        r.detail += f" · 심각도 {R.sev_of(db, d)['grade']}"
        r.missing = ["NCR"]
    else:
        iv = d.get("inv") if truthy(d.get("inv")) else {}
        r.act = r.go = ("editInv", did)
        k = R.inv_info(db, d)["k"]
        if k == "far":
            r.due = s(or_(iv.get("farDue"), ""))
            _days(db, r)
            r.who, r.ask = ("sup", True) if r.late else ("wait", False)
            r.do = ASK["far"] if r.late else "FAR 분석 결과를 기다리는 중"
            if r.late:
                r.missing = ["FAR 분석 결과"]
        else:
            r.do = "협력사에 FAR 분석을 요청하세요" if k == "pre" else "귀책을 판정하세요"
            r.missing = ["귀책 판정"]
        r.detail += " · 귀책 조사 중"
        if re_count(iv):
            r.detail += f" · FAR 재요청 {re_count(iv)}회"
    if not truthy(d.get("supplierId")):
        r.missing.append("협력사")
    return r


# ---- 목록 ----
def _rank(r: Row) -> tuple:
    """급한 순: 지난 것 (오래 지난 것부터) → 검증 무효 · 기한 없이 바로 할 우리 일 → 기한 가까운 것 → 기한 없이 기다리는 것."""
    if r.late:
        return (0, -r.days, r.date, r.no)
    if r.hot or (r.who == "me" and r.days is None):
        return (1, 0 if r.hot else 1, r.date, r.no)
    return (3, 0, r.date, r.no) if r.days is None else (2, -r.days, r.date, r.no)


def rows(db: Db) -> list[Row]:
    memo = db.memo("followup")
    if "rows" not in memo:
        L = [ncr_row(db, n) for n in db.ncrs if R.ncr_status(n) != "종결" and not P.ncr_hand_closed(db, n)]
        L += [x for x in (defect_row(db, d) for d in db.defects) if x]
        memo["rows"] = sorted(L, key=_rank)
    return memo["rows"]


# ---- 내부 탭 · 끝난 건 탭 (진행 현황에 있던 건) ----
def _steps(names: list[str], cur: int, late: bool, t: str) -> list[dict]:
    return [{"l": x, "t": "" if i < cur else t if i == cur else "–", "st": "done" if i < cur else ("late" if late else "cur") if i == cur else "todo"}
            for i, x in enumerate(names)]


def _open_of(kind: str, o: dict, rid) -> tuple:
    return {"rca": ("czOpenCase", rid), "ncr": ("editNcr", rid), "insp": ("inspHistory", s(or_(o.get("partNo"), "")))}.get(kind, ("openLog", rid))


def _sup_id(c: dict) -> str:
    o = c["obj"]
    return s(or_(o.get("SupplierId") if c["kind"] == "rca" else o.get("supplierId"), ""))


def case_row(db: Db, c: dict) -> Row:
    """진행 현황의 건 하나 (progress.prog_cases) 를 이 화면의 줄로 — 단계 · 일정 · 지금 할 일."""
    kind, o, rid = c["kind"], c["obj"], c["id"]
    late, nx = c.get("late") or [], c.get("next") or {}
    lab, due = (late[0]["l"], s(late[0]["d"])) if late else (s(or_(nx.get("next"), "")), s(or_(nx.get("nextDate"), "")))
    dn = _dn(db, due) if due else "–"
    more = [f"{lab} {_md(due)}" if due else lab] if lab else []
    if kind == "rca":
        from .rca_case import CZ_STAGES, path
        st = s(or_(o.get("Stage"), ""))
        names = [x for x in CZ_STAGES if x in path(o) or x == st]        # 지금 단계가 그 등급의 길에 없어도 (등급을 나중에 바꿈) 보이게
        steps = _steps(names, names.index(st) if st in names else 0, bool(late), dn)
        do = "보류 중 — 다시 시작할지 확인하세요" if o.get("Status") == "보류" else f"{st} 단계를 끝내세요"
        more.append(f"지금 처리할 쪽 {or_(o.get('Ball'), '-')}")
    elif kind == "insp":
        st = P.insp_state(db, o)
        ng = st == "ng"
        steps = _steps(INSP_STEPS, 2 if ng else 1, ng or st == "late", "재검사" if ng else dn)
        do = "불합격 — 재검사하세요" if ng else "첫 정기검사를 실시하세요" if st == "none" else "정기검사를 실시하세요"
    else:
        iv = R.ica_verify(db, o)
        cur = 1 if not truthy(o.get("disposition")) else 3 if R.is_done(db, o) and iv and iv.get("k") in ("wait", "late", "ng") else 2
        steps = _steps(DEF_STEPS, cur, bool(late), dn)
        do = s(c.get("status") or "")
    r = Row(kind, rid, _sup_id(c), s(or_(c.get("sup"), "")), s(or_(c.get("title"), "")),
            s(or_(c.get("sub"), "")), "", s(or_(c.get("owner"), "")), s(or_(c.get("last"), "")), steps, "me", do,
            detail=" · ".join(more), due=due, tag=KIND_KO[kind], go=_open_of(kind, o, rid), hist=(kind, rid))
    r.act = r.go
    if not late and due and due < db.today:      # 지난 재확인일 등 — 규칙의 지연 (late_info) 은 아님: 날짜는 글로만, 일정은 '바로 처리'
        r.due = ""
    _days(db, r)
    return r


def in_rows(db: Db) -> list[Row]:
    memo = db.memo("followup")
    if "in" not in memo:
        mine = {(r.kind, r.id) for r in rows(db)}
        memo["in"] = sorted((case_row(db, c) for c in P.prog_cases(db) if c["kind"] != "ncr" and (c["kind"], c["id"]) not in mine), key=_rank)
    return memo["in"]


def done_rows(db: Db) -> list[Row]:
    memo = db.memo("followup")
    if "done" not in memo:
        from .prog import prog_done_cases
        out = []
        for c in prog_done_cases(db)[:DONE_MAX]:
            kind, rid, end = c["kind"], c["id"], s(or_(c.get("end"), ""))
            r = Row(kind, rid, _sup_id(c), s(or_(c.get("sup"), "")), s(or_(c.get("title"), "")), s(or_(c.get("sub"), "")), "",
                    s(or_(c.get("owner"), "")), end, [{"l": "종결", "t": _md(end) if end else "–", "st": "done"}], "wait", s(or_(c.get("status"), "")),
                    tag=KIND_KO[kind], go=_open_of(kind, c["obj"], rid), hist=(kind, rid), done=True, end=end)
            r.act = r.go
            out.append(r)
        memo["done"] = out
    return memo["done"]


def tab_rows(db: Db, tab: str = "sup") -> list[Row]:
    return {"in": in_rows, "done": done_rows}.get(tab, rows)(db)


def tab_counts(db: Db) -> dict:
    """탭 옆 숫자. 끝난 건은 세지 않음 (눌렀을 때만 계산)."""
    return {"sup": len(rows(db)), "in": len(in_rows(db))}


def in_view(r: Row, view: str) -> bool:
    return {"sup": r.ask, "me": r.who == "me", "soon": r.soon, "miss": bool(r.missing), "late": r.late}.get(view, True)


def pick(db: Db, view: str = "", sup: str = "", owner: str = "", q: str = "", tab: str = "sup") -> list[Row]:
    q = js_trim(q).lower()
    return [r for r in tab_rows(db, tab) if in_view(r, view) and (not sup or r.sup_id == sup) and (not owner or r.owner == owner)
            and (not q or q in " ".join((r.sup, r.tag, r.no, r.part, r.what, r.owner, r.do, *r.missing)).lower())]


def kpis(rs: list[Row]) -> dict:
    """윗줄 네 칸 {보기: {l, v, s, cls}} (issues.Kpi 의 모양)."""
    sup, me = [r for r in rs if r.ask], [r for r in rs if r.who == "me"]
    soon, miss = sorted((r for r in rs if r.soon), key=lambda r: r.due), [r for r in rs if r.missing]
    over = sum(1 for r in me if r.late)
    return {"sup": {"l": "협력사에 요청할 것", "v": len(sup), "s": "기한이 지난 회신", "cls": "bad" if sup else ""},
            "me": {"l": "내가 처리할 것", "v": len(me), "s": f"기한 지남 {over}건" if over else "기한이 지난 것 없음", "cls": "bad" if over else "warn" if me else ""},
            "soon": {"l": f"{SOON}일 안에 기한", "v": len(soon), "s": f"가장 빠른 것 {_md(soon[0].due)}" if soon else "없음", "cls": ""},
            "miss": {"l": "빠진 정보 · 자료", "v": len(miss), "s": "누르면 해당 건만 보기", "cls": "warn" if miss else ""}}


def due_badge(r: Row) -> tuple[str, str]:
    """일정 칸 (글, 색)."""
    if r.done:
        return r.end or "-", "mut"
    if r.late:
        return (f"우리 지연 {r.days}일" if r.who == "me" else f"지연 {r.days}일"), "bad"
    if r.days is None:
        return ("바로 처리", "warn") if r.who == "me" else ("기한 없음", "mut")
    return "오늘까지" if r.days == 0 else f"D-{-r.days}", "warn" if r.days >= -2 else "mut"


def badge_n(db: Db) -> int:
    """메뉴 옆 숫자 — 기한이 지난 건 (협력사 + 내부)."""
    return sum(1 for r in rows(db) if r.late or r.ask) + sum(1 for r in in_rows(db) if r.late)
