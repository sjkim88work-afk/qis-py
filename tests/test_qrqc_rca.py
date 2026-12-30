"""신속대응 → RCA 넘기기 (qis/domain/qrqc_rca.py, v6.1 에 없음): 채우는 칸, 항목 상태가 RCA 를 따르는지, 잠금, 있는 RCA 에 잇기, 삭제 · 취소, 화면."""
from __future__ import annotations

import copy

import pytest
from test_qrqc_ui import _rec, env  # noqa: F401  (시험 준비를 같이 씀)

from qis.db import Store
from qis.domain import Db
from qis.domain import qrqc as Q
from qis.domain import qrqc_form as QF
from qis.domain import qrqc_rca as QR
from qis.domain import rca_case as C
from qis.domain import rca_new as N
from qis.paths import db_path
from qis.ui.pages import qrqc_form as UQ
from qis.ui.pages import qrqcs as UP
from qis.ui.pages import rca_case as UC

TODAY = "2026-12-15"


def _crit(**kw):
    return {k: {"s": s, "done": d, "checker": "확인자", "note": n, "photos": []} for k, (s, d, n) in kw.items()}


def _db(crit=None, extra=(), **q):
    r = {"id": "q1", "no": "QRQC-26-12-01", "date": "2026-12-10", "part": "래치", "partNo": "P-1", "line": "2라인", "issue": "걸림 불량", "owner": "김담당",
         "action": "선별 중", "crit": crit or {}, "logs": [], **q}
    return Db.from_records([{"coll": "qrqcs", "id": "q1", "data": r},
                            {"coll": "parts", "id": "p1", "data": {"id": "p1", "partNo": "P-1", "name": "래치", "supplierId": "s1"}},
                            {"coll": "suppliers", "id": "s1", "data": {"id": "s1", "name": "협력"}},
                            *[{"coll": c, "id": d["id"], "data": d} for c, d in extra]], today=TODAY)


def _apply(db, d):
    assert d.changes
    for c, i, x in d.changes:
        db.remove(c, i) if x is None else db.put(c, x, i)
    db.changed()
    return d


def _go(db):
    return db.by_id("cases", _apply(db, QR.handover(db, "q1")).ret)


def _s(db, k):
    return Q.qq_s(db.by_id("qrqcs", "q1"), k)


def test_handover_fills_rca():
    db = _db(_crit(cont=("G", "2026-12-11", "전수 선별\n격리"), rca=("Y", "", "스프링 간섭"), act=("Y", "", "지그 수정"), ep=("Y", "", ""),
                   pfmea=("NA", "", "변경 없음")))
    p = QR.plan(db, "q1")
    assert p["kind"] == "new" and "원인분석" in p["ask"]["items"][1] and "PFMEA / CP" in p["ask"]["items"][2]
    c = _go(db)
    assert (c["Title"], c["Origin"], c["PartId"], c["SupplierId"], c["Owner"]) == ("래치 — 걸림 불량", "공정", "p1", "s1", "김담당")
    assert c["Description"] == "걸림 불량\n[발견 장소] 2라인\n[봉쇄조치] 전수 선별\n격리\n[조치사항] 선별 중"
    assert (c["ContainDate"], c["ContainScope"], c["CauseOccur"], c["PokaYoke"]) == ("2026-12-11", "전수 선별 / 격리", "스프링 간섭", "검토중")
    assert (c["FMEAUpdate"], c["CPUpdate"], c["DocNAReason"]) == ("해당없음", "해당없음", "변경 없음")
    assert [(a["Title"], a["Category"], a["ActionStatus"], a["DueDate"], a["Assignee"]) for a in db.c["actions"]] == [
        ("지그 수정", "발생대책", "진행", "2026-12-17", "김담당")]
    r = db.by_id("qrqcs", "q1")
    assert r["caseId"] == c["id"] and r["rcaKeys"] == ["rca", "act", "ep", "ver", "sw"]      # 해당 없음인 PFMEA 는 그대로
    assert r["crit"]["rca"]["note"] == "스프링 간섭" and r["logs"][-1]["text"] == f"RCA로 넘김 — {c['CaseNo']}"
    assert [_s(db, k) for k in ("cont", "rca", "act", "ep", "ver", "pfmea", "sw")] == ["G", "Y", "Y", "Y", "R", "NA", "R"]
    assert QR.plan(db, "q1")["kind"] == "open" and not QR.handover(db, "q1").changes            # 두 번 눌러도 하나만


def test_status_follows_rca_and_locks():
    db = _db(_crit(rca=("Y", "", "원인")))
    cid = _go(db)["id"]
    b = QF.crit_save(db, QF.crit_draft(db, "q1", "rca"))
    assert b.error == "이 항목은 RCA에서 적습니다" and not b.changes
    d = QF.crit_draft(db, "q1", "cont")
    QF.crit_set(db, d, "s", "G")
    assert not QF.crit_save(db, d).error                                                       # 봉쇄조치는 신속대응에서
    a1 = _apply(db, C.ghost_add(db, cid, "발생대책", "지그 수정")).ret
    assert _s(db, "act") == "Y"
    _apply(db, C.act_set(db, a1, "DoneDate", "2026-12-13"))
    assert _s(db, "act") == "Y"                                                                # 유출대책이 아직 없음
    a2 = _apply(db, C.ghost_add(db, cid, "유출대책", "검사 추가")).ret
    _apply(db, C.act_set(db, a2, "DoneDate", "2026-12-14"))
    assert _s(db, "act") == "G" and Q.qq_c(db.by_id("qrqcs", "q1"), "act")["done"] == "2026-12-14"
    _apply(db, C.act_set(db, a2, "ActionStatus", "진행"))                                         # RCA 에서 되돌리면 신속대응도
    assert _s(db, "act") == "Y" and Q.qq_c(db.by_id("qrqcs", "q1"), "act")["done"] == ""
    for k, v in (("PokaYoke", "적용완료"), ("VerifyEnd", "2026-12-14"), ("VerifyResult", "합격"), ("FMEAUpdate", "완료"), ("WSUpdate", "해당없음")):
        _apply(db, C.set_field(db, cid, k, v))
    assert [_s(db, k) for k in ("ep", "ver", "pfmea", "sw")] == ["G", "G", "Y", "NA"]
    assert Q.qq_c(db.by_id("qrqcs", "q1"), "ep")["done"] == TODAY and Q.qq_c(db.by_id("qrqcs", "q1"), "ver")["done"] == "2026-12-14"
    cards = {x["k"]: x for x in QF.detail(db, "q1")["cards"]}
    assert cards["pfmea"]["rca"] and cards["pfmea"]["note"] == "FMEA 완료 · 관리계획서 미정" and not cards["lpa"]["rca"]
    assert Q.row(db, db.by_id("qrqcs", "q1"))["rca"].endswith(" · 접수 단계")


@pytest.mark.parametrize("tier,stage,status,want", [
    ("TIER 2", "원인분석", "진행중", "Y"), ("TIER 2", "대책", "진행중", "G"), ("TIER 0", "종결", "종결", "Y"), ("TIER 2", "종결", "종결", "G")])
def test_cause_state(tier, stage, status, want):
    c = {"id": "c", "Tier": tier, "Stage": stage, "Status": status, "Log": [{"from": "원인분석", "to": "대책", "date": "2026-12-12"}]}
    assert QR.crit_state(c, [], "rca") == (want, "2026-12-12" if want == "G" else "")


def test_finished_items_stay_finished():
    db = _db(_crit(rca=("G", "2026-12-11", "원인 확정"), act=("G", "2026-12-12", "지그 교체")))
    c = _go(db)
    assert db.by_id("qrqcs", "q1")["rcaKeys"] == ["ep", "ver", "pfmea", "sw"] and _s(db, "rca") == _s(db, "act") == "G"
    assert c["CauseOccur"] == "원인 확정" and [(a["ActionStatus"], a["DoneDate"]) for a in db.c["actions"]] == [("완료", "2026-12-12")]


def test_attach_to_rca_of_same_issue_keeps_what_is_there():
    old = {"id": "c9", "CaseNo": "RCA-9", "Title": "있던 제목", "Status": "진행중", "Stage": "접수", "Created": "2026-12-10", "CauseOccur": "", "DefectIds": []}
    iss = {"id": "i1", "no": "ISS-1", "title": "이슈", "caseIds": ["c9"], "logs": []}
    db = _db(_crit(rca=("Y", "", "원인")), extra=[("cases", old), ("issues", iss)], issueId="i1")
    assert QR.plan(db, "q1")["kind"] == "attach"
    c = _go(db)
    assert c["id"] == "c9" and c["Title"] == "있던 제목" and c["CauseOccur"] == "원인" and len(db.c["cases"]) == 1
    assert db.by_id("issues", "i1")["caseIds"] == ["c9"]


def test_defect_goes_to_the_same_rca():
    db = _db(extra=[("defects", {"id": "d1", "date": "2026-12-10", "partNo": "P-1", "qty": 3, "source": "공정", "qrqcId": "q1", "type": "치수"})])
    c = _go(db)
    assert c["DefectIds"] == ["d1"] and c["DefectQty"] == "3" and c["DefectType"] == "치수" and db.by_id("defects", "d1")["caseId"] == c["id"]
    db.put("defects", {"id": "d2", "date": "2026-12-11", "partNo": "P-1", "qty": 2, "source": "공정", "qrqcId": "q1"}, "d2")
    db.changed()
    assert N.defect_plan(db, "d2")["kind"] == "attach"                                          # 넘긴 뒤 등록한 불량도 새 RCA 를 만들지 않음
    _apply(db, N.from_defect(db, "d2"))
    assert len(db.c["cases"]) == 1 and db.c["cases"][0]["DefectIds"] == ["d1", "d2"]


def test_delete_or_cancel_gives_items_back():
    db = _db(_crit(rca=("Y", "", "원인")))
    cid = _go(db)["id"]
    _apply(db, C.set_field(db, cid, "Status", "취소"))
    assert QR.keys_of(db, db.by_id("qrqcs", "q1")) == [] and QR.plan(db, "q1")["kind"] == "new"
    _apply(db, C.set_field(db, cid, "Status", "진행중"))
    assert QR.keys_of(db, db.by_id("qrqcs", "q1"))
    assert any("QRQC-26-12-01" in x for x in N.del_ask(db, cid)["items"])
    _apply(db, N.delete_case(db, cid))
    r = db.by_id("qrqcs", "q1")
    assert not r["caseId"] and r["rcaKeys"] == [] and r["crit"]["rca"]["note"] == "원인"
    assert not QF.crit_save(db, QF.crit_draft(db, "q1", "rca")).error


def test_unlinked_records_not_touched():
    db = _db(_crit(rca=("Y", "", "원인")))
    before = copy.deepcopy(db.c["qrqcs"])
    QR.sync_all(db.c, TODAY, "2026-12-15T00:00:00.000Z")
    assert db.c["qrqcs"] == before and "caseId" not in before[0]


# ---- 화면 ----
def test_window_handover_saves_and_reopens(env, monkeypatch):
    db, data = env["db"], env["data"]
    seen = []
    monkeypatch.setattr(UC.CaseDialog, "exec", lambda self: seen.append((self.cid, self.tab)) or self.result())
    dlg = UQ.QrqcDialog(db, env["writer"], "w1")
    assert dlg.b_rca.isVisibleTo(dlg) and not dlg.b_case.isVisibleTo(dlg)
    env["answers"]["confirm"] = False
    assert not dlg.to_rca() and not db.by_id("qrqcs", "w1").get("caseId")                       # 묻는 말에서 취소
    env["answers"]["confirm"] = True
    dlg.pick("lpa")
    dlg.cset("s", "Y")
    assert not dlg.to_rca() and "먼저 저장" in env["boxes"][-1][2]                                  # 쓰던 항목이 있으면 먼저 저장
    assert dlg.crit_save()
    assert dlg.to_rca() and dlg.changed
    r = _rec(data, "qrqcs", "w1")
    assert r["caseId"] == seen[0][0] and _rec(data, "cases", r["caseId"])["Origin"] == "공정"
    assert not dlg.b_rca.isVisibleTo(dlg) and dlg.b_case.isVisibleTo(dlg)
    k = r["rcaKeys"][0]
    dlg.pick(k)
    assert not dlg.ed_note.isEnabled() and not dlg.ed_save.isVisibleTo(dlg.editor) and dlg.ed_go.isVisibleTo(dlg.editor) and dlg.ed_rca.isVisibleTo(dlg.editor)
    dlg.cset("s", "G")
    assert not dlg.draft.dirty
    dlg.ed_go.click()
    assert dlg.draft is None
    assert seen[-1] == (r["caseId"], QR.TAB[k])
    dlg.pick("cont")
    assert dlg.ed_note.isEnabled() and dlg.ed_save.isVisibleTo(dlg.editor) and not dlg.ed_go.isVisibleTo(dlg.editor)
    no = db.by_id("cases", r["caseId"])["CaseNo"]
    page = UP.QrqcPage(db, env["writer"])
    page.set_filter("", "")
    assert any(no in UP.cell_html(x, UP.C_NO) for x in page.model.cells)
    cd = UC.CaseDialog(db, env["writer"], r["caseId"])
    assert [b.text() for b in cd.qq_btns] == [f"신속대응 {r['no']} 열기"]
    st = Store(db_path(data))                                                                   # 다시 열어도 같음
    assert Db.from_store(st, today=db.today).by_id("qrqcs", "w1") == db.by_id("qrqcs", "w1")
    st.close()


def test_now_line_points_to_the_latest_item(env):
    d = QF.detail(_db(_crit(cont=("G", "2026-12-11", ""))), "q1")["now"]                          # 발견 12-10 → 원인분석 12-12
    assert (d["k"], d["days"], d["plan"], d["more"], d["rca"]) == ("rca", -3, "12-12", 0, False)
    assert QF.detail(_db(ac="2026-12-14"), "q1")["now"] is None                                    # 끝난 건
    n = QF.detail(_db(_crit(cont=("G", "2026-12-15", "")), date="2026-12-14"), "q1")["now"]
    assert (n["k"], n["days"]) == ("rca", 1)
    dlg = UQ.QrqcDialog(env["db"], env["writer"], "w1")
    k = dlg._d["now"]["k"]
    dlg.b_now.click()
    assert dlg.draft.k == k
    dlg.b_now.click()
    assert dlg.draft.k == k                                                                        # 다시 눌러도 접히지 않음


def test_window_readonly_has_no_handover(env):
    dlg = UQ.QrqcDialog(env["db"], None, "w1", readonly_reason="읽기 전용")
    assert not dlg.b_rca.isVisibleTo(dlg)
