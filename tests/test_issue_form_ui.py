"""이슈 등록 · 상세 창 화면 시험 (offscreen) — 칸 조작 → 저장(Writer) → 파일 · 메모리.

등록 (저장하고 기록 · 분류로 → 상세 창) · 격리 없는 긴급 건 물음 · 수정 · 종결 · 다시 열기 · 삭제 · 기록 · 처리 방향 '불량 등록'
(이슈 연결 · FAR 요청 안내) · NCR 종결 뒤 '이슈 종결' 단추 · 종결한 이슈와 보기 전용 창.
같은 결과인지는 tests/test_issue_form_golden.py 가 v6.1 과 비교한다 — 여기서는 화면이 그 함수들을 제대로 부르는지 본다.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.domain import issue_form as IF
from qis.paths import db_path
from qis.ui.pages import defect_form as UD
from qis.ui.pages import issue_form as UI
from qis.ui.pages import issues as UP
from qis.ui.pages import ncr_form as UN
from qis.ui.pages import ncrs as UNP
from qis.write import Writer
from test_write_golden import base_db

GOLD = json.loads((Path(__file__).parent / "golden" / "issueform_v61.json").read_text(encoding="utf-8"))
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


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid)).fetchone()
    c.close()
    return json.loads(r[0]) if r else None


def test_new_issue_then_detail(env, monkeypatch):
    db, w, data = env["db"], env["writer"], env["data"]
    page = UP.IssuePage(db, w)
    assert page.add_btn.isEnabled() and not UP.IssuePage(db).add_btn.isEnabled()
    opened = []
    monkeypatch.setattr(page, "open_issue", lambda iid: opened.append(iid))
    monkeypatch.setattr(UI.IssueFormDialog, "exec", lambda self: (self.w["title"].setText(" 도어 소음 "), self.contain.setChecked(True),
                                                                   self.w["shareTo"].setText("생산팀장"),
                                                                   self.buttons["저장하고 기록 · 분류로"].click(), self.result())[-1])
    dlg = page.new_issue()
    assert dlg.saved_id and dlg.open_after and opened == [dlg.saved_id]
    i = _rec(data, "issues", dlg.saved_id)
    assert i["no"] == "ISS-2612-004" and i["title"] == "도어 소음" and i["contain"] is True and not i.get("containText")
    assert [(x["kind"], x["text"]) for x in i["logs"]][1:] == [("격리", "격리 · 보류함"), ("공유", "도어 소음 — 현상 · 사진 · 즉시 조치 공유")]
    assert i["logs"][2]["party"] == "생산팀장"
    assert db.by_id("issues", dlg.saved_id)["no"] == "ISS-2612-004" and page.count.text() == f"{page.proxy.rowCount()}/7건"


def test_new_issue_checks_and_urgent_question(env):
    db, w = env["db"], env["writer"]
    seen = []
    f = UI.IssueFormDialog(db, w, None, notify=seen.append)
    assert f.windowTitle() == "이슈 등록" and list(f.buttons) == ["취소", "저장 (분류는 나중에)", "저장하고 기록 · 분류로"]
    assert not f.save() and env["boxes"][-1][2] == "무엇이 (제목)을 입력하세요"
    f.w["title"].setText("래치 미조립")
    f.w["urg"].setCurrentIndex(f.w["urg"].findData("긴급"))
    env["answers"]["confirm"] = False
    assert not f.save() and env["asked"] == ["즉시 조치(격리) 없이 저장할까요?"] and len(db.c["issues"]) == 6
    env["answers"]["confirm"] = True
    g = IF.open_form(db, "u1")                                         # 시간대를 고르면 시각을 비움, '시각 입력'으로 돌아오면 지금 시각
    assert g.values["time"]
    IF.set_band(g, "오전")
    assert g.values["time"] == ""
    IF.set_band(g, "", "2026-12-15T08:30")
    assert g.values["time"] == "08:30"
    f.d_band.setCurrentIndex(f.d_band.findData("야간"))
    f._band()
    assert not f.d_time.isVisibleTo(f) and f.f.values["time"] == ""
    db.now_min = lambda: "2026-12-15T07:07"                              # '시각 입력' 으로 돌아오면 지금 시각 (시계는 Db.now_min 한 곳)
    f.d_band.setCurrentIndex(f.d_band.findData(""))
    f._band()
    assert f.d_time.text() == "07:07" and f.d_time.isVisibleTo(f)
    del db.now_min
    f.d_band.setCurrentIndex(f.d_band.findData("야간"))
    f._band()
    assert f.buttons["저장 (분류는 나중에)"].click() is None and f.saved_id and not f.open_after
    i = db.by_id("issues", f.saved_id)
    assert i["urg"] == "긴급" and i["band"] == "야간" and seen[-1] == "ISS-2612-004 등록 — 처리 방향은 이슈 화면에서 정합니다"


def test_detail_edit_close_reopen(env):
    db, w, data = env["db"], env["writer"], env["data"]
    seen = []
    dlg = UI.IssueDialog(db, w, "u1", notify=seen.append)
    assert dlg.windowTitle() == "ISS-2612-002 이슈" and "긴급" in dlg.head.text() and "기록 없음" in dlg.head.text()
    assert dlg.route == "defect" and dlg.rbtn["defect"].isChecked() and dlg.cta.text() == IF.ROUTE_BY["defect"]["cta"]
    assert dlg.route_box.isVisibleTo(dlg) and not dlg.b_reopen.isVisibleTo(dlg) and not dlg.logw.ro
    # 수정 — 수정 창에서 제목을 고쳐 저장하면 상세를 다시 그림
    orig = UI.IssueFormDialog.exec
    UI.IssueFormDialog.exec = lambda self: (self.w["title"].setText("고친 제목"), self.buttons["저장"].click(), self.result())[-1]
    try:
        e = dlg.edit()
    finally:
        UI.IssueFormDialog.exec = orig
    assert isinstance(e, UI.IssueFormDialog) and list(e.buttons) == ["삭제", "취소", "저장"] and e.windowTitle() == "ISS-2612-002 수정"
    assert _rec(data, "issues", "u1")["title"] == "고친 제목" and "고친 제목" in dlg.head.text() and dlg.changed
    # 종결 — 사유를 물음, 비우거나 취소하면 아무것도 안 함
    dlg.rbtn["close"].setChecked(True)
    assert dlg.route == "close" and dlg.cta.text() == "이슈 종결"
    env["answers"]["reason"] = None
    assert dlg.go_route() == "" and not _rec(data, "issues", "u1").get("closedAt")
    env["answers"]["reason"] = "한도견본 이내"
    assert dlg.go_route() == "close"
    i = _rec(data, "issues", "u1")
    assert i["closedAt"] and i["closeReason"] == "한도견본 이내" and i["logs"][-1]["kind"] == "종결" and seen[-1] == "ISS-2612-002 종결"
    assert env["asked"][-1] == "ISS-2612-002 이슈를 종결할까요?"
    # 종결한 이슈 — 기록은 보기만, 처리 방향 숨김, '다시 열기'
    assert dlg.logw.ro and not dlg.logw.btn["add"].isVisibleTo(dlg.logw) and not dlg.route_box.isVisibleTo(dlg)
    assert dlg.b_reopen.isVisibleTo(dlg) and "종결" in dlg.note.text()
    env["answers"]["reason"] = "동일 현상 재발"
    assert dlg.reopen()
    i = _rec(data, "issues", "u1")
    assert not i.get("closedAt") and i["logs"][-1]["kind"] == "다시 열기" and env["asked"][-1] == "ISS-2612-002 이슈를 다시 열까요?"
    assert not dlg.logw.ro and dlg.route_box.isVisibleTo(dlg) and not dlg.b_reopen.isVisibleTo(dlg)


def test_follow_list_and_routes(env, monkeypatch):
    """후속 건 목록 · 신속대응 · RCA 는 그 창을 엶. 후속 건이 다 끝나 '종결'이 먼저 보이는 것은 test_ncr_close_offers_issue_close."""
    from qis.ui.pages import qrqc_form as UQ
    db, w = env["db"], env["writer"]
    dlg4 = UI.IssueDialog(db, w, "u4")
    assert dlg4.route == "defect" and dlg4.follow_btns and "진행 중인 후속 건" not in dlg4.prev.text()
    dlg4.rbtn["close"].setChecked(True)
    assert "진행 중인 후속 건" in dlg4.prev.text()
    texts = [b.text() for b in dlg4.follow_btns]
    assert any(t.startswith("[불량]") for t in texts) and any(t.startswith("[RCA]") for t in texts) and any(t.startswith("[신속대응]") for t in texts)
    from qis.ui.pages import rca_case as URC
    seen = []
    monkeypatch.setattr(URC.CaseDialog, "exec", lambda self: seen.append(self.cid) or self.result())
    rca = next(b for b in dlg4.follow_btns if b.text().startswith("[RCA]"))
    n = len(env["boxes"])
    rca.click()                                       # RCA 건 창 (6단계-가2a)
    assert len(seen) == 1 and db.by_id("cases", seen[0])["IssueId"] == "u4" and len(env["boxes"]) == n
    n = len(env["boxes"])
    opened = []
    monkeypatch.setattr(UQ.QrqcDialog, "exec", lambda self: opened.append(self.rid) or self.result())
    qq = next(b for b in dlg4.follow_btns if b.text().startswith("[신속대응]"))
    qq.click()
    assert len(opened) == 1 and db.by_id("qrqcs", opened[0])["issueId"] == "u4" and len(env["boxes"]) == n
    dlg4.rbtn["rca"].setChecked(True)
    q = []
    UI.UI_ASK["confirm"] = lambda t, b: q.append(t) and False              # 'RCA 만들기' 물음에서 취소 (6단계-가4)
    try:
        n0 = len(db.c["cases"])
        assert dlg4.go_route() == "rca" and q == ["이 이슈로 RCA를 만들까요?"] and len(db.c["cases"]) == n0
    finally:
        UI.UI_ASK.clear()


def test_route_qrqc_opens_form_then_detail(env, monkeypatch):
    """처리 방향 '신속대응' — 이슈 내용으로 채운 등록 창, 저장하면 이슈에 '분류' 기록 · 신속대응 창이 열림 (v6 issRoute · saveQrqc → qqOpen)."""
    from qis.ui.pages import qrqc_form as UQ
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UI.IssueDialog(db, w, "u1")
    i0 = db.by_id("issues", "u1")
    forms, opened = [], []

    def fill(self):
        forms.append(self)
        assert self.f.values["issueId"] == "u1" and self.f.values["issue"].startswith(i0["title"])
        if not self.f.values["part"]:
            self.w["part"].setText("시험 품명")
        if not self.f.values["line"]:
            self.w["line"].setEditText("조립 1라인")
        assert self.save(), env["boxes"][-1:]
        return self.result()
    monkeypatch.setattr(UQ.QrqcFormDialog, "exec", fill)
    monkeypatch.setattr(UQ.QrqcDialog, "exec", lambda self: opened.append(self.rid) or self.result())
    dlg.rbtn["qrqc"].setChecked(True)
    assert dlg.go_route() == "qrqc"
    rid = forms[0].saved_id
    assert opened == [rid] and dlg.changed
    assert _rec(data, "qrqcs", rid)["issueId"] == "u1" and _rec(data, "issues", "u1")["logs"][-1]["kind"] == "분류"
    assert any(b.text().startswith("[신속대응]") for b in dlg.follow_btns)


def test_log_and_save_all(env):
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UI.IssueDialog(db, w, "u1")
    lw = dlg.logw
    assert lw.windowTitle() == "이슈 기록 — ISS-2612-002" and lw.btn["add"].text() == "+ 기록 남기기"
    lw._act("add")
    assert lw.e_kind.currentData() == "인터뷰"
    lw.e_text.setPlainText("작업자 면담")
    assert lw.commit() and _rec(data, "issues", "u1")["logs"][-1]["text"] == "작업자 면담" and dlg.changed
    # 고치는 중이면 창 저장이 막힘, 쓰던 새 기록은 창 저장 때 함께 저장
    lw.select_own(len(lw.book.own) - 1)
    lw._act("edit")
    assert lw.editing() and not dlg.save_all() and env["boxes"][-1][2] == "수정 중인 기록을 먼저 저장하거나 취소하세요"
    lw._mode(None)
    lw._act("add")
    lw.e_text.setPlainText("쓰던 기록")
    assert dlg.save_all() and _rec(data, "issues", "u1")["logs"][-1]["text"] == "쓰던 기록"


def test_log_form_is_popup(env, monkeypatch):
    """이슈의 기록 남기기 · 수정 · 취소 처리는 팝업 — 쓰던 것이 있으면 닫기 전에 물음 (2026-12-29 사용자)."""
    db, w, data = env["db"], env["writer"], env["data"]
    lw = UI.IssueDialog(db, w, "u1").logw
    n = len(_rec(data, "issues", "u1").get("logs") or [])
    ans, asked = [QMessageBox.No], []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(a[2]) or ans[0]))
    assert lw.mode is None and not lw.pop.isVisible()              # 저절로 뜨지 않음
    lw.btn["add"].click()
    assert lw.pop.isVisible() and lw.pop.isModal() and lw.e_text.window() is lw.pop and lw.b_save.window() is lw.pop
    assert lw.pop.windowTitle() == "기록 남기기 — ISS-2612-002"
    lw.pop.reject()                                               # 쓴 것이 없으면 묻지 않고 닫음 (Esc · ✕)
    assert not lw.pop.isVisible() and lw.mode is None and not asked
    lw.btn["add"].click()
    lw.b_save.click()                                             # 내용이 없으면 알리고 팝업은 그대로
    assert lw.pop.isVisible() and env["boxes"][-1][1] == "저장 전 확인"
    lw.e_text.setPlainText("설비 점검")
    lw.pop.close()                                                # ✕ — '아니요' 면 쓰던 글이 남음
    assert len(asked) == 1 and lw.pop.isVisible() and lw.e_text.toPlainText() == "설비 점검"
    lw.b_save.click()
    assert not lw.pop.isVisible() and lw.mode is None
    logs = _rec(data, "issues", "u1")["logs"]
    assert len(logs) == n + 1 and logs[-1]["text"] == "설비 점검"
    lw.select_own(len(lw.book.own) - 1)
    lw.btn["edit"].click()
    assert lw.pop.isVisible() and lw.e_text.toPlainText() == "설비 점검"
    lw.e_text.setPlainText("바꾼 글")
    ans[0] = QMessageBox.Yes
    lw.b_cancel.click()
    assert not lw.pop.isVisible() and _rec(data, "issues", "u1")["logs"][-1]["text"] == "설비 점검"


def test_delete_unlinks_followers(env):
    db, w, data = env["db"], env["writer"], env["data"]
    linked = [d["id"] for d in db.c["defects"] if d.get("issueId") == "u4"]
    assert linked
    env["answers"]["confirm"] = False
    dlg = UI.IssueDialog(db, w, "u4")
    assert not dlg.delete() and _rec(data, "issues", "u4")
    env["answers"]["confirm"] = True
    seen = []
    dlg = UI.IssueDialog(db, w, "u4", notify=seen.append)
    assert dlg.delete() and dlg.closed_by_delete and dlg.changed
    assert _rec(data, "issues", "u4") is None and db.by_id("issues", "u4") is None and seen[-1] == "ISS-2612-001을(를) 삭제했습니다"
    assert all(not _rec(data, "defects", d).get("issueId") for d in linked)
    assert env["asked"][-1] == "ISS-2612-001을(를) 삭제할까요?"
    # 수정 창의 삭제도 상세 창을 닫음
    dlg = UI.IssueDialog(db, w, "u5")
    orig = UI.IssueFormDialog.exec
    UI.IssueFormDialog.exec = lambda self: (self.buttons["삭제"].click(), self.result())[-1]
    try:
        dlg.edit()
    finally:
        UI.IssueFormDialog.exec = orig
    assert dlg.closed_by_delete and db.by_id("issues", "u5") is None


def test_route_defect_links_and_offers_far(env, monkeypatch):
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UI.IssueDialog(db, w, "u1")
    made = []

    def fill(self):
        made.append(self)
        assert self.issue_id == "u1" and "이슈 ISS-2612-002" in self.banner.text()
        self._set("type", "누락/결품")
        self.save()
        return self.result()
    monkeypatch.setattr(UD.DefectForm, "exec", fill)
    df = dlg.add_defect()
    did = df.saved_id
    d, i = _rec(data, "defects", did), _rec(data, "issues", "u1")
    assert d["issueId"] == "u1" and did in i["defectIds"] and i["logs"][-1]["kind"] == "분류"
    assert df.offer == ("ISS-2612-002 → 불량 등록 완료 · 귀책 미정 — 다음 단계: FAR 요청", "FAR 요청")
    assert dlg.b_offer.isVisibleTo(dlg) and dlg.b_offer.text() == "FAR 요청" and any(b.text().startswith("[불량]") for b in dlg.follow_btns)
    from qis.ui.pages import inv as UV
    inv = dlg._offer_go()
    assert isinstance(inv, UV.InvDialog) and inv.f.stage == "req" and inv.f.did == did and not dlg.b_offer.isVisibleTo(dlg)
    # 수정으로 연 불량에는 이슈 연결을 하지 않음
    assert UD.DefectForm(db, w, did, preset={"qty": 1}, issue_id="u1").issue_id is None


def test_ncr_close_offers_issue_close(env, monkeypatch):
    db, w = env["db"], env["writer"]
    page = UNP.NcrPage(db, w)

    def verify(self):
        self.set("verifyDate", TODAY)
        self.set("verifyResult", "유효")
        self.save()
        return self.result()
    monkeypatch.setattr(UN.NcrDialog, "exec", verify)
    dlg = page.open_form("un5", "verify")
    assert dlg.follow == ("issue", "u5", "이슈 종결")
    assert page.offer_btn.isVisibleTo(page) and page.offer_btn.text() == "이슈 종결"
    monkeypatch.setattr(UN.NcrDialog, "exec", lambda self: self.result())
    iss = page._offer_go and page._offer_fn()                      # 단추 → 이슈 상세 창 (후속 건이 다 끝나 '종결'이 먼저 보임)
    assert isinstance(iss, UI.IssueDialog) and iss.iid == "u5" and iss.route == "close" and iss.rbtn["close"].isChecked()
    page._offer_go()
    assert not page.offer_btn.isVisibleTo(page)
    d = page.open_defect("ue1")                                     # '불량 열기' 단추 (끝나지 않은 연결 불량)
    assert isinstance(d, UD.DefectForm) and d.form.rid == "ue1" and page.open_defect("없는 번호") is None


def test_readonly_detail(env):
    db = env["db"]
    dlg = UI.IssueDialog(db, None, "u1", readonly_reason="열기 전용")
    assert dlg.logw.ro and not dlg.route_box.isVisibleTo(dlg)
    assert not any(b.isVisibleTo(dlg) for b in (dlg.b_del, dlg.b_reopen, dlg.b_edit, dlg.b_save)) and dlg.b_close.isVisibleTo(dlg)
    assert dlg.go_route() == ""
    page = UP.IssuePage(db)
    assert page.new_issue() is None and page.open_issue("없는 번호") is None


class _RefuseIssues:
    """이슈 기록만 거부하는 Writer (나머지는 실제로 저장)."""

    def __init__(self, w):
        self.w = w

    def sync(self, changes):
        keep = [c for c in changes if c["coll"] != "issues"]
        res = iter(self.w.sync(keep)["results"]) if keep else iter(())
        return {"results": [{"ok": False, "message": "이슈 규칙에 맞지 않습니다"} if c["coll"] == "issues" else next(res) for c in changes],
                "warnings": []}


def test_defect_from_issue_fails_when_issue_refused(env, monkeypatch):
    """검토 요구 (PR #19): 이슈 연결 · '분류' 기록이 거부되면 불량은 저장돼도 '저장하지 못함' — 성공으로 보이지 않음."""
    db, w = env["db"], env["writer"]
    f = UD.DefectForm(db, _RefuseIssues(w), None, preset=IF.defect_preset(db, "u1"), issue_id="u1")
    f._set("type", "누락/결품")
    assert not f.save() and f.saved_id is None
    assert env["boxes"][-1][0] == "critical" and "이슈 규칙에 맞지 않습니다" in env["boxes"][-1][2]
    assert not db.by_id("issues", "u1").get("defectIds")


def _n(data, coll):
    c = sqlite3.connect(str(data / "qis.db"))
    n = c.execute("SELECT COUNT(*) FROM records WHERE coll=? AND deleted=0", (coll,)).fetchone()[0]
    c.close()
    return n


def test_defect_from_issue_retry_after_partial_refusal(env):
    """검토 요구 (PR #20): 이슈 쪽만 거부된 뒤 다시 저장해도 불량은 한 건 — 같은 불량을 고쳐 쓰고, 거부가 풀리면 연결만 더해져 성공."""
    db, w, data = env["db"], env["writer"], env["data"]
    n0 = _n(data, "defects")
    f = UD.DefectForm(db, _RefuseIssues(w), None, preset=IF.defect_preset(db, "u1"), issue_id="u1")
    f._set("type", "누락/결품")
    assert not f.save() and f.saved_any and f.saved_id is None
    assert "불량 기록은 저장됐습니다" in env["boxes"][-1][2]
    assert not f.save()
    assert _n(data, "defects") == n0 + 1 and len(db.defects) == n0 + 1
    did = f._new_id
    f.writer = w                                       # 거부가 풀림
    assert f.save() and f.saved_id == did
    assert _n(data, "defects") == n0 + 1
    i = _rec(data, "issues", "u1")
    assert i["defectIds"].count(did) == 1 and sum(1 for x in i["logs"] if x["kind"] == "분류") == 1
    assert _rec(data, "defects", did)["issueId"] == "u1"


def test_issue_dialog_refreshes_after_partial_defect_save(env, monkeypatch):
    """불량은 저장됐지만 이슈 연결이 거부된 경우에도 이슈 창을 다시 그림 (saved_any)."""
    db, w = env["db"], env["writer"]
    dlg = UI.IssueDialog(db, _RefuseIssues(w), "u1")
    called = []
    monkeypatch.setattr(dlg, "refresh", lambda: called.append(1))

    def fill(self):
        self._set("type", "누락/결품")
        self.save()
        return self.result()
    monkeypatch.setattr(UD.DefectForm, "exec", fill)
    df = dlg.add_defect()
    assert df.saved_id is None and df.saved_any and called and dlg.changed and not dlg.b_offer.isVisibleTo(dlg)


def test_issue_delete_partial_failure_notice(env):
    """검토 요구 (PR #19): 이슈 삭제가 실패하면 일부(불량 연결 끊기)는 이미 저장됐을 수 있다고 알림."""
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UI.IssueDialog(db, _RefuseIssues(w), "u4")
    assert not dlg.delete() and not dlg.closed_by_delete
    k, title, text = env["boxes"][-1]
    assert k == "critical" and "이슈 규칙에 맞지 않습니다" in text and "일부는 이미 저장됐을 수 있습니다" in text
    assert _rec(data, "issues", "u4") and not _rec(data, "defects", "ue4").get("issueId")      # 실제로 불량 연결만 끊김


def test_issue_log_long_text_not_clipped(env, qapp):
    """기록 팝업의 칸에 긴 글 — 칸이 창 높이에 막혀 아래가 잘리지 않음 (굴림 영역 안에서 다 보임 · 결과 칸은 그 아래)."""
    from PySide6.QtWidgets import QScrollArea
    dlg = UI.IssueDialog(env["db"], env["writer"], "u1")
    dlg.resize(1180, 760)
    dlg.show()
    lw = dlg.logw
    if lw.mode is None:
        lw._act("add")
    lw.e_text.setPlainText("\n".join(f"{i}번째 줄 — 확인 내용" for i in range(30)))
    for _ in range(8):
        qapp.processEvents()
    e = lw.e_text
    sc = next(x for x in lw.findChildren(QScrollArea) if x.widget() is not None and x.widget().isAncestorOf(e))
    body = sc.widget()
    bottom = e.mapTo(body, e.rect().bottomLeft()).y()
    assert e.height() > 360 and bottom <= body.height()                 # 칸 전체가 굴림 내용 안에 있음 (잘리지 않음)
    assert body.height() > sc.viewport().height()                       # 창보다 길면 굴려 봄
    assert lw.e_result.y() > e.geometry().bottom() and lw.e_result.width() == e.width()      # 결과 칸은 내용 칸 아래, 같은 너비
    lw.pop.activateWindow()                                             # 끝 줄에서 쓰면 굴림이 따라 내려감
    e.setFocus()
    c = e.textCursor()
    c.movePosition(c.MoveOperation.End)
    e.setTextCursor(c)
    for _ in range(8):
        qapp.processEvents()
    if e.hasFocus():
        assert sc.verticalScrollBar().value() > 0
    lw._mode(None)                                                      # 팝업을 닫고 창을 닫음
    dlg.close()
