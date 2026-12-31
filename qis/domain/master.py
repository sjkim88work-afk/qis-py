"""기준정보 (6단계-마1) — 협력사 · 부품 목록과 고치기. v6.1 master/20-master-data.js 의 msSupTable · msPartTable · renderMaster ·
editSup · renderContacts · newContact · addContact · setPrimary · deactivate · reactivate · removeContact · openReplace · applyReplace ·
diffContacts · saveSup · delSup · editPart · delPart, supplier/18-supplier.js exportContactsCSV, core/01-util.js ensureContacts · primaryOf ·
syncLegacy · cLabel · fmtAmt · fmtPrice, 02-server-mode.js COUNTRY · countryRegion · supCountry · supOpts, 21-bom.js bomPartUse · bomUseN 에서 옮김.

- 표: 검색 · 거르기 · 제목 줄 정렬 (v6 msSort · msClick), 칸 글 · 배지.
- 협력사 창: 칸 · 연락처 (주담당 · 해제 · 복귀 · 삭제 · 담당자 교체) · 변경 사유 · 연락처 변경 이력. 저장하면 연락처 바뀐 것을 이력에 남김 (v6 diffContacts).
- 부품 창: 품번 · 품명 · 차종 · 협력사 · 단가 (통화) · 안전특성 · 정기검사 주기.
- 삭제: 협력사 (참조하는 불량 · 부품 · NCR 의 협력사 칸을 비우고 월별 입고수량은 함께 지움) · 부품.
- 연락망 엑셀.
엑셀 가져오기 (openMasterImport · mi*) 는 master_imp.py, BOM (21-bom.js) 은 bom.py (6단계-마2).
"""
from __future__ import annotations

import copy
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from . import xlsx as X
from .collate import kcmp_key, ko_key
from .cost import fx_rate, part_krw
from .defect_form import Built, _after_save, _changed, _html_num, _work_copy, now_iso, uid
from .defect_list import won
from .js import _JS_WS, js_str, js_trim, mkey, num, or_, truthy
from .model import Db
from .progress import INSP_CO, insp_models_of, sup_name
from .sup import ms_sort

COUNTRY = {"KR": "한국", "CN": "중국", "JP": "일본", "US": "미국", "DE": "독일", "MX": "멕시코", "IN": "인도", "VN": "베트남", "CZ": "체코",
           "SK": "슬로바키아", "PL": "폴란드", "HU": "헝가리", "TR": "튀르키예", "TH": "태국", "BR": "브라질", "FR": "프랑스", "IT": "이탈리아",
           "ES": "스페인", "GB": "영국"}
ROLES = ["품질 담당", "품질 팀장", "영업 담당", "SCM · 물류", "생산/공장장", "개발 담당", "대표", "기타"]
CURS = ["KRW", "USD", "EUR", "CNY", "JPY", "MXN", "INR", "VND"]
SAFETY = ["해당없음", "안전-S", "법규-R", "중요-C"]
REGIONS = ["", "국내", "국외"]
SUP_FIELDS = ["code", "name", "short", "country", "region", "address", "items", "note"]
PART_FIELDS = ["partNo", "name", "model", "supplierId", "price", "currency", "safety", "inspCycle"]
SUP_HEAD = [("code", "코드", False), ("name", "협력사명", False), ("items", "주요 품목", False), ("nParts", "부품 수", True), ("contact", "주담당", False),
            (None, "전화", False), (None, "이메일", False)]
PART_HEAD = [("partNo", "품번", False, ""), ("name", "품명", False, ""), ("model", "차종", False, ""), ("supCode", "협력사 코드", False, ""),
             ("sup", "협력사명", False, ""), ("price", "단가", True, "원화 환산 기준으로 정렬"),
             ("bom", "BOM", False, "BOM에 들어가는 제품 수 — 누르면 BOM 구성현황에서 그 제품들을 보여줌")]
SUP_SEARCH = "검색 (코드·협력사명·약어·국가·품목·담당자)"
PART_SEARCH = "검색 (번호·품명·차종·협력사)"
LOG_EMPTY = "아직 이력이 없습니다. 연락처를 추가·수정·교체하면 자동으로 기록됩니다."
CT_EMPTY = "등록된 연락처가 없습니다."
CONTACTS_HEAD = ["협력사", "코드", "약어", "국가", "국내외", "주소", "품목", "주담당", "역할", "이름", "부서/직급", "전화", "휴대폰", "이메일", "비고", "상태",
                 "시작일", "종료일"]
_WS = re.compile("[" + _JS_WS + "]+")


def _ids(ids: Callable[[], str] | None) -> Callable[[], str]:
    return ids or uid


def _js(v) -> str:
    """String(v) — 없는 값은 빈 칸 (배열 join · esc 와 같음)."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return X.js_s(v)


def _t(v) -> str:
    """esc(v) 의 글 — 없으면 빈 칸."""
    return _js(v)


def _u(v) -> str:
    """글자 틀 `${v}` · 글 잇기 — 없는 값은 'undefined'."""
    return "undefined" if v is None else _js(v)


def _trim(v) -> str:
    return js_trim(_js(v))


# ---- 국가 · 연락처 도움 ----
def country_region(c) -> str:
    c = _trim(c).upper()
    return "" if not c else "국내" if c == "KR" else "국외"


def sup_country(sp: dict) -> str:
    c = sp.get("country") if sp else None
    if not truthy(c):
        return ""
    return f"{_t(c)}{' ' + COUNTRY[c] if c in COUNTRY else ''}"


def ensure_contacts(sp: dict, ids: Callable[[], str] | None = None) -> dict:
    """v6 ensureContacts — contacts 가 없으면 옛 칸 (contact · phone · email) 으로 한 명을 만듦 (넘긴 기록을 바꿈)."""
    if not isinstance(sp.get("contacts"), list):
        sp["contacts"] = []
        if _trim(or_(sp.get("contact"), "")) or _trim(or_(sp.get("phone"), "")) or _trim(or_(sp.get("email"), "")):
            sp["contacts"].append({"id": _ids(ids)(), "role": "품질 담당", "name": _trim(or_(sp.get("contact"), "")) or "(이름 미입력)", "dept": "",
                                   "phone": or_(sp.get("phone"), ""), "mobile": "", "email": or_(sp.get("email"), ""), "primary": True,
                                   "active": True, "since": "", "until": "", "note": ""})
    if not isinstance(sp.get("contactLog"), list):
        sp["contactLog"] = []
    return sp


def _contacts(sp: dict) -> list:
    """읽기만 할 때의 연락처 (기록을 바꾸지 않음 — 옛 칸이면 한 명을 만들어 보임)."""
    if isinstance(sp.get("contacts"), list):
        return sp["contacts"]
    return ensure_contacts(copy.deepcopy(sp), ids=lambda: "")["contacts"]


def _active(c) -> bool:
    return c.get("active") is not False


def primary_of(sp: dict):
    a = [c for c in _contacts(sp) if _active(c)]
    return next((c for c in a if truthy(c.get("primary"))), a[0] if a else None)


_UNDEF = object()      # JavaScript undefined (JSON 으로 바꾸면 칸이 사라짐) — null(None) 과 다름


def _put(o: dict, k: str, v) -> None:
    if v is _UNDEF:
        o.pop(k, None)
    else:
        o[k] = v


def sync_legacy(sp: dict) -> None:
    p = primary_of(sp)
    g = (lambda k: p[k] if k in p else _UNDEF) if p else None
    _put(sp, "contact", g("name") if p else "")
    m = g("mobile") if p else ""
    _put(sp, "phone", (m if m is not _UNDEF and truthy(m) else g("phone")) if p else "")
    _put(sp, "email", g("email") if p else "")


def c_label(c: dict) -> str:
    return f"{_u(c.get('name'))}{' (' + _t(c['role']) + ')' if truthy(c.get('role')) else ''}"


# ---- 금액 ----
def _ko_num(n, frac: int) -> str:
    """toLocaleString('ko-KR', {maximumFractionDigits}) — 천 단위 쉼표, 소수는 frac 자리까지 (반올림)."""
    q = Decimal(repr(n) if isinstance(n, float) else n).quantize(Decimal(1).scaleb(-frac), rounding=ROUND_HALF_UP)   # 가장 짧은 10진 표기로 (ICU 와 같음: 2.00005 → 2.0001)
    neg = n < 0 or (isinstance(n, float) and n == 0 and math.copysign(1, n) < 0)       # 0 으로 반올림된 음수는 '-0' (Intl 과 같음)
    i, _, f = f"{abs(q):f}".partition(".")
    f = f.rstrip("0")
    return ("-" if neg else "") + f"{int(i):,}" + (f".{f}" if f else "")


def cur_of(p) -> str:
    return or_(p.get("currency"), "KRW") if p else "KRW"


def fmt_amt(v, c) -> str:
    c = c or "KRW"
    if v == "" or v is None:
        return ""
    n = num(v)
    return won(n) + "원" if c == "KRW" else _ko_num(n, 4) + " " + X.js_s(c)


def fmt_price(p) -> str:
    return fmt_amt(p["price"], cur_of(p)) if p and p.get("price") not in ("", None) else ""


# ---- BOM 사용 (21-bom.js bomPartUse · bomUseN) ----
def _bom_use(db: Db) -> dict:
    """mkey(품번) → [들어가는 제품 (v6 Set 에 넣은 순서 — byPart 의 품번 순 · 그 품번의 줄 순), 제품 (레벨 0) 인지]."""
    m = db.memo("bom_part_use")
    if not m:
        rows = db.bom["rows"]
        by_part: dict = {}                     # v6 bomIx().byPart — 원래 품번 값 (처음 나온 순서) → 줄
        for r in rows:
            by_part.setdefault(_mapkey(r.get("partNo")), (r.get("partNo"), []))[1].append(r)
        for pn, rs in by_part.values():
            e = m.setdefault(mkey(pn), [{}, False])
            for r in rs:
                if truthy(r.get("fgNo")) and mkey(r["fgNo"]) != mkey(pn):
                    e[0].setdefault(_mapkey(r["fgNo"]), r["fgNo"])
        fg = db.bom["fg"] if isinstance(db.bom["fg"], dict) else {}
        for f in list(fg.keys()) + [r.get("fgNo") for r in rows]:
            m.setdefault(mkey(f), [{}, False])[1] = True
        m[object()] = None                     # 비어 있지 않게 (다시 만들지 않음)
    return m


def _mapkey(v):
    """JavaScript Map 의 열쇠 (1 과 '1' 은 다름)."""
    return (type(v).__name__ if not isinstance(v, bool) else "bool", v)


def bom_part_use(db: Db, p: dict) -> tuple[list, bool]:
    """(이 품번이 들어가는 제품들, 이 품번이 제품 (레벨 0) 인지)."""
    e = _bom_use(db).get(mkey(p.get("partNo")))
    return (list(e[0].values()), e[1]) if e else ([], False)


def bom_use_n(db: Db, p: dict):
    fgs, fg = bom_part_use(db, p)
    return len(fgs) + (0.5 if fg else 0)


def bom_cell(db: Db, p: dict) -> list[tuple[str, str, str]]:
    """BOM 칸 — [(배지 색, 글, 풍선 도움말)]. 없으면 [('none', '없음', …)]."""
    fgs, fg = bom_part_use(db, p)
    if not fgs and not fg:
        return [("none", "없음", "BOM 어디에도 없음")]
    out = []
    if fg:
        out.append(("inf", "제품", "BOM의 최상위 제품"))
    if fgs:
        out.append(("ok", f"{len(fgs)}개 제품", ", ".join(_js(x) for x in fgs[:12]) + (" …" if len(fgs) > 12 else "")))
    return out


def part_models(db: Db, p: dict) -> dict:
    """차종 칸 — {'text'} 하나 또는 {'co': N, 'models': [...]} (여러 차종 · C/O 면 공용)."""
    ms = insp_models_of(db, p)
    if len(ms) < 2 and p.get("model") != INSP_CO:
        return {"text": _t(or_(p.get("model"), ms[0] if ms else ""))}
    return {"co": len(ms), "models": ms}


# ---- 표 ----
def sup_hay(sp: dict) -> str:
    cs = _contacts(sp)
    parts = [sp.get("code"), sp.get("name"), sp.get("short"), sp.get("country"), COUNTRY.get(sp.get("country"), "") if isinstance(sp.get("country"), str) else "",
             sp.get("region"), sp.get("items")]
    parts += [f"{_u(c.get('name'))} {_u(c.get('email'))} {_u(c.get('phone'))} {_u(c.get('mobile'))}" for c in cs]
    return " ".join(_js(x) for x in parts).lower()


def n_parts(db: Db, sp: dict) -> int:
    return sum(1 for p in db.c["parts"] if p.get("supplierId") == sp.get("id"))


def sup_getters(db: Db) -> dict:
    return {"code": lambda x: or_(x.get("code"), ""), "name": lambda x: or_(x.get("name"), ""), "items": lambda x: or_(x.get("items"), ""),
            "nParts": lambda x: n_parts(db, x), "contact": lambda x: or_((primary_of(x) or {}).get("name"), "")}


def sup_rows(db: Db, q: str = "", k: str = "name", d: int = 1) -> list[dict]:
    q = js_trim(q or "").lower()
    L = [x for x in db.c["suppliers"] if not q or q in sup_hay(x)]
    return ms_sort(L, k, d, sup_getters(db))


def sup_count(db: Db, L: list) -> str:
    return f"{len(L)}/{len(db.c['suppliers'])}개"


def sup_empty(db: Db) -> str:
    return "검색 결과가 없습니다." if db.c["suppliers"] else "등록된 협력사가 없습니다."


def sup_cells(db: Db, sp: dict) -> dict:
    """한 줄 — {code, name, short, country (배지 글 · 도움말), items, np, primary (이름 · 역할 · 부서), more, tel, mail}."""
    p = primary_of(sp)
    n = sum(1 for c in _contacts(sp) if _active(c))
    short = sp.get("short")
    return {"id": sp.get("id"), "code": _t(sp.get("code")), "name": _t(sp.get("name")),
            "short": _t(short) if truthy(short) and short != sp.get("name") else "",
            "country": (_t(or_(sp.get("country"), "국외")), sup_country(sp)) if sp.get("region") == "국외" else None,
            "items": _t(sp.get("items")), "np": n_parts(db, sp),
            "primary": (_t(p.get("name")), _t(p.get("role")) + (" · " + _t(p["dept"]) if truthy(p.get("dept")) else "")) if p else None,
            "more": n - 1 if n > 1 else 0, "tel": _t(or_(p.get("mobile"), p.get("phone"))) if p else "", "mail": _t(p.get("email")) if p else ""}


@dataclass
class PartFilter:
    q: str = ""
    sup: str = ""
    model: str = ""
    bom: str = ""          # '' · 'y' · 'n' (BOM 이 있을 때만)
    k: str = "partNo"
    d: int = 1


def part_getters(db: Db) -> dict:
    def sup(p):
        return db.by_id("suppliers", p.get("supplierId")) if p.get("supplierId") is not None else None
    return {"partNo": lambda p: or_(p.get("partNo"), ""), "name": lambda p: or_(p.get("name"), ""),
            "model": lambda p: " ".join(insp_models_of(db, p)) or or_(p.get("model"), ""), "sup": lambda p: sup_name(db, p.get("supplierId")),
            "supCode": lambda p: or_((sup(p) or {}).get("code"), ""), "price": lambda p: "" if p.get("price") in ("", None) else part_krw(db, p),
            "bom": lambda p: bom_use_n(db, p)}


def has_bom(db: Db) -> bool:
    return bool(db.bom["rows"])


def part_rows(db: Db, f: PartFilter) -> list[dict]:
    words = [w for w in _WS.split(js_trim(f.q or "").lower()) if w]
    hb = has_bom(db)

    def ok(p):
        if f.sup and p.get("supplierId") != f.sup:
            return False
        if f.model and not (p.get("model") == f.model or f.model in insp_models_of(db, p)):
            return False
        if hb and f.bom and (f.bom == "y") != (bom_use_n(db, p) > 0):
            return False
        if words:
            sp = db.by_id("suppliers", p.get("supplierId")) or {}
            hay = " ".join(_js(x) for x in [p.get("partNo"), p.get("name"), p.get("model"), *insp_models_of(db, p),
                                                                     sup_name(db, p.get("supplierId")), or_(sp.get("code"), ""), or_(sp.get("short"), "")]).lower()
            return all(w in hay for w in words)
        return True
    return ms_sort([p for p in db.c["parts"] if ok(p)], f.k, f.d, part_getters(db))


def part_count(db: Db, L: list) -> str:
    return f"{len(L)}/{len(db.c['parts'])}개"


def part_empty(db: Db) -> str:
    return "조건에 맞는 부품이 없습니다." if db.c["parts"] else "등록된 부품이 없습니다."


def part_cells(db: Db, p: dict) -> dict:
    sp = db.by_id("suppliers", p.get("supplierId")) if p.get("supplierId") is not None else None
    sn = sup_name(db, p.get("supplierId"))
    short = (sp or {}).get("short")
    price, sub = fmt_price(p), ""
    if truthy(p.get("price")) and cur_of(p) != "KRW":
        sub = f"≈ {won(part_krw(db, p))}원" if truthy(fx_rate(db, cur_of(p))) else "환율 미설정"
    return {"id": p.get("id"), "partNo": _t(p.get("partNo")), "name": _t(p.get("name")),
            "safety": _t(p["safety"]) if truthy(p.get("safety")) and p.get("safety") != "해당없음" else "",
            "models": part_models(db, p), "supCode": _t((sp or {}).get("code")), "sup": _t(sn), "short": _t(short) if truthy(short) and short != sn else "",
            "price": price, "price_sub": sub, "bom": bom_cell(db, p) if has_bom(db) else None}


def models(db: Db) -> list[str]:
    seen: list = []
    for p in db.c["parts"]:
        for m in [p.get("model"), *insp_models_of(db, p)]:
            if truthy(m) and m not in seen:
                seen.append(m)
    return sorted(seen, key=lambda m: kcmp_key(js_str(m)))


def sup_opts(db: Db) -> list[tuple[str, str]]:
    """v6 supOpts — [(id, '이름 (코드)')] 이름 순 (빈 칸 줄은 화면이 붙임)."""
    L = sorted(db.c["suppliers"], key=lambda s: ko_key(_t(s.get("name"))))
    return [(s.get("id"), f"{_t(s.get('name'))}{' (' + _t(s['code']) + ')' if truthy(s.get('code')) else ''}") for s in L]


# ---- 협력사 창 (v6 editSup …) ----
@dataclass
class SupForm:
    sid: str | None
    vals: dict
    contacts: list
    orig: list
    events: list = field(default_factory=list)
    show_inactive: bool = False
    region_touched: bool = False
    title: str = ""
    log: list = field(default_factory=list)       # [(적용일, 내용, 사유, 기록 시각)]


def _loc(ts) -> str:
    from .dash_report import loc
    return loc(ts)


def new_contact(today: str, ids, **o) -> dict:
    c = {"id": ids(), "role": "품질 담당", "name": "", "dept": "", "phone": "", "mobile": "", "email": "", "primary": False, "active": True,
         "since": today, "until": "", "note": ""}
    c.update(o)
    return c


def open_sup(db: Db, sid: str | None = None, ids: Callable[[], str] | None = None) -> SupForm | None:
    ids = _ids(ids)
    if sid:
        sp0 = db.by_id("suppliers", sid)
        if not sp0:
            return None
        sp = ensure_contacts(copy.deepcopy(sp0), ids)
    else:
        sp = {"contacts": [], "contactLog": []}
    vals = {k: _t(sp.get(k)) for k in SUP_FIELDS}
    vals["region"] = _t(or_(sp.get("region"), country_region(sp.get("country"))))
    vals["chgReason"] = ""
    log = sorted((x for x in sp["contactLog"] if isinstance(x, dict)), key=lambda x: ko_root(or_(x.get("ts"), x.get("at"), "")), reverse=True)
    f = SupForm(sid=sid, vals=vals, contacts=copy.deepcopy(sp["contacts"]), orig=copy.deepcopy(sp["contacts"]),
                title=f"협력사 수정 — {_u(sp.get('name'))}" if sid else "협력사 추가",
                log=[(_t(x.get("at")), _t(x.get("text")), _t(x.get("reason")), _t(_loc(x.get("ts")))) for x in log])
    if not sid and not f.contacts:
        add_contact(db, f, ids)
    return f


def ko_root(v):
    from .collate import root_key
    return root_key(X.js_s(v))


def contact_view(f: SupForm) -> dict:
    """연락처 표 — {'active': [(i, c)], 'inactive': [(i, c)], 'show': bool}."""
    act = [(i, c) for i, c in enumerate(f.contacts) if _active(c)]
    ina = [(i, c) for i, c in enumerate(f.contacts) if not _active(c)]
    return {"active": act, "inactive": ina, "show": f.show_inactive}


def add_contact(db: Db, f: SupForm, ids: Callable[[], str] | None = None) -> int:
    first = not any(_active(c) for c in f.contacts)
    f.contacts.append(new_contact(db.today, _ids(ids), primary=first))
    return len(f.contacts) - 1


def set_primary(f: SupForm, i: int) -> None:
    for k, c in enumerate(f.contacts):
        c["primary"] = k == i


def deactivate_ask(f: SupForm, i: int) -> dict:
    c = f.contacts[i]
    return {"title": f"{_u(c.get('name')) if truthy(c.get('name')) else '이 담당자'}를 담당 해제할까요?",
            "msg": "퇴사·업무 변경 등으로 더 이상 담당하지 않을 때 사용합니다. 연락처는 ‘이전 담당자’로 보존되고 이력에 기록됩니다.", "ok": "담당 해제"}


def deactivate(db: Db, f: SupForm, i: int) -> None:
    c = f.contacts[i]
    c["active"] = False
    c["until"] = db.today
    if truthy(c.get("primary")):
        c["primary"] = False
        n = next((x for x in f.contacts if _active(x)), None)
        if n:
            n["primary"] = True


def reactivate(f: SupForm, i: int) -> None:
    c = f.contacts[i]
    c["active"] = True
    c["until"] = ""
    if not any(_active(x) and truthy(x.get("primary")) for x in f.contacts):
        c["primary"] = True


def remove_ask(f: SupForm, i: int) -> dict | None:
    """삭제 물음 (이름이 없으면 묻지 않음)."""
    c = f.contacts[i]
    if not truthy(c.get("name")):
        return None
    return {"title": f"연락처 '{_u(c.get('name'))}'을(를) 삭제할까요?",
            "msg": "잘못 입력한 경우에만 삭제하세요. 퇴사·교체는 ‘해제’ 또는 ‘담당자 교체’를 쓰면 이전 연락처가 보존됩니다.",
            "note": "삭제 기록은 변경 이력에 남습니다. 저장해야 반영됩니다.", "ok": "확인"}


def remove_contact(f: SupForm, i: int) -> None:
    c = f.contacts.pop(i)
    if truthy(c.get("primary")):
        n = next((x for x in f.contacts if _active(x)), None)
        if n:
            n["primary"] = True


REPLACE_NONE = "교체할 기존 담당자가 없습니다. ‘+ 연락처 추가’를 사용하세요"


def replace_choices(f: SupForm) -> tuple[list[tuple[int, str]], int | None]:
    """담당자 교체의 '기존 담당자' — ([(번호, 글)], 처음 고른 번호). 없으면 ([], None)."""
    act = [(i, c) for i, c in enumerate(f.contacts) if _active(c) and truthy(c.get("name"))]
    if not act:
        return [], None
    pi = next((i for i, c in act if truthy(c.get("primary"))), act[0][0])
    return [(i, c_label(c) + (" ★" if truthy(c.get("primary")) else "")) for i, c in act], pi


def apply_replace(db: Db, f: SupForm, old_i: int, name: str, date: str = "", dept: str = "", phone: str = "", mobile: str = "", email: str = "",
                  keep: bool = False, ids: Callable[[], str] | None = None) -> tuple[str, str]:
    """(오류, 안내) — 오류가 있으면 바꾸지 않음."""
    old = f.contacts[old_i]
    name = js_trim(name or "")
    date = date or db.today
    if not name:
        return "새 담당자 이름을 입력하세요", ""
    nc = new_contact(db.today, _ids(ids), name=name, dept=js_trim(dept or ""), phone=js_trim(phone or ""), mobile=js_trim(mobile or ""),
                     email=js_trim(email or ""), since=date)
    for k in ("role", "primary"):                  # v6 newContact({role: old.role, primary: old.primary}) — 없는 칸이면 undefined (저장 때 사라짐)
        _put(nc, k, old[k] if k in old else _UNDEF)
    if not keep:
        old["active"] = False
        old["until"] = date
    else:
        old["role"] = "기타"
    old["primary"] = False
    f.contacts.append(nc)
    role = old.get("role") if truthy(old.get("role")) and not keep else nc.get("role")
    on = _u(old.get("name"))
    text = f"[교체] {_u(role)}: {on} → {name}" + (" (주담당)" if truthy(nc.get("primary")) else "") + (f" / {on}는 연락처 유지" if keep else "")
    f.events.append({"at": date, "text": text, "ids": [old.get("id"), nc.get("id")]})
    return "", f"{_u(old.get('name'))} → {name} 교체 적용 (저장해야 반영)"


C_FIELDS = [("role", "역할"), ("name", "이름"), ("dept", "부서/직급"), ("phone", "전화"), ("mobile", "휴대폰"), ("email", "이메일"), ("note", "비고")]


def _cv(c, k):
    return or_(c.get(k), "")


def diff_contacts(today: str, old_l: list, new_l: list, events: list) -> list[dict]:
    out = [{"at": e["at"], "text": e["text"]} for e in events]
    skip = {i for e in events for i in e["ids"]}
    om = {c.get("id"): c for c in old_l}
    nm = {c.get("id"): c for c in new_l}
    for c in new_l:
        if c.get("id") in skip:
            continue
        o = om.get(c.get("id"))
        if o is None:
            tel = or_(c.get("mobile"), c.get("phone"))
            out.append({"at": or_(c.get("since"), today), "text": f"[추가] {c_label(c)}{' — 주담당' if truthy(c.get('primary')) else ''}"
                                                                 f"{' · ' + _u(tel) if truthy(c.get('phone')) or truthy(c.get('mobile')) else ''}"
                                                                 f"{' · ' + _u(c.get('email')) if truthy(c.get('email')) else ''}"})
            continue
        ch = [f"{lab} {_u(or_(o.get(k), '(없음)'))} → {_u(or_(c.get(k), '(없음)'))}" for k, lab in C_FIELDS if _cv(o, k) != _cv(c, k)]
        if ch:
            out.append({"at": today, "text": f"[수정] {_u(o.get('name'))}: {', '.join(ch)}"})
        if _active(o) and not _active(c):
            out.append({"at": or_(c.get("until"), today), "text": f"[담당 해제] {c_label(c)}"})
        if not _active(o) and _active(c):
            out.append({"at": today, "text": f"[복귀] {c_label(c)}"})
    for o in old_l:
        if o.get("id") not in nm and o.get("id") not in skip:
            tel = or_(o.get("mobile"), o.get("phone"))
            out.append({"at": today, "text": f"[삭제] {c_label(o)}{' · ' + _u(tel) if truthy(tel) else ''}"})
    op = next((c for c in old_l if truthy(c.get("primary")) and _active(c)), None)
    np_ = next((c for c in new_l if truthy(c.get("primary")) and _active(c)), None)
    if (or_((op or {}).get("id"), "") != or_((np_ or {}).get("id"), "") and not (np_ and np_.get("id") not in om)
            and not any((np_ or {}).get("id") in e["ids"] for e in events)):
        out.append({"at": today, "text": f"[주담당 변경] {_u(op.get('name')) if op else '(없음)'} → {_u(np_.get('name')) if np_ else '(없음)'}"})
    return out


_CODE_NAME = re.compile(r"^\[?([A-Za-z0-9-]{2,})\]?[" + _JS_WS + r"]*[:：][" + _JS_WS + r"]*(.+)\Z", re.DOTALL)


def code_name_warn(db: Db, code: str, name: str, sid=None) -> str:
    """코드 칸이 비었고 이름이 'ABC-1: 이름' 꼴이면 알림 (v6 은 다음에 열 때 읽기 정리 (migrate) 에서 코드와 이름으로 나누거나,
    같은 코드의 협력사가 있으면 그 협력사로 합침 — 이 프로그램은 저장 내용은 v6 과 같게 두고 알리기만 함)."""
    m = _CODE_NAME.match(js_trim(name or "")) if not code else None
    if not m:
        return ""
    real = next((x for x in db.c["suppliers"] if x.get("id") != sid and truthy(x.get("code")) and X.js_s(x["code"]) == m[1]), None)
    if real:
        return (f"이름이 '코드: 이름' 꼴입니다 (코드 {m[1]}) — 같은 코드의 협력사 '{_u(real.get('name'))}' 가 있어 v6 은 다음에 열 때 이 협력사를 "
                "그 협력사로 합칩니다. 다른 협력사라면 이름을 고치세요")
    return f"이름이 '코드: 이름' 꼴입니다 — v6 은 다음에 열 때 코드 '{m[1]}' 와 이름 '{js_trim(m[2])}' 로 나눕니다. 코드 칸에 코드를 넣고 이름만 남기세요"


def save_sup(db: Db, f: SupForm, now: str | None = None, ids: Callable[[], str] | None = None, new_id: str | None = None) -> Built:
    """v6 saveSup — 칸 값 (앞뒤 공백 뺌) · 연락처 · 이력. 오류는 Built.error. new_id: 새 협력사의 id (다시 저장할 때 같은 것으로)."""
    now, ids = now or now_iso(), _ids(ids)
    o = {k: js_trim(f.vals.get(k) or "") for k in SUP_FIELDS + ["chgReason"]}
    if not o["name"]:
        return Built(error="협력사명을 입력하세요")
    o["country"] = js_trim(o["country"]).upper()
    if not o["region"]:
        o["region"] = country_region(o["country"])
    if any(x.get("name") == o["name"] and x.get("id") != f.sid for x in db.c["suppliers"]):
        return Built(error="같은 이름의 협력사가 이미 있습니다")
    if any(not js_trim(c.get("name") or "") and (truthy(c.get("phone")) or truthy(c.get("mobile")) or truthy(c.get("email"))) for c in f.contacts):
        return Built(error="이름이 없는 연락처가 있습니다")
    lst = [{**c, "name": js_trim(c.get("name") or "")} for c in f.contacts if js_trim(c.get("name") or "")]
    if any(_active(c) for c in lst) and not any(_active(c) and truthy(c.get("primary")) for c in lst):
        next(c for c in lst if _active(c))["primary"] = True
    reason = js_trim(o.pop("chgReason") or "")
    colls = _work_copy(db)
    colls["suppliers"] = copy.deepcopy(db.c["suppliers"])
    if f.sid:
        sp = next((x for x in colls["suppliers"] if x.get("id") == f.sid), None)
        if sp is None:
            return Built(error="협력사를 찾을 수 없습니다 (다른 곳에서 삭제됨)")
        ensure_contacts(sp, lambda: "")          # 열 때 만든 연락처를 lst 로 덮으므로 번호는 쓰이지 않음
        sp.update(o)
    else:
        sp = {"id": new_id or ids(), **o, "contactLog": []}
        colls["suppliers"].append(sp)
    entries = diff_contacts(db.today, f.orig if f.sid else [], lst, f.events)
    sp["contacts"] = lst
    ensure_contacts(sp)
    for e in entries:
        sp["contactLog"].append({"id": ids(), "at": e["at"], "ts": now, "text": e["text"], "reason": reason})
    sync_legacy(sp)
    _touch(sp, now)
    _after_save(db, colls, db.today, now)
    return Built(changes=_changed(db, colls), record=sp, message=f"저장됨 · 연락처 이력 {len(entries)}건 기록" if entries else "",
                 offer=code_name_warn(db, o["code"], o["name"], f.sid))


# ---- 협력사 삭제 (v6 delSup) ----
def del_sup_ask(db: Db, sid: str) -> dict | None:
    sp = db.by_id("suppliers", sid)
    if not sp:
        return None
    nd = sum(1 for d in db.defects if d.get("supplierId") == sid)
    np_ = sum(1 for p in db.c["parts"] if p.get("supplierId") == sid)
    nn = sum(1 for n in db.c["ncrs"] if n.get("supplierId") == sid)
    nr = sum(1 for r in db.c["receipts"] if r.get("supplierId") == sid)
    na = sum(1 for a in db.c.get("saudits", []) if a.get("supplierId") == sid)      # 협력사 심사 — 이름은 심사 기록에 남음
    nk = sum(1 for a in db.c.get("sapicks", []) if a.get("supplierId") == sid)      # 점검 대상 선정 — 마찬가지
    used = nd + np_ + nn + nr + na + nk
    items = ([x for x in (nd and f"불량 기록 {nd}건", np_ and f"부품 {np_}개", nn and f"NCR {nn}건", nr and f"월별 입고수량 {nr}건 (함께 삭제)",
                         na and f"협력사 심사 {na}건 (협력사 이름은 남음)",
                         nk and f"점검 대상 선정 {nk}건 (협력사 이름은 남음)") if x]
             if used else [f"{_t(sp.get('name'))} {_t(sp.get('code'))} · {_t(sp.get('items'))}"])
    return {"title": f"협력사 '{_u(sp.get('name'))}'을(를) 삭제할까요?",
            "msg": "이 협력사를 참조하는 기록이 있습니다. 삭제하면 아래 기록의 협력사 칸이 비워집니다." if used else "", "items": items,
            "note": "삭제 후 10초 안에 되돌릴 수 있습니다.", "ok": "확인"}


def _touch(x: dict, now: str) -> None:
    x["updatedAt"] = now
    if not truthy(x.get("createdAt")):
        x["createdAt"] = now


def del_sup(db: Db, sid: str, now: str | None = None) -> tuple[list, list, list, list, str]:
    """v6 delSup — (먼저 저장할 묶음, 그 묶음에서 꼭 저장돼야 하는 기록 (coll, id), 월별 입고수량 지우기, 협력사 지우기, 안내).
    차례대로 저장: 이 협력사를 참조하는 불량 · 부품 · NCR 의 협력사 칸을 비움 → 월별 입고수량을 지움 → 협력사를 지움.
    v6 은 한 번에 저장 — 여기서는 참조를 비우는 것이 모두 저장된 뒤에만 지움 (참조가 남은 채 협력사만 없어지지 않게)."""
    now = now or now_iso()
    sp = db.by_id("suppliers", sid)
    if not sp:
        return [], [], [], [], ""
    colls = _work_copy(db)
    mains = []
    for coll in ("defects", "parts", "ncrs", "saudits", "sapicks"):
        if coll not in ("defects", "ncrs"):
            colls[coll] = copy.deepcopy(db.c.get(coll, []))
        for r in colls[coll]:
            if r.get("supplierId") == sid:
                r["supplierId"] = ""
                _touch(r, now)
                mains.append((coll, r.get("id")))
    _after_save(db, colls, db.today, now)
    first = _changed(db, colls) if mains else []
    rcv = [("receipts", r.get("id"), None) for r in db.c["receipts"] if r.get("supplierId") == sid]
    return first, mains, rcv, [("suppliers", sid, None)], f"협력사 '{_u(sp.get('name'))}'을(를) 삭제했습니다"


# ---- 부품 창 (v6 editPart) ----
@dataclass
class PartForm:
    pid: str | None
    vals: dict
    title: str = ""


def open_part(db: Db, pid: str | None = None) -> PartForm | None:
    p = db.by_id("parts", pid) if pid else {}
    if pid and not p:
        return None
    vals = {k: _t(p.get(k)) for k in ("partNo", "name", "model")}
    sid = p.get("supplierId")
    vals["supplierId"] = sid if sid is not None and any(s.get("id") == sid for s in db.c["suppliers"]) else ""
    vals["price"] = _html_num(p.get("price"))
    vals["currency"] = cur_of(p) if cur_of(p) in CURS else "KRW"
    sf = or_(p.get("safety"), "해당없음")
    vals["safety"] = _t(sf)
    vals["inspCycle"] = _html_num(or_(p.get("inspCycle"), ""))
    return PartForm(pid=pid, vals=vals, title="부품 수정" if pid else "부품 추가")


def safety_opts(f: PartForm) -> list[str]:
    v = f.vals.get("safety")
    return SAFETY + ([v] if v and v not in SAFETY else [])


def part_fx_hint(db: Db, cur: str, price: str) -> str:
    if cur == "KRW" or price == "":
        return ""
    r = fx_rate(db, cur)
    return f"≈ {won(num(price) * r)}원 (1 {cur} = {_ko_num(r, 3)}원)" if truthy(r) else f"{cur} 환율 미설정 — 설정에서 입력"


# 품번 글자로 부품과 이어지는 기록의 칸 (RCA 는 부품 id 로 이어져 바꿀 것이 없음)
PART_REFS = {"defects": ("partNo", "fgNo"), "ncrs": ("partNo",), "receipts": ("partNo",), "issues": ("partNo",), "qrqcs": ("partNo",),
             "inspections": ("partNo",), "saudits": ("partNo",)}
REF_KO = {"defects": "불량", "ncrs": "NCR", "receipts": "입고 내역", "issues": "이슈", "qrqcs": "신속대응", "inspections": "정기검사",
          "saudits": "협력사 심사"}


def _ref_hit(v, old: str) -> bool:
    return isinstance(v, str) and js_trim(v) == old


def _bom_renamed(db: Db, old: str, new: str) -> dict | None:
    """BOM 의 옛 품번을 새 품번으로 바꾼 것. 바꿀 줄이 없거나, BOM 에 새 품번이 이미 있으면 (BOM 을 먼저 새로 올린 경우 — 구성이 겹침) None."""
    o, n = mkey(old), mkey(new)
    fg = db.bom.get("fg") if isinstance(db.bom.get("fg"), dict) else {}
    have = {mkey(k) for k in fg} | {mkey(r.get(k)) for r in db.bom["rows"] for k in ("fgNo", "partNo", "parentNo")}
    if not o or o not in have or (n != o and n in have):
        return None
    out = copy.deepcopy(db.bom)
    if fg:
        out["fg"] = {(new if mkey(k) == o else k): v for k, v in out["fg"].items()}
    for r in out["rows"]:
        for k in ("fgNo", "partNo", "parentNo"):
            if truthy(r.get(k)) and mkey(r[k]) == o:
                r[k] = new
    return out


def renamed(db: Db, f: PartForm) -> tuple[str, str] | None:
    """부품 창에서 품번을 고쳤으면 (옛 품번, 새 품번)."""
    p = db.by_id("parts", f.pid) if f.pid else None
    old, new = js_trim(js_str(p.get("partNo"))) if p and truthy(p.get("partNo")) else "", js_trim(f.vals.get("partNo") or "")
    return (old, new) if old and new and old != new else None


def part_refs(db: Db, old: str, new: str) -> dict:
    """옛 품번으로 남을 기록 {종류: [id]} — 'doc' 은 BOM."""
    out = {}
    for coll, keys in PART_REFS.items():
        ids = [x.get("id") for x in db.c.get(coll, []) if any(_ref_hit(x.get(k), old) for k in keys)]
        if ids:
            out[coll] = ids
    if _bom_renamed(db, old, new) is not None:
        out["doc"] = ["bom"]
    return out


def move_ask(old: str, new: str, refs: dict) -> dict:
    """품번을 고칠 때의 물음 — 이어진 기록도 새 품번으로 바꿀지."""
    n = [f"{REF_KO[k]} {len(v)}건" for k, v in refs.items() if k in REF_KO] + (["BOM"] if "doc" in refs else [])
    return {"title": "이어진 기록의 품번도 바꿀까요?",
            "body": f"{old} → {new}\n옛 품번으로 저장된 기록: {' · '.join(n)}\n\n"
                    "함께 바꾸면 검사 이력과 불량 이력이 새 품번으로 이어집니다.\n부품만 바꾸면 이 기록은 옛 품번에 남습니다.",
            "all": "함께 바꾸기", "one": "부품만 바꾸기"}


def save_part(db: Db, f: PartForm, now: str | None = None, ids: Callable[[], str] | None = None, move: bool = False,
              new_id: str | None = None) -> Built:
    """v6 editPart 저장 — 오류는 Built.error, 환율이 없을 때의 알림은 Built.offer.
    move: 품번을 고쳤을 때 옛 품번으로 저장된 기록도 새 품번으로 바꿈 (v6.1 에는 없음 — 기록이 옛 품번에 남아 이력이 끊김). new_id: 새 부품의 id."""
    now, ids = now or now_iso(), _ids(ids)
    o = {k: js_trim(f.vals.get(k) or "") for k in PART_FIELDS}
    o["price"] = _html_num(f.vals.get("price") or "")            # 숫자 칸: 숫자 모양이 아니면 빈 값 (브라우저가 그렇게 바꾼 뒤 gather 가 앞뒤 공백을 뺌)
    o["inspCycle"] = _html_num(f.vals.get("inspCycle") or "")
    if not o["partNo"]:
        return Built(error="품번을 입력하세요")
    warn = ""
    if o["currency"] != "KRW" and o["price"] != "" and not truthy(fx_rate(db, o["currency"])):
        warn = f"{o['currency']} 환율이 설정에 없습니다 — 설정 → 불량 관리 → 환율에서 넣으면 비용이 원화로 계산됩니다"
    if any(x.get("partNo") == o["partNo"] and x.get("id") != f.pid for x in db.c["parts"]):
        return Built(error="같은 품번이 이미 있습니다", offer=warn)
    o["price"] = "" if o["price"] == "" else num(o["price"])
    o["inspCycle"] = num(o["inspCycle"]) if num(o["inspCycle"]) > 0 else ""
    if o["currency"] == "KRW":
        del o["currency"]
    ren = renamed(db, f) if move else None
    colls = _work_copy(db)
    colls["parts"] = copy.deepcopy(db.c["parts"])
    if ren:
        for coll, keys in PART_REFS.items():
            colls[coll] = [{**x, **{k: ren[1] for k in keys if _ref_hit(x.get(k), ren[0])}} for x in colls.get(coll, [])]
    if f.pid:
        r = next((x for x in colls["parts"] if x.get("id") == f.pid), None)
        if r is None:
            return Built(error="부품을 찾을 수 없습니다 (다른 곳에서 삭제됨)", offer=warn)
        r.pop("currency", None)
        r.update(o)
    else:
        r = {"id": new_id or ids(), **o}
        colls["parts"].append(r)
    _touch(r, now)
    _after_save(db, colls, db.today, now)
    changes = _changed(db, colls)
    bom = _bom_renamed(db, *ren) if ren else None
    if bom is not None:
        changes.append(("doc", "bom", bom))
    return Built(changes=changes, record=r, offer=warn)


def del_part_ask(db: Db, pid: str) -> dict | None:
    p = db.by_id("parts", pid)
    if not p:
        return None
    nd = sum(1 for d in db.defects if d.get("partNo") == p.get("partNo"))
    return {"title": "부품을 삭제할까요?", "msg": "",
            "items": [f"{_t(p.get('partNo'))} {_t(p.get('name'))}",
                      f"{_t(p.get('model'))} · {_t(sup_name(db, p.get('supplierId')))}{' · ' + fmt_price(p) if truthy(p.get('price')) else ''}"],
            "note": (f"이 품번의 불량 기록 {nd}건은 그대로 유지됩니다. 삭제 후 10초 안에 되돌릴 수 있습니다." if nd else "삭제 후 10초 안에 되돌릴 수 있습니다."),
            "ok": "확인"}


def del_part(db: Db, pid: str, now: str | None = None) -> tuple[list, str]:
    """v6 delPart — 부품을 지움 (같은 품번의 불량 기록은 그대로)."""
    now = now or now_iso()
    p = db.by_id("parts", pid)
    if not p:
        return [], ""
    colls = _work_copy(db)
    colls["parts"] = [x for x in db.c["parts"] if x.get("id") != pid]
    _after_save(db, colls, db.today, now)
    return _changed(db, colls) + [("parts", pid, None)], f"부품 {_u(p.get('partNo'))}을(를) 삭제했습니다"


# ---- 연락망 엑셀 (v6 exportContactsCSV) ----
def export_contacts(db: Db) -> tuple[str, bytes]:
    rows = [list(CONTACTS_HEAD)]
    for sp in sorted(db.c["suppliers"], key=lambda s: ko_key(_t(s.get("name")))):
        for c in _contacts(sp):
            rows.append([sp.get("name"), sp.get("code"), or_(sp.get("short"), ""), or_(sp.get("country"), ""), or_(sp.get("region"), ""),
                         or_(sp.get("address"), ""), sp.get("items"), "★" if truthy(c.get("primary")) and _active(c) else "", c.get("role"), c.get("name"),
                         c.get("dept"), c.get("phone"), c.get("mobile"), c.get("email"), c.get("note"), "종료" if c.get("active") is False else "재직",
                         c.get("since"), c.get("until")])
    return X.download_xlsx(f"협력사_연락망_{db.today}.csv", rows)

