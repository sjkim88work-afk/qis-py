"""정기검사 — 목록 (차종별 묶음 · 거르기 · 윗줄), 이력, 등록 · 수정, 불량 등록과 연결, 삭제, 차종별 기본 주기 · 부품 예외 주기
(v6.1 inspection/12a-insp.js renderInsp · inspHistory · inspFilesFill · editInsp · inspPartFill · saveInsp · inspToDefect ·
inspAfterDefect · delInsp · inspModelCycles · inspSaveModelCycles · inspPartCycle · inspSavePartCycle).

판정 (대상 · 주기 · 상태 · 다음 예정일) 은 progress.py 의 insp_* 를 그대로 씀 — 대시보드 · 진행 현황과 같은 기준.
창은 칸 값(글자)만 다루고, 저장할 묶음은 여기서 만든다 (db 는 바꾸지 않음 — 저장한 뒤 Db.put). 결과가 v6.1 과 같은지는
tests/test_insp_golden.py.
아직 없는 것: 성적서 · 첨부 올리기 · 빼기 (첨부 저장소는 읽기만 — 있던 첨부는 그대로 두고 이름만 보임), 삭제 뒤 되돌리기.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

from . import progress as P
from . import rules as R
from .dash import nx_badge
from .defect_form import Built, _after_save, _changed, _html_date, _html_num, _html_text, _work_copy, now_iso, uid
from .issue_form import me
from .js import add_months, js_str, js_trim, num, or_, s, truthy
from .model import Db

CO_G = "공용 (캐리오버)"
STATUS_OPTS = [("", "전체 상태"), ("due", "도래 · 지연"), ("late", "지연"), ("ng", "불합격 · 재검사"), ("ok", "정상")]
SEARCH_PH = "품번 · 품명 · 차종 · 협력사 · 검사자"
HINT = "다음 예정일 = 최근 검사일 + 주기. 검사 기록이 없는 부품은 바로 도래로 봅니다"
INTRO = "협력사 부품 정기검사 — 차종별 기본 주기로 대상을 정하고, 캐리오버 부품은 한 번 검사로 쓰는 모든 차종에 반영합니다"
CO_TIP = "캐리오버 — 한 번 검사하면 쓰는 모든 차종에 반영"
EXC_TIP = "차종 기본 주기 대신 이 부품에만 정한 주기"
INSP_ITEMS = [("look", "외관 · 치수"), ("mat", "재질 성적서"), ("hm", "중금속 성적서")]
INSP_IS = ["합격", "불합격", "해당없음"]
MARK = {"합격": ("ok", "합격"), "불합격": ("bad", "불합격"), "해당없음": ("mut", "해당없음")}
MC_HELP = ("차종마다 기본 주기(개월)를 정하면 그 차종의 부품(기준정보의 차종 + BOM 에서 쓰는 부품)이 정기검사 대상이 됩니다. "
           "비우면 그 차종은 대상이 아닙니다. 캐리오버(공용) 부품은 쓰는 차종 중 가장 짧은 주기를 따릅니다.")
MC_EMPTY = "차종이 없습니다 — 기준정보의 부품 차종이나 BOM 을 먼저 넣으세요"
PC_HELP = "차종 기본 주기와 다르게 정해야 하는 부품만 여기서 적습니다. 기준정보 › 부품 수정의 '정기검사 주기' 칸과 같은 값입니다."
NOTE_PH = "예: 외경 12.02 (규격 12±0.05) · 재질 SPCC 성적서 2026-11 · 중금속 Pb 미검출"
PICK_PART = "기준정보에 있는 품번을 고르세요"


# ---- 공통 ----
def _t(v) -> str:
    """`${v || ''}`."""
    return js_str(v) if truthy(v) else ""


def _e(v) -> str:
    """esc(v) — undefined · null 은 ''."""
    return "" if v is None else js_str(v)


def _loc(v) -> str:
    """String.localeCompare (기본 언어) 의 대강 — 대소문자 무시."""
    t = s(or_(v, ""))
    return t.lower()


def _arr(v) -> list:
    return v if isinstance(v, list) else []


def _touch(r: dict, now: str) -> None:
    r["updatedAt"] = now
    if not truthy(r.get("createdAt")):
        r["createdAt"] = now


def part_by_no(db: Db, no) -> dict | None:
    """v6 partByNo — 품번이 똑같은 부품."""
    return next((p for p in db.c["parts"] if p.get("partNo") == no), None)


def part_label(p: dict) -> str:
    return f"{js_str(p.get('partNo'))} {_t(p.get('name'))}".strip()


def is_co(db: Db, p: dict) -> bool:
    return p.get("model") == P.INSP_CO or len(P.insp_models_of(db, p)) > 1


def cycles(db: Db) -> dict:
    c = db.settings.get("inspCycles")
    return c if isinstance(c, dict) else {}


def ms_txt(ms: list[str]) -> str:
    return f"{' · '.join(ms[:4])} 외 {len(ms) - 4}" if len(ms) > 4 else " · ".join(ms)


# ---- 목록 ----
_ORD = {"late": 0, "ng": 1, "none": 2, "soon": 3, "ok": 4}


@dataclass
class IpFilter:
    status: str = ""
    q: str = ""
    model: str = ""


def _rows(db: Db) -> list[dict]:
    return [{"p": p, "st": P.insp_state(db, p), "l": P.insp_last(db, p), "due": P.insp_due(db, p), "ms": P.insp_models_of(db, p),
             "co": is_co(db, p)} for p in P.insp_targets(db)]


def models(db: Db, rows: list[dict] | None = None) -> list[str]:
    rows = _rows(db) if rows is None else rows
    return sorted(dict.fromkeys([*(m for r in rows for m in r["ms"]), *cycles(db).keys()]), key=P._natkey)


def kpis(db: Db) -> list[dict]:
    rows = _rows(db)
    n = lambda *ks: sum(1 for r in rows if r["st"] in ks)  # noqa: E731
    m = db.today[:7]
    month = sum(1 for r in db.c["inspections"] if s(or_(r.get("date"), "")).startswith(m))

    def k(lab, v, sub, cls, st):
        return {"l": lab, "v": v, "s": sub, "cls": cls if v else "z", "status": st}
    return [k("대상 부품", len(rows), f"차종 {len(models(db, rows))}개 · 공용 {sum(1 for r in rows if r['co'])}", "on", ""),
            k("도래", n("soon", "none"), f"예정일 {P.INSP_SOON}일 안 · 미검사", "warn", "due"),
            k("지연", n("late"), "예정일이 지남", "bad", "late"),
            k("불합격 · 재검사", n("ng"), "최근 결과 불합격", "bad", "ng"),
            k(f"{m} 검사", month, "이번 달 검사 건수", "ok", "")]


def _hay(db: Db, r: dict) -> str:
    p, last = r["p"], r["l"]
    parts = [p.get("partNo"), p.get("name"), p.get("model"), " ".join(r["ms"]), P.sup_name(db, p.get("supplierId")),
             last.get("inspector") if last else None]
    return " ".join("" if x is None else js_str(x) for x in parts).lower()


def groups(db: Db, f: IpFilter) -> list[tuple[str, list[dict]]]:
    """거른 부품을 차종별로 묶음 — 공용(캐리오버) 묶음이 먼저, 나머지는 차종 순. 묶음 안은 상태 · 예정일 · 품번 순."""
    L = _rows(db)
    if f.status == "due":
        L = [r for r in L if r["st"] in ("late", "ng", "none", "soon")]
    elif f.status:
        L = [r for r in L if r["st"] == f.status]
    if f.q:
        q = f.q.lower()
        L = [r for r in L if q in _hay(db, r)]
    L.sort(key=lambda r: _loc(r["p"].get("partNo")))
    L.sort(key=lambda r: (_ORD[r["st"]], r["due"]))
    if f.model:
        L = [r for r in L if f.model in r["ms"]]
    G: dict[str, list[dict]] = {}
    for r in L:
        G.setdefault(CO_G if r["co"] else (r["ms"][0] if r["ms"] else "차종 미정"), []).append(r)
    keys = sorted((k for k in G if k != CO_G), key=P._natkey)
    return [(k, G[k]) for k in ([CO_G] if CO_G in G else []) + keys]


def group_head(db: Db, mdl: str, rs: list[dict]) -> dict:
    """묶음 줄: 차종 이름 · 설명 · 지연 · 재검사 수 · 도래 수."""
    c = num(cycles(db).get(mdl))
    sub = "한 번 검사하면 쓰는 모든 차종에 반영 · 주기는 쓰는 차종 중 가장 짧은 것" if mdl == CO_G else \
        f"기본 주기 {js_str(c) + '개월' if c else '없음(부품 예외만)'}"
    return {"name": mdl, "sub": f"— {sub} · 부품 {len(rs)}", "late": sum(1 for r in rs if r["st"] in ("late", "ng")),
            "due": sum(1 for r in rs if r["st"] in ("soon", "none"))}


def row(db: Db, r: dict) -> dict:
    p, st, last = r["p"], r["st"], r["l"]
    return {"part": p.get("partNo"), "st": st, "badge": tuple(P.INSP_ST[st]), "late": st in ("late", "ng"), "co": r["co"],
            "name": _t(p.get("name")), "ms": ms_txt(r["ms"]) if r["co"] else "", "ms_tip": " · ".join(r["ms"]) if r["co"] else "",
            "sup": P.sup_name(db, p.get("supplierId")), "cycle": js_str(P.insp_cycle_of(db, p)), "exc": num(p.get("inspCycle")) > 0,
            "last": None if not last else {"date": _e(last.get("date")), "ng": last.get("result") == "불합격", "inspector": _t(last.get("inspector"))},
            "next_pre": "재검사 " if st == "ng" else "", "next": nx_badge(db, last.get("date") if st == "ng" else r["due"]),
            "hist_n": len(P.insp_of(db, p.get("partNo")))}


def empty_text(db: Db) -> str:
    return "조건에 맞는 부품이 없습니다." if P.insp_targets(db) else \
        "정기검사 대상이 없습니다. ‘차종 주기 설정’ 에서 차종별 기본 주기를 정하면 그 차종의 부품이 대상이 됩니다."


# ---- 검사 항목 · 첨부 ----
def items_of(r) -> dict:
    """v6 inspItems — 항목마다 {s: 합격|불합격|해당없음|'', certDocs: [...]}."""
    it = r.get("items") if isinstance(r, dict) and isinstance(r.get("items"), dict) else {}
    out = {}
    for k, _ in INSP_ITEMS:
        x = it.get(k) if isinstance(it.get(k), dict) else {}
        out[k] = {"s": x.get("s") if x.get("s") in INSP_IS else "", "certDocs": x.get("certDocs") if isinstance(x.get("certDocs"), list) else []}
    return out


def result_of(items: dict) -> str:
    return "불합격" if any(x["s"] == "불합격" for x in items.values()) else "합격"


def all_docs(r: dict) -> list:
    return [i for x in items_of(r).values() for i in x["certDocs"]] + _arr(r.get("reportDocs") if "reportDocs" in r else [])


def doc_icon(x: dict) -> str:
    """v6 docIcon — 파일 종류 꼬리표."""
    mime, name = x.get("mime"), x.get("name")
    nm = js_str(name)
    m = js_str(mime) if truthy(mime) else ""
    if re.search("pdf", js_str(mime) if truthy(mime) else nm, re.I):
        return "PDF"
    if re.search(r"sheet|excel|\.xls", m + nm, re.I):
        return "XLS"
    if re.search(r"word|\.doc", m + nm, re.I):
        return "DOC"
    if re.search(r"presentation|powerpoint|\.ppt", m + nm, re.I):
        return "PPT"
    if re.search("image", m, re.I):
        return "IMG"
    if re.search("hwp", nm, re.I):
        return "HWP"
    return "FILE"


def file_link(x: dict | None) -> str:
    """이력 표의 첨부 이름 (v6 inspFilesFill link) — 문서면 종류 꼬리표를 앞에. 첨부 기록이 없으면 ''."""
    if not x:
        return ""
    return (doc_icon(x) + " " if x.get("kind") == "doc" else "") + js_str(or_(x.get("name"), x.get("caption"), "파일"))


def file_groups(r: dict, files: dict) -> list[tuple[str, list[tuple[str, str]]]]:
    """이력 표 첨부 칸: [(항목 이름, [(첨부 id, 이름)])] — 항목별 성적서, 그다음 '기타'. files = {id: 첨부 기록}."""
    it = items_of(r)
    out = []
    for k, lab in INSP_ITEMS:
        if it[k]["certDocs"]:
            out.append((lab, [(i, file_link(files.get(i))) for i in it[k]["certDocs"] if file_link(files.get(i))]))
    rd = _arr(r.get("reportDocs"))
    if rd:
        out.append(("기타", [(i, file_link(files.get(i))) for i in rd if file_link(files.get(i))]))
    return out


def draft_name(x: dict | None) -> str:
    """등록 · 수정 창의 남길 첨부 이름 (v6 inspDraftFill)."""
    return js_str(or_(x.get("name"), x.get("caption"))) if x and truthy(or_(x.get("name"), x.get("caption"))) else "첨부"


# ---- 이력 ----
def history(db: Db, part_no, ro: bool = False) -> dict | None:
    p = part_by_no(db, part_no)
    if not p:
        return None
    st, nx = P.insp_state(db, p), P.insp_next(db, p)
    rows = []
    for r in P.insp_of(db, part_no):
        d = db.by_id("defects", r["defectId"]) if truthy(r.get("defectId")) else None
        it = items_of(r)
        rows.append({"id": r.get("id"), "date": _e(r.get("date")), "result": r.get("result"),
                     "items": [(lab, it[k]["s"]) for k, lab in INSP_ITEMS], "inspector": _t(r.get("inspector")), "note": _t(r.get("note")),
                     "doc_n": len(all_docs(r)), "defect": (d.get("id"), P.def_label(d)) if d else None,
                     "to_defect": not d and r.get("result") == "불합격" and not ro})
    return {"title": f"{part_label(p)} — 정기검사 이력", "badge": tuple(P.INSP_ST[st]),
            "head": f"{P.insp_model_label(db, p)} · 협력사 {P.sup_name(db, p.get('supplierId'))} · 주기 {js_str(P.insp_cycle_of(db, p))}개월"
                    f"{'(예외)' if num(p.get('inspCycle')) > 0 else ''} · {nx['next']}",
            "next": nx_badge(db, nx["nextDate"]), "rows": rows, "empty": "검사 기록이 없습니다."}


def mark(st) -> tuple[str, str]:
    return MARK.get(st, ("mut", "-"))


# ---- 등록 · 수정 ----
@dataclass
class InspForm:
    rid: str | None
    values: dict                                   # partNo · date · inspector · note · it_look · it_mat · it_hm (보이는 글)
    keep: dict = field(default_factory=dict)       # 항목('' 은 기타) → 남길 첨부 id (있던 첨부 — 고칠 수 없음)
    title: str = ""
    info: str = ""                                 # 품명 · 협력사 칸


def _one_line(v) -> str:
    return _html_text(v).replace("\r", "").replace("\n", "")


def part_info(db: Db, part_no, opening: bool = False) -> str:
    """품번 아래 '품명 · 협력사' 글 (v6 editInsp 처음 글 · inspPartFill)."""
    p = part_by_no(db, part_no if opening else js_trim(str(part_no or "")))
    if not p:
        return "품번을 고르세요" if opening else PICK_PART
    c = P.insp_cycle_of(db, p)
    tail = f" · 주기 {js_str(c)}개월" if c else (" · 주기 미정" if opening else " · 주기 미정 (저장하면 이 부품만 12개월 예외 주기로 정함)")
    return f"{_t(p.get('name'))} · {P.sup_name(db, p.get('supplierId'))} · {P.insp_model_label(db, p)}{tail}"


def open_form(db: Db, rid: str | None = None, pre: dict | None = None) -> InspForm | None:
    """v6 editInsp — 새 검사면 오늘 · 나 + pre, 아니면 기록에서. 없는 기록이면 None."""
    if rid:
        r0 = db.by_id("inspections", rid)
        if not r0:
            return None
        r = copy.deepcopy(r0)
    else:
        r = {"date": db.today, "inspector": me(db), "reportDocs": [], **(pre or {})}
    it = items_of(r)
    v = {"partNo": _one_line(r.get("partNo")), "date": _html_date(r.get("date")), "inspector": _one_line(r.get("inspector")),
         "note": _html_text(r.get("note"))}
    for k, _ in INSP_ITEMS:
        v["it_" + k] = it[k]["s"] or "합격"
    keep = {k: list(it[k]["certDocs"]) for k, _ in INSP_ITEMS}
    keep[""] = list(_arr(r.get("reportDocs")))
    return InspForm(rid=rid or None, values=v, keep=keep, title="정기검사 수정" if rid else "정기검사 등록",
                    info=part_info(db, r.get("partNo") or "", opening=True))


def check(db: Db, f: InspForm) -> str:
    g = lambda k: js_trim(f.values.get(k) or "")  # noqa: E731
    if not part_by_no(db, g("partNo")):
        return PICK_PART
    if not g("date"):
        return "검사일을 입력하세요"
    if g("date") > db.today:
        return "검사일은 오늘 이후일 수 없습니다"
    return ""


def fail_text(r: dict) -> str:
    """불합격 항목 이름 + 비고 (v6 inspFailText)."""
    it = items_of(r)
    ng = [lab for k, lab in INSP_ITEMS if it[k]["s"] == "불합격"]
    return " — ".join(x for x in ((" · ".join(ng) + " 불합격") if ng else "", _t(r.get("note"))) if x)


@dataclass
class Saved(Built):
    ask: dict | None = None        # 불합격 → '불량으로 등록할까요?' (v6 askConfirm) — 예면 defect_preset 으로 불량 창
    ncr_id: str = ""               # 재검사 합격 → 유효성 검증을 넣을 NCR (action 과 함께)


def _last_of(recs: list[dict], part_no) -> dict | None:
    rs = [r for r in recs if r.get("partNo") == part_no]
    rs.sort(key=lambda r: s(r.get("createdAt")), reverse=True)
    rs.sort(key=lambda r: s(or_(r.get("date"), "")), reverse=True)
    return rs[0] if rs else None


def save_insp(db: Db, f: InspForm, now: str | None = None, new_id: str | None = None) -> Saved:
    """v6 saveInsp. 첨부는 있던 것을 그대로 둠 (빼기 · 올리기 없음)."""
    now = now or now_iso()
    err = check(db, f)
    if err:
        return Saved(error=err)
    g = lambda k: js_trim(f.values.get(k) or "")  # noqa: E731
    o = {"partNo": g("partNo"), "date": g("date"), "inspector": g("inspector"), "note": g("note")}
    p0 = part_by_no(db, o["partNo"])
    items = {k: {"s": g("it_" + k) if g("it_" + k) in INSP_IS else "합격", "certDocs": list(f.keep.get(k) or [])} for k, _ in INSP_ITEMS}
    report = list(f.keep.get("") or [])
    result = result_of(items)
    before = None if f.rid else P.insp_last(db, p0)
    colls = _work_copy(db)
    colls["inspections"] = copy.deepcopy(db.c["inspections"])
    colls["parts"] = copy.deepcopy(db.c["parts"])
    if f.rid:
        r = next((x for x in colls["inspections"] if x.get("id") == f.rid), None)
        if not r:
            return Saved(error="이 검사 기록을 찾을 수 없습니다")
        r.update(o, result=result, items=items, reportDocs=report)
    else:
        r = {"id": new_id or uid(), **o, "result": result, "items": items, "reportDocs": report, "createdAt": now}
        colls["inspections"].append(r)
    p = colls["parts"][next(i for i, x in enumerate(db.c["parts"]) if x is p0)]
    if not P.insp_cycle_of(db, p):
        p["inspCycle"] = 12                      # 주기가 없던 부품을 검사하면 이 부품만 12개월 예외 주기로 대상에 넣음
        _touch(p, now)
    _touch(r, now)
    _after_save(db, colls, db.today, now)
    changes = _changed(db, colls)
    owners = list(db.settings.get("owners") or [])
    if o["inspector"] and o["inspector"] not in owners:
        st = copy.deepcopy(db.settings)
        st["owners"] = owners + [o["inspector"]]
        changes.append(("doc", "settings", st))
    last = _last_of(colls["inspections"], o["partNo"])
    due = add_months(last["date"], P.insp_cycle_of(db, p)) if last and truthy(last.get("date")) else db.today
    msg = f"{part_label(p)} 정기검사 {result}" + (f" — 다음 예정일 {due}" if result == "합격" else " — 재검사가 필요합니다")
    out = Saved(changes=changes, record=r, message=msg)
    bn = P._insp_ncr_of(db, before) if before and before.get("result") == "불합격" and result == "합격" else None
    if bn and R.ncr_status(bn) != "종결":
        out.offer, out.action, out.ncr_id = f"재검사 합격 — {js_str(bn.get('no'))} 유효성 검증을 입력하세요", "NCR 유효성 검증", bn.get("id")
    if result == "불합격" and not linked(db, r):
        out.ask = {"title": "불량 등록", "msg": "불합격 내용을 불량으로 등록할까요?", "items": [x for x in (part_label(p), fail_text(r)) if x],
                   "ok": "불량 등록"}
    return out


# ---- 불량 등록 ----
def linked(db: Db, r: dict) -> dict | None:
    """검사에 연결된 불량. 그 불량이 지워졌으면 None (v6.1 은 지워진 번호가 남아 다시 등록할 수 없었음)."""
    return db.by_id("defects", r["defectId"]) if truthy(r.get("defectId")) else None


def defect_preset(db: Db, rid: str) -> dict | None:
    """불합격 검사 → 불량 등록 창에 채울 값 (v6 inspToDefect). 불합격이 아니거나 이미 불량이 있으면 None."""
    r = db.by_id("inspections", rid)
    p = part_by_no(db, r.get("partNo")) if r else None
    if not r or not p or r.get("result") != "불합격" or linked(db, r):
        return None
    it = items_of(r)
    chem = it["hm"]["s"] == "불합격" or it["mat"]["s"] == "불합격"     # 재질 · 중금속 불합격은 법규 · 안전 영향 — 영향도를 최고로
    ft = fail_text(r)
    return {**({"sev": {"impact": 4}} if chem else {}), "date": r.get("date"), "source": "정기검사", "partNo": p.get("partNo"),
            "partName": _t(p.get("name")), "supplierId": _t(p.get("supplierId")), "model": _t(p.get("model")),
            "desc": f"정기검사 불합격{' — ' + ft if ft else ''}", "owner": or_(r.get("inspector"), me(db)), "resp": "협력사"}


def link_defect(db: Db, b: Built, rid: str, now: str | None = None) -> Built:
    """새 불량을 저장하는 묶음에 정기검사 연결을 더함 (v6 inspAfterDefect: 검사 기록에 defectId). 안내에 '· 정기검사 기록에 연결'."""
    now = now or now_iso()
    r0 = db.by_id("inspections", rid)
    if not r0 or b.error or not b.record:
        return b
    r = copy.deepcopy(r0)
    r["defectId"] = b.record["id"]
    _touch(r, now)
    ch = [x for x in b.changes if (x[0], x[1]) != ("inspections", rid)] + [("inspections", rid, r)]
    order = ["suppliers", "parts", "defects", "ncrs", "receipts", "reviews", "cases", "actions", "issues", "qrqcs", "inspections", "saudits", "sapicks", "doc"]
    ch.sort(key=lambda x: order.index(x[0]) if x[0] in order else 99)
    msg = b.message + " · 정기검사 기록에 연결" if b.message else "저장됨 · 정기검사 기록에 연결"
    return type(b)(**{**b.__dict__, "changes": ch, "message": msg})


# ---- 삭제 ----
def delete_info(db: Db, rid: str) -> dict | None:
    r = db.by_id("inspections", rid)
    if not r:
        return None
    ph = all_docs(r)
    ld = db.by_id("defects", r["defectId"]) if truthy(r.get("defectId")) else None
    ln = P._insp_ncr_of(db, r)
    items = [f"{_e(r.get('partNo'))} · {_e(r.get('date'))} · {_e(r.get('result'))}",
             f"첨부 {len(ph)}개 함께 삭제" if ph else "",
             f"연결된 불량 {P.def_label(ld)}{(' · NCR ' + _e(ln.get('no'))) if ln else ''} — 불량 · NCR 은 지워지지 않고 남습니다" if ld else "",
             "이 불합격 기록을 지우면 정기검사 상태가 이전 검사 기준으로 돌아갑니다" if r.get("result") == "불합격" else ""]
    return {"title": "검사 기록을 삭제할까요?", "items": [x for x in items if x], "files": len(ph)}


def delete_insp(db: Db, rid: str, now: str | None = None) -> Built:
    """검사 기록 삭제 (v6 delInsp). 연결된 불량 · NCR 은 그대로. 첨부 파일은 남겨 둠 (첨부 저장소는 읽기만)."""
    now = now or now_iso()
    r = db.by_id("inspections", rid)
    if not r:
        return Built(error="이 검사 기록을 찾을 수 없습니다")
    colls = _work_copy(db)
    colls["inspections"] = [x for x in db.c["inspections"] if x.get("id") != rid]
    _after_save(db, colls, db.today, now)
    return Built(changes=_changed(db, colls) + [("inspections", rid, None)],
                 message=f"{js_str(r.get('partNo'))} {js_str(r.get('date'))} 정기검사 기록을 삭제했습니다")


# ---- 차종별 기본 주기 ----
def _cycle_with(db: Db, p: dict, cyc: dict):
    if num(p.get("inspCycle")) > 0:
        return num(p["inspCycle"])
    vals = [num(cyc.get(m)) for m in P.insp_models_of(db, p)]
    vals = [v for v in vals if v > 0]
    return min(vals) if vals else 0


def model_cycles(db: Db) -> list[dict]:
    """[{model, n(부품 수), value(칸 글)}] — 부품 · BOM 제품 · BOM 줄의 차종 + 주기를 정한 차종 (C/O 빼고)."""
    c = cycles(db)
    fg = db.bom.get("fg") if isinstance(db.bom.get("fg"), dict) else {}
    ms = [p.get("model") for p in db.c["parts"]] + [x.get("model") if isinstance(x, dict) else None for x in fg.values()] + \
         [r.get("model") for r in db.bom["rows"]] + list(c.keys())
    ms = sorted(dict.fromkeys(m for m in ms if truthy(m) and m != P.INSP_CO), key=P._natkey)
    return [{"model": js_str(m), "n": sum(1 for p in db.c["parts"] if m in P.insp_models_of(db, p)),
             "value": _html_num(c.get(m) if truthy(c.get(m)) else "")} for m in ms]


def save_model_cycles(db: Db, vals: dict) -> Built:
    """v6 inspSaveModelCycles — 0 보다 큰 값만 남김 (빈 칸 · 0 · 숫자가 아닌 글은 그 차종을 대상에서 뺌). 설정의 다른 값은 그대로."""
    out = {}
    for m, v in vals.items():
        n = num(_html_num(v))
        if n > 0:
            out[m] = n
    st = copy.deepcopy(db.settings)
    st["inspCycles"] = out
    n_t = sum(1 for p in db.c["parts"] if _cycle_with(db, p, out) > 0)
    ch = [] if db.settings.get("inspCycles") == out else [("doc", "settings", st)]
    return Built(changes=ch, message=f"차종 {len(out)}개의 기본 주기를 저장했습니다 — 대상 부품 {n_t}개")


# ---- 부품 예외 주기 ----
def part_cycle_form(db: Db, part_no) -> dict:
    p = part_by_no(db, part_no) if part_no else None
    v = p.get("inspCycle") if p else None
    return {"partNo": _one_line(part_no or ""), "inspCycle": _html_num(v if truthy(v) else "")}


def save_part_cycle(db: Db, part_no, cycle, now: str | None = None) -> Built:
    """v6 inspSavePartCycle — 0 보다 큰 값이면 그 주기, 아니면 지움 ('' — 차종 기본 주기를 따름)."""
    now = now or now_iso()
    p0 = part_by_no(db, js_trim(str(part_no or "")))
    if not p0:
        return Built(error=PICK_PART)
    n = num(_html_num(cycle))
    colls = _work_copy(db)
    colls["parts"] = copy.deepcopy(db.c["parts"])
    p = colls["parts"][next(i for i, x in enumerate(db.c["parts"]) if x is p0)]
    p["inspCycle"] = n if n > 0 else ""
    _touch(p, now)
    _after_save(db, colls, db.today, now)
    lab = part_label(p)
    return Built(changes=_changed(db, colls), record=p,
                 message=f"{lab} — {js_str(n)}개월 예외 주기를 정했습니다" if n > 0 else f"{lab} — 예외 주기를 지웠습니다 (차종 기본 주기를 따름)")
