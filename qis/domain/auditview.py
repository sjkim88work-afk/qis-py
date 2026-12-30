"""심사 현황 (v6.1 에 없음 — 2026-12-30 사용자 요청) — 2자 · 3자 심사에서 묻는 요구 사항마다 QIS 기록이 얼마나 갖춰졌는지 한 화면에.

숫자는 저장하지 않고 기록에서 그때그때 센다. 불량 NCR 과 2자 심사 지적은 서로 다른 탭에서 따로 세고 합치지 않는다.
세는 기준: ok (기록이 갖춰짐) · wait (기한 안에서 진행 중) · gap (기한이 지났거나 있어야 할 기록이 없음).
요구 사항의 제목 · 근거 · 메모 · 숨김과 직접 더한 요구 사항 (고객사 요구 등) 은 설정 문서의 auditReqs 에 둔다:
{열쇠: {title, src, note, hide, group, status}} — 처음부터 있는 것은 고친 칸만, 더한 것은 'c_…' 열쇠.
근거 조항은 ISO 9001:2015 · IATF 16949:2016 (보충해석 SI 30, 2025-11 까지) 기준이다 (2026-12-30 대조). 화면에서 고칠 수 있다.
협력사의 특별 운임은 SI 19 (2020-10) 로 8.4.2.4 에서 빠져 묻지 않는다.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from . import supaudit as SA
from . import rules as R
from .defect_form import uid
from .js import js_trim, num, or_, s, truthy
from .model import Db
from .ppm import rcv_sum
from .progress import def_label, ncr_hand_closed, sup_name
from .sup import sup_stats

KEY = "auditReqs"
GROUPS = [("sa", "2자 심사"), ("ncr", "불량 NCR"), ("sup", "협력사 평가"), ("etc", "고객사 · 기타 요구 사항")]
# 화면의 탭 — 2자 심사 지적과 불량 NCR 을 한 표 · 한 숫자로 섞지 않음 (2026-12-30)
TABS = [("sa", "2자 심사", ("sa",)), ("ncr", "불량 NCR · 협력사 평가", ("ncr", "sup")), ("etc", "고객사 · 기타 요구 사항", ("etc",))]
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
def _ncrs(db: Db, y: str) -> list[dict]:
    """그 해 발행한 불량 NCR — '공정 감사' 근거 NCR 은 불량이 아니라 뺌."""
    return [n for n in db.ncrs if s(or_(n.get("issueDate"), "")).startswith(y) and n.get("basis") != "공정 감사"]


def _ncr_item(db: Db, n: dict, st: str, why: str) -> Item:
    return Item(st, s(or_(n.get("no"), "번호 없음")), s(or_(sup_name(db, n.get("supplierId")), "협력사 미정")), why, ("editNcr", n.get("id")))


def _ended(db: Db, n: dict) -> bool:
    return R.ncr_status(n) == "종결" or ncr_hand_closed(db, n)


def _defects(db: Db, y: str) -> list[dict]:
    return [d for d in db.defects if s(or_(d.get("date"), "")).startswith(y) and d.get("resp") in ("협력사", "공동")]


def disp(db: Db, y: str) -> list[Item]:
    out = []
    for d in _defects(db, y):
        miss = [lab for k, lab in (("type", "불량 유형"), ("disposition", "처리 방법")) if not truthy(d.get(k))] + ([] if num(d.get("qty")) else ["수량"])
        st = "ok" if not miss else "gap" if R.is_done(db, d) else "wait"
        out.append(Item(st, def_label(d), s(or_(sup_name(db, d.get("supplierId")), "협력사 미정")),
                        "없음: " + ", ".join(miss) if miss else "기록 있음", ("editDefect", d.get("id"))))
    return out


def contain(db: Db, y: str) -> list[Item]:
    out = []
    for n in _ncrs(db, y):
        if n.get("reqType") == "단순 통보" or not R.ncr_notified(n) or not (truthy(n.get("d3Due")) or truthy(n.get("d3Date"))):
            continue
        if truthy(n.get("d3Date")):
            out.append(_ncr_item(db, n, "ok", f"봉쇄 회신 {n['d3Date']}"))
        else:
            late = _ended(db, n) or (truthy(n.get("d3Due")) and db.today > s(n["d3Due"]))
            out.append(_ncr_item(db, n, "gap" if late else "wait", f"봉쇄 회신 없음 · 기한 {s(or_(n.get('d3Due'), '없음'))}"))
    return out


def cause(db: Db, y: str) -> list[Item]:
    out = []
    for n in _ncrs(db, y):
        if n.get("reqType") == "단순 통보":
            continue
        st = R.ncr_status(n)
        if not R.ncr_notified(n):
            out.append(_ncr_item(db, n, "gap" if R.notify_late(db, n) or _ended(db, n) else "wait", "협력사 통보 전"))
        elif st == "보완요청":
            due = R.resub_due(db, n)
            out.append(_ncr_item(db, n, "gap" if due and db.today > due else "wait", f"보완 대책서 대기 · 기한 {due or '없음'}"))
        elif not truthy(n.get("replyDate")):
            late = _ended(db, n) or (truthy(n.get("dueDate")) and db.today > s(n["dueDate"]))
            out.append(_ncr_item(db, n, "gap" if late else "wait", f"대책서 회신 없음 · 기한 {s(or_(n.get('dueDate'), '없음'))}"))
        elif not n.get("replyDocs"):
            out.append(_ncr_item(db, n, "gap", f"회신 {n['replyDate']} · 대책서 파일 없음"))
        else:
            out.append(_ncr_item(db, n, "ok", f"회신 {n['replyDate']} · 파일 있음"))
    return out


def effect(db: Db, y: str) -> list[Item]:
    out = []
    for n in _ncrs(db, y):
        if n.get("reqType") == "단순 통보" or not (truthy(n.get("approvedDate")) or truthy(n.get("verifyDate"))):
            continue
        v = R.vf_info(db, n)
        if v["k"] == "ok":
            out.append(_ncr_item(db, n, "ok", f"검증 {n['verifyDate']}"))
        elif v["k"] == "ng":
            out.append(_ncr_item(db, n, "gap", "검증 무효 · 재대책 필요"))
        else:
            out.append(_ncr_item(db, n, "gap" if v["k"] == "late" or _ended(db, n) else "wait",
                                 f"검증 기록 없음 · 기한 {s(or_(n.get('verifyDue'), '없음'))}"))
    return out


def conc(db: Db, y: str) -> list[Item]:
    """특채 — NCR 의 특채 승인과 승인 문서, NCR 에 특채 기록이 없는 특채 처리 불량."""
    out, seen = [], set()
    for n in _ncrs(db, y):
        c = n.get("concession")
        if c not in ("특채 진행", "특채 승인"):
            continue
        seen.update(n.get("defectIds") or [])
        if c == "특채 승인":
            out.append(_ncr_item(db, n, "ok" if n.get("concDocs") else "gap", "특채 승인 · " + ("승인 문서 있음" if n.get("concDocs") else "승인 문서 없음")))
        else:
            out.append(_ncr_item(db, n, "gap" if _ended(db, n) else "wait", "특채 진행 · 고객 승인 전"))
    for d in _defects(db, y):
        if d.get("disposition") == "특채" and d.get("id") not in seen:
            out.append(Item("gap" if R.is_done(db, d) else "wait", def_label(d), s(or_(sup_name(db, d.get("supplierId")), "협력사 미정")),
                            "NCR 에 특채 승인 기록 없음", ("editDefect", d.get("id"))))
    return out


def prevent(db: Db, y: str) -> list[Item]:
    """승인한 8D 의 마지막 평가에서 D7 (PFMEA · 관리계획서 개정, 유사 품목 수평전개) 이 충족인지."""
    out = []
    for n in _ncrs(db, y):
        ev = [e for e in (n.get("evals") or []) if isinstance(e, dict) and R.eval_done(e)]
        if not truthy(n.get("approvedDate")) or not ev or R.ev_items(ev[-1]) is not R.EVAL_ITEMS:
            continue
        v = ev[-1]["sc"]["d7"]
        out.append(_ncr_item(db, n, "ok" if v == 1 else "gap", "D7 재발방지 평가 " + next((lab for x, _, lab in R.EV_LV if x == v), "미흡")))
    return out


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


def _aud(db: Db, a: dict, st: str, why: str) -> Item:
    return Item(st, s(a.get("no") or ""), SA.sup_name(db, a), why, ("saOpen", a.get("id")))


def plan(db: Db, y: str) -> list[Item]:
    return [_aud(db, a, "ok" if a.get("doneDate") else "gap" if db.today > s(a["planDate"]) else "wait",
                 f"계획 {a['planDate']} · " + (f"실시 {a['doneDate']}" if a.get("doneDate") else "실시 전"))
            for a in SA.audits(db) if s(a.get("planDate") or "").startswith(y)]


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
    ("disp", "ncr", "부적합 내용과 처리 결정", "ISO 9001 8.7.2", "협력사 귀책 불량의 유형 · 수량 · 처리 방법", disp),
    ("contain", "ncr", "부적합품 봉쇄", "ISO 9001 8.7.1 · IATF 16949 10.2.3 b)", "NCR 의 D3 봉쇄 회신", contain),
    ("conc", "ncr", "특채의 고객 승인", "ISO 9001 8.7.2 c) · IATF 16949 8.7.1.1", "특채로 처리한 불량과 NCR 의 승인 문서", conc),
    ("notify", "ncr", "출하된 부적합의 고객 통보", "IATF 16949 8.7.1.6", "QIS 에 기록이 없어 직접 확인", None),
    ("cause", "ncr", "원인 분석과 시정조치", "ISO 9001 10.2.1 · 10.2.2 · IATF 16949 10.2.3 c) d)", "NCR 의 대책서 회신과 파일", cause),
    ("effect", "ncr", "시정조치 효과 확인", "ISO 9001 10.2.1 d) · IATF 16949 10.2.3 e)", "승인한 NCR 의 유효성 검증", effect),
    ("prevent", "ncr", "재발 방지 · 문서 개정", "IATF 16949 10.2.3 d) f)", "승인한 8D 의 D7 재발방지 평가", prevent),
    ("grade", "sup", "협력사 평가", "ISO 9001 8.4.1 · IATF 16949 8.4.2.4", "거래한 협력사의 품질 등급", grade),
    ("ppm", "sup", "납품 품질 지표", "IATF 16949 8.4.2.4 a)", "달마다 입고수량과 PPM", ppm),
    ("claim", "sup", "고객 영향", "IATF 16949 8.4.2.4 b)", "고객에서 나온 협력사 귀책 불량의 처리", claim),
    ("deliv", "sup", "납기 준수", "IATF 16949 8.4.2.4 c)", "QIS 에 기록이 없어 직접 확인", None),
    ("qms", "sup", "협력사 품질경영시스템 수준", "IATF 16949 8.4.2.3", "협력사마다 인증 현황과 목표 수준을 직접 확인", None),
    ("crit", "sa", "2자 심사 기준 문서", "IATF 16949 8.4.2.4.1", "종류 · 주기 · 범위를 정한 문서를 직접 확인", None),
    ("auditor", "sa", "2자 심사원 자격", "IATF 16949 7.2.4", "심사원의 자격 기록을 직접 확인", None),
    ("plan", "sa", "2자 심사 계획과 실시", "IATF 16949 8.4.2.4.1", "그 해 계획한 심사의 실시일", plan),
    ("report", "sa", "2자 심사 보고서 보관", "IATF 16949 8.4.2.4.1", "실시한 심사의 보고서 첨부", report),
    ("finding", "sa", "2자 심사 지적 개선", "IATF 16949 8.4.2.5 · 10.2.3 a)", "심사 지적의 회신과 종결", finding),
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
    ys |= {s(or_(n.get("issueDate"), ""))[:4] for n in db.ncrs} | {s(or_(d.get("date"), ""))[:4] for d in db.defects} | {SA.day_of(a)[:4] for a in SA.audits(db)}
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
