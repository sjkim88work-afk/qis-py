"""신속대응 목록 · 등록 · 상세 창 화면 시험 (offscreen) — 칸 조작 → 저장(Writer) → 파일 · 메모리.

목록 (거르기 · 윗줄 · 회의록 복사 · 두 번 눌러 열기) · 등록 (확인 → 저장하고 상세 창) · 기본 정보 수정 (종결 기록) · 항목 (열기 · 완료 자동
채움 · 저장 · 미래 완료일 · 버릴지 물음) · 기록 · 창 저장 · 삭제 · ▲ 이전 ▼ 다음 · 불량 등록 (서로 연결 · 이슈에도 · FAR 요청 안내) · 보기 전용 ·
저장이 거부될 때. 같은 결과인지는 tests/test_qrqc_golden.py 가 v6.1 과 비교한다 — 여기서는 화면이 그 함수들을 제대로 부르는지 본다.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.domain import qrqc as Q
from qis.paths import db_path
from qis.ui.pages import defect_form as UD
from qis.ui.pages import issue_form as UI
from qis.ui.pages import qrqc_form as UQ
from qis.ui.pages import qrqcs as UP
from qis.write import Writer
from test_write_golden import base_db

GOLD = json.loads((Path(__file__).parent / "golden" / "qrqc_v61.json").read_text(encoding="utf-8"))
TODAY = GOLD["today"]


@pytest.fixture
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    w0 = Writer(data, rules_mode="off", today=TODAY, backup=False)
    r = w0.sync([{"coll": x["coll"], "id": x["id"], "data": x["data"]} for x in GOLD["base"]])
    assert all(x.get("ok") for x in r["results"])
    w0.close()
    w = Writer(data, today=TODAY, backup=False)
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    boxes, asked = [], []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())     # 창을 띄우지 않음 (시험에서 직접 누름)
    answers = {"confirm": True, "reason": "사유"}
    monkeypatch.setitem(UI.UI_ASK, "confirm", lambda title, body: asked.append(title) or answers["confirm"])
    monkeypatch.setitem(UI.UI_ASK, "reason", lambda title, body, label: asked.append(title) or answers["reason"])
    yield {"data": data, "db": db, "writer": w, "boxes": boxes, "asked": asked, "answers": answers}
    w.close()
    store.close()
    # 시험이 만든 창은 여기서 지움 — 부모 없는 창이 끝까지 남으면 파이썬이 꺼질 때 Qt 가 죽는 일이 있음 (프로그램에서는 주 창이 부모라 해당 없음)
    for x in qapp.topLevelWidgets():
        if isinstance(x, UQ.QrqcDialog):
            x.deleteLater()
    qapp.sendPostedEvents(None, QEvent.DeferredDelete)


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid)).fetchone()
    c.close()
    return json.loads(r[0]) if r else None


def _ids(page):
    return page.order()


def test_list_filters_kpis_and_minutes(env):
    db, w = env["db"], env["writer"]
    page = UP.QrqcPage(db, w)
    assert page.add_btn.isVisibleTo(page) and page.add_btn.isEnabled()
    assert _ids(page) == ["w1", "w4", "w3"] and page.count.text() == "3/4건"
    assert [k.l.text() for k in page.kpis] == ["진행 중", "진행현황 R", "24HR 봉쇄 미완료", "2026-12 종결"]
    assert page.kpis[0].s.text() == "최근 7일 신규 2건" and ">3<" in page.kpis[0].v.text()
    page.kpi_go(3)          # 이번 달 종결
    assert _ids(page) == ["w2"] and page.status.currentData() == "closed"
    page.kpi_go(1)          # 진행현황 R
    assert page.status.currentData() == "open" and page.ov.currentData() == "R"
    assert _ids(page) == [r["id"] for r in Q.filter_qrqcs(db, Q.QqFilter(status="open", ov="R"))]
    page.set_filter("", "")
    assert _ids(page) == ["w1", "w4", "w3", "w2"]
    page.q.setText("없는말없는말")
    page.refresh()
    assert _ids(page) == [] and page.empty.isVisibleTo(page) and page.empty.text() == Q.empty_text(db, False)
    t = page.copy_minutes()
    assert t == Q.minutes(db) and QGuiApplication.clipboard().text() == t and "회의록을 복사했습니다" in page.status_msg.text()
    ro = UP.QrqcPage(db, None, "읽기 전용")
    assert not ro.add_btn.isVisibleTo(ro) or not ro.add_btn.isEnabled()
    assert ro.new_qrqc() is None


def test_double_click_opens_with_crit(env, monkeypatch):
    db, w = env["db"], env["writer"]
    page = UP.QrqcPage(db, w)
    seen = []
    monkeypatch.setattr(UQ.QrqcDialog, "exec", lambda self: seen.append((self.rid, self.draft.k if self.draft else "", self.order_fn())) or self.result())
    ix = page.proxy.index(0, UP.C_CRIT0 + 1)
    page._dbl(ix)
    ix = page.proxy.index(1, 0)
    page._dbl(ix)
    assert seen == [("w1", "rca", ["w1", "w4", "w3"]), ("w4", "", ["w1", "w4", "w3"])]


def test_new_checks_then_detail(env, monkeypatch):
    db, w, data = env["db"], env["writer"], env["data"]
    page = UP.QrqcPage(db, w)
    opened = []
    monkeypatch.setattr(page, "open_qrqc", lambda rid, k="": opened.append(rid))
    forms = []

    def fill(self):
        forms.append(self)
        assert self.windowTitle() == "신속대응 등록" and self.b_save.text() == "저장하고 항목 · 기록으로"
        assert not self.save() and env["boxes"][-1] == ("warning", "저장 전 확인", "품명을 입력하세요")
        self.w["part"].setText("도어래치")
        self.w["line"].setEditText("조립 3라인")
        self.w["issue"].setPlainText("래치 걸림 3개")
        self.w["owner"].setEditText("이영희")
        assert self.save()
        return self.result()
    monkeypatch.setattr(UQ.QrqcFormDialog, "exec", fill)
    page.new_qrqc()
    rid = forms[0].saved_id
    r = _rec(data, "qrqcs", rid)
    assert opened == [rid] and r["part"] == "도어래치" and r["line"] == "조립 3라인" and r["no"].startswith("QRQC-26-12-")
    assert [x["kind"] for x in r["logs"]] == ["등록"] and len(r["crit"]) == 9
    assert "이영희" in db.settings["owners"] and "등록 — Exit Criteria" in page.status_msg.text()
    assert rid in _ids(page)


def test_edit_close_adds_log(env):
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UQ.QrqcDialog(db, w, "w3")
    f = UQ.QrqcFormDialog(db, w, "w3", parent=dlg)
    assert f.windowTitle().endswith("기본 정보 수정") and f.b_save.text() == "저장"
    f.w["ac"].set_iso(TODAY)
    assert f.save()
    r = _rec(data, "qrqcs", "w3")
    assert r["ac"] == TODAY and r["logs"][-1]["kind"] == "종결"
    dlg.refresh()
    assert dlg._d["ov"] == "G"


def test_crit_pick_autofill_save(env):
    db, w, data = env["db"], env["writer"], env["data"]
    seen = []
    dlg = UQ.QrqcDialog(db, w, "w3", notify=seen.append, crit="rca")
    assert dlg.draft.k == "rca" and dlg.cards["rca"].isChecked()
    dlg.sbtn["G"].click()
    assert dlg.draft.s == "G" and dlg.draft.done == TODAY and dlg.ed_done.iso() == TODAY and dlg.ed_checker.text() == dlg.draft.checker
    dlg.ed_note.setPlainText("5 Why 완료")
    assert dlg.draft.note == "5 Why 완료"
    # 다른 항목을 열려면 버릴지 물음 — 아니오면 그대로
    env["answers"]["confirm"] = False
    assert not dlg.pick("act") and dlg.draft.k == "rca" and env["asked"][-1] == "적던 내용을 버릴까요?"
    # 완료일자가 미래면 저장 안 됨
    dlg.ed_done.set_iso("2099-01-01")
    dlg.cset("done", "2099-01-01")
    assert not dlg.crit_save() and env["boxes"][-1][2] == "완료일자는 오늘 이후일 수 없습니다"
    dlg.cset("done", TODAY)
    assert dlg.crit_save() and dlg.draft is None and dlg.editor.isHidden()
    r = _rec(data, "qrqcs", "w3")
    c = r["crit"]["rca"]
    assert c["s"] == "G" and c["done"] == TODAY and c["note"] == "5 Why 완료"
    assert r["logs"][-1]["kind"] == "상태 변경" and "→" in r["logs"][-1]["text"] and seen[-1].endswith("저장했습니다")
    assert dlg.changed


def test_crit_opens_as_popup(env, qapp):
    """항목을 누르면 팝업 창 — 닫을 때 적던 내용이 있으면 묻고, 저장하면 닫힘."""
    db, w = env["db"], env["writer"]
    dlg = UQ.QrqcDialog(db, w, "w3")
    dlg.show()
    qapp.processEvents()
    ed = dlg.editor
    assert ed.isWindow() and not ed.isVisible()
    dlg.cards["rca"].click()
    assert ed.isVisible() and ed.windowModality() == Qt.WindowModal and "원인분석" in ed.windowTitle()
    ed.reject()                                                          # 고친 것이 없으면 묻지 않음
    assert not ed.isVisible() and dlg.draft is None and not env["asked"] and not dlg.cards["rca"].isChecked()
    dlg.cards["rca"].click()
    dlg.sbtn["Y"].click()
    env["answers"]["confirm"] = False
    ed.close()                                                           # ✕ — 아니오면 그대로
    assert ed.isVisible() and dlg.draft.s == "Y" and env["asked"][-1] == "적던 내용을 버릴까요?"
    dlg.ed_save.click()
    assert not ed.isVisible() and dlg.isVisible() and _rec(env["data"], "qrqcs", "w3")["crit"]["rca"]["s"] == "Y"
    dlg.close()
    d2 = UQ.QrqcDialog(db, w, "w3", crit="cont")                         # 항목을 정해 열면 창이 뜬 다음에 팝업
    assert not d2.editor.isVisible()
    d2.show()
    qapp.processEvents()
    assert d2.editor.isVisible()
    d2.editor.reject()
    d2.close()


def test_done_date_completes_due_and_auto_log(env):
    """완료일자를 넣으면 완료, 기한은 항목마다 바꿈, 저장하면 바뀐 내용이 진행 기록에 저절로 (2026-12-31 사용자)."""
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UQ.QrqcDialog(db, w, "w3")
    dlg.pick("rca")
    base = Q.qq_base(db.by_id("qrqcs", "w3"), Q.QQ_CK["rca"])
    assert dlg.ed_due.iso() == base
    dlg.sbtn["R"].click()
    dlg.ed_done.set_iso(TODAY)                                             # 완료일자 → 완료 · 확인자
    assert dlg.draft.s == "G" and dlg.sbtn["G"].isChecked() and dlg.draft.checker
    dlg.sbtn["Y"].click()                                                  # 되돌리면 완료일자를 비움
    assert dlg.draft.done == "" and not dlg.ed_done.iso()
    dlg.ed_due.set_iso("2099-01-05")
    dlg.ed_note.setPlainText("금형 점검")
    n = len(_rec(data, "qrqcs", "w3")["logs"])
    assert dlg.crit_save()
    r = _rec(data, "qrqcs", "w3")
    assert r["crit"]["rca"]["due"] == "2099-01-05" and Q.qq_plan(r, Q.QQ_CK["rca"]) == "2099-01-05" and not Q.qq_over(db, r, Q.QQ_CK["rca"])
    assert len(r["logs"]) == n + 1 and r["logs"][-1]["sys"] and "상세내용: 금형 점검" in r["logs"][-1]["text"] and f"기한 {base} → 2099-01-05" in r["logs"][-1]["text"]
    dlg.pick("rca")                                                        # 상태가 그대로여도 바뀐 내용은 남음
    dlg.ed_note.setPlainText("금형 점검 · 교체")
    assert dlg.crit_save()
    x = _rec(data, "qrqcs", "w3")["logs"]
    assert len(x) == n + 2 and x[-1]["kind"] == "항목 기록" and x[-1]["text"] == "2D 원인분석\n상세내용: 금형 점검 · 교체"
    dlg.pick("rca")
    assert dlg.crit_save() and len(_rec(data, "qrqcs", "w3")["logs"]) == n + 2      # 바뀐 것이 없으면 남기지 않음
    dlg.pick("rca")
    dlg.ed_due.set_iso(base)                                               # 정해진 기한으로 되돌리면 따로 적지 않음
    assert dlg.crit_save() and "due" not in _rec(data, "qrqcs", "w3")["crit"]["rca"]


def test_log_form_opens_as_popup(env, qapp):
    """'+ 조치 · 진행 기록 남기기' 는 팝업 — 기록이 없는 건도 저절로 뜨지 않고, 저장하면 닫힘."""
    db, w = env["db"], env["writer"]
    dlg = UQ.QrqcDialog(db, w, "w3")
    dlg.show()
    qapp.processEvents()
    lw = dlg.logw
    assert lw.mode is None and not lw.pop.isVisible() and lw.btn["add"].isEnabled()
    lw.btn["add"].click()
    assert lw.pop.isVisible() and lw.pop.isModal() and lw.e_text.window() is lw.pop and lw.b_save.window() is lw.pop
    lw.e_text.setPlainText("라인 점검")
    lw.b_save.click()
    assert not lw.pop.isVisible() and dlg.isVisible() and _rec(env["data"], "qrqcs", "w3")["logs"][-1]["text"] == "라인 점검"
    dlg.close()


def test_save_all_saves_draft_and_log(env):
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UQ.QrqcDialog(db, w, "w3")
    lw = dlg.logw
    assert lw.windowTitle().startswith("신속대응 기록 — ") and lw.btn["add"].text() == "+ 조치 · 진행 기록 남기기"
    lw._act("add")
    assert lw.e_kind.currentData() == "현장 조치"
    lw.e_text.setPlainText("라인 점검")
    dlg.pick("cont")
    dlg.sbtn["Y"].click()
    assert dlg._dirty()
    # 다음 건으로 넘어가려면 물음
    env["answers"]["confirm"] = False
    assert not dlg.go("w4")
    env["answers"]["confirm"] = True
    assert dlg.save_all() and dlg.result() == QDialog.Accepted
    r = _rec(data, "qrqcs", "w3")
    assert r["crit"]["cont"]["s"] == "Y" and any(x.get("text") == "라인 점검" for x in r["logs"])
    # 고치는 중인 기록이 있으면 막힘
    dlg2 = UQ.QrqcDialog(db, w, "w3")
    own = [n for n, x in enumerate(dlg2.logw.book.own)]
    assert own
    dlg2.logw.select_own(own[-1])
    dlg2.logw._act("edit")
    assert not dlg2.save_all() and env["boxes"][-1][2] == "수정 중인 기록을 먼저 저장하거나 취소하세요"


def test_prev_next_and_delete(env):
    db, w, data = env["db"], env["writer"], env["data"]
    page = UP.QrqcPage(db, w)
    seen = []
    dlg = UQ.QrqcDialog(db, w, "w4", notify=seen.append, order=page.order)
    assert dlg.windowTitle().endswith("(2 / 3)") and dlg.b_prev.isVisibleTo(dlg) and dlg.b_next.isVisibleTo(dlg)
    assert dlg.go(dlg._d["next"]) and dlg.rid == "w3" and not dlg.b_next.isVisibleTo(dlg)
    env["answers"]["confirm"] = False
    assert not dlg.delete() and _rec(data, "qrqcs", "w3")
    env["answers"]["confirm"] = True
    assert dlg.delete() and dlg.closed_by_delete and _rec(data, "qrqcs", "w3") is None
    assert env["asked"][-1].endswith("삭제할까요?") and seen[-1].endswith("삭제했습니다")
    page.refresh()
    assert _ids(page) == ["w1", "w4"]


def test_defect_links_qrqc_and_issue_then_far(env, monkeypatch):
    db, w, data = env["db"], env["writer"], env["data"]
    seen = []
    dlg = UQ.QrqcDialog(db, w, "w1", notify=seen.append)
    assert dlg.b_issue.isVisibleTo(dlg) and "이슈" in dlg.b_issue.text()

    def fill(self):
        assert self.qrqc_id == "w1"
        self._set("type", "누락/결품")
        self._set("qty", "1")
        self.save()
        return self.result()
    monkeypatch.setattr(UD.DefectForm, "exec", fill)
    df = dlg.add_defect()
    did = df.saved_id
    assert did
    d, r, i = _rec(data, "defects", did), _rec(data, "qrqcs", "w1"), _rec(data, "issues", "qi1")
    assert d["qrqcId"] == "w1" and did in r["defectIds"] and r["logs"][-1]["kind"] == "연결"
    assert d["issueId"] == "qi1" and did in i["defectIds"]
    assert dlg.def_btns and dlg.b_offer.isVisibleTo(dlg) and dlg.b_offer.text() == "FAR 요청"
    i_no = db.by_id("issues", "qi1")["no"]
    assert df.offer == (f"{i_no} → 불량 등록 완료 · 귀책 미정 — 다음 단계: FAR 요청", "FAR 요청")     # v6: 관련 이슈가 있으면 이슈 쪽 안내
    assert seen[-1].endswith("신속대응 QRQC-26-12-01에 연결")
    from qis.ui.pages import inv as UV
    inv = dlg._offer_go()
    assert isinstance(inv, UV.InvDialog) and inv.f.did == did


class _Refuse:
    """한 묶음의 기록만 거부하는 Writer (나머지는 실제로 저장)."""

    def __init__(self, w, coll):
        self.w, self.coll = w, coll

    def sync(self, changes):
        keep = [c for c in changes if c["coll"] != self.coll]
        res = iter(self.w.sync(keep)["results"]) if keep else iter(())
        return {"results": [{"ok": False, "message": "규칙에 맞지 않습니다"} if c["coll"] == self.coll else next(res) for c in changes],
                "warnings": []}


def test_defect_fails_when_qrqc_or_issue_refused(env):
    """불량은 저장돼도 신속대응 · 이슈 연결이 거부되면 '저장하지 못함' — 성공으로 보이지 않음."""
    from qis.domain import qrqc_form as QF
    db, w = env["db"], env["writer"]
    for coll in ("qrqcs", "issues"):
        f = UD.DefectForm(db, _Refuse(w, coll), None, preset=QF.defect_preset(db, "w1"), qrqc_id="w1")
        f._set("type", "누락/결품")
        f._set("qty", "1")
        assert not f.save() and f.saved_id is None, coll
        assert env["boxes"][-1][0] == "critical" and "규칙에 맞지 않습니다" in env["boxes"][-1][2]


def test_crit_save_refused(env):
    db, w = env["db"], env["writer"]
    dlg = UQ.QrqcDialog(db, _Refuse(w, "qrqcs"), "w3", crit="cont")
    dlg.sbtn["G"].click()
    assert not dlg.crit_save() and env["boxes"][-1][0] == "critical" and dlg.draft is not None


def test_readonly(env):
    db = env["db"]
    dlg = UQ.QrqcDialog(db, None, "w1", readonly_reason="다른 PC 가 쓰는 중", crit="cont")
    for b in (dlg.b_del, dlg.b_def, dlg.b_edit, dlg.b_save, dlg.ed_save, dlg.ed_fold):
        assert not b.isVisibleTo(dlg)
    assert not dlg.sbtn["G"].isEnabled() and not dlg.ed_note.isEnabled()
    dlg.cset("s", "R")
    assert dlg.draft.s == "G" and not dlg.crit_save()


def test_new_from_issue_fails_when_issue_refused(env):
    """이슈에서 연 등록 — 이슈의 '분류' 기록이 거부되면 신속대응이 저장돼도 '저장하지 못함'."""
    from qis.domain import qrqc_form as QF
    db, w = env["db"], env["writer"]
    f = UQ.QrqcFormDialog(db, _Refuse(w, "issues"), None, pre=QF.issue_preset(db, "qi1"))
    assert f.f.values["issueId"] == "qi1"
    assert not f.save() and f.saved_id is None
    assert env["boxes"][-1][0] == "critical" and "규칙에 맞지 않습니다" in env["boxes"][-1][2]


def _n(data, coll):
    c = sqlite3.connect(str(data / "qis.db"))
    n = c.execute("SELECT COUNT(*) FROM records WHERE coll=? AND deleted=0", (coll,)).fetchone()[0]
    c.close()
    return n


def test_new_from_issue_retry_after_partial_refusal(env):
    """검토 요구 (PR #20): 이슈 '분류' 기록만 거부된 뒤 다시 저장해도 신속대응은 한 건 · 같은 번호, 거부가 풀리면 이슈 기록만 더해져 성공."""
    from qis.domain import qrqc_form as QF
    db, w, data = env["db"], env["writer"], env["data"]
    n0 = _n(data, "qrqcs")
    f = UQ.QrqcFormDialog(db, _Refuse(w, "issues"), None, pre=QF.issue_preset(db, "qi1"))
    assert not f.save() and f.saved_any and f.saved_id is None
    rid, no = f._pin["id"], f._pin["no"]
    assert no and "은(는) 저장됐습니다" in env["boxes"][-1][2]
    f.w["action"].setPlainText("봉쇄: 선별")            # 그 사이 고친 내용도 같은 건에
    assert not f.save()
    assert _n(data, "qrqcs") == n0 + 1 and len(db.c["qrqcs"]) == n0 + 1
    f.writer = w
    assert f.save() and f.saved_id == rid
    r = _rec(data, "qrqcs", rid)
    assert _n(data, "qrqcs") == n0 + 1 and r["no"] == no and r["action"] == "봉쇄: 선별"
    assert [x["kind"] for x in r["logs"]] == ["등록"]
    i = _rec(data, "issues", "qi1")
    assert sum(1 for x in i["logs"] if x.get("text") == f"신속대응 등록 — {no}") == 1


def test_defect_from_qrqc_retry_after_partial_refusal(env, monkeypatch):
    """신속대응 연결만 거부돼도 불량은 한 건, 상세 창은 다시 그림. 거부가 풀리면 '연결' 기록 하나만 더해짐."""
    from qis.domain import qrqc_form as QF
    db, w, data = env["db"], env["writer"], env["data"]
    n0 = _n(data, "defects")
    dlg = UQ.QrqcDialog(db, _Refuse(w, "qrqcs"), "w1")
    called = []
    monkeypatch.setattr(dlg, "refresh", lambda: called.append(1))
    forms = []

    def fill(self):
        forms.append(self)
        self._set("type", "누락/결품")
        self._set("qty", "1")
        self.save()
        self.save()
        return self.result()
    monkeypatch.setattr(UD.DefectForm, "exec", fill)
    df = dlg.add_defect()
    assert df.saved_id is None and df.saved_any and called and dlg.changed
    assert _n(data, "defects") == n0 + 1
    did = df._new_id
    df.writer = w
    assert df.save() and df.saved_id == did and _n(data, "defects") == n0 + 1
    r = _rec(data, "qrqcs", "w1")
    assert r["defectIds"].count(did) == 1 and sum(1 for x in r["logs"] if x["kind"] == "연결") == 1
    i = _rec(data, "issues", "qi1")
    assert i["defectIds"].count(did) == 1        # 이슈 연결은 처음에 저장됨 — 다시 저장해도 한 번
    assert sum(1 for x in i["logs"] if x["kind"] == "분류" and "불량 등록" in x["text"]) == 1


def test_new_from_issue_retry_when_qrqc_refused(env):
    """신속대응이 거부되고 이슈 '분류' 기록만 저장된 경우 — 다시 저장하면 같은 번호로 신속대응만 저장, 이슈 기록은 하나."""
    from qis.domain import qrqc_form as QF
    db, w, data = env["db"], env["writer"], env["data"]
    n0 = _n(data, "qrqcs")
    f = UQ.QrqcFormDialog(db, _Refuse(w, "qrqcs"), None, pre=QF.issue_preset(db, "qi1"))
    assert not f.save() and not f.saved_any
    rid, no = f._pin["id"], f._pin["no"]
    assert no and _n(data, "qrqcs") == n0
    f.writer = w
    assert f.save() and f.saved_id == rid and _rec(data, "qrqcs", rid)["no"] == no
    i = _rec(data, "issues", "qi1")
    assert sum(1 for x in i["logs"] if x.get("text") == f"신속대응 등록 — {no}") == 1


def test_defect_from_qrqc_retry_when_issue_refused(env, monkeypatch):
    """관련 이슈 연결만 거부 — 다시 저장해도 신속대응 '연결' 기록은 하나, 이슈 연결은 거부가 풀리면 더해짐."""
    from qis.domain import qrqc_form as QF
    db, w, data = env["db"], env["writer"], env["data"]
    n0 = _n(data, "defects")
    f = UD.DefectForm(db, _Refuse(w, "issues"), None, preset=QF.defect_preset(db, "w1"), qrqc_id="w1")
    f._set("type", "누락/결품")
    f._set("qty", "1")
    assert not f.save() and not f.save() and f.saved_any
    did = f._new_id
    f.writer = w
    assert f.save() and _n(data, "defects") == n0 + 1
    r = _rec(data, "qrqcs", "w1")
    assert r["defectIds"].count(did) == 1 and sum(1 for x in r["logs"] if x["kind"] == "연결") == 1
    i = _rec(data, "issues", "qi1")
    assert i["defectIds"].count(did) == 1 and sum(1 for x in i["logs"] if x["kind"] == "분류" and "불량 등록" in x["text"]) == 1


def test_log_lists_add_and_delete(env, monkeypatch):
    """구분 · 방법 목록에 항목 더하기 · 지우기 — 바로 저장, 더한 것을 고름, 쓰던 글은 그대로, 지워도 쓴 기록의 값은 그대로."""
    from qis.domain import logs as G, settings as ST
    from qis.ui.pages import logbook as LB
    db, w, data = env["db"], env["writer"], env["data"]
    lw = UQ.QrqcDialog(db, w, "w3").logw
    lw._act("add")
    lw.e_text.setPlainText("쓰던 글")

    def use(which, *names):
        def go(self):
            for n in names:
                self.e_new.setText(n)
                assert self.add()
            return 1
        monkeypatch.setattr(LB.ListDialog, "exec", go)
        lw.edit_list(which)
    use("kind", "라인 정지", " 공정  감사 ")
    use("method", "화상 회의")
    assert lw.e_kind.currentData() == "공정 감사" and lw.e_method.currentData() == "화상 회의" and lw.e_text.toPlainText() == "쓰던 글"
    assert G.kinds_of(db, "qrqc")[-3:] == ["라인 정지", "공정 감사", "기타"] and "라인 정지" not in G.kinds_of(db, "issue")
    assert G.methods_of(db)[-2:] == ["화상 회의", "기타"]
    assert _rec(data, "doc", "settings")["logLists"] == {"qrqc": ["라인 정지", "공정 감사"], "method": ["화상 회의"]}
    assert lw.commit()
    x = _rec(data, "qrqcs", "w3")["logs"][-1]
    assert (x["kind"], x["method"]) == ("공정 감사", "화상 회의")
    for n in ("", "공정 감사", "교육", "상태 변경"):           # 빈 이름 · 겹침 · 처음부터 있는 것 · 자동 기록이 쓰는 이름
        r = ST.add_log_item(db, "kind", "qrqc", n)
        assert not r.changes and r.toasts
    for which, n in (("kind", "공정 감사"), ("method", "화상 회의")):
        dlg = LB.ListDialog(lw, db, w, which, "qrqc")
        dlg.lst.setCurrentRow(G.added(db, which, "qrqc").index(n))
        assert dlg.remove()
    assert G.added(db, "kind", "qrqc") == ["라인 정지"] and G.added(db, "method") == []
    k = next(i for i, y in enumerate(lw.book.own) if y["id"] == x["id"])
    lw._mode(("edit", k))
    assert lw.e_kind.currentData() == "공정 감사" and lw.e_method.currentData() == "화상 회의"
