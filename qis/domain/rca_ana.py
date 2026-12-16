"""RCA 원인분석 도구 (워크시트) — v6.1 (qis-desktop 6fe15b7) 27b-rca-analysis.js 와 27a 의 TOOLS · REC · GUIDE.

보이는 것: 원인분석 탭의 '분석 도구 고르기' (상황 · 도구 카드 · 권장 표시) 와 워크시트 9가지 (5 Why · Is/Is Not · Timeline · 변화점 · 특성요인도 ·
FTA · Logic Tree · C&E Matrix · ETA) 의 칸 · 계산 (FTA 최상위 확률 · C&E 총점 · 순위 · ETA 경로별 확률) · 단추.
칸 하나는 {p: 경로, v: 값, ph: 안내} (고르기는 o: 목록 · st: 글자색, 체크는 ck) — v6 data-path 그대로.
하는 일: 워크시트 추가 · 접기 · 작성 방법 접기 · 삭제, 줄 추가 · 줄 지우기 (FTA · Logic 은 아래 가지까지), 칸 고치기 (setPath), 결론을 원인 칸으로 옮기기.
저장은 rca_case 와 같은 묶음 (사본 → v6 save() 의 맞춤 → 바뀐 기록만). 결과가 v6.1 과 같은지는 tests/test_rca_ana_golden.py.
"""
from __future__ import annotations

import copy
import math
import re
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal

from . import Db
from .js import has, js_str, js_trim, num, or_, truthy
from .rca_case import Done, _Ctx, need_esc, need_occ

TOOLS = [
    {"key": "5why", "name": "5 Why", "lv": "기본", "when": "단순·반복 불량. 원인이 한 줄기로 이어질 때", "how": [
        "문제를 한 문장으로 정의합니다 (무엇이 · 어디서 · 얼마나).",
        '"왜?"에 추측이 아닌 확인된 사실로 답하고, 그 답을 다음 "왜?"의 대상으로 삼습니다. 질문 칸은 앞 답을 받아 자동으로 바뀝니다.',
        "작업자 실수가 아니라 관리 가능한 원인(설비·방법·기준·시스템)에 닿으면 멈춥니다. 보통 3~5단계입니다.",
        "발생(왜 만들어졌나)과 유출(왜 못 걸렀나)을 따로 씁니다.",
        '거꾸로 읽기 검증: 마지막 답부터 "그래서"로 이어 읽어 문제까지 논리가 닿는지 확인합니다.']},
    {"key": "isnot", "name": "Is / Is Not", "lv": "기본", "when": "원인 범위가 불분명할 때. 정상인 것과 비교해 후보를 좁힘", "how": [
        "IS에는 불량이 나타난 대상·위치·시점·양을, IS NOT에는 나타날 수 있었는데 나타나지 않은 것을 씁니다.",
        "두 칸의 차이점을 적습니다. 원인은 이 차이 안에 있습니다.",
        "차이점마다 가능한 원인을 적고, 아래 원인 후보 표로 옮겨 검증 방법을 정합니다.",
        "검증 결과가 ○인 후보만 결론에 씁니다."]},
    {"key": "timeline", "name": "Timeline", "lv": "기본", "when": "언제부터 이상이 생겼는지 시간 순서로 재현할 때", "how": [
        "정상이던 마지막 시점부터 불량 발견 시점까지 사건을 시간 순으로 적습니다.",
        "생산·검사·설비 정비·자재 입고·인원 변경 기록을 함께 모읍니다.",
        "정상 → 이상으로 바뀐 경계 구간을 찾고, 그 사이 변화를 아래 변화점 표에 적습니다."]},
    {"key": "change", "name": "변화점 (4M+1E)", "lv": "기본", "when": "어느 시점 이후 갑자기 불량이 생겼을 때", "how": [
        "불량 발생 전후를 기준으로 사람·설비·자재·방법·환경의 변화 전/후를 적습니다.",
        '변화가 없는 항목은 "변화 없음"으로 명시합니다. 빈칸은 확인하지 않은 것입니다.',
        "영향도 상 항목부터 재현 시험이나 데이터로 확인하고 결과를 ○ / ×로 남깁니다.",
        "협력사 부품이면 4M 변경 신고 이력과 대조합니다. 신고 없이 바뀐 항목이 있으면 그 자체로 부적합입니다."]},
    {"key": "fishbone", "name": "특성요인도", "lv": "기본", "when": "원인 후보를 빠짐없이 펼쳐 볼 때 (팀 브레인스토밍)", "how": [
        "결과(특성)를 한 문장으로 씁니다.",
        "6M 분류별로 생각나는 원인을 모두 적습니다. 이 단계에서는 거르지 않습니다.",
        '현장·데이터로 확인해 "검증-원인" 또는 "기각"으로 표시합니다.',
        '"검증-원인" 항목은 5 Why 워크시트를 추가해 더 파고듭니다.']},
    {"key": "fta", "name": "FTA 고장나무", "lv": "심화", "when": "여러 원인이 겹쳐야 생기는 복합 고장. AND/OR 구조 파악", "how": [
        "최상위 사건(Top event)을 정의합니다.",
        "바로 아래 원인들을 적고, 그 원인들이 모두 있어야 생기면 AND, 하나만 있어도 생기면 OR를 고릅니다.",
        '"+ 하위"로 더 나눌 수 없는 기본 원인까지 내려갑니다. 하위가 없는 칸이 기본 원인이 됩니다.',
        "기본 원인에 발생 확률(%)을 모두 넣으면 최상위 확률이 계산됩니다. AND 아래 원인은 하나만 막아도 사건이 막히므로 대책 대상으로 좋습니다."]},
    {"key": "logic", "name": "Logic Tree", "lv": "심화", "when": "문제를 MECE로 분해해 검증 대상을 정할 때", "how": [
        "분해 기준(4M+1E, 공정 단계, 구성품)을 먼저 정합니다.",
        "같은 수준의 가지끼리 겹치지 않고(ME), 합치면 빠짐없게(CE) 나눕니다.",
        "가지마다 가능성을 판단하고, 가능성이 높은 가지만 한 단계 더 나눕니다.",
        "끝 가지를 검증해 원인확인 / 기각을 표시합니다."]},
    {"key": "cem", "name": "C&E Matrix", "lv": "심화", "when": "원인 후보가 많아 우선순위를 점수로 정해야 할 때", "how": [
        "결과 항목(Y)과 중요도(1~10)를 정합니다.",
        "원인 후보(X)마다 각 Y와의 관계를 9(강) · 3(중) · 1(약) · 0(없음)으로 매깁니다.",
        "총점 = Σ(관계 × 중요도)가 자동 계산되고 순위가 매겨집니다.",
        "상위 원인부터 검증하거나 대책을 세웁니다."]},
    {"key": "eta", "name": "ETA 사건나무", "lv": "심화", "when": "불량이 어느 검출 단계를 뚫고 유출되는지 볼 때 (유출 원인)", "how": [
        "초기 사건(예: 치수 불량 발생)과 그 발생률(%)을 적습니다.",
        "그 뒤의 방어 단계(공정검사, 출하검사, 수입검사 등)를 순서대로 적고, 단계별로 불량을 놓칠 확률(%)을 넣습니다.",
        "경로별 확률이 계산됩니다. 고객 유출 확률을 가장 크게 줄이는 방어 단계를 강화 대상으로 정합니다."]},
]
TOOL_KEYS = [t["key"] for t in TOOLS]
REC = {"TIER 1": ["5why", "isnot", "timeline", "change"], "TIER 2": ["5why", "isnot", "change", "fishbone", "fta", "cem"],
       "TIER 3": ["fishbone", "fta", "logic", "cem", "eta", "5why"]}
GUIDE = [("갑자기 생겼다", "change"), ("언제부터인지 모른다", "timeline"), ("범위가 애매하다", "isnot"), ("원인이 한 줄기다", "5why"),
         ("후보를 다 펼쳐야 한다", "fishbone"), ("여러 원인이 겹친다", "fta"), ("후보가 너무 많다", "cem"), ("왜 못 걸렀나", "eta")]
PICK_HEAD = "분석 도구 고르기"
PICK_HINT = "상황을 누르거나 도구 카드를 누르면 워크시트가 추가됩니다"
CONCL_HEAD = "원인 결론"
CONCL_HINT = "워크시트 결론을 버튼으로 옮기거나 직접 씁니다"
NOTHING = "옮길 내용이 없습니다. 먼저 워크시트를 작성하세요."
ALREADY = "이미 반영된 내용입니다."
APPLIED = "원인 결론에 반영했습니다."
DELETED = "워크시트를 삭제했습니다"
RED_B = "color:var(--red);font-weight:600"
CAUSE_TO = {"CauseOccur": "발생 원인", "CauseEscape": "유출 원인", "CauseSystem": "시스템 원인"}
FB_CATS = ["사람", "설비", "자재", "방법", "측정", "환경"]
CHG_CATS = ["사람", "설비", "자재", "방법", "환경"]
ISNOT_ROWS = [("what", "무엇", "어떤 불량인가?"), ("what2", "무엇", "어떤 부품·모델인가?"), ("where", "어디", "어느 공정인가?"), ("where2", "어디", "어느 설비·위치인가?"),
              ("when", "언제", "처음 발생한 시점은?"), ("when2", "언제", "시간대·교대·로트는?"), ("much", "얼마나", "불량 수량은?"), ("much2", "얼마나", "빈도·추세는?")]
R5 = ["", "", "", "", ""]


def tool_of(k) -> dict:
    """v6 toolOf — 모르는 도구면 이름은 그 값 그대로, 작성 방법 없음."""
    return next((t for t in TOOLS if t["key"] == k), {"key": k, "name": k, "lv": "", "how": []})


def blank(key: str) -> dict:
    """v6 blankAna 의 도구별 빈 칸."""
    D = {
        "5why": {"problem": "", "occ": list(R5), "esc": list(R5), "evidence": ""},
        "isnot": {"rows": {}, "cands": [{"cause": "", "basis": "", "method": "", "result": ""}]},
        "timeline": {"period": "", "rows": [{"t": "", "ev": "", "who": "", "st": "정상", "note": ""}],
                     "changes": [{"t": "", "what": "", "m4": "", "impact": "", "cause": ""}]},
        "change": {"items": [{"cat": c, "item": i, "before": "", "after": "", "impact": "", "check": ""} for c, i in [
            ("사람", "작업자"), ("사람", "숙련도 · 교대"), ("설비", "설비 · 금형 · 치구"), ("설비", "공정 파라미터"), ("자재", "원자재 Lot"),
            ("자재", "원자재 협력사 · 2차 협력사"), ("방법", "작업 방법 · 순서"), ("방법", "검사 기준 · 방법"), ("환경", "온도 · 습도")]]},
        "fishbone": {"effect": "", "rows": []},
        "fta": {"top": "", "gate": "OR", "nodes": [], "nid": 0},
        "logic": {"problem": "", "basis": "4M+1E", "nodes": [], "nid": 0, "mece1": False, "mece2": False},
        "cem": {"ys": [{"name": "불량률", "w": "10"}, {"name": "고객 영향", "w": "9"}, {"name": "재발 가능성", "w": "8"}],
                "xs": [{"name": "", "s": ["", "", ""]} for _ in range(3)]},
        "eta": {"ie": "", "pie": "", "sfs": [{"name": "공정 내 검사", "pf": ""}, {"name": "출하검사", "pf": ""}, {"name": "고객 수입검사", "pf": ""}]},
    }
    return copy.deepcopy(D[key])


# ---- 값 · 글자 (JavaScript 처럼) ----
def jstr(v) -> str:
    """String(v ?? '') — 화면 칸에 들어가는 글자."""
    if v is None:
        return ""
    if isinstance(v, list):
        return ",".join(jstr(x) for x in v)
    if isinstance(v, dict):
        return "[object Object]"
    return js_str(v)


def _S(d: dict, k: str) -> str:
    """String(d[k]) — 없으면 'undefined', null 이면 'null' (가지의 부모 · 번호 비교)."""
    if not isinstance(d, dict) or k not in d:
        return "undefined"
    v = d[k]
    return "null" if v is None else jstr(v)


def _get(o, k):
    if isinstance(o, dict):
        return o.get(k)
    if isinstance(o, list) and isinstance(k, int) and 0 <= k < len(o):
        return o[k]
    return None


def _list(v) -> list:
    return v if isinstance(v, list) else []


def IN(path: str, v, ph: str = "") -> dict:
    """<input type=text> — 값의 줄바꿈은 빠짐 (브라우저가 지움)."""
    return {"p": path, "v": jstr(v).replace("\r", "").replace("\n", ""), "ph": ph}


def TA(path: str, v, ph: str = "") -> dict:
    t = jstr(v).replace("\r\n", "\n").replace("\r", "\n")
    return {"p": path, "v": t[1:] if t.startswith("\n") else t, "ph": ph}


def SE(path: str, opts: list, v, st: str = "") -> dict:
    """v6 czOptHTML — 목록에 없는 값이면 끝에 덧붙임. 고른 것이 없으면 첫 값."""
    L = [[x[0], x[1]] if isinstance(x, (list, tuple)) else [x, x] for x in opts]
    if has(v) and not any(jstr(a) == jstr(v) for a, _ in L):
        L.append([v, v])
    o = [[jstr(a), jstr(b) if truthy(b) else "-"] for a, b in L]
    cur = jstr(v)
    sel = [a for a, _ in o if a == cur]
    return {"p": path, "v": sel[-1] if sel else (o[0][0] if o else ""), "o": o, "st": st}


def CK(path: str, v) -> dict:
    return {"p": path, "ck": truthy(v)}


def _btn(act, kind="", parent="", lst="", i="", cat="", src="", to="", label="") -> list:
    return [act, kind, parent, lst, i, cat, src, to, label]


def XB(lst: str, i: int) -> list:
    return _btn("anaDel", lst=lst, i=str(i), label="✕")


def RB(kind: str, label: str, parent: str = "", cat: str = "") -> list:
    return _btn("anaAdd", kind=kind, parent=parent, cat=cat, label=label)


def _fixed(v: float, n: int) -> str:
    """Number.prototype.toFixed(n)."""
    d = Decimal(abs(v)).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP)
    s = f"{d:f}"
    return ("-" + s) if v < 0 and d != 0 else s


def _expo(v: float, n: int = 2) -> str:
    """Number.prototype.toExponential(n)."""
    d = Decimal(abs(v))
    e = d.adjusted()
    m = d.scaleb(-e).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP)
    if m >= 10:
        m, e = (m / 10).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP), e + 1
    return ("-" if v < 0 else "") + f"{m:f}" + "e" + ("+" if e >= 0 else "-") + str(abs(e))


def fmt_p(p) -> str:
    """v6 fmtP — 확률을 % 글자로."""
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return "-"
    v = p * 100
    if v >= 1:
        return _fixed(v, 1) + "%"
    if v >= 0.01:
        return _fixed(v, 3) + "%"
    if v == 0:
        return "0%"
    return _expo(v) + "%"


# ---- FTA · Logic Tree ----
def fta_prob(a: dict, nid, seen: frozenset = frozenset()):
    """v6 ftaProb — 하위가 없으면 그 칸의 확률, 있으면 AND (곱) · OR (1 - Π(1 - p)). 모르면 None."""
    nodes = [n for n in _list(a.get("nodes")) if isinstance(n, dict)]
    sid = nid if isinstance(nid, str) else jstr(nid)
    kids = [n for n in nodes if _S(n, "parent") == sid]
    if not kids or sid in seen:
        n = next((m for m in nodes if _S(m, "id") == sid), None)
        return num(n.get("p")) / 100 if n and has(n.get("p")) else None
    ps = [fta_prob(a, _S(k, "id"), seen | {sid}) for k in kids]
    if any(p is None for p in ps):
        return None
    if sid == "TOP":
        gate = a.get("gate")
    else:
        gate = or_((next((m for m in nodes if _S(m, "id") == sid), None) or {}).get("gate"), "OR")
    if gate == "AND":
        r = 1
        for p in ps:
            r = r * p
        return r
    r = 1
    for p in ps:
        r = r * (1 - p)
    return 1 - r


def _tree(a: dict, fta: bool) -> tuple[list, list]:
    """v6 treeHTML — 가지 줄 (깊이 · 기본원인 · 칸) 과 단추 (+ 하위 · ✕) 를 그린 순서대로."""
    nodes = _list(a.get("nodes"))
    rows, btns = [], []

    def rec(pid: str, depth: int, seen: frozenset) -> None:
        for i, n in enumerate(nodes):
            if not isinstance(n, dict) or _S(n, "parent") != pid:
                continue
            me = _S(n, "id")
            leaf = not any(isinstance(m, dict) and _S(m, "parent") == me for m in nodes)
            lab = IN(f"nodes.{i}.label", n.get("label"), ("원인" if leaf else "중간 사건") if fta else "가지")
            if fta:
                mid = IN(f"nodes.{i}.p", n.get("p"), "확률 %") if leaf else SE(f"nodes.{i}.gate", [["OR", "OR 게이트"], ["AND", "AND 게이트"]], n.get("gate"))
            else:
                mid = SE(f"nodes.{i}.likely", [["", "가능성"], ["상", "가능성 상"], ["중", "가능성 중"], ["하", "가능성 하"]], n.get("likely"))
            v = SE(f"nodes.{i}.v", [["", "미검증"], ["원인확인", "원인확인"], ["기각", "기각"]], n.get("v"), RED_B if n.get("v") == "원인확인" else "")
            rows.append({"d": depth, "leaf": fta and leaf, "i": i, "id": me, "c": [lab, mid, v]})
            btns.extend([RB("node", "+ 하위", parent=jstr(n.get("id"))), XB("nodes", i)])
            if me not in seen:
                rec(me, depth + 1, seen | {me})
    rec("TOP", 0, frozenset({"TOP"}))
    return rows, btns


# ---- 워크시트 ----
def _body(a: dict) -> tuple[dict, list]:
    """도구별 칸 · 계산 · 단추 (v6 WS[a.tool])."""
    t = a.get("tool")
    if t == "5why":
        def chain(k, first):
            arr = _list(a.get(k))
            return [{"q": first if i == 0 else "왜 「" + jstr(or_(arr[i - 1], "앞의 답")) + "」인가?", "c": [IN(f"{k}.{i}", v)]} for i, v in enumerate(arr)]
        return {"problem": IN("problem", a.get("problem"), "무엇이 · 어디서 · 얼마나"), "occ": chain("occ", "왜 이 불량이 만들어졌는가?"),
                "esc": chain("esc", "왜 검출되지 않고 넘어갔는가?"), "evidence": IN("evidence", a.get("evidence"))}, []
    if t == "isnot":
        r = a.get("rows") if isinstance(a.get("rows"), dict) else {}
        rows = [{"g": g, "q": q, "c": [IN(f"rows.{k}.{f}", _get(r.get(k) if isinstance(r.get(k), dict) else {}, f)) for f in ("is", "isnot", "diff", "cause")]}
                for k, g, q in ISNOT_ROWS]
        cands = [{"n": str(i + 1), "c": [IN(f"cands.{i}.cause", _get(x, "cause")), IN(f"cands.{i}.basis", _get(x, "basis")), IN(f"cands.{i}.method", _get(x, "method")),
                                         SE(f"cands.{i}.result", [["", "미검증"], ["○", "○ 원인"], ["×", "× 기각"]], _get(x, "result"))]}
                 for i, x in enumerate(_list(a.get("cands")))]
        return {"rows": rows, "cands": cands}, [XB("cands", i) for i in range(len(cands))] + [RB("cand", "+ 후보 추가")]
    if t == "timeline":
        rows = [[IN(f"rows.{i}.t", _get(x, "t")), IN(f"rows.{i}.ev", _get(x, "ev")), IN(f"rows.{i}.who", _get(x, "who")),
                 SE(f"rows.{i}.st", ["정상", "이상", "불량"], _get(x, "st"),
                    "color:var(--red)" if _get(x, "st") == "불량" else "color:var(--amb)" if _get(x, "st") == "이상" else ""),
                 IN(f"rows.{i}.note", _get(x, "note"))] for i, x in enumerate(_list(a.get("rows")))]
        chs = [[IN(f"changes.{i}.t", _get(x, "t")), IN(f"changes.{i}.what", _get(x, "what")),
                SE(f"changes.{i}.m4", ["", "사람", "설비", "자재", "방법", "환경"], _get(x, "m4")),
                SE(f"changes.{i}.impact", ["", "상", "중", "하"], _get(x, "impact")), IN(f"changes.{i}.cause", _get(x, "cause"))]
               for i, x in enumerate(_list(a.get("changes")))]
        return {"period": IN("period", a.get("period"), "예: 10/01 ~ 10/15"), "rows": rows, "changes": chs}, \
            [XB("rows", i) for i in range(len(rows))] + [RB("tl", "+ 사건 추가")] + [XB("changes", i) for i in range(len(chs))] + [RB("tlc", "+ 변화점 추가")]
    if t == "change":
        items = [{"cat": jstr(_get(x, "cat")), "c": [IN(f"items.{i}.item", _get(x, "item")), IN(f"items.{i}.before", _get(x, "before")),
                                                    IN(f"items.{i}.after", _get(x, "after"), "변화 없으면 '변화 없음'"),
                                                    SE(f"items.{i}.impact", ["", "상", "중", "하"], _get(x, "impact")),
                                                    IN(f"items.{i}.check", _get(x, "check"), "○ 원인 / × 기각 + 근거")]}
                 for i, x in enumerate(_list(a.get("items")))]
        return {"items": items}, [XB("items", i) for i in range(len(items))] + [RB("chg", f"+ {k}", cat=k) for k in CHG_CATS]
    if t == "fishbone":
        cats, btns = [], []
        rows = _list(a.get("rows"))
        for k in FB_CATS:
            mine = [(x, i) for i, x in enumerate(rows) if _get(x, "cat") == k]
            cats.append({"cat": k, "n": len(mine), "rows": [[IN(f"rows.{i}.text", _get(x, "text"), "원인"),
                                                            SE(f"rows.{i}.flag", [["", "후보"], ["검증-원인", "검증-원인"], ["기각", "기각"]], _get(x, "flag"),
                                                               RED_B if _get(x, "flag") == "검증-원인" else "")] for x, i in mine]})
            btns += [XB("rows", i) for _, i in mine] + [RB("fb", "+ 원인", cat=k)]
        return {"effect": IN("effect", a.get("effect"), "예: 래치 작동력 상한 초과"), "cats": cats}, btns
    if t == "fta":
        p = fta_prob(a, "TOP")
        tree, tb = _tree(a, True)
        return {"top": IN("top", a.get("top")), "gate": SE("gate", [["OR", "OR — 하나만 있어도 발생"], ["AND", "AND — 모두 있어야 발생"]], a.get("gate")),
                "p": fmt_p(p), "pNote": "기본원인 확률을 모두 넣으면 계산" if p is None else "", "tree": tree,
                "empty": "" if tree else "아래 버튼으로 첫 원인을 추가하세요."}, tb + [RB("node", "+ Top 아래 원인 추가", parent="TOP")]
    if t == "logic":
        tree, tb = _tree(a, False)
        return {"head": [IN("problem", a.get("problem")), SE("basis", ["4M+1E", "공정 단계", "제품 구성요소", "기타"], a.get("basis"))], "tree": tree,
                "empty": "" if tree else "아래 버튼으로 1차 가지를 추가하세요.", "mece": [CK("mece1", a.get("mece1")), CK("mece2", a.get("mece2"))]}, \
            tb + [RB("node", "+ 1차 가지 추가", parent="TOP")]
    if t == "cem":
        ys, xs = _list(a.get("ys")), _list(a.get("xs"))

        def tot(x):
            s = 0
            for j, y in enumerate(ys):
                s = s + num(_get(_get(x, "s"), j)) * num(_get(y, "w"))
            return s
        tots = [tot(x) for x in xs]
        rank: dict[int, object] = {}
        for r, (tt, i) in enumerate(sorted(((tt, i) for i, tt in enumerate(tots)), key=lambda q: -q[0])):
            rank[i] = r + 1 if tt > 0 else ""
        yv = [{"c": [IN(f"ys.{j}.name", _get(y, "name")), SE(f"ys.{j}.w", [str(n) for n in range(1, 11)], _get(y, "w"))], "del": len(ys) > 1}
              for j, y in enumerate(ys)]
        xv = [{"c": [IN(f"xs.{i}.name", _get(x, "name"))] + [SE(f"xs.{i}.s.{j}", ["", "0", "1", "3", "9"], _get(_get(x, "s"), j)) for j in range(len(ys))],
               "tot": jstr(tots[i]), "rank": jstr(rank[i]), "one": rank[i] == 1} for i, x in enumerate(xs)]
        btns = ([XB("ys", j) for j in range(len(ys))] if len(ys) > 1 else []) + [XB("xs", i) for i in range(len(xs))] + [RB("x", "+ 원인 후보")] + \
            ([RB("y", "+ 결과 항목 (Y)")] if len(ys) < 5 else [])
        return {"ys": yv, "xs": xv}, btns
    if t == "eta":
        sfs = _list(a.get("sfs"))
        P0 = num(a.get("pie")) / 100
        carry, paths = P0, []
        for i, s in enumerate(sfs):
            pf = num(_get(s, "pf")) / 100
            det = carry * (1 - pf)
            carry = carry * pf
            paths.append({"label": f"{jstr(or_(_get(s, 'name'), '방어 ' + str(i + 1)))}에서 검출", "p": det, "out": False})
        paths.append({"label": "고객 유출", "p": carry, "out": True})
        ok = has(a.get("pie")) and bool(sfs) and all(has(_get(s, "pf")) for s in sfs)
        return {"head": [IN("ie", a.get("ie"), "예: 그리스 도포량 부족 발생"), IN("pie", a.get("pie"), "예: 2")],
                "sfs": [{"n": str(i + 1), "c": [IN(f"sfs.{i}.name", _get(s, "name")), IN(f"sfs.{i}.pf", _get(s, "pf"), "예: 30")]} for i, s in enumerate(sfs)],
                "ok": ok, "sec": "경로별 결과" + ("" if ok else " 발생률과 놓칠 확률을 모두 넣으면 계산됩니다"),
                "paths": [{"t": [x["label"], fmt_p(x["p"]) if ok else "-", fmt_p(x["p"] / P0) if ok and P0 > 0 else "-"], "out": x["out"]} for x in paths]}, \
            [XB("sfs", i) for i in range(len(sfs))] + [RB("sf", "+ 방어 단계")]
    return {}, []


def ws_view(a: dict) -> dict:
    """워크시트 하나 (v6 wsHTML) — 머리 (이름 · 수준 · 만든 날 · 단추), 접지 않았으면 작성 방법 · 칸 · 결론 · 단추."""
    t = tool_of(a.get("tool"))
    col, hide = truthy(a.get("collapsed")), truthy(a.get("hideHow"))
    head = ([] if col else [_btn("anaToggle", label="작성 방법 보기" if hide else "작성 방법 접기")]) + \
        [_btn("anaToggle", label="펼치기" if col else "접기"), _btn("anaDel", label="삭제")]
    o = {"id": _S(a, "id"), "tool": a.get("tool"), "name": jstr(t["name"]),
         "sub": f"{jstr(t.get('lv') or '')} · {jstr(a.get('created'))}", "head": head, "collapsed": col, "hideHow": hide}
    if col:
        return o
    o["how"] = None if hide else list(t["how"])
    body, btns = _body(a)
    if a.get("tool") == "5why":
        o["concl"] = []
        cb = [_btn("anaApply", src="occ", to="CauseOccur", label="발생 줄기 마지막 답 → 발생 원인"),
              _btn("anaApply", src="esc", to="CauseEscape", label="유출 줄기 마지막 답 → 유출 원인")]
    else:
        o["concl"] = [TA("concl", a.get("concl"), "검증으로 확인된 원인만 씁니다")]
        cb = [_btn("anaApply", src="concl", to=k, label=f"→ {v}에 추가") for k, v in CAUSE_TO.items()]
    o["btns"] = btns + cb
    o["body"] = body
    return o


def recommended(c: dict) -> tuple[list[str], str]:
    """권장 도구와 기준 (유출 분석 또는 TIER)."""
    if need_esc(c) and not need_occ(c):
        return ["eta", "5why", "isnot"], "유출 분석"
    tier = c.get("Tier")
    return (REC.get(tier, []) if isinstance(tier, str) else []), jstr(tier)


def cause_tools(db: Db, c: dict) -> dict | None:
    """원인분석 탭의 도구 고르기 · 워크시트 (v6 causeHTML). 사내 분석 대상이 '없음' 이면 None."""
    if c.get("RcaScope") == "없음":
        return None
    rec, basis = recommended(c)
    L = _list(c.get("Analyses"))
    return {"head": PICK_HEAD, "hint": PICK_HINT + (f" · 권장 표시는 {basis} 기준" if rec else ""), "rec": rec, "basis": basis,
            "guide": [(s, k, tool_of(k)["name"]) for s, k in GUIDE],
            "tools": [{"key": t["key"], "rec": t["key"] in rec, "name": t["name"], "lv": t["lv"], "when": t["when"]} for t in TOOLS],
            "ws_head": f"워크시트 {len(L)}개" if L else "", "ws": [ws_view(a) if isinstance(a, dict) else ws_view({}) for a in L],
            "concl_head": CONCL_HEAD, "concl_hint": CONCL_HINT}


def controls(v) -> list[dict]:
    """워크시트 보기에서 칸 (경로가 있는 것) 만 그린 순서대로."""
    out = []
    if isinstance(v, dict):
        if isinstance(v.get("p"), str) and ("ph" in v or "o" in v or "ck" in v):
            return [v]
        for x in v.values():
            out += controls(x)
    elif isinstance(v, list):
        for x in v:
            out += controls(x)
    return out


# ---- 하는 일 (v6 anaClick · 'ana' 칸 바꾸기) ----
def _sync_tools(c: dict) -> None:
    """v6 syncTools — 쓴 도구 이름 (처음 나온 순서)."""
    out: list = []
    for a in _list(c.get("Analyses")):
        n = tool_of(a.get("tool") if isinstance(a, dict) else None)["name"]
        if n not in out:
            out.append(n)
    c["AnalysisTools"] = out


def _ws(x: _Ctx, aid: str):
    return next((a for a in _list(x.c.get("Analyses")) if isinstance(a, dict) and _S(a, "id") == aid), None) if x.c else None


def _done(x: _Ctx, a: dict, toast: str = "") -> Done:
    a["updatedAt"] = x.now
    x.touch(x.c)
    return x.finish(Done(toast=toast))


def add(db: Db, cid: str, tool: str, now: str | None = None, new_id: Callable[[], str] | None = None) -> Done:
    """워크시트 추가 (v6 addAna). ret = 새 워크시트 번호."""
    x = _Ctx(db, cid, now, new_id)
    if not x.c or tool not in TOOL_KEYS:
        return Done()
    a = {"id": x.new_id(), "tool": tool, "created": db.today, "updatedAt": x.now, "concl": "", "hideHow": False, "collapsed": False, **blank(tool)}
    x.c["Analyses"] = _list(x.c.get("Analyses")) + [a]
    _sync_tools(x.c)
    x.touch(x.c)
    d = x.finish(Done(toast=f"{tool_of(tool)['name']} 워크시트를 추가했습니다."))
    d.ret = a["id"]
    return d


def toggle(db: Db, cid: str, aid: str, k: str, now: str | None = None) -> Done:
    """작성 방법 접기 (hideHow) · 접기 (collapsed)."""
    x = _Ctx(db, cid, now, None)
    a = _ws(x, aid)
    if not a:
        return Done()
    a[k] = not truthy(a.get(k))
    return _done(x, a)


def del_ask(db: Db, cid: str, aid: str) -> dict | None:
    c = db.by_id("cases", cid)
    a = next((a for a in _list((c or {}).get("Analyses")) if isinstance(a, dict) and _S(a, "id") == aid), None)
    if not a:
        return None
    return {"title": f"{jstr(tool_of(a.get('tool'))['name'])} 워크시트를 삭제할까요?", "note": "삭제 후 10초 안에 되돌릴 수 있습니다.", "ok": ""}


def delete(db: Db, cid: str, aid: str, now: str | None = None) -> Done:
    """워크시트 삭제 (물음에 '예' 뒤). ret = (지운 워크시트, 있던 자리) — 되돌리기에 씀."""
    x = _Ctx(db, cid, now, None)
    a = _ws(x, aid)
    if not a:
        return Done()
    L = x.c["Analyses"]
    at = next(i for i, y in enumerate(L) if y is a)
    x.c["Analyses"] = [y for y in L if y is not a]
    _sync_tools(x.c)
    x.touch(x.c)
    d = x.finish(Done(toast=DELETED))
    d.ret = (copy.deepcopy(a), at)
    return d


def restore(db: Db, cid: str, a: dict, at: int, now: str | None = None) -> Done:
    """지운 워크시트 되돌리기 — 있던 자리에 다시 넣음 (v6 offerUndo 는 지우기 전 전체로 되돌림)."""
    x = _Ctx(db, cid, now, None)
    if not x.c or _ws(x, _S(a, "id")):
        return Done()
    L = _list(x.c.get("Analyses"))
    x.c["Analyses"] = L[:at] + [copy.deepcopy(a)] + L[at:]
    _sync_tools(x.c)
    x.touch(x.c)
    return x.finish(Done(toast="워크시트를 되돌렸습니다"))


def del_item(db: Db, cid: str, aid: str, lst: str, i: int, now: str | None = None) -> Done:
    """줄 지우기 (✕) — FTA · Logic 은 아래 가지까지, C&E 결과 항목은 원인 후보의 그 점수까지."""
    x = _Ctx(db, cid, now, None)
    a = _ws(x, aid)
    if not a:
        return Done()
    if lst == "nodes":
        nodes = _list(a.get("nodes"))
        if not 0 <= i < len(nodes):
            return Done()
        kill = {_S(nodes[i], "id")}
        grow = True
        while grow:
            grow = False
            for n in nodes:
                if _S(n, "parent") in kill and _S(n, "id") not in kill:
                    kill.add(_S(n, "id"))
                    grow = True
        a["nodes"] = [n for n in nodes if _S(n, "id") not in kill]
    elif lst == "ys":
        ys = _list(a.get("ys"))
        if 0 <= i < len(ys):
            ys.pop(i)
        for xx in _list(a.get("xs")):
            s = _list(_get(xx, "s"))
            if 0 <= i < len(s):
                s.pop(i)
    else:
        L = a.get(lst)
        if isinstance(L, list) and 0 <= i < len(L):
            L.pop(i)
    return _done(x, a)


def add_item(db: Db, cid: str, aid: str, kind: str, parent: str = "", cat: str = "", now: str | None = None) -> Done:
    """줄 추가 (v6 anaAdd)."""
    x = _Ctx(db, cid, now, None)
    a = _ws(x, aid)
    if not a:
        return Done()
    ap = lambda k, v: a[k].append(v) if isinstance(a.get(k), list) else None   # noqa: E731
    if kind == "cand":
        ap("cands", {"cause": "", "basis": "", "method": "", "result": ""})
    elif kind == "tl":
        ap("rows", {"t": "", "ev": "", "who": "", "st": "정상", "note": ""})
    elif kind == "tlc":
        ap("changes", {"t": "", "what": "", "m4": "", "impact": "", "cause": ""})
    elif kind == "chg":
        items = _list(a.get("items"))
        at = -1
        for j, y in enumerate(items):
            if _get(y, "cat") == cat:
                at = j
        items.insert(len(items) if at < 0 else at + 1, {"cat": cat, "item": "", "before": "", "after": "", "impact": "", "check": ""})
    elif kind == "fb":
        ap("rows", {"cat": cat, "text": "", "flag": ""})
    elif kind == "node":
        n0 = or_(a.get("nid"), 0)
        a["nid"] = n0 + "1" if isinstance(n0, str) else n0 + 1
        ap("nodes", {"id": a["nid"], "parent": parent, "label": "", "gate": "OR", "p": "", "likely": "", "v": ""})
    elif kind == "x":
        ap("xs", {"name": "", "s": ["" for _ in _list(a.get("ys"))]})
    elif kind == "y":
        ap("ys", {"name": "", "w": "5"})
        for xx in _list(a.get("xs")):
            if isinstance(_get(xx, "s"), list):
                xx["s"].append("")
    elif kind == "sf":
        ap("sfs", {"name": "", "pf": ""})
    return _done(x, a)


def apply(db: Db, cid: str, aid: str, src: str, to: str, now: str | None = None) -> Done:
    """결론을 원인 칸으로 (v6 anaApply) — 5 Why 는 그 줄기의 마지막 답. 이미 있으면 안내만."""
    x = _Ctx(db, cid, now, None)
    a = _ws(x, aid)
    if not a:
        return Done()
    if src == "concl":
        txt = a.get("concl")
    else:
        txt = next((v for v in reversed(_list(a.get(src))) if has(v)), None)
    if not has(txt):
        return Done(toast=NOTHING)
    txt = js_trim(jstr(txt))
    cur = jstr(or_(x.c.get(to), ""))
    if txt in cur:
        return Done(toast=ALREADY)
    x.c[to] = (cur + "\n" if cur else "") + f"[{jstr(tool_of(a.get('tool'))['name'])}] " + txt
    return _done(x, a, APPLIED)


_IDX = re.compile(r"^\d+$")


def set_path(db: Db, cid: str, aid: str, path: str, v, now: str | None = None) -> Done:
    """칸 고치기 (v6 setPath) — 중간이 없으면 다음이 숫자면 목록, 아니면 객체를 만듦. 체크는 참 · 거짓."""
    x = _Ctx(db, cid, now, None)
    a = _ws(x, aid)
    if not a:
        return Done()
    ks = path.split(".")
    if too_far(a, ks):
        return Done()                   # v6 은 목록을 그 번호까지 늘림 — 받지 않음 (검토 PR #28)
    t = a
    for j, k in enumerate(ks[:-1]):
        cur = _pget(t, k)
        if cur is None:
            cur = [] if _IDX.match(ks[j + 1]) else {}
            if not _pset(t, k, cur):
                return _done(x, a)
        t = cur
        if not isinstance(t, (dict, list)):
            return _done(x, a)
    _pset(t, ks[-1], v)
    return _done(x, a)


def too_far(a: dict, ks: list[str]) -> bool:
    """경로에 목록 끝을 넘는 번호가 있음 (끝 바로 뒤 = 덧붙임은 됨). 없는 중간 목록은 빈 목록으로 봄.
    특성요인 평가표의 점수 (xs.N.s.J) 는 화면이 기준 (ys) 마다 칸을 그리므로 기준 수까지 (v6 처럼 사이는 빈 값으로 채움)."""
    t = a
    for j, k in enumerate(ks):
        if isinstance(t, list) and _IDX.match(k):
            cem_s = j == 3 and ks[0] == "xs" and ks[2] == "s"
            lim = max(len(t), len(a.get("ys") or []) - 1) if cem_s and isinstance(a.get("ys"), list) else len(t)
            if int(k) > lim:
                return True
        nxt = _pget(t, k)
        if nxt is None and j + 1 < len(ks):
            nxt = [] if _IDX.match(ks[j + 1]) else {}
        if not isinstance(nxt, (dict, list)):
            return False
        t = nxt
    return False


def _pget(t, k):
    if isinstance(t, dict):
        return t.get(k)
    if isinstance(t, list) and _IDX.match(k):
        i = int(k)
        return t[i] if i < len(t) else None
    return None


def _pset(t, k, v) -> bool:
    if isinstance(t, dict):
        t[k] = v
        return True
    if isinstance(t, list) and _IDX.match(k):
        i = int(k)
        while len(t) <= i:              # 번호가 너무 큰 경로는 set_path 가 먼저 막음 (too_far)
            t.append(None)
        t[i] = v
        return True
    return False
