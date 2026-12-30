"""점검 대상 선정 — 사용자의 엑셀 (2027 협력사 점검계획) 과 같은 판정이 나오는지, QIS 근거 · 심사 계획 · 자체점검 · 화면."""
from __future__ import annotations

import pytest

from qis import attach as A
from qis.db import Store
from qis.domain import Db
from qis.domain import master as M
from qis.domain import supaudit as S
from qis.domain import supcheck as K
from qis.paths import db_path
from qis.ui import undo
from qis.ui.pages import supaudit as U
from qis.ui.pages import supcheck as V
from test_supaudit import T, env  # noqa: F401

KEYS = [k for k, *_ in K.ITEMS]


def pk(i="p1", pts=(), sid="s1", y="2027", **k):
    return {"id": i, "year": y, "supplierId": sid, "supplierName": "가나", "pts": {a: n for a, n in zip(KEYS, pts) if n is not None}, **k}


def db_of(*recs, sups=("s1", "s2", "s3"), today=T):
    rs = [{"coll": "suppliers", "id": i, "data": {"id": i, "name": f"업체{i}"}} for i in sups]
    return Db.from_records(rs + [{"coll": c, "id": d["id"], "data": d} for c, d in recs], today=today)


# 엑셀 '업체입력' 의 점수 · 표시 (업체 이름은 뺌) → 엑셀의 점수 · 판정
SHEET = [((3, 0, 3, 2, 3), ["re"], ["real", "doc", "rep"], 66.7, "must"), ((3, 0, 3, 0, 1), ["sev"], ["real", "rep"], 50.0, "must"),
         ((3, 0, 1, 0, 3), ["re"], ["real", "rep"], 46.7, "must"), ((2, 3, 0, 0, 2), ["cust"], ["real", "doc"], 46.7, "must"),
         ((2, 1, 2, 2, 2), [], ["doc", "rep", "care"], 53.3, "rec"), ((3, 0, 2, 0, 2), [], ["real", "doc", "rep"], 48.3, "rec"),
         ((2, 0, 2, 0, 2), [], ["rep", "care"], 40.0, "rec"), ((1, 0, 2, 0, 1), [], ["care"], 26.7, "self"), ((1, 0, 2, 0, 1), [], ["real"], 26.7, "self")]


@pytest.mark.parametrize("pts, must, site, score, key", SHEET)
def test_same_as_sheet(pts, must, site, score, key):
    j = K.judge(K.cfg(db_of(), "2027"), pk(pts=pts, must=must, site=site))
    assert (j.score, j.key, j.blanks) == (score, key, 2)
    assert j.worst == ("must" if key == "rec" else "")            # 인증 · 제품안전 빈칸을 채우면 바뀔 수 있는 곳


def test_judge_edges():
    c = K.cfg(db_of(), "2027")
    j = lambda **k: K.judge(c, pk(**k))  # noqa: E731
    assert j().key == "none" and j(hold="조사 중", must=["re"]).key == "hold" and j(must=["re"]).key == "must"
    full = dict(site=["real", "doc"], safe="N")
    assert j(pts=(3, 0, 3, 0, 3, 0), **full).t == "필수 방문" and j(pts=(3, 0, 3, 0, 3, 0), site=["real"], safe="N").key == "self"
    assert j(pts=(2, 0, 2, 0, 2, 0), **full).worst == "" and j(pts=(2, 0, 2, 0, 2, 0), **{**full, "safe": "Y"}).score == 50.0
    assert j(pts=(1, 0, 0, 0, 0, 0), safe="N", selfs=[{"month": 1, "result": "방문 필요"}]).key == "must"


def test_cfg_by_year():
    db = db_of()
    v = {**K.cfg(db, "2027"), "rec": 50}
    db.settings.update(K.save_cfg(db, "2027", v)[0][0][2])
    assert (K.cfg(db, "2026")["rec"], K.cfg(db, "2027")["rec"], K.cfg(db, "2028")["rec"]) == (40, 50, 50)
    err = lambda **k: K.save_cfg(db, "2027", {**v, **k})[1]  # noqa: E731
    assert "100" in err(w={**v["w"], "rep": 30}) and err(rec=70) and err(site=None) and err(self=0)


def dfct(i, day, **k):
    return {"id": i, "supplierId": "s1", "date": day, "resp": "협력사", "type": "치수", "partNo": "A", "source": "수입검사", "qty": 1, **k}


def test_evidence_from_records():
    db = db_of(("defects", dfct("d1", "2026-11-01")), ("defects", dfct("d2", "2026-12-01", source="공정")), ("defects", dfct("d0", "2026-05-01")),
               ("defects", dfct("dx", "2026-12-02", resp="사내")), ("parts", {"id": "p", "partNo": "A", "supplierId": "s1", "safety": "S"}),
               ("ncrs", {"id": "n1", "no": "N-1", "supplierId": "s1", "issueDate": "2026-11-02", "notifyDate": "2026-11-03", "defectIds": ["d1"],
                         "reqType": "8D 보고서", "dueDate": "2026-11-10"}))
    e = K.evidence(db, "s1")
    assert e.pts["rep"] == 2 and e.pts["proc"] == 2 and "rep" in e.site and "cust" not in e.pts and "chg" not in e.pts and "안전특성 부품 1개" == e.safe
    assert e.must["re"].startswith("2026-12-01") and e.pts["act"] == 3                # 통보 뒤 같은 유형 · 같은 품번
    assert [x["date"] for x in e.facts] == ["2026-11-01", "2026-11-02", "2026-12-01"] and "회신 지연" in e.facts[1]["text"]
    db = db_of(("defects", dfct("d1", "2026-11-01")), ("ncrs", {"id": "n1", "no": "N-1", "supplierId": "s1", "issueDate": "2026-11-02",
               "notifyDate": "2026-11-03", "defectIds": ["d1"], "reqType": "8D 보고서", "dueDate": "2026-11-10"}))
    e = K.evidence(db, "s1")
    assert e.pts["act"] == 2 and not e.must and not e.site
    assert K.evidence(db, "s2").facts == [] and K.evidence(db, "").pts == {}


VIS = dict(pts=(3, 0, 3, 0, 3, 0), site=["real", "doc"], safe="N")
SLF = dict(pts=(1, 0, 1, 0, 1, 0), safe="N")


def test_plans_from_visits_only():
    db = db_of(("sapicks", pk("p1", month=1, **VIS)), ("sapicks", pk("p2", sid="s2", month=5, reason="누설", **VIS)), ("sapicks", pk("p3", sid="s3", month=2, **SLF)))
    b = K.make_plans(db, "2027")
    assert [(a["supplierId"], a["planDate"], a["no"], a["note"]) for _c, _i, a in b.changes] == [
        ("s1", "2027-01-29", "SA-27-001", ""), ("s2", "2027-05-31", "SA-27-002", "누설")]        # 1월 31일은 일요일
    for c, i, a in b.changes:
        db.put(c, a)
    assert K.make_plans(db, "2027").error and K.summary(db, "2027")["planned"] == 2
    assert S.year_sum(db, "2027")["plan"] == 2                                        # 자체점검은 심사로 세지 않음
    db.put("sapicks", pk("p1", month=1, **SLF))
    p, j = next(x for x in K.ranked(db, "2027") if x[0]["id"] == "p1")
    assert K.state(db, p, j).t == "심사 계획이 남아 있음"
    db = db_of(("sapicks", pk("p1", **VIS)), ("sapicks", pk("p2", sid="s2", month=3, **VIS)), today="2027-04-02")
    assert [w for _p, w in K.to_plan(db, "2027")[1]] == ["점검할 달이 없음", "3월이 지남 — 달을 바꾸세요"] and K.late_n(db) == 1


def test_self_check_flow():
    db = db_of(("sapicks", pk(month=1, **SLF)), today="2027-02-03")
    p = db.c["sapicks"][0]
    t = lambda m=1: K.self_state(db, db.c["sapicks"][0], m).t  # noqa: E731
    assert K.slots(K.cfg(db, "2027"), p, "self") == [1, 7] and t() == "1월 요청 지연 3일" and t(7) == "7월 예정" and K.late_n(db) == 1
    save = lambda **v: K.save_self(db, "p1", 1, v)  # noqa: E731
    assert save(dueDate="2027-02-01").error and save(result="적합").error and save(reqDate="2027-02-04").error
    db.put("sapicks", save(reqDate="2027-01-10", dueDate="2027-01-24").record)
    assert t() == "1월 자료 지연 10일"
    db.put("sapicks", save(reqDate="2027-01-10", dueDate="2027-01-24", recvDate="2027-02-01").record)
    assert t() == "1월 자료 검토" and K.late_n(db) == 0
    b = save(reqDate="2027-01-10", recvDate="2027-02-01", result="방문 필요")
    db.put("sapicks", b.record)
    assert "필수 방문" in b.message and K.ranked(db, "2027")[0][1].key == "must" and K.summary(db, "2027")["self_n"] == 1
    assert K.save_self(db, "p1", 1, {}).record["selfs"] == []


def test_save_checks_and_supplier_delete():
    db = db_of(("sapicks", pk(month=3, trip="천안", **VIS)), ("sapicks", pk("p2", sid="s2", month=4, trip="천안", **VIS)))
    assert K.save(db, None, K.blank("2027")).error and "이미" in K.save(db, None, K.blank("2027", "s1")).error
    assert not K.save(db, None, K.blank("2028", "s1")).error and [x["id"] for x in K.free_sups(db, "2027")] == ["s3"]
    assert "3월, 4월" in K.trip_warn(db, "2027")[0]
    assert any("점검 대상 선정 1건" in x for x in M.del_sup_ask(db, "s1")["items"])
    first, mains, *_ = M.del_sup(db, "s1")
    assert mains == [("sapicks", "p1")]
    r = next(d for c, _i, d in first if c == "sapicks")
    r["basis"] = [{"date": T, "text": "x"}]
    db.put("sapicks", r)
    assert K.save(db, "p1", r).record["basis"] == r["basis"] and K.linked(db, r) == []


# ---- 화면 ----
def test_screen_pick_plan_self(env, qapp):  # noqa: F811
    db, w = env["db"], env["w"]
    for i in ("s2", "s3"):
        assert w.sync([{"coll": "suppliers", "id": i, "data": {"id": i, "name": f"업체{i}"}}])["results"][0]["ok"]
        db.put("suppliers", {"id": i, "name": f"업체{i}"})
    page = U.SupAuditPage(db, w)
    page.set_mode("pick")
    c = page.check
    assert c.y() == "2027" and not c.isHidden() and page.table.isHidden() and "점검 대상이 없습니다" in c.empty.text()

    d = V.PickDialog(db, w, "2027")
    assert not d.save() and env["boxes"][-1] == "협력사를 고르세요"
    d.sup.setCurrentIndex(d.sup.findData("s1"))
    for k, n in zip(KEYS, (3, 0, 2, 0, 2)):
        d.pts[k].setCurrentIndex(n + 1)
    for k in ("real", "doc"):
        d.chk["site"][k].setChecked(True)
    assert "방문 권장" in d.verdict.text() and "48.3점" in d.verdict.text() and "필수 방문" in d.verdict.text()
    d.month.setCurrentIndex(5)
    d.trip.setEditText("독일")
    d.text["reason"].setPlainText("걸림 <3건>")
    assert d.save() and d.saved
    d = V.PickDialog(db, w, "2027")
    assert d.sup.findData("s1") < 0
    d.sup.setCurrentIndex(d.sup.findData("s2"))
    d.fill_blanks()
    assert d.pts["rep"].currentData() == d.ev.pts["rep"] is not None and d.pts["chg"].currentData() is None      # QIS 로 알 수 있는 것만
    d.month.setCurrentIndex(1)
    assert d.save()

    page.refresh()
    assert [c.table.item(r, 2).text() for r in range(2)] == ["방문 권장", "자체점검"] and "&lt;3건&gt;" in c.table.item(0, 4).data(V.HTML_ROLE)
    assert c.table.item(0, 6).text() == "심사 계획 없음"
    env["ans"]["confirm"] = False
    assert not c.make_plans() and db.c["saudits"] == []
    env["ans"]["confirm"] = True
    assert c.make_plans() and [a["planDate"] for a in db.c["saudits"]] == ["2027-05-31"] and "SA-27-001" in c.table.item(0, 6).text()
    assert undo.LAST[0].run()[0] and db.c["saudits"] == []

    rid = c.ids[1][0]
    d = V.SelfDialog(db, w, rid)
    assert d.months == [1, 7] and d.m == 1
    d.d["reqDate"].set_iso("2026-12-29")
    assert d.d["dueDate"].iso() == "2027-01-12"
    d.docs.add_sources([A.Source.from_bytes("자료.pdf", b"%PDF-1.4 x")])
    assert d.save()
    again = Db.from_store(Store(db_path(env["data"])), today=T)
    x = again.by_id("sapicks", rid)["selfs"][0]
    assert x["month"] == 1 and (env["data"] / "files" / x["docs"][0][:2] / f"{x['docs'][0]}.json").exists()
    d = V.SelfDialog(db, w, rid)
    d.note.setPlainText("쓰던 글")
    env["ans"]["confirm"] = False
    d.pick.setCurrentIndex(1)
    d._switch()
    assert d.m == 1 and d.note.toPlainText() == "쓰던 글"
    env["ans"]["confirm"] = True
    d.pick.setCurrentIndex(1)
    d._switch()
    assert d.m == 7 and d.docs.ids() == [] and d.value() == d._first

    d = V.CfgDialog(db, w, "2027")
    d.n["rec"].setText("50")
    assert d.save() and K.ranked(db, "2027")[0][1].key == "self"
    d = V.PickDialog(db, w, "2027", rid)
    assert d.delete() and len(db.c["sapicks"]) == 1 and undo.LAST[0].run()[0] and len(db.c["sapicks"]) == 2


def test_screen_readonly(env):  # noqa: F811
    db = env["db"]
    db.put("sapicks", pk(month=1, **SLF))
    c = V.CheckView(db)
    c.refresh()
    assert c.b_add.isHidden() and c.b_plan.isHidden() and c.table.rowCount() == 1 and c.open(None) is None
    assert V.PickDialog(db, None, "2027", "p1").b_save.isHidden() and V.SelfDialog(db, None, "p1").b_save.isHidden() and V.CfgDialog(db, None, "2027").b_save.isHidden()
