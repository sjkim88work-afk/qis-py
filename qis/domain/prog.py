"""진행 현황 화면 · 건별 전체 이력 — v6.1 (qis-desktop 6fe15b7) 13-progress.js 의 renderProg · progHistHTML · progBundle · progEvents ·
progDoneCases · progClosed · progOpen, 27c-rca-views.js czHistRows.

끝나지 않은 건 목록 (progCases) 과 지연 · 다음 기한 · 정체는 qis/domain/progress.py (1단계). 여기서는 화면에 보이는 것:
왼쪽 건 목록 (거르기 · 정렬 · 300건) 과 오른쪽 고른 건의 전체 이력 (이슈 · 불량 · FAR · NCR · RCA · 정기검사 기록을 날짜 순으로).
누르면 하는 일은 v6 onclick 을 (함수, 인자…) 로 들고 있다 (대시보드와 같음). 결과가 v6.1 과 같은지는 tests/test_prog_golden.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from . import progress as P
from . import rules as R
from .dash import insp_part_label, nx_badge
from .dash_report import loc, prog_kind
from .js import has, js_str, js_trim, locale_num, num, or_, s, truthy
from .logs import auto_events, came_from
from .model import Db
from .qrqc import qq_done

LIST_MAX = 300
HELP = "한 줄은 한 건입니다. 연결된 이슈 · 불량 · FAR · NCR · RCA 를 한 줄로 묶습니다. 줄을 누르면 전체 이력이 나옵니다. A3 보고서는 끝난 건의 전체 이력에서 출력합니다."
HIST_HELP = "여기서는 보기만 합니다. 기록은 출처의 창 (불량 진행 · NCR · RCA · 이슈) 에서 씁니다."
NO_SEL = "왼쪽에서 건을 누르면 전체 이력이 여기에 나옵니다."
KINDS = [("", "RCA + NCR + 불량 + 정기검사"), ("rca", "RCA만"), ("ncr", "NCR만"), ("defect", "불량만 (NCR 없음)"), ("insp", "정기검사만")]
HK = ["이슈", "신속대응", "정기검사", "불량", "FAR", "NCR", "RCA"]


@dataclass
class ProgFilter:
    """v6 state.pf. late · stale 은 v6 처럼 글 ('1' · '14' · '')."""
    kind: str = ""
    owner: str = ""
    stale: str = ""
    sup: str = ""
    late: str = ""
    q: str = ""
    sel: tuple | None = None          # (kind, id)
    hk: str = ""
    done: bool = False
    hauto: bool = True


def _tpl(v) -> str:
    return "undefined" if v is None else js_str(v)


def prog_name(c: dict):
    """건 이름 (v6 progName). NCR 번호까지 없으면 None (화면에는 빈 글)."""
    o = c["obj"]
    if c["kind"] == "rca":
        return or_(o.get("Title"), o.get("CaseNo"))
    if c["kind"] == "insp":
        return insp_part_label(o)
    if c["kind"] == "ncr":
        pn = js_str(or_(o.get("partName"), o.get("partNo"), ""))
        t = js_str(or_(o.get("title"), ""))
        v = t if pn and pn in t else js_trim(f"{pn} {t}")
        return v if v else o.get("no")
    return js_trim(f"{js_str(or_(o.get('partName'), o.get('partNo'), o.get('fgName'), '(부품 미정)'))} {js_str(or_(o.get('type'), ''))}")


def late_badge(L: list[dict]) -> dict | None:
    if not L:
        return None
    return {"cls": "bad", "t": f"지연 D+{L[0]['n']}" + (f" · {len(L)}건" if len(L) > 1 else ""),
            "title": "\n".join(f"{x['l']} 기한 {js_str(x['d'])} (D+{x['n']})" for x in L)}


def _sup_of(c: dict):
    o = c["obj"]
    return o.get("SupplierId") if c["kind"] == "rca" else o.get("supplierId")


# ---- 끝난 건 · 목록에 없는 건 ----
def prog_done_cases(db: Db) -> list[dict]:
    cases = db.c["cases"]
    C = []
    for c in cases:
        if c.get("Status") == "종결":
            C.append({"kind": "rca", "obj": c, "id": c.get("id"), "title": c.get("CaseNo"), "sub": or_(c.get("Title"), ""),
                      "sup": P.sup_name(db, c.get("SupplierId")), "status": "종결", "owner": or_(c.get("Owner"), ""), "end": or_(c.get("CloseDate"), "")})
    for n in db.ncrs:
        hand = R.ncr_status(n) != "종결" and P.ncr_hand_closed(db, n)
        if (R.ncr_status(n) == "종결" or hand) and not any(x.get("NcrId") == n.get("id") for x in cases):
            C.append({"kind": "ncr", "obj": n, "id": n.get("id"), "title": n.get("no"),
                      "sub": js_trim(f"{js_str(or_(n.get('partNo'), ''))} {js_str(or_(n.get('partName'), ''))}"),
                      "sup": P.sup_name(db, n.get("supplierId")), "status": "수동 종결" if hand else R.ncr_label(n), "owner": or_(n.get("owner"), ""), "end": P.case_last(db, "ncr", n)})
    for d in db.defects:
        iv = R.ica_verify(db, d)
        if not truthy(d.get("ncrId")) and not R.def_case(db, d) and R.is_done(db, d) and not (iv and iv.get("k") in ("wait", "late", "ng")):
            C.append({"kind": "defect", "obj": d, "id": d.get("id"), "title": P.def_label(d), "sub": "", "sup": P.sup_name(db, d.get("supplierId")),
                      "status": "완료", "owner": or_(d.get("owner"), ""), "end": or_(d.get("doneDate"), P.case_last(db, "defect", d))})
    for c in C:
        c.update({"late": [], "next": None, "stale": 0, "done": True})
    return _sort_desc(C)


def _sort_desc(C: list[dict]) -> list[dict]:
    """(b.end || '').localeCompare(a.end || '') — 늦은 날 먼저, 같으면 처음 순서 (안정 정렬)."""
    return sorted(C, key=lambda c: _Rev(s(or_(c["end"], ""))))


class _Rev:
    __slots__ = ("v",)

    def __init__(self, v):
        self.v = v

    def __lt__(self, o):
        return self.v > o.v


def prog_closed(db: Db, sel: tuple) -> dict | None:
    kind, rid = sel
    B = prog_bundle(db, kind, rid)
    o = B["rca"] if kind == "rca" else B["ncr"] if kind == "ncr" else (B["defs"][0] if B["defs"] else None)
    if not o:
        return None
    return {"kind": kind, "id": rid, "obj": o, "sup": P.sup_name(db, o.get("SupplierId") if kind == "rca" else o.get("supplierId")),
            "title": "", "sub": "", "late": [], "next": None}


# ---- 한 건에 묶인 기록 ----
def prog_bundle(db: Db, kind: str, rid) -> dict:
    rca = ncr = None
    defs: list[dict] = []
    insps: list[dict] = []

    def D(ids):
        out = []
        for i in ids or []:
            d = next((x for x in db.defects if x.get("id") == i), None)
            if d:
                out.append(d)
        return out
    cases = db.c["cases"]
    if kind == "insp":
        p = next((x for x in db.c["parts"] if x.get("id") == rid), None)
        insps = P.insp_of(db, p.get("partNo")) if p else []
        defs = D([r.get("defectId") for r in insps])
    elif kind == "rca":
        rca = next((x for x in cases if x.get("id") == rid), None)
        if rca:
            ncr = next((x for x in db.ncrs if x.get("id") == rca["NcrId"]), None) if truthy(rca.get("NcrId")) else None
            defs = D(rca.get("DefectIds"))
    elif kind == "ncr":
        ncr = next((x for x in db.ncrs if x.get("id") == rid), None)
        if ncr:
            rca = next((x for x in cases if x.get("NcrId") == ncr.get("id")), None)
    else:
        d = next((x for x in db.defects if x.get("id") == rid), None)
        if d:
            defs = [d]
            ncr = next((x for x in db.ncrs if x.get("id") == d["ncrId"]), None) if truthy(d.get("ncrId")) else None
            rca = R.def_case(db, d)
    if ncr:
        for d in D(ncr.get("defectIds")):
            if not any(d is x for x in defs):
                defs.append(d)
    if not rca and defs:
        rca = next((c for c in (R.def_case(db, d) for d in defs) if c), None)
    iss = None
    for d in defs:
        if truthy(d.get("issueId")):
            iss = next((x for x in db.c["issues"] if x.get("id") == d["issueId"]), None)
            if iss:
                break
    qqs, xs = came_from(db, defs)
    return {"rca": rca, "ncr": ncr, "defs": defs, "iss": iss, "insps": insps or xs, "qqs": qqs}


def cz_hist_rows(db: Db, c: dict) -> list[dict]:
    """RCA 자체의 이력 줄 (v6 czHistRows) — 남긴 기록 + 기록 도입 전 건의 날짜로 추정한 줄 (est)."""
    own = c.get("Log") if isinstance(c.get("Log"), list) else []
    L = [{"date": or_(x.get("date"), s(or_(x.get("at"), ""))[:10]), "at": or_(x.get("at"), ""), "type": x.get("type"), "text": x.get("text"),
          "by": x.get("by"), "src": "RCA"} for x in own]
    if not any(x.get("type") == "생성" for x in own) and has(c.get("Created")):
        L.append({"date": c["Created"], "at": "", "type": "생성", "text": f"{_tpl(c.get('CaseNo'))} 등록", "src": "RCA", "est": True})
    if c.get("Status") == "종결" and has(c.get("CloseDate")) and not any(x.get("type") == "종결" for x in own):
        L.append({"date": c["CloseDate"], "at": "", "type": "종결", "text": "종결", "src": "RCA", "est": True})
    for a in P.cz_acts(db, c):
        if a.get("ActionStatus") == "완료" and has(a.get("DoneDate")) and \
                not any(x.get("actId") == a.get("id") and x.get("type") == "조치 완료" for x in own):
            L.append({"date": a["DoneDate"], "at": "", "type": "조치 완료", "text": f"{_tpl(a.get('Category'))} — {js_str(or_(a.get('Title'), ''))}",
                      "src": "RCA", "est": True})
    return L


def prog_events(db: Db, B: dict) -> list[dict]:
    """전체 이력 줄 {date, time, kind, text, src, open, by, auto, att} — 최근 먼저."""
    E: list[dict] = []

    def man(logs, kind, src, open_):
        for l in logs or []:
            if not isinstance(l, dict) or truthy(l.get("void")):
                continue
            E.append({"date": or_(l.get("date"), s(or_(l.get("at"), ""))[:10]), "time": or_(l.get("time"), ""), "kind": kind,
                      "text": (f"{js_str(l['kind'])} — " if truthy(l.get("kind")) else "") + js_str(or_(l.get("text"), ""))
                      + (" → " + js_str(l["result"]) if truthy(l.get("result")) else ""),
                      "src": src, "open": open_, "by": or_(l.get("by"), ""), "auto": truthy(l.get("sys")),
                      "att": len(l.get("photos") or [])})
    iss = B["iss"]
    if iss:
        man(iss.get("logs"), "이슈", iss.get("no"), ("issOpen", iss.get("id")))
    for r in B["qqs"]:
        man(r.get("logs"), "신속대응", r.get("no"), ("qqOpen", r.get("id")))
    for r in B["insps"]:
        E.append({"date": r.get("date"), "time": "", "kind": "정기검사",
                  "text": f"{_tpl(r.get('result'))}{' · ' + js_str(r['inspector']) if truthy(r.get('inspector')) else ''}"
                          f"{' — ' + js_str(r['note']) if truthy(r.get('note')) else ''}",
                  "src": "정기검사", "open": ("inspHistory", js_str(or_(r.get("partNo"), "")) if r.get("partNo") is not None else ""),
                  "by": "", "auto": False, "att": len(r.get("reportDocs") or [])})
    for d in B["defs"]:
        src, open_ = f"불량 {s(or_(d.get('date'), ''))[5:]}", ("openLog", d.get("id"))
        for e in auto_events(db, d, None):
            E.append({"date": e["date"], "time": "", "kind": "FAR" if "FAR" in e["text"] else "불량", "text": e["text"], "src": src, "open": open_,
                      "by": "", "auto": True, "att": 0})
        man(d.get("logs"), "불량", src, open_)
    n = B["ncr"]
    if n:
        open_ = ("editNcr", n.get("id"))
        for e in auto_events(db, None, n):
            E.append({"date": e["date"], "time": "", "kind": "NCR", "text": e["text"], "src": n.get("no"), "open": open_, "by": "", "auto": True, "att": 0})
        man(n.get("logs"), "NCR", n.get("no"), open_)
    c = B["rca"]
    if c:
        for x in cz_hist_rows(db, c):
            E.append({"date": x["date"], "time": loc(x["at"])[11:16] if truthy(x["at"]) else "", "kind": "RCA",
                      "text": (f"{js_str(x['type'])} — " if truthy(x.get("type")) else "") + js_str(or_(x.get("text"), "")),
                      "src": c.get("CaseNo"), "open": ("czOpenCase", c.get("id")), "by": or_(x.get("by"), ""), "auto": truthy(x.get("est")), "att": 0})
    E = [e for e in E if truthy(e["date"])]
    _stable_desc(E, lambda e: (js_str(e["date"]), js_str(e["time"])))     # 날짜 ↓, 같으면 시각 ↓, 그래도 같으면 처음 순서
    return E


def _stable_desc(L: list, key) -> None:
    L.sort(key=lambda e: _Rev(key(e)))


# ---- 왼쪽 목록 ----
@dataclass
class ProgList:
    chips: list = field(default_factory=list)     # [(글, 숫자 글, 켜짐)]
    owners: list = field(default_factory=list)
    rows: list = field(default_factory=list)      # 보이는 건 (300건까지)
    total: int = 0
    sel: dict | None = None                       # 고른 건 (목록에 없어도 — progClosed)
    help: str = ""
    empty: str = ""


def prog_list(db: Db, f: ProgFilter) -> ProgList:
    allc = P.prog_cases(db)
    late_n = sum(1 for c in allc if c["late"])
    stale_n = sum(1 for c in allc if c["stale"] >= 14)
    done_all = prog_done_cases(db) if f.done else None
    base = done_all if done_all is not None else allc
    C = list(base)
    owners = list(dict.fromkeys(c["owner"] for c in C if truthy(c["owner"])))
    if f.kind:
        C = [c for c in C if c["kind"] == f.kind]
    if f.owner:
        C = [c for c in C if c["owner"] == f.owner]
    if f.sup:
        C = [c for c in C if _sup_of(c) == f.sup]
    if not f.done and f.stale:
        C = [c for c in C if c["stale"] >= num(f.stale)]
    if not f.done and f.late:
        C = [c for c in C if c["late"]]
    if f.q:
        q = f.q.lower()
        C = [c for c in C if any(q in js_str(or_(v, "")).lower() for v in (prog_name(c), c.get("title"), c.get("sub"), c.get("sup"), c.get("owner")))]
    if not f.done:
        C.sort(key=lambda c: (0 if c["late"] else 1, s(c["next"]["nextDate"]) if c["next"] and truthy(c["next"].get("nextDate")) else "9999"))
    shown = C[:LIST_MAX]
    sel = None
    if f.sel:
        sel = next((c for c in base if c["id"] == f.sel[1] and c["kind"] == f.sel[0]), None) or prog_closed(db, f.sel)
    chips = [("진행 중", str(len(allc)), not f.done and not f.late and not f.stale), ("지연", str(late_n), not f.done and bool(f.late)),
             ("정체", str(stale_n), not f.done and bool(f.stale)), ("끝난 건", str(len(done_all)) if done_all is not None else "", f.done)]
    hp = (f"최근 {len(shown)}건만 보입니다 (전체 {len(C)}건) — 검색으로 좁히세요. " if len(C) > len(shown) else "") + HELP
    return ProgList(chips, owners, shown, len(C), sel, hp, "끝난 건이 없습니다." if f.done else "조건에 맞는 진행 중인 건이 없습니다.")


def row_cells(db: Db, c: dict) -> dict:
    """목록 한 줄: 이름 · 협력사 · 단계 · 기한 칸 (배지 또는 글) · 풍선 도움말."""
    if c.get("done"):
        due = {"t": js_str(or_(c.get("end"), "-"))}
    elif c["late"]:
        due = late_badge(c["late"])
    elif c["next"]:
        due = nx_badge(db, c["next"].get("nextDate"))
    else:
        due = {"t": "-"}
    title = js_str(or_(c.get("title"), "")) if c.get("title") is not None else ""
    return {"name": js_str(or_(prog_name(c), "")) if prog_name(c) is not None else "", "sup": js_str(or_(c.get("sup"), "")),
            "st": f"{prog_kind(c['kind'])} {js_str(c.get('status'))}", "due": due,
            "title": title + (" · " + js_str(c["sub"]) if truthy(c.get("sub")) else ""),
            "due_title": js_str(c["next"]["next"]) if c.get("next") else ""}


def sup_options(db: Db) -> list[tuple[str, str]]:
    """협력사 고르기 (v6 supOpts — 이름 순, 코드가 있으면 괄호)."""
    sp = sorted(db.c["suppliers"], key=lambda x: (js_str(or_(x.get("name"), "")).casefold(), js_str(or_(x.get("name"), ""))))
    return [(js_str(x.get("id")), js_str(x.get("name")) + (f" ({js_str(x['code'])})" if truthy(x.get("code")) else "")) for x in sp]


# ---- 오른쪽: 고른 건의 전체 이력 ----
@dataclass
class Hist:
    h: str
    sub: str
    open_: tuple
    open_t: str
    flow: list            # [(구분, 끝남?, 글)]
    kinds: list           # 보기 단추 ['', '불량', …]
    events: list          # 거른 줄
    total: int


def hist(db: Db, c: dict, f: ProgFilter) -> Hist:
    B = prog_bundle(db, c["kind"], c["id"])
    E = prog_events(db, B)
    defs = B["defs"]
    far = [d for d in defs if truthy(d.get("inv")) and truthy(d["inv"].get("farReq"))]
    steps = []
    if B["iss"]:
        steps.append(("이슈", B["iss"].get("status") == "종결", js_str(B["iss"].get("no"))))
    if B["qqs"]:
        steps.append(("신속대응", all(qq_done(r) for r in B["qqs"]), " · ".join(js_str(or_(r.get("no"), "")) for r in B["qqs"])))
    if B["insps"] and c["kind"] != "insp":
        last = [P.insp_of(db, r.get("partNo"))[0] for r in B["insps"] if P.insp_of(db, r.get("partNo"))]      # 재검사까지 합격했는지
        ok = bool(last) and all(x.get("result") == "합격" for x in last)
        steps.append(("정기검사", ok, "재검사 합격" if ok else "재검사 필요"))
    if defs:
        q = 0
        for d in defs:
            q = q + num(d.get("qty"))
        steps.append(("불량", all(R.is_done(db, d) for d in defs), f"{len(defs)}건 · {locale_num(q)}개"))
    if far:
        ok = all(truthy(d["inv"].get("verdict")) for d in far)
        steps.append(("FAR", ok, "판정 " + js_str(far[0]["inv"]["verdict"]) if ok else "조사 중"))
    if B["ncr"]:
        st = R.ncr_status(B["ncr"])
        steps.append(("NCR", st == "종결", f"{_tpl(B['ncr'].get('no'))} · {R.ncr_label(B['ncr'])}"))
    if B["rca"]:
        r = B["rca"]
        steps.append(("RCA", r.get("Status") in ("종결", "취소"), f"{_tpl(r.get('CaseNo'))} · {js_str(or_(r.get('Stage'), ''))}"))
    present = list(dict.fromkeys(e["kind"] for e in E))
    kinds = [""] + [k for k in HK if k in present and (P.LINKS or k != "정기검사")]
    shown = [e for e in E if (not f.hk or e["kind"] == f.hk) and (f.hauto or not e["auto"])]
    nm = prog_name(c)
    return Hist(js_str(nm) if nm is not None else "", f"{js_str(or_(c.get('sup'), ''))} · 전체 이력 {len(E)}건",
                ("openCase", c["kind"], c["id"]), f"{prog_kind(c['kind'])} 열기", steps, kinds, shown, len(E))


SHOW_YEAR = True      # 시험: v6.1 골든과 비교할 때는 False (tests/conftest.py 의 v61_rules)


def event_cells(e: dict, today: str = "") -> dict:
    """today 를 주면 올해가 아닌 날짜는 연도까지 보임 — 월-일만 보이면 다른 해의 기록이 순서가 틀린 것처럼 보임."""
    d = js_str(e["date"])
    return {"date": (d if SHOW_YEAR and today and d[:4] != today[:4] else d[5:]) + (" " + js_str(e["time"]) if truthy(e["time"]) else ""), "kind": e["kind"], "text": e["text"],
            "att": e["att"], "src": js_str(e["src"]) if e["src"] is not None else "", "by": js_str(or_(e["by"], "자동" if e["auto"] else ""))}


# ---- 다른 곳에서 이력 열기 (v6 progOpen) ----
def prog_open(db: Db, f: ProgFilter, kind: str, rid) -> ProgFilter:
    """거르기를 풀고 그 건을 고름. 끝난 건이면 '끝난 건' 보기로 (보기 · 자동 기록 설정은 그대로가 아니라 hk 만 비움)."""
    return replace(f, late="", stale="", q="", sup="", owner="", kind="",
                   done=not any(c["kind"] == kind and c["id"] == rid for c in P.prog_cases(db)), sel=(kind, rid), hk="")


def late_filter(f: ProgFilter) -> ProgFilter:
    """대시보드 '지연 N' (v6 dashGo('late')) — 지연 건만. 남아 있던 거르기 (끝난 건 · 정체 · 협력사 · 종류 · 담당 · 검색 · 고른 건 · 보기) 는 풂.
    '자동 기록 포함' 은 v6 처럼 그대로."""
    return replace(f, late="1", done=False, stale="", sup="", kind="", owner="", q="", sel=None, hk="")
