"""불량 등록 · 수정 — 입력 칸 · 자동 채움 · 저장 전 확인 · 저장할 기록 만들기.

v6.1 modules/defect/15b-defect-form.js (editDefect · 칸 기본값) · 15g-defect-save.js (sevDraft · onPartNo · onFgNo ·
saveDefect · gather) · 15f-defect-cost.js (costOut · claimOut · baseOut) · 03-judgement.js (lockSev) 에서 옮김.
결과가 v6.1 과 같은지는 tests/test_form_golden.py 가 확인한다 (v6.1 화면에서 같은 입력으로 저장한 기록과 비교).

화면(Qt 창)은 이 모듈의 Form 을 고치고 build() 를 부른다. 화면 코드에는 업무 규칙을 두지 않는다.
"""
from __future__ import annotations

import copy
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import again
from . import contain as K
from . import rules as R
from .js import add_days, js_trim, locale_num, num, or_, s, truthy
from .model import Db, type_days
from .far import far_sync_all
from .rca_sync import cz_sync_all
from .progress import bom_fg_model

# 입력 칸 (v6 창의 순서 — FormData 순서와 같음)
TEXT = ["date", "source", "model", "owner", "fgNo", "fgName", "fgQty", "partNo", "partName", "supplierId", "delivDate", "lot",
        "type", "qty", "inspQty", "spec", "actual", "desc", "containment", "disposition", "resp", "escJudge", "doneDate",
        "closedReason"]
NUMF = ["qty", "inspQty", "fgQty"]
RESP_OPTS = ["협력사", "사내", "공동", "고객", "미정"]
ESC_JUDGE = R.ESC_JUDGE
_HTML_NUM = re.compile(r"^-?(\d+(\.\d+)?|\.\d+)([eE][+-]?\d+)?$")
_HTML_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
INV_KEYS = ["farReq", "farDue", "farRecv", "farResult", "rca", "verdict", "sample", "basis", "share"]


# ---- 번호 · 시각 (v6 core/01-util.js uid · now) ----
def uid() -> str:
    return again.take_id(_uid)


def now_iso() -> str:
    return again.clock("iso", _now_iso)


def _uid() -> str:
    ms = int(time.time() * 1000)
    a = ""
    while ms:
        ms, r = divmod(ms, 36)
        a = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + a
    return a + "".join(random.choice("0123456789abcdefghijklmnopqrstuvwxyz") for _ in range(7))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ---- 입력 칸이 보이는 값 (HTML 의 value · select 와 같게) ----
def _html_num(v) -> str:
    """type=number 칸: 숫자 모양이 아니면 빈 칸으로 보임."""
    t = "" if v is None else (("true" if v else "false") if isinstance(v, bool) else str(v))
    if isinstance(v, float) and v == int(v):
        t = str(int(v))
    return t if _HTML_NUM.match(t) else ""


def _html_date(v) -> str:
    """type=date 칸: 실제로 있는 날짜가 아니면 빈 칸으로 보임."""
    from ..write.checks import is_date
    return v if is_date(v) else ""


def _html_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


def choice_list(arr: list, v, blank: bool = False) -> list[str]:
    """v6 opts(): 목록에 없는 현재 값은 뒤에 붙임. blank 면 맨 앞에 빈 칸."""
    a = list(arr)
    if truthy(v) and v not in a:
        a.append(v)
    return ([""] if blank else []) + [str(x) for x in a]


def _select(arr: list[str], v) -> str:
    """선택 상자의 값: 목록에 있으면 그것, 없으면 첫 항목 (브라우저 기본)."""
    v = "" if v is None else str(v)
    return v if v in arr else (arr[0] if arr else "")


@dataclass
class Form:
    """창에 보이는 칸 값 (모두 글자) + 심각도 칸 + 수동 종결 체크."""
    rid: str | None
    values: dict
    sev: dict                     # special · override · reason · impact · scope
    touched: dict                 # {'impact': bool, 'scope': bool}
    closed: bool = False
    has_lot: bool = False         # 예전 LOT 숨은 칸이 있는지 (LOT 만 있고 납품일자가 없을 때)
    resp_touched: bool = False    # 새 불량: 귀책을 직접 고쳤는지 (아니면 발생처에 따라 바뀜)
    rcv_id: str = ""
    lists: dict = field(default_factory=dict)
    contain: list = field(default_factory=list)   # 봉쇄 · 재고 처리 표의 줄 (v6 curContain) — NCR 이 있으면 보기만
    contain_ro: bool = False
    photos: list | None = None    # 사진 칸의 첨부 id (v6 curPhotos 순서). None 이면 있던 것 그대로 (새 불량은 [])
    part_tbd: bool = False        # ‘부품 조사 중’ — 부품을 아직 모른 채 등록 (기록의 partTbd). v6.1 에 없음
    nosel: set = field(default_factory=set)   # 목록에 없는 값을 넣어 아무것도 고르지 않은 선택 상자 — 저장할 때 그 칸은 빠짐 (브라우저 FormData)


def open_form(db: Db, rid: str | None = None, preset: dict | None = None) -> Form:
    """v6 editDefect(id) — 새 불량이면 기본값, 아니면 기록에서 칸 값."""
    S = db.settings
    sources = S.get("sources") or []
    if rid:
        d = copy.deepcopy(db.by_id("defects", rid) or {})
    else:
        src0 = sources[0] if sources else ""
        d = {"date": db.today, "source": src0, "resp": "협력사" if "수입" in str(src0) else "미정",
             "owner": (S.get("owners") or [""])[0] if S.get("owners") else ""}
        if preset:
            d.update(preset)
    lists = {
        "source": choice_list(sources, d.get("source")),
        "type": choice_list(S.get("defectTypes") or [], d.get("type")),
        "disposition": choice_list(S.get("dispositions") or [], d.get("disposition"), blank=True),
        "resp": choice_list(RESP_OPTS, d.get("resp")),
        "escJudge": [""] + list(ESC_JUDGE),
        "supplierId": [""] + [str(x.get("id")) for x in sorted(db.c["suppliers"], key=lambda x: str(x.get("name") or ""))],
    }
    v = {k: _html_text(d.get(k)) for k in TEXT}
    for k in ("date", "delivDate", "doneDate"):
        v[k] = _html_date(d.get(k))
    for k in NUMF:
        v[k] = _html_num(d.get(k))
    for k in ("source", "type", "disposition", "resp", "escJudge", "supplierId"):
        v[k] = _select(lists[k], d.get(k))
    cl = d.get("closed")
    v["closedReason"] = _html_text(cl.get("reason")) if isinstance(cl, dict) else ""
    sv = d.get("sev") if isinstance(d.get("sev"), dict) else {}
    dct = K.def_contain(db, d) if rid else {"ro": False, "rows": []}
    rows = d.get("contain") if isinstance(d.get("contain"), list) and d.get("contain") else [{"loc": x} for x in K.CT_DEF_IN]
    return Form(rid=rid or None, values=v, sev=dict(sv), touched={"impact": truthy(sv.get("impact")), "scope": truthy(sv.get("scope"))},
                closed=truthy(cl), has_lot=truthy(d.get("lot")) and not truthy(d.get("delivDate")),
                rcv_id=str(or_(d.get("rcvId"), "")), lists=lists,
                contain=[K.ct_row(r) for r in rows if isinstance(r, dict)] if not dct["ro"] else list(dct["rows"]),
                contain_ro=bool(dct["ro"]), part_tbd=truthy(d.get("partTbd")))


# ---- 자동 채움 (칸을 고칠 때) ----
def _part_by_no(db: Db, no: str):
    return next((p for p in db.c["parts"] if p.get("partNo") == no), None)


def _bom_has_fg(db: Db, fg: str) -> bool:
    return fg in db.bom["fg"] or any(r.get("fgNo") == fg for r in db.bom["rows"])


def _bom_fg_name(db: Db, fg: str) -> str:
    meta = db.bom["fg"].get(fg) if isinstance(db.bom["fg"].get(fg), dict) else {}
    rs = sorted((r for r in db.bom["rows"] if r.get("fgNo") == fg), key=lambda r: num(r.get("seq")))
    p = _part_by_no(db, fg)
    return str(or_(meta.get("name"), next((r["fgName"] for r in rs if truthy(r.get("fgName"))), None), p.get("name") if p else None, ""))


def set_value(db: Db, f: Form, key: str, value: str) -> None:
    """칸 하나를 고침 — v6 의 input · change 처리(자동 채움)까지."""
    f.values[key] = value
    f.nosel.discard(key)
    if key == "partNo":
        _on_part_no(db, f, value)
    elif key == "fgNo":
        _on_fg_no(db, f, value)
    elif key == "resp":
        f.resp_touched = True
    elif key == "source" and not f.rid and not f.resp_touched:
        f.values["resp"] = "협력사" if "수입" in value else "미정"


def _on_part_no(db: Db, f: Form, v: str) -> None:
    p = _part_by_no(db, js_trim(v))
    if not p:
        return
    fg = js_trim(f.values.get("fgNo", ""))
    fg_m = bom_fg_model(db, fg) if fg and _bom_has_fg(db, fg) else ""
    f.values["partName"] = str(or_(p.get("name"), ""))
    if truthy(p.get("model")) and not fg_m:
        f.values["model"] = str(p["model"])
    if truthy(p.get("supplierId")):
        _set_sel(f, "supplierId", str(p["supplierId"]))


def _on_fg_no(db: Db, f: Form, v: str) -> None:
    v = js_trim(str(v or ""))
    p = _part_by_no(db, v)
    bf = _bom_has_fg(db, v)
    if p or bf:
        f.values["fgName"] = _bom_fg_name(db, v) if bf else str(or_(p.get("name") if p else None, ""))
        bm = bom_fg_model(db, v) if bf else ""
        m = bm or (p.get("model") if p else "")
        if truthy(m) and (bm or not js_trim(f.values.get("model", ""))):
            f.values["model"] = str(m)


def receipts_for(db: Db, part_no: str) -> list[dict]:
    """이 품번의 최근 입고 내역 8건 (v6 rcvHint)."""
    pn = js_trim(part_no)
    if not pn:
        return []
    L = [x for x in db.c["receipts"] if x.get("kind") == "line" and x.get("partNo") == pn]
    L.sort(key=lambda x: s(or_(x.get("date"), "")), reverse=True)
    return L[:8]


def pick_receipt(db: Db, f: Form, rid: str) -> None:
    """입고 건 연결 (v6 rcvPick): 납품일자 · 입고수량 · 협력사를 채움. rid='' 면 연결 해제."""
    if not rid:
        f.rcv_id = ""
        return
    r = next((x for x in db.c["receipts"] if x.get("id") == rid), None)
    if not r:
        return
    f.rcv_id = rid
    f.values["delivDate"] = _html_date(or_(r.get("date"), ""))
    f.values["inspQty"] = _html_num(or_(r.get("qty"), ""))
    if truthy(r.get("supplierId")) and not f.values.get("supplierId"):
        _set_sel(f, "supplierId", str(r["supplierId"]))


def _set_sel(f: Form, key: str, v: str) -> None:
    """선택 상자에 값 넣기 (select.value = v) — 목록에 없으면 아무것도 고르지 않은 상태 (값 '', 저장할 때 빠짐)."""
    if v in f.lists.get(key, []):
        f.values[key] = v
        f.nosel.discard(key)
    else:
        f.values[key] = ""
        f.nosel.add(key)


def from_receipt(db: Db, f: Form, rid: str) -> bool:
    """입고 줄의 '불량 등록' (v6 rcvDefect): 수입검사 · 오늘 · 품번 (기준정보로 품명 · 차종 · 협력사) · 입고 건 연결.
    발생처는 v6 처럼 값만 바꿈 (귀책 자동 바꿈 없음). 없는 입고 건이면 False."""
    r = next((x for x in db.c["receipts"] if x.get("id") == rid), None)
    if not r:
        return False
    v = f.values
    if "수입검사" in f.lists.get("source", []):
        v["source"] = "수입검사"
    v["date"] = _html_date(db.today)
    pn = r.get("partNo")
    if not isinstance(pn, str):         # v6: 품번이 글자가 아니면 onPartNo 의 trim 에서 멈춤 (칸에 'undefined') — 여기서는 비워 두고 멈춤
        v["partNo"] = "" if pn is None else _html_text(pn)
        return True
    v["partNo"] = pn
    _on_part_no(db, f, pn)
    if not v.get("partName"):
        v["partName"] = _html_text(or_(r.get("partName"), ""))
    if truthy(r.get("supplierId")):
        _set_sel(f, "supplierId", str(r["supplierId"]))
    if truthy(r.get("model")) and not v.get("model"):
        v["model"] = _html_text(r.get("model"))
    pick_receipt(db, f, rid)
    return True


def set_sev(f: Form, k: str, v) -> None:
    """심각도 칸: impact · scope 는 고친 것으로 표시 (v6 setSevF)."""
    f.sev[k] = v
    if k in ("impact", "scope"):
        f.touched[k] = True


def sev_draft(db: Db, f: Form) -> dict:
    """창에서 보이는 심각도 계산용 임시 기록 (v6 sevDraft)."""
    v = f.values
    sv = {"special": truthy(f.sev.get("special")), "override": or_(f.sev.get("override"), ""), "reason": or_(f.sev.get("reason"), "")}
    if f.touched.get("impact"):
        sv["impact"] = f.sev.get("impact")
    if f.touched.get("scope"):
        sv["scope"] = f.sev.get("scope")
    return {"id": f.rid, "date": v["date"], "source": v["source"], "partNo": js_trim(v["partNo"]), "supplierId": v["supplierId"],
            "type": v["type"], "qty": v["qty"], "inspQty": v["inspQty"], "sev": sv}


def insp_label(f: Form) -> str:
    inc = "수입" in f.values.get("source", "")
    return "입고수량 (로트)" if inc or f.rcv_id else "입고(로트) · 생산수량"


# ---- 필수 칸 (2026-12-30 사용자: 빈 기록은 막고 '조사 중' 은 허용 — v6.1 에 없는 확인이라 build 밖에 둠) ----
PART_KEYS = ("partNo", "partName", "fgNo", "fgName")
NEED_DEFECT = {"date": "발생일", "part": "부품 — 품번 · 품명 · 완성품 중 하나 (모르면 ‘부품 조사 중’ 체크)", "type": "불량유형", "qty": "불량수량 (1 이상)"}


def _has_part(v: dict) -> bool:
    return any(js_trim(_html_text(v.get(k))) for k in PART_KEYS)


def _empty(v: dict, tbd: bool) -> list[str]:
    out = [] if v.get("date") else ["date"]
    if not _has_part(v) and not tbd:
        out.append("part")
    if not js_trim(_html_text(v.get("type"))):
        out.append("type")
    if not num(v.get("qty")) > 0:
        out.append("qty")
    return out


def missing(db: Db, f: Form) -> list[str]:
    """저장을 막을 빈 칸 (NEED_DEFECT 의 열쇠, 화면 순서). 이미 있던 기록은 이번에 새로 비운 칸만 —
    예전에 빈 채 저장된 기록도 다른 칸을 고칠 수 있게."""
    now = _empty(f.values, f.part_tbd)
    if not any(f.lists.get("type") or []):               # 설정의 불량유형 목록이 비어 있으면 고를 수 없으므로 묻지 않음
        now = [k for k in now if k != "type"]
    old = db.by_id("defects", f.rid) if f.rid else None
    if not old:
        return now
    had = _empty(old, truthy(old.get("partTbd")))
    return [k for k in now if k not in had]


def ask_type(f: Form, preset: dict | None = None) -> None:
    """새 불량: 불량유형을 미리 골라 두지 않음 (v6.1 은 목록의 첫 유형이 골라져 있어 그대로 저장되기 쉬움)."""
    if not f.rid and not truthy((preset or {}).get("type")):
        f.lists["type"] = [""] + [x for x in f.lists["type"] if x]
        f.values["type"] = ""


# ---- 비용 · 구상 (창에 칸이 없어도 저장할 때 v6 과 같이 정리) ----
def _cost_out(costs) -> list:
    out = []
    for c in costs if isinstance(costs, list) else []:
        if not isinstance(c, dict) or not (num(c.get("amt")) > 0 or js_trim(str(or_(c.get("basis"), "")))):
            continue
        o = {**c, "amt": num(c.get("amt"))}
        o.pop("_autoB", None)
        for k in ("qty", "price"):
            if o.get(k) in ("", None) and k in o:
                del o[k]
            elif k in o:
                o[k] = num(o[k])
        out.append(o)
    return out


def _claim_out(claim, today: str):
    c = copy.deepcopy(claim) if isinstance(claim, dict) else {}
    if not isinstance(c.get("recvs"), list):
        c["recvs"] = [{"date": or_(c.get("recvDate"), ""), "amt": c.get("recvAmt")}] if truthy(c.get("recvAmt")) or truthy(c.get("recvDate")) else []
    has = (any(js_trim(str(or_(c.get(k), ""))) for k in ("reqDate", "reqAmt", "agreeAmt", "agreeDate", "recvDate", "recvAmt", "memo",
                                                         "disputeReason", "waiveReason"))
           or any(num(x.get("amt")) > 0 for x in c["recvs"]) or truthy(c.get("dispute")) or truthy(c.get("waive")))
    if not has:
        return None
    o = dict(c)
    rv = [{"date": or_(x.get("date"), today), "amt": num(x.get("amt"))} for x in c["recvs"] if num(x.get("amt")) > 0]
    o["recvs"] = rv
    o["recvAmt"] = sum_js(x["amt"] for x in rv) if rv else ""
    o["recvDate"] = sorted(x["date"] for x in rv)[-1] if rv else ""
    if not rv:
        del o["recvs"]
    for k in ("reqAmt", "agreeAmt", "recvAmt"):
        o[k] = "" if o.get(k) in ("", None) else num(o[k])
    return o


def sum_js(xs):
    a = 0
    for x in xs:
        a = a + x
    return a


def _base_out(base):
    b = base if isinstance(base, dict) else {}
    o = {k: num(b[k]) for k in ("qty", "price") if k in b and b[k] != ""}   # v6: undefined · '' 만 뺌 (null 은 0)
    return o or None


# ---- 저장할 기록 만들기 ----
@dataclass
class Built:
    error: str = ""                                  # 저장 전 확인에 걸린 이유 (있으면 저장하지 않음)
    changes: list = field(default_factory=list)      # [(coll, id, data)] — v6 이 서버로 보내는 것과 같은 묶음
    record: dict | None = None                       # 저장할 불량 기록
    message: str = ""                                # 저장 뒤 안내 (v6 toast)
    action: str = ""                                 # 안내와 함께 고를 수 있는 일의 단추 글 (v6 offerAction — 예: '지금 평가하기')
    offer: str = ""                                  # 그 단추와 함께 뜨는 안내 (message 와 따로 뜰 때)


def _drop_undef(o: dict) -> dict:
    return {k: v for k, v in o.items() if v is not _UNDEF}


_UNDEF = object()   # JavaScript undefined (JSON 으로 바꾸면 사라지는 값)


def build(db: Db, f: Form, now: str | None = None, new_id: str | None = None) -> Built:
    """v6 saveDefect — 저장 전 확인 후 저장할 기록 · 함께 바뀌는 기록(설정의 담당자 · 등급 고정)을 만든다.
    db 는 바꾸지 않는다 (저장이 끝난 뒤 Db.put 으로 반영)."""
    today = db.today
    now = now or now_iso()
    rid = f.rid
    ex = db.by_id("defects", rid) if rid else None
    if rid and not ex:
        return Built(error="이 불량 기록을 찾을 수 없습니다 (다른 창에서 삭제됨)")
    o: dict = {}
    for k in TEXT:
        if k == "lot" and not f.has_lot:
            continue
        if k == "closedReason" or k in f.nosel:
            continue
        o[k] = js_trim(f.values.get(k, ""))
    # 입고 연결 칸 (v6 rcvHint 의 숨은 칸): rcvId 는 늘 있음, 연결된 입고가 있으면 LOT = 거래명세서 번호
    o["rcvId"] = js_trim(f.rcv_id)
    linked = next((r for r in db.c["receipts"] if r.get("id") == f.rcv_id), None) if f.rcv_id else None
    if linked:
        o["lot"] = js_trim(str(or_(linked.get("docNo"), "")) + ("-" + str(linked["seq"]) if truthy(linked.get("seq")) else ""))
    if f.closed:
        o["closedChk"] = "on"
    o["closedReason"] = js_trim(f.values.get("closedReason", ""))
    if not o["date"]:
        return Built(error="발생일을 입력하세요")
    if o["date"] > today:
        return Built(error="발생일이 오늘보다 뒤입니다 — 날짜를 확인하세요")
    for k in NUMF:
        if not _HTML_NUM.match(o[k]):   # type=number 칸은 숫자 모양이 아닌 글자('-' · '1,2')를 빈 값으로 보냄
            o[k] = ""
        o[k] = "" if o[k] in ("", None) else num(o[k])
    if num(o["inspQty"]) > 0 and num(o["qty"]) > num(o["inspQty"]):
        return Built(error=f"불량 수량 ({locale_num(num(o['qty']))}) 이 {insp_label(f)} ({locale_num(num(o['inspQty']))}) 보다 큽니다")
    # 귀책 조사 (이 창에는 칸이 없음 — 있던 것을 이어 받아 정리)
    ex_inv = ex.get("inv") if ex else None
    iv = copy.deepcopy(ex_inv) if truthy(ex_inv) else {}
    iv["costNotice"] = truthy(iv.get("costNotice"))
    if iv.get("share") not in ("", None):
        iv["share"] = max(0, min(100, num(iv["share"])))
    if truthy(iv.get("verdict")):
        if not truthy(iv.get("verdictDate")):
            iv["verdictDate"] = today
    else:
        iv["verdictDate"] = ""
    has_inv = any(iv.get(k) not in ("", None) for k in INV_KEYS) or iv["costNotice"]
    o["inv"] = iv if (has_inv or o["resp"] == "미정") else _UNDEF
    if o["resp"] == "공동" and not has_inv:
        o["inv"] = iv
    # 사내 대책 (이 창에는 칸이 없음)
    ex_ica = ex.get("ica") if ex else None
    if truthy(ex_ica):
        o["ica"] = ex_ica
    elif o["resp"] == "사내":
        merged = {**(ex or {}), **{k: v for k, v in o.items() if v is not _UNDEF}}  # v6: {...기존, ...o} (sev 는 아직 기존 것)
        lv = R.ica_level_auto(_Scratch(db), merged)
        o["ica"] = ({"std": {}, "due": add_days(or_(iv.get("verdictDate"), o["date"]),
                                                type_days("8D 보고서" if lv == "8D" else "간이 대책서", db.settings))}
                    if lv != R.ICA_NONE else _UNDEF)
    else:
        o["ica"] = _UNDEF
    if rid and ex and R.def_case(db, ex):
        o.pop("ica", None)
    if truthy(f.sev.get("override")) and not js_trim(str(or_(f.sev.get("reason"), ""))):
        return Built(error="심각도를 수동 조정한 사유를 입력하세요")
    if not f.contain_ro:                          # 봉쇄 표 (v6 ctMode='defect' — NCR 이 없을 때만 이 창에서 고침)
        o["contain"] = K.ct_clean(f.contain)
    sv = {"special": truthy(f.sev.get("special"))}
    if f.touched.get("impact"):
        sv["impact"] = f.sev.get("impact")
    if f.touched.get("scope"):
        sv["scope"] = f.sev.get("scope")
    if truthy(f.sev.get("override")):
        sv["override"] = f.sev["override"]
        sv["reason"] = js_trim(str(f.sev.get("reason") or ""))
    o["sev"] = sv
    if o.get("closedChk") and not js_trim(o["closedReason"]):
        return Built(error="수동 종결 사유를 입력하세요")
    ex_closed = ex.get("closed") if ex else None
    o["closed"] = ({"date": or_(ex_closed.get("date") if isinstance(ex_closed, dict) else None, today), "reason": js_trim(o["closedReason"])}
                   if o.get("closedChk") else _UNDEF)
    o.pop("closedChk", None)
    o.pop("closedReason", None)
    if rid and ex and ex.get("status") == "완료" and o["closed"] is _UNDEF and not truthy(o.get("doneDate")):
        o["doneDate"] = or_(ex.get("doneDate"), ex.get("date"))
    base = ex or {}
    o["costs"] = _cost_out(base.get("costs"))
    cl = _claim_out(base.get("claim"), today)
    o["claim"] = cl if cl is not None else _UNDEF
    bo = _base_out(base.get("costBase"))
    o["costBase"] = bo if bo is not None else _UNDEF
    if o["costs"]:
        o["noCost"] = False
    if rid and ex:
        d = copy.deepcopy(ex)
        d.update(o)
        d.pop("sevLock", None)
    else:
        d = {"id": new_id or uid(), **o, "ncrId": "", "photos": []}
    if f.part_tbd and not _has_part(d):           # 부품을 넣으면 ‘조사 중’ 표시는 저절로 빠짐
        d["partTbd"] = True
    else:
        d.pop("partTbd", None)
    d["photos"] = list(f.photos) if f.photos is not None else list(d.get("photos") or []) if rid else []
    d = _drop_undef(d)
    d["updatedAt"] = now
    if not truthy(d.get("createdAt")):
        d["createdAt"] = now
    # 함께 바뀌는 것 (v6 save → lockSev · farSyncAll): 등급 고정 · NCR 의 FAR 맞춤, 그리고 설정의 담당자 목록
    colls = _work_copy(db)
    lst = colls["defects"]
    k = next((n for n, x in enumerate(lst) if x.get("id") == d["id"]), None)
    if k is None:
        lst.append(copy.deepcopy(d))
    else:
        lst[k] = copy.deepcopy(d)
    _after_save(db, colls, today, now)
    changes = _changed(db, colls)
    d = next(x for x in colls["defects"] if x.get("id") == d["id"])
    S = db.settings
    owners = list(S.get("owners") or [])
    if o["owner"] and o["owner"] not in owners:
        settings = copy.deepcopy(S)
        settings["owners"] = owners + [o["owner"]]
        changes.append(("doc", "settings", settings))
    msg = ""
    if not truthy(d.get("ncrId")):
        tmp = _Scratch(db, colls=colls)
        v = R.sev_of(tmp, d)
        st = R.def_stage(tmp, d)
        msg = f"심각도 {v['grade']} ({v['score']}점) → {st['label']}"
    return Built(changes=changes, record=d, message=msg)


_WORK = ("defects", "ncrs", "cases", "actions")   # 저장 · 삭제로 바뀔 수 있는 종류 (나머지는 그대로 씀)


def _work_copy(db: Db) -> dict:
    colls = dict(db.c)
    for k in _WORK:
        colls[k] = copy.deepcopy(db.c.get(k, []))
    return colls


def _after_save(db: Db, colls: dict, today: str, now: str, lock: bool = True) -> None:
    """v6 save() 가 저장 전에 하는 일: lockSev → czSyncAll (farSyncAll → 모든 RCA 사건 czSyncCase).
    lock=False: 읽기 전용으로 열 때 — v6 읽기 전용(RO)처럼 등급 고정(lockSev)과 FAR 맞춤(farSyncAll: `if (RO) return`)은 하지 않고
    화면을 그릴 때의 RCA 동기화(czSyncCase)만 함."""
    if lock:
        locked = lock_sev(db, colls["defects"], today)
        colls["defects"] = [locked.get(x.get("id"), x) for x in colls["defects"]]
        far_sync_all(colls, now)
    cz_sync_all(colls, today, now)


def _diff(old, new) -> dict:
    from ..write.writer import diff   # 저장(Writer)과 같은 기준
    return diff(old, new)


def _changed(db: Db, colls: dict) -> list:
    """저장된 내용(db.stored — v6 srvShadow)과 달라진 기록 (v6 srvCollect 와 같은 순서: 종류 순 · 목록 순).
    읽을 때의 정리 · 동기화로 바뀌었지만 아직 저장하지 않은 기록도 들어감 (v6 도 다음 저장 때 같이 보냄)."""
    order = ["suppliers", "parts", "defects", "ncrs", "receipts", "reviews", "cases", "actions", "issues", "qrqcs", "inspections", "saudits", "sapicks"]
    out = []
    for k in order:
        old = db.stored.get(k, {})
        for x in colls.get(k, db.c.get(k, [])):
            o = old.get(x.get("id"))
            if o is None or (x != o and _diff(o, x)):   # 실제로 달라진 것만 (빈 값끼리의 차이는 저장도 하지 않으므로 보내지 않음)
                out.append((k, x.get("id"), x))
    for k, i in getattr(db, "read_drops", []):         # 읽을 때 합쳐서 뺀 협력사 (v6 migrate) — 아직 저장돼 있으면 지움
        if i in db.stored.get(k, {}) and not any(x.get("id") == i for x in colls.get(k, db.c.get(k, []))):
            out.append((k, i, None))
    return out


def changed(db: Db) -> list:
    """지금 메모리와 저장된 내용이 다른 기록 (읽을 때 고쳐졌지만 아직 저장하지 않은 것)."""
    return _changed(db, db.c)


def lock_sev(db: Db, defects: list[dict], today: str) -> dict:
    """v6 lockSev — 완료됐거나 NCR 이 발행된 불량은 그 시점 등급을 고정, 다시 열린 불량은 고정을 풂.
    바뀐 불량만 {id: 새 기록} 으로 돌려줌."""
    tmp = _Scratch(db, defects=defects)
    out = {}
    for d in defects:
        fin = truthy(d.get("closed")) or truthy(d.get("doneDate")) or d.get("status") == "완료" or truthy(d.get("ncrId"))
        if truthy(d.get("sevLock")) and not fin:
            y = dict(d)
            y.pop("sevLock")
            out[d.get("id")] = y
        elif not truthy(d.get("sevLock")) and fin:
            c = R.sev_calc(tmp, d)
            y = dict(d)
            y["sevLock"] = {"f": c["f"], "score": c["score"], "forced": c["forced"], "auto": c["auto"], "rn": c["rp"]["n"], "at": today}
            out[d.get("id")] = y
    return out


class _Scratch(Db):
    """같은 설정 · 기록으로 계산만 하는 임시 묶음 (원래 Db 는 바꾸지 않음)."""

    def __init__(self, db: Db, defects: list[dict] | None = None, colls: dict | None = None):
        colls = dict(colls if colls is not None else db.c)
        if defects is not None:
            colls["defects"] = defects
        super().__init__(colls, db.settings, db.today, db.bom)


def ncr_offer(db: Db, d: dict) -> str:
    """저장 뒤 'NCR 발행 권고' 문구 (없으면 '')."""
    if truthy(d.get("ncrId")):
        return ""
    rs = R.ncr_reasons(db, d)
    if rs and or_(d.get("resp"), "협력사") in ("협력사", "공동") and not R.inv_open(db, d):
        return f"{rs[0]} — NCR 발행 권고"
    return ""


# ---- 삭제 (v6 defLinks · delDefect) ----
def links(db: Db, d: dict) -> dict:
    """불량에 연결된 NCR · RCA 와 함께 지워지는 것 (삭제 확인 창에 보임)."""
    did = d.get("id")
    n = (R._ncr_of(db, d) if truthy(d.get("ncrId")) else
         next((x for x in db.ncrs if did in (x.get("defectIds") or [])), None))
    cs = [c for c in db.c["cases"] if c.get("id") == d.get("caseId") or did in (c.get("DefectIds") or [])]
    ids = {x.get("id") for x in db.defects}

    def others(lst):
        return sum(1 for x in (lst or []) if x != did and x in ids)

    def log_ph(logs):
        return sum(len(l.get("photos") or []) + sum(len(h.get("photos") or []) for h in (l.get("hist") or []))
                   for l in (logs or []))

    from .defect_list import cost_total
    return {
        "ncr": {"n": n, "others": others(n.get("defectIds")), "logs": len(n.get("logs") or []), "photos": log_ph(n.get("logs"))} if n else None,
        "cases": [{"c": c, "others": others(c.get("DefectIds")) + (1 if truthy(c.get("NcrId")) and (not n or c.get("NcrId") != n.get("id")) else 0),
                   "acts": sum(1 for a in db.c["actions"] if a.get("CaseId") == c.get("id"))} for c in cs],
        "photos": len(d.get("photos") or []), "logs": len(d.get("logs") or []), "logPh": log_ph(d.get("logs")),
        "costs": len(d.get("costs") or []), "cost": cost_total(d), "claim": truthy(d.get("claim")),
        "inv": truthy(d.get("inv")), "ica": truthy(d.get("ica")),
    }


def delete_changes(db: Db, rid: str, del_ncr: bool = False, del_cases: list[bool] | None = None,
                   now: str | None = None) -> list:
    """불량 삭제로 바뀌는 기록 묶음 [(coll, id, data 또는 None=삭제)] — v6 delDefect 와 같은 순서 · 내용.
    사진 파일은 지우지 않는다 (v6 은 지움 — 남아도 기록에는 영향 없음)."""
    now = now or now_iso()
    d0 = db.by_id("defects", rid)
    if not d0:
        return []
    L = links(db, d0)
    del_cases = del_cases or [False] * len(L["cases"])
    del_n = L["ncr"]["n"] if del_ncr and L["ncr"] and L["ncr"]["others"] == 0 else None
    del_c = [x["c"] for x, on in zip(L["cases"], del_cases) if on and x["others"] == 0]
    colls = _work_copy(db)
    removed: set = set()

    def touch(x):
        x["updatedAt"] = now
        if not truthy(x.get("createdAt")):
            x["createdAt"] = now

    if del_n:
        for c in colls["cases"]:
            if c.get("NcrId") == del_n.get("id"):
                c["NcrId"] = ""
                c.pop("_ncrSt", None)
                touch(c)
        for x in colls["defects"]:
            if x.get("ncrId") == del_n.get("id") and x.get("id") != rid:
                x["ncrId"] = ""
                touch(x)
        removed.add(("ncrs", del_n.get("id")))
    for n in colls["ncrs"]:
        if rid in (n.get("defectIds") or []):
            n["defectIds"] = [x for x in n["defectIds"] if x != rid]
            touch(n)
    for c0 in del_c:
        for x in colls["defects"]:
            if x.get("caseId") == c0.get("id"):
                x["caseId"] = ""
                touch(x)
        for n in colls["ncrs"]:
            if n.get("caseId") == c0.get("id"):
                n["caseId"] = ""
                touch(n)
        for a in colls["actions"]:
            if a.get("CaseId") == c0.get("id"):
                removed.add(("actions", a.get("id")))
        removed.add(("cases", c0.get("id")))
    for c in colls["cases"]:
        if rid in (c.get("DefectIds") or []):
            c["DefectIds"] = [x for x in c["DefectIds"] if x != rid]
            touch(c)
    removed.add(("defects", rid))
    for k in colls:
        colls[k] = [x for x in colls[k] if (k, x.get("id")) not in removed]
    _after_save(db, colls, db.today, now)
    out = _changed(db, colls)
    order = list(db.c)
    for k, i in sorted(removed, key=lambda t: order.index(t[0]) if t[0] in order else 99):
        out.append((k, i, None))
    return out
