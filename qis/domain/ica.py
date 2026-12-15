"""사내 대책 — 창의 칸 · 저장 · 재대책, 유효성 검증 LOT.

v6.1 modules/defect/15d-ica.js (editIca · icaSection · icaShow · saveIca · icaRework), records/03b-verify.js
(vfLotsInit · vfLotsOut · vlotVerdict · vfLotCount · vfValidMsg · vfArchive), 03c-contain-docs.js (sdGather) 에서 옮김.
결과가 v6.1 과 같은지는 tests/test_ica_golden.py 가 확인한다.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from . import contain as K
from . import rules as R
from .defect_form import Built, _after_save, _changed, _html_date, _html_text, _select, _work_copy, choice_list, now_iso
from .js import add_days, js_trim, num, or_, truthy
from .model import Db, type_days

VF_RESULTS = ["유효", "무효(재발)"]
TEXT8 = R.ICA_KEYS
LBL8 = {"d1": "D1 팀 구성", "d2": "D2 문제 기술", "d3": "D3 임시조치 (봉쇄)", "d4": "D4 근본원인 (발생 / 유출)",
        "d5": "D5 영구대책 선정", "d6": "D6 대책 실행 및 효과 확인", "d7": "D7 재발방지 (표준화)", "d8": "D8 팀 격려 · 종결"}
LBL_SIMPLE = {"d4": "원인 (발생 · 유출)", "d5": "대책 내용", "d6": "적용일 · 효과 확인"}
DATES = ["due", "doneDate", "verifyDue", "verifyDate"]


# ---- 검증 LOT (공통 부품) ----
def _nn(v):
    return "" if v is None else v


def vlots_init(v) -> list[dict]:
    rows = v.get("vlots") if isinstance(v, dict) and isinstance(v.get("vlots"), list) and v.get("vlots") else [{}, {}, {}]
    return [{"lot": or_(r.get("lot"), ""), "date": or_(r.get("date"), ""), "insp": _nn(r.get("insp")), "ng": _nn(r.get("ng"))}
            for r in rows if isinstance(r, dict)]


def vlots_out(rows: list[dict]) -> list[dict]:
    return [r for r in rows if truthy(r.get("lot")) or truthy(r.get("date")) or truthy(r.get("insp")) or truthy(r.get("ng"))]


def vlot_verdict(r: dict) -> str:
    i, g = K.num_c(r.get("insp")), K.num_c(r.get("ng"))
    if not truthy(i) and not js_trim(K._jstr(r.get("ng")) if truthy(r.get("ng")) else ""):
        return ""
    return "불합격" if g > 0 else "합격" if i > 0 else ""


def vlot_count(rows) -> dict:
    vs = [vlot_verdict(r) for r in rows or []]
    return {"ok": vs.count("합격"), "ng": vs.count("불합격")}


def vlot_note(db: Db, rows) -> str:
    c = vlot_count(rows)
    need = num(db.settings.get("verifyLots")) or 3
    t = f"합격 {c['ok']} LOT"
    if c["ng"]:
        t += f" · 불합격 {c['ng']} LOT — 검증 결과 ‘무효(재발)’ 검토"
    if c["ok"] >= need and not c["ng"]:
        t += f" · {need} LOT 무불량 충족 — 검증일·결과 ‘유효’를 입력하면 종결됩니다"
    return t


def vf_valid_msg(rows, need) -> str:
    c = vlot_count(rows)
    if c["ng"]:
        return f"검증 LOT에 불합격 {c['ng']}건이 있어 ‘유효’로 할 수 없습니다 — ‘무효(재발)’을 검토하세요"
    if truthy(need) and c["ok"] < need:
        return f"검증 LOT 합격이 {c['ok']}개입니다 — {need}개 이상이어야 ‘유효’로 종결합니다 (설정에서 변경)"
    return ""


def vf_archive(v: dict, extra: dict, today: str) -> None:
    """재대책: 이번 검증 기록을 이력으로 옮기고 검증 칸을 비움."""
    v["verifyHist"] = list(v.get("verifyHist") or []) + [
        {"date": or_(v.get("verifyDate"), today), "result": v.get("verifyResult"), "vlots": v.get("vlots") or [], **extra, "at": today}]
    v["verifyDate"] = ""
    v["verifyResult"] = ""
    v["vlots"] = []
    v["verifyDue"] = ""


# ---- 창 ----
@dataclass
class IcaForm:
    did: str
    values: dict                      # level · due · doneDate · verifyDue · verifyDate · verifyResult · d1…d8 · docNA
    docs: dict                        # {fmea|cp|ws|insp: {st, rev, date}}
    vlots: list
    level_touched: bool
    case: dict | None = None          # RCA 로 관리하는 불량이면 그 사건 (이 창에서는 고치지 않음)
    auto: str = ""
    lists: dict = field(default_factory=dict)
    hist: list = field(default_factory=list)


def open_ica(db: Db, did: str) -> IcaForm | None:
    d = db.by_id("defects", did)
    if not d:
        return None
    c = d.get("ica") if truthy(d.get("ica")) else {}
    v = {"level": R.ica_level(db, d)}
    for k in DATES:
        v[k] = _html_date(c.get(k))
    lists = {"level": list(R.ICA_LV), "verifyResult": choice_list(VF_RESULTS, c.get("verifyResult"), blank=True)}
    v["verifyResult"] = _select(lists["verifyResult"], c.get("verifyResult"))
    for k in TEXT8:
        v[k] = _html_text(c.get(k)).replace("\r\n", "\n").replace("\r", "\n")
    v["docNA"] = _html_text(c.get("docNA"))
    sd = K.sd_of(c)
    sts = [a for a, _ in K.SD_ST]
    docs = {k: {"st": _select(sts, sd[k]["st"]), "rev": _html_text(sd[k]["rev"]), "date": _html_date(sd[k]["date"])} for k, _ in K.SD_DOCS}
    return IcaForm(did=did, values=v, docs=docs, vlots=vlots_init(c), level_touched=truthy(c.get("level")),
                   case=R.def_case(db, d), auto=R.ica_level_auto(db, d), lists=lists, hist=list(c.get("verifyHist") or []))


def shown_keys(level: str) -> list[tuple[str, str]]:
    """수준에 따라 보이는 글 칸 (v6 icaShow): 8D = 8칸, 간이 대책 = 3칸(이름 바뀜), 기록만 = 없음."""
    if level == R.ICA_NONE:
        return []
    if level == "간이 대책":
        return [(k, LBL_SIMPLE[k]) for k in TEXT8 if k in LBL_SIMPLE]
    return [(k, LBL8[k]) for k in TEXT8]


def _finish(db: Db, d: dict, now: str, msg: str) -> Built:
    d["updatedAt"] = now
    if not truthy(d.get("createdAt")):
        d["createdAt"] = now
    colls = _work_copy(db)
    colls["defects"] = [d if x.get("id") == d["id"] else x for x in colls["defects"]]
    _after_save(db, colls, db.today, now)
    d = next(x for x in colls["defects"] if x.get("id") == d["id"])
    return Built(changes=_changed(db, colls), record=d, message=msg)


def save_ica(db: Db, f: IcaForm, now: str | None = None) -> Built:
    """v6 saveIca — 저장할 묶음을 만든다 (db 는 바꾸지 않음)."""
    now = now or now_iso()
    today = db.today
    d0 = db.by_id("defects", f.did)
    if not d0:
        return Built(error="")
    old = d0.get("ica") if truthy(d0.get("ica")) else None
    docs = {k: {p: js_trim(str(or_(f.docs.get(k, {}).get(p), ""))) for p in ("st", "rev", "date")} for k, _ in K.SD_DOCS}
    c: dict = {"std": {k: True for k, _ in K.SD_DOCS if docs[k]["st"] == "완료"}, "docs": docs, "docNA": js_trim(f.values.get("docNA", ""))}
    for k in ["level", *DATES, "verifyResult", *TEXT8]:
        c[k] = js_trim(f.values.get(k, ""))
    c["vlots"] = vlots_out(f.vlots)
    if old and truthy(old.get("verifyHist")):
        c["verifyHist"] = old["verifyHist"]
    if c["verifyResult"] and not c["doneDate"]:
        return Built(error="대책 완료일을 먼저 입력하세요 — 대책을 완료한 뒤에 유효성을 검증합니다")
    if c["verifyDate"] and c["doneDate"] and c["verifyDate"] < c["doneDate"]:
        return Built(error=f"유효성 검증일이 대책 완료일 ({c['doneDate']}) 보다 빠릅니다")
    if R.vf_ok(c["verifyResult"]) and not (old and R.vf_ok(old.get("verifyResult"))):
        m = vf_valid_msg(f.vlots, 0)   # 사내 대책은 LOT 수를 요구하지 않음. 불합격 LOT 만 막음
        if m:
            return Built(error=m)
    if c["verifyResult"] and not c["verifyDate"]:
        c["verifyDate"] = today
    if c["doneDate"] and not c["verifyDue"]:
        c["verifyDue"] = add_days(c["doneDate"], num(db.settings.get("verifyDays")) or 21)
    lv = c["level"] or R.ICA_NONE
    if c["doneDate"] and lv != R.ICA_NONE and R.new_rules(d0):
        m = K.sd_valid_msg(c["docs"], c["docNA"])
        if m:
            return Built(error=f"사내 대책 완료 전에 — {m}")
    if not c["due"] and lv != R.ICA_NONE:
        inv = d0.get("inv") if truthy(d0.get("inv")) else {}
        c["due"] = add_days(or_(inv.get("verdictDate"), d0.get("date")), type_days("8D 보고서" if lv == "8D" else "간이 대책서", db.settings))
    if not f.level_touched:
        c.pop("level")
    d = copy.deepcopy(d0)
    d["ica"] = c
    msg = f"사내 대책 완료 — 유효성 검증 기한 {c['verifyDue']}" if c["doneDate"] else "사내 대책을 저장했습니다"
    return _finish(db, d, now, msg)


def can_rework(db: Db, did: str) -> bool:
    d = db.by_id("defects", did)
    c = d.get("ica") if d else None
    return truthy(c) and R.vf_ng(c.get("verifyResult"))


def rework(db: Db, did: str, now: str | None = None) -> Built:
    """v6 icaRework — 검증 무효(재발) 뒤 재대책: 검증 기록을 이력으로, 완료일을 비우고 기한을 오늘부터 다시."""
    now = now or now_iso()
    if not can_rework(db, did):
        return Built(error="")
    d = copy.deepcopy(db.by_id("defects", did))
    c = d["ica"]
    lv = R.ica_level(db, d)
    vf_archive(c, {"doneDate": or_(c.get("doneDate"), "")}, db.today)
    c["doneDate"] = ""
    c["due"] = add_days(db.today, type_days("8D 보고서" if lv == "8D" else "간이 대책서", db.settings))
    return _finish(db, d, now, f"사내 대책을 다시 시작했습니다 — 대책 기한 {c['due']}")
