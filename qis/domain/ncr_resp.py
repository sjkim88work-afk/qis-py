"""NCR 대응 현황 — 협력사별 대책 요청 · 미회신 · 지연 회신 · 독촉 · 보완요청 · 강제 종결 집계 (v6.1 에 없음, 2026-12-27 사용자 요청).

발행일이 기간 안이고 협력사에 통보한 NCR 만 셈. '단순 통보' 는 회신이 필요 없으므로 뺌. 읽기만 함.
미대응 = 미회신이거나 강제 종결한 NCR (둘 다여도 한 건). 강제 종결을 취소하면 다시 원래 단계로 셈.
"""
from __future__ import annotations

from . import rules as R
from .collate import ko_key
from .js import js_round, js_str, or_, s, truthy
from .model import Db
from .ncr_list import nudge_logs

# (열쇠, 머리글, 숫자 칸, 도움말, 누르면 거는 NCR 상태 거르기 — None 이면 누를 수 없음)
HEAD = [("name", "협력사", False, "", ""), ("req", "대책 요청", True, "통보한 NCR 수 (단순 통보 제외)", ""),
        ("noReply", "미회신", True, "회신 기한이 지났거나, 회신 없이 강제 종결한 NCR 수", "noReply"),
        ("lateReply", "지연 회신", True, "회신했지만 기한을 넘긴 NCR 수", None), ("nudge", "독촉(회)", True, "독촉 기록 횟수", None),
        ("reject", "보완 · 반려(회)", True, "대책서 보완요청 · 반려 · 검증 무효 횟수", None),
        ("force", "강제 종결", True, "강제 종결한 NCR 수", "force"),
        ("bad", "미대응", True, "미회신이거나 강제 종결한 NCR 수 (겹치면 한 건)", None), ("rate", "미대응률", True, "미대응 ÷ 대책 요청", None)]
KEYS = [h[0] for h in HEAD]
EMPTY = "이 기간에 협력사로 통보한 NCR 이 없습니다."


def rows(db: Db, frm: str, to: str, k: str = "", d: int = 1) -> list[dict]:
    """대책 요청이 있는 협력사만. 처음 순서: 미대응 많은 것부터, 같으면 이름."""
    by: dict[str, dict] = {}
    names = {sp.get("id"): js_str(or_(sp.get("name"), "")) for sp in db.c["suppliers"]}
    for n in db.ncrs:
        day = s(or_(n.get("issueDate"), ""))
        if n.get("reqType") == "단순 통보" or not R.ncr_notified(n) or (frm and day < frm) or (to and day > to):
            continue
        sid = or_(n.get("supplierId"), "")
        x = by.setdefault(sid, {"sid": sid, "name": or_(names.get(sid), "(협력사 없음)"), **dict.fromkeys(KEYS[1:], 0)})
        no, fc = R.ncr_no_reply(db, n), R.ncr_forced(n)
        x["req"] += 1
        x["noReply"] += no
        x["lateReply"] += truthy(n.get("replyDate")) and truthy(n.get("dueDate")) and s(n["replyDate"]) > s(n["dueDate"])
        x["nudge"] += len(nudge_logs(n))
        x["reject"] += R.ncr_rejects(db, n)
        x["force"] += fc
        x["bad"] += no or fc
    out = sorted(by.values(), key=lambda x: ko_key(x["name"]))
    for x in out:
        x["rate"] = x["bad"] / x["req"]
    if k == "name":
        return out if d > 0 else out[::-1]
    return sorted(out, key=lambda x: x[k or "bad"] * (d if k else -1))


def total(xs: list[dict]) -> dict:
    t = {"sid": "", "name": "합계", **{k: sum(x[k] for x in xs) for k in KEYS[1:-1]}}
    t["rate"] = t["bad"] / t["req"] if t["req"] else 0
    return t


def cells(x: dict) -> list[str]:
    """한 줄의 칸 글 — 0 은 비움 (대책 요청 · 미대응률은 그대로)."""
    return [x["name"], js_str(x["req"])] + [js_str(x[k]) if x[k] else "" for k in KEYS[2:-1]] + [f"{js_round(x['rate'] * 100)}%"]


def summary(xs: list[dict]) -> str:
    t = total(xs)
    return (f"NCR 대응 현황 — 대책 요청 {t['req']}건 · 미회신 {t['noReply']}건 · 강제 종결 {t['force']}건 · "
            f"미대응률 {js_round(t['rate'] * 100)}%")
