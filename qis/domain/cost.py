"""비용 · 구상 창 — v6.1 modules/defect/15f-defect-cost.js (costInit · rowCalc · addBaseCost · addCost · addLabor · setClaim ·
addRecv · claimBadge · openCost 의 저장), core/01-util.js (partKRW · fxRate · outstanding) 에서 옮김.

창의 상태는 v6 과 같이 세 가지: costs(비용 줄) · claim(구상, recvs = 회수 줄) · base(불량 발생수량 · 단가).
결과가 v6.1 과 같은지는 tests/test_cost_golden.py 가 확인한다.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from . import defect_list as L
from .defect_form import Built, _after_save, _base_out, _changed, _claim_out, _cost_out, _part_by_no, _work_copy, now_iso, uid
from .js import js_round, js_str, js_trim, locale_num, num, or_, truthy
from .model import Db

COST_CATS = ["선별", "재작업", "폐기", "물류/운송", "고객클레임", "기타"]
METHODS = ["입금", "상계", "대체품", "기타"]


def fx_rate(db: Db, cur) -> float:
    if not truthy(cur) or cur == "KRW":
        return 1
    fx = db.settings.get("fx") if isinstance(db.settings.get("fx"), dict) else {}
    return num(fx.get(cur))


def part_krw(db: Db, p) -> float:
    """부품 단가를 원화로 (소수 2자리)."""
    if not p or p.get("price") in ("", None):
        return 0
    return js_round(num(p["price"]) * fx_rate(db, or_(p.get("currency"), "KRW")) * 100) / 100


def outstanding(d: dict) -> float:
    """미회수 금액 (청구 · 합의 · 이의 · 일부회수 상태에서만)."""
    if truthy(d.get("resp")) and d.get("resp") not in ("협력사", "공동"):
        return 0
    if L.claim_status(d) not in ("청구", "합의", "이의", "일부회수"):
        return 0
    c = d["claim"]
    return max(0, or_(num(c.get("agreeAmt")), num(c.get("reqAmt"))) - num(c.get("recvAmt")))


@dataclass
class CostForm:
    did: str
    costs: list
    claim: dict
    base: dict
    d: dict = field(default_factory=dict)      # 불량 (읽기만: qty · partNo · disposition · resp · source · inv.share)


def open_cost(db: Db, did: str) -> CostForm | None:
    d = db.by_id("defects", did)
    if not d:
        return None
    costs = copy.deepcopy(d.get("costs") if truthy(d.get("costs")) else [])
    claim = copy.deepcopy(d.get("claim") if truthy(d.get("claim")) else {})
    if not isinstance(claim.get("recvs"), list):
        claim["recvs"] = ([{"date": or_(claim.get("recvDate"), ""), "amt": claim.get("recvAmt")}]
                          if truthy(claim.get("recvAmt")) or truthy(claim.get("recvDate")) else [])
    base = copy.deepcopy(d.get("costBase") if truthy(d.get("costBase")) else {})
    return CostForm(did=did, costs=costs if isinstance(costs, list) else [], claim=claim, base=base, d=d)


# ---- 불량 발생수량 · 단가 ----
def _part(db: Db, f: CostForm):
    return _part_by_no(db, js_trim(js_str(f.d.get("partNo")) if truthy(f.d.get("partNo")) else ""))


def base_qty(f: CostForm):
    return num(f.base["qty"]) if "qty" in f.base and f.base["qty"] != "" else num(f.d.get("qty"))


def base_price(db: Db, f: CostForm):
    if "price" in f.base and f.base["price"] != "":
        return num(f.base["price"])
    p = _part(db, f)
    return part_krw(db, p) if p else 0


def default_cat(f: CostForm) -> str:
    disp = f.d.get("disposition")
    if disp == "재작업":
        return "재작업"
    if disp in ("선별", "선별 후 사용"):
        return "선별"
    return "고객클레임" if "고객" in js_str(or_(f.d.get("source"), "")) else "폐기"


def share_pct(f: CostForm):
    if f.d.get("resp") != "공동":
        return 100
    inv = f.d.get("inv") if isinstance(f.d.get("inv"), dict) else {}
    return max(0, min(100, num(inv.get("share"))))


# ---- 비용 줄 ----
def cost_sum(f: CostForm):
    a = 0
    for c in f.costs:
        a = a + num(c.get("amt"))
    return a


def row_calc(f: CostForm, i: int) -> None:
    """수량 × 단가 → 금액 · 산출 근거 (근거를 직접 적었으면 근거는 그대로)."""
    c = f.costs[i]
    q, pr = num(c.get("qty")), num(c.get("price"))
    if q > 0 and pr > 0:
        c["amt"] = js_round(q * pr)
        if not js_trim(js_str(c.get("basis")) if truthy(c.get("basis")) else "") or truthy(c.get("_autoB")):
            c["basis"] = f"{locale_num(q)}개 × {L.won(pr)}원"
            c["_autoB"] = True


def set_row(f: CostForm, i: int, key: str, value) -> None:
    c = f.costs[i]
    c[key] = value
    if key in ("qty", "price"):
        row_calc(f, i)
    elif key == "basis":
        c["_autoB"] = False


def add_cost(db: Db, f: CostForm, o: dict | None = None, new_id: str | None = None) -> str:
    """줄 추가. 같은 항목 · 같은 근거가 이미 있으면 넣지 않고 안내 글을 돌려줌."""
    o = o or {}
    if truthy(o.get("basis")) and any(c.get("cat") == o.get("cat") and c.get("basis") == o.get("basis") for c in f.costs):
        return "같은 내용의 비용이 이미 있습니다"
    f.costs.append({"id": new_id or uid(), "date": db.today, "cat": "기타", "amt": "", "basis": "", "memo": "", **o})
    return ""


def add_base_cost(db: Db, f: CostForm, cat: str, new_id: str | None = None) -> str:
    q, pr = base_qty(f), base_price(db, f)
    if not truthy(q):
        return "불량 발생수량을 입력하세요"
    if not truthy(pr):
        return "단가를 입력하세요"
    return add_cost(db, f, {"cat": cat, "qty": q, "price": pr, "amt": js_round(q * pr),
                            "basis": f"{locale_num(q)}개 × {L.won(pr)}원", "_autoB": True}, new_id)


def add_labor(db: Db, f: CostForm, hours, people, new_id: str | None = None) -> str:
    h, n, r = num(hours), num(people) or 1, num(db.settings.get("laborRate"))
    if not truthy(h):
        return "작업시간을 입력하세요"
    return add_cost(db, f, {"cat": "재작업" if f.d.get("disposition") == "재작업" else "선별", "amt": js_round(h * n * r),
                            "basis": f"{js_str(h)}h × {js_str(n)}명 × {L.won(r)}원"}, new_id)


# ---- 구상 ----
def add_recv(db: Db, f: CostForm) -> None:
    f.claim.setdefault("recvs", []).append({"date": db.today, "amt": ""})


def req_from_costs(f: CostForm) -> None:
    f.claim["reqAmt"] = js_round(cost_sum(f) * share_pct(f) / 100)


def req_from_base(db: Db, f: CostForm) -> None:
    f.claim["reqAmt"] = js_round(base_qty(f) * base_price(db, f) * share_pct(f) / 100)


def claim_badge(db: Db, f: CostForm) -> tuple[str, float]:
    """(구상 상태 — 없으면 '', 미회수 금액)."""
    c = _claim_out(f.claim, db.today)
    x = {"claim": c} if c is not None else {}
    return L.claim_status(x), outstanding(x)


def claim_note(f: CostForm) -> str:
    r = f.d.get("resp")
    if r == "협력사":
        return ""
    if r == "공동":
        return f"공동 귀책 — 협력사 부담 {js_str(share_pct(f))}% 만큼 청구"
    return "귀책 미정 — 판정 후 청구합니다 (비용은 지금부터 쌓아 두세요)" if r == "미정" else "귀책이 협력사일 때 청구합니다"


# ---- 저장 ----
def save_cost(db: Db, f: CostForm, now: str | None = None) -> Built:
    now = now or now_iso()
    d0 = db.by_id("defects", f.did)
    if not d0:
        return Built(error="")
    d = copy.deepcopy(d0)
    d["costs"] = _cost_out(f.costs)
    cb = _base_out(f.base)
    if cb:
        d["costBase"] = cb
    else:
        d.pop("costBase", None)
    if d["costs"]:
        d["noCost"] = False
    cl = _claim_out(f.claim, db.today)
    if cl is not None:
        d["claim"] = cl
    else:
        d.pop("claim", None)
    d["updatedAt"] = now
    if not truthy(d.get("createdAt")):
        d["createdAt"] = now
    colls = _work_copy(db)
    colls["defects"] = [d if x.get("id") == d["id"] else x for x in colls["defects"]]
    _after_save(db, colls, db.today, now)
    d = next(x for x in colls["defects"] if x.get("id") == f.did)
    return Built(changes=_changed(db, colls), record=d, message=f"비용 {L.won(L.cost_total(d))}원 저장")
