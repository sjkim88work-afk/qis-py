"""NCR 창의 대책서 평가 입력 (v6.1 ncr/17d-ncr-tabs-eval.js renderEval · setEv · addEval · delEval).

평가는 창에 두었다가 창을 저장할 때 함께 저장한다 (v6 curEvals — 저장은 ncr_form.save_ncr: 점수 · 판정 · 타당성 맞춤).
여기 함수는 NcrForm 의 evals · ev_idx 만 바꾸고 f.other(저장하지 않은 바꾼 값)를 켠다 (v6 mfDirty = true).
view() 는 화면에 보일 것 (회차 단추 글 · 줄마다 고른 값 · 점수 · 안내 · 총점 · 판정 글) — v6 화면과 같은지 골든으로 비교한다.
"""
from __future__ import annotations

from . import rules as R
from .defect_form import uid
from .js import js_round, or_, truthy
from .model import Db

INFO_MSG = "단순 통보 건은 대책서 회신·평가 대상이 아닙니다."
EMPTY_MSG = "아직 평가하지 않았습니다. 대책서를 받으면 평가를 시작하세요."
START = "대책서 평가 시작"
RESUB = "+ 재제출 평가"
DEL = "이 회차 삭제"


def cur(f) -> dict | None:
    return f.evals[f.ev_idx] if 0 <= f.ev_idx < len(f.evals) else None


def add_eval(db: Db, f, new_id: str | None = None) -> dict:
    """v6 addEval — 요구 유형이 간이 대책서면 간이 평가, 아니면 8D. 첫 8D 평가는 D8(기한 준수)을 회신일로 미리 채움."""
    typ = "간이 대책서" if f.values.get("reqType") == "간이 대책서" else "8D 보고서"
    sc = {}
    if not f.evals and typ == "8D 보고서":
        rd, due = f.values.get("replyDate") or "", f.values.get("dueDate") or ""
        if rd and due:
            sc["d8"] = 1 if rd <= due else 0.5
    owners = db.settings.get("owners") or []
    e = {"id": new_id or uid(), "type": typ, "date": db.today, "by": owners[0] if owners else "", "sc": sc, "cm": {}, "note": ""}
    f.evals.append(e)
    f.ev_idx = len(f.evals) - 1
    f.other = True
    return e


def set_ev(f, k: str, v) -> None:
    """v6 setEv — 같은 값을 다시 누르면 지움."""
    e = cur(f)
    if e is None:
        return
    if not isinstance(e.get("sc"), dict):
        e["sc"] = {}
    e["sc"][k] = None if e["sc"].get(k) == v and e["sc"].get(k) is not None else v
    if e["sc"][k] is None:
        del e["sc"][k]
    f.other = True


def set_field(f, key: str, value: str) -> None:
    """평가일(date) · 평가자(by) · 종합 의견(note)."""
    e = cur(f)
    if e is not None:
        e[key] = value
        f.other = True


def set_comment(f, k: str, value: str) -> None:
    e = cur(f)
    if e is None:
        return
    if not truthy(e.get("cm")):
        e["cm"] = {}
    e["cm"][k] = value
    f.other = True


def pick(f, i: int) -> None:
    if 0 <= i < len(f.evals):
        f.ev_idx = i


def del_question(f) -> str:
    return f"{f.ev_idx + 1}차 평가를 삭제할까요?"


def del_eval(f) -> None:
    """v6 delEval (물음에 '예' 한 뒤) — 지금 회차를 빼고 마지막 회차로."""
    if cur(f) is None:
        return
    f.evals.pop(f.ev_idx)
    f.ev_idx = max(0, len(f.evals) - 1)
    f.other = True


def tab_label(db: Db, e: dict, i: int) -> str:
    return (f"{i + 1}차{'(간이)' if e.get('type') == '간이 대책서' else ''}"
            + (f" · {R.eval_score(e)}점 {R.eval_verdict(db, e)}" if R.eval_done(e) else " · 작성중"))


def view(db: Db, f) -> dict:
    """화면에 보일 것 (v6 renderEval). msg 만 있으면 안내 글 (start: 평가 시작 단추)."""
    if f.values.get("reqType") == "단순 통보" and not f.evals:
        return {"msg": INFO_MSG}
    if not f.evals:
        return {"msg": EMPTY_MSG, "start": True}
    e = cur(f) or f.evals[-1]
    done, sc, cm = R.eval_done(e), (e.get("sc") if isinstance(e.get("sc"), dict) else {}), (e.get("cm") if isinstance(e.get("cm"), dict) else {})
    tabs = [tab_label(db, x, i) for i, x in enumerate(f.evals)] + [RESUB] + ([DEL] if len(f.evals) > 1 or not done else [])
    rows = []
    for it in R.ev_items(e):
        v = sc.get(it["k"])
        rows.append({"k": it["k"], "t": it["t"], "w": it["w"], "c": it["c"], "must": bool(it.get("must")),
                     "on": next((i for i, lv in enumerate(R.EV_LV) if v is not None and v == lv[0]), -1),
                     "score": "-" if v is None else str(js_round(v * it["w"])), "cm": or_(cm.get(it["k"]), ""),
                     "ph": "" if (v == 1 or v is None) else "보완 요청 내용"})
    vd = R.eval_verdict(db, e)
    foot = (f"{vd} → 저장 시 대책 타당성 ‘{'적정' if vd == '승인' else '보완요청'}’ 반영" if done
            else f"{sum(1 for it in R.ev_items(e) if sc.get(it['k']) is None)}개 항목 미평가")
    S = db.settings
    return {"tabs": tabs, "cur": f.ev_idx, "date": or_(e.get("date"), ""), "by": or_(e.get("by"), ""), "rows": rows,
            "total": str(R.eval_score(e)), "verdict": vd if done else "", "foot": foot, "note": or_(e.get("note"), ""),
            "rule": f"(승인 ≥ {S.get('evalPass')} · 보완요청 ≥ {S.get('evalCond')} · 그 미만 또는 필수항목 미흡은 반려)"}
