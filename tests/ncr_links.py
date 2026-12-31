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


# ---- 지우거나 넘길 때 함께 풀리는 (이어지는) 기록 — 그 기록을 남이 먼저 고침
BROKEN = {                                      # 하는 일: (남이 먼저 고친 기록, 거부 글에 나올 종류 · 번호)
    "ncr-defect": (("defects", "dx1"), "불량 2026-11-20 P-77"), "ncr-case": (("cases", "cx1"), "RCA R-1"),
    "defect-ncr": (("ncrs", "nx1"), "NCR N-1"), "defect-case": (("cases", "cx1"), "RCA R-1"),
    "issue-defect": (("defects", "dx1"), "불량 2026-11-20 P-77"), "issue-qrqc": (("qrqcs", "qx1"), "신속대응 Q-1"), "issue-case": (("cases", "cx1"), "RCA R-1"),
    "case-defect": (("defects", "dx1"), "불량 2026-11-20 P-77"), "case-ncr": (("ncrs", "nx1"), "NCR N-1"), "case-qrqc": (("qrqcs", "qx1"), "신속대응 Q-1"),
    "rca-ncr": (("ncrs", "ny1"), "NCR N-2"), "handover-defect": (("defects", "dy1"), "불량 2026-11-20 P-78"), "handover-issue": (("issues", "iy1"), "이슈 I-2")}


def mesh(pc) -> bool:
    """서로 모두 이어진 불량 둘 · NCR · RCA · 이슈 · 신속대응 (…x1), RCA 가 없는 한 벌 (…y1)."""
    sup = pc.db.c["suppliers"][0]["id"]

    def d(i, pn, **k):
        return "defects", i, {"id": i, "date": "2026-11-20", "partNo": pn, "qty": 1, "type": "치수", "photos": [], "supplierId": sup, "resp": "협력사", **k}

    def n(i, no, ids, **k):
        return "ncrs", i, {"id": i, "no": no, "title": "t", "issueDate": "2026-11-20", "supplierId": sup, "partNo": "P-77", "basis": "불량", "defectIds": ids, **k}

    def iss(i, no, ids, **k):
        return "issues", i, {"id": i, "no": no, "title": "이슈", "memo": "", "date": "2026-11-20", "photos": [], "logs": [], "defectIds": ids, **k}

    def q(i, no, ids, **k):
        return "qrqcs", i, {"id": i, "no": no, "date": "2026-11-20", "part": "래치", "issue": "걸림", "crit": {}, "logs": [], "defectIds": ids, **k}
    x = {"ncrId": "nx1", "caseId": "cx1", "issueId": "ix1", "qrqcId": "qx1"}
    two = ["dx1", "dx2"]
    return save_changes(pc.db, pc.w, [
        d("dx1", "P-77", **x), d("dx2", "P-77", **x), n("nx1", "N-1", two, caseId="cx1"), iss("ix1", "I-1", two, caseIds=["cx1"]),
        q("qx1", "Q-1", two, issueId="ix1", caseId="cx1", rcaKeys=[]),
        ("cases", "cx1", {"id": "cx1", "CaseNo": "R-1", "Title": "RCA", "DefectIds": two, "NcrId": "nx1", "IssueId": "ix1", "Stage": "접수", "Status": "진행중"}),
        d("dy1", "P-78", ncrId="ny1", qrqcId="qy1"), n("ny1", "N-2", ["dy1"]), iss("iy1", "I-2", []), q("qy1", "Q-2", ["dy1"], issueId="iy1")])[0]


def do(pc, how: str, monkeypatch) -> bool:
    """화면의 단추로 그 일을 함."""
    from PySide6.QtWidgets import QDialog

    from qis.ui.pages import defect_form, issue_form, rca_case, rca_new
    from qis.ui.pages.ncr_actions import Actions
    monkeypatch.setattr(defect_form.DeleteDialog, "exec", lambda self: QDialog.Accepted)
    monkeypatch.setattr(issue_form, "_confirm", lambda *x, **k: True)
    monkeypatch.setattr(rca_case, "_confirm", lambda *x, **k: True)
    monkeypatch.setattr(rca_new, "ask", lambda *x, **k: True)
    monkeypatch.setattr(rca_new, "_open", lambda *x, **k: None)
    what = how.split("-")[0]
    if what == "ncr":
        return Actions(None, pc.db, pc.w, lambda m: None, lambda: None, ask=lambda *x, **k: True).delete("nx1")
    if what == "issue":
        return issue_form.delete_issue(None, pc.db, pc.w, "ix1", lambda m: None)
    if what == "rca":
        return rca_new.from_defect(None, pc.db, pc.w, "dy1")
    if what == "handover":
        return rca_new.from_qrqc(None, pc.db, pc.w, "qy1")
    w = defect_form.DefectForm(pc.db, pc.w, "dx1") if what == "defect" else rca_case.CaseDialog(pc.db, pc.w, "cx1")
    try:
        return w.delete() if what == "defect" else w.delete_case()
    finally:
        w.deleteLater()


def dead_links(records: dict) -> list:
    """없는 기록을 가리키는 연결 [(coll, id, 칸)]. records: {(coll, id): data} — 지운 것은 빼고. 신속대응 · 이슈의 지난 번호는 v6 처럼 남을 수 있음."""
    to = {"ncrId": "ncrs", "NcrId": "ncrs", "caseId": "cases", "issueId": "issues", "IssueId": "issues", "DefectIds": "defects"}
    out = []
    for (coll, i), r in records.items():
        for k, c in {**to, **({"defectIds": "defects"} if coll == "ncrs" else {})}.items():
            v = r.get(k)
            out += [(coll, i, k) for x in (v if isinstance(v, list) else [v]) if x and i[1:] in ("x1", "x2", "y1") and (c, x) not in records]
    return out
