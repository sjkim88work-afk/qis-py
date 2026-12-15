"""NCR 의 FAR 를 연결 불량의 FAR(귀책 조사)에 맞춤 — v6.1 ncr/17e-ncr-far-contain.js 의 farAlign · farSyncAll.

FAR 의 원본은 불량의 귀책 조사(inv.farReq …)이고, NCR 의 far 는 그 값을 비춘 것(src = 원본 불량 id)이다.
v6 은 저장할 때마다(save → czSyncAll → farSyncAll) 모든 NCR 을 맞춘다. 불량을 저장 · 삭제할 때 이 프로그램도 같은 일을 한다.
"""
from __future__ import annotations

import json

from .js import s, truthy

FAR_SHARED = [("reqDate", "farReq"), ("due", "farDue"), ("replyDate", "farRecv"), ("sampleQty", "sample"), ("summary", "farResult"),
              ("purpose", "farPurpose"), ("items", "farItems"), ("shipDate", "farShipDate"), ("shipRef", "farShipRef"),
              ("verdict", "farVerdict"), ("review", "farReview"), ("note", "farNote")]
_DER_VERDICT = {"협력사": "협력사 귀책 인정", "공동": "추가 분석 필요", "사내": "귀책 불인정", "원인 불명": "원인 불명·재현 안 됨"}


def far_empty(v) -> bool:
    return v is None or v == "" or (isinstance(v, list) and not v)


def _js_json(v) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def far_same(a, b) -> bool:
    return _js_json("" if far_empty(a) else a) == _js_json("" if far_empty(b) else b)


def _js_string(v) -> str:
    """String(v ?? '')."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    if isinstance(v, list):
        return ",".join(_js_string(x) for x in v)
    if isinstance(v, dict):
        return "[object Object]"
    return str(v)


def far_from_inv(d: dict) -> dict:
    iv = d.get("inv") if truthy(d.get("inv")) else {}
    f = {"src": d.get("id")}
    for nk, ik in FAR_SHARED:
        v = iv.get(ik)
        f[nk] = (list(v) if isinstance(v, list) else []) if nk == "items" else _js_string(v)
    return f


def inv_far_src(defects_by_id, ids) -> dict | None:
    """연결 불량 중 FAR 요청이 있는 것 — 요청일이 가장 늦은 것."""
    ds = [defects_by_id(i) for i in (ids or [])]
    ds = [d for d in ds if d and truthy(d.get("inv")) and truthy(d["inv"].get("farReq"))]
    ds.sort(key=lambda d: s(d["inv"].get("farReq") or ""), reverse=True)
    return ds[0] if ds else None


def far_align(defects_by_id, far, ids):
    """v6 farAlign(far, ids, write=true). 돌려줌: None 또는 {far, src, chFar, chInv}.
    src 의 inv 는 그 자리에서 고침 (v6 과 같음) — 부르는 쪽이 고칠 수 있는 사본을 넘긴다."""
    ds = [d for d in (defects_by_id(i) for i in (ids or [])) if d]
    has = bool(far) and truthy(far.get("reqDate"))
    src = inv_far_src(defects_by_id, ids)
    ch_inv = False
    if not src:
        if not has:
            return None
        if truthy(far.get("src")):
            return {"far": None, "src": None, "chFar": True, "chInv": False}
        if not ds:
            return None
        src = ds[0]
        if not truthy(src.get("inv")):
            src["inv"] = {}
    iv = src["inv"]
    der = {}
    if has and str(far.get("note") or "").startswith("불량 귀책 조사에서 이어받음"):
        der = {"note": far.get("note"), "purpose": "귀책 판정", "review": "수용" if truthy(iv.get("verdict")) else "",
               "verdict": _DER_VERDICT.get(iv.get("verdict"), "")}
    if has:
        for nk, ik in FAR_SHARED:
            b = far.get(nk)
            if far_empty(iv.get(ik)) and not far_empty(b) and not (nk in der and der[nk] == b):
                iv[ik] = list(b) if isinstance(b, list) else b
                ch_inv = True
    f = far_from_inv(src)
    ch_far = (not has or far.get("src") != f["src"] or any(not far_same(far.get(nk), f[nk]) for nk, _ in FAR_SHARED))
    return {"far": f, "src": src, "chFar": ch_far, "chInv": ch_inv}


def far_sync_all(colls: dict, now: str) -> None:
    """v6 farSyncAll — colls(고칠 수 있는 사본)의 모든 NCR 을 맞춤. 바뀐 NCR · 불량은 updatedAt 을 새로 씀."""
    by_id = {}
    for d in colls.get("defects", []):
        by_id.setdefault(d.get("id"), d)

    def touch(x):
        x["updatedAt"] = now
        if not truthy(x.get("createdAt")):
            x["createdAt"] = now

    for x in colls.get("ncrs", []):
        r = far_align(by_id.get, x.get("far"), x.get("defectIds"))
        if not r:
            continue
        if r["chFar"]:
            if r["far"] is None:
                x["far"] = None
            else:
                x["far"] = r["far"]
            touch(x)
        if r["chInv"] and r["src"] is not None:
            touch(r["src"])
