"""비용 · 구상 창과 진행 기록 창 화면 시험 (offscreen) — 창의 조작 → 저장(Writer) → 파일 · 메모리 · 목록."""
from __future__ import annotations

import json
import sqlite3

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox

from qis.db import Store
from qis.domain import Db
from qis.paths import db_path
from qis.ui.pages import cost as UC
from qis.ui.pages import defects as UD
from qis.ui.pages import logbook as UL
from qis.write import Writer
from test_defect_form_ui import _FakeWriter
from test_write_golden import base_db

TODAY = "2026-12-15"
EXTRA = [
    {"id": "y1", "date": "2026-12-01", "source": "공정", "partNo": "QP-10299", "type": "치수", "qty": 10, "resp": "협력사",
     "supplierId": "s3", "disposition": "선별", "photos": []},
    {"id": "y2", "date": "2026-12-02", "source": "공정", "type": "치수", "qty": 3, "resp": "사내", "disposition": "선별", "photos": [],
     "logs": [{"id": "a", "date": "2026-12-05", "time": "09:30", "band": "", "kind": "조사", "party": "", "method": "", "text": "첫째",
               "result": "", "photos": [], "by": "홍길동", "at": "2026-12-05T01:00:00.000Z"},
              {"id": "b", "date": "2026-12-05", "time": "", "band": "오후", "kind": "조치 실시", "party": "", "method": "", "text": "둘째",
               "result": "", "photos": [], "by": "홍길동", "at": "2026-12-05T07:00:00.000Z"}]},
]


@pytest.fixture()
def env(tmp_path, qapp, monkeypatch):
    data = tmp_path / "data"
    base_db(data)
    w = Writer(data, today=TODAY)
    for d in EXTRA:
        assert w.save("defects", d["id"], d)["ok"]
    store = Store(db_path(data))
    db = Db.from_store(store, today=TODAY)
    boxes = []
    for kind in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, kind, staticmethod(lambda parent, title, text, *a, k=kind: boxes.append((k, title, text))))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QDialog, "exec", lambda self: self.result())
    yield {"data": data, "db": db, "writer": w, "boxes": boxes}
    w.close()
    store.close()


def _rec(data, rid):
    c = sqlite3.connect(str(data / "qis.db"))
    r = c.execute("SELECT data FROM records WHERE coll='defects' AND id=?", (rid,)).fetchone()
    c.close()
    return json.loads(r[0])


def test_cost_rows_labor_claim_saved(env):
    db, w = env["db"], env["writer"]
    dlg = UC.CostDialog(db, w, "y1")
    dlg.rows.add_row()
    dlg.rows.set_cell(0, "qty", "3")
    dlg.rows.set_cell(0, "price", "1500")
    assert dlg.f.costs[0]["amt"] == 4500 and dlg.f.costs[0]["basis"] == "3개 × 1,500원" and "합계 4,500원" in dlg.rows.note.text()
    dlg.rows.set_cell(0, "amt", "abc")                       # 숫자가 아니면 빈 값 (HTML 숫자 칸과 같음)
    assert dlg.f.costs[0]["amt"] == ""
    dlg.rows.set_cell(0, "amt", "4500")
    dlg.add_labor()                                           # 시간 없음 → 안내
    assert dlg.msg.text() == "작업시간을 입력하세요" and len(dlg.f.costs) == 1
    dlg.lb_h.setText("2")
    dlg.lb_n.setText("3")
    dlg.add_labor()
    assert dlg.f.costs[1]["amt"] == 180000 and dlg.f.costs[1]["cat"] == "선별"
    dlg.fill_req(False)
    assert dlg.c_req.text() == "184500" and "청구" in dlg.badge.text() and "미회수 184,500원" in dlg.badge.text()
    dlg.recvs.add_row()
    dlg.recvs.set_cell(0, "amt", "84500")
    assert "일부회수" in dlg.badge.text()
    msg = []
    dlg.notify = msg.append
    assert dlg.save() and msg[-1] == "비용 184,500원 저장"
    d = _rec(env["data"], "y1")
    assert [c["amt"] for c in d["costs"]] == [4500, 180000] and d["noCost"] is False
    assert d["claim"]["reqAmt"] == 184500 and d["claim"]["recvs"] == [{"date": TODAY, "amt": 84500}] and d["claim"]["recvAmt"] == 84500
    assert db.by_id("defects", "y1")["claim"]["recvAmt"] == 84500


def test_cost_base_and_delete_confirm(env, monkeypatch):
    db, w = env["db"], env["writer"]
    dlg = UC.CostDialog(db, w, "y1")
    dlg.bp.setText("200")
    dlg.set_base("price", "200")
    dlg.add_base()
    assert dlg.f.costs[0]["amt"] == 2000 and "2,000" in dlg.b_amt.text()
    dlg.add_base()
    assert dlg.msg.text() == "같은 내용의 비용이 이미 있습니다" and len(dlg.f.costs) == 1
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No))
    dlg.rows.del_row(0)
    assert len(dlg.f.costs) == 1                              # 금액이 있는 줄은 확인을 거침
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    dlg.rows.del_row(0)
    assert dlg.f.costs == []
    assert dlg.save() and _rec(env["data"], "y1")["costBase"] == {"price": 200}


def test_cost_rejected_and_readonly(env):
    db = env["db"]
    before = json.dumps(db.by_id("defects", "y1"), ensure_ascii=False, sort_keys=True)
    dlg = UC.CostDialog(db, _FakeWriter(ok=False), "y1")
    dlg.rows.add_row()
    dlg.rows.set_cell(0, "amt", "100")
    assert not dlg.save() and env["boxes"][-1][0] == "critical"
    assert json.dumps(db.by_id("defects", "y1"), ensure_ascii=False, sort_keys=True) == before
    ro = UC.CostDialog(db, None, "y1", readonly_reason="시험")
    assert not ro.save_btn.isVisible() and not ro.w["rows"].isEnabled() and not ro.save()


def test_log_add_edit_void_move_delete(env):
    db, w = env["db"], env["writer"]
    dlg = UL.LogDialog(db, w, "y2")
    assert [x.get("text") for x in dlg.rows if not x.get("auto")] == ["둘째", "첫째"]       # 같은 날: 오후(15:00) 가 09:30 보다 위
    assert any(x.get("auto") and "불량 등록" in x["text"] for x in dlg.rows)
    dlg.hide_auto.setChecked(True)
    assert all(not x.get("auto") for x in dlg.rows)
    # 추가 — 내용 없음은 확인에 걸림
    dlg._act("add")
    assert not dlg.commit() and env["boxes"][-1][2] == "실행 내용을 입력하세요"
    dlg._act("add")
    dlg.e_text.setPlainText(" 선별 300개 ")
    dlg.e_band.setCurrentIndex(dlg.e_band.findData(""))
    dlg.e_time.setText("14:30")
    assert dlg.commit()
    logs = _rec(env["data"], "y2")["logs"]
    assert (logs[-1]["text"], logs[-1]["date"], logs[-1]["time"], logs[-1]["by"]) == ("선별 300개", TODAY, "14:30", "홍길동")
    assert len(db.by_id("defects", "y2")["logs"]) == 3 and dlg.mode is None
    # 수정 — 사유가 있어야 함, 원문은 이력
    dlg.select_own(0)
    dlg._act("edit")
    dlg.e_text.setPlainText("첫째 (정정)")
    assert not dlg.commit() and env["boxes"][-1][2] == "수정 사유를 입력하세요"
    dlg.select_own(0)
    dlg._act("edit")
    dlg.e_text.setPlainText("첫째 (정정)")
    dlg.e_reason.setText("오타")
    assert dlg.commit()
    a = _rec(env["data"], "y2")["logs"][0]
    assert a["text"] == "첫째 (정정)" and a["hist"][0]["text"] == "첫째" and a["hist"][0]["reason"] == "오타"
    # 순서 — 같은 날 두 건
    dlg.select_own(0)
    assert dlg.btn["up"].isEnabled() and not dlg.btn["down"].isEnabled()
    dlg._act("up")
    assert [x["text"] for x in dlg.rows if x.get("date") == "2026-12-05"] == ["첫째 (정정)", "둘째"]
    assert [l.get("ord") for l in _rec(env["data"], "y2")["logs"][:2]] == [1, 0]
    # 취소 처리 · 삭제
    dlg.select_own(1)
    dlg._act("void")
    dlg.e_reason.setText("잘못 씀")
    assert dlg.commit() and _rec(env["data"], "y2")["logs"][1]["void"]["reason"] == "잘못 씀"
    dlg.select_own(1)
    assert not dlg.btn["edit"].isEnabled() and dlg.btn["del"].isEnabled()
    dlg._act("del")
    assert [l["id"] for l in _rec(env["data"], "y2")["logs"]][0] == "a" and len(db.by_id("defects", "y2")["logs"]) == 2
    assert dlg.changed


def test_log_form_is_popup_and_readonly(env):
    db, w = env["db"], env["writer"]
    dlg = UL.LogDialog(db, w, "y1")
    assert dlg.mode is None and not dlg.pop.isVisible()                # 쓰는 칸은 '기록 남기기' 를 눌러야 팝업으로 (2026-12-31 사용자)
    dlg.btn["add"].click()
    assert dlg.mode == ("add",) and dlg.pop.isVisible() and dlg.pop.isModal() and dlg.pop.isAncestorOf(dlg.form)
    dlg.e_text.setPlainText("현장 확인")
    assert dlg.commit() and not dlg.pop.isVisible() and _rec(env["data"], "y1")["logs"][-1]["text"] == "현장 확인"
    ro = UL.LogDialog(db, None, "y2", readonly_reason="시험")
    assert not ro.btn["add"].isVisible() and not ro.form.isVisibleTo(ro) and not ro.commit()


def test_log_rejected_keeps_saved_state(env):
    db = env["db"]
    dlg = UL.LogDialog(db, _FakeWriter(ok=False), "y2")
    dlg._act("add")
    dlg.e_text.setPlainText("저장 안 됨")
    assert not dlg.commit() and env["boxes"][-1][0] == "critical"
    assert len(db.by_id("defects", "y2")["logs"]) == 2 and len(dlg.book.own) == 2 and not dlg.changed


def test_list_cells_open_windows(env):
    db, w = env["db"], env["writer"]
    page = UD.DefectsPage(db, w)
    row = next(r for r in range(page.proxy.rowCount()) if page.proxy.index(r, 0).data(UD.ID_ROLE) == "y2")
    assert "기록 2" in page.proxy.index(row, UD.C_STAGE).data(UD.HTML_ROLE)
    seen = []
    page.open_cost = lambda did: seen.append(("cost", did))
    page.open_log = lambda did: seen.append(("log", did))
    page._clicked(page.proxy.index(row, UD.C_COST))
    page._clicked(page.proxy.index(row, UD.C_STAGE))
    assert seen == [("cost", "y2"), ("log", "y2")]
    from PySide6.QtGui import QAction
    for kind in ("cost", "log"):
        a = QAction("x", page)
        page._bind(a, (kind, "y2"))
        assert a.isEnabled() and "준비 중" not in a.text()


def test_defect_log_to_linked_ncr(env):
    """연결된 NCR 이 있는 불량: 새 기록을 'NCR 에 남기기' 로 저장하면 NCR 의 기록이 되고 두 창에 모두 보인다 (사용자 요청 2026-12-17)."""
    db, w = env["db"], env["writer"]
    d = {"id": "y3", "date": "2026-12-03", "source": "공정", "partNo": "QP-10299", "type": "치수", "qty": 5, "resp": "협력사",
         "supplierId": "s3", "disposition": "선별", "photos": [], "ncrId": "n9"}
    n = {"id": "n9", "no": "NCR-2612-009", "supplierId": "s3", "issueDate": "2026-12-04", "defectIds": ["y3"], "photos": []}
    r = w.sync([{"coll": "defects", "id": "y3", "data": d}, {"coll": "ncrs", "id": "n9", "data": n}])
    assert all(x["ok"] for x in r["results"]), r
    store = Store(db_path(env["data"]))
    db = Db.from_store(store, today=TODAY)
    store.close()
    dlg = UL.LogDialog(db, w, "y3")
    dlg._act("add")
    assert dlg.mode == ("add",) and dlg.to_ncr.isVisibleTo(dlg.pop) and "NCR-2612-009" in dlg.to_ncr.text()
    assert not dlg.to_ncr.isChecked()                                  # 기본은 이 불량에 남김 (v6.1 과 같음)
    dlg.e_text.setPlainText("협력사 회신 확인")
    dlg.to_ncr.setChecked(True)
    assert dlg.commit()
    ncr = json.loads(sqlite3.connect(str(env["data"] / "qis.db")).execute("SELECT data FROM records WHERE coll='ncrs' AND id='n9'").fetchone()[0])
    assert [l["text"] for l in ncr["logs"]] == ["협력사 회신 확인"] and ncr["logs"][0]["by"] == "홍길동"
    assert not _rec(env["data"], "y3").get("logs")                      # 불량에는 따로 넣지 않음 (NCR 창에 두 번 보이지 않게)
    assert any(x.get("text") == "협력사 회신 확인" and x.get("src") == "NCR" for x in dlg.rows)   # 불량 창에도 보임
    nd = UL.LogDialog(db, w, "n9", kind="ncr")
    assert [x["text"] for x in nd.rows if not x.get("auto")] == ["협력사 회신 확인"] and nd.book.own
    nd._act("add")
    assert not nd.to_ncr.isVisibleTo(nd.pop)                                # NCR 창에는 이 칸이 없음
    # 체크하지 않으면 예전처럼 불량에 남김
    dlg._act("add")
    dlg.to_ncr.setChecked(False)
    dlg.e_text.setPlainText("현장 확인")
    assert dlg.commit() and [l["text"] for l in _rec(env["data"], "y3")["logs"]] == ["현장 확인"]
    # 연결 NCR 이 없는 불량에는 칸이 없음
    other = UL.LogDialog(db, w, "y1")
    other._act("add")
    assert other.mode == ("add",) and not other.to_ncr.isVisibleTo(other.pop)


def test_add_log_to_ncr_domain(env):
    from qis.domain import logs as G
    db = env["db"]
    b = G.open_book(db, "defect", "y1")
    assert G.ncr_target(db, b) is None
    assert G.add_log(db, b, "", "", "", "조사", "", "", "x", "", to_ncr=True).error == "연결된 NCR 이 없습니다"
