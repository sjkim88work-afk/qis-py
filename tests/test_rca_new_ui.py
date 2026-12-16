"""RCA 만들기 · 삭제 · 8D 보고서 화면 시험 (offscreen) — 새 RCA 창, 불량 · NCR · 이슈의 RCA 요청, RCA 건 창의 'RCA 삭제' · '8D 보고서' 가
qis/domain/rca_new.py 의 결과를 실제 qis.db 에 저장하는지, 묻는 말에서 취소하거나 저장이 거부되면 파일 · 메모리가 그대로인지, 보기 전용이면 만들거나
지우지 않는지. 글 · 계산이 v6.1 과 같은지는 tests/test_rca_new_golden.py.
"""
from __future__ import annotations

import copy
from pathlib import Path

from PySide6.QtWidgets import QDialog
from test_dash_ui import boxes  # noqa: F401  (시험 준비를 같이 씀)
from test_rca_case_ui import _all, _rec, env  # noqa: F401

from qis.domain import picker as PK
from qis.domain import rca_new as N
from qis.ui.pages import issue_form as IF
from qis.ui.pages import ncr_print as UP
from qis.ui.pages import rca_case as UC
from qis.ui.pages import rca_new as UN


def _yes(env, ans=True):
    IF.UI_ASK["confirm"] = lambda title, body: env["asks"].append((title, body)) or ans


def _opened(monkeypatch):
    seen = []
    monkeypatch.setattr(UC.CaseDialog, "exec", lambda self: seen.append(self.cid) or self.result())
    return seen


def _refuse(monkeypatch, env):
    monkeypatch.setattr(env["writer"], "sync", lambda payload: {"results": [{"ok": False, "message": "다른 사람이 먼저 고쳤습니다"} for _ in payload]})


def _snap(env):
    return {k: _all(env["data"], k) for k in ("cases", "defects", "ncrs", "actions", "issues")}, \
        {k: copy.deepcopy(env["db"].c.get(k, [])) for k in ("cases", "defects", "ncrs", "actions", "issues")}


def _new_defect(db):
    """새 RCA 를 만드는 불량 (RCA · NCR 의 RCA 없음)."""
    for d in db.c["defects"]:
        if N.defect_plan(db, d["id"])["kind"] == "new":
            return d
    raise AssertionError("없음")


# ---- 새 RCA 창 ----
def test_new_case_dialog_saves_and_opens(env, monkeypatch):
    db, data = env["db"], env["data"]
    seen = _opened(monkeypatch)
    dlg = UN.NewCaseDialog(db, env["writer"])
    assert dlg.windowTitle() == "새 RCA" and dlg.w["Origin"].currentData() == "수입검사"
    # 검토 (PR #29): 안내 글이 목록과 맞음. 마감 2: v6 처럼 번호 · 품명 · 협력사로 찾는 목록 (data-combo="parts") — 고르면 품번이 들어감
    items = dlg.pick.source()
    assert dlg.w["part"].placeholderText() == "번호·품명·협력사로 검색" and items
    assert {x["v"] for x in items} <= {p.get("partNo") for p in db.c["parts"]}
    p0 = next(p for p in db.c["parts"] if p.get("name"))
    assert any(x["v"] == p0["partNo"] for x in PK.pick(items, p0["name"])["items"])         # 품명으로도 찾음
    assert not dlg.register() and dlg.msg.text() == N.NEED_TITLE and not dlg.saved_id          # 제목 없음 — 저장하지 않음
    dlg.w["Title"].setText("  스프링 파단  ")
    dlg.w["Origin"].setCurrentIndex(dlg.w["Origin"].findData("고객사"))
    dlg.w["Response"].setCurrentIndex(dlg.w["Response"].findData("8D"))
    dlg.w["part"].setText(db.c["parts"][0]["partNo"])
    dlg.w["Description"].setPlainText("두 줄\n내용")
    assert dlg.register() and dlg.result() == QDialog.Accepted
    c = _rec(data, "cases", dlg.saved_id)
    assert c["Title"] == "스프링 파단" and c["CaseNo"].startswith("I8D-20261215-") and c["CustNotify"] == "필요" and c["PartId"] == db.c["parts"][0]["id"]
    assert c["Description"] == "두 줄\n내용" and c["Log"][0]["type"] == "생성" and db.by_id("cases", c["id"]) == c
    assert db.case_seq >= 1
    cid = UN.new_case(None, db, env["writer"])       # '+ 새 RCA' — exec 가 바로 끝나면 (취소) 아무것도 열지 않음
    assert cid is None and seen == []


def test_new_case_unknown_part_asks(env):
    db = env["db"]
    n0 = len(_all(env["data"], "cases"))
    dlg = UN.NewCaseDialog(db, env["writer"])
    dlg.w["Title"].setText("없는 품번")
    dlg.w["part"].setText("NO-SUCH-PART")
    _yes(env, False)
    assert not dlg.register() and env["asks"][-1][0] == "기준정보에 없는 품번입니다" and len(_all(env["data"], "cases")) == n0
    _yes(env, True)
    assert dlg.register() and _rec(env["data"], "cases", dlg.saved_id)["PartId"] == ""


def test_numbers_not_reused_after_delete(env, monkeypatch):
    """v6 db.meta.caseSeq — 켜 둔 동안 지운 번호를 다시 쓰지 않음."""
    db, w = env["db"], env["writer"]
    _opened(monkeypatch)
    _yes(env)
    nos = []
    for t in ("첫째", "둘째"):
        dlg = UN.NewCaseDialog(db, w)
        dlg.w["Title"].setText(t)
        assert dlg.register()
        nos.append(db.by_id("cases", dlg.saved_id)["CaseNo"])
        if t == "첫째":
            assert UC.CaseDialog(db, w, dlg.saved_id).delete_case()
    assert nos == ["RCA-20261215-0001", "RCA-20261215-0002"]


# ---- 불량 · NCR · 이슈에서 ----
def test_from_defect_new_and_open(env, monkeypatch):
    db, data = env["db"], env["data"]
    seen = _opened(monkeypatch)
    d = _new_defect(db)
    files, mem = _snap(env)
    _yes(env, False)
    assert not UN.from_defect(None, db, env["writer"], d["id"]) and env["asks"][-1][0] == "RCA를 요청할까요?"
    assert _snap(env) == (files, mem) and seen == []                                      # 취소 — 그대로
    _yes(env, True)
    assert UN.from_defect(None, db, env["writer"], d["id"])
    cid = _rec(data, "defects", d["id"])["caseId"]
    c = _rec(data, "cases", cid)
    assert c and d["id"] in c["DefectIds"] and seen == [cid] and db.by_id("defects", d["id"])["caseId"] == cid
    n = c.get("NcrId")
    if n:
        assert _rec(data, "ncrs", n)["caseId"] == cid
    n_ask = len(env["asks"])
    assert not UN.from_defect(None, db, env["writer"], d["id"]) and seen == [cid, cid] and len(env["asks"]) == n_ask   # 이미 있으면 그 RCA 를 엶


def test_from_defect_attach_to_ncr_case(env, monkeypatch):
    db, data = env["db"], env["data"]
    seen = _opened(monkeypatch)
    d = next((x for x in db.c["defects"] if N.defect_plan(db, x["id"])["kind"] == "attach"), None)
    if d is None:                                     # NCR 에 RCA 가 있고 이 불량은 없는 경우를 만듦
        c = next(c for c in db.c["cases"] if c.get("NcrId"))
        d = next(x for x in db.c["defects"] if not x.get("caseId") and not x.get("ncrId"))
        x = {**d, "ncrId": c["NcrId"]}
        assert env["writer"].sync([{"coll": "defects", "id": d["id"], "data": x}])["results"][0]["ok"]
        db.put("defects", x)
    cid = N.defect_plan(db, d["id"])["case"]["id"]
    n_ask = len(env["asks"])
    assert UN.from_defect(None, db, env["writer"], d["id"]) and len(env["asks"]) == n_ask      # 묻지 않고 붙임 (v6 과 같음)
    assert _rec(data, "defects", d["id"])["caseId"] == cid and d["id"] in _rec(data, "cases", cid)["DefectIds"] and seen == [cid]


def test_from_defect_refused_keeps_file_and_memory(env, monkeypatch):
    db = env["db"]
    seen = _opened(monkeypatch)
    d = _new_defect(db)
    files, mem = _snap(env)
    _yes(env)
    _refuse(monkeypatch, env)
    assert not UN.from_defect(None, db, env["writer"], d["id"])
    assert env["boxes"][-1][:2] == ("warning", "저장하지 못했습니다") and _snap(env) == (files, mem) and seen == []
    assert not getattr(db, "case_seq", 0)


def test_from_defect_readonly(env, monkeypatch):
    db = env["db"]
    seen = _opened(monkeypatch)
    d = _new_defect(db)
    files, mem = _snap(env)
    assert not UN.from_defect(None, db, None, d["id"], readonly_reason="보기 전용 시험")
    assert env["boxes"][-1] == ("information", "RCA", "보기 전용 시험") and _snap(env) == (files, mem)
    d1 = next(x for x in db.c["defects"] if N.defect_plan(db, x["id"])["kind"] == "open")
    assert not UN.from_defect(None, db, None, d1["id"]) and seen == [d1["caseId"]]          # 있는 RCA 는 보기 전용으로 엶
    dlg = UN.NewCaseDialog(db, None)
    dlg.w["Title"].setText("x")
    assert not dlg.register() and dlg.msg.text() == UN.RO_MSG


def test_dashboard_and_defect_list_request_rca(env, monkeypatch):
    """대시보드 'RCA 권고' 의 RCA 요청 (v6 czFromDefect) 과 불량 목록의 '진행 · 다음 할 일' 메뉴."""
    from qis.ui.pages import defects as UD
    from qis.ui.pages.dashboard import DashboardPage
    db = env["db"]
    seen = _opened(monkeypatch)
    _yes(env)
    d = _new_defect(db)
    p = DashboardPage(db, env["writer"])
    assert p.run(("czFromDefect", d["id"])) and db.by_id("defects", d["id"])["caseId"] == seen[-1]
    d2 = _new_defect(db)
    lp = UD.DefectsPage(db, env["writer"])
    assert lp.new_case(d2["id"]) and _rec(env["data"], "defects", d2["id"])["caseId"] == seen[-1]
    assert lp.open_case(seen[-1]).cid == seen[-1]


def test_from_ncr_new(env, monkeypatch):
    from qis.domain import ncr_actions as NA
    from qis.ui.pages.ncr_form import NcrDialog
    db, data = env["db"], env["data"]
    seen = _opened(monkeypatch)
    n = next(x for x in db.c["ncrs"] if NA.rca_target(db, x["id"])["kind"] == "new")
    dlg = NcrDialog(db, env["writer"], n["id"])
    _yes(env, False)
    assert dlg.rca() == "new" and not _rec(data, "ncrs", n["id"]).get("caseId") and seen == []
    _yes(env, True)
    assert dlg.rca() == "new"
    cid = _rec(data, "ncrs", n["id"])["caseId"]
    assert cid and _rec(data, "cases", cid)["NcrId"] == n["id"] and seen == [cid] and dlg.b_rca.text() == "RCA 열기"
    assert all(_rec(data, "defects", i)["caseId"] == cid for i in n["defectIds"] if db.by_id("defects", i))


def test_from_issue(env, monkeypatch):
    from qis.ui.pages.issue_form import IssueDialog
    db, data = env["db"], env["data"]
    seen = _opened(monkeypatch)
    i = next(x for x in db.c["issues"] if not x.get("closedAt"))
    dlg = IssueDialog(db, env["writer"], i["id"])
    dlg.route = "rca"
    _yes(env)
    assert dlg.go_route() == "rca" and env["asks"][-1][0] == "이 이슈로 RCA를 만들까요?"
    cid = seen[-1]
    assert cid in _rec(data, "issues", i["id"])["caseIds"] and _rec(data, "cases", cid)["IssueId"] == i["id"]
    assert _rec(data, "issues", i["id"])["logs"][-1]["text"].startswith("RCA 요청 — ") and dlg.changed


# ---- 삭제 ----
def _case_with_links(db):
    return next(c for c in db.c["cases"] if any(n.get("caseId") == c["id"] for n in db.c["ncrs"]) and any(d.get("caseId") == c["id"] for d in db.c["defects"])
                and any(a.get("CaseId") == c["id"] for a in db.c["actions"]))


def test_delete_case(env):
    db, data = env["db"], env["data"]
    c = _case_with_links(db)
    cid = c["id"]
    acts = [a["id"] for a in db.c["actions"] if a.get("CaseId") == cid]
    linked = [d["id"] for d in db.c["defects"] if d.get("caseId") == cid]
    lnc = [n["id"] for n in db.c["ncrs"] if n.get("caseId") == cid]
    assert linked and lnc
    dlg = UC.CaseDialog(db, env["writer"], cid)
    assert dlg.b_del.isVisibleTo(dlg)
    files, mem = _snap(env)
    _yes(env, False)
    assert not dlg.delete_case() and _snap(env) == (files, mem) and env["asks"][-1][0] == f"{c['CaseNo']} RCA를 삭제할까요?"
    assert "삭제 후 10초 안에 되돌릴 수 있습니다" in env["asks"][-1][1] and f"조치 {len(acts)}건 함께 삭제" in env["asks"][-1][1]
    _yes(env, True)
    assert dlg.delete_case() and dlg.deleted and dlg.result() == QDialog.Accepted
    assert _rec(data, "cases", cid) is None and db.by_id("cases", cid) is None
    assert all(_rec(data, "actions", a) is None and db.by_id("actions", a) is None for a in acts)
    assert all(_rec(data, "ncrs", i)["caseId"] == "" for i in lnc) and all(_rec(data, "defects", i)["caseId"] == "" for i in linked)
    assert db.by_id("ncrs", c["NcrId"]) is not None                                       # NCR · 불량은 남음 (연결만 풀림)


def test_delete_refused_keeps_file_and_memory(env, monkeypatch):
    db = env["db"]
    cid = _case_with_links(db)["id"]
    dlg = UC.CaseDialog(db, env["writer"], cid)
    files, mem = _snap(env)
    _yes(env)
    _refuse(monkeypatch, env)
    assert not dlg.delete_case() and env["boxes"][-1][:2] == ("warning", "삭제하지 못했습니다")
    assert _snap(env) == (files, mem) and not dlg.deleted and dlg.result() != QDialog.Accepted


def test_delete_readonly(env):
    db = env["db"]
    cid = db.c["cases"][0]["id"]
    dlg = UC.CaseDialog(db, None, cid, readonly_reason="시험")
    files, mem = _snap(env)
    _yes(env)
    assert not dlg.b_del.isVisibleTo(dlg) and not dlg.delete_case() and _snap(env) == (files, mem) and not env["asks"]


# ---- 8D 보고서 ----
def test_report_pdf(env, monkeypatch, tmp_path):
    db = env["db"]
    c = next(c for c in db.c["cases"] if c.get("DefectIds"))
    dlg = UC.CaseDialog(db, env["writer"], c["id"])
    asked = []
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: asked.append(default.name) or str(tmp_path / default.name))
    monkeypatch.setattr(UP, "ask_open", lambda parent, path: asked.append("열기?") and False)
    files, mem = _snap(env)                                                               # 보고서 전 (DB 파일 · 메모리)
    dlg.btns["report"].click()                                                            # 단추 → 같은 일
    path = dlg.report()
    assert asked == [f"8D_{c['CaseNo']}.pdf", "열기?"] * 2 and path.endswith(".pdf")
    data = open(path, "rb").read()
    assert data.startswith(b"%PDF") and len(data) > 3000
    assert _snap(env) == (files, mem) and not dlg.changed                                 # 보고서는 아무것도 저장하지 않음
    c["CaseNo"] = 'RCA/2026:01*"x"'                                                       # 검토 (PR #29): 번호에 경로 글자가 있어도 폴더로 갈라지지 않음
    asked.clear()
    p2 = dlg.report()
    assert asked[0] == "8D_RCA_2026_01__x_.pdf" and Path(p2).parent == tmp_path and open(p2, "rb").read(4) == b"%PDF"


def test_safe_file_names():
    from qis.ui.pages.ncr_print import default_path, safe_name
    assert safe_name("NCR_QNCN-2026-101.pdf") == "NCR_QNCN-2026-101.pdf"                  # 보통 이름은 그대로 (v6 과 같음)
    assert safe_name("8D_A/B\\C:D*E?F\"G<H>I|J\tK.pdf") == "8D_A_B_C_D_E_F_G_H_I_J_K.pdf"
    assert safe_name("CON.pdf") == "_CON.pdf" and safe_name("lpt1") == "_lpt1" and safe_name("x. ") == "x" and safe_name("") == "_"
    assert default_path("NCR_1/2.html").name == "NCR_1_2.pdf"
