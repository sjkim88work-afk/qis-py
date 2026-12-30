"""NCR 창 화면 시험 (offscreen) — 칸 조작 → 저장(Writer) → 파일 · 메모리, 진행 기록은 바로 저장하고 다른 칸은 창 저장에서만 저장."""
from __future__ import annotations

import json
import sqlite3

from qis.ui.pages import defects as UD
from qis.ui.pages import ncr_form as UF
from qis.ui.pages import ncrs as UN
from test_defect_form_ui import _FakeWriter
from test_ncr_ui import TODAY, env  # noqa: F401  (같은 시험 데이터)


def _rec(data, coll, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll=? AND id=? AND deleted=0", (coll, rid)).fetchone()
    c.close()
    return json.loads(r[0]) if r else None


def _tabs(dlg):
    return [k for i, k in enumerate(UF.TAB_KEYS) if dlg.tabs.isTabVisible(i)]


def test_open_from_list_in_stage_view(env):
    db = env["db"]
    page = UN.NcrPage(db, env["writer"])
    dlg = page.open_form("z1")
    assert dlg.f.mode == "reply" and _tabs(dlg) == ["r", "b", "d"]          # 대책요청 → 협력사 회신 화면
    assert dlg.windowTitle() == "NCR QNCN-2026-101 — 협력사 회신" and dlg.logw is not None
    assert dlg.track.count() == 7 and "D+7 초과" in dlg.track.itemAt(3).widget().text()
    old = [dlg.track.itemAt(i).widget() for i in range(dlg.track.count())]
    dlg.track.itemAt(0).widget().click()                                    # 단계 막대의 '발행' → 발행 정보 화면
    assert dlg.f.mode == "issue" and _tabs(dlg) == ["a", "n", "t", "d"]
    assert all(w.isHidden() and w.parent() is None for w in old)           # 옛 단추는 숨기고 떼어 냄 (지워지기 전 (0,0) 에 보이지 않게)
    assert UN.NcrPage(db, env["writer"]).open_form("없는 번호") is None
    z3 = page.open_form("z3")
    assert z3.f.mode == "verify" and "종결" in z3.banner.text()
    new = page.open_form(None)
    assert new.windowTitle() == "NCR 발행" and _tabs(new) == ["a", "n", "t", "d"] and new.logw.deferred


def test_log_saves_now_but_fields_wait_for_window_save(env):
    """검토 요구: 진행 기록을 저장해도 창에서 고치던 다른 칸은 저장되지 않음 (v6 tlPersist · tl.other)."""
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UF.NcrDialog(db, w, "z1")
    dlg.w["title"].setText("고친 제목")
    dlg.w["title"].textEdited.emit("고친 제목")
    assert dlg.f.values["title"] == "고친 제목" and dlg.f.other and "저장하지 않은" in dlg.dirty.text()
    lw = dlg.logw
    lw._act("add")
    lw.e_text.setPlainText("협력사 방문")
    assert lw.commit()
    saved = _rec(data, "ncrs", "z1")
    assert saved["logs"][-1]["text"] == "협력사 방문" and saved["title"] == "치수 재발"           # 기록만 저장됨
    assert db.by_id("ncrs", "z1")["title"] == "치수 재발" and dlg.f.values["title"] == "고친 제목"
    assert dlg.f.other and "저장하지 않은" in dlg.dirty.text() and dlg.changed
    assert dlg.save()
    saved = _rec(data, "ncrs", "z1")
    assert saved["title"] == "고친 제목" and [x["text"] for x in saved["logs"]][-1] == "협력사 방문" and len(saved["logs"]) == 3


def test_window_save_takes_log_draft_too(env):
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UF.NcrDialog(db, w, "z1")
    dlg.logw._act("add")
    dlg.logw.e_text.setPlainText("쓰던 기록")
    assert dlg.save()
    assert [x["text"] for x in _rec(data, "ncrs", "z1")["logs"]][-1] == "쓰던 기록"


def test_new_ncr_issue_and_links(env):
    db, w, data = env["db"], env["writer"], env["data"]
    page = UN.NcrPage(db, w)
    dlg = UF.NcrDialog(db, w, None, parent=page)
    assert dlg.f.values["issueDate"] == TODAY and dlg.f.values["defectDesc"].startswith("1. 발견 일시")
    dlg.w["supplierId"].setCurrentIndex(dlg.w["supplierId"].findData("s3"))
    dlg.w["supplierId"].activated.emit(0)
    dlg.set("title", "새 NCR")
    dlg.set("reqType", "간이 대책서")
    assert dlg.f.values["dueDate"] and dlg.w["dueDate"].isEnabled()
    did = dlg.cand.itemData(1)
    dlg.cand.setCurrentIndex(1)
    dlg.add_btn.click()
    assert dlg.f.links == [did] and dlg.links.rowCount() == 1
    dlg.set("reqType", "단순 통보")
    assert not dlg.w["dueDate"].isEnabled() and not dlg.w["replyDate"].isVisibleTo(dlg)
    assert dlg.save() and dlg.saved_id
    n = _rec(data, "ncrs", dlg.saved_id)
    assert n["title"] == "새 NCR" and n["no"].startswith("NCR-2612-") and n["defectIds"] == [did] and n["dueDate"] == ""
    assert _rec(data, "defects", did)["ncrId"] == dlg.saved_id and db.by_id("defects", did)["ncrId"] == dlg.saved_id
    assert db.by_id("ncrs", dlg.saved_id)["title"] == "새 NCR"


def test_check_moves_to_tab_and_rejected_save(env):
    db, w = env["db"], env["writer"]
    dlg = UF.NcrDialog(db, w, "z1")
    dlg.set_mode("verify")
    dlg.set("notifyDate", "2026-11-01")
    assert not dlg.save() and env["boxes"][-1][2] == "통보일이 발행일보다 빠릅니다"
    assert dlg.f.mode == "issue" and UF.TAB_KEYS[dlg.tabs.currentIndex()] == "t"
    before = json.dumps(db.by_id("ncrs", "z1"), ensure_ascii=False, sort_keys=True)
    bad = UF.NcrDialog(db, _FakeWriter(ok=False), "z1")
    bad.set("title", "x")
    assert not bad.save() and env["boxes"][-1][0] == "critical"
    assert json.dumps(db.by_id("ncrs", "z1"), ensure_ascii=False, sort_keys=True) == before


def test_unlink_and_readonly(env, monkeypatch):
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UF.NcrDialog(db, w, "z1")
    dlg.unlink("d4")
    assert dlg.f.links == [] and dlg.save()
    # d4 는 n2 의 불량 — 이 NCR 에 묶인 것이 아니므로 불량의 ncrId 는 그대로 (v6: d.ncrId === n.id 일 때만 지움)
    assert _rec(data, "ncrs", "z1")["defectIds"] == [] and db.by_id("defects", "d4")["ncrId"] == "n2"
    ro = UF.NcrDialog(db, None, "z1", readonly_reason="시험")
    assert not ro.b_save.isVisibleTo(ro) and not ro.w["title"].isEnabled() and not ro.save() and "보기 전용" in ro.windowTitle()


def test_issue_from_defect_questions(env):
    db, w, data = env["db"], env["writer"], env["data"]
    asked = []
    # d4 는 이미 z1 · n2 에 연결 — 연결 안 된 불량 하나를 새로 씀
    db.put("defects", {**db.by_id("defects", "d4"), "id": "y9", "ncrId": "", "date": "2026-12-14"})
    dlg = UF.issue_from_defect(None, db, w, "y9", ask=lambda t, b, ok, alt: asked.append((t, ok, alt)) or "alt")
    assert asked and asked[0][0] == "같은 품번 · 협력사에 진행 중인 NCR이 있습니다" and asked[0][2]
    assert dlg.f.nid is None and dlg.f.links == ["y9"] and dlg.f.values["title"].startswith(db.by_id("defects", "y9")["type"])
    asked.clear()
    dlg2 = UF.issue_from_defect(None, db, w, "y9", ask=lambda t, b, ok, alt: asked.append(t) or True)
    assert len(asked) == 1 and dlg2.f.nid in ("z1", "n2") and "y9" in dlg2.f.links and dlg2.f.mode == "issue"
    assert UF.issue_from_defect(None, db, w, "y9", ask=lambda *a: False) is None
    assert dlg2.save() and _rec(data, "defects", "y9")["ncrId"] == dlg2.f.nid


def test_defect_list_ncr_actions(env):
    db, w = env["db"], env["writer"]
    page = UD.DefectsPage(db, w)
    from PySide6.QtGui import QAction
    seen = []
    page.open_ncr = lambda nid: seen.append(("ncr", nid))
    page.new_ncr = lambda did: seen.append(("new", did))
    for target in (("ncr", "z1"), ("ncr_new", "d1")):
        a = QAction("x", page)
        page._bind(a, target)
        assert a.isEnabled() and "준비 중" not in a.text()
        a.trigger()
    assert seen == [("ncr", "z1"), ("new", "d1")]


def test_table_edits_mark_unsaved_and_save(env):
    db, w, data = env["db"], env["writer"], env["data"]
    dlg = UF.NcrDialog(db, w, "z1", mode="issue")
    assert not dlg.f.other and dlg.dirty.text() == ""
    dlg.stock.set_cell(0, "stocked", "76,000EA")
    assert dlg.f.other and "저장하지 않은" in dlg.dirty.text()
    dlg.lots.set_cell(0, "lot", "L-1")
    dlg.contain.set_cell(0, "target", "500")
    assert dlg.save()
    n = _rec(data, "ncrs", "z1")
    assert n["stock"][0]["stocked"] == "76,000EA" and n["vlots"][0]["lot"] == "L-1" and n["contain"][0]["target"] == "500"


class _Count:
    """Writer 를 감싸 저장 횟수를 셈."""

    def __init__(self, w, renumber: str = ""):
        self.w, self.calls, self.renumber = w, 0, renumber

    def sync(self, changes):
        self.calls += 1
        if self.renumber:
            changes = [{**c, "data": {**c["data"], "no": self.renumber}} if c["coll"] == "ncrs" and c["data"] else c for c in changes]
        r = self.w.sync(changes)
        if self.renumber:
            for c, x in zip(changes, r["results"]):
                if c["coll"] == "ncrs":
                    x["data"] = c["data"]
        return r


def test_log_draft_saved_with_window_in_one_save(env):
    db, data = env["db"], env["data"]
    w = _Count(env["writer"])
    dlg = UF.NcrDialog(db, w, "z1")
    dlg.set("title", "고친 제목")
    dlg.logw._act("add")
    dlg.logw.e_text.setPlainText("쓰던 기록")
    assert dlg.save() and w.calls == 1                                          # 기록 + 칸을 한 번에 (v6 과 같음)
    n = _rec(data, "ncrs", "z1")
    assert n["title"] == "고친 제목" and n["logs"][-1]["text"] == "쓰던 기록"


def test_log_draft_with_check_failure_writes_nothing(env):
    db, data = env["db"], env["data"]
    w = _Count(env["writer"])
    before = _rec(data, "ncrs", "z1")
    dlg = UF.NcrDialog(db, w, "z1")
    dlg.logw._act("add")
    dlg.logw.e_text.setPlainText("쓰던 기록")
    dlg.set("issueDate", "")
    assert not dlg.save() and w.calls == 0 and env["boxes"][-1][2] == "발행일을 입력하세요"
    dlg.reject()
    assert _rec(data, "ncrs", "z1") == before and len(db.by_id("ncrs", "z1")["logs"]) == 2
    dlg2 = UF.NcrDialog(db, w, "z1")                                            # 기록의 날짜가 내일이면 기록 탭으로 · 저장 안 함
    dlg2.logw._act("add")
    dlg2.logw.e_text.setPlainText("내일 기록")
    dlg2.logw.e_date.set_iso("2026-12-16")
    assert not dlg2.save() and w.calls == 0 and UF.TAB_KEYS[dlg2.tabs.currentIndex()] == "d"


def test_new_ncr_logs_wait_for_issue(env):
    db, data = env["db"], env["data"]
    w = _Count(env["writer"])
    dlg = UF.NcrDialog(db, w, None)
    lw = dlg.logw
    assert lw.deferred and lw.mode is None and not dlg.f.other
    lw._act("add")
    dlg.f.values["basis"] = "기타"                                                # 연결된 불량 없이 발행
    lw.e_text.setPlainText("현장 확인")
    assert lw.commit() and w.calls == 0 and dlg.f.other                          # 저장하지 않고 창에 둠
    assert [x["text"] for x in dlg.f.book.own] == ["현장 확인"] and any(x.get("text") == "현장 확인" for x in lw.rows)
    lw._act("add")
    lw.e_text.setPlainText("두번째")
    dlg.set("supplierId", "s3")
    assert dlg.save() and w.calls == 1
    assert [x["text"] for x in _rec(data, "ncrs", dlg.saved_id)["logs"]] == ["현장 확인", "두번째"]


def test_renumbered_ncr_notice_shows_saved_number(env):
    db = env["db"]
    seen = []
    w = _Count(env["writer"], renumber="NCR-9999-001")
    dlg = UF.NcrDialog(db, w, None, notify=seen.append)
    dlg.set("supplierId", "s3")
    dlg.set("basis", "기타")
    assert dlg.save()
    assert db.by_id("ncrs", dlg.saved_id)["no"] == "NCR-9999-001"
    assert seen[-1].startswith("NCR-9999-001 저장됨") and "NCR-9999-001(으)로 정해졌습니다" in seen[-1]


def test_empty_ncr_is_blocked(env):
    """협력사 · 연결된 불량 없이 발행하지 않음. 공정 감사 등 다른 근거는 불량 없이 발행."""
    db, w = env["db"], _Count(env["writer"])
    dlg = UF.NcrDialog(db, w, None)
    assert not dlg.save() and w.calls == 0
    msg = env["boxes"][-1][2]
    assert "· 협력사" in msg and "· 연결된 불량" in msg
    dlg.set("supplierId", "s3")
    assert not dlg.save() and "협력사" not in env["boxes"][-1][2]
    dlg.set("basis", "공정 감사")
    assert dlg.save() and w.calls == 1
    # 있던 NCR: 협력사를 새로 비우면 막음
    e = UF.NcrDialog(db, w, dlg.saved_id)
    e.set("supplierId", "")
    assert not e.save() and w.calls == 1


def test_window_delete_rework_rca(env):
    db, w, data = env["db"], env["writer"], env["data"]
    asked = []
    # 검증 무효 NCR 을 하나 만들어 둠
    n = {**db.by_id("ncrs", "z3"), "id": "z9", "no": "QNCN-2026-109", "verifyResult": "무효(재발)", "verifyDate": "2026-12-05"}
    assert w.save("ncrs", "z9", n)["ok"]
    db.put("ncrs", n)
    dlg = UF.NcrDialog(db, w, "z9")
    assert dlg.f.mode == "verify" and dlg.rework_box.isVisibleTo(dlg) and not dlg.b_del.isVisibleTo(dlg)
    dlg.actions.ask = lambda t, b, ok, alt="": asked.append(t) or True
    assert dlg.rework() and dlg.reopen == "reply" and asked[-1] == "QNCN-2026-109 재대책을 요청할까요?"
    r = _rec(data, "ncrs", "z9")
    assert r["replyDate"] == "" and r["requestDate"] == TODAY and r["verifyHist"][0]["result"] == "무효(재발)"
    again = UF.NcrDialog(db, w, "z9", mode="issue")
    again.actions.ask = lambda *a: True
    assert again.b_del.isVisibleTo(again) and again.rca() == "none" and "연결된 불량이 없는" in env["boxes"][-1][2]
    assert again.delete() and _rec(data, "ncrs", "z9") is None and db.by_id("ncrs", "z9") is None
    z1 = UF.NcrDialog(db, w, "z1")
    from qis.ui.pages import issue_form as UIF
    UIF.UI_ASK["confirm"] = lambda t, b: asked.append(t) and False          # 새 RCA 물음에서 취소 (6단계-가4)
    try:
        assert z1.rca() == "new" and asked[-1].endswith("RCA를 요청할까요?") and z1.b_rca.text() == "RCA 요청"
    finally:
        UIF.UI_ASK.clear()
    assert not db.by_id("ncrs", "z1").get("caseId")


def test_party_only_log_draft_is_dropped_and_window_saved(env):
    """검토 후속 (PR #14): v6 saveNcr 은 진행 기록의 내용이 있을 때만 기록을 함께 저장 — 상대방 · 결과만이면 기록은 버리고 창은 저장."""
    db, data = env["db"], env["data"]
    dlg = UF.NcrDialog(db, env["writer"], "z1")
    dlg.set("title", "고친 제목")
    dlg.logw._act("add")
    dlg.logw.e_party.setText("박품질 과장")
    dlg.logw.e_result.setPlainText("회신 약속")
    assert dlg.save()
    n = _rec(data, "ncrs", "z1")
    assert n["title"] == "고친 제목" and len(n["logs"]) == 2 and not any(x.get("party") == "박품질 과장" for x in n["logs"])


def test_leave_asks_for_log_draft_and_log_edit(env, monkeypatch):
    """검토 후속 (PR #14): 재대책 요청 전 '저장하지 않은 변경' 물음 — v6 mfDirty 처럼 쓰던 기록 · 고치는 중인 기록도 셈."""
    from PySide6.QtWidgets import QMessageBox
    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(a[1]) or QMessageBox.No))
    dlg = UF.NcrDialog(env["db"], env["writer"], "z1")
    assert dlg._leave_ok() and asked == []
    dlg.logw._act("add")
    dlg.logw.e_result.setPlainText("결과만")                                    # 쓰던 기록 (tlDraftHas: 내용 · 결과 · 상대방)
    assert not dlg._leave_ok() and asked == ["저장하지 않은 변경이 있습니다"]
    dlg.logw.e_result.setPlainText("")
    assert dlg._leave_ok()
    dlg.logw.table.selectRow(0)
    dlg.logw._act("edit")                                                       # 저장한 기록을 고치는 중 (tl.edit)
    assert dlg.logw.editing() and not dlg._leave_ok() and len(asked) == 2


def test_eval_input_saved_with_window(env):
    """3단계-다2: 협력사 회신 화면의 대책서 평가 — 단추로 점수 · 의견 · 종합 의견, 창 저장에서 함께 저장 (점수 · 판정 · 타당성)."""
    db, data = env["db"], env["data"]
    z = {**db.by_id("ncrs", "z1"), "replyDate": "2026-12-08"}                  # 기한(12-08) 안 회신
    assert env["writer"].save("ncrs", "z1", z)["ok"]
    db.put("ncrs", z)
    dlg = UF.NcrDialog(db, env["writer"], "z1")
    assert dlg.f.mode == "reply"
    eb = dlg.evalbox
    assert "start" in eb.w and not dlg.f.other
    eb.w["start"].click()
    assert dlg.f.other and "저장하지 않은" in dlg.dirty.text()
    assert eb.w["rows"][7]["btns"][2].isChecked()                               # D8 기한 준수 미리 채움
    for i in range(7):
        eb.w["rows"][i]["btns"][2 if i != 3 else 1].click()
    eb.w["rows"][3]["cm"].setText("유출원인 보완")
    eb.w["rows"][3]["cm"].textEdited.emit("유출원인 보완")
    eb.w["note"].textEdited.emit("D4 보완")
    assert eb.w["tabs"][0].text() == "1차 · 88점 승인" and "88" in eb.w["total"].text()
    assert dlg.save()
    n = _rec(data, "ncrs", "z1")
    e = n["evals"][0]
    assert e["sc"]["d4"] == 0.5 and e["cm"]["d4"] == "유출원인 보완" and e["note"] == "D4 보완" and e["by"] == "홍길동"
    assert e["score"] == 88 and e["verdict"] == "승인" and n["evalScore"] == 88 and n["validity"] == "적정"


def test_eval_note_typing_keeps_scroll(env, qapp):
    """사용자 의견 (2026-12-27): 종합 의견에 글을 쓰면 굴림이 위로 올라가 쓰던 칸이 안 보임 — 글자마다 단계 막대를 다시 만들던 것."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    dlg = UF.NcrDialog(env["db"], env["writer"], "z1", mode="reply")
    dlg.show()
    dlg.resize(1040, 600)
    dlg.evalbox.w["start"].click()
    sc, note = dlg.tabs.currentWidget(), dlg.evalbox.w["note"]
    bar = sc.verticalScrollBar()
    seen = []                                                                   # 연 직후의 배치 (긴 글 칸 높이) 가 끝날 때까지
    while len(seen) < 50 and (len(seen) < 5 or len(set(seen[-4:])) > 1):
        QTest.qWait(100)
        seen.append(bar.maximum())
    bar.setValue(bar.maximum())
    top, steps = bar.value(), [dlg.track.itemAt(i).widget() for i in range(dlg.track.count())]
    assert top > 0
    QTest.mouseClick(note, Qt.LeftButton)
    for ch in "abc":
        QTest.keyClicks(note, ch)
        QTest.qWait(50)
        assert bar.value() == top
    y = note.mapTo(sc.viewport(), QPoint(0, 0)).y()
    assert note.text() == "abc" and 0 <= y and y + note.height() <= sc.viewport().height()
    assert [dlg.track.itemAt(i).widget() for i in range(dlg.track.count())] == steps      # 보이는 것이 같으면 막대를 그대로 둠
    on = next(b for b in steps if b.isChecked())
    on.click()                                                                  # 지금 화면의 단계를 다시 눌러도 켜진 채
    assert any(dlg.track.itemAt(i).widget().isChecked() for i in range(dlg.track.count()))
    dlg.hide()


def test_eval_delete_asks_and_readonly(env):
    db = env["db"]
    asked = []
    dlg = UF.NcrDialog(db, env["writer"], "z1", mode="reply")
    eb = dlg.evalbox
    eb.ask = lambda t: asked.append(t) or False
    eb.w["start"].click()
    eb.w["resub"].click()
    assert len(dlg.f.evals) == 2 and [b.text() for b in eb.w["tabs"]] == ["1차 · 작성중", "2차 · 작성중"]
    assert not eb.delete() and asked == ["2차 평가를 삭제할까요?"] and len(dlg.f.evals) == 2
    eb.ask = lambda t: True
    eb.w["del"].click()
    assert len(dlg.f.evals) == 1
    eb.w["tabs"][0].click()
    z2 = UF.NcrDialog(db, env["writer"], "z2")                                  # 단순 통보 — 평가 대상 아님
    assert "start" not in z2.evalbox.w
    ro = UF.NcrDialog(db, None, "z1", readonly_reason="시험", mode="reply")
    assert not ro.evalbox.w["start"].isEnabled()


def test_print_notice_and_8d_to_pdf(env, tmp_path, monkeypatch):
    """3단계-다3: '저장 후 통보서 출력' · '8D 출력' — 저장 뒤 v6 과 같은 HTML 을 PDF 파일로 (저장할 곳은 물음, 기본 이름은 v6 과 같게)."""
    from qis.ui.pages import ncr_print as UP
    from qis.ui.report_pdf import pdf_info
    asked = []
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: asked.append(default.name) or str(tmp_path / default.name.replace(".pdf", "")))
    monkeypatch.setattr(UP, "ask_open", lambda parent, path: asked.append("열기?") and False)
    db, data = env["db"], env["data"]
    db.data_dir = data
    dlg = UF.NcrDialog(db, env["writer"], "z1", mode="issue")
    assert dlg.b_notice.isVisibleTo(dlg) and dlg.b_notice.text() == "저장 후 통보서 출력" and not dlg.b_8d.isVisibleTo(dlg)
    dlg.set("title", "출력 전 고친 제목")
    p = dlg.print_notice()
    assert asked[:2] == ["NCR_QNCN-2026-101.pdf", "열기?"] and p.endswith(".pdf")
    assert _rec(data, "ncrs", "z1")["title"] == "출력 전 고친 제목"                        # 먼저 저장
    i = pdf_info(p)
    assert i["pages"] == 1 and "출력 전 고친 제목" in i["text"]
    v = UF.NcrDialog(db, env["writer"], "z3")
    assert v.f.mode == "verify" and v.b_8d.isVisibleTo(v) and not v.b_notice.isVisibleTo(v)
    p2 = v.print_8d()
    assert asked[-2] == "8D_QNCN-2026-103.pdf" and "8D Report — QNCN-2026-103" in pdf_info(p2)["text"]
    monkeypatch.setattr(UP, "ask_path", lambda parent, default: "")                    # 저장할 곳을 고르지 않으면 아무것도 안 함
    assert UF.NcrDialog(db, env["writer"], "z3").print_8d() == ""
    ro = UF.NcrDialog(db, None, "z1", readonly_reason="시험", mode="issue")
    assert ro.b_notice.text() == "통보서 출력" and ro.b_notice.isVisibleTo(ro)


def test_print_buttons_blocked_while_printing(env, tmp_path, monkeypatch):
    """검토 후속 (PR #17): PDF 를 만드는 동안 출력 단추를 막고, 그 사이 다시 눌러도 두 번째 출력은 하지 않음."""
    from qis.ui.pages import ncr_print as UP
    db, data = env["db"], env["data"]
    db.data_dir = data
    v = UF.NcrDialog(db, env["writer"], "z3")
    seen = []

    def ask(parent, default):
        seen.append((v.b_8d.isEnabled(), v.b_notice.isEnabled(), UP.busy(), v.print_8d(),
                     UP.save_pdf(v, db, "notice", "z3")))
        return str(tmp_path / default.name)
    monkeypatch.setattr(UP, "ask_path", ask)
    monkeypatch.setattr(UP, "ask_open", lambda parent, path: False)
    assert v.b_8d.isEnabled() and v.print_8d().endswith(".pdf")
    assert seen == [(False, False, True, "", "")]                      # 막힘 · 그 사이의 출력은 안 함
    assert v.b_8d.isEnabled() and not UP.busy()                        # 끝나면 되돌림
    assert len(list(tmp_path.glob("*.pdf"))) == 1


def test_rca_button_opens_linked_case(env, monkeypatch):
    """이미 RCA 에 연결된 NCR 의 'RCA' 단추 → RCA 건 창 (6단계-가2a, v6 czFromNcr → czOpenCase)."""
    from qis.ui.pages import rca_case as URC
    db, w = env["db"], env["writer"]
    c = {"id": "zc1", "CaseNo": "RCA-Z1", "Title": "시험", "Stage": "접수", "Status": "진행중", "NcrId": "z1"}
    assert w.save("cases", "zc1", c)["ok"]
    db.put("cases", c)
    n = {**db.by_id("ncrs", "z1"), "caseId": "zc1"}
    assert w.save("ncrs", "z1", n)["ok"]
    db.put("ncrs", n)
    seen = []
    monkeypatch.setattr(URC.CaseDialog, "exec", lambda self: seen.append(self.cid) or self.result())
    dlg = UF.NcrDialog(db, w, "z1")
    assert dlg.rca() == "open" and seen == ["zc1"]


def test_link_picker_says_count_or_none(env):
    """고를 불량이 없으면 목록이 '없음' 이라고 알리고 잠김, 고르지 않고 '추가' 를 누르면 안내 (고장처럼 보이지 않게)."""
    db, w = env["db"], env["writer"]
    said = []
    dlg = UF.NcrDialog(db, w, "z2", notify=said.append)
    dlg.set_mode("issue", "a")
    n = dlg.cand.count() - 1
    assert n >= 1 and f"{n}건" in dlg.cand.itemText(0) and dlg.add_btn.isEnabled()
    dlg.cand.setCurrentIndex(0)
    dlg.add_btn.click()
    assert dlg.f.links == [] and "먼저 고른" in said[-1]
    dlg.cand.hidePopup()
    for _ in range(n):
        dlg.cand.setCurrentIndex(1)
        dlg.add_btn.click()
    assert len(dlg.f.links) == n and "저장" in said[-1]
    assert dlg.cand.count() == 1 and "연결할 불량 없음" in dlg.cand.itemText(0)
    assert not dlg.cand.isEnabled() and not dlg.add_btn.isEnabled()
