"""메뉴 사이의 데이터 연결 (v6.1 에는 없음): 품번 변경 · 지운 불량의 정기검사 · 협력사 이력 카드 · 전체 이력 · 등록된 불량 연결 · 보고서."""
from __future__ import annotations

import json
import sqlite3

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.domain import dash_report as DR
from qis.domain import defect_form as F
from qis.domain import insp as IN
from qis.domain import link_def as LD
from qis.domain import logs as LG
from qis.domain import master as M
from qis.domain import prog as PG
from qis.domain import progress as P
from qis.domain import sup as SU
from qis.paths import db_path
from qis.ui import undo as U
from qis.ui.pages import insp as UN
from qis.ui.pages import issue_form as IF
from qis.ui.pages import link_def as UL
from qis.ui.pages import master as UM
from qis.ui.pages import qrqc_form as UQ
from qis.ui.pages import sup as US
from qis.write.writer import Writer

from test_write_golden import base_db

TODAY = "2026-12-30"


def _r(coll, **d):
    return {"coll": coll, "id": d["id"], "rev": 1, "seq": 1, "data": d}


def base() -> list[dict]:
    log = {"date": "2026-12-10", "time": "", "band": "", "party": "", "method": "", "result": "", "photos": [], "by": "", "at": ""}
    return [
        _r("suppliers", id="s1", name="가나", code="K1"),
        _r("parts", id="p1", partNo="A-1", name="축", model="M1", supplierId="s1", inspCycle=12, price="", safety="해당없음"),
        _r("parts", id="p2", partNo="B-1", name="링", model="M1", supplierId="s1", inspCycle="", price="", safety="해당없음"),
        _r("defects", id="d1", date="2026-12-10", partNo="A-1", partName="축", supplierId="s1", type="치수", qty=5, resp="협력사", source="정기검사",
           ncrId="n1", qrqcId="q1", issueId=""),
        _r("defects", id="d2", date="2026-12-12", partNo="A-1", partName="축", supplierId="s1", type="외관", qty=2, resp="미정", source="공정"),
        _r("defects", id="d3", date="2026-12-13", partNo="B-1", fgNo="A-1", partName="링", supplierId="s1", type="외관", qty=1, resp="미정", source="공정"),
        _r("ncrs", id="n1", no="NCR-1", supplierId="s1", partNo="A-1", partName="축", title="t", defectIds=["d1"], issueDate="2026-12-11",
           reqType="8D 보고서"),
        _r("inspections", id="x1", partNo="A-1", date="2026-12-10", result="불합격", items={"look": {"s": "불합격"}}, defectId="d1", inspector="홍"),
        _r("issues", id="i1", no="ISS-1", title="이슈제목", at="2026-12-28 09:00", partNo="A-1", defectIds=[], caseIds=[], urg="보통",
           logs=[{**log, "id": "l1", "kind": "발견", "text": "이슈글"}]),
        _r("qrqcs", id="q1", no="QRQC-1", date="2026-12-27", partNo="A-1", part="축", line="L1", issue="문제글", defectIds=["d1"], issueId="i1", crit={},
           logs=[{**log, "id": "l2", "kind": "등록", "text": "신속글"}]),
        _r("saudits", id="a1", no="SA-1", supplierId="s1", supplierName="가나", kind="정기 심사", scope="공정", planDate="2026-12-26",
           doneDate="2026-12-26", result="적합", partNo="A-1", reportDocs=["f"], findings=[{"id": "f1", "seq": 1, "text": "지적글", "reqDate": "2026-12-27",
                                                                                         "dueDate": "2026-12-28"}]),
        _r("receipts", id="r1", supplierId="s1", partNo="A-1", month="2026-12", date="2026-12-05", qty=1000),
        {"coll": "doc", "id": "bom", "rev": 1, "seq": 1, "data": {"updatedAt": "", "fg": {"A-1": {"name": "축"}}, "rows": [
            {"fgNo": "A-1", "partNo": "B-1", "parentNo": "A-1", "qty": 1, "level": 1, "seq": 1}]}},
    ]


@pytest.fixture
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in base()])
    assert all(x.get("ok") for x in r["results"]), r["results"]
    w0.close()
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    w = Writer(data, today=TODAY, backup=False)
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    monkeypatch.setitem(IF.UI_ASK, "confirm", lambda t, b: True)
    U.LAST.clear()
    yield {"data": data, "db": db, "writer": w, "boxes": boxes}
    U.LAST.clear()
    w.close()
    store.close()


def live(data) -> dict:
    c = sqlite3.connect(str(data / "qis.db"))
    rows = c.execute("SELECT coll, id, data FROM records WHERE deleted=0").fetchall()
    c.close()
    return {(k, i): json.loads(x) for k, i, x in rows}


# ---- 1. 품번 변경 ----
def _rename(env, monkeypatch, how, new="A-1B"):
    asked = []
    monkeypatch.setitem(IF.UI_ASK, "move", lambda t, b: asked.append(b) or how)
    d = UM.PartDialog(env["db"], env["writer"], "p1")
    d.ed["partNo"].setText(new)
    return d.save(), asked


def test_rename_part_moves_records_and_undo(env, monkeypatch):
    before = live(env["data"])
    ok, asked = _rename(env, monkeypatch, "all")
    assert ok and not env["boxes"]
    for t in ("불량 3건", "NCR 1건", "입고 내역 1건", "이슈 1건", "신속대응 1건", "정기검사 1건", "협력사 심사 1건", "BOM"):
        assert t in asked[0]
    x = live(env["data"])
    for k in (("defects", "d1"), ("ncrs", "n1"), ("inspections", "x1"), ("issues", "i1"), ("qrqcs", "q1"), ("saudits", "a1"), ("receipts", "r1"), ("parts", "p1")):
        assert x[k]["partNo"] == "A-1B", k
    assert x["defects", "d3"]["partNo"] == "B-1" and x["defects", "d3"]["fgNo"] == "A-1B"
    assert list(x["doc", "bom"]["fg"]) == ["A-1B"] and x["doc", "bom"]["rows"][0]["parentNo"] == "A-1B"
    db = env["db"]
    assert P.insp_state(db, db.by_id("parts", "p1")) == "ng" and len(P.insp_of(db, "A-1B")) == 1
    assert U.LAST[0].run() == (True, "")
    after = live(env["data"])
    assert {k: v.get("partNo") for k, v in after.items()} == {k: v.get("partNo") for k, v in before.items()}
    assert after["doc", "bom"]["rows"] == before["doc", "bom"]["rows"]


def test_rename_part_only_or_cancel(env, monkeypatch):
    before = live(env["data"])
    ok, _ = _rename(env, monkeypatch, "")
    assert not ok and live(env["data"]) == before
    ok, _ = _rename(env, monkeypatch, "one")
    x = live(env["data"])
    assert ok and x["parts", "p1"]["partNo"] == "A-1B" and x["defects", "d1"]["partNo"] == "A-1" and list(x["doc", "bom"]["fg"]) == ["A-1"]


def test_rename_does_not_ask_without_records_and_refuses_duplicate(env, monkeypatch):
    ok, asked = _rename(env, monkeypatch, "all", new="B-1")
    assert not ok and not asked and "같은 품번" in env["boxes"][0][2]
    db = env["db"]
    db.put("parts", {"id": "p9", "partNo": "Z", "name": "z"})
    f = M.open_part(db, "p9")
    f.vals["partNo"] = "Z2"
    assert M.renamed(db, f) == ("Z", "Z2") and M.part_refs(db, "Z", "Z2") == {}


def test_rename_leaves_bom_that_already_has_new_number(env):
    env["db"].bom["rows"].append({"fgNo": "A-1B", "partNo": "C", "parentNo": "A-1B", "qty": 1, "level": 1, "seq": 2})
    assert "doc" not in M.part_refs(env["db"], "A-1", "A-1B")
    assert "doc" in M.part_refs(env["db"], "A-1", "A1")          # 하이픈만 다름 — 같은 품번으로 보므로 바꿈


# ---- 2. 불량을 지운 정기검사 ----
def test_insp_can_register_again_after_defect_deleted(env):
    db = env["db"]
    assert IN.defect_preset(db, "x1") is None
    for c, i, d in F.delete_changes(db, "d1"):
        db.put(c, d, i)
    assert IN.history(db, "A-1")["rows"][0]["to_defect"]
    assert IN.defect_preset(db, "x1")["partNo"] == "A-1"


# ---- 3. 협력사 이력 카드 ----
def test_supplier_card_shows_audits_and_inspections(env):
    d = US.DetailDialog(env["db"], "s1", "2026-01-01", TODAY, writer=env["writer"])
    assert [b.text() for b in d.tab_btns] == ["불량 3", "NCR 1", "협력사 심사 1", "정기검사 1"]
    a, x = d.more["audits"][0], d.more["insps"][0]
    assert a["cells"] == ["SA-1", "2026-12-26", "정기 심사 · 공정", "적합", "1건 · 미종결 1건"] and a["st"] == "회신 지연 2일"
    assert x["cells"][:3] == ["2026-12-10", "A-1 축", "홍"] and "축" in x["cells"][4]
    d.show_tab(3)
    assert d.views.currentWidget() is d.insps and "불합격 1건" in d.sec.text()
    assert d.open_audit("a1") is not None and d.open_insp("A-1") is not None
    assert SU.detail_more(env["db"], "없음")["audits"] == []


# ---- 4. 전체 이력 ----
def test_history_shows_qrqc_and_inspection(env):
    db = env["db"]
    for sel in (("ncr", "n1"), ("defect", "d1")):
        c = PG.prog_closed(db, sel)
        h = PG.hist(db, c, PG.ProgFilter())
        ev = {e["kind"]: e for e in h.events}
        assert ev["신속대응"]["open"] == ("qqOpen", "q1") and "신속글" in ev["신속대응"]["text"]
        assert ev["정기검사"]["open"] == ("inspHistory", "A-1")
        assert "신속대응" in h.kinds and "정기검사" in h.kinds
        assert ("신속대응", False, "QRQC-1") in h.flow and ("정기검사", False, "재검사 필요") in h.flow
        rows = LG.tl_readonly(db, sel[0], c["obj"])
        assert any(r["src"] == "신속대응 QRQC-1" for r in rows) and any(r["src"] == "정기검사" for r in rows)
    h = PG.hist(db, PG.prog_closed(db, ("defect", "d2")), PG.ProgFilter())
    assert not {"신속대응", "정기검사"} & {e["kind"] for e in h.events}


# ---- 5. 등록된 불량 연결 ----
def _dlg(env, kind, rid):
    return UL.LinkDefectDialog(env["db"], env["writer"], kind, rid)


def test_link_to_issue_unlink_and_undo(env):
    d = _dlg(env, "issue", "i1")
    assert [x["id"] for x in d.rows][:3] == ["d2", "d1", "d3"] and not d.b_save.isEnabled()      # 같은 품번 먼저
    d.table.item(0, 0).setCheckState(Qt.Checked)
    d._clicked(2, 1)
    assert d.ids == ["d2", "d3"] and d.b_save.isEnabled() and d.save()
    x = live(env["data"])
    assert x["issues", "i1"]["defectIds"] == ["d2", "d3"] and x["defects", "d2"]["issueId"] == "i1"
    assert sum("불량 연결 —" in g["text"] for g in x["issues", "i1"]["logs"]) == 2
    d = _dlg(env, "issue", "i1")
    assert [r["on"] for r in d.rows][:3] == [True, True, False]
    d.set_on("d3", False)
    assert d.save()
    x = live(env["data"])
    assert x["issues", "i1"]["defectIds"] == ["d2"] and "issueId" not in x["defects", "d3"]
    assert U.LAST[0].run() == (True, "")
    assert live(env["data"])["issues", "i1"]["defectIds"] == ["d2", "d3"]


def test_link_to_qrqc_also_links_its_issue(env):
    d = _dlg(env, "qrqc", "q1")
    assert d.ids == ["d1"]
    d.set_on("d2", True)
    assert d.save()
    x = live(env["data"])
    assert x["qrqcs", "q1"]["defectIds"] == ["d1", "d2"] and x["defects", "d2"]["qrqcId"] == "q1"
    assert x["defects", "d2"]["issueId"] == "i1" and x["issues", "i1"]["defectIds"] == ["d2"]
    b = LD.set_links(env["db"], "qrqc", "q1", ["d1"])             # 신속대응에서만 뺌 — 이슈 연결은 그대로
    got = {(c, i): v for c, i, v in b.changes}
    assert "qrqcId" not in got["defects", "d2"] and got["defects", "d2"]["issueId"] == "i1" and ("issues", "i1") not in got


def test_link_to_inspection_one_same_part(env):
    db = env["db"]
    d = _dlg(env, "insp", "x1")
    assert {r["id"] for r in d.rows} == {"d1", "d2"} and d.one
    d.set_on("d2", True)
    assert d.ids == ["d2"] and d.save()
    assert live(env["data"])["inspections", "x1"]["defectId"] == "d2"
    assert LD.set_links(db, "insp", "x1", ["d1", "d2"]).error
    assert not LD.set_links(db, "insp", "x1", ["d2"]).changes


def test_link_hides_defects_of_other_records(env):
    db = env["db"]
    db.put("qrqcs", {"id": "q2", "no": "QRQC-2", "date": "2026-12-28", "partNo": "A-1", "defectIds": [], "crit": {}, "logs": []})
    assert {r["id"] for r in LD.choices(db, "qrqc", "q2")["rows"]} >= {"d2", "d3"} and "d1" not in {r["id"] for r in LD.choices(db, "qrqc", "q2")["rows"]}
    assert LD.set_links(db, "qrqc", "q2", ["d1"]).error
    db.put("qrqcs", None, "q1")                                   # 지운 신속대응의 번호가 불량에 남아 있어도 고를 수 있음
    assert "d1" in {r["id"] for r in LD.choices(db, "qrqc", "q2")["rows"]}
    assert [r["id"] for r in LD.choices(db, "qrqc", "q2", "링 외관")["rows"]] == ["d3"]


def test_link_buttons_in_windows(env):
    db, w = env["db"], env["writer"]
    i = IF.IssueDialog(db, w, "i1")
    q = UQ.QrqcDialog(db, w, "q1")
    h = UN.HistoryDialog(db, w, "A-1")
    assert not i.b_link.isHidden() and not q.b_link.isHidden() and h.table.cellWidget(0, 5) is not None
    for f in (i.link_defects, q.link_defects, lambda: h.link_defect("x1")):
        assert f() is False                                        # 고치지 않고 닫음
    assert IF.IssueDialog(db, None, "i1").b_link.isHidden() and UQ.QrqcDialog(db, None, "q1").b_link.isHidden()


# ---- 6. 보고서 ----
def test_reports_have_issue_qrqc_audit(env):
    db = env["db"]
    for html in (DR.week_report(db)["html"], DR.month_report(db, "2026-12")["html"]):
        for t in ("7. 이슈 · 신속대응", "8. 협력사 심사", "ISS-1", "QRQC-1", "SA-1", "심사 실시", "개선 요청", "지적글",
                  "이슈 1건 (분류 대기 0건) · 신속대응 1건", "종결 안 된 지적 1건 (회신 지연 1건)"):
            assert t in html, t
    old = DR.month_report(db, "2026-10")["html"]
    assert "ISS-1" not in old and "이 기간의 협력사 심사 변동 없음" in old


def test_report_text_is_escaped(env):
    env["db"].by_id("issues", "i1")["title"] = "<b>x</b>"
    assert "<b>x</b>" not in DR.week_report(env["db"])["html"]
