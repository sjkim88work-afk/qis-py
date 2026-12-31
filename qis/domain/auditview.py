"""심사 현황 (v6.1 에 없음 — 2026-12-30 사용자 요청) — 2자 · 3자 심사에서 묻는 요구 사항마다 QIS 기록이 얼마나 갖춰졌는지 한 화면에.

숫자는 저장하지 않고 기록에서 그때그때 센다. 불량 NCR 은 넣지 않는다 (2026-12-30 사용자 결정) — NCR / 8D 와 협력사 F/U 에서 본다.
심사와 평가는 현장에서 섞어 쓰는 말이라 한 묶음으로 둔다 (2026-12-30 사용자 의견).
세는 기준: ok (기록이 갖춰짐) · wait (기한 안에서 진행 중) · gap (기한이 지났거나 있어야 할 기록이 없음).
요구 사항의 제목 · 근거 · 메모 · 숨김과 직접 더한 요구 사항 (고객사 요구 등) 은 설정 문서의 auditReqs 에 둔다:
{열쇠: {title, src, note, hide, group, status}} — 처음부터 있는 것은 고친 칸만, 더한 것은 'c_…' 열쇠.
근거 조항은 ISO 9001:2015 · IATF 16949:2016 (보충해석 SI 30, 2025-11 까지) 기준이다 (2026-12-30 대조). 화면에서 고칠 수 있다.
협력사의 특별 운임은 SI 19 (2020-10) 로 8.4.2.4 에서 빠져 묻지 않는다.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from . import cert as C
from . import supaudit as SA
from . import rules as R
from .defect_form import uid
from .js import js_trim, or_, s, truthy
from .model import Db
from .ppm import rcv_sum
from .progress import def_label, sup_name
from .sup import sup_stats

KEY = "auditReqs"
GROUPS = [("sa", "협력사 심사 · 평가"), ("etc", "고객사 · 기타 요구 사항")]
MANUAL = [("", "확인 전"), ("ok", "확인함"), ("gap", "보완 필요")]
VIEWS = ("gap", "wait", "none", "ok")
FIELDS = ("title", "src", "note")


@dataclass
class Item:
    """세어진 기록 하나."""
    st: str                      # ok · wait · gap
    who: str                     # 번호 · 이름
    sup: str
    why: str
    go: tuple = ()               # 누르면 (acts.ActRunner)


@dataclass
class Req:
    key: str
    group: str
    title: str
    src: str
    how: str                     # 어떤 기록을 세는지
    note: str = ""
    hide: bool = False
    manual: str | None = None    # 직접 확인하는 요구 사항의 상태 (자동이면 None)
    items: list[Item] = field(default_factory=list)

    def n(self, st: str) -> int:
        return sum(1 for x in self.items if x.st == st)

    @property
    def state(self) -> str:
        """gap · wait · none · ok"""
        if self.manual is not None:
            return self.manual or "none"
        return next((k for k in ("gap", "wait") if self.n(k)), "ok" if self.items else "none")

    @property
    def badge(self) -> tuple[str, str]:
        st = self.state
        if self.manual is not None:
            return dict(MANUAL)[self.manual], {"ok": "ok", "gap": "bad"}.get(st, "mut")
        return {"gap": (f"보완 필요 {self.n('gap')}건", "bad"), "wait": (f"진행 중 {self.n('wait')}건", "warn"),
                "ok": ("기록 갖춤", "ok"), "none": ("기록 없음", "mut")}[st]


# ---- 자동 집계 (해마다) ----
def _defects(db: Db, y: str) -> list[dict]:
    return [d for d in db.defects if s(or_(d.get("date"), "")).startswith(y) and d.get("resp") in ("협력사", "공동")]


def claim(db: Db, y: str) -> list[Item]:
    return [Item("ok" if R.is_done(db, d) else "wait", def_label(d), s(or_(sup_name(db, d.get("supplierId")), "협력사 미정")),
                 s(R.def_stage(db, d).get("label") or ""), ("openLog", d.get("id")))
            for d in _defects(db, y) if R.stage_of(d.get("source")) == 4]


def _last(db: Db, y: str) -> str:
    return min(f"{y}-12-31", db.today)


def grade(db: Db, y: str) -> list[Item]:
    """그 해 입고나 불량이 있는 협력사마다 등급이 나왔는지 (입고수량이 없으면 등급을 낼 수 없음)."""
    out = []
    for x in sup_stats(db, f"{y}-01-01", _last(db, y)):
        if not (truthy(x["rcv"]) or x["cnt"] or x["ncr"]):
            continue
        ok = x["grade"] != "-"
        out.append(Item("ok" if ok else "gap", s(or_(x["s"].get("name"), "")), "", f"등급 {x['grade']}" if ok else "입고수량이 없어 등급을 낼 수 없음",
                        ("go", "sup", {"from": f"{y}-01-01", "to": _last(db, y)})))
    return out


def ppm(db: Db, y: str) -> list[Item]:
    """지난 달까지 달마다 입고수량이 있어 PPM 을 낼 수 있는지. 이번 달은 아직 진행 중. 처음 기록이 있는 달부터 셈."""
    have = {m: any(truthy(rcv_sum(db, sp.get("id"), m)) for sp in db.c["suppliers"]) for m in (f"{y}-{i:02d}" for i in range(1, 13))
            if m <= db.today[:7]}
    first = next((m for m, ok in have.items() if ok), None)
    return [Item("ok" if ok else "wait" if m == db.today[:7] else "gap", m, "", "PPM 집계됨" if ok else "입고수량 없음",
                 ("go", "sup", {"from": m + "-01", "to": m + "-31"})) for m, ok in have.items() if first and m >= first]


def qms(db: Db, y: str) -> list[Item]:
    """그 해 입고나 불량이 있는 협력사 (인증을 적어 둔 협력사도) 마다 품질 인증이 유효한지 (qis/domain/cert.py)."""
    traded = {x["s"].get("id") for x in sup_stats(db, f"{y}-01-01", _last(db, y)) if truthy(x["rcv"]) or x["cnt"]}
    out = []
    for sp in db.c["suppliers"]:
        if not (sp.get("id") in traded or C.certs(sp) or C.na_reason(sp)):
            continue
        st = C.state(db, sp)
        why = " · ".join(x for x in (st.kind, st.t, f"만료일 {st.exp}" if st.exp else "", C.docs_txt(sp) if st.kind and st.key != "nodoc" else "", C.na_reason(sp)) if x)
        out.append(Item("gap" if st.gap else "wait" if st.key == "soon" else "ok", s(or_(sp.get("name"), "")), "", why, ("supCert", sp.get("id"))))
    return out


def _aud(db: Db, a: dict, st: str, why: str) -> Item:
    return Item(st, s(a.get("no") or ""), SA.sup_name(db, a), why, ("saOpen", a.get("id")))


def plan(db: Db, y: str) -> list[Item]:
    return [_aud(db, a, "ok" if a.get("doneDate") else "gap" if db.today > s(a["planDate"]) else "wait",
                 f"계획 {a['planDate']} · " + (f"실시 {a['doneDate']}" if a.get("doneDate") else "실시 전"))
            for a in SA.year_audits(db, y) if a.get("planDate")]


def report(db: Db, y: str) -> list[Item]:
    return [_aud(db, a, "ok" if a.get("reportDocs") else "gap", f"실시 {a['doneDate']} · " + ("보고서 있음" if a.get("reportDocs") else "보고서 없음"))
            for a in SA.audits(db) if s(a.get("doneDate") or "").startswith(y)]


def finding(db: Db, y: str) -> list[Item]:
    out = []
    for a in SA.audits(db):
        if SA.day_of(a).startswith(y):
            for f in SA.findings(a):
                st = SA.f_state(db, f)
                out.append(Item("ok" if st.key == "done" else "gap" if st.late else "wait", SA.f_no(a, f), SA.sup_name(db, a), st.t,
                                ("saOpen", a.get("id"), f.get("id"))))
    return out


# 열쇠 · 묶음 · 제목 · 근거 (참고) · 세는 기록 · 세는 함수 (None = 직접 확인)
AUTO = [
    ("plan", "sa", "협력사 심사 계획과 실시", "IATF 16949 8.4.2.4.1", "그 해 계획한 심사의 실시일", plan),
    ("report", "sa", "협력사 심사 보고서 보관", "IATF 16949 8.4.2.4.1", "실시한 심사의 보고서 첨부", report),
    ("finding", "sa", "협력사 심사 지적 개선", "IATF 16949 8.4.2.5 · 10.2.3 a)", "심사 지적의 회신과 종결", finding),
    ("crit", "sa", "협력사 심사 기준 문서", "IATF 16949 8.4.2.4.1", "종류 · 주기 · 범위를 정한 문서를 직접 확인", None),
    ("auditor", "sa", "협력사 심사원 자격", "IATF 16949 7.2.4", "심사원의 자격 기록을 직접 확인", None),
    ("grade", "sa", "협력사 품질 등급", "ISO 9001 8.4.1 · IATF 16949 8.4.2.4", "거래한 협력사의 품질 등급", grade),
    ("ppm", "sa", "납품 품질 지표", "IATF 16949 8.4.2.4 a)", "달마다 입고수량과 PPM", ppm),
    ("claim", "sa", "고객 영향", "IATF 16949 8.4.2.4 b)", "고객에서 나온 협력사 귀책 불량의 처리", claim),
    ("deliv", "sa", "납기 준수", "IATF 16949 8.4.2.4 c)", "QIS 에 기록이 없어 직접 확인", None),
    ("qms", "sa", "협력사 품질경영시스템 수준", "IATF 16949 8.4.2.3", "거래한 협력사의 품질 인증 (ISO 9001 · IATF 16949) 과 만료일", qms),
]


def _saved(settings: dict) -> dict:
    v = settings.get(KEY)
    return {k: x for k, x in v.items() if isinstance(x, dict)} if isinstance(v, dict) else {}


def _man(x: dict, y: str) -> str:
    """직접 확인한 상태 — 해마다 따로."""
    v = x.get("status")
    v = v.get(y) if isinstance(v, dict) else ""
    return v if v in ("ok", "gap") else ""


def reqs(db: Db, y: str, hidden: bool = False) -> list[Req]:
    sv = _saved(db.settings)
    out = []
    for k, g, title, src, how, fn in AUTO:
        x = sv.get(k, {})
        r = Req(k, g, s(x.get("title") or title), s(x["src"] if "src" in x else src), how, s(x.get("note") or ""), bool(x.get("hide")),
                None if fn else _man(x, y))
        if fn and (hidden or not r.hide):
            r.items = fn(db, y)
        out.append(r)
    out += [Req(k, "etc", s(x.get("title") or ""), s(x.get("src") or ""), "직접 확인", s(x.get("note") or ""), bool(x.get("hide")), _man(x, y))
            for k, x in sv.items() if k.startswith("c_")]
    order = [g for g, _ in GROUPS]
    return sorted((r for r in out if hidden or not r.hide), key=lambda r: order.index(r.group))


def kpis(rs: list[Req]) -> dict:
    n = {v: sum(1 for r in rs if r.state == v) for v in VIEWS}
    gaps = sum(r.n("gap") for r in rs)
    return {"gap": {"l": "보완 필요", "v": n["gap"], "s": f"빠지거나 늦은 기록 {gaps}건", "cls": "bad" if n["gap"] else ""},
            "wait": {"l": "진행 중", "v": n["wait"], "s": "기한 안에서 진행", "cls": ""},
            "none": {"l": "기록 없음 · 확인 전", "v": n["none"], "s": "해당 기록이 없는 요구 사항", "cls": "warn" if n["none"] else ""},
            "ok": {"l": "기록 갖춤", "v": n["ok"], "s": f"요구 사항 {len(rs)}개 가운데", "cls": "ok" if n["ok"] else ""}}


def years(db: Db) -> list[str]:
    ys = {db.today[:4]}
    ys |= {s(or_(d.get("date"), ""))[:4] for d in db.defects} | {SA.day_of(a)[:4] for a in SA.audits(db)}
    return sorted((y for y in ys if len(y) == 4 and y.isdecimal() and y > "1999"), reverse=True)


# ---- 고치기 (설정 문서 한 벌을 돌려줌) ----
def save(db: Db, key: str | None, v: dict, y: str, new_id: str | None = None) -> tuple[list, str, str]:
    """v: {title, src, note, hide, status}. 돌려줌: (저장할 것, 오류 글, 열쇠). 다른 설정은 그대로."""
    title = js_trim(s(v.get("title") or ""))
    if not title:
        return [], "요구 사항을 적으세요.", ""
    st = copy.deepcopy(db.settings)
    box = st[KEY] = _saved(st)
    key = key or "c_" + (new_id or uid())
    x = dict(box.get(key) or {})
    x.update({k: js_trim(s(v.get(k) or "")) for k in FIELDS})
    x["hide"] = bool(v.get("hide"))
    if "status" in v:
        old = x.get("status")
        x["status"] = {**(old if isinstance(old, dict) else {}), y: v["status"]}
    base = next((a for a in AUTO if a[0] == key), None)
    if base:                                     # 고치지 않은 칸은 두지 않음 — 뒤에 기본 글이 바뀌면 따라가게
        for k, dv in (("title", base[2]), ("src", base[3])):
            if x[k] == dv:
                x.pop(k)
    box[key] = x
    return [("doc", "settings", st)], "", key


def delete(db: Db, key: str) -> list:
    st = copy.deepcopy(db.settings)
    box = st[KEY] = _saved(st)
    box.pop(key, None)
    return [("doc", "settings", st)]
