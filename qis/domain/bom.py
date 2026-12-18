"""BOM (6단계-마2) — 구성현황 보기 · 가져오기 · 엑셀 · 전체 삭제. v6.1 master/21-bom.js 의 bomIx · bTot · bKids · bomLv · bomQ · bomFg · bomHit ·
bomTable · bomSelect · bomToggle · bomTreeHTML · bomFold · exportBomCSV · bomClear · BOM_F · BOM_HEAD · bomAutoMap · bomSet · bomData ·
bomRenderMap · bomApply 를 옮김.

db.bom = {updatedAt, fg:{제품품번:{name, model, type, proc, date}}, rows:[{fgNo, fgName, model, partNo, partName, qty, level, parentNo, type, proc, unit, pmodel, seq}]}
- fgNo = 최상위 제품 (레벨 0), parentNo = 바로 위 품번, qty = 상위 1개당 소요량 (U/S). 레벨이 없는 옛 줄은 레벨 1.
- 가져오기: 레벨 열이 있으면 다단계 (MES 'BOM 구성현황' — 레벨 0 줄마다 새 제품), 없고 제품 품번 열이 있으면 1단계 (모품번 – 자품번, 같은 부품은 소요량 합산),
  둘 다 없으면 제품 목록 (차종 · 품번 · 품명 · 적용일자 — 구성은 그대로). 등록 방식: 올린 제품만 교체 (권장) · 전체 교체.
BOM 은 qis.db 의 기록 하나 ('doc' · 'bom') — 등록 · 전체 삭제는 그 기록 하나를 한 번에 씀.
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from . import xlsx as X
from .collate import kcmp_key
from .dash_report import loc
from .defect_form import now_iso
from .js import _JS_WS, js_trim, number, truthy
from .master import _js, _mapkey
from .model import Db
from .progress import sup_name

_WS = re.compile("[" + _JS_WS + "]+")

BOM_F = [("level", "레벨", False), ("fgNo", "제품(모품) 품번", False), ("fgName", "제품명", False), ("partNo", "품번 (투입품번)", True),
         ("partName", "품명", False), ("type", "품목유형", False), ("proc", "조달구분", False), ("model", "차종", False), ("unit", "소요단위", False),
         ("qty", "U/S (소요량)", False), ("date", "적용일자", False)]
BOM_HEAD = "레벨\t선택\t품목유형\t조달구분\t차종\t품번\t\t품명\t\t소요단위\tU/S"
BOM_T = [("date", re.compile(r"적용일|effective|validfrom|^date\Z|^일자\Z")),
         ("unit", re.compile(r"단위|unit|uom")),
         ("level", re.compile(r"레벨|level|^lv|단계|depth")),
         ("proc", re.compile(r"조달|구매구분|procure|makebuy|자작")),
         ("type", re.compile(r"품목유형|유형|itemtype|^type\Z")),
         ("fgName", re.compile(r"(모품|상위|완성품|부모|assy|parent|fg|^제품).*(명|name)", re.DOTALL)),
         ("partName", re.compile(r"(자품|하위|구성품|부품|자재|투입|component|child|part|item).*(명|name)|^품명\Z|description|규격", re.DOTALL)),
         ("fgNo", re.compile(r"(모품|상위|완성품|부모|assy|parent|^fg|^제품)")),
         ("partNo", re.compile(r"(자품|하위|구성품|부품|자재|투입|component|child|partno|part|item|^품번\Z|^품목코드\Z)")),
         ("model", re.compile(r"차종|model|vehicle|car|프로젝트|project")),
         ("qty", re.compile(r"u/s|^us\Z|소요|수량|qty|usage|quantity|qpa|원단위"))]
IMPORT_HELP = ("MES · ERP의 BOM을 엑셀(.xlsx) · CSV로 올리거나, 화면의 표를 복사해 붙여넣으세요. 제목행과 열은 자동으로 찾습니다.\n"
               "다단계 (MES ‘BOM 구성현황’): 레벨 · 품번 · 품명 · 품목유형 · 조달구분 · 차종 · 소요단위 · U/S — 레벨 0 줄이 제품이고, 그 아래 레벨 1 · 2 …를 "
               "상위 품번에 붙입니다. 여러 제품을 이어 붙여도 레벨 0마다 새 제품으로 나눕니다.\n"
               "1단계 (ERP 정전개): 모품번(제품) · 자품번 · 소요량 열이 있으면 그대로 읽습니다.")
PASTE_NOTE = "또는 MES 화면의 표를 복사해 아래 제목행 다음 줄에 붙여넣기 (Ctrl+V) — 레벨 0(제품) 줄부터 복사하세요"
FEW = "제목행과 데이터가 있는 범위를 넣으세요."
NOTHING = "등록할 BOM이 없습니다 — 파일을 고르거나 붙여넣고 열 연결을 확인하세요"
MODES = [("fg", "올린 제품만 새 내용으로 교체 — 나머지 제품의 BOM은 그대로 (권장)"), ("all", "전체 교체 — 기존 BOM을 모두 지우고 이 파일로 바꿈")]
EMPTY = ("아직 BOM이 없습니다. BOM 가져오기로 MES · ERP의 BOM 구성현황(레벨 · 품번 · 품명 · U/S)을 올리면 제품별 구성 트리가 보이고, "
         "불량 등록 때 완성품의 구성 부품을 고르거나 부품이 들어가는 제품 · 차종(영향 범위)을 볼 수 있습니다.")
SEARCH = "검색 (제품 · 구성 품번 · 품명 · 차종) — 구성 품번으로 찾으면 그 품번이 들어간 제품만 남고 트리에 표시"
CARD_TITLE = "BOM 구성현황"
CARD_SUB = "왼쪽 제품을 고르면 오른쪽에 구성 트리 (레벨 · U/S)"
LEFT_HEAD = ["차종", "품번", "품명", "적용일자", "건수"]
TREE_HEAD = ["레벨", "품목유형", "조달구분", "차종", "품번", "품명", "협력사", "소요단위", "U/S"]
EXPORT_HEAD = ["제품 품번", "제품명", "제품 차종", "레벨", "상위 품번", "품번", "품명", "품목유형", "조달구분", "차종", "소요단위", "U/S", "제품 1개당 소요량"]
PICK = "왼쪽에서 제품을 고르세요."
NO_HIT = "검색 결과가 없습니다."


# ---- 색인 (v6 bomIx) ----
_NAN = float("nan")


def _n(v):
    """Number(v) — 숫자가 아니면 NaN."""
    x = number(v)
    return _NAN if x is None else x


def bom_lv(r: dict):
    lv = r.get("level")
    return 1 if lv is None or lv == "" else _n(lv)


def _qty1(q):
    return 1 if q is None or q == "" else _n(q)


@dataclass
class BomIx:
    by_fg: dict               # Map 열쇠 → (원래 값, [줄])
    by_part: dict
    ri: dict                  # id(줄) → [tot, kids]

    def fg_keys(self) -> list:
        return [v[0] for v in self.by_fg.values()]

    def rows_of(self, fg) -> list:
        e = self.by_fg.get(_mapkey(fg))
        return e[1] if e else []

    def has(self, fg) -> bool:
        return _mapkey(fg) in self.by_fg

    def tot(self, r):
        e = self.ri.get(id(r))
        return e[0] if e else r.get("qty")

    def kids(self, r) -> int:
        e = self.ri.get(id(r))
        return e[1] if e else 0


def _seq(r):
    s = r.get("seq")
    x = 0 if s is None else number(s)
    return 0 if x is None or (isinstance(x, float) and math.isnan(x)) else x


def bom_ix(db: Db) -> BomIx:
    m = db.memo("bom_ix")
    if m.get("ix") is not None:
        return m["ix"]
    bom = db.bom
    by_fg: dict = {}
    by_part: dict = {}
    for f in X.js_keys(list((bom.get("fg") or {}).keys())):
        by_fg[_mapkey(f)] = (f, [])
    for r in bom["rows"]:
        by_fg.setdefault(_mapkey(r.get("fgNo")), (r.get("fgNo"), []))[1].append(r)
        by_part.setdefault(_mapkey(r.get("partNo")), (r.get("partNo"), []))[1].append(r)
    ri: dict = {}
    for _, rs in by_fg.values():
        rs.sort(key=_seq)
        st: dict = {}
        for r in rs:
            lv = bom_lv(r)
            lvi = int(lv) if math.isfinite(lv) and lv == int(lv) else None
            if lvi is not None:
                for k in [k for k in st if k >= lvi]:
                    del st[k]
            up = st.get(lvi - 1) if lvi is not None and lvi > 1 else None
            ui = ri.get(id(up)) if up is not None else None
            ri[id(r)] = [_qty1(r.get("qty")) * (ui[0] if ui else 1), 0]
            if ui:
                ui[1] += 1
            if lvi is not None:
                st[lvi] = r
    ix = BomIx(by_fg, by_part, ri)
    m["ix"] = ix
    return ix


def _to_fixed4(x) -> str:
    d = Decimal(x).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return f"{d:f}"


def bom_q(v) -> str:
    """v6 bomQ — String(+(+v).toFixed(4)), 빈 값은 '-'."""
    if v == "" or v is None:
        return "-"
    x = _n(v)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if abs(x) >= 1e21:
        return X.js_num(x)
    y = float(_to_fixed4(x))
    return X.js_num(0 if y == 0 else y)


def _part_by_no(db: Db, no):
    """품번이 같은 첫 부품. 품번별로 한 번 찾아 둠 (BOM 줄마다 부품 전체를 훑지 않게)."""
    m = db.memo("bom_part_by_no")
    if "__" not in m:
        m["__"] = True
        try:
            for p in db.c["parts"]:
                m.setdefault(("k", p.get("partNo")), p)
        except TypeError:
            m.clear()
            m["__"] = m["__odd"] = True
    if not m.get("__odd"):
        try:
            return m.get(("k", no))
        except TypeError:
            pass
    return next((p for p in db.c["parts"] if p.get("partNo") == no), None)


def _first(rs, k):
    return next((r[k] for r in rs if truthy(r.get(k))), None)


def bom_fg(db: Db, fg) -> dict:
    meta = (db.bom.get("fg") or {}).get(fg) if isinstance(fg, str) else None
    m = meta if isinstance(meta, dict) else {}
    rs = bom_ix(db).rows_of(fg)

    def pick(*vals):
        for v in vals:
            if truthy(v):
                return v
        return ""
    p = _part_by_no(db, fg)
    return {"name": pick(m.get("name"), _first(rs, "fgName"), p.get("name") if p else None), "model": pick(m.get("model"), _first(rs, "model")),
            "type": pick(m.get("type")), "proc": pick(m.get("proc")), "date": pick(m.get("date"))}


def words(q: str) -> list[str]:
    return [w for w in _WS.split(js_trim(q or "").lower()) if w]


def bom_hit(db: Db, fg, w: list[str]) -> bool:
    if not w:
        return True
    m = bom_fg(db, fg)
    rs = bom_ix(db).rows_of(fg)
    h = " ".join(_js(x) for x in [fg, m["name"], m["model"], *[y for r in rs for y in (r.get("partNo"), r.get("partName"), r.get("pmodel"))]]).lower()
    return all(x in h for x in w)


@dataclass
class BomView:
    q: str = ""                              # 검색 (v6 msState.bq)
    sel: object = ""                         # 고른 제품 (v6 msState.bomSel)
    col: set = field(default_factory=set)    # 접은 줄 (제품|seq)


def _ckey(fg, seq) -> str:
    return f"{_js(fg)}|{_js(seq)}"


def bom_table(db: Db, v: BomView) -> dict | None:
    """v6 bomTable — 위 안내 · 왼쪽 제품 목록 (차종별 묶음) · 오른쪽 트리. BOM 이 없으면 None (EMPTY 를 보임)."""
    ix = bom_ix(db)
    if not ix.by_fg:
        return None
    w = words(v.q)
    fgs = []
    for f in ix.fg_keys():
        if bom_hit(db, f, w):
            fgs.append({"f": f, **bom_fg(db, f), "n": len(ix.rows_of(f))})
    fgs.sort(key=lambda x: (kcmp_key(_js(x["model"] or "~")), kcmp_key(_js(x["f"]))))
    if not any(x["f"] == v.sel for x in fgs):
        v.sel = fgs[0]["f"] if fgs else ""
    groups: list[dict] = []
    for x in fgs:
        g = groups[-1] if groups else None
        if g and g["m"] == (x["model"] or "-"):
            g["L"].append(x)
        else:
            groups.append({"m": x["model"] or "-", "L": [x]})
    miss = sum(1 for pn, _ in ix.by_part.values() if not _part_by_no(db, pn))
    help_ = (f"제품 {len(ix.by_fg)}개 · 구성 {len(db.bom['rows'])}줄 · 부품 {len(ix.by_part)}종"
             + (f" · 기준정보에 없는 품번 {miss}종 (생산품 · 반제품은 정상)" if miss else "")
             + f" · 가져오기 {loc(db.bom.get('updatedAt')) or '-'}")
    left = [{"group": _js(g["m"]) if i == 0 else None, "span": len(g["L"]), "f": x["f"], "fg": _js(x["f"]), "name": _js(x["name"]), "date": _js(x["date"]),
             "n": x["n"], "on": x["f"] == v.sel} for g in groups for i, x in enumerate(g["L"])]
    return {"help": help_, "miss": miss, "left": left, "tree": bom_tree(db, v.sel, w, v.col)}


def bom_tree(db: Db, fg, w: list[str], col: set) -> dict | None:
    """v6 bomTreeHTML — 고른 제품의 머리 · 줄 (접은 줄의 아래는 숨김). 고른 것이 없으면 None (PICK)."""
    if not truthy(fg):
        return None
    ix = bom_ix(db)
    m = bom_fg(db, fg)
    rs = ix.rows_of(fg)

    def hit(r):
        return bool(w) and any(x in " ".join(_js(y) for y in (r.get("partNo"), r.get("partName"))).lower() for x in w)
    hide = 99
    out = []
    for r in rs:
        lv = bom_lv(r)
        if lv > hide:
            continue
        hide = 99
        if _ckey(fg, r.get("seq")) in col:
            hide = lv if not math.isnan(lv) else 99
        out.append(r)

    def sup(p):
        return sup_name(db, p["supplierId"]) if p and truthy(p.get("supplierId")) else ""
    pf = _part_by_no(db, fg)
    rows = [{"root": True, "lv": 0, "toggle": "⊟", "can": False, "seq": None, "type": _js(m["type"]), "proc": _js(m["proc"]), "model": _js(m["model"]),
             "partNo": _js(fg), "name": _js(m["name"]), "sup": sup(pf), "unit": "EA", "qty": "1", "title": "", "hit": False}]
    for r in out:
        p = _part_by_no(db, r.get("partNo"))
        k = ix.kids(r)
        c = _ckey(fg, r.get("seq")) in col
        lv = bom_lv(r)
        rows.append({"root": False, "lv": lv, "toggle": ("⊞" if c else "⊟") if k else "", "can": bool(k), "seq": r.get("seq"),
                     "type": _js(r.get("type")), "proc": _js(r.get("proc")), "model": _js(r.get("pmodel")), "partNo": _js(r.get("partNo")),
                     "name": _js(r.get("partName") if truthy(r.get("partName")) else (p.get("name") if p else "")), "sup": sup(p),
                     "unit": _js(r.get("unit")), "qty": bom_q(r.get("qty")), "title": f"제품 1개당 총 {bom_q(ix.tot(r))}", "hit": hit(r)})
    return {"fg": _js(fg), "name": _js(m["name"]), "model": _js(m["model"]), "type": _js(m["type"]), "n": len(rs),
            "fold": any(ix.kids(r) for r in rs), "rows": rows}


def lv_text(lv) -> str:
    return X.js_num(lv)


def bom_toggle(v: BomView, fg, seq) -> None:
    k = _ckey(fg, seq)
    if k in v.col:
        v.col.discard(k)
    else:
        v.col.add(k)
    v.sel = fg


def bom_fold(db: Db, v: BomView, fg, close: bool) -> None:
    ix = bom_ix(db)
    for r in ix.rows_of(fg):
        k = _ckey(fg, r.get("seq"))
        if close and ix.kids(r):
            v.col.add(k)
        else:
            v.col.discard(k)
    v.sel = fg


def bom_go(v: BomView, pn) -> None:
    """v6 bomGo — 부품 표의 BOM 배지: 그 품번으로 BOM 을 찾음."""
    v.q = _js(pn)


def export_bom(db: Db) -> tuple[str, bytes]:
    """v6 exportBomCSV — 제품마다 레벨 0 줄 + 구성 줄 (제품 1개당 소요량까지)."""
    ix = bom_ix(db)
    out = [list(EXPORT_HEAD)]
    for f in sorted(ix.fg_keys(), key=lambda x: kcmp_key(_js(x))):
        m = bom_fg(db, f)
        out.append([f, m["name"], m["model"], 0, "", f, m["name"], m["type"], m["proc"], m["model"], "EA", 1, 1])
        for r in ix.rows_of(f):
            out.append([f, m["name"], m["model"], bom_lv(r), r.get("parentNo") if truthy(r.get("parentNo")) else f, r.get("partNo"), r.get("partName"),
                        r.get("type") or "", r.get("proc") or "", r.get("pmodel") or "", r.get("unit") or "", r.get("qty"), bom_q(ix.tot(r))])
    return X.download_xlsx(f"BOM_{db.today}.csv", out)


def clear_ask(db: Db) -> dict:
    ix = bom_ix(db)
    return {"title": "BOM을 모두 지울까요?", "msg": f"제품 {len(ix.by_fg)}개 · {len(db.bom['rows'])}줄이 삭제됩니다. 불량·NCR 기록은 그대로입니다.", "ok": "전체 삭제"}


def bom_clear(db: Db, now: str | None = None) -> list:
    """v6 bomClear — 저장할 묶음 (BOM 기록 하나)."""
    return [("doc", "bom", {"updatedAt": now or now_iso(), "rows": [], "fg": {}})]


# ---- 가져오기 ----
def _low_nows(c) -> str:
    return _WS.sub("", _js(c)).lower()


def auto_map(h: list) -> dict:
    m, used = {}, set()
    for k, t in BOM_T:
        for i in range(len(h)):
            if i in used:
                continue
            if t.search(_low_nows(h[i])):
                m[k] = i
                used.add(i)
                break
    return m


@dataclass
class BiState:
    rows: list = field(default_factory=list)
    hdr: int = 0
    map: dict = field(default_factory=dict)
    name: str = ""
    mode: str = "fg"
    msg: str = ""


def bi_set(st: BiState, rows: list, name: str) -> bool:
    rows = [[js_trim(_js(c)) for c in (r or [])] for r in (rows or [])]
    if sum(1 for r in rows if any(r)) < 2:
        st.rows, st.hdr, st.map, st.name, st.msg = [], 0, {}, name, FEW
        return False
    best, bh = -1, 0
    for i, r in enumerate(rows[:15]):
        c = len(auto_map(r))
        if c > best:
            best, bh = c, i
    st.rows, st.hdr, st.map, st.name, st.msg = rows, bh, auto_map(rows[bh]), name, ""
    return True


def _g(st: BiState, r: list, k: str) -> str:
    i = st.map.get(k)
    if i is None or i < 0:
        return ""
    return js_trim(_js(r[i])) if i < len(r) else ""


def _store(x):
    if isinstance(x, float) and x.is_integer() and abs(x) < 2 ** 53:
        return int(x)
    return x


def num4(v):
    q = (_js(v) if truthy(v) else "").replace(",", "")
    if q == "":
        return ""
    x = number(q)
    if x is None or not math.isfinite(x):
        return ""
    return _store(x)


_LV = re.compile(r"[0-9]+")


@dataclass
class BomData:
    rows: list
    fg: dict                  # 제품 → 정보 (Object 열쇠 순서는 fg_keys)
    no_root: int = 0
    meta_only: bool = False

    def fg_keys(self) -> list:
        return X.js_keys(list(self.fg.keys()))


def bom_data(st: BiState) -> BomData:
    """v6 bomData — 읽은 줄 → 구성 줄 · 제품 정보."""
    rows: list = []
    fg: dict = {}
    no_root = 0
    seq = 0
    body = st.rows[st.hdr + 1:]
    if st.map.get("level") is None and st.map.get("fgNo") is None:
        last_m = ""
        for r in body:
            if not any(r):
                continue
            pn = _g(st, r, "partNo")
            md = _g(st, r, "model")
            if md:
                last_m = md
            if not pn:
                continue
            fg[pn] = {"name": _g(st, r, "partName"), "model": md or last_m, "date": _g(st, r, "date"), "type": _g(st, r, "type"), "proc": _g(st, r, "proc")}
        return BomData(rows, fg, no_root, True)
    if st.map.get("level") is not None:
        cur = None
        stk: dict = {}
        for r in body:
            if not any(r):
                continue
            lm = _LV.search(_g(st, r, "level"))
            pn = _g(st, r, "partNo")
            if not lm or not pn:
                continue
            lv = int(lm[0])
            if lv == 0:
                cur = _g(st, r, "fgNo") or pn
                fg[cur] = {"name": _g(st, r, "partName") or _g(st, r, "fgName"), "model": _g(st, r, "model"), "type": _g(st, r, "type"),
                           "proc": _g(st, r, "proc"), "date": _g(st, r, "date")}
                stk = {0: cur}
                continue
            fcol = _g(st, r, "fgNo")
            if fcol and fcol != cur:
                cur = fcol
                fg[cur] = fg.get(cur) or {"name": _g(st, r, "fgName"), "model": "", "type": "", "proc": "", "date": ""}
                stk = {0: cur}
            if not cur:
                no_root += 1
                continue
            parent = stk.get(lv - 1) or cur
            stk[lv] = pn
            for k in [k for k in stk if k > lv]:
                del stk[k]
            rows.append({"fgNo": cur, "fgName": fg[cur]["name"], "model": fg[cur]["model"], "partNo": pn, "partName": _g(st, r, "partName"),
                         "qty": num4(_g(st, r, "qty")), "level": lv, "parentNo": parent, "type": _g(st, r, "type"), "proc": _g(st, r, "proc"),
                         "unit": _g(st, r, "unit"), "pmodel": _g(st, r, "model"), "seq": seq})
            seq += 1
    else:
        out: dict = {}
        last = {"fgNo": "", "fgName": "", "model": ""}
        for r in body:
            if not any(r):
                continue
            fg_no = _g(st, r, "fgNo")
            part_no = _g(st, r, "partNo")
            if fg_no:
                last = {"fgNo": fg_no, "fgName": _g(st, r, "fgName"), "model": _g(st, r, "model")}
            elif part_no and last["fgNo"]:
                fg_no = last["fgNo"]
            if not fg_no or not part_no or fg_no == part_no:
                continue
            qty = num4(_g(st, r, "qty"))
            key = fg_no + "\u0001" + part_no
            x = out.get(key)
            if x:
                if qty != "":                       # 같은 제품에 같은 부품이 여러 줄이면 소요량 합산
                    x["qty"] = _store((0 if x["qty"] == "" else x["qty"]) + qty)
                continue
            fg_name = _g(st, r, "fgName") or (last["fgName"] if fg_no == last["fgNo"] else "")
            model = _g(st, r, "model") or (last["model"] if fg_no == last["fgNo"] else "")
            if fg_no not in fg:
                fg[fg_no] = {"name": fg_name, "model": model, "type": "", "proc": "", "date": _g(st, r, "date")}
            out[key] = {"fgNo": fg_no, "fgName": fg_name, "model": model, "partNo": part_no, "partName": _g(st, r, "partName"), "qty": qty, "level": 1,
                        "parentNo": fg_no, "type": _g(st, r, "type"), "proc": _g(st, r, "proc"), "unit": _g(st, r, "unit"), "pmodel": "", "seq": seq}
            seq += 1
        rows.extend(out.values())
    return BomData(rows, fg, no_root, False)


def bi_view(st: BiState) -> dict:
    """v6 bomRenderMap — 열 연결 · 방식 · 안내 · 미리보기 10줄."""
    h = st.rows[st.hdr] if st.hdr < len(st.rows) else []
    D = bom_data(st)
    fgs = D.fg_keys()
    tree = st.map.get("level") is not None
    ok_map = st.map.get("partNo") is not None
    kind = ("제품 목록 (차종 · 품번 · 품명 · 적용일자 — 구성은 그대로)" if D.meta_only else "다단계 (레벨 열 기준)" if tree else "1단계 (모품번 – 자품번)")
    if not ok_map:
        lines = ["품번 열과 레벨(또는 제품 품번) 열을 고르세요."]
    elif fgs:
        if D.meta_only:
            lines = [f"제품 {len(fgs)}개의 차종 · 품명 · 적용일자를 등록합니다. 구성(트리)은 바뀌지 않습니다 — 구성은 레벨이 있는 BOM 구성현황 표로 올리세요."]
        else:
            lines = [f"제품 {len(fgs)}개 ({', '.join(fgs[:4])}{' …' if len(fgs) > 4 else ''}) · 구성 {len(D.rows)}줄을 읽었습니다."]
            if D.no_root:
                lines.append(f"⚠ 레벨 0(제품) 줄 없이 시작한 {D.no_root}줄은 어느 제품인지 몰라 건너뜁니다 — 표를 복사할 때 레벨 0 줄까지 포함하세요.")
    else:
        lines = ["읽은 제품이 없습니다. 레벨 0(제품) 줄이 포함됐는지, 열 연결이 맞는지 확인하세요."]
    prev = [{"fgNo": r["fgNo"], "level": r["level"], "parentNo": r["parentNo"], "partNo": r["partNo"], "partName": r["partName"], "type": r["type"],
             "proc": r["proc"], "qty": bom_q(r["qty"])} for r in D.rows[:10]]
    return {"sec": f"{st.name} · 제목행 {st.hdr + 1}번째 줄 · {kind} · 틀린 열만 바꾸세요", "head": [c or f"열 {i + 1}" for i, c in enumerate(h)],
            "ok": bool(ok_map and fgs), "lines": lines, "prev": prev,
            "more": f"{len(D.rows)}줄 중 10줄 미리보기" if len(D.rows) > 10 else "", "data": D}


def _merge(base: dict, v: dict) -> dict:
    o = dict(base)
    for kk, vv in v.items():
        if vv:
            o[kk] = vv
    return o


def bi_apply(db: Db, st: BiState, now: str | None = None) -> tuple[list, str, object]:
    """v6 bomApply — (저장할 묶음 (BOM 기록 하나), 안내 (v6 toast), 고를 제품). 읽은 제품이 없으면 ([], 안내, None)."""
    now = now or now_iso()
    D = bom_data(st)
    keys = D.fg_keys()
    fgs = set(keys)
    if not fgs:
        return [], NOTHING, None
    old = copy.deepcopy(db.bom)
    old_fg = old.get("fg") if isinstance(old.get("fg"), dict) else {}
    if D.meta_only:
        F = dict(old_fg)
        for k in keys:
            F[k] = _merge(F.get(k) or {}, D.fg[k])
        nb = {**old, "updatedAt": now, "fg": F}
        return [("doc", "bom", nb)], f"제품 정보 {len(fgs)}개 등록", None
    every = st.mode == "all"
    keep = [] if every else [r for r in old["rows"] if not (isinstance(r.get("fgNo"), str) and r["fgNo"] in fgs)]
    fg_keep = {} if every else {k: v for k, v in old_fg.items() if k not in fgs}
    base = 0
    for r in keep:
        base = max(base, _seq(r) + 1)
    new_fg = {k: _merge({} if every else (old_fg.get(k) or {}), D.fg[k]) for k in keys}
    nb = {"updatedAt": now, "rows": keep + [{**r, "seq": r["seq"] + base} for r in D.rows], "fg": {**fg_keep, **new_fg}}
    nkeep = len({_mapkey(r.get("fgNo")) for r in keep})
    msg = f"BOM 등록: 제품 {len(fgs)}개 · {len(D.rows)}줄" + (f" (기존 제품 {nkeep}개 유지)" if keep else "")
    return [("doc", "bom", nb)], msg, keys[0]
