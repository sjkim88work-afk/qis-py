"""정기검사 목록 · 이력 · 등록 · 수정 · 삭제 · 차종 주기 · 부품 예외 주기 화면 시험 (offscreen) — 칸 조작 → 저장(Writer) → 파일 · 메모리.

목록 (묶음 · 윗줄 · 거르기 · 검색 · 대시보드 거르기 · 보기 전용) · 등록 (확인 → 저장, 주기 없는 부품은 12개월 예외, 새 검사자는 담당자에,
설정의 다른 값은 그대로) · 불합격 → 불량 등록 (검사 기록에 연결) · 재검사 합격 → NCR 유효성 검증 · 수정 (첨부 id 그대로) · 삭제 (첨부 파일 ·
불량은 남음) · 차종 주기 · 부품 예외 주기 · 저장이 거부될 때. 같은 결과인지는 tests/test_insp_golden.py 가 v6.1 과 비교한다.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.domain import insp as IN
from qis.paths import db_path
from qis.ui.pages import defect_form as UD
from qis.ui.pages import insp as UP
from qis.ui.pages import issue_form as UI
from qis.write import Writer
from test_write_golden import base_db

GOLD = json.loads((Path(__file__).parent / "golden" / "insp_v61.json").read_text(encoding="utf-8"))
TODAY = GOLD["today"]
RECS = next(s for s in GOLD["sets"] if s["name"] == "검사")["records"]


@pytest.fixture
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in RECS])
    assert all(x.get("ok") for x in r["results"])
    w0.close()
    for fid, rec in GOLD["files"].items():           # 첨부 저장소 (v6 와 같은 자리) — 이름만 읽음
        p = data / "files" / fid[:2] / f"{fid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    db.data_dir = data
    boxes, asked = [], []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())     # 창을 띄우지 않음 (시험에서 직접 누름)
    answers = {"confirm": True}
    monkeypatch.setitem(UI.UI_ASK, "confirm", lambda title, body: asked.append((title, body)) or answers["confirm"])
    yield {"data": data, "db": db, "writer": w, "boxes": boxes, "asked": asked, "answers": answers}
    w.close()
    store.close()


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid)).fetchone()
    c.close()
    return json.loads(r[0]) if r else None


def _parts(page):
    return [p for p in page.parts if p is not None]


def _grps(page):
    return [page.table.item(i, 0).text() for i, p in enumerate(page.parts) if p is None]


def _form(monkeypatch, fill):
    """등록 · 수정 창을 띄우는 대신 fill(창) 을 부르고 저장."""
    def run(self):
        fill(self)
        self.save()
        return self.result()
    monkeypatch.setattr(UP.InspFormDialog, "exec", run)


def test_list_groups_kpis_filters(env):
    db, w = env["db"], env["writer"]
    page = UP.InspPage(db, w)
    G = IN.groups(db, IN.IpFilter())
    assert _grps(page) == [m for m, _ in G] and _parts(page) == [r["p"]["partNo"] for _, rs in G for r in rs]
    assert [k.l.text() for k in page.kpis] == [k["l"] for k in IN.kpis(db)]
    assert page.b_new.isVisibleTo(page) and page.b_cycles.isVisibleTo(page)
    page.kpi_go(2)                  # 지연
    assert page.f.status == "late" and page.status.currentData() == "late"
    assert _parts(page) == [r["p"]["partNo"] for _, rs in IN.groups(db, IN.IpFilter(status="late")) for r in rs] and _parts(page)
    page.model.setCurrentIndex(page.model.findData("A1"))
    assert page.f.model == "A1" and _parts(page) == [r["p"]["partNo"] for _, rs in IN.groups(db, IN.IpFilter("late", "", "A1")) for r in rs]
    page.status.setCurrentIndex(0)
    page.q.setText("한글 차종")
    page._deb.timeout.emit()
    assert page.f.q == "한글 차종" and _parts(page) == [] and page.empty.isVisibleTo(page) and page.empty.text() == "조건에 맞는 부품이 없습니다."
    page.apply_filter({"ipf": "due"})         # 대시보드 윗줄 — 차종 · 검색은 풂
    assert page.f == IN.IpFilter(status="due") and page.q.text() == "" and page.model.currentData() == ""
    late_rows = [i for i, p in enumerate(page.parts) if p and IN.row(db, next(r for _, rs in IN.groups(db, page.f) for r in rs
                                                                               if r["p"]["partNo"] == p))["late"]]
    assert late_rows and page.table.item(late_rows[0], 0).background().color() == UP.LATE_BG
    ro = UP.InspPage(db, None, "읽기 전용")
    assert not ro.b_new.isVisibleTo(ro) and not ro.new_insp() and not ro.part_cycle("QP-1") and not ro.model_cycles()


def test_empty_list_text(env):
    db = env["db"]
    st = dict(db.settings, inspCycles={})
    db.put("doc", st, "settings")
    for p in list(db.c["parts"]):
        db.put("parts", {**p, "inspCycle": ""})
    page = UP.InspPage(db, env["writer"])
    assert page.parts == [] and page.empty.text().startswith("정기검사 대상이 없습니다.")


def test_new_pass_sets_cycle_and_owner(env, monkeypatch):
    """주기 없는 부품을 검사하면 그 부품만 12개월 예외 주기, 새 검사자는 담당자에 — 설정의 다른 값은 그대로."""
    db, w, data = env["db"], env["writer"], env["data"]
    page = UP.InspPage(db, w)
    before = _rec(data, "doc", "settings")
    seen = {}

    def fill(dlg):
        seen["info0"] = dlg.info.text()
        dlg.w["partNo"].setText("QP-90")
        dlg.part_fill()
        seen["info"] = dlg.info.text()
        dlg.w["inspector"].setEditText("새 검사자")
        dlg.w["note"].setPlainText("  외경 정상  ")
    _form(monkeypatch, fill)
    assert page.new_insp()
    assert seen["info0"] == "품번을 고르세요" and seen["info"].endswith("주기 미정 (저장하면 이 부품만 12개월 예외 주기로 정함)")
    r = next(x for x in db.c["inspections"] if x.get("partNo") == "QP-90")
    f = _rec(data, "inspections", r["id"])
    assert f["result"] == "합격" and f["date"] == TODAY and f["inspector"] == "새 검사자" and f["note"] == "외경 정상"
    assert f["items"] == {k: {"s": "합격", "certDocs": []} for k in ("look", "mat", "hm")} and f["reportDocs"] == []
    assert _rec(data, "parts", "p90")["inspCycle"] == 12
    st = _rec(data, "doc", "settings")
    assert st["owners"] == before["owners"] + ["새 검사자"]
    assert all(st[k] == v for k, v in before.items() if k != "owners")      # 있던 값은 그대로 (빠진 기본값은 v6 처럼 채워 저장)
    assert page.status_msg.text() == "QP-90 <주기 없음> 정기검사 합격 — 다음 예정일 2027-12-15"
    assert "QP-90" in page.parts


def test_new_checks(env, monkeypatch):
    db, w = env["db"], env["writer"]
    n0 = len(db.c["inspections"])
    for pn, date, msg in (("", TODAY, IN.PICK_PART), ("NOPE", TODAY, IN.PICK_PART), ("QP-1", "", "검사일을 입력하세요")):
        def fill(dlg, pn=pn, date=date):
            dlg.w["partNo"].setText(pn)
            dlg.w["date"].set_iso(date)
        _form(monkeypatch, fill)
        assert not UP.edit_insp(None, db, w)
        assert env["boxes"][-1][:2] == ("warning", "저장 전 확인") and env["boxes"][-1][2] == msg
    dlg = UP.InspFormDialog(db, w, None, {"partNo": "QP-1"})
    assert dlg.w["date"].maximumDate().toString("yyyy-MM-dd") == TODAY          # 오늘 이후는 고를 수 없음
    assert len(db.c["inspections"]) == n0


def test_fail_asks_then_defect_linked(env, monkeypatch):
    """불합격 저장 → '불량으로 등록할까요?' → 예 → 불량 등록 창 (정기검사 내용) → 저장하면 검사 기록에 불량 연결."""
    db, w, data = env["db"], env["writer"], env["data"]

    def fill(dlg):
        dlg.w["it_hm"].setCurrentIndex(dlg.w["it_hm"].findData("불합격"))
        dlg.w["note"].setPlainText("Pb 검출")
    _form(monkeypatch, fill)
    seen, notes = [], []

    def dfill(self):
        seen.append((self.insp_id, self.form.values["source"], self.form.values["partNo"], self.form.values["desc"]))
        self._set("type", "누락/결품")
        self._set("qty", "1")
        self.save()
        return self.result()
    monkeypatch.setattr(UD.DefectForm, "exec", dfill)
    assert UP.edit_insp(None, db, w, None, {"partNo": "QP-2"}, notify=notes.append)
    title, body = env["asked"][-1]
    assert title == "불량 등록" and body == "불합격 내용을 불량으로 등록할까요?\nQP-2 부품2\n중금속 성적서 불합격 — Pb 검출"
    r = max((x for x in db.c["inspections"] if x.get("partNo") == "QP-2"), key=lambda x: x.get("createdAt") or "")
    assert seen == [(r["id"], "정기검사", "QP-2", "정기검사 불합격 — 중금속 성적서 불합격 — Pb 검출")]
    f = _rec(data, "inspections", r["id"])
    assert f["result"] == "불합격" and f["defectId"]
    d = _rec(data, "defects", f["defectId"])
    assert d["partNo"] == "QP-2" and d["source"] == "정기검사" and d["resp"] == "협력사" and d["sev"]["impact"] == 4
    assert notes[0] == "QP-2 부품2 정기검사 불합격 — 재검사가 필요합니다" and notes[-1].split(" · ")[1] == "정기검사 기록에 연결"


def test_fail_no_defect_when_declined(env, monkeypatch):
    db, w = env["db"], env["writer"]
    env["answers"]["confirm"] = False
    _form(monkeypatch, lambda dlg: dlg.w["it_look"].setCurrentIndex(1))
    opened = []
    monkeypatch.setattr(UD.DefectForm, "exec", lambda self: opened.append(1) or 0)
    assert UP.edit_insp(None, db, w, None, {"partNo": "QP-2"})
    assert env["asked"][-1][0] == "불량 등록" and not opened


def test_retest_pass_offers_ncr_verify(env, monkeypatch):
    """불합격 (열린 NCR) 뒤 재검사 합격 → NCR 유효성 검증 화면으로 갈지 물음 → 예 → NCR 창 (검증)."""
    db, w = env["db"], env["writer"]
    _form(monkeypatch, lambda dlg: None)
    from qis.ui.pages import ncr_form as UNF
    seen = []
    monkeypatch.setattr(UNF.NcrDialog, "exec", lambda self: seen.append((self.nid, self.f.mode)) or 0)
    assert UP.edit_insp(None, db, w, None, {"partNo": "QP-92"})
    assert env["asked"][-1][0] == "재검사 합격 — NCR-X1 유효성 검증을 입력하세요" and seen == [("nx1", "verify")]
    env["asked"].clear()
    assert UP.edit_insp(None, db, w, None, {"partNo": "QP-93"})     # 닫힌 NCR — 묻지 않음
    assert env["asked"] == []


def test_history_edit_keeps_files_and_delete(env, monkeypatch):
    """이력: 첨부 이름 (항목별 · 기타) · 불량 연결 · 수정 (첨부 id 그대로) · 삭제 (첨부 파일 · 불량은 남음)."""
    db, w, data = env["db"], env["writer"], env["data"]
    page = UP.InspPage(db, w)
    h = page.history("QP-91")
    assert h.windowTitle() == "QP-91 공용 부품 — 정기검사 이력" and h.table.rowCount() == 1
    files = h.table.item(0, 4).data(UP.HTML_ROLE)
    assert "중금속 성적서" in files and "HWP 중금속.hwp" in files and "기타" in files and "DOC &lt;b&gt;보고서&lt;/b&gt;.docx" in files
    assert h.table.cellWidget(0, 5) is not None                       # 불합격 · 불량 없음 → 불량 등록
    h2 = UP.HistoryDialog(db, w, "QP-92")
    assert "2026-10-11" in h2.table.cellWidget(0, 5).findChildren(UP.QPushButton)[0].text()     # 연결된 불량
    x3 = _rec(data, "inspections", "x3")
    env["answers"]["confirm"] = False
    _form(monkeypatch, lambda dlg: dlg.w["note"].setPlainText("고침"))
    assert h.edit("x3") and h.changed
    f = _rec(data, "inspections", "x3")
    assert f["note"] == "고침" and f["reportDocs"] == x3["reportDocs"] == ["fA6", "fA9"]
    assert f["items"]["hm"]["certDocs"] == ["fA3", "zz-없음"] and f["createdAt"] == x3["createdAt"]
    env["answers"]["confirm"] = True
    env["asked"].clear()
    assert h2.delete("x2")
    t, body = env["asked"][-1]
    assert t == "검사 기록을 삭제할까요?" and "첨부 1개 — 파일은 지우지 않고 남겨 둡니다" in body and "NCR NCR-X1" in body
    assert _rec(data, "inspections", "x2") is None and _rec(data, "defects", "dx1") and (data / "files" / "fA" / "fA1.json").exists()
    assert db.by_id("inspections", "x2") is None
    env["answers"]["confirm"] = False
    assert not h2.delete("x1") and _rec(data, "inspections", "x1")
    ro = UP.HistoryDialog(db, None, "QP-92", readonly_reason="보기")
    assert ro.table.cellWidget(0, 6) is None and not ro.b_add.isVisibleTo(ro) and not ro.delete("x1")


def test_model_cycles_save(env):
    db, w, data = env["db"], env["writer"], env["data"]
    before = _rec(data, "doc", "settings")
    page = UP.InspPage(db, w)
    dlg = UP.ModelCyclesDialog(db, w, notify=page.note)
    assert list(dlg.inputs) == [r["model"] for r in IN.model_cycles(db)] and dlg.inputs["A1"].text() == "6"
    dlg.inputs["A1"].setText("3")
    dlg.inputs["X9"].setText("")
    assert dlg.inputs["B2"].validator() is not None
    assert dlg.save()
    st = _rec(data, "doc", "settings")
    assert st["inspCycles"]["A1"] == 3 and "X9" not in st["inspCycles"] and st["owners"] == before["owners"]
    assert all(st[k] == v for k, v in before.items() if k != "inspCycles")
    assert page.status_msg.text().startswith("차종 ")


def test_part_cycle_save_and_checks(env):
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UP.PartCycleDialog(db, w, "QP-92")
    assert dlg.pn.text() == "QP-92" and dlg.cyc.text() == "2"
    dlg.pn.setText("NOPE")
    assert not dlg.save() and env["boxes"][-1][2] == IN.PICK_PART
    dlg.pn.setText(" QP-1 ")
    dlg.cyc.setText("4")
    assert dlg.save() and _rec(data, "parts", "p1")["inspCycle"] == 4
    dlg = UP.PartCycleDialog(db, w, "QP-1")
    dlg.cyc.setText("")
    assert dlg.save() and _rec(data, "parts", "p1")["inspCycle"] == ""


class _Refuse:
    """한 묶음의 기록만 거부하는 Writer (나머지는 실제로 저장)."""

    def __init__(self, w, coll):
        self.w, self.coll = w, coll

    def sync(self, changes):
        keep = [c for c in changes if c["coll"] != self.coll]
        res = iter(self.w.sync(keep)["results"]) if keep else iter(())
        return {"results": [{"ok": False, "message": "규칙에 맞지 않습니다"} if c["coll"] == self.coll else next(res) for c in changes]}


def test_refused_save_retries_same_id(env):
    """검사 기록이 거부되면 '저장하지 못함' — 다시 저장하면 같은 id 로 (두 건이 생기지 않음)."""
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UP.InspFormDialog(db, _Refuse(w, "inspections"), None, {"partNo": "QP-1"})
    assert not dlg.save() and env["boxes"][-1][0] == "critical" and dlg.saved is None
    rid = dlg._new_id
    dlg.writer = w
    assert dlg.save() and dlg.saved.record["id"] == rid and _rec(data, "inspections", rid)
    assert sum(1 for x in db.c["inspections"] if x.get("partNo") == "QP-1" and x.get("date") == TODAY) == 1


def test_defect_link_refused_reports_failure(env):
    """불량은 저장돼도 검사 기록 연결이 거부되면 '저장하지 못함' — 다시 저장하면 같은 불량에 연결만."""
    db, w, data = env["db"], env["writer"], env["data"]
    f = UD.DefectForm(db, _Refuse(w, "inspections"), None, preset=IN.defect_preset(db, "x3"), insp_id="x3")
    f._set("type", "누락/결품")
    f._set("qty", "1")
    assert not f.save() and f.saved_id is None and env["boxes"][-1][0] == "critical"
    did = f._new_id
    f.writer = w
    assert f.save() and f.saved_id == did and _rec(data, "inspections", "x3")["defectId"] == did


def test_main_window_menu_opens_page(env):
    from qis.ui.main_window import MainWindow
    store = Store(db_path(env["data"]))
    mw = MainWindow(store, env["writer"], data_dir=env["data"])
    mw.go("insp", {"ipf": "late"})
    page = mw.stack.currentWidget()
    assert isinstance(page, UP.InspPage) and page.f.status == "late"
    mw.close()
    store.close()
