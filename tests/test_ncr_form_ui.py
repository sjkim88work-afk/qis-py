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
    r = c.execute("SELECT data FROM records WHERE coll=? AND id=?", (coll, rid)).fetchone()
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
    dlg.track.itemAt(0).widget().click()                                    # 단계 막대의 '발행' → 발행 정보 화면
    assert dlg.f.mode == "issue" and _tabs(dlg) == ["a", "n", "t", "d"]
    assert UN.NcrPage(db, env["writer"]).open_form("없는 번호") is None
    z3 = page.open_form("z3")
    assert z3.f.mode == "verify" and "종결" in z3.banner.text()
    new = page.open_form(None)
    assert new.windowTitle() == "NCR 발행" and _tabs(new) == ["a", "n", "t"] and new.logw is None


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
