"""기준정보 엑셀 가져오기 (6단계-마2) — 협력사 · 부품. v6.1 master/20-master-data.js 의 MIMP · miAutoMap · miSet · miSafety · miCur · miPrice ·
miCountry · miRegion · mkey · mname · mnear · miDiff · miData · miRender · miCell · miTable · miOff · miOffAll · miApply · importContact ·
miTemplate, core/01-util.js roleOfDept 에서 옮김.

흐름 (v6 과 같음): 파일 (.xlsx · .csv) 또는 붙여넣기 → 처음 15줄 중 열을 가장 많이 알아본 줄이 제목행 → 열 자동 연결 (틀린 열만 바꿈) →
미리보기 (상태: 신규 · 갱신 · 같음 · 비슷함, 바뀌는 칸, 비슷한 기존 항목, 체크를 빼면 제외) → '등록' 한 번.
- 같은 번호 판단은 대소문자 · 공백 · 하이픈 · 밑줄 · 점 차이를 무시 (mkey). 이름은 NFKC · 대문자 · 공백 하나 (mname).
- 빈 칸은 기존 값을 그대로 둠. 협력사의 담당자가 바뀌면 연락처 이력에 남김 (importContact — 사유 '엑셀 일괄 등록').
- 부품의 협력사가 기준정보에 없으면 새로 만듦. 단가에 붙은 통화 기호 · 코드를 알아봄 (통화 열이 먼저, 없으면 원화).
읽기 (파일 · 붙여넣기) 는 qis/domain/xlsx.py (상한 · 손상 안내 — 못 읽으면 아무것도 쓰지 않음).
"""
from __future__ import annotations

import copy
import math
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field

from . import xlsx as X
from .cost import fx_rate
from .defect_form import Built, _after_save, _changed, _work_copy, now_iso, uid
from .js import _JS_WS, js_trim, mkey, number, truthy
from .master import (COUNTRY, CURS, SAFETY, _active, _js, _u, c_label, country_region, cur_of, ensure_contacts, fmt_amt,
                     primary_of, sync_legacy)
from .model import Db
from .progress import sup_name
from .rcv import sup_split

_S = "[" + _JS_WS + "]"
_WS = re.compile(_S + "+")

# ---- 열 정의 (v6 MIMP) ----
SUP_F = [("code", "협력사 코드", False), ("name", "협력사명 (거래처명)", True), ("short", "약어", False), ("country", "국가", False),
         ("region", "국내 · 국외", False), ("address", "주소", False), ("items", "주요 품목", False), ("dept", "담당자 부서", False),
         ("contact", "담당자", False), ("phone", "담당자 전화", False), ("email", "이메일", False)]
PART_F = [("partNo", "품번", True), ("name", "품명", False), ("model", "차종", False), ("supCode", "협력사 코드", False), ("sup", "협력사명", False),
          ("price", "단가", False), ("cur", "통화 (KRW · USD · EUR …)", False), ("safety", "안전특성 (S · R · C)", False),
          ("proc", "조달구분 (구매 · 생산)", False)]


def _rx(p: str, flags: int = 0):
    return re.compile(p, flags)


SUP_T = [("email", _rx(r"메일|mail")),
         ("phone", _rx(r"연락처|전화|휴대|핸드폰|phone|tel|mobile")),
         ("country", _rx(r"국가|country|nation")),
         ("region", _rx(r"국내외|내외자|domestic|overseas|^국내\Z|^구분\Z")),
         ("short", _rx(r"약어|약칭|abbr|short|alias")),
         ("address", _rx(r"주소|address|소재지")),
         ("dept", _rx(r"부서|dept|department|소속")),
         ("code", _rx(r"코드|code|업체번호|거래처번호|vendorno|사업자")),
         ("contact", _rx(r"담당|성명|이름|contact|^name\Z")),
         ("name", _rx(r"협력사|업체|거래처|공급사|vendor|supplier|회사|상호")),
         ("items", _rx(r"품목|item|취급|주요"))]
PART_T = [("proc", _rx(r"조달|구매구분|procure|makebuy|자작")),
          ("cur", _rx(r"통화|화폐|currency|^curr?\Z|^cur\.?\Z")),
          ("price", _rx(r"단가|price|cost|가격")),
          ("safety", _rx(r"특별특성|안전특성|특성|safety|cc/sc|중요")),
          ("model", _rx(r"차종|model|vehicle|car|프로젝트|project")),
          ("supCode", _rx(r"(협력사|업체|거래처|공급사|vendor|supplier|maker).*(코드|code|번호|no)", re.DOTALL)),
          ("sup", _rx(r"협력사|업체|거래처|공급사|vendor|supplier|maker|제조사")),
          ("name", _rx(r"품명|부품명|품목명|자재명|description|partname|itemname|^name\Z")),
          ("partNo", _rx(r"품번|부품번호|품목코드|자재코드|partno|itemcode|^code\Z|^part\Z"))]

SUP_HELP = ("필수 열: 협력사명(거래처명) / 선택 열: 코드 · 약어 · 국가 · 국내외 · 주소 · 주요 품목 · 담당자 부서 · 담당자 · 전화 · 이메일. "
            "ERP 거래처 목록을 그대로 올리면 됩니다. 같은 코드(코드가 없으면 같은 이름)가 있으면 그 협력사를 갱신하고, 담당자가 바뀌면 연락처 이력에 남깁니다.")
PART_HELP = ("필수 열: 품번 / 선택 열: 품명 · 차종 · 협력사 코드 · 협력사명 · 단가 · 통화 · 안전특성 · 조달구분. 통화 열이 없어도 단가에 USD 12.5 · $12.5 · €8 · "
             "35元처럼 적혀 있으면 통화를 알아봅니다 (없으면 원화). 같은 품번이 있으면 갱신합니다. 협력사가 기준정보에 없으면 새로 만듭니다. "
             "MES · ERP의 품목 목록이나 BOM 엑셀을 그대로 올려도 됩니다.")
MIMP = {"sup": {"title": "협력사 가져오기", "key": "name", "F": SUP_F, "T": SUP_T, "help": SUP_HELP},
        "part": {"title": "부품 가져오기", "key": "partNo", "F": PART_F, "T": PART_T, "help": PART_HELP}}
HELP_TOP = "엑셀(.xlsx) · CSV 파일을 올리거나, 엑셀에서 범위를 복사해 붙여넣으세요. 제목행과 열은 자동으로 찾고, 틀린 열만 바꾸면 됩니다."
PASTE_PH = "또는 엑셀에서 복사한 범위를 여기에 붙여넣기 (Ctrl+V) — 제목행 포함"
FEW = "제목행과 데이터가 있는 범위를 넣으세요."
NOTHING = "등록할 내용이 없습니다 — 파일을 고르거나 붙여넣고 열 연결을 확인하세요"
FOOT = "갱신: 기존 → 새 값으로 바뀌는 칸 · 같음: 이미 같은 내용(그대로 둠) · 같은 번호 판단은 대소문자 · 공백 · 하이픈 차이를 무시합니다."
OFF_NOTE = "체크를 뺀 줄은 등록하지 않습니다"
BUY_LABEL = "조달구분이 구매인 품목만 등록 (생산 · 반제품 · 완제품은 건너뜀)"
MI_LBL = {"sup": {"code": "코드", "name": "협력사명", "short": "약어", "country": "국가", "region": "국내 · 국외", "address": "주소", "items": "주요 품목",
                  "contact": "담당자", "phone": "전화", "email": "이메일"},
          "part": {"name": "품명", "model": "차종", "sup": "협력사", "price": "단가", "safety": "안전특성"}}
MI_ST = {"신규": "ok", "갱신": "inf", "같음": "mut", "비슷함": "warn"}
SHOW_MAX = 400


def _label(kind: str, f: str) -> str:
    return next(lab for k, lab, _ in MIMP[kind]["F"] if k == f)


def short_label(lab: str) -> str:
    """제목 칸 · 양식 — ' (…)' 를 뺀 이름 (v6 l.replace(/ \\(.*\\)/, ''))."""
    return re.sub(r" \(.*\)", "", lab, count=1)


def _cell(c) -> str:
    return js_trim(_js(c))


def _low_nows(c) -> str:
    return _WS.sub("", _js(c)).lower()


def auto_map(kind: str, h: list) -> dict:
    """v6 miAutoMap — 열쇠마다 아직 쓰지 않은 첫 열."""
    m, used = {}, set()
    for k, t in MIMP[kind]["T"]:
        for i in range(len(h)):
            if i in used:
                continue
            if t.search(_low_nows(h[i])):
                m[k] = i
                used.add(i)
                break
    return m


# ---- 같은 번호 · 이름 ----
def mk(v) -> str:
    """v6 mkey (String(v ?? '') — 숫자 1 은 '1')."""
    return mkey(_js(v))


def mname(v) -> str:
    return js_trim(_WS.sub(" ", unicodedata.normalize("NFKC", _js(v)).upper()))


def _u16(s: str) -> list[int]:
    b = s.encode("utf-16-le", "surrogatepass")
    return [b[i] | (b[i + 1] << 8) for i in range(0, len(b), 2)]


def mnear(a, b) -> bool:
    """품번이 비슷한지 — 길이가 같고 앞 5자리가 같으며 다른 글자가 2개 이하 (BE100 ↔ BE110)."""
    a, b = _u16(mk(a)), _u16(mk(b))
    if not a or not b or a == b or len(a) != len(b) or a[:5] != b[:5]:
        return False
    d = 0
    for x, y in zip(a, b):
        if x != y:
            d += 1
            if d > 2:
                return False
    return True


# ---- 값 읽기 ----
_SF_S = re.compile(r"안전|^S\Z|^SC\Z|^S\W", re.ASCII)
_SF_R = re.compile(r"법규|^R\Z|^R\W", re.ASCII)
_SF_C = re.compile(r"중요|^C\Z|^CC\Z|^C\W", re.ASCII)
_SF_N = re.compile(r"없음|^-\Z|^N")


def mi_safety(v) -> str:
    v = js_trim(_js(v) if truthy(v) else "")
    if not v:
        return ""
    if v in SAFETY:
        return v
    u = v.upper()
    if _SF_S.search(u):
        return "안전-S"
    if _SF_R.search(u):
        return "법규-R"
    if _SF_C.search(u):
        return "중요-C"
    if _SF_N.search(u):
        return "해당없음"
    return ""


_CUR = [("USD", re.compile(r"USD|US\$|\$|달러|DOLLAR")), ("EUR", re.compile(r"EUR|€|유로")), ("CNY", re.compile(r"CNY|RMB|元|위안|人民币")),
        ("JPY", re.compile(r"JPY|円|엔")), ("MXN", re.compile(r"MXN|페소|PESO")), ("INR", re.compile(r"INR|₹|루피")),
        ("VND", re.compile(r"VND|₫|동\Z")), ("KRW", re.compile(r"KRW|₩|원"))]


def mi_cur(t) -> str:
    t = (_js(t) if truthy(t) else "").upper()
    return next((c for c, r in _CUR if r.search(t)), "")


_NOT_NUM = re.compile(r"[^0-9.\-]")


def _plus(n: str):
    """+n (글자 → 숫자). 숫자가 아니면 None (NaN)."""
    x = number(n)
    return None if x is None else x


def mi_price(v, cur_col) -> dict:
    """{v: 숫자 | '', c: 통화 | '?', bad: 알 수 없는 통화 (통화 열에 쓴 값) | ''}."""
    raw = js_trim(_js(v) if truthy(v) else "")
    cc = js_trim(_js(cur_col) if truthy(cur_col) else "")
    c = mi_cur(cc) if cc else (mi_cur(raw) or "KRW")
    n = _NOT_NUM.sub("", raw)
    x = _plus(n) if n != "" else None
    ok = x is not None and math.isfinite(x)
    return {"v": x if ok else "", "c": c or "?", "bad": cc if cc and not c else ""}


_CTRY = re.compile(r"^([A-Za-z]{2})\b", re.ASCII)


def mi_country(v) -> str:
    v = js_trim(_js(v) if truthy(v) else "")
    if not v:
        return ""
    m = _CTRY.match(v)
    if m:
        return m[1].upper()
    return next((k for k in COUNTRY if COUNTRY[k] in v), "")


_RG_OUT = re.compile(r"국외|해외|OUT|OVERSEA|FOREIGN|IMPORT")
_RG_IN = re.compile(r"국내|^IN\b|DOMESTIC|LOCAL", re.ASCII)


def mi_region(v) -> str:
    v = js_trim(_js(v) if truthy(v) else "").upper()
    if not v:
        return ""
    if _RG_OUT.search(v):
        return "국외"
    if _RG_IN.search(v):
        return "국내"
    return ""


def role_of_dept(d) -> str:
    """v6 roleOfDept — 부서명으로 역할 추정."""
    d = (_js(d) if truthy(d) else "").lower()
    if not d:
        return "품질 담당"
    if re.search(r"품질|quality|^qa|^qc|sqe", d):
        return "품질 팀장" if re.search(r"팀장|manager|head", d) else "품질 담당"
    if re.search(r"영업|sales|account", d):
        return "영업 담당"
    if re.search(r"scm|구매|purchas|logistic|물류|supply|planner", d):
        return "SCM · 물류"
    if re.search(r"개발|r&d|engineer|설계", d):
        return "개발 담당"
    if re.search(r"생산|공장|plant|production", d):
        return "생산/공장장"
    if re.search(r"대표|ceo|사장", d):
        return "대표"
    return "기타"


def _low(v) -> str:
    return _js(v).lower()


def sup_find_in(S: list, v):
    """v6 supFind — 지금 목록 (등록 중에 만든 협력사 포함) 에서 'CODE: 이름' · 코드 · 이름 · 약어 (대소문자 무시)."""
    v = js_trim(_js(v) if truthy(v) else "")
    if not v:
        return None
    sp = sup_split(v)
    if sp:
        x = next((s for s in S if truthy(s.get("code")) and _js(s["code"]) == sp["code"]), None)
        if x:
            return x
        v = sp["name"]
    lo = v.lower()
    return (next((s for s in S if truthy(s.get("code")) and _low(s["code"]) == lo), None)
            or next((s for s in S if _low(s.get("name") if truthy(s.get("name")) else "") == lo), None)
            or next((s for s in S if truthy(s.get("short")) and _low(s["short"]) == lo), None))


def _sup_name_in(S: list, sid) -> str:
    sp = next((x for x in S if x.get("id") == sid), None)
    return _js(sp.get("name")) if sp and truthy(sp.get("name")) else ""


# ---- 상태 ----
@dataclass
class MiState:
    kind: str = "sup"
    rows: list = field(default_factory=list)
    hdr: int = 0
    map: dict = field(default_factory=dict)
    name: str = ""
    buy_only: bool = True
    off: set = field(default_factory=set)
    filt: str = ""
    msg: str = ""                 # 2줄 미만일 때의 안내 (v6 은 #miMap 에 이 글만 — 전의 내용은 남김, 여기서는 비움)


def mi_open(kind: str) -> MiState:
    return MiState(kind=kind)


def mi_set(st: MiState, rows: list, name: str) -> bool:
    """v6 miSet — 칸을 글자로 · 앞뒤 공백을 빼고 제목행 · 열을 찾음. 데이터가 2줄 미만이면 False (안내만)."""
    rows = [[_cell(c) for c in (r or [])] for r in (rows or [])]
    if sum(1 for r in rows if any(r)) < 2:
        st.rows, st.hdr, st.map, st.name, st.msg = [], 0, {}, name, FEW
        return False
    best, bh = -1, 0
    for i, r in enumerate(rows[:15]):
        c = len(auto_map(st.kind, r))
        if c > best:
            best, bh = c, i
    st.rows, st.hdr, st.map, st.name, st.msg = rows, bh, auto_map(st.kind, rows[bh]), name, ""
    return True


def _g(st: MiState, r: list, f: str) -> str:
    i = st.map.get(f)
    if i is None or i < 0:
        return ""
    return js_trim(_js(r[i])) if i < len(r) else ""


def _digits(v) -> str:
    return re.sub(r"[^0-9]", "", v)


def _ex_str(v) -> str:
    """String(v ?? '').trim()."""
    return js_trim(_js(v))


def mi_diff(db: Db, kind: str, o: dict, ex: dict) -> list[dict]:
    """v6 miDiff — 올린 값이 있고 기존 값과 다른 칸 [{f, o, n}] (빈 칸은 기존 값 유지라 변경 아님)."""
    D = []

    def add(f, ov, nv):
        if nv != "" and nv is not None and _ex_str(ov) != js_trim(_js(nv)):
            D.append({"f": f, "o": "" if ov is None else ov, "n": nv})
    if kind == "sup":
        pc = primary_of(ex)
        add("code", ex.get("code"), o["code"])
        if o["name"] and mname(o["name"]) != mname(ex.get("name")):
            add("name", ex.get("name"), o["name"])
        add("short", ex.get("short"), o["short"])
        cc = mi_country(o["country"])
        add("country", ex.get("country"), cc)
        add("region", ex.get("region"), mi_region(o["region"]) or (country_region(cc) if cc and not truthy(ex.get("region")) else ""))
        add("address", ex.get("address"), o["address"])
        add("items", ex.get("items"), o["items"])
        if o["contact"]:
            add("contact", pc.get("name") if pc else "", o["contact"])
            ph = (pc.get("mobile") if truthy(pc.get("mobile")) else pc.get("phone")) if pc else ""
            if o["phone"] and not (_digits(_u(ph)) == _digits(o["phone"])
                                   or _digits(_js(pc.get("phone")) if pc and truthy(pc.get("phone")) else "") == _digits(o["phone"])):
                D.append({"f": "phone", "o": ph, "n": o["phone"]})
            add("email", pc.get("email") if pc else "", o["email"])
    else:
        if o["name"] and mname(o["name"]) != mname(ex.get("name")):
            add("name", ex.get("name"), o["name"])
        add("model", ex.get("model"), o["model"])
        if o["supCode"] or o["sup"]:
            S = db.c["suppliers"]
            sp = (o["supCode"] and sup_find_in(S, o["supCode"])) or (o["sup"] and sup_find_in(S, o["sup"])) or None
            if not sp or sp.get("id") != ex.get("supplierId"):
                D.append({"f": "sup", "o": sup_name(db, ex.get("supplierId")),
                          "n": _js(sp.get("name")) if sp else "(새 협력사) " + (o["sup"] or o["supCode"])})
        pc = mi_price(o["price"], o["cur"])
        if not pc["bad"] and pc["v"] != "":
            ep = number(ex.get("price")) if "price" in ex else None        # +ex.price (없으면 NaN)
            if ep is None or ep != pc["v"] or cur_of(ex) != pc["c"]:
                D.append({"f": "price", "o": fmt_amt(ex["price"], cur_of(ex)) if ex.get("price") not in ("", None) else "", "n": fmt_amt(pc["v"], pc["c"])})
        add("safety", "" if ex.get("safety") == "해당없음" else ex.get("safety"), mi_safety(o["safety"]))
    return D


_SIM_STRIP = re.compile(_S + r"|\(.*?\)|주식회사|㈜|CO\.?,?|LTD\.?|INC\.?", re.DOTALL)
_BUY = re.compile(r"구매|외주|buy|purchase|^p\Z", re.IGNORECASE | re.ASCII)


def _u16len(s: str) -> int:
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def mi_data(db: Db, st: MiState) -> tuple[list[dict], dict]:
    """v6 miData — 읽은 줄 → 등록 대상 [{…칸, key, ex (기존 기록 · 목록의 자리), st, diff, sim}], 건너뛴 줄 수 {nokey, make, dup}."""
    k = st.kind
    F = [f for f, _, _ in MIMP[k]["F"]]
    out: dict[str, dict] = {}
    skip = {"nokey": 0, "make": 0, "dup": 0}
    S, P = db.c["suppliers"], db.c["parts"]
    pix: dict[str, int] = {}
    if k == "part":
        for i, p in enumerate(P):
            q = mk(p.get("partNo"))
            if q and q not in pix:
                pix[q] = i
    for r in st.rows[st.hdr + 1:]:
        if not any(r):
            continue
        o = {f: _g(st, r, f) for f in F}
        if k == "sup":
            if not o["name"]:
                skip["nokey"] += 1
                continue
            nk = mname(o["name"])
            exi = None
            if o["code"]:
                exi = next((i for i, s in enumerate(S) if truthy(s.get("code")) and mk(s["code"]) == mk(o["code"])), None)
            if exi is None:
                exi = next((i for i, s in enumerate(S) if mname(s.get("name")) == nk), None)
            if exi is None and o["short"]:
                exi = next((i for i, s in enumerate(S) if truthy(s.get("short")) and mname(s["short"]) == mname(o["short"])), None)
            key = "c:" + mk(o["code"]) if o["code"] else "n:" + nk
            if key in out:
                skip["dup"] += 1
                continue
            out[key] = {**o, "key": key, "exi": exi}
        else:
            if not o["partNo"]:
                skip["nokey"] += 1
                continue
            if st.buy_only and st.map.get("proc") is not None and o["proc"] and not _BUY.search(o["proc"]):
                skip["make"] += 1
                continue
            key = mk(o["partNo"])
            prev = out.get(key)
            if prev:                                  # BOM 처럼 같은 품번이 여러 줄이면 빈 칸을 다른 줄 값으로 채움
                for f in F:
                    if not prev[f] and o[f]:
                        prev[f] = o[f]
                continue
            out[key] = {**o, "key": key, "exi": pix.get(key)}
    L = list(out.values())
    for x in L:
        x["ex"] = (S if k == "sup" else P)[x["exi"]] if x["exi"] is not None else None
        if x["ex"] is not None:
            x["diff"] = mi_diff(db, k, x, x["ex"])
            x["st"] = "갱신" if x["diff"] else "같음"
            x["sim"] = []
        else:
            x["st"], x["diff"] = "신규", []
            if k == "part":
                nn = mname(x["name"])
                x["sim"] = [p for p in P if mk(p.get("partNo")) not in out
                            and ((nn and mname(p.get("name")) == nn and (not x["model"] or not truthy(p.get("model")) or mname(p.get("model")) == mname(x["model"])))
                                 or (mnear(p.get("partNo"), x["partNo"]) and (not nn or not truthy(p.get("name")) or mname(p.get("name")) == nn)))][:3]
            else:
                nk = _SIM_STRIP.sub("", mname(x["name"]))
                sims = []
                if _u16len(nk) >= 2:
                    for s in S:
                        sk = _SIM_STRIP.sub("", mname(s.get("name")))
                        if sk and (nk in sk or sk in nk):
                            sims.append(s)
                x["sim"] = sims[:3]
            if x["sim"]:
                x["st"] = "비슷함"
    return L, skip


# ---- 미리보기 (v6 miRender · miTable · miCell) ----
def _amt(pc: dict) -> str:
    return fmt_amt(pc["v"], pc["c"])


def mi_cell(f: str, x: dict) -> str:
    if f == "country":
        return mi_country(x[f]) or x[f]
    if f == "region":
        return mi_region(x[f]) or x[f]
    if f == "safety":
        return mi_safety(x[f]) or x[f]
    if f == "price":
        if not x["price"]:
            return ""
        pc = mi_price(x["price"], x["cur"])
        return x["price"] + " (통화 확인)" if pc["bad"] else _amt(pc)
    if f == "cur":
        return mi_cur(x["cur"]) or x["cur"]
    return x[f]


def _or_blank(v, blank: str) -> str:
    return _js(v) if truthy(v) else blank


def _uniq(xs) -> list:
    return list(dict.fromkeys(xs))


def mi_view(db: Db, st: MiState) -> dict:
    """미리보기 한 벌 — 열 연결 · 안내 · 표. v6 의 #miMap 과 같은 글 (tests/test_master2_golden.py)."""
    C = MIMP[st.kind]
    h = st.rows[st.hdr] if st.hdr < len(st.rows) else []
    L, skip = mi_data(db, st)

    def cnt(s):
        return sum(1 for x in L if x["st"] == s)
    n, u, same, sim = cnt("신규") + cnt("비슷함"), cnt("갱신"), cnt("같음"), cnt("비슷함")
    ok_map = st.map.get(C["key"]) is not None
    S = db.c["suppliers"]
    new_sup = (_uniq(x["sup"] or x["supCode"] for x in L if (x["supCode"] or x["sup"])
                     and not ((x["supCode"] and sup_find_in(S, x["supCode"])) or (x["sup"] and sup_find_in(S, x["sup"]))))
               if st.kind == "part" else [])
    cols = [(f, lab) for f, lab, _ in C["F"] if st.map.get(f) is not None]
    prices = [mi_price(x["price"], x["cur"]) for x in L] if st.kind == "part" else []
    no_fx = _uniq(p["c"] for p in prices if not p["bad"] and p["v"] != "" and p["c"] != "KRW" and not truthy(fx_rate(db, p["c"])))
    bad_cur = _uniq(p["bad"] for p in prices if p["bad"])
    key_lab = _label(st.kind, C["key"])
    if not ok_map:
        lines = [f"{key_lab} 열을 고르세요."]
    elif L:
        t = f"{len(L)}건을 읽었습니다 — 신규 {n} · 갱신(바뀌는 칸 있음) {u} · 같음(바뀌는 것 없음) {same}"
        if sim:
            t += f" · ⚠ 비슷한 항목이 이미 있는 신규 {sim}건 — 아래에서 확인 후 필요 없으면 체크를 빼세요"
        if skip["dup"]:
            t += f" · 같은 {'품번' if C['key'] == 'partNo' else '협력사'} 중복 {skip['dup']}줄 합침"
        if skip["make"]:
            t += f" · 생산품 {skip['make']}줄 건너뜀"
        if skip["nokey"]:
            t += f" · {key_lab} 없는 {skip['nokey']}줄 건너뜀"
        lines = [t + ". 빈 칸은 기존 값을 그대로 둡니다."]
        if new_sup:
            lines.append(f"기준정보에 없는 협력사 {len(new_sup)}곳({', '.join(new_sup[:5])}{' …' if len(new_sup) > 5 else ''})은 새로 등록합니다.")
        if bad_cur:
            lines.append(f"⚠ 쓸 수 없는 통화 {', '.join(bad_cur)} — 이 줄들은 단가를 넣지 않습니다 (쓸 수 있는 통화: {' · '.join(CURS)}).")
        if no_fx:
            lines.append(f"⚠ {', '.join(no_fx)} 환율이 설정에 없습니다 — 단가는 그대로 저장되고, 설정 → 불량 관리 → 환율을 넣으면 비용이 원화로 계산됩니다.")
    else:
        lines = ["읽은 줄이 없습니다. 열 연결을 확인하세요."]
    v = {"sec": f"{st.name} · 제목행 {st.hdr + 1}번째 줄 · 틀린 열만 바꾸세요", "head": [c or f"열 {i + 1}" for i, c in enumerate(h)],
         "buy": st.kind == "part" and st.map.get("proc") is not None, "ok": bool(ok_map and L), "lines": lines, "table": None, "n": len(L)}
    if L:
        v["table"] = mi_table(db, st, L, cols, {"n": cnt("신규"), "u": u, "same": same, "sim": sim})
    return v


def _sim_text(db: Db, kind: str, x: dict) -> str:
    if not x["sim"]:
        return ""
    if kind == "part":
        items = [f"{_js(p.get('partNo'))} {_or_blank(p.get('name'), '')}{' · ' + _js(p['model']) if truthy(p.get('model')) else ''}"
                 f"{' · ' + sup_name(db, p['supplierId']) if truthy(p.get('supplierId')) else ''}" for p in x["sim"]]
    else:
        items = [f"{_js(p.get('name'))}{' (' + _js(p['code']) + ')' if truthy(p.get('code')) else ''}" for p in x["sim"]]
    return f"⚠ 비슷한 기존 {'부품' if kind == 'part' else '협력사'}: " + " / ".join(items)


def mi_table(db: Db, st: MiState, L: list, cols: list, c: dict) -> dict:
    F = st.filt
    V = [x for x in L if x["st"] == F] if F else L
    LB = MI_LBL[st.kind]
    show = V[:SHOW_MAX]
    off = st.off
    chips = [(k, lab, nn, F == k) for k, lab, nn in (("", "전체", len(L)), ("신규", "신규", c["n"]), ("갱신", "갱신", c["u"]), ("같음", "같음", c["same"]),
                                                    ("비슷함", "⚠ 비슷함", c["sim"])) if nn or not k]
    shown = {("sup" if f == "supCode" else "price" if f == "cur" else f) for f, _ in cols}
    rows = []
    for x in show:
        cells = []
        for i, (f, _) in enumerate(cols):
            if i == 0:
                extra = [d for d in x["diff"] if d["f"] not in shown]
                cells.append({"kind": "first", "text": mi_cell(f, x), "sim": _sim_text(db, st.kind, x),
                              "extra": " · ".join(f"{LB.get(d['f'], d['f'])}: {_or_blank(d['o'], '빈칸')} → {_js(d['n'])}" for d in extra)})
                continue
            d = next((z for z in x["diff"] if z["f"] == f or (f == "supCode" and z["f"] == "sup") or (f == "cur" and z["f"] == "price")), None)
            if d and f not in ("supCode", "cur"):
                cells.append({"kind": "diff", "o": _or_blank(d["o"], "빈칸"), "n": _js(d["n"]), "title": "기존: " + _or_blank(d["o"], "(빈칸)")})
            else:
                cells.append({"kind": "muted" if x["ex"] is not None and not d else "plain", "text": mi_cell(f, x)})
        rows.append({"key": x["key"], "off": x["key"] in off, "st": x["st"], "cls": MI_ST[x["st"]],
                     "badge": f"갱신 {len(x['diff'])}" if x["st"] == "갱신" else x["st"], "cells": cells})
    return {"chips": chips, "offinfo": OFF_NOTE + (f" · 제외 {len(off)}건" if off else ""), "all": all(x["key"] not in off for x in V),
            "cols": [short_label(lab) for _, lab in cols], "rows": rows,
            "more": f"{len(V)}건 중 {len(show)}건 표시 — 위 버튼으로 골라 보세요" if len(V) > len(show) else "", "foot": FOOT}


def mi_off(st: MiState, key: str, on: bool) -> None:
    """v6 miOff — on=True 면 그 줄을 뺌."""
    if on:
        st.off.add(key)
    else:
        st.off.discard(key)


def mi_off_all(db: Db, st: MiState, on: bool) -> None:
    """v6 miOffAll — 보이는 줄 (거른 상태) 모두 넣기 · 빼기."""
    L, _ = mi_data(db, st)
    for x in (x for x in L if not st.filt or x["st"] == st.filt):
        if on:
            st.off.discard(x["key"])
        else:
            st.off.add(x["key"])


def mi_template(kind: str) -> tuple[str, bytes]:
    """v6 miTemplate — 빈 양식 (제목행만)."""
    return X.download_xlsx(f"{'협력사' if kind == 'sup' else '부품'}_가져오기양식.csv", [[short_label(lab) for _, lab, _ in MIMP[kind]["F"]]])


# ---- 등록 (v6 miApply · importContact) ----
_WSD = "[" + _JS_WS + "-]"
_MOB = re.compile(r"^(\+?82" + _WSD + r"*)?0?1[016789]" + _WSD + r"?[0-9]{3,4}" + _WSD + r"?[0-9]{4}\Z")


def is_mob(v) -> bool:
    return bool(_MOB.match(js_trim(_js(v) if truthy(v) else "")))


def _touch(x: dict, now: str) -> dict:
    x["updatedAt"] = now
    if not truthy(x.get("createdAt")):
        x["createdAt"] = now
    return x


def import_contact(s: dict, name: str, phone: str, email: str, dept: str, today: str, now: str, ids: Callable[[], str]) -> None:
    """v6 importContact — 같은 이름의 재직 연락처면 고치고 주담당으로, 아니면 같은 역할의 담당자를 교체하거나 새로 추가 (주담당). 이력을 남김."""
    from .master import new_contact
    p = primary_of(s)

    def log(t):
        s["contactLog"].append({"id": ids(), "at": today, "ts": now, "text": t, "reason": "엑셀 일괄 등록"})
    act = [c for c in s["contacts"] if _active(c)]
    same = next((c for c in act if c.get("name") == name), None)
    if same is not None:
        ch = []
        cur_ph = same.get("mobile") if truthy(same.get("mobile")) else same.get("phone")
        if phone and phone != cur_ph:
            ch.append(f"전화 {_or_blank(cur_ph, '(없음)')} → {phone}")
            if is_mob(phone):
                same["mobile"] = phone
            else:
                same["phone"] = phone
        if dept and dept != same.get("dept"):
            ch.append(f"부서 {_or_blank(same.get('dept'), '(없음)')} → {dept}")
            same["dept"] = dept
        if email and email != same.get("email"):
            ch.append(f"이메일 {_or_blank(same.get('email'), '(없음)')} → {email}")
            same["email"] = email
        if ch:
            log(f"[수정] {name}: {', '.join(ch)}")
        if not truthy(same.get("primary")):
            for c in s["contacts"]:
                c["primary"] = c is same
            log(f"[주담당 변경] {_u(p.get('name')) if p else '(없음)'} → {name}")
        return
    role = role_of_dept(dept)
    tgt = next((c for c in act if c.get("role") == role and truthy(c.get("primary"))), None) or next((c for c in act if c.get("role") == role), None)
    nc = new_contact(today, ids, role=role, name=name, dept=dept or "", **({"mobile": phone} if is_mob(phone) else {"phone": phone}), email=email,
                     primary=True)
    if tgt is not None:
        tgt["active"] = False
        tgt["until"] = today
        log(f"[교체] {role}: {_u(tgt.get('name'))} → {name} (주담당)")
    else:
        keep = f" (기존 주담당 {_u(p.get('name'))}은 연락처 유지)" if p else ""
        log(f"[추가] {c_label(nc)} — 주담당{keep}")
    for c in s["contacts"]:
        c["primary"] = False
    s["contacts"].append(nc)


def _store_num(x):
    """저장할 숫자 — JSON 에 v6 과 같게 (정수는 12, -0 은 0)."""
    if isinstance(x, float) and x.is_integer() and abs(x) < 2 ** 53:
        return int(x)
    return x


@dataclass
class MiResult:
    built: Built
    new_sups: list = field(default_factory=list)      # 부품 가져오기에서 새로 만든 협력사 (coll, id) — 먼저 저장
    counts: dict = field(default_factory=dict)


def mi_apply(db: Db, st: MiState, now: str | None = None, ids: Callable[[], str] | None = None) -> MiResult:
    """v6 miApply — 체크한 줄 중 '같음' 이 아닌 것을 등록. 결과 Built (changes · message (v6 toast) · error)."""
    now, ids = now or now_iso(), ids or uid
    C = MIMP[st.kind]
    L, _ = mi_data(db, st)
    if st.map.get(C["key"]) is None or not L:
        return MiResult(Built(error=NOTHING))
    colls = _work_copy(db)
    S = colls["suppliers"] = copy.deepcopy(db.c["suppliers"])
    P = colls["parts"] = copy.deepcopy(db.c["parts"])
    a = u = ns = same = off = 0
    new_sups = []
    today = db.today
    for o in L:
        if o["key"] in st.off:
            off += 1
            continue
        if o["st"] == "같음":
            same += 1
            continue
        if st.kind == "sup":
            if o["exi"] is not None:
                s = S[o["exi"]]
                u += 1
            else:
                s = {"id": ids(), "name": o["name"], "contacts": [], "contactLog": []}
                S.append(s)
                a += 1
            ensure_contacts(s, ids)
            if o["name"] and s.get("name") != o["name"] and not any(x is not s and x.get("name") == o["name"] for x in S):
                s["name"] = o["name"]
            if o["code"]:
                s["code"] = o["code"]
            if o["items"]:
                s["items"] = o["items"]
            if not truthy(s.get("code")):
                s["code"] = ""
            if not truthy(s.get("items")):
                s["items"] = ""
            if o["short"]:
                s["short"] = o["short"]
            if o["address"]:
                s["address"] = o["address"]
            cc = mi_country(o["country"])
            if cc:
                s["country"] = cc
            rg = mi_region(o["region"]) or (country_region(cc) if cc else "")
            if rg:
                s["region"] = rg
            if o["contact"]:
                import_contact(s, o["contact"], o["phone"] or "", o["email"] or "", o["dept"] or "", today, now, ids)
            sync_legacy(s)
            _touch(s, now)
        else:
            sid = ""
            if o["supCode"] or o["sup"]:
                s = (o["supCode"] and sup_find_in(S, o["supCode"])) or (o["sup"] and sup_find_in(S, o["sup"])) or None
                if not s:
                    sp = sup_split(o["sup"])
                    s = _touch({"id": ids(), "code": o["supCode"] or (sp["code"] if sp else ""), "name": sp["name"] if sp else (o["sup"] or o["supCode"]),
                                "items": "", "contact": "", "phone": "", "email": ""}, now)
                    S.append(s)
                    new_sups.append(("suppliers", s["id"]))
                    ns += 1
                sid = s["id"]
            if o["exi"] is not None:
                p = P[o["exi"]]
                u += 1
            else:
                p = {"id": ids(), "partNo": o["partNo"]}
                P.append(p)
                a += 1
            for f in ("name", "model"):
                if o[f]:
                    p[f] = o[f]
                elif p.get(f) is None:
                    p[f] = ""
            if sid:
                p["supplierId"] = sid
            elif p.get("supplierId") is None:
                p["supplierId"] = ""
            pc = mi_price(o["price"], o["cur"])
            if pc["bad"]:
                if p.get("price") is None:
                    p["price"] = ""
            elif pc["v"] != "":
                p["price"] = _store_num(pc["v"])
                if pc["c"] == "KRW":
                    p.pop("currency", None)
                else:
                    p["currency"] = pc["c"]
            elif p.get("price") is None:
                p["price"] = ""
            if not pc["bad"] and pc["v"] == "" and o["cur"]:
                if pc["c"] == "KRW":
                    p.pop("currency", None)
                else:
                    p["currency"] = pc["c"]
            sf = mi_safety(o["safety"])
            if sf:
                p["safety"] = sf
            _touch(p, now)
    _after_save(db, colls, today, now)
    msg = (f"{'협력사' if st.kind == 'sup' else '부품'} 신규 {a}건 · 갱신 {u}건{f' · 같음 {same}건(그대로)' if same else ''}"
           f"{f' · 제외 {off}건' if off else ''}{f' · 협력사 {ns}곳 추가' if ns else ''}")
    return MiResult(Built(changes=_changed(db, colls), message=msg), new_sups, {"a": a, "u": u, "ns": ns, "same": same, "off": off})

