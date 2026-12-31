"""불량을 NCR 에 잇는 여러 길 — 공유 폴더 (test_shared) · 서버 (server/test_remote) 의 시험이 함께 씀."""
from __future__ import annotations

from qis.ui.pages.defect_form import save_changes


def link_case(pc, how: str) -> bool:
    """불량 dx1 · dx2. new · rca: NCR 없음, add · from_defect: nx1 에 dx2 만, remove: nx1 에 둘 다."""
    sup = pc.db.c["suppliers"][0]["id"]
    on = {"new": [], "rca": [], "remove": ["dx1", "dx2"]}.get(how, ["dx2"])
    ch = [("defects", i, {"id": i, "date": "2026-11-20", "partNo": "P-77", "qty": 1, "type": "치수", "photos": [], "supplierId": sup, "resp": "협력사",
                          "caseId": "cx1" if how == "rca" and i == "dx1" else "", "ncrId": "nx1" if i in on else ""}) for i in ("dx1", "dx2")]
    if on:
        ch.append(("ncrs", "nx1", {"id": "nx1", "no": "N-1", "title": "t", "issueDate": "2026-11-20", "supplierId": sup, "partNo": "P-77", "basis": "불량",
                                   "defectIds": on}))
    if how == "rca":
        ch.append(("cases", "cx1", {"id": "cx1", "CaseNo": "R-1", "Title": "RCA", "DefectIds": ["dx1"], "NcrId": "", "Stage": "D3", "Status": "진행"}))
    return save_changes(pc.db, pc.w, ch)[0]


def window(pc, how: str):
    """dx1 을 잇는 (푸는) NCR 창 — 저장 단추만 남음."""
    from qis.domain import ncr_form as F
    from qis.ui.pages import ncr_form as U
    if how == "new":
        return U.issue_from_defect(None, pc.db, pc.w, "dx1", ["dx2"], ask=lambda *x: "alt")
    if how == "from_defect":                                        # 'N-1 에 연결'
        return U.issue_from_defect(None, pc.db, pc.w, "dx1", ask=lambda *x: True)
    if how == "rca":                                                # RCA 창의 '연결 불량으로 NCR 발행'
        from qis.domain import rca_link as L
        return U.issue_from_defect(None, pc.db, pc.w, L.issue_target(pc.db, "cx1").ret, ask=lambda *x: "alt")
    w = U.NcrDialog(pc.db, pc.w, "nx1")
    (F.add_link if how == "add" else F.unlink)(w.f, "dx1")
    return w
