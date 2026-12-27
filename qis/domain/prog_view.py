"""진행 현황의 보드 · 타임라인 — v6.1 에 없는 보기 (2026-12).

목록 (qis/domain/prog.py 의 prog_list) 이 거른 건을 다른 모양으로 나눌 뿐이다. 상태 · 지연 · 다음 기한은 progress.py 의 결과를 그대로 쓰고
여기서 새로 판정하지 않는다. 읽기만 함 — 단계는 통보일 · 회신일 · 검증 결과로 정해지므로 끌어서 바꾸는 기능은 두지 않는다.
"""
from __future__ import annotations

import re
from datetime import date

from . import progress as P
from .dash_report import prog_kind
from .js import diff_days, js_str, or_, s, truthy
from .model import Db
from .ncr_list import ncr_steps
from .rca_case import CZ_STAGES

SOON = 7                                       # '7일 안' 열
NCR_COLS = ["미통보", "발행", "대책요청", "보완요청", "대책서 검토", "승인(검증대기)", "검증 무효"]
NCR_ALWAYS = {"미통보", "대책요청", "대책서 검토", "승인(검증대기)"}      # 건이 없어도 보이는 열 (일의 흐름)
_DDAY = re.compile(r" D[+-]\d+$")               # 'FAR 회신 지연 D+15' — 일수마다 열이 생기지 않게 뗌 (카드에는 그대로 보임)
DUE_COLS = ["지연", f"{SOON}일 안", "그 뒤", "일자 미정"]


def iso(v) -> str:
    """'YYYY-MM-DD…' 이면 앞 10자, 아니면 '' (잘못 적힌 날짜로 화면이 멈추지 않게)."""
    t = v[:10] if isinstance(v, str) else ""
    try:
        return date.fromisoformat(t).isoformat() if len(t) == 10 else ""
    except ValueError:
        return ""


HELP_BOARD = "종류를 고르면 단계별로, 전체는 기한별로 나눕니다. 단계는 기록한 날짜로 정해지므로 카드를 끌어 옮길 수 없습니다. 카드를 누르면 전체 이력이 나옵니다."
HELP_TIME = "초록 점: 끝남 / 흰 점: 예정 / 빨간 마름모: 지연. 줄에 마우스를 올리면 날짜가, 누르면 전체 이력이 나옵니다."


# ---- 보드 ----
def _due_col(db: Db, c: dict) -> str:
    if c["late"]:
        return DUE_COLS[0]
    d = iso((c.get("next") or {}).get("nextDate"))
    if not d:
        return DUE_COLS[3]
    return DUE_COLS[1] if diff_days(db.today, d) <= SOON else DUE_COLS[2]


def _col_of(db: Db, c: dict, kind: str, done: bool) -> str:
    if done:
        return prog_kind(c["kind"])
    if kind == "rca":
        return js_str(or_(c["obj"].get("Stage"), "단계 미정"))
    if kind:
        return _DDAY.sub("", js_str(or_(c.get("status"), "단계 미정")))
    return _due_col(db, c)


def board(db: Db, rows: list[dict], kind: str = "", done: bool = False) -> list[tuple[str, list[int]]]:
    """[(열 이름, [rows 의 순번])]. 종류를 고르면 그 종류의 단계, 전체면 기한, 끝난 건이면 종류로 나눔. 열 안의 순서는 목록과 같음."""
    if done:
        order, always = ["RCA", "NCR", "불량"], set()
    elif kind == "ncr":
        order, always = NCR_COLS, NCR_ALWAYS
    elif kind == "rca":
        order, always = CZ_STAGES, set()
    elif kind:
        order, always = [], set()
    else:
        order, always = DUE_COLS, set(DUE_COLS)
    cols: dict[str, list[int]] = {k: [] for k in order}
    for i, c in enumerate(rows):
        cols.setdefault(_col_of(db, c, kind, done), []).append(i)
    return [(k, v) for k, v in cols.items() if v or k in always]


# ---- 타임라인 ----
def _marks(db: Db, c: dict) -> list[tuple]:
    """그 건의 날짜 (이름, 날짜, 끝남)."""
    o, k = c["obj"], c["kind"]
    if k == "ncr":
        M = [(x["l"], x.get("d"), bool(x["done"])) for x in ncr_steps(db, o)["S"] if not x.get("skip")]
        far = o.get("far") if isinstance(o.get("far"), dict) else {}
        if truthy(far.get("reqDate")):
            M.append(("FAR 분석 회신", or_(far.get("replyDate"), far.get("due")), truthy(far.get("replyDate"))))
        return M
    if k == "defect":
        iv = o.get("inv") if isinstance(o.get("inv"), dict) else {}
        ic = o.get("ica") if isinstance(o.get("ica"), dict) else {}
        M = [("발생", o.get("date"), True)]
        if truthy(iv.get("farReq")):
            got = iv.get("farRecv")
            M.append(("FAR 회신", got if iso(got) else iv.get("farDue"), truthy(got)))
        M.append(("사내 대책", or_(ic.get("doneDate"), ic.get("due")), truthy(ic.get("doneDate"))))
        M.append(("사내 유효성 검증", or_(ic.get("verifyDate"), ic.get("verifyDue")), truthy(ic.get("verifyDate"))))
        M.append(("완료", o.get("doneDate"), True))
        return M
    if k == "rca":
        M = [("등록", o.get("Created"), True)]
        for a in P.cz_acts(db, o):
            if a.get("ActionStatus") != "취소":
                ok = a.get("ActionStatus") == "완료"
                M.append(("조치 · " + js_str(or_(a.get("Title"), a.get("Category"), "")), or_(a.get("DoneDate") if ok else "", a.get("DueDate")), ok))
        closed = o.get("Status") == "종결"
        M.append(("종결", o.get("CloseDate"), True) if closed else ("목표 종결일", P.cz_target(db, o), False))
        return M
    last = P.insp_last(db, o)
    return [("최근 정기검사", last.get("date") if last else "", True)]


def timeline(db: Db, rows: list[dict]) -> list[dict]:
    """건마다 {start, end, marks:[{l, d, done, late}]} (날짜 순). 날짜가 하나도 없으면 start · end 는 ''.
    지연 표시는 late_info 의 기한에만 붙인다. 지난 기한과 다음 기한은 빠지지 않는다."""
    out = []
    for c in rows:
        M = [{"l": lab, "d": iso(d), "done": bool(ok), "late": False} for lab, d, ok in _marks(db, c)]
        nx = c.get("next") or {}
        nd = iso(nx.get("nextDate"))
        if nd and not any(m["d"] == nd and not m["done"] for m in M):
            M.append({"l": js_str(nx.get("next")), "d": nd, "done": False, "late": False})
        for x in c["late"]:
            d = iso(x["d"])
            hit = [m for m in M if m["d"] == d and not m["done"]]
            if hit:
                for m in hit:
                    m["late"] = True
            elif d:
                M.append({"l": js_str(x["l"]), "d": d, "done": False, "late": True})
        M = sorted((m for m in M if m["d"]), key=lambda m: m["d"])
        ds = [m["d"] for m in M]
        out.append({"start": ds[0] if ds else "", "end": ds[-1] if ds else "", "marks": M})
    return out


def span(db: Db, tl: list[dict], limit: int = 400) -> tuple[str, str]:
    """그림의 처음 · 끝 날짜 — 오늘을 꼭 넣고, 오타 같은 먼 날짜로 끝없이 길어지지 않게 오늘 앞뒤 limit 일까지."""
    from .js import add_days
    ds = [x for t in tl for x in (t["start"], t["end"]) if x] + [s(db.today)[:10]]
    lo, hi = add_days(db.today, -limit), add_days(db.today, limit)
    return add_days(max(min(ds), lo), -7), add_days(min(max(ds), hi), 21)


def mark_text(m: dict) -> str:
    return f"{m['l']} {m['d']}" + (" (지연)" if m["late"] else " (끝남)" if m["done"] else "")
