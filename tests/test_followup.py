"""협력사 F/U 규칙 (qis/domain/followup.py) — 단계마다 누가 · 무엇을 · 언제까지, 빠진 것, 독촉 (v6.1 에 없는 규칙)."""
from __future__ import annotations

import pytest

from qis.domain import Db
from qis.domain import followup as F
from qis.domain import ncr_actions as A
from qis.domain import progress as P
from qis.domain import rules as R

T = "2026-12-30"
SC = {k: 1 for k in ("d1", "d2", "d3", "d4", "d5", "d6", "d7", "d8")}
EV = {"id": "e1", "type": "8D 보고서", "date": "2026-12-12", "sc": {**SC, "d4": 0.5, "d7": 0}}
BASE = {"supplierId": "s1", "owner": "담당", "reqType": "8D 보고서", "partName": "브래킷", "issueDate": "2026-12-01", "notifyDate": "2026-12-01",
        "requestDate": "2026-12-01", "d3Due": "2026-12-02", "d3Date": "2026-12-02", "contain": [{"loc": "창고", "target": 10, "sorted": 10, "ng": 0}],
        "dueDate": "2026-12-08", "defectIds": []}
REPLY = {"replyDate": "2026-12-08", "replyDocs": [{"id": "f1"}]}


def db_of(*ncrs, defects=(), settings=None):
    recs = [{"coll": "suppliers", "id": "s1", "data": {"id": "s1", "name": "가나", "contacts": [
        {"role": "품질 담당", "name": "담당자", "email": "a@example.com", "primary": True, "active": True}]}}]
    recs += [{"coll": "ncrs", "id": n["id"], "data": n} for n in ncrs] + [{"coll": "defects", "id": d["id"], "data": d} for d in defects]
    return Db.from_records(recs, today=T, now=T + "T00:00:00.000Z")


def ncr(i="n1", **k):
    return {**BASE, "id": i, "no": f"NCR-{i}", **k}


def one(**k) -> F.Row:
    rs = F.rows(db_of(ncr(**k)))
    assert len(rs) == 1
    return rs[0]


def st(r, lab):
    return next(x for x in r.steps if x["l"] == lab)


def test_not_notified():
    r = one(notifyDate="", requestDate="", d3Date="", contain=[])
    assert (r.who, r.btn, r.act) == ("me", "통보 완료", ("ncrQuickNotify", "n1"))
    assert r.due == "2026-12-02" and r.days == 28 and st(r, "통보")["st"] == "late"


def test_reply_late_asks_supplier():
    r = one()
    assert (r.who, r.ask, r.btn, r.act, r.days) == ("sup", True, "독촉", ("ncrNudge", "n1"), 22)
    assert r.do == "대책서 회신을 요청하세요" and r.missing == ["대책서"] and "독촉 없음" in r.detail
    assert [x["st"] for x in r.steps] == ["done", "done", "done", "late", "todo", "todo", "todo"] and st(r, "대책서")["t"] == "D+22"


def test_waiting_before_due():
    r = one(dueDate="2027-01-04")
    assert (r.who, r.ask, r.btn, r.days, r.soon, r.missing) == ("wait", False, "열기", -5, True, [])
    assert st(r, "대책서") == {"l": "대책서", "t": "D-5", "st": "cur"}


def test_d3_late_comes_before_reply():
    r = one(d3Date="", contain=[], dueDate="2027-01-10")
    assert r.do == "D3 봉쇄 결과를 요청하세요" and r.due == "2026-12-02" and r.missing == ["선별 결과"]
    assert st(r, "D3 봉쇄")["st"] == "late" and st(r, "대책서") == {"l": "대책서", "t": "01-10", "st": "todo"}
    r = one(d3Date="", contain=[])                                   # 둘 다 늦으면 대책서부터
    assert r.do == "대책서 회신을 요청하세요" and "D3 봉쇄 결과도 없음" in r.detail and r.missing == ["선별 결과", "대책서"]


def test_review_late_is_ours():
    n = ncr(**REPLY)
    db = db_of(n)
    r = F.rows(db)[0]
    assert (r.who, r.ask, r.btn, r.act) == ("me", False, "평가하기", ("editNcr", "n1", None, "reply"))
    assert r.due == "2026-12-11" and r.days == 19 and F.due_badge(r) == ("우리 지연 19일", "bad") and st(r, "승인")["st"] == "late"
    assert [x["l"] for x in P.late_info(db, "ncr", db.ncrs[0])] == ["대책서 검토"]
    assert P.prog_due(db.ncrs[0], db) == {"next": "대책서 검토 기한", "nextDate": "2026-12-11"}


def test_resubmission_late():
    db = db_of(ncr(**REPLY, evals=[EV], validity="보완요청", evalVerdict="보완요청", evalScore=78))
    n, r = db.ncrs[0], F.rows(db)[0]
    assert R.resub_due(db, n) == "2026-12-17"                        # 평가한 날 + 5일
    assert (r.who, r.ask, r.btn, r.days) == ("sup", True, "독촉", 13) and r.do == "보완 대책서를 요청하세요"
    assert r.missing == ["D7 재발방지", "D4 근본원인"]                 # 미흡 먼저, 다음은 부분
    assert st(r, "대책서")["t"] == "재회신 D+13" and st(r, "승인")["st"] == "todo"
    assert [x["l"] for x in P.late_info(db, "ncr", n)] == ["보완 대책서 회신"]
    n2 = {**n, "dueDate": "2027-01-05"}                              # 회신 기한을 뒤로 고쳤으면 그 날
    assert R.resub_due(db, n2) == "2027-01-05"


def test_resubmitted_goes_back_to_review():
    r = one(**REPLY, evals=[EV], validity="보완요청", resubs=[{"date": "2026-12-28"}], resubPending={"date": "2026-12-28", "evalId": "e1"})
    assert r.btn == "평가하기" and r.due == "2026-12-31" and st(r, "대책서")["t"] == "12-28" and st(r, "승인") == {"l": "승인", "t": "D-1", "st": "cur"}


def test_verification():
    lots = [{"lot": "1", "insp": 5, "ng": 0}, {"lot": "2", "insp": 5, "ng": 0}]
    r = one(**REPLY, validity="적정", approvedDate="2026-12-10", verifyDue="2027-01-01", vlots=lots)
    assert (r.who, r.btn, r.days, r.missing) == ("me", "검증 입력", -2, ["검증 LOT 1개"]) and "3 LOT 중 2 합격" in r.detail
    r = one(**REPLY, validity="적정", approvedDate="2026-12-10", verifyDate="2026-12-20", verifyResult="무효 (재발)")
    assert r.hot and st(r, "검증")["st"] == "late"


def test_far_late_while_waiting_and_while_we_are_late():
    far = {"reqDate": "2026-12-20", "due": "2026-12-25"}
    r = one(dueDate="2027-01-04", far=far)
    assert r.do == "FAR 분석 결과를 요청하세요" and r.days == 5 and r.act == ("ncrNudge", "n1")
    r = one(**REPLY, far=far)
    assert r.who == "me" and r.ask and "FAR 분석 회신도 D+5" in r.detail and F.in_view(r, "sup") and F.in_view(r, "me")


def test_missing_records():
    r = one(replyDate="2026-12-29", owner="", supplierId="", contain=[])
    assert r.missing == ["선별 수량", "대책서 파일", "협력사", "담당"] and r.sup == "협력사 미정"


def test_closed_and_info_only():
    assert F.rows(db_of(ncr(reqType="단순 통보"), ncr("n2", **REPLY, validity="적정", verifyDate="2026-12-20", verifyResult="유효"))) == []
    r = one(reqType="단순 통보", notifyDate="", d3Date="")
    assert [x["st"] for x in r.steps] == ["done", "late", "skip", "skip", "skip", "skip", "todo"]


def test_audit_ncr_is_marked():
    assert one(basis="공정 감사").tag == "감사 지적" and one().tag == ""


def test_defects_without_ncr():
    d = {"date": "2026-12-28", "partName": "커버", "partNo": "P", "type": "이물", "qty": 5, "supplierId": "s1", "disposition": "반품"}
    big = {**d, "id": "d1", "resp": "협력사", "sevManual": "A", "source": "고객 클레임", "qty": 500}
    far = {**d, "id": "d2", "resp": "미정", "inv": {"farReq": "2026-12-20", "farDue": "2026-12-25"}}
    house = {**d, "id": "d3", "resp": "사내"}
    by = {r.id: r for r in F.rows(db_of(defects=(big, far, house)))}
    assert set(by) == {"d1", "d2"}
    assert by["d1"].act == ("ncrFromDefect", "d1") and by["d1"].missing == ["NCR"]
    assert by["d2"].who == "sup" and by["d2"].days == 5 and by["d2"].act == ("editInv", "d2")


def test_order_filter_kpis():
    db = db_of(ncr("late"), ncr("wait", dueDate="2027-01-04"), ncr("far", dueDate="2027-02-04"), ncr("rev", **REPLY),
               ncr("d3", d3Date="", dueDate="2027-01-10"))
    assert [r.id for r in F.rows(db)] == ["d3", "late", "rev", "wait", "far"]
    k = F.kpis(F.rows(db))
    assert {x: k[x]["v"] for x in k} == {"sup": 2, "me": 1, "soon": 1, "miss": 2} and k["me"]["s"] == "기한 지남 1건"
    assert [r.id for r in F.pick(db, "sup")] == ["d3", "late"] and [r.id for r in F.pick(db, q="ncr-rev")] == ["rev"]
    assert F.pick(db, sup="s1", owner="없는 사람") == [] and F.badge_n(db) == 3


@pytest.mark.parametrize("kind, extra, due", [
    ("d3", {"d3Date": "", "dueDate": "2027-01-10"}, "2026-12-02"),
    ("resub", {**REPLY, "evals": [EV], "validity": "보완요청"}, "2026-12-17"),
    ("far", {"dueDate": "2027-01-10", "far": {"reqDate": "2026-12-20", "due": "2026-12-25"}}, "2026-12-25"),
])
def test_nudge_for_each_request(kind, extra, due):
    db = db_of(ncr(**extra))
    d = A.nudge_defaults(db, "n1")
    assert A.can_nudge(db, "n1") and d["text"].startswith(A.NUDGE_KO[kind] + " 독촉 —") and due in d["text"]
    _, sub, body = A.nudge_mail(db, "n1")
    assert sub.endswith(A.NUDGE_KO[kind] + " 요청") and due in body and "대책서 회신 기한" not in body.replace("보완 대책서 회신 기한", "")
    b = A.nudge(db, "n1", d["method"], d["party"], d["text"])
    rec = next(x for c, i, x in b.changes if (c, i) == ("ncrs", "n1"))
    assert rec["logs"][-1]["nudgeFor"] == kind
    db2 = db_of(rec)
    assert "(2차)" in A.nudge_defaults(db2, "n1")["text"] and "독촉 1회 (12-30)" in F.rows(db2)[0].detail
    assert A.nudges_of(rec, "reply") == []                            # 대책서 회신 독촉 횟수에는 들지 않음


def test_rules_off_is_v61(v61_rules):
    db = db_of(ncr(**REPLY), ncr("n2", d3Date="", dueDate="2027-01-10"))
    assert P.late_info(db, "ncr", db.ncrs[0]) == [] and not A.can_nudge(db, "n2")
