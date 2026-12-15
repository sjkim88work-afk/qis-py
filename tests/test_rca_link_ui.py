"""RCA 건 창의 연결 불량 · NCR, 귀책 판정, 이력 탭 (6단계-가2b) — 실제 qis.db 파일로.
창이 qis/domain/rca_link.py 의 값을 그대로 그리는지, 단추를 누르면 규칙을 따로 돌린 결과와 같게 저장되는지.
"""
from __future__ import annotations

import copy
import sqlite3

import pytest
from PySide6.QtWidgets import QLabel, QPushButton
from test_dash_ui import boxes  # noqa: F401  (시험 준비를 같이 씀)
from test_rca_case_ui import _all, _count_sync, _rec, _settle, _strip
from test_rca_link_golden import RECS, TODAY
from test_write_golden import base_db

from qis.db import Store
from qis.domain import Db
from qis.domain import rca_link as L
from qis.paths import db_path
from qis.ui.pages import issue_form as IF
from qis.ui.pages import ncr_form as NF
from qis.ui.pages import rca_case as UC
from qis.write import Writer


def _load(tmp_path, name="기본"):
    data = tmp_path / "data"
    base_db(data)
    c = sqlite3.connect(str(data / "qis.db"))
    for t in ("records", "record_versions", "defects", "ncrs", "ncr_defects", "parts", "receipts", "suppliers", "files"):
        c.execute(f"DELETE FROM {t}")
    c.commit()
    c.close()
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in RECS[name]])
    assert all(x.get("ok") for x in r["results"])
    w0.close()
    return data


@pytest.fixture
def env(tmp_path, boxes, request):  # noqa: F811
    data = _load(tmp_path, getattr(request, "param", "기본"))
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY, lock=True)
    asks = []
    IF.UI_ASK.clear()
    IF.UI_ASK["confirm"] = lambda t, b: asks.append((t, b)) or (asks_ans.pop(0) if asks_ans else True)
    asks_ans: list[bool] = []
    issued = []
    yield {"data": data, "db": db, "writer": w, "boxes": boxes, "store": store, "asks": asks, "ans": asks_ans, "issued": issued}
    IF.UI_ASK.clear()
    w.close()
    store.close()


@pytest.fixture
def issue(monkeypatch, env):
    """불량에서 NCR 발행 창 — 띄우지 않고 부른 인자만 남김."""
    monkeypatch.setattr(NF, "issue_from_defect", lambda parent, db, w, did, extra=None, **k: env["issued"].append((did, list(extra or []))) or None)
    return env["issued"]


def _twin(env):
    return Db.from_store(Store(db_path(env["data"])), today=TODAY, lock=True)


def _same(env, d):
    """창이 저장한 기록 = 규칙을 따로 돌린 결과 (시각 빼고)."""
    assert d.changes
    for coll, rid, rec in d.changes:
        got = _rec(env["data"], coll, rid)
        assert got is not None and _strip(got) == _strip(rec), (coll, rid)
        assert _strip(env["db"].by_id(coll, rid)) == _strip(rec), (coll, rid)


def _combo(cb):
    return [[cb.itemData(i), cb.itemText(i)] for i in range(cb.count())]


def _btn(box, text):
    return next(b for b in box.findChildren(QPushButton) if b.text() == text)


def test_draws_link_and_verdict(env):
    """연결 상자 · 판정 상자를 규칙의 값 그대로 (NCR · 고를 수 있는 NCR · 'NCR 발행' · 불량 줄 · 더 연결할 불량, 판정 줄 · 단추)."""
    db = env["db"]
    for c in db.c["cases"][:25]:
        dlg = UC.CaseDialog(db, env["writer"], c["id"])
        o, v = L.link_box(db, c), L.verdict_box(db, c)
        if o.get("ncr"):
            assert o["ncr"]["no"] in dlg.l_ncr.text() and dlg.l_ncr_sel is None and dlg.l_issue is None
            assert not dlg.b_unlink_ncr.isHidden()
        else:
            assert dlg.l_ncr is None
            assert (_combo(dlg.l_ncr_sel)[1:] if dlg.l_ncr_sel else []) == o["candN"]
            assert (dlg.l_issue is not None) == o["issue"]
        if o["defs"]:
            t = dlg.l_defs
            assert t.rowCount() == len(o["defs"])
            for i, x in enumerate(o["defs"]):
                assert [t.item(i, j).text() for j in (0, 1, 2, 3, 6)] == [x["cells"][j] for j in (0, 1, 2, 3, 6)]
                assert x["cells"][4] in t.cellWidget(i, 4).text()
        else:
            assert dlg.l_defs is None
        assert (_combo(dlg.l_def_sel) if dlg.l_def_sel else None) == o["candD"]
        assert dlg.v_checks == {}                                    # 판정 상자는 원인분석 탭
        dlg.go_tab("cause")
        if v is None:
            assert dlg.v_box is None
        else:
            assert [(k, cb.isChecked()) for k, cb in dlg.v_checks.items()] == [(r["id"], r["on"]) for r in v["rows"]]
            assert all(b.isEnabled() != v["noCause"] for k, b in dlg.v_btns.items() if k != "원인 불명")
            assert dlg.v_head.isChecked() == v["open"] and dlg.v_head.text().endswith(v["summary"])
            assert dlg.v_inner.isHidden() != v["open"]
        dlg.close()


def test_link_and_unlink_defect(env):
    db = env["db"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, env["writer"], c["id"])
    did = dlg.l_def_sel.itemData(1)
    dlg.l_def_sel.setCurrentIndex(1)
    exp = L.link_def(_twin(env), c["id"], did)
    _btn(dlg.body_box, "추가").click()
    _settle()
    _same(env, exp)
    assert did in _rec(env["data"], "cases", c["id"])["DefectIds"] and _rec(env["data"], "defects", did)["caseId"] == c["id"]
    assert dlg.changed and dlg.l_defs.rowCount() == len(L.link_box(db, db.by_id("cases", c["id"]))["defs"])
    n = dlg.l_defs.rowCount()
    first = db.by_id("cases", c["id"])["DefectIds"][0]
    exp = L.unlink_def(_twin(env), c["id"], first)
    _btn(dlg.l_defs.cellWidget(0, 7), "해제").click()
    _settle()
    _same(env, exp)
    assert first not in _rec(env["data"], "cases", c["id"])["DefectIds"] and dlg.l_defs.rowCount() == n - 1


def test_add_defect_placeholder_does_nothing(env):
    db = env["db"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, env["writer"], c["id"])
    calls = _count_sync(env)
    _btn(dlg.body_box, "추가").click()
    assert calls == [] and not dlg.changed
    assert not dlg.link_def("") and not dlg.link_ncr("") and calls == []


def test_link_and_unlink_ncr(env):
    db = env["db"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, env["writer"], c["id"])
    nid = dlg.l_ncr_sel.itemData(2)
    dlg.l_ncr_sel.setCurrentIndex(2)
    exp = L.link_ncr(_twin(env), c["id"], nid)
    _btn(dlg.body_box, "연결").click()
    _settle()
    _same(env, exp)
    assert _rec(env["data"], "cases", c["id"])["NcrId"] == nid and _rec(env["data"], "ncrs", nid)["caseId"] == c["id"]
    assert dlg.l_ncr is not None and dlg.l_ncr_sel is None
    exp = L.unlink_ncr(_twin(env), c["id"])
    dlg.b_unlink_ncr.click()
    _settle()
    _same(env, exp)
    assert _rec(env["data"], "cases", c["id"])["NcrId"] == "" and _rec(env["data"], "ncrs", nid)["caseId"] == ""
    assert dlg.l_ncr is None and dlg.l_ncr_sel is not None


def test_issue_ncr_opens_issue_from_first_defect(env, issue):
    db = env["db"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, env["writer"], c["id"])
    calls = _count_sync(env)
    dlg.l_issue.click()
    assert issue == [(L.issue_target(db, c["id"]).ret, [])] and calls == []
    # NCR 이 없는 연결 불량이 없으면 안내만
    c2 = next(x for x in db.c["cases"] if L.linked_defects(db, x) and all(d.get("ncrId") for d in L.linked_defects(db, x)))
    dlg2 = UC.CaseDialog(db, env["writer"], c2["id"])
    assert dlg2.issue_ncr() is None and dlg2.msg.text() == L.NO_NCR_DEF and len(issue) == 1


def test_verdict_saves_and_offers_ncr(env, issue):
    db, data = env["db"], env["data"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    ids = [k for k, cb in dlg.v_checks.items() if cb.isChecked()]
    assert ids
    twin = _twin(env)
    q = L.verdict_ask(twin, c["id"], ids, "협력사")
    exp = L.apply_verdict(twin, c["id"], ids, "협력사")
    env["ans"][:] = [True, True]                                # 판정 → 이어서 NCR 발행
    dlg.v_btns["협력사"].click()
    _settle()
    assert env["asks"][0] == (q["title"], UC._ask_body(q))
    _same(env, exp)
    assert all(_rec(data, "defects", i)["inv"]["verdict"] == "협력사" for i in ids)
    assert _rec(data, "cases", c["id"])["Log"][-1]["type"] == "귀책 판정"
    off = L.ncr_offer(db, ids, "협력사")
    assert env["asks"][1] == (off["title"], UC._ask_body(off)) and issue == [(off["first"], off["extra"])]
    assert dlg.msg.text().startswith(f"불량 {len(ids)}건 귀책 판정: 협력사")


def test_verdict_cancel_and_errors(env, issue):
    db, data = env["db"], env["data"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    calls = _count_sync(env)
    before = _all(data, "defects")
    env["ans"][:] = [False]                                     # 물음에서 취소
    assert not dlg.verdict("사내")
    assert calls == [] and _all(data, "defects") == before
    assert not dlg.verdict("공동")                              # 부담 % 없음
    assert dlg.msg.text() == L.NEED_SHARE and calls == []
    dlg.v_share.setText("abc")
    assert not dlg.verdict("공동") and dlg.msg.text() == L.NEED_SHARE
    for cb in dlg.v_checks.values():
        cb.setChecked(False)
    assert not dlg.verdict("사내") and dlg.msg.text() == L.PICK_ONE
    assert calls == [] and issue == [] and len(env["asks"]) == 1


def test_verdict_joint_share_and_decline_ncr(env, issue):
    db, data = env["db"], env["data"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    ids = [k for k, cb in dlg.v_checks.items() if cb.isChecked()][:1]
    for k, cb in dlg.v_checks.items():
        cb.setChecked(k in ids)
    dlg.v_share.setText("30")
    exp = L.apply_verdict(_twin(env), c["id"], ids, "공동", "30")
    env["ans"][:] = [True, False]                               # 판정은 하고 NCR 발행은 나중에
    dlg.v_btns["공동"].click()
    _settle()
    _same(env, exp)
    iv = _rec(data, "defects", ids[0])["inv"]
    assert iv["verdict"] == "공동" and iv["share"] == 30 and issue == [] and len(env["asks"]) == 2


def test_verdict_in_house_no_offer(env, issue):
    db = env["db"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    ids = [k for k, cb in dlg.v_checks.items() if cb.isChecked()]
    exp = L.apply_verdict(_twin(env), c["id"], ids, "사내")
    dlg.v_btns["사내"].click()
    _settle()
    _same(env, exp)
    assert len(env["asks"]) == 1 and issue == []
    assert dlg.v_box is not None and not dlg.v_head.isChecked()       # 모두 판정 → 접힘
    assert dlg.v_inner.isHidden()
    dlg.v_head.click()
    assert dlg.v_head.isChecked() and dlg.v_head.text().startswith("▾") and not dlg.v_inner.isHidden()


def test_no_cause_disables_verdict(env):
    db = env["db"]
    c = next(x for x in db.c["cases"] if (L.verdict_box(db, x) or {}).get("noCause"))
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    assert all(not dlg.v_btns[k].isEnabled() for k in ("사내", "협력사", "공동"))


def test_readonly_hides_link_and_verdict_buttons(env, issue):
    db = env["db"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, None, c["id"])
    assert dlg.l_ncr_sel is None and dlg.l_issue is None and dlg.l_def_sel is None
    assert all(_btn(dlg.l_defs.cellWidget(i, 7), "해제").isHidden() for i in range(dlg.l_defs.rowCount()))
    dlg.go_tab("cause")
    assert all(b.isHidden() for b in dlg.v_btns.values()) and all(not cb.isEnabled() for cb in dlg.v_checks.values())
    assert not dlg.verdict("사내") and not dlg.link_def(c["DefectIds"][0])
    c5 = next(x for x in db.c["cases"] if x.get("NcrId"))
    dlg5 = UC.CaseDialog(db, None, c5["id"])
    assert dlg5.b_unlink_ncr.isHidden()
    assert UC.CaseDialog(db, None, c["id"]).issue_ncr() is None and issue == []


def test_refused_save_keeps_file_and_memory(env, monkeypatch):
    db, data = env["db"], env["data"]
    c = db.c["cases"][0]
    before, mem = _all(data, "defects"), copy.deepcopy(db.c["defects"])
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    monkeypatch.setattr(env["writer"], "sync", lambda payload: {"results": [{"ok": False, "message": "다른 사람이 먼저 고쳤습니다"} for _ in payload]})
    assert not dlg.verdict("사내")
    assert env["boxes"][-1][:2] == ("warning", "저장하지 못했습니다")
    assert _all(data, "defects") == before and db.c["defects"] == mem


def test_hist_tab(env, monkeypatch):
    """이력 탭 — 규칙의 줄 그대로 (추정한 줄은 흐리게), 판정하면 줄이 늘어남. '전체 이력 보기' 는 화면이 있을 때만."""
    db = env["db"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="hist")
    rows = L.hist_rows(db, c)
    t = dlg.htable
    assert [t.item(i, 2).text() for i in range(t.rowCount())] == [x["text"] for x in rows]
    assert [t.cellWidget(i, 1).text().count(x["type"]) > 0 for i, x in enumerate(rows)] == [True] * len(rows)
    assert all((t.item(i, 0).foreground().color().name() != "#000000") == bool(x["est"]) for i, x in enumerate(rows))
    b = _btn(dlg.body_box, "전체 이력 보기")
    from qis.ui import nav
    assert b.isHidden() != nav.available()
    assert not dlg.verdict("사내") and dlg.msg.text() == L.PICK_ONE        # 이력 탭에는 고른 불량이 없음
    assert dlg.verdict("사내", [d for d in c["DefectIds"] if L._pend(db.by_id("defects", d))])
    _settle()
    assert dlg.tab == "hist" and dlg.htable.rowCount() == len(rows) + 1
    assert any(isinstance(w, QLabel) and w.text() == L.HIST_BAR for w in dlg.body_box.findChildren(QLabel))


@pytest.mark.parametrize("env", ["묶음"], indirect=True)
def test_verdict_offer_bundles_defects(env, issue):
    """같은 협력사 불량 여럿을 판정하면 'NCR 발행' 은 한 NCR 로 묶음 (첫 불량 + 나머지)."""
    db = env["db"]
    c = db.c["cases"][0]
    dlg = UC.CaseDialog(db, env["writer"], c["id"], tab="cause")
    ids = [k for k, cb in dlg.v_checks.items() if cb.isChecked()]
    off = L.ncr_offer(db, ids, "협력사")
    assert off["extra"]
    dlg.v_btns["협력사"].click()
    _settle()
    assert issue == [(off["first"], off["extra"])]
