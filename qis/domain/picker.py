"""검색형 선택 목록의 항목 · 거르기 (v6 core/25-picker.js COMBO_SRC · cbOpen).

항목 = {v: 넣을 값, t: 굵은 첫 줄, s: 둘째 줄 (품명 · 차종 · 협력사 …)}.
거르기: 넣은 글을 빈칸으로 나눈 낱말이 모두 '첫 줄 + 둘째 줄' 에 들어 있는 항목 (대소문자 무시). 값이 넣은 글과 같은 항목이 있으면 모두 보이고 그것을 고름.
넣은 글로 시작하는 값을 앞으로. 300개까지.
"""
from __future__ import annotations

import re

from . import Db
from .bom import bom_fg, bom_ix, bom_lv, bom_q
from .collate import kcmp_key, root_key
from .js import js_trim, truthy
from .progress import sup_name

LIMIT = 300
_WS = re.compile(r"[\t\n\v\f\r    -     　﻿]+")


_ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}


def _esc(t: str) -> str:
    return "".join(_ESC.get(c, c) for c in t)


def _s(v) -> str:
    return "" if v is None else str(v)


def _join(xs) -> str:
    return " · ".join(_s(x) for x in xs if truthy(x))


def parts(db: Db, sup: str = "") -> list[dict]:
    """sup: 그 협력사의 부품만 (등록된 것이 없으면 모두)."""
    al = [p for p in db.c["parts"] if sup and p.get("supplierId") == sup] or db.c["parts"]
    ps = sorted(al, key=lambda p: root_key(_s(p.get("partNo"))))      # v6 (a.partNo||"").localeCompare (기본 언어)
    return [{"v": _s(p.get("partNo")), "t": _s(p.get("partNo")), "s": _join([p.get("name"), p.get("model"), sup_name(db, p.get("supplierId"))])}
            for p in ps]


def fgs(db: Db) -> list[dict]:
    """완성품 품번: BOM 이 있으면 BOM 의 완성품 (구성 줄 수), 없으면 부품."""
    ix = bom_ix(db)
    if not ix.by_fg:
        return parts(db)
    out = []
    for fg, rs in sorted(ix.by_fg.values(), key=lambda e: kcmp_key(e[0])):
        m = bom_fg(db, fg)
        out.append({"v": _s(fg), "t": _s(fg), "s": _join([m["name"], m["model"], f"구성 {len(rs)}개"])})
    return out


def dparts(db: Db, fg: str = "") -> list[dict]:
    """불량 부품: 입력한 완성품의 BOM 구성품을 맨 위에 (★ 완성품 구성품 ×소요량)."""
    al = parts(db)
    fg = js_trim(fg or "")
    ix = bom_ix(db)
    comp = ix.rows_of(fg) if fg and ix.has(fg) else None
    if not comp:
        return al
    seen: set = set()
    cl = []
    for r in comp:
        if r.get("partNo") not in seen:
            seen.add(r.get("partNo"))
            cl.append(r)
    pmap = {p.get("partNo"): p for p in reversed(db.c["parts"])}
    out = []
    for r in cl:
        p = pmap.get(r.get("partNo"))
        lv = bom_lv(r)
        proc = _s(r.get("proc"))
        out.append({"v": _s(r.get("partNo")), "t": _s(r.get("partNo")), "s": _join([
            f"★ {fg} 구성품 ×{bom_q(ix.tot(r))}" + (f" ({_s(r.get('parentNo'))} 하위)" if lv > 1 else ""),
            r.get("partName") or (p.get("name") if p else None),
            re.sub(r"^\d+:\s*", "", proc) if proc and "구매" not in proc else "",
            sup_name(db, p.get("supplierId")) if p else ""])})
    return out + [x for x in al if x["v"] not in seen]


def pick(items: list[dict], q: str) -> dict:
    """v6 cbOpen 의 거르기. 돌려줌: {items (300개까지), idx (고른 줄, 없으면 -1), mark (강조할 낱말), foot (아래 안내)}."""
    q = js_trim(q or "").lower()
    words = [w for w in _WS.split(q) if w]
    exact = next((x for x in items if x["v"].lower() == q), None)
    if words and exact is None:
        L = [x for x in items if all(w in (x["t"] + " " + x["s"]).lower() for w in words)]
    else:
        L = list(items)
    L.sort(key=lambda x: 0 if x["v"].lower().startswith(q) else 1)
    shown = L[:LIMIT]
    idx = next((i for i, x in enumerate(shown) if x is exact), -1) if exact is not None else -1
    foot = (f"{len(items)}개 중 {len(L)}개{f' ({LIMIT}개까지 표시 — 더 입력해서 좁히세요)' if len(L) > LIMIT else ''} · ↑↓ 이동 · Enter 선택 · Esc 닫기"
            if items else "")
    empty = ("일치하는 부품이 없습니다 — 입력한 번호로 그대로 저장됩니다" if items else "등록된 부품이 없습니다 (기준정보에서 등록)") if not shown else ""
    return {"items": shown, "idx": idx, "mark": "" if exact is not None else (words[0] if words else ""), "foot": foot, "empty": empty}


def hi_txt(t: str, q: str) -> str:
    """v6 hiTxt — 글을 HTML 로 (esc), 넣은 낱말이 처음 맞는 곳 하나를 <mark> 로 (대소문자 무시)."""
    e = _esc(t)
    if not q:
        return e
    eq = _esc(q)
    i = e.lower().find(eq.lower())
    return e if i < 0 else f"{e[:i]}<mark>{e[i:i + len(eq)]}</mark>{e[i + len(eq):]}"
