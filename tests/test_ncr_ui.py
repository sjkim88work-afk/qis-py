"""NCR 목록 화면 · NCR 진행 기록 창 화면 시험 (offscreen) — 목록의 거르기 · 칸 · 상세, 기록의 조작 → 저장(Writer) → 파일 · 메모리 · 목록."""
from __future__ import annotations

import json
import sqlite3

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.domain import ncr_list as N
from qis.paths import db_path
from qis.ui.pages import logbook as UL
from qis.ui.pages import ncrs as UN
from qis.write import Writer
from test_defect_form_ui import _FakeWriter
from test_write_golden import base_db

TODAY = "2026-12-15"


def _lg(i, date, text, **kw):
    return {"id": i, "date": date, "time": "", "band": "", "kind": "협력사 연락", "party": "", "method": "", "text": text, "result": "",
            "photos": [], "by": "홍길동", "at": date + "T03:00:00.000Z", **kw}


NCRS = [
    {"id": "z1", "no": "QNCN-2026-101", "issueDate": "2026-12-01", "supplierId": "s3", "partNo": "QP-10299", "partName": "SPRING CLIP",
     "title": "치수 재발", "reqType": "8D 보고서", "owner": "홍길동", "defectIds": ["d4"], "notifyDate": "2026-12-01", "notifyMethod": "메일",
     "requestDate": "2026-12-02", "dueDate": "2026-12-08", "repeatOf": "QNCN-2026-001", "basis": "불량",
     "logs": [_lg("a", "2026-12-09", "독촉 1", nudge=True), _lg("b", "2026-12-09", "회의", band="오후")]},
    {"id": "z2", "no": "QNCN-2026-102", "issueDate": "2026-12-14", "supplierId": "s3", "title": "통보만", "reqType": "단순 통보",
     "owner": "김검사", "defectIds": [], "notifyDate": ""},          # 통보일 열쇠가 없으면 읽을 때 발행일로 채워짐 (v6 migrate)
    {"id": "z3", "no": "QNCN-2026-103", "issueDate": "2026-11-01", "supplierId": "s3", "title": "끝난 건", "reqType": "간이 대책서",
     "owner": "홍길동", "defectIds": [], "notifyDate": "2026-11-01", "requestDate": "2026-11-01", "dueDate": "2026-11-08",
     "replyDate": "2026-11-10", "validity": "적정", "approvedDate": "2026-11-11", "verifyDue": "2026-12-01", "verifyDate": "2026-12-01",
     "verifyResult": "유효"},
]


@pytest.fixture()
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    w = Writer(data, today=TODAY)
    for n in NCRS:
        assert w.save("ncrs", n["id"], n)["ok"]
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    yield {"data": data, "db": db, "writer": w, "boxes": boxes, "store": store}
    w.close()
    store.close()


def _rec(data, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll='ncrs' AND id=?", (rid,)).fetchone()
    c.close()
    return json.loads(r[0])


def _ids(page):
    return [page.proxy.index(r, 0).data(UN.ID_ROLE) for r in range(page.proxy.rowCount())]


def _row(page, nid):
    return _ids(page).index(nid)


def test_list_filters_and_count(env):
    db = env["db"]
    page = UN.NcrPage(db, env["writer"])
    total = len(db.ncrs)
    assert page.status.currentData() == "open" and "z3" not in _ids(page) and {"z1", "z2"} <= set(_ids(page))
    assert _ids(page) == [n["id"] for n in N.filter_ncrs(db, N.NcrFilter())]              # 규칙의 순서 그대로
    assert page.count.text() == f"{len(_ids(page))}/{total}건"
    page.status.setCurrentIndex(page.status.findData(""))
    assert len(_ids(page)) == total and page.count.text() == f"{total}/{total}건"
    page.status.setCurrentIndex(page.status.findData("종결"))
    assert "z3" in _ids(page) and "z1" not in _ids(page)
    page.status.setCurrentIndex(page.status.findData("replyLate"))
    assert "z1" in _ids(page) and "z2" not in _ids(page)
    page.status.setCurrentIndex(page.status.findData(""))
    page.typ.setCurrentIndex(page.typ.findData("단순 통보"))
    assert "z2" in _ids(page) and "z1" not in _ids(page)
    page.typ.setCurrentIndex(0)
    page.q.setText("치수 재발")
    page.refresh()
    assert _ids(page) == ["z1"]
    page.q.setText("")
    page.d_from.setDate(page.d_from.date().fromString("2026-12-10", "yyyy-MM-dd"))
    assert "z2" in _ids(page) and "z1" not in _ids(page)


def test_list_cells_show_rules(env):
    db = env["db"]
    page = UN.NcrPage(db, env["writer"])
    page.status.setCurrentIndex(page.status.findData(""))
    r = _row(page, "z1")
    cell = lambda c, role=UN.HTML_ROLE: page.proxy.index(r, c).data(role)  # noqa: E731
    assert "QNCN-2026-101" in cell(UN.C_NO) and "재발" in cell(UN.C_TITLE) and "8D 보고서" in cell(UN.C_TITLE)
    assert "대책요청" in cell(UN.C_ST) and "기록 2" in cell(UN.C_ST) and "●" in cell(UN.C_ST) and "○" in cell(UN.C_ST)
    assert "2026-12-08" in cell(UN.C_DUE) and "D+7" in cell(UN.C_DUE) and "독촉 1회" in cell(UN.C_REPLY) and "메일" in cell(UN.C_NOTIFY)
    assert cell(UN.C_NO, Qt.BackgroundRole) == UN.LATE_BG and "대책서 회신: 기한 12-08" in cell(UN.C_ST, Qt.ToolTipRole)
    r3 = _row(page, "z3")
    assert page.proxy.index(r3, UN.C_NO).data(Qt.BackgroundRole) is None
    assert "지연접수" in page.proxy.index(r3, UN.C_REPLY).data(UN.HTML_ROLE)
    r2 = _row(page, "z2")
    assert "미통보" in page.proxy.index(r2, UN.C_NOTIFY).data(UN.HTML_ROLE) and "기록 +" in page.proxy.index(r2, UN.C_ST).data(UN.HTML_ROLE)
    # 칸 머리를 누르면 정렬 — 연결 불량은 숫자
    assert cell(UN.C_LINKS, UN.SORT_ROLE) == 1 and cell(UN.C_NO, UN.SORT_ROLE) == "QNCN-2026-101"
    page.table.sortByColumn(UN.C_LINKS, Qt.DescendingOrder)
    assert page.proxy.index(0, UN.C_LINKS).data(UN.SORT_ROLE) >= page.proxy.index(page.proxy.rowCount() - 1, UN.C_LINKS).data(UN.SORT_ROLE)


def test_double_click_opens_window_status_cell_opens_log(env):
    db = env["db"]
    page = UN.NcrPage(db, env["writer"])
    seen, opened = [], []
    page.open_log = lambda nid: seen.append(nid)
    page.open_form = lambda nid, mode=None: opened.append(nid)
    page.status.setCurrentIndex(page.status.findData(""))
    r = _row(page, "z1")
    page.table.doubleClicked.emit(page.proxy.index(r, UN.C_NO))
    page._clicked(page.proxy.index(r, UN.C_NO))
    assert opened == ["z1"] and seen == []
    page._clicked(page.proxy.index(r, UN.C_ST))
    assert seen == ["z1"]
    page.add_btn.click()
    assert opened == ["z1", None]


def test_ncr_log_add_edit_move_void_delete(env):
    db, w = env["db"], env["writer"]
    page = UN.NcrPage(db, w)
    dlg = UL.LogDialog(db, w, "z1", kind="ncr")
    assert dlg.windowTitle().startswith("NCR 진행 기록 — QNCN-2026-101") and "대책요청" in dlg.head.text()
    assert [x.get("text") for x in dlg.rows if not x.get("auto") and not x.get("ro")] == ["독촉 1", "회의"]   # 같은 날: 시각 없는 기록이 위
    assert any(x.get("auto") for x in dlg.rows)                    # NCR 발행 · 통보 등 자동 기록이 함께 보임
    dlg._act("add")
    assert not dlg.commit() and env["boxes"][-1][2] == "실행 내용을 입력하세요"
    dlg._act("add")
    dlg.e_text.setPlainText(" 대책서 초안 접수 ")
    assert dlg.commit()
    saved = _rec(env["data"], "z1")
    assert saved["logs"][-1]["text"] == "대책서 초안 접수" and saved["logs"][-1]["date"] == TODAY and saved["dueDate"] == "2026-12-08"
    assert len(db.by_id("ncrs", "z1")["logs"]) == 3 and dlg.changed
    # 수정 (이력) · 순서 · 취소 · 삭제
    dlg.select_own(0)
    dlg._act("edit")
    dlg.e_text.setPlainText("독촉 1 (전화)")
    dlg.e_reason.setText("방법 추가")
    assert dlg.commit()
    a = _rec(env["data"], "z1")["logs"][0]
    assert a["text"] == "독촉 1 (전화)" and a["hist"][0]["text"] == "독촉 1" and a.get("nudge") is True
    dlg.select_own(0)
    up, down = dlg.btn["up"].isEnabled(), dlg.btn["down"].isEnabled()
    assert up != down
    dlg._act("up" if up else "down")
    assert sorted(l.get("ord") for l in _rec(env["data"], "z1")["logs"][:2]) == [0, 1]
    dlg.select_own(1)
    dlg._act("void")
    dlg.e_reason.setText("잘못 씀")
    assert dlg.commit() and _rec(env["data"], "z1")["logs"][1]["void"]["reason"] == "잘못 씀"
    dlg.select_own(1)
    dlg._act("del")
    assert [l["id"] for l in _rec(env["data"], "z1")["logs"]][0] == "a" and len(db.by_id("ncrs", "z1")["logs"]) == 2
    # 목록에서 열면 닫은 뒤 목록을 다시 그림
    page.status.setCurrentIndex(page.status.findData(""))
    d2 = page.open_log("z2")
    assert d2.mode == ("add",)                                     # 기록이 없으면 쓰는 칸이 열려 있음
    d2.e_text.setPlainText("통보 예정 확인")
    assert d2.commit()
    page.refresh()
    assert "기록 1" in page.proxy.index(_row(page, "z2"), UN.C_ST).data(UN.HTML_ROLE)
    assert page.status_msg.text() == "기록을 저장했습니다"


def test_ncr_log_readonly_and_rejected(env):
    db = env["db"]
    ro = UL.LogDialog(db, None, "z1", readonly_reason="시험", kind="ncr")
    assert not ro.btn["add"].isVisible() and not ro.form.isVisibleTo(ro) and not ro.commit()
    dlg = UL.LogDialog(db, _FakeWriter(ok=False), "z1", kind="ncr")
    dlg._act("add")
    dlg.e_text.setPlainText("저장 안 됨")
    assert not dlg.commit() and env["boxes"][-1][0] == "critical"
    assert len(db.by_id("ncrs", "z1")["logs"]) == 2 and len(dlg.book.own) == 2 and not dlg.changed
    page = UN.NcrPage(db, None, "시험")
    assert page.open_log("없는 번호") is None and page.open_log("z1").ro


def test_main_window_has_ncr_page(env):
    from qis.ui.main_window import MainWindow
    w = MainWindow(env["store"], env["writer"])
    w.go("ncr")
    pg = w.stack.currentWidget()
    assert isinstance(pg, UN.NcrPage) and pg.db is w.db and pg.proxy.rowCount() > 0


def test_list_quick_actions(env):
    db, w, data = env["db"], env["writer"], env["data"]
    page = UN.NcrPage(db, w)
    asked = []
    page.actions.ask = lambda t, b, ok, alt="": asked.append(t) or True
    page.status.setCurrentIndex(page.status.findData(""))
    r2 = _row(page, "z2")
    assert "통보 완료" in page.buttons("z2")
    page._clicked(page.proxy.index(r2, UN.C_NOTIFY))
    assert asked[-1] == "협력사에 통보했나요?" and _rec(data, "z2")["notifyDate"] == TODAY
    assert "통보 완료" in page.status_msg.text() and "통보 완료" not in page.buttons("z2")
    # 독촉 기록 (회신 전)
    assert "독촉 기록" in [x[0] for x in page.menu_items("z1")]
    assert not page.actions.nudge("z1", {"text": "  "}) and env["boxes"][-1][2] == "내용을 입력하세요"
    assert page.actions.nudge("z1", {"text": "회신 요청 통화"})
    lg = _rec(data, "z1")["logs"][-1]
    assert lg["nudge"] is True and lg["text"] == "회신 요청 통화" and lg["method"] == "전화"
    # 회신 접수 (대책요청) — 회신 화면 열기를 고르면 저장 없이 창
    opened = []
    page.open_form = lambda nid, mode=None: opened.append((nid, mode))
    page.actions.open_form = page.open_form
    page.actions.ask = lambda t, b, ok, alt="": asked.append(t) or "alt"
    page._clicked(page.proxy.index(_row(page, "z1"), UN.C_REPLY))
    assert opened == [("z1", "reply")] and not _rec(data, "z1").get("replyDate")
    page.actions.ask = lambda t, b, ok, alt="": asked.append(t) or True
    page._clicked(page.proxy.index(_row(page, "z1"), UN.C_REPLY))
    assert asked[-1] == f"QNCN-2026-101 대책서 회신을 오늘({TODAY}) 접수할까요?" and _rec(data, "z1")["replyDate"] == TODAY
    assert page.offer_btn.isVisibleTo(page) and page.offer_btn.text() == "지금 평가하기"      # v6 offerAction
    page.offer_btn.click()
    assert opened[-1] == ("z1", "reply") and not page.offer_btn.isVisibleTo(page)
    page.offer("지금 평가하기", lambda: opened.append("앞 NCR"))               # 검토 후속: 다른 빠른 처리를 하면 앞 NCR 의 단추는 숨김
    page.actions.ask = lambda t, b, ok, alt="": False
    page.actions.notify_done("z2")
    assert not page.offer_btn.isVisibleTo(page) and page._offer_fn is None
    page.actions.ask = lambda t, b, ok, alt="": asked.append(t) or True
    # 차림표 · 독촉 기록
    labels = [x[0] for x in page.menu_items("z1")]
    assert "독촉 기록" not in labels and labels[-1] == "진행 기록"
    assert "독촉 기록" not in [x[0] for x in page.menu_items("z2")]             # 단순 통보는 회신이 없음
    # 독촉 기록은 v6 대시보드처럼 회신 지연 건에만 (기한 전이면 없음)
    z4 = {**NCRS[0], "id": "z4", "no": "QNCN-2026-104", "dueDate": "2026-12-20", "logs": []}
    assert w.save("ncrs", "z4", z4)["ok"]
    db.put("ncrs", z4)
    assert "독촉 기록" not in [x[0] for x in page.menu_items("z4")]
    ro = UN.NcrPage(db, None, "시험")
    assert all(x.startswith("열기") or x == "진행 기록" for x, _ in ro.menu_items("z2")) and not ro.actions.notify_done("z2")
